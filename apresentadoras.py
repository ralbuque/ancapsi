# -*- coding: utf-8 -*-
"""Quem apresenta cada vídeo do ANCAPSI.

A Sibila é a apresentadora padrão, com tudo nos blocos ROTEIROS, NARRACAO e
VIDEO do config.py. Os outros têm um bloco cada um:
  FRIDA   Frida Luxemburgo, personagem de sátira, que elogia o governo para
          criticá-lo. O texto tem regras próprias.
  PETER   o avatar do próprio Ricardo. O texto segue as mesmas regras do da
          Sibila, que já é escrito na voz do Peter, e por isso não é adaptado.

O roteiro (.json) deles leva "apresentadora": "frida" ou "peter". Voz, vídeo,
capa, YouTube e redes olham essa marca. Roteiro sem ela é da Sibila.
"""

FRIDA = "frida"         # marca no roteiro e nome da voz, nos arquivos
PETER = "peter"

COMUM = {
    "enabled": False,       # True: assume os "horarios" abaixo
    "horarios": [],         # horário que também é da Sibila passa a ser dele(a)
    "voice_id": "",         # voz no ElevenLabs
    "ajustes": {},          # ajuste fino da voz, como em NARRACAO["vozes"]
    "avatar_id": "",        # visual no HeyGen
    "genero": "f",
    "motor": "",            # vazio = o mesmo de VIDEO
    "fracao": None,         # None = a mesma de VIDEO
    "cabeca": None,         # largura da cabeça na capa; None = a de capas.py
    "aviso_satira": "",     # descrição do YouTube, Instagram e TikTok
    "aviso_ia": "",         # vazio = o de YOUTUBE
}
# em ordem: se dois quiserem o mesmo horário, fica com o primeiro
PADROES = {
    FRIDA: {
        **COMUM,
        "nome": "Frida Luxemburgo",
        "apresentacao": "Eu sou a Frida Luxemburgo, esse é o canal ANCAPSI",
        "aviso_satira": "Este vídeo é uma sátira, com objetivo humorístico. "
                        "Frida Luxemburgo é uma personagem fictícia.",
    },
    PETER: {
        **COMUM,
        "enabled": True,    # só entra no ar com voice_id e avatar_id
        "horarios": ["15:00", "19:00"],
        "genero": "m",
        "nome": "Peter Turguniev",
        "apresentacao": "Eu sou o Peter Turguniev, esse é o canal ANCAPSI",
        # cabelo curto: com a largura da Sibila, que conta o cabelo solto, o
        # rosto dele ficaria enorme
        "cabeca": 360,
        "aviso_ia": "O avatar e a voz do Peter Turguniev neste vídeo foram "
                    "criados com inteligência artificial.",
    },
}


def bloco(quem: str) -> dict:
    """Configuração de quem não é a Sibila: FRIDA ou PETER, do config.py."""
    try:
        import config
    except ImportError:
        return dict(PADROES[quem])
    return {**PADROES[quem], **(getattr(config, quem.upper(), None) or {})}


def de_quem(rot: dict) -> str:
    """A marca do roteiro; vazia se for da Sibila."""
    quem = rot.get("apresentadora")
    return quem if quem in PADROES else ""


def da_frida(rot: dict) -> bool:
    return de_quem(rot) == FRIDA


def voz(rot: dict, padrao: str) -> str:
    """Nome da voz do vídeo, que faz parte do nome dos arquivos."""
    return de_quem(rot) or padrao


def vozes() -> dict:
    """As vozes deles, no formato de NARRACAO["vozes"]."""
    achadas = {}
    for quem in PADROES:
        b = bloco(quem)
        achadas[quem] = {k: b[k] for k in ("voice_id", "genero",
                                           "apresentacao")}
        if b["ajustes"]:
            achadas[quem]["ajustes"] = b["ajustes"]
    return achadas


def cfg_video(cfg: dict, rot: dict) -> dict:
    """Configuração do vídeo para quem apresenta. Sem avatar próprio, fica
    vazio de propósito: ninguém sai com o rosto da Sibila."""
    quem = de_quem(rot)
    if not quem:
        return dict(cfg)
    b = bloco(quem)
    novo = {**cfg, "voz": quem, "nome": b["nome"],
            "avatar_id": b["avatar_id"]}
    if b["motor"]:
        novo["motor"] = b["motor"]
    if b["fracao"] is not None:
        novo["fracao"] = b["fracao"]
    return novo


def aviso_satira(rot: dict) -> str:
    """Texto que diz que é piada; vazio em quem não faz sátira."""
    if not da_frida(rot):
        return ""
    return (bloco(FRIDA)["aviso_satira"].strip()
            or PADROES[FRIDA]["aviso_satira"])


def aviso_ia(rot: dict, padrao: str) -> str:
    """Aviso de voz e imagem feitas com IA, no texto que combina com quem
    apresenta. Nunca fica vazio por causa do bloco."""
    quem = de_quem(rot)
    return (bloco(quem)["aviso_ia"].strip() if quem else "") or padrao


def largura_cabeca(rot: dict, padrao: int) -> int:
    quem = de_quem(rot)
    return (bloco(quem)["cabeca"] if quem else None) or padrao


def nome_curto(rot: dict) -> str:
    """Também é o nome da pasta de fotos da capa, em minúsculas."""
    return (de_quem(rot) or "sibila").capitalize()


def horarios(quem: str) -> tuple:
    """(horários no ar, o que falta para entrar no ar)."""
    b = bloco(quem)
    if not b["enabled"]:
        return [], ""
    falta = [k for k in ("voice_id", "avatar_id", "horarios") if not b[k]]
    if falta:
        return [], "falta " + ", ".join(f'{quem.upper()}["{k}"]'
                                        for k in falta)
    return list(b["horarios"]), ""
