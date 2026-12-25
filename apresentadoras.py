# -*- coding: utf-8 -*-
"""Quem apresenta cada vídeo do ANCAPSI.

A Sibila é a apresentadora padrão, com tudo nos blocos ROTEIROS, NARRACAO e
VIDEO do config.py. A Frida Luxemburgo é a segunda: uma personagem de sátira,
que elogia o governo para criticá-lo. O que é dela fica no bloco FRIDA.

O roteiro (.json) da Frida leva "apresentadora": "frida". Voz, vídeo, YouTube
e redes olham essa marca. Roteiro sem ela é da Sibila.
"""

FRIDA = "frida"         # marca no roteiro e nome da voz, nos arquivos

PADROES = {
    "enabled": False,       # True: assume os "horarios" abaixo
    "horarios": [],         # horário que também é da Sibila passa a ser dela
    "voice_id": "",         # voz no ElevenLabs
    "ajustes": {},          # ajuste fino da voz, como em NARRACAO["vozes"]
    "avatar_id": "",        # visual no HeyGen
    "nome": "Frida Luxemburgo",
    "apresentacao": "Eu sou a Frida Luxemburgo, esse é o canal ANCAPSI",
    "motor": "",            # vazio = o mesmo de VIDEO
    "fracao": None,         # None = a mesma de VIDEO
    # vai na descrição do YouTube e na legenda do Instagram e do TikTok
    "aviso_satira": "Este vídeo é uma sátira, com objetivo humorístico. Frida "
                    "Luxemburgo é uma personagem fictícia.",
}


def frida() -> dict:
    try:
        import config
    except ImportError:
        return dict(PADROES)
    return {**PADROES, **(getattr(config, "FRIDA", None) or {})}


def da_frida(rot: dict) -> bool:
    return rot.get("apresentadora") == FRIDA


def voz(rot: dict, padrao: str) -> str:
    """Nome da voz do vídeo, que faz parte do nome dos arquivos."""
    return FRIDA if da_frida(rot) else padrao


def voz_frida() -> dict:
    """A voz dela, no formato de NARRACAO["vozes"]."""
    f = frida()
    v = {"voice_id": f["voice_id"], "genero": "f",
         "apresentacao": f["apresentacao"]}
    return {**v, "ajustes": f["ajustes"]} if f["ajustes"] else v


def cfg_video(cfg: dict, rot: dict) -> dict:
    """Configuração do vídeo para quem apresenta. Sem o avatar da Frida, fica
    vazio de propósito: ela nunca sai com o rosto da Sibila."""
    if not da_frida(rot):
        return dict(cfg)
    f = frida()
    novo = {**cfg, "voz": FRIDA, "nome": f["nome"],
            "avatar_id": f["avatar_id"]}
    if f["motor"]:
        novo["motor"] = f["motor"]
    if f["fracao"] is not None:
        novo["fracao"] = f["fracao"]
    return novo


def aviso_satira(rot: dict) -> str:
    """Texto que diz que é piada; vazio nos vídeos da Sibila."""
    if not da_frida(rot):
        return ""
    return frida()["aviso_satira"].strip() or PADROES["aviso_satira"]


def nome_curto(rot: dict) -> str:
    return "Frida" if da_frida(rot) else "Sibila"


def horarios_frida() -> tuple:
    """(horários dela, o que falta para ela entrar no ar)."""
    f = frida()
    if not f["enabled"]:
        return [], ""
    falta = [k for k in ("voice_id", "avatar_id", "horarios") if not f[k]]
    if falta:
        return [], "falta " + ", ".join(f'FRIDA["{k}"]' for k in falta)
    return list(f["horarios"]), ""
