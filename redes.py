# -*- coding: utf-8 -*-
"""Publicação dos vídeos da Sibila no Instagram, no TikTok e no X.

Instagram e TikTok vão pela Ayrshare; o X vai direto (x_direto.py), e o
problema de um não segura o outro.

Vem depois do envio.py. O vídeo só sai com o aval do Ricardo, de um jeito ou
de outro:
  - REDES["automatico"] = True (padrão): tornar o vídeo público no YouTube é
    o aval, e o programa em execução publica nas redes em alguns minutos;
  - com False, só sai com o comando "publicar".

Travas contra publicar nas redes do canal principal, conferidas antes de todo
envio: sem a chave do perfil do ANCAPSI, nada sai pela Ayrshare (ela usaria o
perfil principal); a conta ligada em cada rede tem de ser a de REDES["contas"]; e
ela não pode ser a mesma do perfil do canal principal. Rede ainda não ligada
é pulada, sem impedir as outras.

Saída: roteiros/AAAA-MM-DD/video/<roteiro>--<voz>--redes.json, com a situação
em cada rede. "enviando" é gravado ANTES do pedido: se a resposta se perder,
o programa não repete sozinho, para não publicar duas vezes.

Comandos (sem número, valem para todos os roteiros do último dia):
  python redes.py autorizar     uma vez só: liga o programa à conta do X
  python redes.py conferir      mostra as contas ligadas; não publica nada
  python redes.py preparar 1    mostra os textos, sem publicar
  python redes.py publicar 1    publica; o que já saiu não repete
  python redes.py publicar 1 --rede x --de-novo    só no X, inclusive o pulado
"""
import argparse
import json
import sys
import time
from pathlib import Path

import apresentadoras
import ayr_resposta
import envio
import roteiros
import video
import x_direto

API = "https://api.ayrshare.com/api"
TRAVA_FILE = roteiros.SAIDA_DIR / "redes.lock"
INICIO_FILE = roteiros.SAIDA_DIR / "redes_inicio.json"
NOMES = {"instagram": "Instagram", "tiktok": "TikTok", "x": "X"}
NA_AYRSHARE = {"instagram": "instagram", "tiktok": "tiktok"}
OPCOES = {"instagram": "instagramOptions", "tiktok": "tikTokOptions"}
# segundos aceitos por cada rede; no X, é o limite da conta sem Premium
MAXIMO = {"instagram": 900, "tiktok": 600, "x": 1200}
LETRAS = {"instagram": 2200, "tiktok": 2200, "x": 280}
VALIDADE = 7 * 86400            # vídeo mais antigo que isso não sai sozinho
ESPERA_TIKTOK = 5 * 60

PADROES = {
    "api_key": "",              # vazio = AYRSHARE_API_KEY
    "profile_key": "",          # perfil do ANCAPSI; vazio = desligado
    # @ do ANCAPSI em cada rede; rede sem @ fica de fora
    "contas": {"instagram": "", "tiktok": "", "x": ""},
    "automatico": True,         # ficar público no YouTube é o aval
    "x_client_id": "",          # app do X (OAuth 2.0), em console.x.com
    "x_client_secret": "",
    "hashtags": ["#noticias", "#politica", "#economia", "#libertarianismo",
                 "#ancapsi"],   # o Instagram aceita até 5
}


class ErroRedes(Exception):
    pass


class RespostaPerdida(Exception):
    """O pedido pode ter sido atendido; repetir poderia duplicar o post."""


def configuracao() -> dict:
    import config
    dele = getattr(config, "REDES", None) or {}
    cfg = {**PADROES, **dele}
    cfg["contas"] = {**PADROES["contas"], **(dele.get("contas") or {})}
    cfg["api_key"] = cfg["api_key"] or getattr(config, "AYRSHARE_API_KEY", "")
    # só para comparar: nada é publicado com estas
    cfg["principal_api_key"] = getattr(config, "AYRSHARE_API_KEY", "")
    cfg["principal_profile_key"] = getattr(config, "AYRSHARE_PROFILE_KEY", "")
    # o Access Token do OAuth 1.0a começa com o número da conta
    cfg["principal_x_id"] = str(
        getattr(config, "X_ACCESS_TOKEN", "") or "").split("-")[0]
    return cfg


