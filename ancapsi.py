#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ancapsi.py — ANCAPSI: distribuição automática do canal ANCAPSU.

Monitora o canal e, para cada vídeo novo: legenda, X, Instagram/TikTok/
Shorts (Ayrshare), artigo no Substack, resumo do dia; canais convidados,
classic do dia e replicação de shorts do Palácio Assombrado. A live 24/7
(módulo original do projeto) é opcional: LIVE_ENABLED no config.

Como funciona:
  1. A cada CHECK_INTERVAL segundos, consulta o canal (yt-dlp) e pega os IDs
     dos últimos MAX_VIDEOS vídeos publicados.
  2. Baixa os que ainda não tem, corta os CUT_END_SECONDS segundos finais,
     gera legendas com Whisper (local) e as queima no vídeo, e normaliza
     (mesma resolução/fps/codec) para a emenda entre vídeos ser perfeita.
  3. Mantém playlist.txt em ordem cronológica, com a vinheta (vinheta.mp4)
     intercalada entre todos os vídeos.
  4. Um processo FFmpeg transmite a playlist em loop infinito (-stream_loop -1)
     para o RTMP do YouTube usando "-c copy" (quase zero CPU).
  5. Quando entra vídeo novo, o FFmpeg é reiniciado com a playlist atualizada
     (interrupção de ~2 a 5 segundos, o YouTube segura a live no ar).
  6. Vídeos que saíram da lista dos últimos MAX_VIDEOS são apagados do disco.

