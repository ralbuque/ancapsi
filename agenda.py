# -*- coding: utf-8 -*-
"""Horários em que cada coisa é gerada, mudados na página de revisão.

Uma linha por conta do X e por apresentador(a) dos vídeos. Enquanto o Ricardo
não salva a tabela, valem os horários do config.py e de contas/; depois, só os
da tabela (guardada no revisao.db). A publicação não tem horário: acontece
quando ele aprova.
"""
import re
import time

import fila

CHAVE = "agenda"
MAXIMO = 24             # por linha: trava contra engano, que custa dinheiro
INTERVALO = 15          # minutos, no mínimo, entre dois da mesma linha
ULTIMO_VIDEO = 23 * 60 + 30     # depois disso, o dia vira antes de começar
POST, VIDEO = "post:", "video:"


def em_minutos(horario: str) -> int:
    h, m = horario.split(":")
    return int(h) * 60 + int(m)


def ler(linha: str):
    """{horário: quando foi incluído}, ou None se a tabela nunca foi salva."""
    linhas = (fila.nota(CHAVE) or {}).get("linhas")
    return None if linhas is None else linhas.get(linha, {})


def normalizar(horarios: list, nome: str, linha: str) -> list:
    achados = set()
    for x in horarios:
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(x).strip())
        if not m or int(m[1]) > 23 or int(m[2]) > 59:
            raise ValueError(f"{nome}: \"{x}\" não é um horário")
        achados.add(f"{int(m[1]):02d}:{m[2]}")
    ordem = sorted(achados)
    if len(ordem) > MAXIMO:
        raise ValueError(f"{nome}: o máximo é {MAXIMO} por dia")
    for a, b in zip(ordem, ordem[1:]):
        if em_minutos(b) - em_minutos(a) < INTERVALO:
            raise ValueError(f"{nome}: deixe pelo menos {INTERVALO} minutos "
                             f"entre {a} e {b}")
    if linha.startswith(VIDEO) and ordem and (em_minutos(ordem[-1])
                                              > ULTIMO_VIDEO):
        raise ValueError(f"{nome}: o último horário possível é 23:30")
    return ordem


def tabela() -> dict:
    """O que a página mostra."""
    import apresentadoras
    import posts
    import roteiros
    import config
    linhas = []
    ligados = posts.configuracao()["enabled"]
    for nome in posts.contas():
        c = posts.ler_conta(nome)
        linhas.append({
            "id": POST + nome, "nome": f"Posts de @{c['usuario_x']}",
            "horarios": list(c["horarios"]),
            "aviso": "" if ligados else "Posts desligados no config.py."})
    cfg = getattr(config, "ROTEIROS", None) or {}
    g = roteiros.Gerador(cfg, "", lambda *_: None, lambda *_: [])
    for quem in ("", *apresentadoras.PADROES):
        falta = apresentadoras.falta(quem) if quem else ""
        linhas.append({
            "id": VIDEO + (quem or roteiros.SIBILA),
            "nome": f"Vídeos do ANCAPSI: {(quem or 'sibila').capitalize()}",
            "horarios": [h for q, h in g.todas if q == quem],
            "aviso": ("" if g.cfg["enabled"] else
                      "Vídeos desligados no config.py.")
            or (f"Não gera ainda: {falta} no config.py." if falta else "")})
    return {"versao": (fila.nota(CHAVE) or {}).get("versao", 0),
            "linhas": linhas}


def salvar(versao: int, pedido: dict) -> dict:
    """Troca a tabela inteira. Conflito se ela mudou em outra janela."""
    atual = tabela()
    if versao != atual["versao"]:
        raise fila.Conflito("os horários mudaram em outra janela; recarregue")
    antes, agora, linhas = fila.nota(CHAVE), time.time(), {}
    for x in atual["linhas"]:
        if x["id"] not in pedido:
            raise ValueError(f"falta a linha {x['nome']}")
        ja = ((antes or {}).get("linhas", {}).get(x["id"], {}) if antes
              else dict.fromkeys(x["horarios"], 0))
        # o momento da inclusão evita gerar na hora um horário que já passou
        linhas[x["id"]] = {h: ja.get(h, agora) for h in normalizar(
            pedido[x["id"]], x["nome"], x["id"])}
    fila.nota(CHAVE, {"versao": versao + 1, "linhas": linhas})
    return tabela()
