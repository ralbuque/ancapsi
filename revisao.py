# -*- coding: utf-8 -*-
"""Página de revisão: aprovar, reprovar ou editar o que está na fila.

O servidor só atende em 127.0.0.1; quem o liga à internet é o Cloudflare
Tunnel, com o Cloudflare Access na frente (código por e-mail). Aqui a
autorização é conferida de novo em TODO pedido: assinatura, aplicação, validade
e e-mail. Sem as quatro configurações do bloco REVISAO, a página não sobe.
"""
import json
import os
import re
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import agenda
import fila

PAGINA = Path(__file__).resolve().parent / "revisao.html"
MAX_CORPO = 300_000
PADROES = {
    "endereco": "",             # https://ancapsuper.com
    "email": "",                # o único que pode aprovar
    "equipe": "",               # nome da equipe no Cloudflare Zero Trust
    "aud": "",                  # Application Audience (AUD) Tag
    "porta": 8770,
}
ABAS = {"revisar": ("pendente", "aprovado", "publicando", "erro"),
        "publicados": ("publicado",),
        "descartados": ("reprovado", "expirado")}


class Recusado(Exception):
    pass


def configuracao() -> dict:
    import config
    return {**PADROES, **(getattr(config, "REVISAO", None) or {})}


class Porteiro:
    """Confere a autorização assinada que o Cloudflare Access põe no pedido."""

    def __init__(self, cfg: dict):
        import jwt
        equipe = re.sub(r"^https?://|\.cloudflareaccess\.com.*$", "",
                        str(cfg["equipe"]).strip())
        self.emissor = f"https://{equipe}.cloudflareaccess.com"
        self.email, self.aud = cfg["email"].strip().lower(), cfg["aud"].strip()
        self.jwt = jwt
        # o agente padrão do Python pode ser barrado pela Cloudflare
        self.chaves = jwt.PyJWKClient(
            f"{self.emissor}/cdn-cgi/access/certs", timeout=15,
            headers={"User-Agent": "ancapsi"})

    def conferir(self, cabecalhos) -> None:
        ficha = cabecalhos.get("Cf-Access-Jwt-Assertion")
        if not ficha:
            raise Recusado("sem autorização")
        try:
            chave = self.chaves.get_signing_key_from_jwt(ficha).key
            dados = self.jwt.decode(
                ficha, chave, algorithms=["RS256"], audience=self.aud,
                issuer=self.emissor,
                options={"require": ["exp", "iss", "aud"]})
        except self.jwt.PyJWTError as e:
            raise Recusado(f"autorização inválida ({type(e).__name__})")
        if str(dados.get("email", "")).lower() != self.email:
            raise Recusado("este e-mail não pode revisar")


def _verificar(item: dict, titulo: str, texto: str) -> None:
    """ValueError se o texto não pode ir ao ar assim."""
    if item["tipo"] == "roteiro":
        import producao
        # vai para o YouTube como está aqui: não há outra conferência
        producao.verificar(titulo, texto)
    if not texto:
        raise ValueError("o texto está vazio")
    import posts
    maximo = int(item["dados"].get("max_caracteres") or 25000)
    if posts.contar(texto) > maximo:
        raise ValueError(f"o texto passa de {maximo} caracteres")


def revisar_edicao(item: dict, titulo: str, texto: str, revisor,
                   avisar) -> tuple:
    """Revisa o que ele escreveu. Devolve (o que muda no item, se precisa
    parar). Parado, o item continua na fila, com as correções à mostra, à
    espera de outro toque. Falha da IA também para, mas só desta vez."""
    antes = item["dados"].get("revisao") or {}
    r = {"titulo": titulo, "texto": texto, "correcoes": [], "duvidas": [],
         "vistas": antes.get("vistas", []), "falha": ""}
    try:
        r.update(revisor(item, titulo, texto))
        _verificar(item, r["titulo"], r["texto"])
    except Exception as e:      # noqa: BLE001 — segue com o texto dele
        avisar(f"ERRO na revisão do texto editado: item {item['id']}: "
               f"{type(e).__name__}: {e}")
        r.update(titulo=titulo, texto=texto, correcoes=[], duvidas=[],
                 vistas=antes.get("vistas", []),
                 falha=(str(e) or type(e).__name__)[:200])
    parar = bool(r["correcoes"] or r["duvidas"] or r["falha"])
    if not parar:           # guardado para "Tentar de novo" não revisar outra vez
        r = {"titulo": titulo, "texto": texto, "vistas": r["vistas"]}
    else:
        avisar(f"[revisao] item {item['id']}: {len(r['correcoes'])} "
               f"correção(ões) e {len(r['duvidas'])} dúvida(s) no texto "
               "editado")
    novo = {"titulo": r.pop("titulo"), "texto": r.pop("texto")}
    # tanto o corrigido quanto o dele já foram vistos: aprovar qualquer um dos
    # dois não passa por aqui de novo
    r["aceitos"] = [[novo["titulo"], novo["texto"]], [titulo, texto]]
    novo["dados"] = {"titulo_ia": item["titulo"], **item["dados"],
                     "revisao": r}
    return novo, parar