Requisitos no Windows: Python 3.9+, ffmpeg.exe e yt-dlp.exe no PATH,
e "pip install faster-whisper" para as legendas. Veja o README.md.
"""

import atexit
import itertools
import json
import os
import queue
import random
import re
import shutil
import subprocess
import sys
import textwrap
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ============================ CONFIGURAÇÃO ============================
# As configurações ficam em config.py (fora do versionamento).
# Copie config.example.py para config.py e preencha seus dados.

try:
    import config as _cfg
except ImportError:
    sys.exit("ERRO: arquivo config.py não encontrado.\n"
             "Copie config.example.py para config.py e preencha "
             "CHANNEL_URL e STREAM_KEY.")


def _get(name, default=None, required=False):
    val = getattr(_cfg, name, default)
    if required and (val is None or "SEU_CANAL" in str(val) or str(val).startswith("xxxx")):
        sys.exit(f"ERRO: configure {name} no config.py.")
    return val


CHANNEL_URL = _get("CHANNEL_URL", required=True)
LIVE_ENABLED = bool(_get("LIVE_ENABLED", True))   # False = só distribuição (X/Ayrshare/Substack)
STREAM_KEY = _get("STREAM_KEY", required=LIVE_ENABLED) or ""
MAX_VIDEOS = _get("MAX_VIDEOS", 20)
# vídeos members-only entram e saem da listagem e fazem a borda do top-N
# oscilar; a margem evita apagar/reprocessar vídeos nessa flutuação
PRUNE_MARGIN = _get("PRUNE_MARGIN", 3)
# a janela de busca precisa atravessar filas longas de vídeos exclusivos
# (já houve 26 agendados) para o ciclo continuar com 20 vídeos públicos
FETCH_WINDOW_EXTRA = _get("FETCH_WINDOW_EXTRA", 30)
CHECK_INTERVAL = _get("CHECK_INTERVAL", 300)
# sem live: vídeo público há mais tempo que isto não é distribuído sozinho
# (evita uma enxurrada de posts atrasados depois de uma parada longa)
NEW_MAX_AGE_HOURS = _get("NEW_MAX_AGE_HOURS", 24)
BUMPER_SOURCE_NAME = _get("BUMPER_SOURCE_NAME", "vinheta.mp4")
CUT_END_SECONDS = _get("CUT_END_SECONDS", 10)
BURN_SUBTITLES = _get("BURN_SUBTITLES", True)
WHISPER_MODEL = _get("WHISPER_MODEL", "small")
WHISPER_THREADS = _get("WHISPER_THREADS", 2)  # limita a CPU da transcrição
SUB_MAX_CHARS = _get("SUB_MAX_CHARS", 84)  # máx. por legenda (~2 linhas de 42)
SUBTITLE_STYLE = _get("SUBTITLE_STYLE",
                      "FontName=Arial,FontSize=16,PrimaryColour=&H00FFFFFF,"
                      "OutlineColour=&H00000000,BorderStyle=1,Outline=2,"
                      "Shadow=0,MarginV=60")  # 60 ≈ 225px do rodapé em 1080p
WIDTH = _get("WIDTH", 1920)
HEIGHT = _get("HEIGHT", 1080)
FPS = _get("FPS", 30)
VIDEO_BITRATE = _get("VIDEO_BITRATE", "4500k")
AUDIO_BITRATE = _get("AUDIO_BITRATE", "160k")
X264_PRESET = _get("X264_PRESET", "veryfast")

# Publicação automática no X (ex-Twitter)
X_ENABLED = _get("X_ENABLED", False)
X_API_KEY = _get("X_API_KEY", "")
X_API_SECRET = _get("X_API_SECRET", "")
X_ACCESS_TOKEN = _get("X_ACCESS_TOKEN", "")
X_ACCESS_TOKEN_SECRET = _get("X_ACCESS_TOKEN_SECRET", "")
X_TEXT_TEMPLATE = _get("X_TEXT_TEMPLATE", "{title}")
X_MAX_VIDEO_SECONDS = _get("X_MAX_VIDEO_SECONDS", 140)
X_IF_TOO_LONG = _get("X_IF_TOO_LONG", "trim")  # "trim" corta / "skip" não posta
X_ENDCARD = _get("X_ENDCARD", True)  # tela "veja no YouTube" nos posts cortados
# Reply automático ao post com o link do YouTube ("" desativa)
X_REPLY_TEMPLATE = _get("X_REPLY_TEMPLATE", "Veja o vídeo completo em {url}")

# Instagram/TikTok via Ayrshare: versão vertical (1080x1920) de cada vídeo
# novo do canal principal, com legenda re-queimada e 1º comentário com o link
AYRSHARE_ENABLED = _get("AYRSHARE_ENABLED", False)
AYRSHARE_API_KEY = _get("AYRSHARE_API_KEY", "")
AYRSHARE_PROFILE_KEY = _get("AYRSHARE_PROFILE_KEY", "")  # perfil (Business) das contas
AYR_PLATFORMS = _get("AYR_PLATFORMS", ["instagram", "tiktok"])
AYR_CAPTION_TEMPLATE = _get("AYR_CAPTION_TEMPLATE", "{title}")
AYR_COMMENT_TEMPLATE = _get("AYR_COMMENT_TEMPLATE",
                            "Veja o vídeo completo em {url}")
AYR_MAX_SECONDS = _get("AYR_MAX_SECONDS", 1190)  # <20min (teto do Reels)
VERT_CROP = _get("VERT_CROP", 0.667)      # mantém os 2/3 esquerdos do vídeo
VERT_BG = _get("VERT_BG", "0xD35A25")     # cor das faixas (laranja do mock)
VERT_TEXTCOL = _get("VERT_TEXTCOL", "0x1F1F1F")
VERT_BITRATE = _get("VERT_BITRATE", "3500k")
VERT_CHANNEL_TEXT = _get("VERT_CHANNEL_TEXT", "Canal ANCAPSU")
# Sem CTA na imagem: o Instagram penaliza vídeos com "veja o resto em..."
# (o link do YouTube vai só no primeiro comentário)
VERT_CTA_LINES = _get("VERT_CTA_LINES", [])
VERT_VIDEO_Y = _get("VERT_VIDEO_Y", 770)  # posição vertical do vídeo
VERT_SUB_STYLE = _get("VERT_SUB_STYLE",
                      "FontName=Arial,FontSize=16,PrimaryColour=&H00FFFFFF,"
                      "OutlineColour=&H00000000,BorderStyle=1,Outline=2,"
                      "Shadow=0,MarginV=30")

# Bloco promocional do outro canal (alterna com a vinheta nos intervalos):
# chamada.mp4 -> um short do outro canal -> continuidade.mp4
PROMO_ENABLED = _get("PROMO_ENABLED", False)
PROMO_CHANNEL_URL = _get("PROMO_CHANNEL_URL", "")   # ex.: .../@canal/shorts
PROMO_INTRO_NAME = _get("PROMO_INTRO_NAME", "chamada.mp4")
PROMO_OUTRO_NAME = _get("PROMO_OUTRO_NAME", "continuidade.mp4")
PROMO_MAX_SHORTS = _get("PROMO_MAX_SHORTS", 10)  # tamanho do rodízio de shorts
PROMO_EVERY = _get("PROMO_EVERY", 2)  # 2 = alterna vinheta/promo nos intervalos
# Replicação de shorts novos de um canal (Palácio Assombrado) p/ X e Ayrshare
SHORT_REPOST = _get("SHORT_REPOST", {}) or {}

# Canais convidados: o vídeo mais recente de cada um entra no ciclo numa
# posição fixa, com vinhetas próprias de entrada/saída e X em conta separada.
# Lista de dicts — veja config.example.py para o formato.
GUEST_CHANNELS = _get("GUEST_CHANNELS", [])

# "Classic do dia": um vídeo SORTEADO diariamente de um canal de conteúdo
# atemporal entra no ciclo (sem repetir nos últimos N dias). Formato igual ao
# dos convidados + "hour" (hora local do sorteio) e "no_repeat_days".
CLASSIC = _get("CLASSIC", {})

# Acervo de texto (transcrição + referências de cada vídeo), em acervo/.
# Só texto; ao passar do teto, os registros mais antigos são apagados.
ACERVO_ENABLED = bool(_get("ACERVO_ENABLED", True))
ACERVO_MAX_MB = float(_get("ACERVO_MAX_MB", 500))

# Gerador diário de roteiros (roteiros.py); padrões em roteiros.PADROES
ROTEIROS = _get("ROTEIROS", {}) or {}


def _guest_cfgs() -> list:
    return list(GUEST_CHANNELS) + ([CLASSIC] if CLASSIC.get("url") else [])


# Substack: artigo por vídeo (web-only) + resumo diário (com e-mail).
# Estruturado por canal — no futuro, convidados podem ter o próprio dict.
ANTHROPIC_API_KEY = _get("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = _get("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001")
SUBSTACK = _get("SUBSTACK", {})
ALERTS = _get("ALERTS", {}) or {}   # avisos de erro por e-mail/Telegram


def _sub_cfg_ok(cfg: dict) -> bool:
    # autenticação por cookie de sessão ("sid"): login por senha em IP de
    # datacenter cai em captcha
    return bool(cfg and cfg.get("sid") and cfg.get("publication_url")
                and ANTHROPIC_API_KEY)


def _substack_ok() -> bool:
    return _sub_cfg_ok(SUBSTACK)
X_TARGET_SIZE_MB = _get("X_TARGET_SIZE_MB", 500)  # teto da API é ~512 MB

# Banner de abertura (thumbnail + título no topo da tela)
INTRO_BANNER = _get("INTRO_BANNER", True)
INTRO_SECONDS = _get("INTRO_SECONDS", 30)
INTRO_FONT = _get("INTRO_FONT", "C:/Windows/Fonts/arialbd.ttf")
INTRO_LINE_HEIGHT = _get("INTRO_LINE_HEIGHT", 44)  # altura de linha do título

# Lower third (sobreposto na transmissão — exige re-codificação contínua!)
LOWER_THIRD = _get("LOWER_THIRD", False)
LOWER_THIRD_NAME = _get("LOWER_THIRD_NAME", "Peter Turguniev")
LOWER_THIRD_CHANNEL = _get("LOWER_THIRD_CHANNEL", "ANCAPSU")
LOWER_THIRD_PRESET = _get("LOWER_THIRD_PRESET", "veryfast")
TICKER_COUNT = _get("TICKER_COUNT", 3)      # quantos títulos ciclam na barra
TICKER_SECONDS = _get("TICKER_SECONDS", 8)  # segundos que cada título fica
ALERT_MINUTES = _get("ALERT_MINUTES", 10)   # duração do aviso de vídeo novo
# Arte: PNG transparente com o emblema (nome+canal); se existir, substitui
# os textos da esquerda e as barras começam depois dele
LOWER_THIRD_BADGE = _get("LOWER_THIRD_BADGE", "badge.png")
# A barra atravessa a tela inteira (por trás do emblema); os espaços iniciais
# empurram o texto para depois do emblema — ajuste fino se o PNG mudar de largura
TICKER_LEAD_SPACES = _get("TICKER_LEAD_SPACES", 56)
TICKER_PREFIX = _get("TICKER_PREFIX", "")
ALERT_PREFIX = _get("ALERT_PREFIX", "LANÇADO: ")
TICKER_BOX = _get("TICKER_BOX", "0xF2B705")     # barra dourada
TICKER_TEXTCOL = _get("TICKER_TEXTCOL", "0x1F1F1F")
ALERT_BOX = _get("ALERT_BOX", "0xEF7B6D")       # barra salmão (alerta)
ALERT_TEXTCOL = _get("ALERT_TEXTCOL", "0x1F1F1F")

# Barra "AGORA" (título do item em exibição, acima da barra de títulos)
AGORA_ENABLED = _get("AGORA_ENABLED", True)
AGORA_PREFIX = _get("AGORA_PREFIX", "AGORA: ")
AGORA_BUMPER_LABEL = _get("AGORA_BUMPER_LABEL", "Vinheta")  # texto nas vinhetas
AGORA_SHORT_TEMPLATE = _get("AGORA_SHORT_TEMPLATE",
                            "Short do palácio assombrado {title}")
AGORA_FONTSIZE = _get("AGORA_FONTSIZE", 26)
# fonte menor -> espaços mais estreitos: recuo próprio para alinhar com a barra
AGORA_LEAD_SPACES = _get("AGORA_LEAD_SPACES", 64)
AGORA_LIFT = _get("AGORA_LIFT", 76)  # altura da barra AGORA (maior = mais alta)
AGORA_BOX = _get("AGORA_BOX", "0xD9D9D9")       # barra cinza clara
AGORA_TEXTCOL = _get("AGORA_TEXTCOL", "0x1F1F1F")
# o espectador vê a live com atraso; o AGORA desconta esse atraso para trocar
# junto com o que aparece na tela (ajuste fino: aumente se o AGORA "adianta")
AGORA_DELAY = _get("AGORA_DELAY", 20)
RESTART_COOLDOWN = _get("RESTART_COOLDOWN", 90)  # seg. mínimos entre reinícios
STALL_RESTART = _get("STALL_RESTART", 120)  # seg. sem avanço => religa (0=off)

# Relógio (escrito pelo script já convertido para o fuso configurado)
LT_CLOCK = _get("LT_CLOCK", True)
CLOCK_UTC_OFFSET = _get("CLOCK_UTC_OFFSET", -3)  # Brasília = UTC-3
CLOCK_COLOR = _get("CLOCK_COLOR", "0xF2B705")
CLOCK_DATE_X = _get("CLOCK_DATE_X", 190)
CLOCK_DATE_Y = _get("CLOCK_DATE_Y", "h-110")
CLOCK_DATE_SIZE = _get("CLOCK_DATE_SIZE", 30)
CLOCK_TIME_X = _get("CLOCK_TIME_X", 190)
CLOCK_TIME_Y = _get("CLOCK_TIME_Y", "h-64")
CLOCK_TIME_SIZE = _get("CLOCK_TIME_SIZE", 44)

# ======================================================================

BASE_DIR = Path(__file__).resolve().parent
VIDEO_DIR = BASE_DIR / "videos"
TMP_DIR = BASE_DIR / "tmp"
PLAYLIST = BASE_DIR / "playlist.txt"
PLAYLIST_PENDING = BASE_DIR / "playlist_new.txt"
BUMPER_SOURCE = BASE_DIR / BUMPER_SOURCE_NAME
BUMPER_TS = BASE_DIR / "bumper.ts"
SHORTS_DIR = BASE_DIR / "shorts"
ACERVO_DIR = BASE_DIR / "acervo"
GUESTS_DIR = BASE_DIR / "guests"


def _slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower()
    return s or "canal"
PROMO_INTRO_SRC = BASE_DIR / PROMO_INTRO_NAME
PROMO_OUTRO_SRC = BASE_DIR / PROMO_OUTRO_NAME
PROMO_INTRO_TS = BASE_DIR / "chamada.ts"
PROMO_OUTRO_TS = BASE_DIR / "continuidade.ts"

# parâmetros de codificação compartilhados (todos os .ts precisam ser idênticos
# para a emenda por cópia direta funcionar)
def _encode_args() -> list:
    return ["-c:v", "libx264", "-preset", X264_PRESET,
            "-b:v", VIDEO_BITRATE, "-maxrate", VIDEO_BITRATE,
            "-bufsize", "9000k",
            "-g", str(FPS * 2), "-keyint_min", str(FPS * 2),
            "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", AUDIO_BITRATE, "-ar", "44100", "-ac", "2",
            "-f", "mpegts"]
COOKIES_FILE = BASE_DIR / "cookies.txt"
VOCAB_FILE = BASE_DIR / "vocabulario.txt"    # nomes próprios e siglas, 1 por linha
FIXES_FILE = BASE_DIR / "correcoes.txt"      # linhas "errado => certo"
TICKER_FILE = BASE_DIR / "ticker.txt"        # texto da barra (lido pelo ffmpeg)
ALERT_FILE = BASE_DIR / "alert.txt"          # texto do alerta "NOVO VÍDEO"
AGORA_FILE = BASE_DIR / "agora.txt"          # título do item em exibição
CLOCK_DATE_FILE = BASE_DIR / "data.txt"      # data (fuso convertido)
CLOCK_TIME_FILE = BASE_DIR / "hora.txt"      # hora (fuso convertido)
TITLES_FILE = BASE_DIR / "titles.json"       # títulos recentes p/ o ticker
PUBLISH_FILE = BASE_DIR / "publicar.txt"     # ids pedidos por "publicar <id>"
RECOVER_FILE = BASE_DIR / "recuperar.txt"    # pedido de "recuperar <id>"
SCHEDULE_FILE = BASE_DIR / "schedule.json"       # grade de exibição ativa
SCHEDULE_PENDING = BASE_DIR / "schedule_new.json"
DURATIONS_FILE = BASE_DIR / "durations.json"     # cache de durações
RESUME_FILE = BASE_DIR / "resume.json"           # item em exibição (retomada)
DOWNLOAD_PAUSE = _get("DOWNLOAD_PAUSE", 20)  # segundos entre downloads seguidos
RTMP_URL = f"rtmp://a.rtmp.youtube.com/live2/{STREAM_KEY}"


def ytdlp_cmd() -> list:
    """Comando base do yt-dlp, com cookies (se existirem) e ritmo reduzido
    para não disparar o bloqueio anti-robô do YouTube em IPs de datacenter."""
    cmd = ["yt-dlp", "--sleep-requests", "1", "--retries", "5",
           "--retry-sleep", "10"]
    if COOKIES_FILE.exists():
        cmd += ["--cookies", str(COOKIES_FILE)]
    return cmd

restart_event = threading.Event()   # avisa o streamer que a playlist mudou
_whisper_model = None
_stream_proc = None                 # ffmpeg da transmissão em execução
_state_lock = threading.Lock()      # protege titles.json (ler-modificar-gravar)
_pl_lock = threading.Lock()         # protege a escrita da playlist/grade
_last_ids = []                      # última lista de IDs do canal principal

# Fila de processamento pesado: a detecção enfileira, um worker único executa
# (serial de propósito — evita várias transcrições disputando CPU)
_job_q = queue.PriorityQueue()
_job_seq = itertools.count()
_queued = set()
_queued_lock = threading.Lock()


def enqueue_job(kind: str, vid: str, cfg: dict = None, prio: int = 1) -> bool:
    """Enfileira um trabalho, sem duplicar o que já está na fila/execução.
    Retorna True se realmente entrou na fila."""
    slug = _slug(cfg.get("name", "")) if cfg else ""
    key = f"{kind}:{slug}:{vid}"
    with _queued_lock:
        if key in _queued:
            return False
        _queued.add(key)
    _job_q.put((prio, next(_job_seq),
                {"kind": kind, "id": vid, "cfg": cfg, "key": key}))
    return True
_play = {"pos": 0.0, "at": 0.0}     # posição de exibição (via -progress)


def _progress_reader(proc) -> None:
    """Lê o -progress do ffmpeg e atualiza a posição de exibição.
    Periodicamente grava a retomada (cobre quedas e Ctrl+C)."""
    n = 0
    try:
        for line in proc.stdout:
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    _play["pos"] = int(line.strip().split("=", 1)[1]) / 1_000_000
                    _play["at"] = time.time()
                except ValueError:
                    continue
                n += 1
                if n % 30 == 0:  # ~a cada 15s (progress reporta 2 linhas/s)
                    save_resume()
    except Exception:
        pass


def kill_stream() -> None:
    """Encerra o ffmpeg da transmissão (para ele não sobreviver ao script)."""
    p = _stream_proc
    if p is not None and p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()


LOG_FILE = BASE_DIR / "log.txt"


# No Windows, clicar na janela do console inicia uma seleção de texto, e todo
# print() fica parado até alguém apertar uma tecla. Só esta thread escreve na
# janela: se ela parar, o programa continua e o log.txt segue completo.
_console_q = queue.Queue(maxsize=2000)


def _console_writer() -> None:
    while True:
        line = _console_q.get()
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass
        finally:
            _console_q.task_done()


def _console_drain(limit: float = 2.0) -> None:
    """Na saída, dá tempo de as últimas linhas aparecerem, sem prender."""
    end = time.monotonic() + limit
    while _console_q.unfinished_tasks and time.monotonic() < end:
        time.sleep(0.01)


threading.Thread(target=_console_writer, daemon=True, name="console").start()
atexit.register(_console_drain)


def console(line: str) -> None:
    """Escreve na janela sem nunca esperar por ela."""
    try:
        _console_q.put_nowait(line)
    except queue.Full:
        pass        # janela parada há muito tempo: a linha está no log.txt


def log(msg: str) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    console(line)
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 5_000_000:
            LOG_FILE.replace(LOG_FILE.with_suffix(".old.txt"))  # rotação
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    if msg.startswith("ERRO") or msg.startswith("ALERTA"):
        _alert_from_log(msg)


# ------------------------------ ALERTAS --------------------------------
# Qualquer linha de log "ERRO ..." / "ALERTA ..." vira um aviso por e-mail
# e/ou Telegram (config ALERTS). Mesmo tipo de erro só avisa de novo após
# ALERTS["cooldown_min"] (padrão 6 h), para não inundar a caixa.

_alert_last = {}
_alert_lock2 = threading.Lock()


def _alert_key(msg: str) -> str:
    # agrupa variações do mesmo erro (ids, números, textos entre parênteses)
    k = re.sub(r"\([^)]*\)", "", msg)
    k = re.sub(r"[A-Za-z0-9_-]{11}", "", k)     # ids do YouTube
    k = re.sub(r"\d+", "", k)
    return k[:40].strip().lower()


def _alert_from_log(msg: str) -> None:
    if not (ALERTS.get("email_to") or ALERTS.get("telegram_chat_id")):
        return
    key = _alert_key(msg)
    cooldown = float(ALERTS.get("cooldown_min", 360)) * 60
    now = time.time()
    with _alert_lock2:
        if now - _alert_last.get(key, 0) < cooldown:
            return
        _alert_last[key] = now
    threading.Thread(target=notify, args=("TV ANCAPSU: " + msg[:70], msg),
                     daemon=True, name="alert").start()


def notify(subject: str, body: str) -> list:
    """Envia o aviso (e-mail via SMTP e/ou Telegram). Nunca levanta exceção.
    Retorna os canais em que o envio deu certo."""
    sent = []
    body = f"{body}\n\n{datetime.now():%d/%m/%Y %H:%M} — {CHANNEL_URL}"
    to = ALERTS.get("email_to")
    if to and ALERTS.get("smtp_user") and ALERTS.get("smtp_password"):
        try:
            import smtplib
            from email.message import EmailMessage
            m = EmailMessage()
            m["Subject"] = subject
            m["From"] = ALERTS.get("smtp_from") or ALERTS["smtp_user"]
            m["To"] = to
            m.set_content(body)
            with smtplib.SMTP(ALERTS.get("smtp_host", "smtp.gmail.com"),
                              int(ALERTS.get("smtp_port", 587)),
                              timeout=30) as srv:
                srv.starttls()
                srv.login(ALERTS["smtp_user"], ALERTS["smtp_password"])
                srv.send_message(m)
            sent.append("e-mail")
        except Exception as e:      # noqa: BLE001 — sem log() (recursão)
            console(f"[alerta] e-mail falhou: {e}")
    tok, chat = ALERTS.get("telegram_bot_token"), ALERTS.get("telegram_chat_id")
    if tok and chat:
        try:
            import requests
            full = f"{subject}\n\n{body}"
            for i in range(0, len(full), 4000):  # limite por mensagem: 4096
                r = requests.post(
                    f"https://api.telegram.org/bot{tok}/sendMessage",
                    json={"chat_id": chat, "text": full[i:i + 4000]},
                    timeout=30)
                if not r.ok:
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
            sent.append("Telegram")
        except Exception as e:      # noqa: BLE001
            # a URL da API contém o token: não pode ir para o console
            console("[alerta] telegram falhou: "
                    + str(e).replace(tok, "***"))
    return sent


def _touch_state(key: str) -> None:
    """Grava o instante do último sucesso de uma etapa (p/ o vigia)."""
    with _state_lock:
        data = _load_titles()
        data.setdefault("last_ok", {})[key] = time.time()
        _save_titles(data)


def heartbeat() -> None:
    """Ping num serviço externo (healthchecks.io etc.) a cada ciclo do
    monitor. Se o script morrer ou o VPS cair, os pings param e o serviço
    avisa — o único alerta que funciona com o programa parado."""
    url = ALERTS.get("heartbeat_url")
    if not url:
        return
    try:
        import requests
        requests.get(url, timeout=10)
    except Exception:       # noqa: BLE001 — nunca atrapalha o monitor
        pass


def health_check() -> None:
    """Vigia de silêncio: vídeos saindo mas Substack sem artigo há >36 h
    (cookie expirado passa despercebido se ninguém lê o log)."""
    try:
        if not _substack_ok():
            return
        last = _load_titles().get("last_ok", {})
        v, a = last.get("video", 0), last.get("article", 0)
        if v and v - a > 36 * 3600:
            log("ALERTA: Substack sem artigo publicado há mais de 36 h "
                "enquanto vídeos continuam sendo processados — confira o "
                "cookie substack.sid (ver 'ERRO no Substack' no log.txt).")
    except Exception as e:      # noqa: BLE001
        console(f"[alerta] health_check: {e}")


# Prioridades (Windows): a transmissão roda ACIMA do normal e todo o
# processamento em lote ABAIXO — quando disputam CPU, a live vence.
_PRIO_LOW = (subprocess.BELOW_NORMAL_PRIORITY_CLASS
             if os.name == "nt" else 0)
_PRIO_HIGH = (subprocess.ABOVE_NORMAL_PRIORITY_CLASS
              if os.name == "nt" else 0)


def run(cmd: list, **kw) -> subprocess.CompletedProcess:
    # PYTHONUTF8 força o yt-dlp a emitir UTF-8 no Windows (senão títulos com
    # acentos saem na codificação regional e viram caracteres inválidos)
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env,
                          creationflags=_PRIO_LOW, **kw)


def safe_unlink(p: Path) -> None:
    """Apaga sem estourar erro se o Windows ainda segura o arquivo aberto."""
    try:
        p.unlink(missing_ok=True)
    except OSError:
        pass


def video_duration(path: Path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)])
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


# ---------------------------- LEGENDAS --------------------------------

def get_whisper():
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel
        log(f"Carregando modelo Whisper '{WHISPER_MODEL}' "
            "(na primeira execução o modelo é baixado)...")
        _whisper_model = WhisperModel(WHISPER_MODEL, device="cpu",
                                      compute_type="int8",
                                      cpu_threads=WHISPER_THREADS)
    return _whisper_model


def srt_time(t: float) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((t % 1) * 1000):03d}"


def load_vocab() -> list:
    """Nomes próprios/siglas de vocabulario.txt (1 por linha, # comenta)."""
    if not VOCAB_FILE.exists():
        return []
    return [l.strip() for l in
            VOCAB_FILE.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def load_fixes() -> list:
    """Pares (errado, certo) de correcoes.txt, formato: errado => certo."""
    fixes = []
    if FIXES_FILE.exists():
        for l in FIXES_FILE.read_text(encoding="utf-8").splitlines():
            if "=>" in l and not l.strip().startswith("#"):
                wrong, right = l.split("=>", 1)
                if wrong.strip():
                    fixes.append((wrong.strip(), right.strip()))
    return fixes


def apply_fixes(text: str, fixes: list) -> str:
    for wrong, right in fixes:
        text = re.sub(re.escape(wrong), right, text, flags=re.IGNORECASE)
    return text


def generate_srt(video_path: Path, srt_path: Path) -> bool:
    """Transcreve o vídeo e grava um .srt. Retorna False se não houver fala."""
    model = get_whisper()
    kw = {}
    terms = load_vocab()
    if terms:
        joined = ", ".join(terms)
        kw["hotwords"] = joined
        kw["initial_prompt"] = ("Transcrição de noticiário em português do "
                                f"Brasil. Vocabulário: {joined}.")
    segments, _info = model.transcribe(str(video_path), language="pt",
                                       vad_filter=True, word_timestamps=True,
                                       **kw)
    fixes = load_fixes()
    # remonta em blocos curtos usando o tempo de cada palavra — fala contínua
    # gerava segmentos gigantes que cobriam a tela inteira
    entries = []

    def flush(words: list) -> None:
        if not words:
            return
        text = apply_fixes("".join(w[2] for w in words).strip(), fixes)
        if text:
            entries.append((words[0][0], words[-1][1],
                            "\n".join(textwrap.wrap(text, width=45))))

    cur = []
    for seg in segments:
        words = getattr(seg, "words", None) or []
        if not words:
            # sem timestamps de palavra (raro): divide proporcionalmente
            flush(cur)
            cur = []
            text = apply_fixes(seg.text.strip(), fixes)
            if not text:
                continue
            chunks = textwrap.wrap(text, width=SUB_MAX_CHARS)
            dur = max(seg.end - seg.start, 0.5)
            pos = seg.start
            for c in chunks:
                d = dur * len(c) / max(len(text), 1)
                entries.append((pos, pos + d,
                                "\n".join(textwrap.wrap(c, width=45))))
                pos += d
            continue
        for w in words:
            if cur and (sum(len(x[2]) for x in cur) + len(w.word) > SUB_MAX_CHARS
                        or w.start - cur[0][0] > 7.0     # bloco de no máx. 7s
                        or w.start - cur[-1][1] > 1.2):  # pausa = novo bloco
                flush(cur)
                cur = []
            cur.append((w.start, w.end, w.word))
    flush(cur)
    if not entries:
        return False
    srt_path.write_text(
        "\n".join(f"{n}\n{srt_time(a)} --> {srt_time(b)}\n{t}\n"
                  for n, (a, b, t) in enumerate(entries, 1)),
        encoding="utf-8")
    return True


# --------------------------- NORMALIZAÇÃO -----------------------------

def normalize(src: Path, dst: Path, t_limit=None, srt: Path = None,
              thumb: Path = None, title_lines: list = None) -> bool:
    """Converte src para o formato padrão .ts em dst.

    t_limit: duração máxima em segundos (corta o final).
    srt: arquivo .srt para queimar no vídeo.
    thumb/title_lines: se presentes, desenha o banner de abertura (faixa no
        topo com a thumbnail e o título — um arquivo de texto POR LINHA, com
        posição vertical explícita: o espaçamento multilinha do drawtext
        varia entre versões do FFmpeg) nos primeiros INTRO_SECONDS segundos.
    Todos os arquivos auxiliares devem estar na MESMA pasta de src — o ffmpeg
    roda com cwd nessa pasta para evitar problemas de escape de caminhos do
    Windows nos filtros.
    """
    workdir = src.parent
    base = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
            f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,fps={FPS}")
    tail = (f"subtitles={srt.name}:force_style='{SUBTITLE_STYLE}',"
            if srt is not None else "")

    # "./" evita que nomes começando com "-" (IDs do YouTube) virem opções
    tmp_out = workdir / (dst.stem + ".part.ts")
    cmd = ["ffmpeg", "-y", "-i", f"./{src.name}"]

    banner = (INTRO_BANNER and thumb is not None and thumb.exists()
              and title_lines
              and all(lf.exists() for lf in title_lines))
    if banner:
        bar_h, th_w, th_h, pad = 168, 214, 120, 24
        lh = INTRO_LINE_HEIGHT
        show = f"enable='lt(t,{INTRO_SECONDS})'"
        font = (f"fontfile='{INTRO_FONT.replace(':', chr(92) + ':')}':"
                if Path(INTRO_FONT).exists() else "")
        n = len(title_lines)
        y0 = max(10, (bar_h - lh * n + (lh - 34)) // 2)
        fc = (f"[0:v]{base}[b0];"
              f"[b0]drawbox=x=0:y=0:w=iw:h={bar_h}:color=black@0.55:"
              f"t=fill:{show}[b1];"
              f"[1:v]scale={th_w}:{th_h}[th];"
              f"[b1][th]overlay=x={pad}:y={(bar_h - th_h) // 2}:{show}[b2]")
        cur = "b2"
        for i, lf in enumerate(title_lines):
            fc += (f";[{cur}]drawtext={font}textfile={lf.name}:fontsize=34:"
                   f"fontcolor=white:x={pad * 2 + th_w}:"
                   f"y={y0 + i * lh}:{show}[t{i}]")
            cur = f"t{i}"
        fc += f";[{cur}]{tail}format=yuv420p[vout]"
        cmd += ["-i", f"./{thumb.name}", "-filter_complex", fc,
                "-map", "[vout]", "-map", "0:a?"]
    else:
        cmd += ["-vf", f"{base},{tail}format=yuv420p"]

    if t_limit is not None:
        cmd += ["-t", f"{t_limit:.3f}"]
    cmd += _encode_args() + [f"./{tmp_out.name}"]
    r = run(cmd, cwd=str(workdir))
    if r.returncode != 0 or not tmp_out.exists():
        log(f"ERRO na normalização de {src.name}: {r.stderr.strip()[-1500:]}")
        tmp_out.unlink(missing_ok=True)
        return False
    shutil.move(str(tmp_out), str(dst))
    return True


def normalize_short(src: Path, dst: Path) -> bool:
    """Converte um short vertical para o formato da live, centralizado sobre
    o próprio vídeo desfocado preenchendo as laterais."""
    workdir = src.parent
    tmp_out = workdir / (dst.stem + ".part.ts")
    fc = (f"[0:v]split=2[a][b];"
          f"[a]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
          f"crop={WIDTH}:{HEIGHT},boxblur=20:5[bg];"
          f"[b]scale=-2:{HEIGHT}[fg];"
          f"[bg][fg]overlay=(W-w)/2:(H-h)/2,fps={FPS},format=yuv420p[vout]")
    cmd = (["ffmpeg", "-y", "-i", f"./{src.name}", "-filter_complex", fc,
            "-map", "[vout]", "-map", "0:a?"]
           + _encode_args() + [f"./{tmp_out.name}"])
    r = run(cmd, cwd=str(workdir))
    if r.returncode != 0 or not tmp_out.exists():
        log(f"ERRO na normalização do short {src.name}: "
            f"{r.stderr.strip()[-1500:]}")
        tmp_out.unlink(missing_ok=True)
        return False
    shutil.move(str(tmp_out), str(dst))
    return True


def prepare_static(src: Path, dst: Path, label: str) -> None:
    """(Re)normaliza um vídeo fixo (vinheta/chamada/continuidade) se mudou,
    com legendas queimadas como nos vídeos normais."""
    if not src.exists():
        if not dst.exists():
            log(f"AVISO: '{src.name}' não encontrado — seguindo sem {label}.")
        return
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return
    srt = src.with_suffix(".srt")
    srt_ok = None
    if BURN_SUBTITLES:
        try:
            log(f"Transcrevendo {label} ({src.name})...")
            if generate_srt(src, srt):
                srt_ok = srt
        except Exception as e:
            log(f"AVISO: falha ao legendar {label} ({e}) — seguindo sem legenda.")
    log(f"Normalizando {label} ({src.name})...")
    if normalize(src, dst, srt=srt_ok):
        log(f"Pronto: {label}.")
        restart_event.set()
    safe_unlink(srt)


def prepare_bumper() -> None:
    prepare_static(BUMPER_SOURCE, BUMPER_TS, "a vinheta")
    if PROMO_ENABLED:
        prepare_static(PROMO_INTRO_SRC, PROMO_INTRO_TS,
                       "a chamada do outro canal")
        prepare_static(PROMO_OUTRO_SRC, PROMO_OUTRO_TS,
                       "a vinheta de continuidade")
    for g in _guest_cfgs():
        slug = _slug(g.get("name", ""))
        if g.get("intro"):
            prepare_static(BASE_DIR / g["intro"],
                           BASE_DIR / f"{slug}_intro.ts",
                           f"a vinheta de entrada de {g.get('name')}")
        if g.get("outro"):
            prepare_static(BASE_DIR / g["outro"],
                           BASE_DIR / f"{slug}_outro.ts",
                           f"a vinheta de saída de {g.get('name')}")


def detect_guests() -> None:
    """Detecção leve: enfileira vídeo novo de cada canal convidado e limpa
    antigos (só depois que o atual está pronto, para não furar a playlist)."""
    for g in GUEST_CHANNELS:
        try:
            name = g.get("name", "?")
            url = g.get("url", "")
            if not url:
                continue
            slug = _slug(name)
            gdir = GUESTS_DIR / slug
            gdir.mkdir(parents=True, exist_ok=True)
            r = run(ytdlp_cmd() + ["--flat-playlist", "--playlist-end", "1",
                                   "--print", "%(id)s", url])
            if r.returncode != 0:
                log(f"ERRO ao consultar {name}: {r.stderr.strip()[-200:]}")
                continue
            ids = [l.strip() for l in r.stdout.splitlines() if l.strip()]
            if not ids:
                continue
            vid = ids[0]
            if is_skipped(vid):
                continue
            if not (gdir / f"{vid}.ts").exists():
                if enqueue_job("guest", vid, cfg=g, prio=0):
                    log(f"Vídeo novo em {name}: {vid} — "
                        "na fila de processamento.")
            else:
                # atual pronto: limpa anteriores (nunca os ainda na playlist)
                refs = _referenced_files()
                for f in list(gdir.glob("*.ts")) + list(gdir.glob("*.jpg")):
                    if f.stem != vid and f.name not in refs:
                        log(f"Removendo antigo de {name}: {f.name}")
                        safe_unlink(f)
        except Exception as e:
            log(f"ERRO no canal convidado {g.get('name', '?')}: {e}")


# --------------------- ARTIGOS (SUBSTACK + IA) -------------------------

def _parse_refs(description: str) -> list:
    """Extrai os links da seção 'Referências:' da descrição do vídeo."""
    if not description:
        return []
    lines = description.splitlines()
    start = next((i for i, l in enumerate(lines)
                  if re.match(r"\s*refer[êe]ncias?\s*:?\s*$",
                              l, re.IGNORECASE)), None)
    if start is None:
        return []
    refs = []
    for l in lines[start + 1:]:
        found = re.findall(r"https?://\S+", l)
        if found:
            refs += found
        elif refs:
            break  # fim do bloco contíguo de referências
        elif l.strip():
            break  # linha de outra seção antes de qualquer link
    return [u.rstrip(".,;)") for u in refs]


def srt_to_text(path: Path) -> str:
    """Extrai o texto corrido de um .srt."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    out = []
    for l in lines:
        s = l.strip()
        if not s or s.isdigit() or "-->" in s:
            continue
        out.append(s)
    return " ".join(out)


def prune_acervo(keep: Path = None) -> None:
    """Mantém o acervo dentro de ACERVO_MAX_MB, apagando os mais antigos."""
    files = []
    for f in ACERVO_DIR.glob("*/*.json"):
        try:
            st = f.stat()
        except OSError:
            continue
        files.append((st.st_mtime, st.st_size, f))
    total = sum(size for _, size, _ in files)
    limit = ACERVO_MAX_MB * 1_000_000
    removed = 0
    for _, size, f in sorted(files, key=lambda x: x[0]):
        if total <= limit:
            break
        if f == keep:
            continue
        safe_unlink(f)
        if not f.exists():
            total -= size
            removed += 1
    if removed:
        log(f"Acervo: {removed} registro(s) antigo(s) apagado(s) "
            f"(teto de {ACERVO_MAX_MB:g} MB).")


def save_to_acervo(video_id: str, channel: str, title: str, refs: list,
                   srt_path: Path) -> None:
    """Guarda transcrição e referências em acervo/<canal>/<id>.json.
    Nunca levanta exceção: o acervo não pode atrapalhar a publicação."""
    if not ACERVO_ENABLED:
        return
    try:
        text = srt_to_text(srt_path)
        if not text:
            return
        folder = ACERVO_DIR / channel
        folder.mkdir(parents=True, exist_ok=True)
        dst = folder / f"{video_id}.json"
        part = dst.with_suffix(".part")
        part.write_text(json.dumps(
            {"id": video_id, "canal": channel, "titulo": title,
             "url": f"https://youtu.be/{video_id}",
             "salvo_em": datetime.now(timezone.utc).isoformat(
                 timespec="seconds"),
             "referencias": refs, "transcricao": text},
            ensure_ascii=False, indent=1), encoding="utf-8")
        part.replace(dst)
        prune_acervo(keep=dst)
    except Exception as e:      # noqa: BLE001
        log(f"AVISO: falha ao guardar {video_id} no acervo: {e}")


ARTICLE_MAX_TOKENS = int(_get("ARTICLE_MAX_TOKENS", 16000))  # saída do artigo
ARTICLE_MAX_CHARS = int(_get("ARTICLE_MAX_CHARS", 150000))   # transcrição enviada


def ai_generate(system: str, user_text: str, max_tokens: int = 3500):
    """Chamada à API da Anthropic; retorna o texto ou None.
    Avisa no log se a resposta foi cortada pelo limite de tokens."""
    import requests
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": ANTHROPIC_API_KEY,
                 "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": ANTHROPIC_MODEL, "max_tokens": max_tokens,
              "system": system,
              "messages": [{"role": "user", "content": user_text}]},
        timeout=300)
    if not r.ok:
        log(f"ERRO na API de texto: {r.text[:200]}")
        return None
    j = r.json()
    if j.get("stop_reason") == "max_tokens":
        log(f"AVISO: resposta da IA truncada em {max_tokens} tokens "
            "(aumente ARTICLE_MAX_TOKENS).")
    return "".join(b.get("text", "") for b in j.get("content", [])
                   if b.get("type") == "text")


def _parse_sections(out: str) -> dict:
    """Separa TITULO / RESUMO / ARTIGO da resposta da IA."""
    res = {"titulo": "", "resumo": "", "artigo": ""}
    if not out:
        return res
    mode = None
    body = []
    for l in out.splitlines():
        s = l.strip()
        if s.upper().startswith("TITULO:"):
            res["titulo"] = s.split(":", 1)[1].strip()
            mode = None
        elif s.upper().startswith("RESUMO:"):
            res["resumo"] = s.split(":", 1)[1].strip()
            mode = None
        elif s.upper().startswith("ARTIGO:"):
            mode = "artigo"
        elif mode == "artigo":
            body.append(l)
    res["artigo"] = "\n".join(body).strip()
    return res


def _trim_words(text: str, n: int) -> str:
    """Trunca sem cortar palavra no meio."""
    if not text or len(text) <= n:
        return text or ""
    cut = text[:n - 1]
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,;:.") + "…"


def substack_post(cfg: dict, title: str, subtitle: str,
                  paragraphs: list, send_email: bool,
                  image_url: str = None, post_date: float = None):
    """Publica um post no Substack (web-only quando send_email=False),
    autenticando pelo cookie de sessão do navegador (substack.sid).
    post_date (timestamp) publica com data retroativa, sempre sem e-mail.
    Retorna a URL (ou True); False se certamente não publicou; None se não dá
    para saber (a conexão caiu durante a publicação)."""
    import requests
    issued = False
    try:
        base = cfg["publication_url"].rstrip("/")
        sid = cfg["sid"].strip()
        if sid.startswith("s:"):  # colado decodificado? re-codifica
            sid = "s%3A" + sid[2:]
        s = requests.Session()
        s.headers["Cookie"] = f"substack.sid={sid}"
        s.headers["User-Agent"] = "Mozilla/5.0"
        # sessão válida? distingue cookie ruim de falta de permissão
        chk = s.get(f"{base}/api/v1/subscription", timeout=60)
        if chk.status_code in (401, 403):
            log("ERRO no Substack: cookie substack.sid inválido/expirado — "
                "recolha-o de novo no navegador (valor começando com s%3A).")
            return False
        # autor (byline): tenta casar pelo e-mail; senão, primeiro usuário
        user_id = None
        try:
            r = s.get(f"{base}/api/v1/publication/users", timeout=60)
            if r.ok and isinstance(r.json(), list) and r.json():
                users = r.json()
                me = [u for u in users if u.get("email") == cfg.get("email")]
                user_id = (me[0] if me else users[0]).get("id")
        except Exception:
            pass
        content = []
        if image_url:
            # sobe a imagem para o CDN do Substack e abre o artigo com ela
            try:
                ri = s.post(f"{base}/api/v1/image",
                            json={"image": image_url}, timeout=120)
                if ri.ok and ri.json().get("url"):
                    content.append(
                        {"type": "captionedImage",
                         "content": [{"type": "image2",
                                      "attrs": {"src": ri.json()["url"]}}]})
            except Exception:
                pass  # sem imagem não é motivo para não publicar
        def _pm_urls(text):
            """URLs soltas viram links clicáveis."""
            parts, pos = [], 0
            for m in re.finditer(r"https?://\S+", text):
                if m.start() > pos:
                    parts.append({"type": "text",
                                  "text": text[pos:m.start()]})
                u = m.group(0).rstrip(".,;)")
                parts.append({"type": "text", "text": u,
                              "marks": [{"type": "link",
                                         "attrs": {"href": u}}]})
                pos = m.start() + len(u)
            if pos < len(text):
                parts.append({"type": "text", "text": text[pos:]})
            return parts

        def _pm_text(text):
            """Links estilo [texto](url) + URLs soltas."""
            parts, pos = [], 0
            for m in re.finditer(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", text):
                if m.start() > pos:
                    parts += _pm_urls(text[pos:m.start()])
                parts.append({"type": "text", "text": m.group(1),
                              "marks": [{"type": "link",
                                         "attrs": {"href": m.group(2)}}]})
                pos = m.end()
            if pos < len(text):
                parts += _pm_urls(text[pos:])
            return parts or [{"type": "text", "text": text}]

        content += [{"type": "paragraph", "content": _pm_text(p.strip())}
                    for p in paragraphs if p.strip()]
        body = {"type": "doc", "content": content}
        draft = {"draft_title": _trim_words(title, 250),
                 "draft_subtitle": _trim_words(subtitle or "", 200),
                 "draft_body": json.dumps(body),
                 "type": "newsletter",
                 "audience": "everyone"}
        if user_id:
            draft["draft_bylines"] = [{"id": user_id, "is_guest": False}]
        r = s.post(f"{base}/api/v1/drafts", json=draft, timeout=120)
        if not r.ok:
            log(f"ERRO no Substack (rascunho): {r.status_code} "
                f"{r.text[:200]}")
            return False
        did = r.json().get("id")
        try:
            s.get(f"{base}/api/v1/drafts/{did}/prepublish", timeout=60)
        except Exception:
            pass
        issued = True
        r = s.post(f"{base}/api/v1/drafts/{did}/publish",
                   json={"send": bool(send_email) and not post_date},
                   timeout=120)
        if not r.ok:
            log(f"ERRO no Substack (publicar): {r.status_code} "
                f"{r.text[:200]} — rascunho {did} ficou salvo.")
            return None if r.status_code >= 500 else False
        try:
            slug = r.json().get("slug")
        except Exception:
            slug = None
        if post_date:
            _substack_backdate(s, base, did, slug, post_date)
        return f"{base}/p/{slug}" if slug else True
    except Exception as e:
        log(f"ERRO no Substack: {e}")
        return None if issued else False


_backdate_failed = threading.Event()


def _substack_backdate(s, base: str, did, slug, post_date: float) -> None:
    """Troca a data de um post já publicado. O Substack só aceita mudar a data
    DEPOIS de publicar, e ela só vale após republicar (send=False: sem
    e-mail). API não documentada: por isso confere a data no post público.
    Se não der certo, liga _backdate_failed (a recuperação para)."""
    want = datetime.fromtimestamp(post_date, timezone.utc)
    got = None
    try:
        r = s.put(f"{base}/api/v1/drafts/{did}",
                  json={"post_date": f"{want:%Y-%m-%dT%H:%M:%S}.000Z"},
                  timeout=120)
        if r.ok:
            r = s.post(f"{base}/api/v1/drafts/{did}/publish",
                       json={"send": False}, timeout=120)
        if not r.ok:
            log(f"ERRO no Substack (data retroativa): {r.status_code} "
                f"{r.text[:200]}")
        for _ in range(3):
            r = s.get(f"{base}/api/v1/posts/{slug}", timeout=60)
            if r.ok:
                got = datetime.fromisoformat(
                    r.json()["post_date"].replace("Z", "+00:00"))
                if abs((got - want).total_seconds()) < 120:
                    local = want + timedelta(hours=CLOCK_UTC_OFFSET)
                    log("Substack: data do artigo ajustada para "
                        f"{local:%d/%m/%Y %H:%M}.")
                    return
            time.sleep(5)
    except Exception as e:      # noqa: BLE001 — o artigo já está no ar
        log(f"ERRO no Substack (data retroativa): {e}")
    _backdate_failed.set()
    log(f"ERRO: o artigo {base}/p/{slug} saiu, mas não confirmei a data "
        f"original ({want:%d/%m/%Y}). No ar: "
        f"{got.strftime('%d/%m/%Y') if got else 'não consegui ler'}.")


def publish_video_article(video_id: str, title: str, transcript: str,
                          cfg: dict = None,
                          register_digest: bool = True,
                          post_date: float = None):
    """Artigo do vídeo, publicado web-only por padrão. cfg permite o
    Substack próprio de um canal convidado (sem resumo diário).
    post_date e retorno: ver substack_post."""
    sub = cfg or SUBSTACK
    if not _sub_cfg_ok(sub):
        return False
    if not transcript or len(transcript) < 200:
        log(f"Substack: transcrição de {video_id} insuficiente — sem artigo.")
        return False
    posted = False
    try:
        url = f"https://youtu.be/{video_id}"
        system = (
            "Você escreve a versão em texto dos vídeos do próprio autor do "
            "canal, EM PRIMEIRA PESSOA — o artigo é o autor falando "
            "diretamente ao leitor, como se ele mesmo tivesse escrito. NUNCA "
            "se refira ao vídeo, ao 'autor' ou ao 'apresentador' em terceira "
            "pessoa (nada de 'no vídeo ele argumenta'). Preserve os "
            "argumentos, as opiniões, as ironias e o tom direto e coloquial "
            "do original, apenas organizados como texto escrito. Não invente "
            "fatos nem acrescente opiniões que não estejam na transcrição. "
            "Português do Brasil; parágrafos corridos, sem listas e sem "
            "subtítulos. Responda EXATAMENTE neste formato:\n"
            "TITULO: <o título do vídeo com EXATAMENTE as mesmas palavras na "
            "mesma ordem, apenas com a capitalização normalizada para caixa "
            "de frase — maiúscula só na primeira letra, em nomes próprios e "
            "em siglas>\n"
            "RESUMO: <resumo em primeira pessoa, no máximo 200 caracteres>\n"
            "ARTIGO:\n<parágrafos separados por linha em branco>")
        if sub.get("voice"):
            system += ("\nInstruções adicionais de estilo do autor: "
                       + sub["voice"])
        if len(transcript) > ARTICLE_MAX_CHARS:
            log(f"AVISO: transcrição de {video_id} tem {len(transcript)} chars; "
                f"enviando só os primeiros {ARTICLE_MAX_CHARS}.")
        out = ai_generate(system, f"Título do vídeo: {title}\n\n"
                                  f"Transcrição:\n{transcript[:ARTICLE_MAX_CHARS]}",
                          max_tokens=ARTICLE_MAX_TOKENS)
        art = _parse_sections(out or "")
        if not art["artigo"]:
            log(f"Substack: IA não gerou artigo para {video_id}.")
            return False
        # título do vídeo com caixa normalizada pela IA — mas SÓ se as
        # palavras forem idênticas (senão, vale o título original literal)
        def _norm(s):
            return re.sub(r"\W+", "", s.lower(), flags=re.UNICODE)
        cand = (art["titulo"] or "").strip()
        titulo = cand if (cand and title
                          and _norm(cand) == _norm(title)) else (title
                                                                 or cand)
        paras = [p for p in art["artigo"].split("\n\n") if p.strip()]
        paras.append(f"Assista ao vídeo completo: {url}")
        refs_file = TMP_DIR / f"{video_id}.refs.txt"
        if refs_file.exists():
            refs = [l.strip() for l in
                    refs_file.read_text(encoding="utf-8").splitlines()
                    if l.strip()]
            if refs:
                paras.append("Referências:")
                paras += refs
        # canal principal: web-only (o e-mail do dia é o resumo);
        # convidados: com e-mail (1 vídeo/dia = newsletter diária)
        send = bool(sub.get("send_email", cfg is not None))
        posted = substack_post(sub, titulo, art["resumo"], paras,
                               send_email=send,
                               image_url=f"https://i.ytimg.com/vi/{video_id}/"
                                         "maxresdefault.jpg",
                               post_date=post_date)
        if posted:
            _touch_state("article")
            log(f"Substack: artigo publicado "
                f"({'com e-mail' if send and not post_date else 'web-only'}): "
                f"{titulo[:60]}")
            if not register_digest:
                return posted
            with _state_lock:
                data = _load_titles()
                pend = data.setdefault("digest_pending", [])
                pend.append({"id": video_id, "title": titulo,
                             "url": url, "resumo": art["resumo"],
                             "sub_url": posted if isinstance(posted, str)
                                        else ""})
                data["digest_pending"] = pend[-40:]
                _save_titles(data)
    except Exception as e:
        log(f"ERRO no artigo de {video_id}: {e}")
    return posted


def _digest_image(today: str):
    """Gera a arte do boletim com a data do dia carimbada."""
    base_img = BASE_DIR / SUBSTACK.get("digest_image", "resumo_base.png")
    if not base_img.exists():
        return None
    TMP_DIR.mkdir(exist_ok=True)
    out = TMP_DIR / f"resumo_{today}.jpg"
    font = (f"fontfile='{INTRO_FONT.replace(':', chr(92) + ':')}':"
            if Path(INTRO_FONT).exists() else "")
    x = SUBSTACK.get("digest_date_x", 990)
    y = SUBSTACK.get("digest_date_y", 290)
    size = SUBSTACK.get("digest_date_size", 72)
    r = run(["ffmpeg", "-y", "-i", str(base_img),
             "-vf", f"drawtext={font}text='{today}':fontsize={size}:"
                    f"fontcolor=white:x={x}-text_w/2:y={y}",
             "-frames:v", "1", "-q:v", "2", str(out)])
    if r.returncode != 0 or not out.exists():
        return None
    return out


def _file_data_uri(p: Path) -> str:
    import base64
    return ("data:image/jpeg;base64,"
            + base64.b64encode(p.read_bytes()).decode())


def detect_digest() -> None:
    """Agenda o resumo do dia após a hora configurada (fuso do relógio)."""
    if not _substack_ok():
        return
    tz = timezone(timedelta(hours=CLOCK_UTC_OFFSET))
    now_l = datetime.now(tz)
    today = f"{now_l:%Y-%m-%d}"
    data = _load_titles()
    if (now_l.hour >= SUBSTACK.get("digest_hour", 22)
            and data.get("digest_date") != today
            and data.get("digest_pending")):
        if enqueue_job("digest", today, prio=1):
            log("Resumo do dia agendado para publicação.")


def run_digest(today: str) -> None:
    """Boletim com os vídeos desde o último resumo — este VAI por e-mail."""
    data = _load_titles()
    pend = data.get("digest_pending", [])
    if not pend:
        return
    lista = "\n".join(f"{i + 1}. {p['title']}: {p['resumo']}"
                      for i, p in enumerate(pend))
    system = (
        "Você escreve o boletim diário do canal EM PRIMEIRA PESSOA — é o "
        "próprio autor recapitulando para o leitor os assuntos que cobriu "
        "hoje ('hoje eu falei sobre...'), num texto coeso em parágrafos que "
        "costura os temas do dia, no tom direto e coloquial dele. Nunca em "
        "terceira pessoa, sem listas e sem subtítulos. Não invente fatos. "
        "IMPORTANTE: ao tratar do assunto do vídeo N, envolva UMA frase "
        "curta e relevante daquele trecho com a marcação {{N|frase}} — "
        "exatamente esse formato, uma única vez por vídeo (vira o link para "
        "o artigo completo). Português do Brasil. Responda EXATAMENTE "
        "assim:\nTITULO: <título do boletim>\nARTIGO:\n<parágrafos>")
    if SUBSTACK.get("voice"):
        system += ("\nInstruções adicionais de estilo do autor: "
                   + SUBSTACK["voice"])
    out = ai_generate(system, f"Resumos dos vídeos de hoje:\n{lista}")
    art = _parse_sections(out or "")
    if not art["artigo"]:
        log("Substack: IA não gerou o resumo do dia — tento no próximo ciclo.")
        return
    titulo = art["titulo"] or SUBSTACK.get("digest_title", "Resumo do dia")
    # {{N|frase}} -> [frase](url do artigo N); sem URL do artigo, fica só o texto
    url_map = {str(i + 1): p.get("sub_url", "") for i, p in enumerate(pend)}

    def _rep(m):
        u = url_map.get(m.group(1), "")
        return f"[{m.group(2)}]({u})" if u else m.group(2)

    artigo = re.sub(r"\{\{(\d+)\|([^}]+)\}\}", _rep, art["artigo"])
    paras = [p for p in artigo.split("\n\n") if p.strip()]
    paras.append("Os vídeos de hoje:")
    for p in pend:
        if p.get("sub_url"):
            paras.append(f"[{p['title']}]({p['sub_url']}) — "
                         f"[assista ao vídeo]({p['url']})")
        else:
            paras.append(f"{p['title']} — {p['url']}")
    img = _digest_image(today)
    if substack_post(SUBSTACK, titulo, f"O dia no canal, em resumo", paras,
                     send_email=True,
                     image_url=_file_data_uri(img) if img else None):
        if img:
            safe_unlink(img)
        with _state_lock:
            d2 = _load_titles()
            d2["digest_pending"] = []
            d2["digest_date"] = today
            _save_titles(d2)
        log(f"Substack: resumo do dia publicado COM e-mail: {titulo[:60]}")


# -------------------- INSTAGRAM/TIKTOK (AYRSHARE) ---------------------

def build_vertical(video_id: str, title: str):
    """Monta a versão vertical 1080x1920 conforme o layout: faixa superior
    (título + thumbnail + chamada), vídeo com o 1/3 direito cortado e legenda
    re-queimada centrada no novo corte, faixa inferior com o canal.
    Usa o mp4 bruto e o .srt mantidos no tmp/. Retorna o mp4 ou None."""
    raw = TMP_DIR / f"{video_id}.mp4"
    srt = TMP_DIR / f"{video_id}.srt"
    thumb = VIDEO_DIR / f"{video_id}.jpg"
    out = TMP_DIR / f"{video_id}_vert.mp4"
    if not raw.exists():
        log(f"Vertical: mp4 bruto de {video_id} não disponível — pulando.")
        return None
    font = (f"fontfile='{INTRO_FONT.replace(':', chr(92) + ':')}':"
            if Path(INTRO_FONT).exists() else "")

    # título em arquivos por linha (mesma técnica do banner)
    tfiles = []
    for i, ln in enumerate(textwrap.wrap(title or "", width=36)[:3]):
        lf = TMP_DIR / f"{video_id}.v{i}.txt"
        lf.write_text(ln, encoding="utf-8")
        tfiles.append(lf)

    subs = (f",subtitles={srt.name}:force_style='{VERT_SUB_STYLE}'"
            if srt.exists() else "")
    fc = (f"color=c={VERT_BG}:s=1080x1920:r={FPS}[bg];"
          f"[0:v]crop=trunc(iw*{VERT_CROP}/2)*2:ih:0:0,"
          f"scale=1080:-2{subs},fps={FPS}[v0];"
          f"[bg][v0]overlay=0:{VERT_VIDEO_Y}:shortest=1[c0]")
    cur = "c0"
    n = 1
    if thumb.exists():
        fc = f"[1:v]scale=900:-2[tb];" + fc.replace("[c0]", "[cpre]")
        fc += f";[cpre][tb]overlay=90:250[c0]"
        n = 2
    for i, lf in enumerate(tfiles):
        fc += (f";[{cur}]drawtext={font}textfile={lf.name}:fontsize=52:"
               f"fontcolor={VERT_TEXTCOL}:x=40:y={40 + i * 66}[d{i}]")
        cur = f"d{i}"
    y = 250
    for i, ln in enumerate(VERT_CTA_LINES):
        txt = ln.replace("'", "").replace(":", "\\:")
        if txt.strip():
            fc += (f";[{cur}]drawtext={font}text='{txt}':fontsize=34:"
                   f"fontcolor={VERT_TEXTCOL}:x=480:y={y}[e{i}]")
            cur = f"e{i}"
        y += 46
    chan = VERT_CHANNEL_TEXT.replace("'", "").replace(":", "\\:")
    fc += (f";[{cur}]drawtext={font}text='{chan}':fontsize=56:"
           f"fontcolor={VERT_TEXTCOL}:x=(w-text_w)/2:y=1750[vout]")

    cmd = ["ffmpeg", "-y", "-i", f"./{raw.name}"]
    if n == 2:
        cmd += ["-i", str(thumb)]
    cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", "0:a?",
            # margem de 3s: com 180s cravados o contêiner arredonda para 3:01
            # e o YouTube trata como vídeo comum, não Short (causou o loop de
            # realimentação de reprocessar o próprio Short)
            "-t", str(max(1, AYR_MAX_SECONDS - 3)),
            "-c:v", "libx264", "-preset", X264_PRESET,
            "-b:v", VERT_BITRATE, "-maxrate", VERT_BITRATE,
            "-bufsize", "7000k", "-g", str(FPS * 2),
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            "-movflags", "+faststart", f"./{out.name}"]
    r = run(cmd, cwd=str(TMP_DIR))
    for lf in tfiles:
        safe_unlink(lf)
    if r.returncode != 0 or not out.exists():
        log(f"ERRO na versão vertical de {video_id}: "
            f"{r.stderr.strip()[-300:]}")
        return None
    return out


def ayrshare_post(video_path: Path, caption: str, comment: str,
                  title: str = "", platforms: list = None,
                  profile_key: str = "", fb_reels: bool = False,
                  api_key: str = "") -> None:
    """Envia o vídeo à Ayrshare e publica nas plataformas configuradas,
    com o primeiro comentário em seguida.
    platforms: lista de plataformas (padrão AYR_PLATFORMS);
    profile_key: Profile-Key de outro perfil da Ayrshare (contas de outro
    canal) — vazio usa o perfil principal; fb_reels: Facebook como Reels;
    api_key: API key de OUTRA conta Ayrshare (vazio = AYRSHARE_API_KEY).
    Sem profile_key, usa AYRSHARE_PROFILE_KEY (perfil das contas do canal
    principal); vazio = perfil principal da conta."""
    import requests
    import ayr_resposta
    hdr = {"Authorization": f"Bearer {api_key or AYRSHARE_API_KEY}"}
    pk = profile_key or ("" if api_key else AYRSHARE_PROFILE_KEY)
    if pk:
        hdr["Profile-Key"] = pk
    platforms = platforms or AYR_PLATFORMS
    r = requests.get("https://api.ayrshare.com/api/media/uploadUrl",
                     params={"contentType": "video/mp4",
                             "fileName": video_path.name},
                     headers=hdr, timeout=60)
    if not r.ok:
        raise RuntimeError(f"uploadUrl {r.status_code}: {r.text[:300]}")
    j = r.json()
    log(f"Ayrshare: enviando {video_path.name} "
        f"({video_path.stat().st_size / 1e6:.0f} MB)...")
    with open(video_path, "rb") as f:
        r2 = requests.put(j["uploadUrl"], data=f,
                          headers={"Content-Type": "video/mp4"}, timeout=3600)
    r2.raise_for_status()
    def _comment(pid: str, plats: str) -> None:
        for _attempt in range(3):  # o post pode demorar a ficar ativo
            rc = requests.post("https://api.ayrshare.com/api/comments",
                               json={"id": pid, "comment": comment[:500]},
                               headers=hdr, timeout=120)
            if rc.ok:
                log(f"Ayrshare: primeiro comentário publicado ({plats}).")
                return
            time.sleep(90)
        log(f"AVISO: comentário Ayrshare falhou ({plats}): {rc.text[:200]}")

    # YouTube vai em chamada SEPARADA: uma falha/re-tentativa dele nunca
    # duplica os posts do Instagram/TikTok (aprendido na prática)
    groups = []
    others = [p for p in platforms if p.lower() != "youtube"]
    if others:
        groups.append(others)
    if any(p.lower() == "youtube" for p in platforms):
        groups.append(["youtube"])
    for plats in groups:
        body = {"post": caption[:2200], "platforms": plats,
                "mediaUrls": [j["accessUrl"]], "isVideo": True}
        if fb_reels and any(p.lower() == "facebook" for p in plats):
            dur = video_duration(video_path) or 0
            if dur <= 90:          # limite de duração dos Reels do Facebook
                body["faceBookOptions"] = {"reels": True,
                                           "title": (title or caption)[:255]}
            else:
                log(f"Ayrshare: {dur:.0f}s > 90s — Facebook como vídeo "
                    "comum (não Reels).")
        if plats == ["youtube"]:
            body["youTubeOptions"] = {
                # NÃO anexar "#Shorts" aqui: a Ayrshare acrescenta sozinha
                # (shorts=True); 80 chars garante nunca passar dos 100
                "title": (title or caption)[:80],
                "visibility": "public",  # padrão deles é private!
                "shorts": True}
        r3 = requests.post("https://api.ayrshare.com/api/post",
                           json=body, headers=hdr, timeout=300)
        try:
            j3 = r3.json()
        except ValueError:
            j3 = {}
        res = ayr_resposta.ler(j3)
        ok_plats = [str(x.get("platform")) for x in res["postIds"]
                    if x.get("status") == "success"]
        for err in res["errors"]:
            log(f"ERRO Ayrshare ({err.get('platform', '?')}): "
                f"{str(err.get('message', err))[:250]}")
        if not ok_plats:
            if not res["errors"]:
                log(f"ERRO Ayrshare ({'/'.join(plats)}): publicação não "
                    f"confirmada, HTTP {r3.status_code}: "
                    + (ayr_resposta.para_log(j3) if j3 else r3.text[:300]))
            continue
        pid = res["id"]
        log(f"Ayrshare: publicado em {', '.join(ok_plats)} (id {pid}).")
        if comment and pid:
            _comment(pid, "/".join(plats))


def post_to_socials(video_id: str, title: str) -> None:
    """Versão vertical -> Ayrshare. Limpa os temporários ao final."""
    raw = TMP_DIR / f"{video_id}.mp4"
    srt = TMP_DIR / f"{video_id}.srt"
    vert = None
    try:
        if not AYRSHARE_ENABLED or not AYRSHARE_API_KEY:
            return
        # trava de envio único: aconteça o que acontecer, cada vídeo só é
        # enviado UMA vez à Ayrshare
        with _state_lock:
            data = _load_titles()
            sent = data.setdefault("ayr_sent", [])
            if video_id in sent:
                log(f"Ayrshare: {video_id} já foi enviado — não reenviando.")
                return
            sent.append(video_id)
            data["ayr_sent"] = sent[-300:]
            _save_titles(data)
        vert = build_vertical(video_id, title)
        if vert:
            url = f"https://youtu.be/{video_id}"
            ayrshare_post(vert,
                          AYR_CAPTION_TEMPLATE.format(title=title, url=url),
                          AYR_COMMENT_TEMPLATE.format(title=title, url=url),
                          title=title)
    except Exception as e:
        log(f"ERRO ao publicar via Ayrshare ({video_id}): {e}")
    finally:
        safe_unlink(raw)
        safe_unlink(srt)
        if vert:
            safe_unlink(vert)


# ------------------- REPLICAÇÃO DE SHORTS (outro canal) ----------------

def _sr(key, default=None):
    return SHORT_REPOST.get(key, default)


def short_repost_ok() -> bool:
    if not _sr("enabled"):
        return False
    return bool(_sr("channel_url") or PROMO_CHANNEL_URL)


def _sr_x_creds():
    """Conta X do canal replicado; vazio = conta principal (se X_ENABLED)."""
    ck = [_sr("x_api_key"), _sr("x_api_secret"), _sr("x_access_token"),
          _sr("x_access_token_secret")]
    if all(ck):
        return {"api_key": ck[0], "api_secret": ck[1],
                "access_token": ck[2], "access_token_secret": ck[3]}
    if X_ENABLED and X_API_KEY:
        return {"api_key": X_API_KEY, "api_secret": X_API_SECRET,
                "access_token": X_ACCESS_TOKEN,
                "access_token_secret": X_ACCESS_TOKEN_SECRET}
    return None


def x_post_file(mp4: Path, text: str, creds: dict, label: str) -> bool:
    """Posta um arquivo de vídeo no X como está (sem corte/endcard/reply)."""
    try:
        import tweepy
    except ImportError:
        log("AVISO: tweepy não instalado — post no X pulado.")
        return False
    auth = tweepy.OAuth1UserHandler(creds["api_key"], creds["api_secret"],
                                    creds["access_token"],
                                    creds["access_token_secret"])
    api = tweepy.API(auth)
    client = tweepy.Client(consumer_key=creds["api_key"],
                           consumer_secret=creds["api_secret"],
                           access_token=creds["access_token"],
                           access_token_secret=creds["access_token_secret"])
    dur = video_duration(mp4) or 0
    category = "amplify_video" if dur > 140 else "tweet_video"
    for i in range(3):
        try:
            log(f"X: enviando {label} ({category}, {dur:.0f}s)...")
            media = api.media_upload(str(mp4), chunked=True,
                                     media_category=category)
            client.create_tweet(text=text[:280], media_ids=[media.media_id])
            log(f"X: postado {label}.")
            return True
        except Exception as e:
            transient = any(t in str(e) for t in (
                "Failed to send request", "Connection", "SSL", "timed out",
                "Timeout", "Temporarily"))
            if transient and i < 2:
                log(f"X: falha de rede ({str(e)[:100]}) — tentando de novo em 60s")
                time.sleep(60)
            else:
                log(f"ERRO ao postar {label} no X: {e}")
                return False
    return False


def _sr_state() -> dict:
    return _load_titles().get("short_repost", {"seen": [], "posted": []})


def _sr_save(state: dict) -> None:
    with _state_lock:
        data = _load_titles()
        state["seen"] = state["seen"][-200:]
        state["posted"] = state["posted"][-200:]
        data["short_repost"] = state
        _save_titles(data)


def repost_short(sid: str) -> int:
    """Baixa o short e replica: X (texto = título) e Ayrshare (legenda =
    título). Sem legenda queimada, sem corte, sem link. Retorna quantas
    publicações deram certo (0 = nada publicado → pode tentar de novo)."""
    TMP_DIR.mkdir(exist_ok=True)
    stem = TMP_DIR / f"sr_{sid}"
    raw = TMP_DIR / f"sr_{sid}_raw.mp4"
    mp4 = stem.with_suffix(".mp4")
    info_path = TMP_DIR / f"sr_{sid}_raw.info.json"
    ok_count = 0
    try:
        # prefere H.264 (avc1); o YouTube costuma servir AV1/VP9 em .mp4,
        # que a API do X recusa ("media IDs are invalid")
        r = run(ytdlp_cmd() + [
            "-f", "bv*[vcodec^=avc1][height<=1920]+ba[ext=m4a]/"
                  "bv*[ext=mp4][height<=1920]+ba[ext=m4a]/b[ext=mp4]/b",
            "--merge-output-format", "mp4", "--write-info-json",
            "-o", str(raw), f"https://www.youtube.com/watch?v={sid}"])
        if r.returncode != 0 or not raw.exists():
            if ignore_age(sid, r.stderr, "replicação de shorts"):
                return 0
            log(f"ERRO no download do short {sid} p/ replicação: "
                f"{(r.stdout or '').strip()[-200:]}")
            return 0
        # recodifica sempre: garante H.264 yuv420p + AAC, timestamps limpos
        # (o merge do yt-dlp avisa DTS não-monotônico) e faststart
        r = run(["ffmpeg", "-y", "-i", str(raw),
                 "-c:v", "libx264", "-preset", X264_PRESET, "-crf", "23",
                 "-pix_fmt", "yuv420p", "-r", "30",
                 "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
                 "-movflags", "+faststart", str(mp4)])
        if r.returncode != 0 or not mp4.exists():
            log(f"ERRO ao recodificar o short {sid}: "
                f"{(r.stdout or '').strip()[-300:]}")
            return 0
        title = ""
        if info_path.exists():   # título SEMPRE do .info.json (UTF-8)
            try:
                title = json.loads(info_path.read_text(encoding="utf-8")
                                   ).get("title", "") or ""
            except Exception:
                title = ""
        title = title or _load_titles().get("shorts", {}).get(sid, "") or sid
        text = (_sr("text_template") or "{title}").format(
            title=title, url=f"https://youtube.com/shorts/{sid}")
        label = f"short {sid} «{title[:50]}»"
        creds = _sr_x_creds()
        if _sr("x", True) and creds:
            if x_post_file(mp4, text, creds, label):
                ok_count += 1
        plats = _sr("platforms") or ["instagram", "facebook", "tiktok"]
        ayr_key = _sr("ayrshare_api_key", "") or AYRSHARE_API_KEY
        if plats and ayr_key:
            try:
                ayrshare_post(mp4, text, "", title=title, platforms=plats,
                              profile_key=_sr("ayrshare_profile_key", ""),
                              fb_reels=_sr("facebook_reels", True),
                              api_key=ayr_key)
                ok_count += 1
            except Exception as e:
                log(f"ERRO Ayrshare ao replicar {label}: {e}")
        elif plats:
            log("Replicação: sem API key da Ayrshare (ayrshare_api_key / "
                "AYRSHARE_API_KEY) — Instagram/Facebook/TikTok pulados.")
        return ok_count
    finally:
        for f in TMP_DIR.glob(f"sr_{sid}*"):
            safe_unlink(f)


def short_repost_watcher() -> None:
    """Thread independente: a cada N s olha os shorts mais recentes do canal
    e replica os que ainda não viu. Na 1ª execução só registra os atuais
    (não dispara o acervo inteiro)."""
    url = _sr("channel_url") or PROMO_CHANNEL_URL
    every = int(_sr("check_every", 600))
    window = int(_sr("window", 5))
    first = True
    while True:
        try:
            r = run(ytdlp_cmd() + ["--flat-playlist", "--playlist-end",
                                   str(window), "--print", "%(id)s", url])
            ids = [l.strip() for l in (r.stdout or "").splitlines()
                   if l.strip()]
            if r.returncode != 0 or not ids:
                log("Replicação: falha ao listar shorts: "
                    f"{(r.stdout or '').strip()[-150:]}")
            else:
                st = _sr_state()
                known = set(st["seen"]) | set(st["posted"])
                new = [i for i in ids if i not in known and not is_skipped(i)]
                if first and not st["seen"] and not st["posted"] \
                        and not _sr("post_existing", False):
                    st["seen"] = ids
                    _sr_save(st)
                    log(f"Replicação: {len(ids)} shorts atuais registrados; "
                        "só os próximos serão replicados.")
                    new = []
                for sid in reversed(new):   # do mais antigo p/ o mais novo
                    st = _sr_state()
                    if sid in st["posted"]:
                        continue
                    st["posted"].append(sid)   # trava ANTES de postar
                    _sr_save(st)
                    log(f"Replicação: short novo {sid}.")
                    if repost_short(sid) == 0 and not is_skipped(sid):
                        # nada saiu em lugar nenhum: sem risco de duplicar,
                        # então volta para a fila (máx. 3 tentativas)
                        st = _sr_state()
                        fails = st.setdefault("fails", {})
                        fails[sid] = fails.get(sid, 0) + 1
                        if fails[sid] < 3 and sid in st["posted"]:
                            st["posted"].remove(sid)
                            log(f"Replicação: {sid} não foi publicado — "
                                f"nova tentativa no próximo ciclo "
                                f"({fails[sid]}/3).")
                        else:
                            log(f"Replicação: {sid} desistindo após "
                                f"{fails[sid]} tentativas.")
                        _sr_save(st)
        except Exception as e:
            log(f"ERRO na replicação de shorts: {e}")
        first = False
        time.sleep(every)


# ------------------------- POST NO X ----------------------------------

def make_endcard(video_id: str, out_ts: Path, thumb_dir: Path = None) -> bool:
    """Tela final de 10s para posts cortados no X: fundo escuro, thumbnail,
    'Veja o vídeo completo no YouTube' e o link escrito na imagem."""
    thumb = (thumb_dir or VIDEO_DIR) / f"{video_id}.jpg"
    font = (f"fontfile='{INTRO_FONT.replace(':', chr(92) + ':')}':"
            if Path(INTRO_FONT).exists() else "")
    cmd = ["ffmpeg", "-y", "-f", "lavfi",
           "-i", f"color=c=0x111111:s={WIDTH}x{HEIGHT}:r={FPS}:d=10"]
    if thumb.exists():
        cmd += ["-loop", "1", "-t", "10", "-i", str(thumb)]
        fc = ("[1:v]scale=1120:630[t];"
              "[0:v][t]overlay=(W-w)/2:(H-h)/2+20[v1];")
        base, a_idx = "[v1]", 2
    else:
        fc, base, a_idx = "", "[0:v]", 1
    cmd += ["-f", "lavfi", "-t", "10", "-i", "anullsrc=r=44100:cl=stereo"]
    fc += (f"{base}drawtext={font}text='Veja o vídeo completo no YouTube':"
           f"fontsize=58:fontcolor=white:x=(w-text_w)/2:y=80[v2];"
           f"[v2]drawtext={font}text='O link está no primeiro reply':"
           f"fontsize=42:fontcolor=0xCCCCCC:x=(w-text_w)/2:y=165[v3];"
           f"[v3]drawtext={font}text='youtu.be/{video_id}':fontsize=48:"
           f"fontcolor=0x3EA6FF:x=(w-text_w)/2:y=h-150,format=yuv420p[vout]")
    cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", f"{a_idx}:a",
            "-c:v", "libx264", "-preset", X264_PRESET,
            "-b:v", VIDEO_BITRATE, "-maxrate", VIDEO_BITRATE,
            "-bufsize", "9000k",
            "-g", str(FPS * 2), "-keyint_min", str(FPS * 2),
            "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", AUDIO_BITRATE, "-ar", "44100", "-ac", "2",
            "-f", "mpegts", str(out_ts)]
    r = run(cmd)
    if r.returncode != 0 or not out_ts.exists():
        log(f"AVISO: falha ao gerar a tela final "
            f"({r.stderr.strip()[-200:]}) — cortando sem aviso.")
        return False
    return True


def build_x_mp4(video_id: str, limit: float, src_dir: Path = None):
    """Monta o mp4 para o X. Se precisar cortar, os últimos 10s viram a tela
    'Veja o vídeo completo no YouTube'. Retorna (mp4, duração) ou None."""
    src_dir = src_dir or VIDEO_DIR
    src = src_dir / f"{video_id}.ts"
    mp4 = TMP_DIR / f"{video_id}_x.mp4"
    TMP_DIR.mkdir(exist_ok=True)
    dur = video_duration(src) or 0
    work, eff_dur, aux = src, dur, []

    if limit and dur > limit:
        log(f"X: {video_id} tem {dur:.0f}s — cortando para {limit:.0f}s.")
        main = TMP_DIR / f"{video_id}_xmain.ts"
        card = TMP_DIR / f"{video_id}_xcard.ts"
        comb = TMP_DIR / f"{video_id}_xcomb.ts"
        lst = TMP_DIR / f"{video_id}_xlist.txt"
        aux = [main, card, comb, lst]
        has_card = X_ENDCARD and make_endcard(video_id, card,
                                              thumb_dir=src_dir)
        cut_t = max(limit - 10, 1) if has_card else limit
        r = run(["ffmpeg", "-y", "-i", str(src), "-t", f"{cut_t:.3f}",
                 "-c", "copy", str(main)])
        if r.returncode != 0 or not main.exists():
            log(f"ERRO ao cortar {video_id} para o X: "
                f"{r.stderr.strip()[-200:]}")
            for f in aux:
                f.unlink(missing_ok=True)
            return None
        work = main
        if has_card:
            lst.write_text(f"file '{main.as_posix()}'\n"
                           f"file '{card.as_posix()}'\n", encoding="utf-8")
            r = run(["ffmpeg", "-y", "-f", "concat", "-safe", "0",
                     "-i", str(lst), "-c", "copy", str(comb)])
            if r.returncode == 0 and comb.exists():
                work = comb
        eff_dur = limit

    # cabe no teto de tamanho da API? senão, recomprime em 720p para caber
    budget = X_TARGET_SIZE_MB * 1024 * 1024
    cmd = ["ffmpeg", "-y", "-i", str(work)]
    if work.stat().st_size <= budget:
        cmd += ["-c", "copy", "-bsf:a", "aac_adtstoasc"]
    else:
        v_kbps = max(400, int(budget * 8 / 1000 / eff_dur) - 128)
        log(f"X: {video_id} é grande demais — recomprimindo em 720p @ "
            f"{v_kbps}k para caber em {X_TARGET_SIZE_MB} MB "
            "(leva alguns minutos).")
        cmd += ["-vf", "scale=1280:720", "-c:v", "libx264",
                "-preset", X264_PRESET, "-b:v", f"{v_kbps}k",
                "-maxrate", f"{v_kbps}k", "-bufsize", f"{v_kbps * 2}k",
                "-c:a", "aac", "-b:a", "128k"]
    cmd += ["-movflags", "+faststart", str(mp4)]
    r = run(cmd)
    for f in aux:
        safe_unlink(f)
    if r.returncode != 0 or not mp4.exists():
        log(f"ERRO ao preparar mp4 para o X: {r.stderr.strip()[-300:]}")
        return None
    return mp4, eff_dur


def post_to_x(video_id: str, title: str, src_dir: Path = None,
              creds: dict = None, text_template: str = None) -> None:
    """Posta o vídeo processado no X. Falhas não interrompem o pipeline.
    creds permite postar em outra conta (canais convidados);
    text_template substitui o X_TEXT_TEMPLATE global."""
    if creds is None:
        if not X_ENABLED:
            return
        creds = {"api_key": X_API_KEY, "api_secret": X_API_SECRET,
                 "access_token": X_ACCESS_TOKEN,
                 "access_token_secret": X_ACCESS_TOKEN_SECRET}
    try:
        import tweepy
    except ImportError:
        log("AVISO: tweepy não instalado (python -m pip install tweepy) — "
            "post no X pulado.")
        return

    src_dir = src_dir or VIDEO_DIR
    src = src_dir / f"{video_id}.ts"
    dur = video_duration(src) or 0
    if dur > X_MAX_VIDEO_SECONDS and X_IF_TOO_LONG == "skip":
        log(f"X: {video_id} tem {dur:.0f}s (limite {X_MAX_VIDEO_SECONDS}s) "
            "— post pulado.")
        return

    built = build_x_mp4(video_id, X_MAX_VIDEO_SECONDS, src_dir=src_dir)
    if not built:
        return
    mp4, eff_dur = built
    try:
        auth = tweepy.OAuth1UserHandler(
            creds["api_key"], creds["api_secret"],
            creds["access_token"], creds["access_token_secret"])
        api = tweepy.API(auth)
        client = tweepy.Client(
            consumer_key=creds["api_key"], consumer_secret=creds["api_secret"],
            access_token=creds["access_token"],
            access_token_secret=creds["access_token_secret"])
        text = (text_template or X_TEXT_TEMPLATE).format(
            title=title, url=f"https://youtu.be/{video_id}")[:280]

        def send(path, category):
            log(f"X: enviando vídeo {video_id} ({category})...")
            media = api.media_upload(str(path), chunked=True,
                                     media_category=category)
            resp = client.create_tweet(text=text, media_ids=[media.media_id])
            if X_REPLY_TEMPLATE:
                reply = X_REPLY_TEMPLATE.format(
                    title=title, url=f"https://youtu.be/{video_id}")[:280]
                try:
                    client.create_tweet(text=reply,
                                        in_reply_to_tweet_id=resp.data["id"])
                    log("X: reply com o link publicado.")
                except Exception as e:
                    log(f"AVISO: post ok, mas o reply com o link falhou: {e}")

        def send_with_retry(path, category, attempts=3):
            """Refaz o envio em caso de falha de rede (upload longo cai às vezes)."""
            for i in range(attempts):
                try:
                    return send(path, category)
                except Exception as e:
                    transient = any(s in str(e) for s in (
                        "Failed to send request", "Connection", "SSL",
                        "timed out", "Timeout", "Temporarily"))
                    if transient and i < attempts - 1:
                        log(f"X: falha de rede no envio "
                            f"({str(e)[:120]}) — nova tentativa em 60s...")
                        time.sleep(60)
                    else:
                        raise

        # vídeos >2min via API exigem a categoria amplify_video (mesmo Premium)
        category = "amplify_video" if eff_dur > 140 else "tweet_video"
        try:
            send_with_retry(mp4, category)
            log(f"X: postado {video_id}.")
        except Exception as e:
            m = re.search(r"longer than (\d+) minutes?", str(e))
            if category == "amplify_video" and m:
                new_limit = int(m.group(1)) * 60 - 1  # 1s de margem
                log(f"X: a conta aceita no máximo {m.group(1)} min via API — "
                    f"reenviando cortado em {new_limit}s.")
                built = build_x_mp4(video_id, new_limit, src_dir=src_dir)
                if not built:
                    raise
                mp4, eff2 = built
                send_with_retry(mp4,
                                "amplify_video" if eff2 > 140 else "tweet_video")
                log(f"X: postado {video_id} (cortado em {new_limit}s).")
            else:
                raise
    except Exception as e:
        log(f"ERRO ao postar no X ({video_id}): {e}")
    finally:
        safe_unlink(mp4)


# ---------------------------- MONITOR ---------------------------------

def latest_video_ids(limit: int = None) -> list:
    """IDs dos últimos uploads do canal, do mais novo ao mais antigo."""
    r = run(ytdlp_cmd() + [
        "--flat-playlist",
        "--playlist-end", str(limit or MAX_VIDEOS + PRUNE_MARGIN
                              + FETCH_WINDOW_EXTRA),
        "--print", "%(id)s", CHANNEL_URL,
    ])
    if r.returncode != 0:
        log(f"ERRO ao consultar o canal: {r.stderr.strip()[-400:]}")
        return []
    return [l.strip() for l in r.stdout.splitlines() if l.strip()]


def _classic_dir() -> Path:
    return GUESTS_DIR / _slug(CLASSIC.get("name", "classic"))


def download_and_normalize(video_id: str, out_dir: Path = None, cut_end=None,
                           keep_temp: bool = False):
    """Baixa, corta o final, legenda e converte para .ts padronizado.
    Retorna (ok, título). out_dir/cut_end permitem canais convidados.
    keep_temp mantém o mp4 bruto e o .srt no tmp/ (p/ a versão vertical)."""
    out_dir = out_dir or VIDEO_DIR
    cut_end = CUT_END_SECONDS if cut_end is None else cut_end
    out_file = out_dir / f"{video_id}.ts"
    if out_file.exists():
        return True, None

    TMP_DIR.mkdir(exist_ok=True)
    raw = TMP_DIR / f"{video_id}.mp4"
    srt = TMP_DIR / f"{video_id}.srt"

    log(f"Baixando {video_id}...")
    r = run(ytdlp_cmd() + [
        "-f", "bv*[height<=1080]+ba/b[height<=1080]/b",
        "--merge-output-format", "mp4",
        "--write-info-json",
        "--write-thumbnail", "--convert-thumbnails", "jpg",
        "-o", str(raw),
        f"https://www.youtube.com/watch?v={video_id}",
    ])
    if r.returncode != 0 or not raw.exists():
        classic = bool(CLASSIC.get("url")) and out_dir == _classic_dir()
        if ignore_age(video_id, r.stderr,
                      "ANCAPSU" if out_dir == VIDEO_DIR else out_dir.name,
                      quiet=classic):     # do Classic, sai outro no lugar
            return False, None
        log(f"ERRO no download de {video_id}: {r.stderr.strip()[-400:]}")
        return False, None

    # trava anti-realimentação: vídeo vertical (Short) nunca entra no ciclo
    rp = run(["ffprobe", "-v", "error", "-select_streams", "v:0",
              "-show_entries", "stream=width,height", "-of", "csv=p=0",
              str(raw)])
    try:
        first = next((l for l in rp.stdout.splitlines() if l.strip()), "")
        w, h = (int(x) for x in first.split(",")[:2])
        if 0 < w < h:
            log(f"{video_id} é vertical (Short) — descartado do ciclo.")
            mark_skip(video_id)
            safe_unlink(raw)
            return False, None
    except (ValueError, StopIteration):
        pass

    # título e referências lidos do .info.json (sempre UTF-8 — o stdout do
    # yt-dlp.exe sai na codificação regional do Windows e corrompe acentos)
    title = ""
    refs = []
    info = TMP_DIR / f"{video_id}.info.json"
    if info.exists():
        try:
            j = json.loads(info.read_text(encoding="utf-8"))
            title = j.get("title", "")
            refs = _parse_refs(j.get("description", ""))
            if refs:
                (TMP_DIR / f"{video_id}.refs.txt").write_text(
                    "\n".join(refs), encoding="utf-8")
        except Exception as e:
            log(f"AVISO: falha ao ler os metadados de {video_id}: {e}")
        info.unlink(missing_ok=True)

    # banner de abertura: thumbnail (baixada acima) + título, um arquivo
    # por linha (posicionamento vertical manual no filtro)
    thumb = TMP_DIR / f"{video_id}.jpg"
    title_lines = []
    if INTRO_BANNER and title:
        for i, ln in enumerate(textwrap.wrap(title, width=80)[:3]):
            lf = TMP_DIR / f"{video_id}.t{i}.txt"
            lf.write_text(ln, encoding="utf-8")
            title_lines.append(lf)

    # corte dos segundos finais
    t_limit = None
    dur = video_duration(raw)
    if cut_end > 0 and dur and dur > cut_end + 5:
        t_limit = dur - cut_end
    elif cut_end > 0 and dur:
        log(f"AVISO: {video_id} é muito curto ({dur:.0f}s) — não vou cortar o final.")

    # legendas
    srt_ok = None
    if BURN_SUBTITLES:
        try:
            log(f"Transcrevendo {video_id} (Whisper)...")
            if generate_srt(raw, srt):
                srt_ok = srt
                save_to_acervo(video_id, "principal" if out_dir == VIDEO_DIR
                               else out_dir.name, title, refs, srt)
            else:
                log(f"AVISO: nenhuma fala detectada em {video_id} — sem legenda.")
        except Exception as e:
            log(f"AVISO: falha ao legendar {video_id} ({e}) — seguindo sem legenda.")

    log(f"Normalizando {video_id}...")
    ok = normalize(raw, out_file, t_limit=t_limit, srt=srt_ok,
                   thumb=thumb, title_lines=title_lines)
    if not keep_temp:
        safe_unlink(raw)
        safe_unlink(srt)
    for lf in title_lines:
        safe_unlink(lf)
    if ok and thumb.exists():
        # guarda a thumbnail para a tela final dos posts cortados no X
        shutil.move(str(thumb), str(out_dir / f"{video_id}.jpg"))
    else:
        thumb.unlink(missing_ok=True)
    if ok:
        log(f"Pronto: {out_file.name}")
    return ok, title


def detect_classic() -> None:
    """Uma vez por dia (após a hora configurada, no fuso do relógio da live),
    sorteia um vídeo do canal Classic — sem repetir os dos últimos N dias —
    e o coloca na fila; o restante segue o fluxo de canal convidado."""
    if not CLASSIC.get("url"):
        return
    tz = timezone(timedelta(hours=CLOCK_UTC_OFFSET))
    now_l = datetime.now(tz)
    today = f"{now_l:%Y-%m-%d}"
    gdir = _classic_dir()
    gdir.mkdir(parents=True, exist_ok=True)
    data = _load_titles()
    pick = data.get("classic_pick", {})
    age = set(data.get("age", []))      # restrição de idade
    if now_l.hour >= CLASSIC.get("hour", 8) and (
            pick.get("date") != today or pick.get("id") in age):
        r = run(ytdlp_cmd() + ["--flat-playlist", "--print", "%(id)s",
                               CLASSIC["url"]])
        if r.returncode != 0:
            log(f"ERRO ao listar o canal Classic: {r.stderr.strip()[-200:]}")
            return
        pool = [l.strip() for l in r.stdout.splitlines() if l.strip()]
        cutoff = time.time() - CLASSIC.get("no_repeat_days", 7) * 86400
        hist = [h for h in data.get("classic_hist", []) if h[1] >= cutoff]
        recent = {h[0] for h in hist}
        skip = set(data.get("skip", [])) | age
        cands = [i for i in pool if i not in recent and i not in skip]
        if not cands:
            log("Classic: nenhum candidato elegível no sorteio de hoje.")
            return
        vid = random.choice(cands)
        with _state_lock:
            d2 = _load_titles()
            hist.append([vid, time.time()])
            d2["classic_pick"] = {"id": vid, "date": today}
            d2["classic_hist"] = hist[-400:]
            _save_titles(d2)
        log(f"Classic do dia sorteado ({len(cands)} candidatos): {vid}")
        pick = {"id": vid, "date": today}
    vid = pick.get("id")
    if not vid or vid in age:
        return
    if not (gdir / f"{vid}.ts").exists():
        # prioridade igual à dos vídeos novos: com prioridade menor ele era
        # "furado" o dia todo pelas notícias que chegavam depois
        if enqueue_job("guest", vid, cfg=dict(CLASSIC), prio=0):
            log(f"Classic {vid} na fila de processamento.")
    else:
        refs = _referenced_files()
        for f in list(gdir.glob("*.ts")) + list(gdir.glob("*.jpg")):
            if f.stem != vid and f.name not in refs:
                log(f"Removendo classic anterior: {f.name}")
                safe_unlink(f)


def detect_shorts() -> None:
    """Detecção leve: enfileira shorts que faltam, busca títulos e limpa
    os que saíram do rodízio."""
    if not PROMO_ENABLED or not PROMO_CHANNEL_URL:
        return
    SHORTS_DIR.mkdir(exist_ok=True)
    r = run(ytdlp_cmd() + [
        "--flat-playlist", "--playlist-end", str(PROMO_MAX_SHORTS),
        "--print", "%(id)s", PROMO_CHANNEL_URL,
    ])
    if r.returncode != 0:
        log(f"ERRO ao consultar o canal do promo: {r.stderr.strip()[-200:]}")
        return
    ids = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    for sid in [i for i in ids if not (SHORTS_DIR / f"{i}.ts").exists()
                and not is_skipped(i)]:
        enqueue_job("short", sid, prio=1)  # prioridade menor que vídeos
    # títulos dos shorts (para o "AGORA"), incluindo os já convertidos
    known = _load_titles().get("shorts", {})
    for sid in [i for i in ids if (SHORTS_DIR / f"{i}.ts").exists()
                and i not in known][:5]:
        t = fetch_title(sid)
        if t:
            save_short_title(sid, t)
    keep = {f"{i}.ts" for i in ids} | _referenced_files()
    for f in SHORTS_DIR.glob("*.ts"):
        if f.name not in keep:
            log(f"Removendo short antigo: {f.name}")
            safe_unlink(f)


def process_short(sid: str) -> bool:
    """Baixa e converte um short (executado pelo worker)."""
    TMP_DIR.mkdir(exist_ok=True)
    raw = TMP_DIR / f"s_{sid}.mp4"
    log(f"Baixando short {sid}...")
    r = run(ytdlp_cmd() + [
        "-f", "bv*[height<=1920]+ba/b",
        "--merge-output-format", "mp4",
        "-o", str(raw),
        f"https://www.youtube.com/watch?v={sid}",
    ])
    if r.returncode != 0 or not raw.exists():
        if ignore_age(sid, r.stderr, "shorts do promo"):
            return False
        log(f"ERRO no download do short {sid}: {r.stderr.strip()[-200:]}")
        return False
    ok = normalize_short(raw, SHORTS_DIR / f"{sid}.ts")
    safe_unlink(raw)
    if ok:
        log(f"Short {sid} pronto.")
    return ok


def worker() -> None:
    """Consumidor único da fila: downloads, transcrições e conversões rodam
    aqui, em série, sem travar a detecção de vídeos novos."""
    last_dl = 0.0
    while True:
        _prio, _seq, job = _job_q.get()
        try:
            wait = DOWNLOAD_PAUSE - (time.time() - last_dl)
            if wait > 0:
                time.sleep(wait)  # não martelar o YouTube
            last_dl = time.time()
            kind, vid = job["kind"], job["id"]
            if kind == "main":
                if not LIVE_ENABLED:
                    if main_status(vid) == "sent":
                        continue    # publicado entre a detecção e a fila
                    # sobra de execução interrompida: sem o mp4 e o .srt não
                    # dá para gerar a vertical e o artigo — refaz do zero
                    safe_unlink(VIDEO_DIR / f"{vid}.ts")
                ok, title = download_and_normalize(
                    vid, keep_temp=AYRSHARE_ENABLED or _substack_ok())
                if not ok:
                    mark_fail(vid)
                else:
                    clear_fail(vid)
                    save_title(vid, title or "")
                    if LIVE_ENABLED:
                        sync_playlist(_last_ids)
                        log(f"{vid} entrou no loop.")
                    else:
                        log(f"{vid} processado (live desligada) — distribuindo.")
                    silent = bool(job.get("cfg") and job["cfg"].get("silent"))
                    # sem live, quem decide é o detect_main: "posted" também
                    # guarda vídeos só vistos na listagem, nunca publicados
                    if silent or (LIVE_ENABLED and was_posted(vid)):
                        mark_posted(vid)
                        set_main_status(vid, "old")
                        log(f"{vid} é reposição de vídeo antigo — "
                            "sem alerta e sem repostar nas redes.")
                        safe_unlink(TMP_DIR / f"{vid}.mp4")
                        safe_unlink(TMP_DIR / f"{vid}.srt")
                        safe_unlink(TMP_DIR / f"{vid}.refs.txt")
                    else:
                        mark_posted(vid)
                        set_main_status(vid, "sent")
                        _touch_state("video")
                        transcript = srt_to_text(TMP_DIR / f"{vid}.srt")
                        post_to_x(vid, title or "")
                        post_to_socials(vid, title or "")
                        publish_video_article(vid, title or "", transcript)
                        safe_unlink(TMP_DIR / f"{vid}.mp4")
                        safe_unlink(TMP_DIR / f"{vid}.srt")
                        safe_unlink(TMP_DIR / f"{vid}.refs.txt")
            elif kind == "guest":
                g = job["cfg"]
                slug = _slug(g.get("name", ""))
                gdir = GUESTS_DIR / slug
                g_sub = g.get("substack") or {}
                keep = _sub_cfg_ok(g_sub)
                ok, title = download_and_normalize(
                    vid, out_dir=gdir, cut_end=g.get("cut_end"),
                    keep_temp=keep)
                if ok:
                    save_guest_state(slug, vid, title or "")
                    if LIVE_ENABLED:
                        sync_playlist(_last_ids)
                    log(f"{g.get('name')}: {vid} "
                        f"{'entrou no ciclo' if LIVE_ENABLED else 'processado'}.")
                    ck = [g.get("x_api_key"), g.get("x_api_secret"),
                          g.get("x_access_token"),
                          g.get("x_access_token_secret")]
                    if all(ck):
                        post_to_x(vid, title or "", src_dir=gdir,
                                  creds={"api_key": ck[0],
                                         "api_secret": ck[1],
                                         "access_token": ck[2],
                                         "access_token_secret": ck[3]},
                                  text_template=g.get("x_text_template"))
                    if keep:
                        transcript = srt_to_text(TMP_DIR / f"{vid}.srt")
                        publish_video_article(vid, title or "", transcript,
                                              cfg=g_sub,
                                              register_digest=False)
                safe_unlink(TMP_DIR / f"{vid}.mp4")
                safe_unlink(TMP_DIR / f"{vid}.srt")
                safe_unlink(TMP_DIR / f"{vid}.refs.txt")
            elif kind == "recover":
                process_recover(vid)
            elif kind == "digest":
                run_digest(vid)  # vid = data do dia
            elif kind == "short":
                if process_short(vid) and LIVE_ENABLED:
                    sync_playlist(_last_ids)
        except Exception as e:
            log(f"ERRO no processamento ({job['kind']} {job['id']}): {e}")
        finally:
            with _queued_lock:
                _queued.discard(job["key"])


def build_playlist(ids_newest_first: list):
    """Playlist em ordem cronológica + grade de exibição (duração e rótulo
    'AGORA' de cada item). Nos intervalos, alterna a vinheta com o bloco
    promocional (chamada -> short do outro canal -> continuidade)."""
    available = [i for i in ids_newest_first
                 if (VIDEO_DIR / f"{i}.ts").exists()][:MAX_VIDEOS]
    shorts = (sorted(SHORTS_DIR.glob("*.ts"),
                     key=lambda p: p.stat().st_mtime, reverse=True)
              if SHORTS_DIR.exists() else [])
    promo_ok = (PROMO_ENABLED and PROMO_EVERY > 0 and shorts
                and PROMO_INTRO_TS.exists() and PROMO_OUTRO_TS.exists())
    data = _load_titles()
    vtitles = data.get("titles", {})
    stitles = data.get("shorts", {})
    gstate = data.get("guests", {})

    # sequência de vídeos: canal principal em ordem cronológica + convidados
    # inseridos nas posições configuradas
    seq = []
    for i in reversed(available):
        t = vtitles.get(i, "")
        seq.append({"path": VIDEO_DIR / f"{i}.ts",
                    "label": f"{AGORA_PREFIX}{t}" if t else "",
                    "guest": None})
    for g in sorted(_guest_cfgs(), key=lambda x: x.get("position", 999)):
        slug = _slug(g.get("name", ""))
        st = gstate.get(slug)
        if not st:
            continue
        p = GUESTS_DIR / slug / f"{st['id']}.ts"
        if not p.exists():
            continue
        gt = st.get("title", "")
        pos = max(0, min(int(g.get("position", 999)) - 1, len(seq)))
        seq.insert(pos, {"path": p,
                         "label": f"{AGORA_PREFIX}{gt}" if gt else "",
                         "guest": slug})
    if not seq:
        return "", {"total": 0, "entries": []}

    lines, entries, slot, normal_break = [], [], 0, 0

    def add(path: Path, label: str) -> None:
        lines.append(f"file '{path.as_posix()}'")
        entries.append({"d": get_duration_cached(path), "label": label,
                        "f": path.as_posix()})

    n = len(seq)
    for k, item in enumerate(seq):
        add(item["path"], item["label"])
        nxt = seq[(k + 1) % n]
        if item["guest"] or nxt["guest"]:
            # intervalo de convidado: vinhetas específicas, nunca shorts
            added = False
            if item["guest"]:
                o = BASE_DIR / f"{item['guest']}_outro.ts"
                if o.exists():
                    add(o, AGORA_BUMPER_LABEL)
                    added = True
            if nxt["guest"]:
                i_ts = BASE_DIR / f"{nxt['guest']}_intro.ts"
                if i_ts.exists():
                    add(i_ts, AGORA_BUMPER_LABEL)
                    added = True
            if not added and BUMPER_TS.exists():
                add(BUMPER_TS, AGORA_BUMPER_LABEL)
            continue
        # intervalo normal: alterna vinheta/bloco promocional
        if promo_ok and normal_break % PROMO_EVERY == PROMO_EVERY - 1:
            s = shorts[slot % len(shorts)]
            slot += 1
            st = stitles.get(s.stem, "")
            add(PROMO_INTRO_TS, AGORA_BUMPER_LABEL)
            add(s, f"{AGORA_PREFIX}"
                   f"{AGORA_SHORT_TEMPLATE.format(title=st)}" if st else "")
            add(PROMO_OUTRO_TS, AGORA_BUMPER_LABEL)
        elif BUMPER_TS.exists():
            # também entre o último e o primeiro do loop
            add(BUMPER_TS, AGORA_BUMPER_LABEL)
        normal_break += 1
    text = "\n".join(lines) + "\n" if lines else ""
    sched = {"total": round(sum(e["d"] for e in entries), 3),
             "entries": entries}
    return text, sched


def _find_rotation(canonical: list, current: list):
    """k tal que canonical rotacionado por k == current; None se não houver."""
    if len(canonical) != len(current):
        return None
    if not canonical:
        return 0
    for k in range(len(canonical)):
        if (canonical[k] == current[0]
                and canonical[k:] + canonical[:k] == current):
            return k
    return None


def sync_playlist(ids_newest_first: list) -> None:
    """Versão com trava (chamada pelo monitor e pelo worker)."""
    if not ids_newest_first:
        return
    with _pl_lock:
        _sync_playlist_inner(ids_newest_first)


def _sync_playlist_inner(ids_newest_first: list) -> None:
    """Se o CONTEÚDO da playlist mudou, grava em playlist_new.txt e pede
    reinício (o streamer troca o arquivo só com o FFmpeg parado). A playlist
    ativa pode estar rotacionada pela retomada de posição — rotação não conta
    como mudança. A grade do AGORA acompanha a playlist correspondente."""
    desired, sched = build_playlist(ids_newest_first)
    if not desired:
        return
    if PLAYLIST_PENDING.exists():
        current = PLAYLIST_PENDING.read_text(encoding="utf-8")
    elif PLAYLIST.exists():
        current = PLAYLIST.read_text(encoding="utf-8")
    else:
        current = ""
    d_lines = [l for l in desired.splitlines() if l.strip()]
    c_lines = [l for l in current.splitlines() if l.strip()]
    k = _find_rotation(d_lines, c_lines)
    if k is None:
        # conteúdo realmente mudou -> playlist canônica + grade pendentes
        SCHEDULE_PENDING.write_text(json.dumps(sched, ensure_ascii=False),
                                    encoding="utf-8")
        tmp = PLAYLIST_PENDING.with_suffix(".tmp")
        tmp.write_text(desired, encoding="utf-8")
        tmp.replace(PLAYLIST_PENDING)
        restart_event.set()
    elif not PLAYLIST_PENDING.exists():
        # mesmo ciclo (talvez rotacionado); se rótulos mudaram, atualiza a
        # grade ativa alinhada à rotação atual (só o nosso thread a lê)
        ents = sched["entries"]
        sched["entries"] = ents[k:] + ents[:k]
        sched_json = json.dumps(sched, ensure_ascii=False)
        try:
            cur_sched = SCHEDULE_FILE.read_text(encoding="utf-8")
        except OSError:
            cur_sched = ""
        if sched_json != cur_sched:
            SCHEDULE_FILE.write_text(sched_json, encoding="utf-8")


def _referenced_files() -> set:
    """Nomes de arquivos que a playlist ativa ou a pendente ainda usam —
    apagar um desses derruba a transmissão."""
    refs = set()
    for pl in (PLAYLIST, PLAYLIST_PENDING):
        try:
            for l in pl.read_text(encoding="utf-8").splitlines():
                m = re.match(r"file '(.+)'", l.strip())
                if m:
                    refs.add(Path(m.group(1)).name)
        except OSError:
            pass
    return refs


def prune_old(keep_ids: list) -> None:
    keep = ({f"{i}.ts" for i in keep_ids} | {f"{i}.jpg" for i in keep_ids}
            | _referenced_files())
    for f in list(VIDEO_DIR.glob("*.ts")) + list(VIDEO_DIR.glob("*.jpg")):
        if f.name not in keep:
            log(f"Removendo antigo: {f.name}")
            safe_unlink(f)  # se estiver em uso, tenta no próximo ciclo


# ----------------------------- ROTEIROS --------------------------------

_roteiros_thread = None


def _gerador_roteiros():
    """Gerador configurado, ou None se desligado ou sem requisito."""
    import importlib.util
    import roteiros
    if not {**roteiros.PADROES, **ROTEIROS}["enabled"]:
        return None
    if not ANTHROPIC_API_KEY:
        log("[roteiros] AVISO: sem ANTHROPIC_API_KEY no config.py.")
        return None
    if importlib.util.find_spec("anthropic") is None:
        log("ERRO nos roteiros: falta a biblioteca da Anthropic. Instale com: "
            f'"{sys.executable}" -m pip install anthropic')
        return None
    return roteiros.Gerador(ROTEIROS, ANTHROPIC_API_KEY, log, notify,
                            CLOCK_UTC_OFFSET)


def detect_roteiros() -> None:
    """Em cada horário configurado, escreve um roteiro em uma thread própria:
    leva vários minutos e não pode atrasar a detecção nem as publicações."""
    global _roteiros_thread
    try:
        if not _revisao:        # sem a página, ninguém aprovaria
            return
        if _roteiros_thread and _roteiros_thread.is_alive():
            return
        g = _gerador_roteiros()
        if g and g.na_hora():
            _roteiros_thread = threading.Thread(target=g.executar, daemon=True,
                                                name="roteiros")
            _roteiros_thread.start()
    except Exception as e:
        log(f"ERRO nos roteiros: {e}")


_revisao = None     # configuração da página de revisão, quando no ar
_posts = None       # posts.Posts, quando ligado


def start_revisao() -> None:
    """Página em que o Ricardo aprova posts e roteiros (revisao.py) e quem
    faz o vídeo dos aprovados (producao.py). Sem a página não há quem aprove,
    então nem posts nem roteiros são gerados."""
    global _revisao
    try:
        import corretor
        import producao
        import revisao
        import roteiros

        def gerador():
            return roteiros.Gerador(ROTEIROS, ANTHROPIC_API_KEY, log, notify,
                                    CLOCK_UTC_OFFSET)

        pagina = revisao.configuracao()
        srv = revisao.abrir(pagina, log, lambda *a: corretor.revisar(
            gerador(), *a))
        threading.Thread(target=srv.serve_forever, daemon=True,
                         name="revisao").start()
        p = producao.Producao(gerador, log)
        threading.Thread(target=p.produtor, daemon=True,
                         name="producao").start()
        _revisao = pagina
        log(f"[revisao] página em {pagina['endereco']}")
    except Exception as e:      # noqa: BLE001 — não impede a distribuição
        log("ERRO na revisão: a página não abriu, e sem ela não faço posts nem "
            f"roteiros: {type(e).__name__}: {e}")


def start_posts() -> None:
    """Posts de texto no X (posts.py)."""
    global _posts
    try:
        import posts
        cfg = posts.configuracao()
        if not cfg["enabled"] or not _revisao:
            log("[posts] desligado" + (": sem a página de revisão"
                                       if cfg["enabled"] else ""))
            return
        if not ANTHROPIC_API_KEY:
            raise ValueError("falta ANTHROPIC_API_KEY no config.py")
        _posts = posts.Posts(cfg, ANTHROPIC_API_KEY, log, notify,
                             CLOCK_UTC_OFFSET, _revisao["endereco"])
        threading.Thread(target=_posts.publicador, daemon=True,
                         name="publicador").start()
        log(f"[posts] LIGADO: {', '.join(posts.contas())}")
    except Exception as e:      # noqa: BLE001 — não impede a distribuição
        log(f"ERRO nos posts: não liguei: {type(e).__name__}: {e}")


def detect_posts() -> None:
    try:
        if _posts:
            _posts.verificar()
    except Exception as e:      # noqa: BLE001
        log(f"ERRO nos posts: {type(e).__name__}: {e}")


_redes_thread = None
_redes_espera = 0.0


def detect_redes() -> None:
    """Publica no Instagram, TikTok e X os vídeos da Sibila que ficaram
    públicos no YouTube (redes.py). Em thread própria: o envio é demorado."""
    global _redes_thread

    def rodar():
        global _redes_espera
        try:
            import redes
            redes.verificar(roteiros.Gerador(
                ROTEIROS, ANTHROPIC_API_KEY, log, notify, CLOCK_UTC_OFFSET))
        except Exception as e:      # noqa: BLE001 — não afeta a distribuição
            _redes_espera = time.time() + 3600
            log(f"ERRO nas redes: {e} (nova tentativa em 1 h)")

    try:
        import roteiros
        if time.time() < _redes_espera or (_redes_thread
                                           and _redes_thread.is_alive()):
            return
        _redes_thread = threading.Thread(target=rodar, daemon=True,
                                         name="redes")
        _redes_thread.start()
    except Exception as e:          # noqa: BLE001
        log(f"ERRO nas redes: {e}")


# ---------------- CANAL PRINCIPAL SEM LIVE (LIVE_ENABLED=False) ---------
# Situação de cada vídeo em titles.json["main"]["status"][id] = [situação, ts]:
#   locked = exclusivo para membros na última checagem
#   new    = para distribuir (fica assim até publicar, sobrevive a reinício)
#   sent   = distribuído (gravado ANTES de postar: nunca publica em dobro)
#   old    = já era público quando o programa começou a acompanhar, ou passou
#            do prazo
# A posição na listagem não serve de critério: o vídeo exclusivo aparece nela
# horas antes de virar público, e era dado como conhecido sem ter sido postado.

MAIN_PROBES = 10    # consultas de vídeo por ciclo, para não martelar o YouTube
_MEMBERS_RE = re.compile(r"join this channel|members[- ]only|"
                         r"channel's members|membros", re.I)


def main_status(vid: str) -> str:
    st = _load_titles().get("main", {}).get("status", {}).get(vid)
    return st[0] if st else ""


def set_main_status(vid: str, status: str) -> None:
    with _state_lock:
        data = _load_titles()
        sts = data.setdefault("main", {}).setdefault("status", {})
        sts[vid] = [status, time.time()]
        if len(sts) > 400:
            for k in sorted(sts, key=lambda k: sts[k][1])[:len(sts) - 400]:
                del sts[k]
        _save_titles(data)


def _main_since(now: float) -> float:
    """Início do acompanhamento: o que já era público antes não é novidade."""
    with _state_lock:
        data = _load_titles()
        m = data.setdefault("main", {})
        if "since" not in m:
            m["since"] = now
            _save_titles(data)
            log("Canal principal: acompanhamento iniciado — só o que ficar "
                "público a partir de agora é distribuído.")
        return m["since"]


def _read_publish_requests() -> None:
    """Pedidos manuais (python ancapsi.py publicar <id>)."""
    if not PUBLISH_FILE.exists():
        return
    ids = PUBLISH_FILE.read_text(encoding="utf-8").split()
    for vid in dict.fromkeys(ids):
        if main_status(vid) == "sent":
            log(f"{vid} já foi distribuído — pedido manual ignorado.")
            continue
        clear_fail(vid)
        forget_age(vid)
        set_main_status(vid, "new")
        log(f"{vid}: distribuição pedida manualmente — na fila.")
    PUBLISH_FILE.unlink()


def detect_main(ids_all: list) -> list:
    """Sem live: descobre os vídeos que ficaram públicos e os enfileira.
    Retorna os ids ainda por distribuir."""
    now = time.time()
    max_age = NEW_MAX_AGE_HOURS * 3600
    since = _main_since(now)
    _read_publish_requests()
    probes = 0
    for vid in ids_all:
        st, seen = (_load_titles().get("main", {}).get("status", {})
                    .get(vid) or ["", 0])
        if st in ("new", "sent", "old") or is_skipped(vid):
            continue
        # o do topo é checado sempre: exclusivo que vira público sobe para lá
        if vid != ids_all[0] and not _fail_ok(vid, now):
            continue
        if probes >= MAIN_PROBES:
            break
        probes += 1
        info = fetch_info(vid)
        if "error" in info:
            if ignore_age(vid, info["error"], "ANCAPSU"):
                continue
            if _MEMBERS_RE.search(info["error"]):
                if st != "locked":
                    log(f"{vid} é exclusivo para membros — aguardando ficar "
                        "público.")
                set_main_status(vid, "locked")
            else:
                log(f"AVISO: não consegui consultar {vid}, tento de novo: "
                    f"{info['error'].strip()[-200:]}")
            mark_fail(vid)
            continue
        clear_fail(vid)
        if 0 < info["width"] < info["height"]:
            mark_skip(vid)      # Short do próprio canal: nunca distribui
            log(f"{vid} é vertical (Short) — ignorado.")
            continue
        fresh = info["timestamp"] > max(since, now - max_age)
        unlocked = st == "locked" and now - seen < max_age
        if fresh or unlocked:
            set_main_status(vid, "new")
            save_title(vid, info["title"])
            log(f"Vídeo novo no canal: {vid} — {info['title'][:60]}")
        else:
            if not info["timestamp"]:
                log(f"AVISO: {vid} sem data de publicação — não distribuído. "
                    f"Se for novo: python ancapsi.py publicar {vid}")
            elif info["timestamp"] > now - 2 * 86400:
                log(f"{vid} ficou público em "
                    f"{datetime.fromtimestamp(info['timestamp']):%d/%m %H:%M}"
                    ", antes do início do acompanhamento ou fora do prazo — "
                    "não distribuído.")
            set_main_status(vid, "old")

    pend = []
    for vid, (st, seen) in (_load_titles().get("main", {})
                            .get("status", {}).items()):
        if st != "new":
            continue
        if now - seen > max_age:
            set_main_status(vid, "old")
            log(f"ALERTA: {vid} não foi distribuído em {NEW_MAX_AGE_HOURS} h "
                f"— desisti. Para publicar: python ancapsi.py publicar {vid}")
            continue
        pend.append(vid)
        if _fail_ok(vid, now):
            enqueue_job("main", vid, prio=0)
    return pend


# ------------------- RECUPERAÇÃO DE VÍDEOS ATRASADOS -------------------
# python ancapsi.py recuperar <id> [quantos]: artigo no Substack, com a data
# original e sem e-mail, para cada vídeo do <id> até hoje que não foi
# distribuído. Nada vai para as redes. A fila fica em titles.json["recover"] e
# roda com a menor prioridade, um por vez: vídeo novo espera no máximo um.

RECOVER_TRIES = 5       # falhas seguidas do mesmo vídeo até desistir dele


def _recover_update(fn) -> None:
    with _state_lock:
        data = _load_titles()
        fn(data.setdefault("recover", {"ids": []}))
        _save_titles(data)


def _recover_drop(vid: str) -> None:
    _recover_update(lambda q: q.update(
        ids=[i for i in q["ids"] if i != vid]))


def _recover_stop(why: str) -> None:
    left = len(_load_titles().get("recover", {}).get("ids", []))
    _recover_update(lambda q: q.update(ids=[]))
    log(f"ERRO: recuperação interrompida, faltavam {left}: {why} Para "
        "continuar, rode o comando recuperar de novo: o que saiu não repete.")


def _read_recover_request() -> None:
    if not RECOVER_FILE.exists():
        return
    parts = RECOVER_FILE.read_text(encoding="utf-8").split()
    first, limit = parts[0], int(parts[1]) if len(parts) > 1 else 0
    if not _substack_ok():
        RECOVER_FILE.unlink()
        log("ERRO: recuperação pedida, mas o Substack não está configurado.")
        return
    ids = latest_video_ids(500)
    if not ids:
        return      # canal fora do ar: tenta no próximo ciclo
    RECOVER_FILE.unlink()
    if first not in ids:
        log(f"ERRO: {first} não está entre os últimos {len(ids)} vídeos do "
            "canal — nada a recuperar.")
        return
    sts = _load_titles().get("main", {}).get("status", {})
    todo = [i for i in reversed(ids[:ids.index(first) + 1])
            if sts.get(i, [""])[0] not in ("sent", "new", "locked")
            and not is_skipped(i)]
    if limit:
        todo = todo[:limit]
    for vid in todo:
        clear_fail(vid)
    _backdate_failed.clear()
    _recover_update(lambda q: q.update(ids=todo))
    log(f"Recuperação: {len(todo)} vídeo(s) na fila, do mais antigo ao mais "
        "novo, só para o Substack e com a data original.")


def detect_recover() -> None:
    try:
        _read_recover_request()
        now = time.time()
        ids = [i for i in _load_titles().get("recover", {}).get("ids", [])
               if _fail_ok(i, now)]
        for vid in ids[:2]:     # o 2º evita a pausa até o próximo ciclo
            enqueue_job("recover", vid, prio=3)
    except Exception as e:
        log(f"ERRO na recuperação: {e}")


def _recover_transcript(vid: str) -> dict:
    """Título, data e transcrição, baixando só o áudio. Reaproveita o acervo.
    Retorna {"error": ...} se a consulta ou o download falhar."""
    saved = ACERVO_DIR / "principal" / f"{vid}.json"
    if saved.exists():
        info = fetch_info(vid)
        if "error" not in info:
            j = json.loads(saved.read_text(encoding="utf-8"))
            if j.get("referencias"):
                (TMP_DIR / f"{vid}.refs.txt").write_text(
                    "\n".join(j["referencias"]), encoding="utf-8")
            info["text"] = j.get("transcricao", "")
        return info
    TMP_DIR.mkdir(exist_ok=True)
    audio, srt = TMP_DIR / f"rec_{vid}.audio", TMP_DIR / f"rec_{vid}.srt"
    meta = TMP_DIR / f"rec_{vid}.audio.info.json"
    try:
        r = run(ytdlp_cmd() + ["-f", "ba/b", "--write-info-json",
                               "-o", str(audio),
                               f"https://www.youtube.com/watch?v={vid}"])
        if r.returncode != 0 or not audio.exists() or not meta.exists():
            return {"error": r.stderr or "sem resposta do yt-dlp"}
        j = json.loads(meta.read_text(encoding="utf-8"))
        info = {"title": j.get("title", ""),
                "timestamp": j.get("timestamp") or 0, "text": ""}
        refs = _parse_refs(j.get("description", ""))
        if refs:
            (TMP_DIR / f"{vid}.refs.txt").write_text("\n".join(refs),
                                                    encoding="utf-8")
        log(f"Recuperação: transcrevendo {vid} (Whisper)...")
        if generate_srt(audio, srt):
            save_to_acervo(vid, "principal", info["title"], refs, srt)
            info["text"] = srt_to_text(srt)
        return info
    finally:
        for f in (audio, srt, meta):
            safe_unlink(f)


def process_recover(vid: str) -> None:
    q = _load_titles().get("recover", {}).get("ids", [])
    if vid not in q:
        return      # recuperação interrompida ou refeita
    if main_status(vid) in ("sent", "new"):
        _recover_drop(vid)
        return
    log(f"Recuperação: {vid} ({len(q)} na fila)...")
    try:
        info = _recover_transcript(vid)
        if "error" in info:
            if ignore_age(vid, info["error"], "recuperação"):
                _recover_drop(vid)
                return
            _recover_failed(vid, info["error"].strip()[-200:])
            return
        if not info["timestamp"] or len(info["text"]) < 200:
            log(f"AVISO: {vid} sem data ou sem fala suficiente — pulado.")
            _recover_drop(vid)
            return
        # gravado ANTES de publicar: uma queda aqui não gera artigo em dobro
        before = main_status(vid)
        set_main_status(vid, "sent")
        res = publish_video_article(vid, info["title"], info["text"],
                                    register_digest=False,
                                    post_date=info["timestamp"])
        if res:
            clear_fail(vid)
            _recover_drop(vid)
            if _backdate_failed.is_set():
                _recover_stop("o Substack não aceitou a data original.")
            elif len(q) == 1:
                log("Recuperação concluída.")
        elif res is None:
            _recover_stop(f"não sei se o artigo de {vid} foi publicado; "
                          "confira no Substack.")
        else:
            set_main_status(vid, before or "old")
            _recover_failed(vid, "o artigo não foi publicado")
    finally:
        safe_unlink(TMP_DIR / f"{vid}.refs.txt")


def _recover_failed(vid: str, why: str) -> None:
    mark_fail(vid)
    n = _load_titles().get("fail", {}).get(vid, [0])[0]
    if n < RECOVER_TRIES:
        log(f"AVISO: recuperação de {vid} falhou ({n} de {RECOVER_TRIES}): "
            f"{why}")
        return
    clear_fail(vid)
    _recover_drop(vid)
    log(f"ERRO: desisti de recuperar {vid}: {why}")


def watcher() -> None:
    """Só DETECÇÃO (rápida): novidades geram aviso imediato e entram na fila;
    o worker faz o trabalho pesado sem atrasar o próximo ciclo."""
    global _last_ids
    VIDEO_DIR.mkdir(exist_ok=True)
    while True:
        detect_roteiros()   # antes do resto: não depende do YouTube
        detect_redes()
        detect_posts()
        try:
            if LIVE_ENABLED:
                prepare_bumper()
            ids_all = latest_video_ids()
            if ids_all:
                _last_ids = ids_all
                if not LIVE_ENABLED:
                    pend = detect_main(ids_all)
                    update_titles_order(ids_all[:MAX_VIDEOS],
                                        keep_titles=pend)
                    prune_old(pend + [
                        i for i in ids_all if (VIDEO_DIR / f"{i}.ts").exists()
                    ][:MAX_VIDEOS + PRUNE_MARGIN])
                else:
                    now = time.time()
                    # o ciclo da live = os MAX_VIDEOS mais recentes DISPONÍVEIS
                    # (members-only agendados não ocupam vaga)
                    playable = [i for i in ids_all
                                if (VIDEO_DIR / f"{i}.ts").exists()]
                    ids = playable[:MAX_VIDEOS]
                    prev_known = _load_titles().get("order", [])
                    # estoque já processado = já publicado (proteção contra
                    # repostagem quando um vídeo antigo reentra no ciclo)
                    for vid in ids:
                        if not was_posted(vid):
                            mark_posted(vid)
                    # NOVO de verdade = está ACIMA do primeiro vídeo conhecido na
                    # lista (que vem do mais novo para o mais velho); tudo abaixo
                    # de algo conhecido é conteúdo antigo
                    known = set(prev_known) | set(playable)
                    new_top = []
                    for i in ids_all:
                        if i in known:
                            break
                        new_top.append(i)
                    new_top = [i for i in new_top[:MAX_VIDEOS + PRUNE_MARGIN]
                               if not (VIDEO_DIR / f"{i}.ts").exists()
                               and _fail_ok(i, now) and not is_skipped(i)]
                    # reposição: vídeos ANTIGOS só se faltar gente no ciclo —
                    # modo silencioso (sem alerta e sem repostar nas redes)
                    backfill = []
                    if len(playable) < MAX_VIDEOS:
                        need = MAX_VIDEOS - len(playable)
                        backfill = [i for i in ids_all
                                    if i not in new_top
                                    and not (VIDEO_DIR / f"{i}.ts").exists()
                                    and _fail_ok(i, now)
                                    and not is_skipped(i)][:need]
                    if not prev_known:
                        # primeira execução: nada é "novo", tudo é carga silenciosa
                        backfill = new_top + backfill
                        new_top = []
                    # aviso imediato no ticker: o vídeo JÁ está no canal, mesmo
                    # que o processamento (legendas etc.) ainda vá demorar
                    vetted = []
                    for vid in new_top:
                        # alerta uma única vez: título já salvo = já alertado
                        if (not was_posted(vid)
                                and vid not in _load_titles().get("titles", {})):
                            info = fetch_info(vid)
                            if ignore_age(vid, info.get("error", ""),
                                          "ANCAPSU"):
                                continue
                            if (info and 0 < info.get("width", 0)
                                    < info.get("height", 0)):
                                # vertical = Short: nunca entra no ciclo
                                mark_skip(vid)
                                log(f"{vid} é vertical (Short) — fora do ciclo.")
                                continue
                            t = info.get("title", "") if info else ""
                            if t:
                                save_title(vid, t)
                                set_alert(t)
                                log(f"Vídeo novo no canal — aviso no ticker: {t[:60]}")
                        vetted.append(vid)
                    update_titles_order(ids, keep_titles=vetted)
                    for vid in vetted:
                        enqueue_job("main", vid, prio=0)
                    for vid in backfill:
                        enqueue_job("main", vid, prio=1, cfg={"silent": True})
                    # margem de histerese: mantém os N+3 disponíveis mais recentes
                    prune_old(playable[:MAX_VIDEOS + PRUNE_MARGIN])
                    backfill_titles(ids)
                detect_guests()
                detect_classic()   # convidados e classic também vão p/ X/Substack
                detect_digest()
                detect_recover()
                health_check()
                heartbeat()
                if LIVE_ENABLED:
                    detect_shorts()    # shorts do promo só existem p/ a live
                    sync_playlist(ids)  # cobre remoções e recupera atualizações perdidas
        except Exception as e:
            log(f"ERRO inesperado no monitor: {e}")
        time.sleep(CHECK_INTERVAL)


# --------------------------- LOWER THIRD ------------------------------

_alert_lock = threading.Lock()
_alert = {"text": "", "until": 0.0}


def set_alert(title: str) -> None:
    """Ativa o aviso 'NOVO VÍDEO' na barra por ALERT_MINUTES."""
    if not title:
        return
    with _alert_lock:
        _alert["text"] = title
        _alert["until"] = time.time() + ALERT_MINUTES * 60


def _load_titles() -> dict:
    """Só devolve estado vazio se o arquivo não existe ou está corrompido.
    Falha de leitura passageira (no Windows, outra thread trocando o arquivo)
    não pode parecer "primeira execução": apagaria o registro do que já foi
    publicado."""
    for i in range(40):
        try:
            return json.loads(TITLES_FILE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            break
        except ValueError as e:
            log(f"ERRO: titles.json corrompido, recomeçando o estado: {e}")
            break
        except OSError:
            if i == 39:
                raise
            time.sleep(0.05)
    return {"order": [], "titles": {}}


def _save_titles(data: dict) -> None:
    tmp = TITLES_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    for i in range(40):
        try:
            tmp.replace(TITLES_FILE)
            return
        except OSError:
            # leitor concorrente segura o arquivo no Windows. Desistir calado
            # perderia o registro "sent", e o vídeo sairia em dobro
            if i == 39:
                raise
            time.sleep(0.05)


def save_title(video_id: str, title: str) -> None:
    if not title:
        return
    with _state_lock:
        data = _load_titles()
        data["titles"][video_id] = title
        _save_titles(data)


def save_short_title(short_id: str, title: str) -> None:
    if not title:
        return
    with _state_lock:
        data = _load_titles()
        data.setdefault("shorts", {})[short_id] = title
        _save_titles(data)


def save_guest_state(slug: str, vid: str, title: str) -> None:
    with _state_lock:
        data = _load_titles()
        data.setdefault("guests", {})[slug] = {"id": vid, "title": title}
        _save_titles(data)


def _fail_ok(vid: str, now: float) -> bool:
    """Recuo progressivo: depois de falhas (ex.: members-only), tenta com
    intervalo crescente (5min -> 30min no máximo)."""
    f = _load_titles().get("fail", {}).get(vid)
    if not f:
        return True
    cnt, last = f
    return now - last >= min(cnt, 6) * CHECK_INTERVAL


def mark_fail(vid: str) -> None:
    with _state_lock:
        data = _load_titles()
        f = data.setdefault("fail", {})
        cnt = f.get(vid, [0, 0])[0] + 1
        f[vid] = [cnt, time.time()]
        _save_titles(data)


def clear_fail(vid: str) -> None:
    with _state_lock:
        data = _load_titles()
        if vid in data.get("fail", {}):
            del data["fail"][vid]
            _save_titles(data)


def is_skipped(vid: str) -> bool:
    data = _load_titles()
    return vid in data.get("skip", []) or vid in data.get("age", [])


def _age_restricted(stderr: str) -> bool:
    """O YouTube recusou o vídeo por restrição de idade? Só as linhas ERROR
    contam: os avisos citam a restrição mesmo quando a falha é outra."""
    return any(l.startswith("ERROR")
               and ("confirm your age" in l or "age-restricted" in l)
               for l in stderr.splitlines())


def ignore_age(vid: str, stderr: str, where: str, quiet: bool = False) -> bool:
    """Vídeo recusado por restrição de idade: repetir não adianta. Avisa uma
    vez, anota em titles.json["age"] e ele nunca mais é tentado (is_skipped).
    Retorna False, sem fazer nada, se a falha é outra."""
    if not _age_restricted(stderr):
        return False
    with _state_lock:
        data = _load_titles()
        ids = data.setdefault("age", [])
        if vid not in ids:
            ids.append(vid)
            st = data.get("main", {}).get("status", {}).get(vid)
            if st and st[0] in ("new", "locked"):
                st[0] = "old"       # sai da fila de distribuição
            _save_titles(data)
    log(f"{'' if quiet else 'ERRO: '}vídeo ignorado por restrição de idade no "
        f"YouTube, sem nova tentativa: {vid} ({where}).")
    return True


def forget_age(vid: str) -> None:
    """Pedido manual: volta a tentar um vídeo ignorado."""
    with _state_lock:
        data = _load_titles()
        if vid in data.get("age", []):
            data["age"].remove(vid)
            _save_titles(data)


def mark_skip(vid: str) -> None:
    """Vídeos que NUNCA entram no ciclo (ex.: verticais/Shorts do próprio
    canal — evita o loop de realimentação de repostar o próprio Short)."""
    with _state_lock:
        data = _load_titles()
        s = data.setdefault("skip", [])
        if vid not in s:
            s.append(vid)
            data["skip"] = s[-300:]
            _save_titles(data)


def was_posted(vid: str) -> bool:
    return vid in _load_titles().get("posted", [])


def mark_posted(vid: str) -> None:
    """Registro permanente (últimos 300) do que já foi publicado nas redes —
    vídeos que oscilam para fora e voltam ao ciclo não são repostados."""
    with _state_lock:
        data = _load_titles()
        p = data.setdefault("posted", [])
        if vid not in p:
            p.append(vid)
            data["posted"] = p[-300:]
            _save_titles(data)


_dur_cache = None


def get_duration_cached(p: Path) -> float:
    """Duração do arquivo, com cache em disco (chave: nome + mtime)."""
    global _dur_cache
    if _dur_cache is None:
        try:
            _dur_cache = json.loads(DURATIONS_FILE.read_text(encoding="utf-8"))
        except Exception:
            _dur_cache = {}
    try:
        mt = p.stat().st_mtime
    except OSError:
        return 0.0
    key = f"v2:{p.parent.name}/{p.name}"
    ent = _dur_cache.get(key)
    if ent and abs(ent[0] - mt) < 1:
        return ent[1]
    # duração frame-exata (conta pacotes de vídeo; nossos .ts são CFR):
    # a estimativa do ffprobe erra frações de segundo que acumulam no ciclo
    d = None
    if p.suffix == ".ts":
        r = run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-count_packets", "-show_entries", "stream=nb_read_packets",
                 "-of", "csv=p=0", str(p)])
        try:
            # mpegts pode listar o stream duas vezes (program + stream)
            first = next((l for l in r.stdout.splitlines() if l.strip()), "")
            n = int(first.strip())
            if n > 0:
                d = n / FPS
        except ValueError:
            pass
    if d is None:
        d = video_duration(p) or 0.0
    _dur_cache[key] = [mt, d]
    try:
        DURATIONS_FILE.write_text(json.dumps(_dur_cache), encoding="utf-8")
    except OSError:
        pass
    return d


def fetch_info(vid: str) -> dict:
    """Título, dimensões e data de um vídeo (sem baixar), sempre em UTF-8.
    Se a consulta falha, devolve só {"error": mensagem}."""
    TMP_DIR.mkdir(exist_ok=True)
    out = TMP_DIR / f"t_{vid}.info.json"
    r = run(ytdlp_cmd() + ["--skip-download", "--write-info-json",
                           "-o", str(TMP_DIR / f"t_{vid}"),
                           f"https://www.youtube.com/watch?v={vid}"])
    if out.exists():
        try:
            j = json.loads(out.read_text(encoding="utf-8"))
            return {"title": j.get("title", ""),
                    "width": j.get("width") or 0,
                    "height": j.get("height") or 0,
                    "timestamp": j.get("timestamp") or 0}
        except Exception as e:
            return {"error": str(e)}
        finally:
            safe_unlink(out)
    return {"error": r.stderr or "sem resposta do yt-dlp"}


def fetch_title(vid: str) -> str:
    return fetch_info(vid).get("title", "")


def backfill_titles(ids: list) -> None:
    """Busca (sem re-baixar) os títulos de vídeos processados antes do ticker
    existir, para a barra não ficar vazia."""
    if not LOWER_THIRD:
        return
    data = _load_titles()
    missing = [i for i in ids if i not in data.get("titles", {})
               and (VIDEO_DIR / f"{i}.ts").exists()]
    for vid in missing[:5]:  # poucos por ciclo, para não pesar
        t = fetch_title(vid)
        if t:
            save_title(vid, t)
            log(f"Título recuperado para o ticker: {t[:60]}")


def update_titles_order(ids_newest_first: list, keep_titles: list = None) -> None:
    keep = set(ids_newest_first) | set(keep_titles or [])
    with _state_lock:
        data = _load_titles()
        data["order"] = ids_newest_first
        data["titles"] = {i: t for i, t in data["titles"].items()
                          if i in keep}
        _save_titles(data)


def _write_text_file(path: Path, text: str) -> None:
    """Escrita segura para arquivos que o drawtext mapeia a cada frame:
    - sem renomeio (trava a leitura no Windows -> FFmpeg cai);
    - sem truncar para zero (CreateFileMapping falha com arquivo vazio);
    - 'vazio' vira uma quebra de linha: 1 byte, nenhum glifo, barra some.
    Pior caso: um único frame com texto misturado — imperceptível."""
    data = (text if text else "\n").encode("utf-8")
    for _ in range(5):
        try:
            with open(path, "r+b" if path.exists() else "wb") as f:
                f.write(data)
                f.truncate(len(data))
            return
        except OSError:
            time.sleep(0.05)


_sched_cache = {"mtime": 0.0, "data": None}


def _load_schedule():
    try:
        mt = SCHEDULE_FILE.stat().st_mtime
    except OSError:
        return None
    if mt != _sched_cache["mtime"]:
        try:
            _sched_cache["data"] = json.loads(
                SCHEDULE_FILE.read_text(encoding="utf-8"))
            _sched_cache["mtime"] = mt
        except Exception:
            pass
    return _sched_cache["data"]


def current_entry(now: float = None):
    """Item em exibição, cruzando a posição (via -progress do ffmpeg) com a
    grade de durações da playlist. Retorna o dict da grade ou None."""
    sched = _load_schedule()
    if not sched or not sched.get("total") or not _play["at"]:
        return None
    now = now or time.time()
    pos = (_play["pos"] + min(now - _play["at"], 5.0)
           - AGORA_DELAY) % sched["total"]
    for e in sched.get("entries", []):
        pos -= e.get("d", 0)
        if pos < 0:
            return e
    return None


def current_label(now: float) -> str:
    e = current_entry(now)
    return e.get("label", "") if e else ""


def save_resume() -> None:
    """Grava o ponto de retomada. Vinhetas repetem na playlist e tornariam a
    rotação ambígua — então ancora no próximo item ÚNICO (vídeo/short) a
    partir da posição atual."""
    sched = _load_schedule()
    e = current_entry()
    if not e or not sched:
        return
    entries = sched.get("entries", [])
    counts = {}
    for x in entries:
        f = x.get("f")
        counts[f] = counts.get(f, 0) + 1
    try:
        idx = entries.index(e)
    except ValueError:
        idx = 0
    n = len(entries)
    for k in range(n):
        cand = entries[(idx + k) % n]
        f = cand.get("f")
        if f and counts.get(f) == 1:
            try:
                RESUME_FILE.write_text(json.dumps({"file": f}),
                                       encoding="utf-8")
            except OSError:
                pass
            return


def _mark_resume_playlist_head() -> None:
    """No fim natural do ciclo, a continuação correta é o TOPO da playlist
    atual (que pode estar rotacionada) — não o último item tocado."""
    try:
        first = next((l for l in
                      PLAYLIST.read_text(encoding="utf-8").splitlines()
                      if l.strip()), "")
        m = re.match(r"file '(.+)'", first)
        if m:
            RESUME_FILE.write_text(json.dumps({"file": m.group(1)}),
                                   encoding="utf-8")
    except Exception:
        pass


def rotate_for_resume() -> None:
    """Com o FFmpeg parado, rotaciona playlist.txt + grade para o loop
    continuar do item que estava no ar, em vez de voltar ao início."""
    try:
        target = json.loads(
            RESUME_FILE.read_text(encoding="utf-8")).get("file")
    except Exception:
        return
    if not target or not PLAYLIST.exists() or not SCHEDULE_FILE.exists():
        return
    try:
        lines = [l for l in PLAYLIST.read_text(encoding="utf-8").splitlines()
                 if l.strip()]
        sched = json.loads(SCHEDULE_FILE.read_text(encoding="utf-8"))
        entries = sched.get("entries", [])
        if len(lines) != len(entries):
            return
        idx = next((i for i, e in enumerate(entries)
                    if e.get("f") == target), None)
        if not idx:  # None (saiu do ciclo) ou 0 (já é o primeiro)
            return
        PLAYLIST.write_text("\n".join(lines[idx:] + lines[:idx]) + "\n",
                            encoding="utf-8")
        sched["entries"] = entries[idx:] + entries[:idx]
        SCHEDULE_FILE.write_text(json.dumps(sched, ensure_ascii=False),
                                 encoding="utf-8")
        log(f"Retomando o loop a partir de: {Path(target).name}")
    except Exception as e:
        log(f"AVISO: não consegui retomar a posição ({e}) — "
            "começando do início.")


def _bar_text(lead_spaces: int, content: str) -> str:
    """Monta o texto de uma barra: 'Áp' no início força TODAS as linhas a
    terem a mesma altura (senão a caixa varia com acentos/descendentes e o
    vão entre as barras fica oscilando). Esses 2 caracteres ficam escondidos
    atrás do emblema; os espaços posicionam o texto e o ljust estica a barra
    até além da borda direita."""
    if not content:
        return ""
    return ("Áp" + " " * max(lead_spaces - 2, 0) + content).ljust(340)


def ticker_thread() -> None:
    """Alimenta ticker.txt/alert.txt/agora.txt/data.txt/hora.txt, relidos
    a cada frame pelo drawtext."""
    last_t, last_a, last_g, last_d, last_h = None, None, None, None, None
    tz = timezone(timedelta(hours=CLOCK_UTC_OFFSET))
    while True:
        try:
            now = time.time()
            if LT_CLOCK:
                loc = datetime.now(tz)
                d_txt, h_txt = f"{loc:%Y-%m-%d}", f"{loc:%H:%M}"
                if d_txt != last_d:
                    _write_text_file(CLOCK_DATE_FILE, d_txt)
                    last_d = d_txt
                if h_txt != last_h:
                    _write_text_file(CLOCK_TIME_FILE, h_txt)
                    last_h = h_txt
            if AGORA_ENABLED:
                g = _bar_text(AGORA_LEAD_SPACES, current_label(now))
                if g != last_g:
                    _write_text_file(AGORA_FILE, g)
                    last_g = g
            with _alert_lock:
                a_text, a_until = _alert["text"], _alert["until"]
            if a_text and now < a_until:
                t_text = ""
                al = _bar_text(TICKER_LEAD_SPACES, f"{ALERT_PREFIX}{a_text}")
            else:
                data = _load_titles()
                titles = [data["titles"][i] for i in data.get("order", [])
                          if i in data.get("titles", {})][:TICKER_COUNT]
                if titles:
                    idx = int(now // TICKER_SECONDS) % len(titles)
                    t_text = _bar_text(TICKER_LEAD_SPACES,
                                       f"{TICKER_PREFIX}{titles[idx]}")
                else:
                    t_text = ""
                al = ""
            if t_text != last_t:
                _write_text_file(TICKER_FILE, t_text)
                last_t = t_text
            if al != last_a:
                _write_text_file(ALERT_FILE, al)
                if al and not last_a:
                    vis = al.replace("Áp", "", 1).strip()
                    log(f"Barra de alerta NO AR: {vis[:70]}")
                elif last_a and not al:
                    log("Barra de alerta encerrada (voltou ao ticker).")
                last_a = al
        except Exception as e:
            log(f"ERRO no ticker: {e}")
        time.sleep(1)


def lower_third_filter(include_identity: bool = True) -> str:
    """Filtro drawtext do lower third. Os arquivos de texto são relidos a cada
    frame (reload=1); com texto vazio, a barra é movida para fora da tela.
    include_identity=False quando o emblema (badge.png) cobre nome/canal."""
    font = (f"fontfile='{INTRO_FONT.replace(':', chr(92) + ':')}':"
            if Path(INTRO_FONT).exists() else "")
    # visível: barra colada na borda esquerda (o texto começa depois do emblema
    # via espaços) e no rodapé (y=h-th-16); vazio: fora da tela
    offx = "x=if(gt(text_w\\,2)\\,0\\,w+50)"
    parts = []
    if include_identity:
        name = LOWER_THIRD_NAME.replace("'", "").replace(":", "\\:")
        chan = LOWER_THIRD_CHANNEL.replace("'", "").replace(":", "\\:")
        parts += [
            f"drawtext={font}text='{name}':fontsize=30:fontcolor=white:"
            f"x=24:y=h-121:box=1:boxcolor=0x101010@0.85:boxborderw=12",
            f"drawtext={font}text='{chan}':fontsize=26:fontcolor=0xFFD75E:"
            f"x=24:y=h-68:box=1:boxcolor=0x101010@0.85:boxborderw=12",
        ]
    if AGORA_ENABLED:
        parts += [
            f"drawtext={font}textfile=agora.txt:reload=1:expansion=none:"
            f"fontsize={AGORA_FONTSIZE}:fontcolor={AGORA_TEXTCOL}:{offx}:"
            f"y=h-th-{AGORA_LIFT}:box=1:boxcolor={AGORA_BOX}:boxborderw=12",
        ]
    parts += [
        f"drawtext={font}textfile=ticker.txt:reload=1:expansion=none:"
        f"fontsize=28:fontcolor={TICKER_TEXTCOL}:{offx}:y=h-th-16:"
        f"box=1:boxcolor={TICKER_BOX}:boxborderw=16",
        f"drawtext={font}textfile=alert.txt:reload=1:expansion=none:"
        f"fontsize=28:fontcolor={ALERT_TEXTCOL}:{offx}:y=h-th-16:"
        f"box=1:boxcolor={ALERT_BOX}:boxborderw=16",
    ]
    return ",".join(parts)


def clock_filter() -> str:
    """Relógio (data + hora) desenhado por cima do emblema."""
    if not LT_CLOCK:
        return ""
    font = (f"fontfile='{INTRO_FONT.replace(':', chr(92) + ':')}':"
            if Path(INTRO_FONT).exists() else "")
    return (
        f"drawtext={font}textfile=data.txt:reload=1:expansion=none:"
        f"fontsize={CLOCK_DATE_SIZE}:fontcolor={CLOCK_COLOR}:"
        f"x={CLOCK_DATE_X}:y={CLOCK_DATE_Y},"
        f"drawtext={font}textfile=hora.txt:reload=1:expansion=none:"
        f"fontsize={CLOCK_TIME_SIZE}:fontcolor={CLOCK_COLOR}:"
        f"x={CLOCK_TIME_X}:y={CLOCK_TIME_Y}"
    )


# ---------------------------- STREAMER --------------------------------

def apply_pending_playlist() -> None:
    """Troca playlist_new.txt -> playlist.txt (chamar só com o FFmpeg parado)."""
    if not PLAYLIST_PENDING.exists():
        return
    for _ in range(10):
        try:
            PLAYLIST_PENDING.replace(PLAYLIST)
            if SCHEDULE_PENDING.exists():
                SCHEDULE_PENDING.replace(SCHEDULE_FILE)
            log("Playlist atualizada.")
            return
        except PermissionError:
            time.sleep(1)  # Windows pode segurar o arquivo por um instante
    log("AVISO: não consegui atualizar playlist.txt (arquivo em uso); "
        "tento de novo no próximo reinício.")


def streamer() -> None:
    while True:
        apply_pending_playlist()
        rotate_for_resume()
        if not PLAYLIST.exists() or not PLAYLIST.read_text(encoding="utf-8").strip():
            log("Aguardando vídeos na playlist...")
            time.sleep(10)
            continue

        restart_event.clear()
        # sem -stream_loop: cada volta completa termina e recomeça, o que
        # ressincroniza a posição do AGORA (durações estimadas acumulam erro)
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "warning",
            "-re",
            "-f", "concat", "-safe", "0", "-i", str(PLAYLIST),
        ]
        if LOWER_THIRD:
            badge = BASE_DIR / LOWER_THIRD_BADGE
            clock = clock_filter()
            if badge.exists():
                # barras via drawtext + emblema PNG + relógio por cima dele
                tail = f";[vb]{clock}[vout]" if clock else ""
                out_v = "[vb]" if clock else "[vout]"
                fc = (f"[0:v]{lower_third_filter(include_identity=False)}[v0];"
                      f"[v0][1:v]overlay=0:main_h-overlay_h{out_v}{tail}")
                cmd += ["-loop", "1", "-i", badge.name,
                        "-filter_complex", fc,
                        "-map", "[vout]", "-map", "0:a"]
            else:
                vf = lower_third_filter()
                if clock:
                    vf += f",{clock}"
                cmd += ["-vf", vf]
            cmd += ["-c:v", "libx264", "-preset", LOWER_THIRD_PRESET,
                    "-b:v", VIDEO_BITRATE, "-maxrate", VIDEO_BITRATE,
                    "-bufsize", "9000k", "-g", str(FPS * 2),
                    "-c:a", "copy"]
            log("Iniciando transmissão (lower third ATIVO — re-codificando; "
                "acompanhe o uso de CPU).")
        else:
            cmd += ["-c", "copy"]
            log("Iniciando transmissão...")
        cmd += ["-bsf:a", "aac_adtstoasc", "-f", "flv", RTMP_URL]
        # -progress alimenta o AGORA e a retomada de posição (sempre ativo)
        cmd += ["-progress", "pipe:1", "-stats_period", "1"]
        global _stream_proc
        _play["pos"], _play["at"] = 0.0, time.time()
        proc = subprocess.Popen(
            cmd, cwd=str(BASE_DIR), creationflags=_PRIO_HIGH,
            stdout=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace")
        _stream_proc = proc
        threading.Thread(target=_progress_reader, args=(proc,),
                         daemon=True, name="progress").start()

        # espera o fim do ciclo, uma queda, ou a playlist mudar (com um
        # intervalo mínimo entre reinícios voluntários, para não encadear)
        started = time.time()
        while proc.poll() is None:
            now = time.time()
            if (restart_event.is_set()
                    and now - started >= RESTART_COOLDOWN):
                break
            # watchdog: transmissão congelada (CPU/disco saturados) — religa
            # em vez de acumular atraso até o YouTube derrubar a conexão
            if (STALL_RESTART > 0 and _play["at"]
                    and now - _play["at"] > STALL_RESTART
                    and now - started > STALL_RESTART):
                log(f"AVISO: transmissão sem avanço há "
                    f"{int(now - _play['at'])}s — religando o FFmpeg.")
                break
            time.sleep(2)

        if proc.poll() is None:
            save_resume()  # guarda o item no ar para retomar dali
            log("Reiniciando FFmpeg com a playlist nova...")
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        elif proc.returncode == 0:
            log("Ciclo completo — recomeçando a fila.")
            _mark_resume_playlist_head()
        else:
            save_resume()
            log(f"FFmpeg caiu (código {proc.returncode}). Reiniciando em 5s...")
            time.sleep(5)


# ------------------------------ MAIN ----------------------------------

def check_tools() -> None:
    for tool in ("ffmpeg", "ffprobe", "yt-dlp"):
        if shutil.which(tool) is None:
            sys.exit(f"ERRO: '{tool}' não encontrado no PATH. Veja o README.md.")
    if BURN_SUBTITLES:
        try:
            import faster_whisper  # noqa: F401
        except ImportError as e:
            sys.exit(
                f"ERRO ao importar o faster-whisper: {e}\n\n"
                f"Python em uso: {sys.executable}\n"
                "Instale no MESMO Python que executa este script:\n"
                "  python -m pip install faster-whisper\n"
                "(ou desative as legendas com BURN_SUBTITLES = False no config.py)")
    if X_ENABLED:
        try:
            import tweepy  # noqa: F401
        except ImportError as e:
            sys.exit(f"ERRO ao importar o tweepy: {e}\n"
                     f"Python em uso: {sys.executable}\n"
                     "Instale com:  python -m pip install tweepy\n"
                     "(ou desative o X com X_ENABLED = False no config.py)")
        if not all([X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN,
                    X_ACCESS_TOKEN_SECRET]):
            sys.exit("ERRO: X_ENABLED = True, mas faltam credenciais "
                     "X_API_KEY / X_API_SECRET / X_ACCESS_TOKEN / "
                     "X_ACCESS_TOKEN_SECRET no config.py.")


def main() -> None:
    check_tools()
    try:
        g = _gerador_roteiros()
        log("[roteiros] " + (
            f"LIGADO: {len(g.vagas)} por dia: "
            f"{', '.join(g.vagas)} (agora são {g.agora():%H:%M}), "
            f"até {g.cfg['max_palavras']} palavras"
            if g else "desligado"))
        for aviso in g.avisos if g else []:
            log(f"[roteiros] {aviso}")
    except Exception as e:      # noqa: BLE001 — não impede a distribuição
        log(f"ERRO nos roteiros: {e}")
    log(f"Canal: {CHANNEL_URL}")
    if LIVE_ENABLED:
        log(f"Loop com os últimos {MAX_VIDEOS} vídeos | verificação a cada {CHECK_INTERVAL}s")
    else:
        log(f"LIVE DESLIGADA (LIVE_ENABLED=False): só detecção e distribuição | "
            f"verificação a cada {CHECK_INTERVAL}s")
    log(f"Corte final: {CUT_END_SECONDS}s | Legendas: "
        f"{'ativadas (' + WHISPER_MODEL + ')' if BURN_SUBTITLES else 'desativadas'}")
    sub = ("ON" if _substack_ok() else
           "OFF (confira ANTHROPIC_API_KEY e SUBSTACK "
           "email/password/publication_url)")
    log("Integrações: "
        f"X={'ON' if X_ENABLED else 'off'} | "
        f"Ayrshare={'ON' if AYRSHARE_ENABLED and AYRSHARE_API_KEY else 'off'}"
        f" ({', '.join(AYR_PLATFORMS)}) | "
        f"Substack={sub} | "
        f"convidados={len(GUEST_CHANNELS)} | "
        f"classic={'ON' if CLASSIC.get('url') else 'off'} | "
        f"promo={'ON' if PROMO_ENABLED else 'off'} | "
        f"replica-shorts={'ON' if short_repost_ok() else 'off'} | "
        f"alertas={'ON' if ALERTS.get('email_to') or ALERTS.get('telegram_chat_id') else 'off'}")
    if LOWER_THIRD and LIVE_ENABLED:
        # os arquivos precisam existir E ter ao menos 1 byte antes do primeiro
        # ffmpeg com drawtext (arquivo de 0 bytes falha no CreateFileMapping)
        for f in (TICKER_FILE, ALERT_FILE, AGORA_FILE,
                  CLOCK_DATE_FILE, CLOCK_TIME_FILE):
            if not f.exists() or f.stat().st_size == 0:
                f.write_text("\n", encoding="utf-8")
        threading.Thread(target=ticker_thread, daemon=True,
                         name="ticker").start()
    start_revisao()
    start_posts()
    threading.Thread(target=worker, daemon=True, name="worker").start()
    threading.Thread(target=watcher, daemon=True, name="watcher").start()
    if short_repost_ok():
        threading.Thread(target=short_repost_watcher, daemon=True,
                         name="short_repost").start()
    try:
        if LIVE_ENABLED:
            streamer()
        else:
            while True:        # só mantém as threads de detecção/worker vivas
                time.sleep(60)
    except KeyboardInterrupt:
        log("Encerrado pelo usuário.")
    finally:
        kill_stream()


if __name__ == "__main__":
    # sem isto, um título em cirílico ou com emoji derruba a thread quando a
    # saída do Windows não é UTF-8 (ex.: Agendador de Tarefas)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if len(sys.argv) >= 2 and sys.argv[1] == "roteiros":
        # gera agora, sem esperar a hora: python ancapsi.py roteiros [frida|peter]
        if sys.argv[2:] not in ([], ["frida"], ["peter"]):
            sys.exit("Uso: python ancapsi.py roteiros [frida|peter]")
        g = _gerador_roteiros()
        if not g:
            sys.exit("Roteiros desligados ou sem requisito (veja acima).")
        sys.exit(0 if g.executar(manual=True, quem="".join(sys.argv[2:]))
                 else 1)
    if len(sys.argv) >= 2 and sys.argv[1] == "alerta":
        # teste: python ancapsi.py alerta  → manda um aviso de teste
        notify("TV ANCAPSU: teste de alerta", "Se você recebeu isto, os "
               "avisos de erro estão funcionando.")
        print("enviado (veja e-mail/Telegram)")
        sys.exit(0)
    if len(sys.argv) >= 2 and sys.argv[1] == "publicar":
        # distribui vídeos do canal principal que ficaram para trás:
        #   python ancapsi.py publicar <id ou link> [outros...]
        # só anota o pedido; quem publica é o programa em execução
        if LIVE_ENABLED:
            sys.exit("'publicar' só funciona com LIVE_ENABLED = False.")
        found = [re.search(r"(?:^|v=|youtu\.be/)([\w-]{11})(?:$|[?&])", a)
                 for a in sys.argv[2:]]
        if not found or not all(found):
            sys.exit("Uso: python ancapsi.py publicar <id ou link do vídeo>")
        with PUBLISH_FILE.open("a", encoding="utf-8") as fh:
            fh.write("".join(m.group(1) + "\n" for m in found))
        print(f"{len(found)} pedido(s) anotado(s). O programa em execução "
              f"começa em até {CHECK_INTERVAL // 60} min.")
        sys.exit(0)
    if len(sys.argv) >= 2 and sys.argv[1] == "recuperar":
        # artigos atrasados no Substack, com a data original dos vídeos:
        #   python ancapsi.py recuperar <id do 1º vídeo> [quantos]
        ok = (len(sys.argv) in (3, 4)
              and re.fullmatch(r"[\w-]{11}", sys.argv[2])
              and (len(sys.argv) == 3 or sys.argv[3].isdecimal()))
        if not ok:
            sys.exit("Uso: python ancapsi.py recuperar <id do 1º vídeo> "
                     "[quantos]")
        RECOVER_FILE.write_text(" ".join(sys.argv[2:]), encoding="utf-8")
        print("Pedido anotado. O programa em execução começa em até "
              f"{CHECK_INTERVAL // 60} min.")
        sys.exit(0)
    if len(sys.argv) >= 3 and sys.argv[1] == "repost":
        # teste manual da replicação: python ancapsi.py repost <id_do_short>
        n = repost_short(sys.argv[2])
        print(f"{n} publicação(ões) ok")
        sys.exit(0 if n else 1)
    main()
