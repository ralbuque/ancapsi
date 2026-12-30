# -*- coding: utf-8 -*-
"""Do roteiro aprovado ao vídeo público.

O roteiros.py escreve o roteiro e chama pedir_aval(), que põe na fila de
revisão o texto exato que vai ser falado. Nada é narrado nem pago antes do
aval. Aprovado na página, o produtor() faz, na ordem: narração (narracao.py),
vídeo (video.py) e envio ao YouTube, já PÚBLICO (envio.py).

Um vídeo por vez, na ordem em que foram aprovados. Se o programa cair, ele
retoma o que estava fazendo: áudio, avatar e envio não se repetem.
"""
import json
import re
import time
from datetime import datetime
from pathlib import Path

import apresentadoras
import envio
import fila
import narracao
import roteiros
import video

TIPO = "roteiro"
FALTA_CAPA = "Falta a capa"     # começo do aviso no item já publicado
ESPERA_CAPA = 30 * 60
VALIDADE_CAPA = 86400


class ErroProducao(Exception):
    pass


def configuracao() -> dict:
    """O bloco POSTS também manda na validade e nos avisos dos roteiros."""
    import posts
    return posts.configuracao()


def numero(n: float) -> str:
    return f"{int(n // 60)}min{int(n % 60):02d}s"


def titulo_curto(rot: dict) -> str:
    """O título vai para o YouTube como o Ricardo aprovar: já nasce no
    tamanho que cabe."""
    for t in (rot["titulo"], rot.get("titulo_alternativo", "")):
        t = envio.sem_sinais(t)
        if 0 < len(t) <= envio.MAX_TITULO:
            return t
    return envio.encurtar(envio.sem_sinais(rot["titulo"]), envio.MAX_TITULO)


def verificar(titulo: str, texto: str) -> None:
    """Confere o que o Ricardo aprovou ou salvou. ValueError se não serve."""
    if not titulo:
        raise ValueError("o título está vazio")
    if titulo != envio.sem_sinais(titulo):
        raise ValueError("o YouTube não aceita < nem > no título")
    if len(titulo) > envio.MAX_TITULO:
        raise ValueError(f"o título passa de {envio.MAX_TITULO} letras, o "
                         "limite do YouTube")
    if not roteiros.contar_palavras(texto):
        raise ValueError("o texto está vazio")


# ------------------------------ PEDIR O AVAL ----------------------------

def pedir_aval(gerador, arq: Path) -> int:
    """Põe na fila o roteiro recém-escrito, já na voz de quem vai falar."""
    rot = json.loads(arq.read_text(encoding="utf-8"))
    nar = narracao.Narrador(narracao.configuracao(), gerador)
    nome = apresentadoras.voz(rot, video.configuracao()["voz"])
    aviso = ""
    try:
        texto = nar.texto(rot, nome)
    except Exception as e:      # noqa: BLE001 — melhor na fila que perdido
        gerador._log(f"ERRO na adaptação do roteiro: {arq.stem}: {e}")
        voz = nar.cfg["vozes"].get(nome) or {}
        texto = rot["roteiro"].strip()
        if rot.get("chamada") and voz:
            texto = texto.replace(rot["chamada"], nar.chamada(rot, voz))
        aviso = ("Não consegui adaptar o texto para quem apresenta. Este é o "
                 "original, escrito para o Peter: confira \"obrigado\" e "
                 "outras palavras no masculino.")
    quem = apresentadoras.nome_curto(rot)
    titulo = titulo_curto(rot)
    item = fila.criar(TIPO, quem, titulo, texto, {
        "arquivo": arq.relative_to(roteiros.SAIDA_DIR).as_posix(),
        "conferir": rot.get("conferir") or [], "fontes": rot["fontes"],
        "max_caracteres": 20000})
    if aviso:
        fila.mudar(item, ("pendente",), aviso=aviso)
    gerador.p(f"Na fila de revisão, item {item}: {titulo}")
    avisar_novo(gerador, item, f"Revisar roteiro ({quem}): {titulo[:80]}",
                texto, rot.get("conferir"))
    return item


def avisar_novo(gerador, item: int, assunto: str, texto: str,
                conferir=None) -> None:
    if not configuracao()["avisar"]:
        return
    import revisao
    endereco = revisao.configuracao()["endereco"].rstrip("/")
    onde = f"{endereco}/#{item}" if endereco else "na página de revisão"
    lista = "\n".join(f"- {c}" for c in conferir or [])
    gerador._notify(assunto, f"Revisar: {onde}\n\n{texto}"
                    + (f"\n\nConferir:\n{lista}" if lista else ""))


# -------------------------------- PRODUZIR ------------------------------

