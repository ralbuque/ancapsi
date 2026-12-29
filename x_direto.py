# -*- coding: utf-8 -*-
"""Publicação no X pela API oficial (v2), sem intermediário.

Usado pelo redes.py (vídeos) e pelo posts.py (textos, uma autorização por
conta). OAuth 2.0 (Authorization Code com PKCE): app criado a partir de
01/12/2026 não tem mais OAuth 1.0a, e o X desliga o 1.0a de todos em
31/03/2027.

A autorização é feita uma vez, com "python redes.py autorizar" (ou "python
posts.py autorizar CONTA"), e fica em um arquivo por conta, só
no servidor. O acesso dura 2 horas e é renovado sozinho. A chave de renovação
só vale UMA vez: a nova é gravada antes de qualquer uso, e há uma trava para o
programa e um comando manual não renovarem juntos.
"""
import base64
import hashlib
import html
import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import roteiros

AUTORIZAR = "https://x.com/i/oauth2/authorize"
API = "https://api.x.com/2"
# "media" substituiu "media.write"; "offline.access" permite renovar sozinho
ESCOPOS = "tweet.read tweet.write users.read media offline.access"
PORTA = 8765
VOLTA = f"http://127.0.0.1:{PORTA}/"    # igual, letra por letra, ao do console
TOKEN_FILE = roteiros.BASE_DIR / "x_token.json"
PEDACO = 4 * 1024 * 1024        # o X aceita até 8 MB por pedaço
ESPERA_PROCESSAR = 20 * 60
ESPERAS_CONFERIR = (15, 45)     # segundos até o post aparecer na conta


class ErroX(Exception):
    """O X recusou, ou falta alguma coisa: nada foi publicado."""


class SemConfirmacao(Exception):
    """O post pode ter saído; repetir poderia duplicar."""


def arroba(nome) -> str:
    return str(nome or "").strip().lower().lstrip("@")


def _administrador() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):       # fora do Windows
        return False


def motivo(r) -> str:
    try:
        j = r.json()
    except ValueError:
        return f"HTTP {r.status_code}"
    if not isinstance(j, dict):
        return f"HTTP {r.status_code}"
    erros = j.get("errors")
    primeiro = erros[0] if isinstance(erros, list) and erros else {}
    texto = (j.get("detail") or j.get("error_description")
             or (primeiro.get("message") if isinstance(primeiro, dict) else "")
             or j.get("title") or j.get("error") or "")
    dica = ""
    if r.status_code == 402 or "credit" in str(texto).lower():
        dica = ". Compre créditos em console.x.com"
    return f"HTTP {r.status_code}: {texto}"[:300] + dica