def arroba(nome) -> str:
    return str(nome or "").strip().lower().lstrip("@")


class Publicador:
    def __init__(self, cfg: dict, gerador):
        self.cfg, self.g = cfg, gerador
        self._faltam = None     # {rede: motivo}, depois de conferir
        self._erro_conta = None
        self.x = x_direto.ClienteX(
            cfg["x_client_id"], cfg["x_client_secret"], cfg["contas"].get("x"),
            cfg.get("principal_x_id", ""), self.p)

    def p(self, msg: str) -> None:
        for linha in str(msg).splitlines() or [""]:
            self.g._log(f"[redes] {linha}")

    def redes(self) -> list:
        return [r for r in NOMES if arroba(self.cfg["contas"].get(r))]

    # ------------------------------ AYRSHARE ---------------------------

    def cabecalho(self) -> dict:
        # nunca montar sem o perfil: a Ayrshare cairia no perfil principal
        perfil = str(self.cfg["profile_key"] or "").strip()
        if not perfil:
            raise ErroRedes("falta REDES[\"profile_key\"] no config.py: sem a "
                            "chave do perfil do ANCAPSI, nada é publicado")
        if perfil == str(self.cfg.get("principal_profile_key") or "").strip():
            raise ErroRedes("REDES[\"profile_key\"] é a chave do canal "
                            "principal; use a do perfil do ANCAPSI")
        if not self.cfg["api_key"]:
            raise ErroRedes("falta AYRSHARE_API_KEY no config.py")
        return {"Authorization": f"Bearer {self.cfg['api_key']}",
                "Profile-Key": perfil}

    def _ler(self, url: str, cab: dict, **kw) -> dict:
        """GET, que pode ser repetido sem risco."""
        import requests
        for tentativa in (1, 2, 3):
            try:
                r = requests.get(url, headers=cab, timeout=60, **kw)
            except (requests.ConnectionError, requests.Timeout) as e:
                falha = f"sem conexão ({type(e).__name__})"
            else:
                if r.ok:
                    return r.json()
                falha = f"HTTP {r.status_code}: {r.text[:300]}"
                if r.status_code < 500 and r.status_code != 429:
                    break
            if tentativa < 3:
                time.sleep(10 * tentativa)
        raise ErroRedes(f"Ayrshare: {falha}")

    def _contas(self, cab: dict) -> dict:
        achadas = {}
        for c in self._ler(f"{API}/user", cab).get("displayNames") or []:
            for rede, nome in NA_AYRSHARE.items():
                if c.get("platform") == nome:
                    achadas[rede] = arroba(c.get("username"))
        return achadas

    def conferir_contas(self) -> dict:
        """Trava contra publicar nas redes do canal principal (Ayrshare).
        Conta errada impede as duas; devolve as redes ainda não ligadas."""
        if self._erro_conta:
            raise self._erro_conta
        if self._faltam is None:
            try:
                self._faltam = self._conferir_ayrshare()
            except ErroRedes as e:
                self._erro_conta = e
                raise
        return self._faltam

    def _conferir_ayrshare(self) -> dict:
        redes = [r for r in self.redes() if r in NA_AYRSHARE]
        if not redes:
            return {}
        cab = self.cabecalho()
        dele = self._contas(cab)
        principal = {}
        if self.cfg.get("principal_api_key"):
            cp = {"Authorization": f"Bearer {self.cfg['principal_api_key']}"}
            if self.cfg.get("principal_profile_key"):
                cp["Profile-Key"] = self.cfg["principal_profile_key"]
            principal = self._contas(cp)
        faltam = {}
        for rede in redes:
            certo, ligado = arroba(self.cfg["contas"][rede]), dele.get(rede)
            if not ligado:
                faltam[rede] = "conta não ligada no perfil da Ayrshare"
                self.p(f"  {NOMES[rede]}: {faltam[rede]}")
                continue
            if ligado != certo:
                raise ErroRedes(f"no {NOMES[rede]}, o perfil da Ayrshare está "
                                f"ligado a @{ligado}, e não a @{certo}")
            if ligado == principal.get(rede):
                raise ErroRedes(f"@{ligado} no {NOMES[rede]} é a conta do "
                                "canal principal")
            self.p(f"  {NOMES[rede]}: @{ligado}")
        return faltam

    def conferir_x(self) -> str:
        """Motivo para não usar o X, ou vazio. Não gasta créditos."""
        try:
            self.p(f"  X: @{self.x.conferir()}, direto")
            return ""
        except x_direto.ErroX as e:
            self.p(f"  X: {e}")
            return str(e)

    def subir(self, arq: Path, tipo: str) -> str:
        """Põe o arquivo na Ayrshare e devolve o endereço dele."""
        import requests
        r = self._ler(f"{API}/media/uploadUrl", self.cabecalho(),
                      params={"contentType": tipo, "fileName": arq.name})
        with arq.open("rb") as f:
            r2 = requests.put(r["uploadUrl"], data=f, timeout=3600,
                              headers={"Content-Type": tipo})
        if not r2.ok:
            raise ErroRedes(f"o envio de {arq.name} falhou: HTTP "
                            f"{r2.status_code}")
        return r["accessUrl"]

    # ------------------------------- TEXTOS ----------------------------

    def planejar(self, arq: Path) -> dict:
        rot = json.loads(arq.read_text(encoding="utf-8"))
        voz = roteiros.slug(apresentadoras.voz(
            rot, video.configuracao()["voz"]))
        base, pasta = f"{arq.stem}--{voz}", arq.parent / "video"
        plano = {"base": base, "pasta": pasta, "mp4": pasta / f"{base}.mp4",
                 "capa": pasta / f"{base}--capa.jpg",
                 "capa_redes": pasta / f"{base}--capa-redes.jpg",
                 "arq": pasta / f"{base}--redes.json",
                 "rot": rot}
        if not plano["mp4"].exists():
            raise ErroRedes(f"falta o vídeo {plano['mp4'].name}")
        yt = pasta / f"{base}--youtube.json"
        plano["yt"] = (json.loads(yt.read_text(encoding="utf-8"))
                       if yt.exists() else {})
        plano["est"] = {}
        if plano["arq"].exists():
            try:                # ilegível: parar, para não publicar em dobro
                plano["est"] = json.loads(
                    plano["arq"].read_text(encoding="utf-8"))
            except ValueError:
                raise ErroRedes(f"{plano['arq'].name} está ilegível; corrija, "
                                "ou apague se nada foi publicado")
        plano["est"].setdefault("redes", {})
        return plano

    def texto(self, plano: dict, rede: str) -> str:
        titulo = (plano.get("titulo") or plano["yt"].get("titulo")
                  or envio.sem_sinais(plano["rot"]["titulo"]))
        limite = LETRAS[rede]
        if rede == "x":         # sem link: post com link custa bem mais
            return envio.encurtar(titulo, limite)
        aviso = apresentadoras.aviso_ia(plano["rot"],
                                        envio.configuracao()["aviso_ia"])
        # logo abaixo do título: o texto nunca é cortado, só os créditos têm
        # versão curta
        satira = apresentadoras.aviso_satira(plano["rot"])
        hashtags = " ".join(self.cfg["hashtags"][:5])
        for creditos in self.creditos(plano):
            tudo = "\n\n".join(b for b in (titulo, satira, creditos, aviso,
                                           hashtags) if b)
            if len(tudo) <= limite:
                return tudo
        raise ErroRedes(f"os créditos das imagens não cabem no texto do "
                        f"{NOMES[rede]}")

    def creditos(self, plano: dict) -> list:
        """Os créditos das fotos, do mais completo ao mais curto; vai o
        primeiro que couber. A licença exige o crédito: autor e licença nunca
        saem, e o que for cortado fica a um link de distância."""
        cheios = envio.Enviador.creditos(None, plano)
        if not cheios:
            return [""]
        dados = json.loads((plano["pasta"] / f"{plano['base']}--imagens.json")
                           .read_text(encoding="utf-8"))
        # "Foto de arquivo: Autor (CC BY 4.0)" -> "Autor (CC BY 4.0)"
        autores = {str(c["fonte"]).strip(): c["credito"].split(": ", 1)[-1]
                   for c in dados.get("cenas") or []
                   if c.get("fonte") and c.get("credito")}
        # crédito escrito à mão não tem versão curta: vai inteiro
        com_link = [f"{autores[c]}: {c.split()[-1]}" if c in autores else c
                    for c in cheios]
        opcoes = ["Imagens:\n" + "\n".join(cheios),
                  "Imagens (recortadas):\n" + "\n".join(com_link)]
        # sem os links, só se a lista completa estiver na descrição do YouTube
        if plano["yt"].get("video_id"):
            nomes = list(dict.fromkeys(autores.get(c, c) for c in cheios))
            opcoes.append(
                "Imagens (recortadas): " + "; ".join(nomes)
                + ".\nTítulo e link de cada uma na descrição do vídeo: "
                f"https://youtu.be/{plano['yt']['video_id']}")
        return opcoes

    # ------------------------------ PUBLICAR ---------------------------

    def _corpo(self, plano: dict, rede: str, url: str,
               capa: str) -> dict:
        op = {"isAIGenerated": True}
        if capa:
            op["thumbNail"] = capa
        if rede == "instagram":
            op["shareReelsFeed"] = True
        else:
            op["visibility"] = "public"
        return {"post": self.texto(plano, rede),
                "platforms": [NA_AYRSHARE[rede]], "mediaUrls": [url],
                "isVideo": True, OPCOES[rede]: op}

    def _postar(self, rede: str, corpo: dict) -> dict:
        import requests
        cab = self.cabecalho()
        try:                    # sem repetição automática, de propósito
            r = requests.post(f"{API}/post", json=corpo, headers=cab,
                              timeout=600)
        except requests.RequestException as e:
            raise RespostaPerdida(type(e).__name__)
        try:
            j = r.json()
        except ValueError:
            j = None
        if not isinstance(j, dict):
            raise RespostaPerdida(f"HTTP {r.status_code}, resposta ilegível")
        res = ayr_resposta.ler(j)
        posts = [x for x in res["postIds"]
                 if x.get("platform") == NA_AYRSHARE[rede]
                 and x.get("status") == "success"]
        if posts:
            return {"ayrshare_id": res["id"], "id": posts[0].get("id"),
                    "url": posts[0].get("postUrl") or ""}
        if res["errors"]:
            raise ErroRedes("; ".join(str(e["message"])
                                      for e in res["errors"])[:400])
        self.p(f"  resposta da Ayrshare: {ayr_resposta.para_log(j)}")
        raise RespostaPerdida(f"HTTP {r.status_code}, resposta inesperada")

    def _acompanhar(self, feito: dict) -> None:
        """O TikTok responde antes de terminar; espera o resultado."""
        inicio = time.time()
        while feito.get("id") == "pending":
            if time.time() - inicio > ESPERA_TIKTOK:
                self.p("  o TikTok ainda está processando; confira no "
                       "aplicativo")
                return
            time.sleep(30)
            try:
                j = self._ler(f"{API}/post/{feito['ayrshare_id']}",
                              self.cabecalho())
            except ErroRedes as e:
                self.p(f"  não consegui acompanhar o TikTok: {e}")
                return
            for x in ayr_resposta.ler(j)["postIds"]:
                if x.get("platform") == "tiktok":
                    feito.update(id=x.get("id"), url=x.get("postUrl") or "")
        if feito.get("id") == "failed":
            raise ErroRedes("o TikTok recusou o vídeo ao processar")

    def _postar_x(self, plano: dict, texto: str) -> dict:
        """Sobe e publica no X. "enviando" só é gravado na hora do post:
        queda durante a subida do arquivo não deixa dúvida."""
        est = plano["est"]["redes"]
        antes = est.get("x") or {}
        try:
            if antes.get("situacao") == "enviando":
                # ficou na dúvida da outra vez: pode já estar na conta
                feito = self.x.procurar(antes.get("texto") or texto, VALIDADE)
                if feito:
                    self.p("  X: já estava publicado")
                    return feito
            midia = self.x.subir(plano["mp4"], "video/mp4", "tweet_video")
            est["x"] = {"situacao": "enviando", "texto": texto}
            envio.gravar(plano)     # daqui em diante, cair não duplica
            return self.x.postar(texto, midia)
        except x_direto.ErroX as e:
            raise ErroRedes(str(e))
        except x_direto.SemConfirmacao as e:
            raise RespostaPerdida(str(e))

    def pendentes(self, plano: dict, de_novo: bool = False) -> list:
        """Redes em que o vídeo ainda não foi tentado; com de_novo, também as
        que não saíram. Publicado nunca repete."""
        est = plano["est"]["redes"]
        return [r for r in self.redes() if r not in est or
                (de_novo and est[r]["situacao"] != "publicado")]

    def publicar(self, plano: dict, de_novo: bool = False,
                 so: str = "") -> bool:
        if not self.redes():
            raise ErroRedes("preencha REDES[\"contas\"] no config.py com o @ "
                            "do ANCAPSI em cada rede")
        if so and so not in self.redes():
            raise ErroRedes(f"falta o @ do {NOMES[so]} em REDES[\"contas\"], "
                            "no config.py")
        redes = [so] if so else self.redes()
        est = plano["est"]["redes"]
        fazer = [r for r in self.pendentes(plano, de_novo) if r in redes]
        for rede in redes:
            if rede not in fazer:
                e = est[rede]
                self.p(f"  {NOMES[rede]}: {e['situacao']} "
                       f"{e.get('url') or e.get('motivo') or ''}".rstrip())
        dura = video.segundos(plano["mp4"]) if fazer else 0
        feitas = []
        try:
            # o X primeiro: problema na Ayrshare não o segura
            if "x" in fazer:
                feitas += self._publicar_em(plano, ["x"], dura,
                                            {"x": self.conferir_x()})
            resto = [r for r in fazer if r != "x"]
            if resto:
                feitas += self._publicar_em(plano, resto, dura,
                                            self.conferir_contas())
        finally:
            self._avisar(plano, feitas)
        return all(est[r]["situacao"] in ("publicado", "pulado")
                   for r in redes)

    def _publicar_em(self, plano: dict, fazer: list, dura: float,
                     faltam: dict) -> list:
        """Publica e devolve as redes tentadas."""
        est = plano["est"]["redes"]
        for rede in list(fazer):
            motivo = faltam.get(rede)
            if not motivo and dura > MAXIMO[rede]:
                motivo = (f"o vídeo tem {dura:.0f}s e o limite é de "
                          f"{MAXIMO[rede]}s")
            if motivo:
                est[rede] = {"situacao": "pulado", "motivo": motivo}
                self.p(f"  {NOMES[rede]}: pulado, {motivo}")
                fazer.remove(rede)
        envio.gravar(plano)
        if not fazer:
            return []
        # erro de texto aparece antes de subir
        textos = {rede: self.texto(plano, rede) for rede in fazer}
        self.p(f"  subindo {plano['mp4'].name}, "
               f"{plano['mp4'].stat().st_size / 1048576:.0f} MB")
        if "x" not in fazer:
            url = self.subir(plano["mp4"], "video/mp4")
            capa = self._subir_capa(plano)
        for rede in fazer:
            try:
                if rede == "x":
                    feito = self._postar_x(plano, textos[rede])
                else:
                    est[rede] = {"situacao": "enviando"}
                    envio.gravar(plano)     # daqui em diante, cair não duplica
                    feito = self._postar(rede, self._corpo(plano, rede, url,
                                                           capa))
                est[rede] = {"situacao": "publicado", **feito,
                             "em": time.strftime("%Y-%m-%d %H:%M")}
                envio.gravar(plano)
                if rede == "tiktok":
                    self._acompanhar(est[rede])
                self.p(f"  {NOMES[rede]}: PUBLICADO {est[rede]['url']}")
            except ErroRedes as e:
                est[rede] = {"situacao": "falhou", "motivo": str(e)}
                self.g._log(f"ERRO nas redes: {NOMES[rede]}: {e}")
            except RespostaPerdida as e:
                est[rede]["motivo"] = f"sem resposta ({e})"
                self.g._log(f"ERRO nas redes: {NOMES[rede]} não confirmou a "
                            f"publicação ({e}). Veja na conta se o vídeo saiu "
                            "antes de repetir com --de-novo")
            envio.gravar(plano)
        return fazer

    def _subir_capa(self, plano: dict) -> str:
        """Sem capa, a rede usa o primeiro quadro: não impede o vídeo."""
        capa, redes = plano["capa"], plano["capa_redes"]
        try:
            # a versão com a frase mais alta, se a capa não foi trocada à mão
            feita = plano["yt"].get("capa_feita") or {}
            if (redes.exists()
                    and feita.get("tamanho") == capa.stat().st_size):
                capa = redes
            # o Instagram só aceita JPEG, e a capa pode ter sido trocada
            if capa.read_bytes()[:2] != b"\xff\xd8":
                raise ErroRedes("não é JPEG")
            return self.subir(capa, "image/jpeg")
        except Exception as e:      # noqa: BLE001
            self.p(f"  AVISO: sem a capa ({e})")
            return ""

    def _avisar(self, plano: dict, fazer: list) -> None:
        linhas = []
        for rede in fazer:
            e = plano["est"]["redes"][rede]
            linhas.append(f"{NOMES[rede]}: {e['situacao']} "
                          f"{e.get('url') or e.get('motivo') or ''}".rstrip())
        if linhas:
            titulo = plano["yt"].get("titulo") or plano["rot"]["titulo"]
            self.g._notify(f"{apresentadoras.nome_curto(plano['rot'])} nas "
                           f"redes: {titulo[:80]}",
                           "\n".join(linhas))

    # ----------------------------- EXECUÇÃO ----------------------------

    def produzir(self, arq: Path, acao: str, de_novo: bool = False,
                 so: str = "") -> bool:
        """acao: preparar ou publicar. Nunca levanta exceção."""
        try:
            self.p("-" * 60)
            self.p(f"REDES: {arq.stem}")
            plano = self.planejar(arq)
            if acao == "publicar":
                return self.publicar(plano, de_novo, so)
            for rede in self.redes() or list(NOMES):
                self.p(f"  --- {NOMES[rede]}")
                self.p(self.texto(plano, rede))
            return True
        except Exception as e:      # noqa: BLE001 — não pode afetar o resto
            self.g._log(f"ERRO nas redes: {arq.stem}: "
                        + (str(e) if isinstance(e, (
                            ErroRedes, envio.ErroEnvio, video.ErroVideo))
                           else f"{type(e).__name__}: {e}"))
            return False

    def aprovados(self) -> list:
        """Vídeos que o Ricardo tornou públicos no YouTube e ainda não foram
        às redes. Devolve [(roteiro, título atual no YouTube)]."""
        # o que já estava no canal quando isto foi ligado não sai sozinho
        try:
            inicio = json.loads(INICIO_FILE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            inicio = {"desde": time.strftime("%Y-%m-%d %H:%M")}
            INICIO_FILE.write_text(json.dumps(inicio), encoding="utf-8")
        velho = time.strftime("%Y-%m-%d %H:%M",
                              time.localtime(time.time() - VALIDADE))
        desde, espera = max(inicio["desde"], velho), {}
        for arq in roteiros.SAIDA_DIR.glob("*/*.json"):
            if arq.parent.name < velho[:10]:
                continue
            try:
                plano = self.planejar(arq)
            except ErroRedes:
                continue        # ainda sem vídeo
            yt = plano["yt"]
            # vídeo refeito: o que está público é o antigo, não este arquivo
            if (yt.get("video_id") and yt.get("enviado_em", "") >= desde
                    and not envio.refeito({**plano, "est": yt})
                    and self.pendentes(plano)):
                espera[yt["video_id"]] = arq
        if not espera:
            return []
        e = envio.Enviador(envio.configuracao(), self.g)
        ids, itens = list(espera), []
        for i in range(0, len(ids), 50):    # o YouTube aceita 50 por pedido
            itens += e.api("GET", f"{envio.API}/videos", params={
                "part": "snippet,status", "id": ",".join(ids[i:i + 50])}
                ).json().get("items") or []
        return [(espera[i["id"]], i["snippet"]["title"]) for i in itens
                if i["status"].get("privacyStatus") == "public"]


# ------------------------------- FUNÇÕES -------------------------------

def ligado(cfg: dict) -> bool:
    x = cfg["contas"].get("x") and cfg["x_client_id"]
    return bool(cfg["automatico"] and (cfg["profile_key"] or x))


def verificar(gerador) -> None:
    """Chamado de tempos em tempos pelo ancapsi.py."""
    cfg = configuracao()
    if not ligado(cfg):
        INICIO_FILE.unlink(missing_ok=True)     # ao religar, conta de novo
        return
    roteiros.SAIDA_DIR.mkdir(exist_ok=True)
    pub = Publicador(cfg, gerador)
    with roteiros.trava(TRAVA_FILE) as livre:
        if not livre:
            return
        aprovados, falhas = pub.aprovados(), []
        for arq, titulo in aprovados:
            pub.p("-" * 60)
            pub.p(f"REDES: {arq.stem} ficou público no YouTube")
            try:        # um vídeo com problema não segura os outros
                plano = pub.planejar(arq)
                plano["titulo"] = titulo    # pode ter sido mudado no Studio
                pub.publicar(plano)
            except Exception as e:      # noqa: BLE001
                pub.p(f"  FALHOU: {e}")
                # conta errada na Ayrshare vale para todos: avisa uma vez só
                falhas.append(str(e) if e is pub._erro_conta
                              else f"{arq.stem}: {e}")
        if falhas:
            raise ErroRedes("; ".join(dict.fromkeys(falhas)))


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Vídeos da Sibila no Instagram, TikTok e X",
        epilog="Sem número, vale para todos os roteiros do último dia.")
    sub = ap.add_subparsers(dest="acao", required=True)
    sub.add_parser("autorizar", help="liga o programa à conta do X")
    sub.add_parser("conferir", help="mostra as contas; não publica nada")
    for nome, ajuda in (("preparar", "mostra os textos, sem publicar"),
                        ("publicar", "publica nas redes")):
        s = sub.add_parser(nome, help=ajuda)
        s.add_argument("roteiros", nargs="*",
                       help="número do roteiro no último dia, ou caminho")
        if nome == "publicar":
            s.add_argument("--de-novo", action="store_true",
                           help="repete nas redes em que não saiu")
            s.add_argument("--rede", choices=list(NOMES), default="",
                           help="publica só nesta rede")
    args = ap.parse_args()

    import ancapsi              # log, avisos e chaves do programa principal
    g = roteiros.Gerador(ancapsi.ROTEIROS, ancapsi.ANTHROPIC_API_KEY,
                         ancapsi.log, ancapsi.notify, ancapsi.CLOCK_UTC_OFFSET)
    pub = Publicador(configuracao(), g)
    try:
        if args.acao == "autorizar":
            pub.p(f"Autorização gravada: @{pub.x.autorizar()} no X. Nada foi "
                  "publicado.")
            return 0
        if args.acao == "conferir":
            if not pub.redes():
                raise ErroRedes("preencha REDES[\"contas\"] no config.py")
            falta_x = pub.conferir_x() if "x" in pub.redes() else ""
            faltam = dict(pub.conferir_contas())
            if falta_x:
                faltam["x"] = falta_x
            pub.p("Conferido. Nada foi publicado."
                  + (f" Ficam de fora: {', '.join(NOMES[r] for r in faltam)}"
                     if faltam else " Tudo certo."))
            return 0
        arqs = video.achar_roteiros(args.roteiros)
        if not arqs:
            pub.p("Nenhum roteiro em roteiros/.")
            return 1
        with roteiros.trava(TRAVA_FILE) as livre:
            if not livre:
                pub.p("O programa está publicando agora; tente depois.")
                return 1
            feitos = sum(pub.produzir(x, args.acao,
                                      getattr(args, "de_novo", False),
                                      getattr(args, "rede", ""))
                         for x in arqs)
        pub.p(f"FIM | {feitos} de {len(arqs)}")
        return 0 if feitos == len(arqs) else 1
    except (ErroRedes, video.ErroVideo, x_direto.ErroX) as x:
        pub.p(f"FALHOU: {x}")
        return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
