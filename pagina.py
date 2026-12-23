# -*- coding: utf-8 -*-
"""Foto da página de uma notícia, enquadrada a partir da manchete.

O --screenshot do navegador só fotografa o alto da página, onde muitos jornais
põem propaganda. Aqui o navegador é comandado pela porta de depuração dele
(Chrome DevTools Protocol): abre a página, espera a manchete aparecer, rola até
ela para as imagens carregarem e fotografa dali para baixo. Sem bibliotecas
novas: o WebSocket mínimo está no fim do arquivo.

Não esconde avisos nem propaganda e não disfarça o navegador. Se algo cobre a
manchete (assinatura, cookies, verificação de robô), a página não serve, e o
imagens.py usa o cartão com a manchete.

Com o Brave, que bloqueia propaganda, o perfil é fixo (brave_perfil/): as
listas de bloqueio são baixadas para dentro dele depois que o navegador abre, e
um perfil novo a cada foto nunca as teria.
"""
import base64
import http.client
import json
import os
import socket
import struct
import subprocess
import tempfile
import time
from pathlib import Path

LARGURA, ALTURA, ESCALA = 540, 1200, 2      # celular; a foto sai com 1080 px
RECORTE = 675                   # altura da foto, em pontos da página
MARGEM = 14                     # respiro acima da manchete
ESPERA_CARGA = 25               # segundos até a página terminar de carregar
ESPERA_MANCHETE = 12            # e, depois disso, até a manchete aparecer
ESPERA_LISTAS = 180             # na 1ª vez, até o Brave baixar as listas
# "Brave Ad Block Updater", na wiki Brave-Components do brave-browser
LISTAS_BRAVE = "iodkpdagapdfkphljnddpjlldadblomo"

# Acha a manchete: o título visível mais parecido com o que o jornal declara
# para compartilhamento (ou no <title>). Nada parecido = não é a matéria: erro,
# verificação de robô, nome do site. Posição em pontos.
ACHAR = r"""(() => {
  const meta = n => (document.querySelector(
    `meta[property="${n}"],meta[name="${n}"]`) || {}).content || "";
  const palavras = s => new Set((s || "").toLowerCase().normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "").match(/[a-z0-9]{3,}/g) || []);
  const publico = meta("og:title") || ESPERADO;
  const alvo = palavras(publico || document.title);
  let melhor = null;
  for (const e of document.querySelectorAll("h1,h2,[class*=title],[class*=headline]")) {
    const r = e.getBoundingClientRect(), t = (e.innerText || "").trim();
    const s = getComputedStyle(e);
    if (t.length < 15 || t.length > 300 || r.width < 150 || r.height < 18 ||
        s.visibility !== "visible" || +s.opacity === 0) continue;
    const p = palavras(t);
    let iguais = 0;
    for (const w of p) if (alvo.has(w)) iguais++;
    const comum = iguais / Math.max(p.size, alvo.size, 1);
    const h1 = e.tagName === "H1";
    // o h1 pode diferir um pouco do título de compartilhamento
    if (comum < (h1 && publico ? 0.2 : 0.5)) continue;
    const nota = comum + (h1 ? 0.3 : 0) + Math.min(parseFloat(s.fontSize), 60) / 300;
    if (!melhor || nota > melhor.nota) melhor = {nota, e, t};
  }
  const dados = {jornal: meta("og:site_name"), titulo: meta("og:title"),
                 data: meta("article:published_time"), achou: !!melhor};
  if (!melhor) return dados;
  if (ROLAR) melhor.e.scrollIntoView({block: "center", behavior: "instant"});
  const r = melhor.e.getBoundingClientRect();
  const x = Math.min(Math.max(r.left + Math.min(r.width, innerWidth) / 2, 5), innerWidth - 5);
  // o que está na frente da manchete, no meio e perto das pontas
  const cobre = [.2, .5, .8].filter(k => {
    const q = document.elementFromPoint(x, r.top + r.height * k);
    return !q || !(melhor.e.contains(q) || q.contains(melhor.e));
  }).length;
  // há foto da matéria no pedaço fotografado?
  const comFoto = [...document.images].some(i => {
    const q = i.getBoundingClientRect();
    return i.complete && i.naturalWidth > 100 && q.width > 200 &&
           q.height > 100 && q.bottom > r.bottom && q.top < r.top + 500;
  });
  return {...dados, comFoto, texto: melhor.t, topo: r.top + scrollY, altura: r.height,
          coberta: cobre >= 2, pagina: document.documentElement.scrollHeight};
})()"""