class ClienteX:
    def __init__(self, client_id: str, client_secret: str, conta: str,
                 principal_id: str = "", avisar=print,
                 token_file: Path = None,
                 comando: str = "python redes.py autorizar"):
        self.id = str(client_id or "").strip()
        self.segredo = str(client_secret or "").strip()
        self.conta = arroba(conta)
        self.principal_id = str(principal_id or "").strip()
        self.p = avisar
        self._recusado = ""
        self.token_file = token_file or TOKEN_FILE
        self.token_file.parent.mkdir(exist_ok=True)
        self.trava_file = self.token_file.with_suffix(".lock")
        self.comando = comando      # como autorizar esta conta

    # ---------------------------- AUTORIZAÇÃO --------------------------

    def exigir_chaves(self) -> None:
        if not (self.id and self.segredo):
            raise ErroX("falta x_client_id ou x_client_secret no config.py")
        if not self.conta:
            raise ErroX("falta o @ da conta do X na configuração")

    def _token(self, **dados) -> dict:
        import requests
        falha = ""
        for tentativa in (1, 2, 3):
            try:
                r = requests.post(f"{API}/oauth2/token", data=dados,
                                  auth=(self.id, self.segredo), timeout=60)
            except (requests.ConnectionError, requests.Timeout) as e:
                falha = f"sem conexão ({type(e).__name__})"
            else:
                if r.ok:
                    return r.json()
                falha = motivo(r)
                if r.status_code < 500 and r.status_code != 429:
                    break
            if tentativa < 3:
                time.sleep(5 * tentativa)
        raise ErroX(f"o X recusou a autorização: {falha}")

    def _gravar(self, r: dict, conta: str, conta_id: str) -> dict:
        t = {"access_token": r["access_token"],
             "refresh_token": r["refresh_token"],
             "vence": time.time() + int(r.get("expires_in", 7200)),
             "conta": conta, "conta_id": conta_id}
        parte = self.token_file.with_suffix(".part")
        parte.write_text(json.dumps(t), encoding="utf-8")
        os.chmod(parte, 0o600)
        parte.replace(self.token_file)
        return t

    def _sem_permissao(self) -> ErroX:
        return ErroX(
            f"o usuário do Windows que roda o programa não pode gravar a "
            f"autorização da conta @{self.conta}, em {self.token_file.parent}. "
            "Acontece quando a conta é autorizada numa janela de "
            "administrador; o README explica como corrigir. Nada foi publicado")

    def conferir_escrita(self) -> None:
        """Renovar gasta a chave guardada; sem poder gravar a nova, a
        autorização se perderia. Por isso é conferido antes."""
        parte = self.token_file.with_suffix(".part")
        try:
            for arq, modo in ((self.trava_file, "ab"),
                              (self.token_file, "r+b"), (parte, "ab")):
                with open(arq, modo):
                    pass
            parte.unlink(missing_ok=True)
        except PermissionError:
            raise self._sem_permissao()

    def _guardado(self) -> dict:
        try:
            t = json.loads(self.token_file.read_text(encoding="utf-8"))
            t["refresh_token"], t["access_token"], t["vence"], t["conta"]
            return t
        except PermissionError:
            raise self._sem_permissao()
        except (OSError, ValueError, KeyError, TypeError):
            raise ErroX(f"a conta @{self.conta} do X ainda não foi autorizada. "
                        f"Rode: {self.comando}")

    def _conferir(self, conta: str, conta_id: str) -> None:
        if arroba(conta) != self.conta:
            raise ErroX(f"a autorização é de @{conta}, mas aqui só pode "
                        f"sair em @{self.conta}. Entre no X com a conta certa "
                        f"e rode: {self.comando}")
        if self.principal_id and conta_id == self.principal_id:
            raise ErroX(f"@{conta} é a conta do canal principal")

    def conferir(self) -> str:
        """Trava contra a conta errada. Não chama o X nem gasta créditos."""
        self.exigir_chaves()
        t = self._guardado()
        self._conferir(t["conta"], t.get("conta_id", ""))
        return t["conta"]

    def _acesso(self) -> str:
        self.conferir()
        for _ in range(60):
            try:
                self.trava_file.open("ab").close()
            except PermissionError:
                raise self._sem_permissao()
            with roteiros.trava(self.trava_file) as livre:
                if livre:
                    # lido de novo: outro comando pode ter acabado de renovar
                    t = self._guardado()
                    if (t["vence"] - time.time() < 600
                            or t["access_token"] == self._recusado):
                        self.conferir_escrita()
                        try:
                            r = self._token(grant_type="refresh_token",
                                            refresh_token=t["refresh_token"])
                        except ErroX as e:
                            raise ErroX(f"{e}. Se continuar, rode: "
                                        f"{self.comando}")
                        r.setdefault("refresh_token", t["refresh_token"])
                        t = self._gravar(r, t["conta"], t.get("conta_id", ""))
                    return t["access_token"]
            time.sleep(1)
        raise ErroX("outra renovação do acesso ao X está em andamento")

    def _trocar(self, codigo: str, verificador: str) -> str:
        r = self._token(grant_type="authorization_code", code=codigo,
                        redirect_uri=VOLTA, code_verifier=verificador,
                        client_id=self.id)
        if not r.get("refresh_token"):
            raise ErroX("o X não devolveu a autorização permanente; rode de "
                        "novo")
        import requests
        try:
            q = requests.get(f"{API}/users/me", timeout=60, headers={
                "Authorization": f"Bearer {r['access_token']}"})
        except requests.RequestException as e:
            raise ErroX(f"não consegui ler a conta ({type(e).__name__})")
        if not q.ok:
            raise ErroX(f"não consegui ler a conta: {motivo(q)}")
        eu = q.json()["data"]
        self._conferir(eu["username"], eu["id"])    # errada: nada é gravado
        with roteiros.trava(self.trava_file) as livre:
            if not livre:
                raise ErroX("o programa está usando a autorização; tente de "
                            "novo")
            self._gravar(r, eu["username"], eu["id"])
        return eu["username"]

    def autorizar(self) -> str:
        """Abre a página do X e guarda a autorização. Devolve o @."""
        self.exigir_chaves()
        verificador = secrets.token_urlsafe(64)
        desafio = base64.urlsafe_b64encode(hashlib.sha256(
            verificador.encode()).digest()).rstrip(b"=").decode()
        estado = secrets.token_urlsafe(16)
        fim, uma_vez = {}, threading.Lock()

        def concluir(q: dict) -> str:
            with uma_vez:
                if fim:
                    return "Esta autorização já foi usada."
                try:
                    if "code" not in q:
                        raise ErroX("autorização não concluída: "
                                    + q.get("error", ["sem código"])[0])
                    fim["conta"] = self._trocar(q["code"][0], verificador)
                    return "Pronto. Volte ao terminal e aperte Enter."
                except Exception as e:      # noqa: BLE001
                    fim["erro"] = (e if isinstance(e, ErroX) else
                                   ErroX(f"{type(e).__name__}: {e}"))
                    return ("Não deu certo. O motivo está no terminal: volte "
                            "lá e aperte Enter.")

        class Volta(BaseHTTPRequestHandler):
            # o código vale 30 segundos: é trocado aqui, sem esperar o Enter
            def do_GET(self):
                q = parse_qs(urlparse(self.path).query)
                texto = (concluir(q) if q.get("state") == [estado]
                         else "Esta página não é a resposta esperada.")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(f"<h2>{texto}</h2>".encode())

            def log_message(self, *a):  # o endereço traz o código de acesso
                pass

        try:
            srv = ThreadingHTTPServer(("127.0.0.1", PORTA), Volta)
        except OSError:
            raise ErroX(f"a porta {PORTA} está ocupada; feche outro "
                        "\"autorizar\" que esteja aberto")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = AUTORIZAR + "?" + urlencode({
            "response_type": "code", "client_id": self.id,
            "redirect_uri": VOLTA, "scope": ESCOPOS, "state": estado,
            "code_challenge": desafio, "code_challenge_method": "S256"})
        if _administrador():
            print("\nATENÇÃO: esta janela é de administrador. Se o programa "
                  "roda com um usuário\nnormal, ele não vai conseguir usar "
                  "esta autorização: aperte Ctrl+C e repita\nnuma janela "
                  "normal.")
        # print, e não log: isto não precisa ficar gravado
        print(f"\nAbra este endereço num navegador em que o X esteja com a "
              f"conta @{self.conta}:\n\n{url}\n")
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:       # noqa: BLE001 — dá para abrir à mão
            pass
        print("Quando a página disser \"Pronto\", aperte Enter aqui.\n"
              "Se autorizou em outro computador, a página final vai dar erro: "
              "copie o\nendereço dela e cole aqui em menos de 30 segundos.")
        try:
            colado = input("> ").strip()
        finally:
            srv.shutdown()
            srv.server_close()
        if colado:
            q = parse_qs(urlparse(colado).query)
            if q.get("state") != [estado]:
                raise ErroX("o endereço colado não é o desta autorização")
            concluir(q)
        with uma_vez:
            if fim.get("erro"):
                raise fim["erro"]
            if not fim:
                raise ErroX("autorização não concluída")
            return fim["conta"]

    # ------------------------------- ENVIO -----------------------------

    def _api(self, metodo: str, caminho: str, **kw) -> dict:
        """Para o que pode ser repetido sem risco; não serve para o post."""
        import requests
        falha = ""
        for tentativa in (1, 2, 3, 4):
            acesso = self._acesso()
            try:
                r = requests.request(
                    metodo, f"{API}{caminho}", timeout=300,
                    headers={"Authorization": f"Bearer {acesso}"}, **kw)
            except (requests.ConnectionError, requests.Timeout) as e:
                falha = f"sem conexão ({type(e).__name__})"
            else:
                if r.ok:
                    try:
                        return r.json().get("data") or {}
                    except ValueError:      # o append pode vir sem corpo
                        return {}
                falha = motivo(r)
                if r.status_code == 401 and acesso != self._recusado:
                    self._recusado = acesso     # renova e tenta de novo
                    continue
                if r.status_code < 500 and r.status_code != 429:
                    break
            if tentativa < 4:
                self.p(f"  X: {falha}; tento de novo em {10 * tentativa}s")
                time.sleep(10 * tentativa)
        raise ErroX(falha)

    def subir(self, arq: Path, tipo: str, categoria: str) -> str:
        """Manda o arquivo e espera o X processar. Devolve o id da mídia."""
        total = arq.stat().st_size
        midia = self._api("POST", "/media/upload/initialize", json={
            "media_type": tipo, "total_bytes": total,
            "media_category": categoria}).get("id")
        if not midia:
            raise ErroX("o X não abriu o envio do arquivo")
        with arq.open("rb") as f:
            for n, dados in enumerate(iter(lambda: f.read(PEDACO), b"")):
                self._api("POST", f"/media/upload/{midia}/append",
                          data={"segment_index": str(n)},
                          files={"media": ("parte", dados,
                                           "application/octet-stream")})
        info = self._api("POST", f"/media/upload/{midia}/finalize").get(
            "processing_info")
        inicio = time.time()
        while info and info.get("state") != "succeeded":
            if info.get("state") == "failed":
                erro = info.get("error") or {}
                raise ErroX("o X não conseguiu processar o arquivo: "
                            f"{erro.get('message') or erro or 'sem motivo'}")
            if time.time() - inicio > ESPERA_PROCESSAR:
                raise ErroX("o X demorou demais para processar o arquivo")
            time.sleep(min(max(int(info.get("check_after_secs") or 5), 1), 60))
            info = self._api("GET", "/media/upload", params={
                "command": "STATUS", "media_id": midia}).get("processing_info")
        return midia

    def procurar(self, texto: str, segundos: int) -> dict:
        """O post com este texto na nossa conta, ou {}. US$ 0,001 por post
        lido."""
        desde = time.gmtime(time.time() - segundos)
        achados = self._api(
            "GET", f"/users/{self._guardado()['conta_id']}/tweets", params={
                "max_results": 50, "tweet.fields": "note_tweet",
                "start_time": time.strftime("%Y-%m-%dT%H:%M:%SZ", desde)})
        # o X troca & por &amp;, encurta os links e põe o do vídeo no fim; o
        # texto inteiro de um post longo vem em note_tweet
        comeco = re.split(r"https?://", texto)[0].strip()
        if not comeco:
            raise ErroX("post só com link: não dá para reconhecer na conta")
        for post in achados or []:
            inteiro = (post.get("note_tweet") or {}).get("text") or post.get(
                "text", "")
            if html.unescape(inteiro).startswith(comeco):
                return self._feito(post["id"])
        return {}

    def _feito(self, post) -> dict:
        return {"id": str(post),
                "url": f"https://x.com/{self.conta}/status/{post}"}

    def _saiu(self, texto: str) -> dict:
        """Depois de uma resposta duvidosa: o post pode demorar a aparecer."""
        for espera in ESPERAS_CONFERIR:
            time.sleep(espera)
            try:
                feito = self.procurar(texto, 15 * 60)
            except ErroX as e:
                raise SemConfirmacao(f"não consegui conferir na conta: {e}")
            if feito:
                self.p("  X: conferido na conta, o post saiu")
                return feito
        return {}

    def postar(self, texto: str, midia: str = "") -> dict:
        """Publica o texto; com mídia, põe o rótulo de feita com IA, que no X
        vale só para imagem e vídeo. Vídeo vai sem capa: com
        "preview_media_id" o X respondeu 503 nas duas vezes. O X às vezes
        responde 503, tenha ou não publicado: antes de repetir, procura o
        post na conta. Sem conseguir conferir, levanta SemConfirmacao."""
        import requests
        falha = ""
        # para o X, a chave é garantia parcial: por isso também a conferência
        # na conta
        chave = secrets.token_hex(16)
        corpo = {"text": texto}
        if midia:
            corpo.update(media={"media_ids": [midia]}, made_with_ai=True)
        for tentativa in range(1, 4):
            acesso = self._acesso()     # antes: aqui um erro ainda é seguro
            try:
                r = requests.post(
                    f"{API}/tweets", timeout=120,
                    headers={"Authorization": f"Bearer {acesso}",
                             "Idempotency-Key": chave},
                    json=corpo)
            except requests.RequestException as e:
                falha = f"sem conexão ({type(e).__name__})"
            else:
                if r.ok:
                    try:
                        return self._feito(r.json()["data"]["id"])
                    except (ValueError, KeyError, TypeError):
                        pass
                falha = motivo(r)
                repetido = (r.status_code == 403 and tentativa > 1
                            and "duplicate" in falha.lower())
                if 400 <= r.status_code < 500 and not repetido:
                    raise ErroX(falha)
                falha += f" [{r.headers.get('x-request-id', 'sem id')}]"
            self.p(f"  X: resposta duvidosa ao post: {falha}; confiro na "
                   "conta se saiu")
            feito = self._saiu(texto)
            if feito:
                return feito
            if tentativa < 3:
                self.p("  X: não saiu; tento de novo")
        raise ErroX(f"{falha}. Tentei 3 vezes e conferi na conta: não saiu")