class Producao:
    """novo_gerador: função que devolve um roteiros.Gerador, usado só para as
    chamadas ao Claude e o log (o outro pode estar escrevendo um roteiro)."""

    def __init__(self, novo_gerador, log):
        self.novo_gerador, self._log = novo_gerador, log
        self._capas = {}        # item: quando tentou pôr a capa

    def p(self, msg: str) -> None:
        self._log(f"[produção] {msg}")

    def produtor(self) -> None:
        """Thread própria. Vigia a fila e nunca termina."""
        # ficou no meio quando o programa parou: continua de onde estava
        for i in fila.listar(("publicando",), TIPO):
            fila.mudar(i["id"], ("publicando",), situacao="aprovado")
            self.p(f"retomando o item {i['id']}: {i['titulo']}")
        while True:
            try:
                fila.expirar(float(configuracao()["validade_horas"]))
                roteiros.SAIDA_DIR.mkdir(exist_ok=True)
                # comando manual de narração, vídeo ou envio em andamento:
                # espera
                with roteiros.trava(roteiros.PRODUCAO_FILE) as livre:
                    item = fila.proximo_aprovado(TIPO) if livre else {}
                    if item:
                        self.fazer(item)
                        continue
                    if livre:
                        self.capas_que_faltam()
            except Exception as e:      # noqa: BLE001 — a thread não morre
                self._log(f"ERRO na produção: {type(e).__name__}: {e}")
                time.sleep(60)
            time.sleep(5)

    def etapa(self, item: dict, nome: str) -> None:
        """Mostra na página o que está sendo feito."""
        item["dados"]["etapa"] = nome
        fila.mudar(item["id"], ("publicando",), dados=item["dados"])
        self.p(f"item {item['id']}: {nome}")

    def fazer(self, item: dict) -> bool:
        g = self.novo_gerador()
        inicio = time.time()
        self.p(f"APROVADO: {item['titulo']} ({item['conta']})")
        try:
            url, aviso = self._fazer(g, item)
        except narracao.TextoLongo as e:
            # o que ele aprovou não coube. O corte também precisa do aval
            # corte do programa, não edição dele: não passa pelo corretor
            item["dados"]["revisao"] = {
                "aceitos": [[item["titulo"], e.texto.strip()]],
                "vistas": (item["dados"].get("revisao") or {}
                           ).get("vistas", [])}
            fila.mudar(item["id"], ("publicando",), situacao="pendente",
                       texto=e.texto, dados=item["dados"], criado=time.time(), aviso=(
                           f"O áudio ficou com {numero(e.segundos)}, e o "
                           f"limite é {numero(roteiros.MAXIMO_SEGUNDOS)}. "
                           "Encurtei o texto: aprove de novo."))
            self.p(f"item {item['id']}: {e.segundos:.0f}s, longo demais; "
                   "voltou para a revisão, encurtado")
            avisar_novo(g, item["id"], "Revisar de novo, ficou longo: "
                        + item["titulo"][:70], e.texto)
            return False
        except Exception as e:      # noqa: BLE001 — aparece na página
            motivo = str(e) or type(e).__name__
            fila.mudar(item["id"], ("publicando",), situacao="erro",
                       aviso=motivo[:500])
            self._log(f"ERRO na produção do vídeo: item {item['id']}: "
                      f"{motivo}")
            return False
        fila.mudar(item["id"], ("publicando",), situacao="publicado",
                   url=url, aviso=aviso)
        self.p(f"NO AR: {url} | {(time.time() - inicio) / 60:.0f} min | "
               f"Claude ~US$ {g.custo:.2f}")
        return True

    def _fazer(self, g, item: dict) -> tuple:
        """Devolve (endereço do vídeo, aviso)."""
        ncfg, vcfg = narracao.configuracao(), video.configuracao()
        ecfg = envio.configuracao()
        # antes de gastar: a cadeia toda precisa estar ligada
        for ok, falta in (
                (ncfg["enabled"], "NARRACAO[\"enabled\"] está desligado"),
                (ncfg["api_key"], "falta NARRACAO[\"api_key\"]"),
                (vcfg["automatico"], "VIDEO[\"automatico\"] está desligado"),
                (vcfg["api_key"], "falta VIDEO[\"api_key\"]"),
                (ecfg["automatico"], "YOUTUBE[\"automatico\"] está desligado"),
                (ecfg["client_id"] and ecfg["client_secret"],
                 "falta YOUTUBE[\"client_id\"] ou [\"client_secret\"]")):
            if not ok:
                raise ErroProducao(f"{falta} no config.py")
        arq = roteiros.SAIDA_DIR / item["dados"]["arquivo"]
        if not arq.exists():
            raise ErroProducao(f"o arquivo {arq.name} não existe mais")
        rot = json.loads(arq.read_text(encoding="utf-8"))
        nome = apresentadoras.voz(rot, vcfg["voz"])
        base = f"{arq.stem}--{roteiros.slug(nome)}"
        txt = arq.parent / "audio" / f"{base}.txt"
        ficha = arq.parent / "video" / f"{base}--youtube.json"
        enviador = envio.Enviador(ecfg, g)
        enviador.conferir_canal()   # canal errado: para antes de gastar

        est = envio.ler_estado(ficha)
        # já enviado, ou parado no meio do envio: refazer o vídeo criaria
        # outro arquivo, e o programa poderia mandar dois
        if not (est.get("video_id") or est.get("sessao")):
            self._gravar_aprovado(g, item, arq, rot, nome, txt, ficha, est)
            self.etapa(item, "Gravando a voz")
            nar = narracao.Narrador(ncfg, g)
            nar.narrar_aprovado(arq, rot, nome)
            nar.mostrar_saldo()
            self.etapa(item, "Fazendo o vídeo")
            prod = video.Produtor(vcfg, g)
            if not prod.produzir(arq):
                raise ErroProducao(prod.falha)
        item["dados"]["enviando"] = True    # daqui em diante o texto trava
        self.etapa(item, "Enviando ao YouTube")
        return self._publicar(enviador, arq, ficha)

    def _publicar(self, enviador, arq: Path, ficha: Path) -> tuple:
        if not enviador.produzir(arq, publico=True):
            raise ErroProducao(enviador.falha)
        est = envio.ler_estado(ficha)
        avisos = []
        if enviador.ficou and enviador.ficou != "public":
            avisos.append("O YouTube não deixou o vídeo público (situação: "
                          f"{enviador.ficou}). Mude no Studio: "
                          + envio.studio(est["video_id"]))
            self._log(f"ALERTA: produção: {avisos[-1]}")
        if not est.get("capa_enviada"):
            avisos.append(f"{FALTA_CAPA}: o programa tenta de novo sozinho, "
                          "por um dia.")
        return (f"https://youtu.be/{est['video_id']}",
                " ".join(sorted(avisos)))

    def _gravar_aprovado(self, g, item: dict, arq: Path, rot: dict, nome: str,
                         txt: Path, ficha: Path, est: dict) -> None:
        """Deixa nos arquivos o que ele aprovou, com a data de hoje na fala."""
        hoje = g.agora()
        antes = item["dados"].get("gravado") or {}
        # nova tentativa do mesmo texto no mesmo dia, ou logo depois: mantém a
        # data, para não pagar outra vez a voz e o avatar
        if (antes.get("texto") == item["texto"] and txt.exists()
                and time.time() - antes["quando"] < 86400):
            dia = datetime.fromisoformat(antes["dia"])
        else:
            dia = hoje
            item["dados"]["gravado"] = {
                "texto": item["texto"], "dia": hoje.isoformat(
                    timespec="seconds"), "quando": time.time()}
        texto = trocar_data(item["texto"], dia)
        txt.parent.mkdir(exist_ok=True)
        txt.write_text(texto.strip() + "\n", encoding="utf-8")
        rot["titulo"], rot["gravado_em"] = item["titulo"], dia.isoformat(
            timespec="seconds")
        parte = arq.with_suffix(".part")
        parte.write_text(json.dumps(rot, ensure_ascii=False, indent=1),
                         encoding="utf-8")
        parte.replace(arq)
        if est.get("titulo") not in (None, item["titulo"]):
            est["titulo"] = item["titulo"]      # editado depois de uma falha
            envio.gravar({"arq": ficha, "est": est})

    def capas_que_faltam(self) -> None:
        """A capa só entra depois que o YouTube processa o vídeo."""
        for i in fila.listar(("publicado",), TIPO, limite=30):
            if (FALTA_CAPA not in i["aviso"]
                    or time.time() - i["mudou"] > VALIDADE_CAPA
                    or time.time() - self._capas.get(i["id"], i["mudou"])
                    < ESPERA_CAPA):
                continue
            self._capas[i["id"]] = time.time()
            arq = roteiros.SAIDA_DIR / i["dados"]["arquivo"]
            rot = json.loads(arq.read_text(encoding="utf-8"))
            nome = apresentadoras.voz(rot, video.configuracao()["voz"])
            ficha = (arq.parent / "video"
                     / f"{arq.stem}--{roteiros.slug(nome)}--youtube.json")
            enviador = envio.Enviador(envio.configuracao(),
                                      self.novo_gerador())
            _, aviso = self._publicar(enviador, arq, ficha)
            if FALTA_CAPA not in aviso:
                fila.mudar(i["id"], ("publicado",), aviso=aviso)


def trocar_data(texto: str, dia: datetime) -> str:
    """"Hoje é dia X" precisa ser o dia da gravação, não o do roteiro."""
    return re.sub(r"(hoje é (?:dia )?)\d{1,2}º? de [a-zç]+ de \d{4}",
                  lambda m: m[1] + roteiros.data_por_extenso(dia), texto,
                  flags=re.I)