def agir(item_id: int, acao: str, q: dict, revisor=None,
         avisar=print) -> dict:
    """Uma decisão da página. Conflito = alguém mexeu antes. Aprovar um texto
    editado pode devolver o item ainda pendente: ver revisar_edicao()."""
    versao = int(q["versao"])
    if acao in ("salvar", "aprovar"):
        item = fila.ler(item_id)
        texto = str(q["texto"]).replace("\r\n", "\n").strip()
        if not item:
            raise fila.Conflito("item não encontrado")
        novo = {"titulo": item["titulo"]}
        if item["tipo"] == "roteiro":
            novo["titulo"] = " ".join(str(q["titulo"]).split())
        _verificar(item, novo["titulo"], texto)
        if item["tipo"] == "roteiro":
            if (item["dados"].get("enviando")
                    and (texto, novo["titulo"]) != (item["texto"],
                                                    item["titulo"])):
                raise ValueError("o vídeo já foi feito e começou a ser "
                                 "enviado: o texto não pode mais mudar. Tente "
                                 "de novo ou reprove")
        import posts
        novo.update(texto=texto, usar_imagem=int(bool(q["usar_imagem"])))
        if acao == "aprovar":
            novo["situacao"] = "aprovado"
        # se o post pode ter saído, o texto fica travado: é por ele que o
        # programa procura na conta
        if item["aviso"].startswith(posts.DUVIDA) and texto != item["texto"]:
            raise ValueError("o texto não pode mudar agora: o post pode já "
                             "ter saído. Tente de novo ou "
                             "descarte")
        if novo["titulo"] != item["titulo"]:
            novo["dados"] = {"titulo_ia": item["titulo"], **item["dados"]}
        import corretor
        if (acao == "aprovar" and revisor
                and not item["dados"].get("enviando")
                and not item["aviso"].startswith(posts.DUVIDA)
                and corretor.precisa(item, novo["titulo"], texto)):
            if item["versao"] != versao or item["situacao"] not in (
                    "pendente", "erro"):    # antes de gastar com a IA
                raise fila.Conflito("este item mudou depois que você abriu a "
                                    "página")
            muda, parar = revisar_edicao(item, novo["titulo"], texto, revisor,
                                         avisar)
            novo.update(muda)
            if parar:
                novo.pop("situacao")
        return fila.mudar(item_id, ("pendente", "erro"), versao, **novo)
    if acao == "reprovar":
        return fila.mudar(item_id, ("pendente", "erro"), versao,
                          situacao="reprovado")
    if acao == "voltar":
        return fila.mudar(item_id, ("reprovado", "expirado"), versao,
                          situacao="pendente", criado=time.time())
    raise ValueError("ação desconhecida")