class ErroPagina(Exception):
    pass


def fotografar(navegador: str, url: str, fixo: Path = None,
               script: bool = True, titulo: str = "") -> tuple:
    """(png, dados): dados tem jornal, titulo e data declarados pela página.
    png é None quando a página não serve; dados["motivo"] diz por quê. "fixo"
    é a pasta do perfil do Brave; sem ela, o perfil é novo e descartado.
    Com script=False a página abre sem JavaScript. "titulo" é a manchete já
    conhecida, para conferir quando a página não declarar a dela."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        perfil = fixo or Path(tmp) / "perfil"
        perfil.mkdir(parents=True, exist_ok=True)
        # a porta da vez anterior enganaria a leitura
        (perfil / "DevToolsActivePort").unlink(missing_ok=True)
        proc = subprocess.Popen(
            [navegador, "--headless=new", "--remote-debugging-port=0",
             f"--user-data-dir={perfil}", f"--window-size={LARGURA},{ALTURA}",
             "--hide-scrollbars", "--mute-audio", "--no-first-run",
             "--disk-cache-size=50000000",
             "--disable-extensions", "--lang=pt-BR", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS",
                                  0))
        aba = None
        try:
            aba = Aba(porta(perfil, proc))
            if fixo:
                limite = time.time() + ESPERA_LISTAS
                while not tem_listas(perfil) and time.time() < limite:
                    time.sleep(2)
                time.sleep(4)       # as listas ainda vão para a memória
            return _fotografar(aba, url, script, titulo)
        except (OSError, http.client.HTTPException, ValueError, KeyError,
                StopIteration) as e:
            raise ErroPagina(f"o navegador falhou ({type(e).__name__}: {e})")
        finally:
            fechar(aba, proc)


def _fotografar(aba, url: str, script: bool, titulo: str) -> tuple:
    achar = ACHAR.replace("ESPERADO", json.dumps(titulo))
    aba.pedir("Page.enable")
    aba.pedir("Network.enable")
    aba.pedir("Emulation.setDeviceMetricsOverride", width=LARGURA,
              height=ALTURA, deviceScaleFactor=ESCALA, mobile=False)
    if not script:              # vale só para a página; ACHAR continua rodando
        aba.pedir("Emulation.setScriptExecutionDisabled", value=True)
    r = aba.pedir("Page.navigate", url=url)
    if r.get("errorText"):
        return None, {"motivo": f"não abriu: {r['errorText']}"}
    aba.quadro = r["frameId"]
    aba.esperar("Page.loadEventFired", ESPERA_CARGA)
    # sem script, o que não veio no HTML não vai aparecer depois
    limite = time.time() + (ESPERA_MANCHETE if script else 2)
    while True:
        d = aba.avaliar(achar.replace("ROLAR", "false"))
        if d.get("achou") and aba.status() < 400 or time.time() > limite:
            break
        time.sleep(1)
    if aba.status() >= 400:
        return None, {**d, "motivo": f"o site respondeu com erro ou bloqueio "
                                     f"(HTTP {aba.status()})"}
    if not d.get("achou"):
        return None, {**d, "motivo": "a manchete não apareceu (página em "
                                     "branco, bloqueio ou erro)"}
    # rolar faz carregar a foto da matéria e aparecer o aviso de assinatura
    aba.avaliar(achar.replace("ROLAR", "true"))
    time.sleep(3)
    d = aba.avaliar(achar.replace("ROLAR", "true"))
    if not d.get("achou"):
        return None, {**d, "motivo": "a manchete sumiu depois de carregar"}
    if d["coberta"]:
        return None, {**d, "motivo": "um aviso cobre a manchete"}
    if d["altura"] > RECORTE - 2 * MARGEM:
        return None, {**d, "motivo": "a manchete não cabe na tela"}
    foto = aba.pedir("Page.captureScreenshot", format="png",
                     captureBeyondViewport=True, clip={
                         "x": 0, "y": max(d["topo"] - MARGEM, 0),
                         "width": LARGURA, "height": RECORTE, "scale": 1})
    return base64.b64decode(foto["data"]), d


def tem_listas(perfil: Path) -> bool:
    return any((perfil / LISTAS_BRAVE).glob("*/*"))


def porta(perfil: Path, proc) -> int:
    """O navegador escolhe uma porta livre e anota no perfil dele."""
    arq, limite = perfil / "DevToolsActivePort", time.time() + 30
    while time.time() < limite:
        try:
            return int(arq.read_text().split()[0])
        except (OSError, ValueError, IndexError):
            time.sleep(0.2)
        if proc.poll() not in (None, 0):
            break
    raise ErroPagina("o navegador não iniciou")


def fechar(aba, proc) -> None:
    try:
        if aba:
            aba.pedir("Browser.close")
    except (OSError, ValueError, ErroPagina):
        pass
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    if aba:
        aba.s.close()


class Aba:
    """Conversa com uma aba do navegador, por WebSocket local."""

    def __init__(self, porta_: int):
        c = http.client.HTTPConnection("127.0.0.1", porta_, timeout=10)
        c.request("GET", "/json/list")
        alvo = next(x for x in json.loads(c.getresponse().read())
                    if x["type"] == "page")
        c.close()
        caminho = "/" + alvo["webSocketDebuggerUrl"].split("/", 3)[3]
        self.n, self.eventos = 0, set()
        self.quadro, self.respostas = None, {}  # quadro: último status HTTP
        self.s = socket.create_connection(("127.0.0.1", porta_), timeout=60)
        chave = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET {caminho} HTTP/1.1\r\nHost: 127.0.0.1:{porta_}"
                        "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {chave}\r\n"
                        "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        self.f = self.s.makefile("rb")
        if b" 101 " not in self.f.readline():
            raise ErroPagina("o navegador recusou o comando")
        while self.f.readline().strip():
            pass

    def _enviar(self, dados: bytes, tipo: int = 1) -> None:
        n, mascara = len(dados), os.urandom(4)
        tam = (struct.pack("!B", 128 | n) if n < 126 else
               struct.pack("!BH", 254, n) if n < 65536 else
               struct.pack("!BQ", 255, n))
        self.s.sendall(bytes([128 | tipo]) + tam + mascara + bytes(
            b ^ mascara[i % 4] for i, b in enumerate(dados)))

    def _receber(self) -> dict:
        inteiro = b""
        while True:
            a, b = self._ler(2)
            n = b & 127
            if n == 126:
                n = struct.unpack("!H", self._ler(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._ler(8))[0]
            dados, tipo = self._ler(n), a & 15
            if tipo == 9:           # ping
                self._enviar(dados, 10)
            elif tipo == 8:
                raise ErroPagina("o navegador fechou a conexão")
            elif tipo < 3:
                inteiro += dados
                if a & 128:
                    return json.loads(inteiro)

    def _ler(self, n: int) -> bytes:
        dados = self.f.read(n)
        if len(dados) != n:
            raise ErroPagina("a conexão com o navegador caiu")
        return dados

    def pedir(self, metodo: str, **params) -> dict:
        self.n += 1
        self._enviar(json.dumps({"id": self.n, "method": metodo,
                                 "params": params}).encode())
        while True:
            m = self._receber()
            if m.get("id") == self.n:
                if "error" in m:
                    raise ErroPagina(f"{metodo}: {m['error'].get('message')}")
                return m["result"]
            self.eventos.add(m.get("method"))
            p = m.get("params", {})
            if (m.get("method") == "Network.responseReceived"
                    and p.get("type") == "Document"):
                self.respostas[p.get("frameId")] = p["response"]["status"]

    def esperar(self, evento: str, segundos: float) -> None:
        """Página que nunca termina de carregar segue assim mesmo."""
        limite = time.time() + segundos
        while evento not in self.eventos and time.time() < limite:
            time.sleep(0.3)
            self.pedir("Runtime.evaluate", expression="1")

    def status(self) -> int:
        """Resposta HTTP da página, sem contar propaganda e outros quadros."""
        return self.respostas.get(self.quadro, 0)

    def avaliar(self, codigo: str) -> dict:
        r = self.pedir("Runtime.evaluate", expression=codigo,
                       returnByValue=True)
        return r["result"].get("value") or {}