def criar_servidor(cfg: dict, porteiro, avisar=print, revisor=None):
    import posts
    origem = cfg["endereco"].rstrip("/").lower()

    class Pagina(BaseHTTPRequestHandler):
        timeout = 60
        server_version, sys_version = "revisao", ""

        def log_message(self, *a):
            pass

        def responder(self, status: int, corpo: bytes, tipo: str,
                      csp: str = "default-src 'none'") -> None:
            self.send_response(status)
            for nome, valor in (
                    ("Content-Type", tipo), ("Content-Length", len(corpo)),
                    ("Cache-Control", "no-store"),
                    ("Content-Security-Policy", csp),
                    ("X-Content-Type-Options", "nosniff"),
                    ("X-Frame-Options", "DENY"),
                    ("Referrer-Policy", "same-origin")):
                self.send_header(nome, str(valor))
            self.end_headers()
            self.wfile.write(corpo)

        def json(self, dados, status: int = 200) -> None:
            self.responder(status, json.dumps(
                dados, ensure_ascii=False).encode(),
                "application/json; charset=utf-8")

        def tratar(self, fazer) -> None:
            try:
                porteiro.conferir(self.headers)
                fazer()
            except Recusado as e:
                avisar(f"[revisao] pedido recusado: {e}")
                self.json({"erro": "Você não tem acesso a esta página."}, 403)
            except fila.Conflito as e:
                self.json({"erro": str(e)}, 409)
            except (ValueError, KeyError, TypeError) as e:
                self.json({"erro": str(e) if type(e) is ValueError
                           else "pedido inválido"}, 400)
            except OSError:             # o navegador fechou a conexão
                pass
            except Exception as e:      # noqa: BLE001
                avisar(f"ERRO na revisão: {type(e).__name__}: {e}")
                self.json({"erro": "erro no servidor; veja o log.txt"}, 500)

        def do_GET(self):
            self.tratar(self.ler)

        def do_POST(self):
            self.tratar(self.decidir)

        def ler(self) -> None:
            u = urlparse(self.path)
            if u.path == "/":
                nonce = secrets.token_urlsafe(16)
                self.responder(
                    200, PAGINA.read_bytes().replace(b"__NONCE__",
                                                     nonce.encode()),
                    "text/html; charset=utf-8",
                    f"default-src 'none'; script-src 'nonce-{nonce}'; "
                    f"style-src 'nonce-{nonce}'; img-src 'self'; "
                    "connect-src 'self'; base-uri 'none'; "
                    "form-action 'none'; frame-ancestors 'none'")
            elif u.path == "/api/itens":
                aba = parse_qs(u.query).get("aba", ["revisar"])[0]
                self.json({"itens": fila.listar(ABAS[aba], limite=100),
                           "quantos": fila.contar()})
            elif u.path == "/api/horarios":
                self.json(agenda.tabela())
            elif m := re.fullmatch(r"/imagem/(\d+)", u.path):
                item = fila.ler(int(m[1]))
                # o nome vem do banco, nunca do endereço
                if not item or not item["imagem"]:
                    raise ValueError("sem imagem")
                self.responder(200, (posts.CHARGES_DIR / Path(
                    item["imagem"]).name).read_bytes(), "image/jpeg")
            else:
                self.json({"erro": "página não encontrada"}, 404)

        def decidir(self) -> None:
            # só a própria página: impede que outro site aprove por você
            if (self.headers.get("Origin", "").lower() != origem
                    or self.headers.get("X-Revisao") != "1"):
                raise Recusado("pedido de outra origem")
            tamanho = int(self.headers.get("Content-Length") or 0)
            if not 0 < tamanho <= MAX_CORPO:
                raise ValueError("pedido grande demais ou vazio")
            q = json.loads(self.rfile.read(tamanho))
            if self.path == "/api/horarios":
                tabela = agenda.salvar(int(q["versao"]), dict(q["linhas"]))
                avisar("[revisao] horários novos: " + " | ".join(
                    f"{x['nome']}: {', '.join(x['horarios']) or 'nenhum'}"
                    for x in tabela["linhas"]))
                self.json(tabela)
                return
            m = re.fullmatch(r"/api/item/(\d+)/([a-z]+)", self.path)
            if not m:
                raise ValueError("ação desconhecida")
            item = agir(int(m[1]), m[2], q, revisor, avisar)
            if m[2] != "salvar" and not (m[2] == "aprovar" and
                                         item["situacao"] != "aprovado"):
                avisar(f"[revisao] item {m[1]} ({item['conta']}): {m[2]}")
            self.json(item)

    class Servidor(ThreadingHTTPServer):
        daemon_threads = True
        # no Windows, True deixaria dois programas na mesma porta
        allow_reuse_address = os.name != "nt"

    return Servidor(("127.0.0.1", int(cfg["porta"])), Pagina)


def abrir(cfg: dict, avisar=print, revisor=None):
    """Servidor pronto para serve_forever(). ValueError se falta algo.
    revisor(item, titulo, texto): confere o que foi editado (corretor.py)."""
    faltam = [k for k in ("endereco", "email", "equipe", "aud")
              if not str(cfg[k]).strip()]
    if faltam:
        raise ValueError(f"falta {', '.join(faltam)} no bloco REVISAO do "
                         "config.py")
    if not cfg["endereco"].startswith("https://"):
        raise ValueError("REVISAO[\"endereco\"] precisa começar com https://")
    try:
        porteiro = Porteiro(cfg)
        import cryptography  # noqa: F401 — exigida para conferir a assinatura
    except ImportError:
        raise ValueError("falta uma biblioteca. Instale com: python -m pip "
                         "install \"pyjwt[crypto]\"")
    return criar_servidor(cfg, porteiro, avisar, revisor)
