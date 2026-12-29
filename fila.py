# -*- coding: utf-8 -*-
"""Fila de revisão: tudo o que espera o aval do Ricardo antes de sair.

Fica em revisao.db (SQLite), só no servidor. Quem gera cria itens "pendente"; a
página de revisão (revisao.py) aprova, reprova ou edita; quem publica pega os
aprovados. O texto original fica guardado ao lado do editado.

Situações: pendente > aprovado > publicando > publicado
           pendente > reprovado ou expirado (voltam para pendente)
           publicando > erro (volta para aprovado, ou reprovado)
"""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

ARQUIVO = Path(__file__).resolve().parent / "revisao.db"
CAMPOS = ("id", "tipo", "conta", "titulo", "original", "texto", "dados",
          "imagem", "usar_imagem", "situacao", "aviso", "url", "criado",
          "mudou", "versao")


class Conflito(Exception):
    """O item mudou, ou não está mais na situação esperada."""


@contextmanager
def _banco():
    # uma conexão por uso: as threads e os comandos não dividem nada
    b = sqlite3.connect(ARQUIVO, timeout=30)
    b.row_factory = sqlite3.Row
    try:
        with b:
            b.execute("""CREATE TABLE IF NOT EXISTS itens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tipo TEXT NOT NULL, conta TEXT NOT NULL, titulo TEXT NOT NULL,
                original TEXT NOT NULL, texto TEXT NOT NULL,
                dados TEXT NOT NULL, imagem TEXT NOT NULL DEFAULT '',
                usar_imagem INTEGER NOT NULL DEFAULT 1,
                situacao TEXT NOT NULL DEFAULT 'pendente',
                aviso TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
                criado REAL NOT NULL, mudou REAL NOT NULL,
                versao INTEGER NOT NULL DEFAULT 1)""")
            b.execute("CREATE TABLE IF NOT EXISTS notas "
                      "(chave TEXT PRIMARY KEY, valor TEXT NOT NULL)")
            yield b
    finally:
        b.close()


def _item(linha) -> dict:
    d = dict(linha)
    d["dados"] = json.loads(d["dados"])
    return d


def criar(tipo: str, conta: str, titulo: str, texto: str, dados: dict,
          imagem: str = "") -> int:
    agora = time.time()
    with _banco() as b:
        return b.execute(
            "INSERT INTO itens (tipo, conta, titulo, original, texto, dados, "
            "imagem, criado, mudou) VALUES (?,?,?,?,?,?,?,?,?)",
            (tipo, conta, titulo, texto, texto,
             json.dumps(dados, ensure_ascii=False), imagem, agora, agora)
        ).lastrowid


def ler(item_id: int) -> dict:
    with _banco() as b:
        linha = b.execute("SELECT * FROM itens WHERE id=?",
                          (item_id,)).fetchone()
    return _item(linha) if linha else {}


def listar(situacoes, tipo: str = "", conta: str = "",
           limite: int = 200) -> list:
    """Do mais novo para o mais velho. situacoes vazio = todas."""
    onde, valores = [], []
    if situacoes:
        onde.append(f"situacao IN ({','.join('?' * len(situacoes))})")
        valores += list(situacoes)
    for campo, valor in (("tipo", tipo), ("conta", conta)):
        if valor:
            onde.append(f"{campo}=?")
            valores.append(valor)
    sql = ("SELECT * FROM itens" + (" WHERE " + " AND ".join(onde)
                                    if onde else "")
           + " ORDER BY id DESC LIMIT ?")
    with _banco() as b:
        return [_item(x) for x in b.execute(sql, (*valores, limite))]


def contar() -> dict:
    with _banco() as b:
        return dict(b.execute("SELECT situacao, COUNT(*) FROM itens "
                              "GROUP BY situacao").fetchall())


def mudar(item_id: int, de, versao: int = None, **novo) -> dict:
    """Muda o item só se ele ainda estiver em uma das situações "de" e, com
    versao, se ninguém mexeu nele depois que a página foi aberta."""
    novo["mudou"] = time.time()
    assert set(novo) <= set(CAMPOS)
    if "dados" in novo:
        novo["dados"] = json.dumps(novo["dados"], ensure_ascii=False)
    sql = (f"UPDATE itens SET {', '.join(f'{c}=?' for c in novo)}, "
           f"versao=versao+1 WHERE id=? AND situacao IN "
           f"({','.join('?' * len(de))})")
    valores = [*novo.values(), item_id, *de]
    if versao is not None:
        sql += " AND versao=?"
        valores.append(versao)
    with _banco() as b:
        if not b.execute(sql, valores).rowcount:
            raise Conflito("este item mudou depois que você abriu a página")
    return ler(item_id)


def proximo_aprovado(tipo: str) -> dict:
    """Reserva o aprovado mais antigo para publicar, ou {}."""
    with _banco() as b:
        linha = b.execute("SELECT id FROM itens WHERE tipo=? AND "
                          "situacao='aprovado' ORDER BY mudou LIMIT 1",
                          (tipo,)).fetchone()
    if not linha:
        return {}
    try:
        return mudar(linha["id"], ("aprovado",), situacao="publicando")
    except Conflito:
        return {}


def expirar(horas: float) -> int:
    agora = time.time()
    with _banco() as b:
        return b.execute(
            "UPDATE itens SET situacao='expirado', mudou=?, versao=versao+1 "
            "WHERE situacao='pendente' AND criado<?",
            (agora, agora - horas * 3600)).rowcount


def nota(chave: str, valor=None):
    """Lê uma anotação; com valor, grava."""
    with _banco() as b:
        if valor is not None:
            b.execute("INSERT OR REPLACE INTO notas VALUES (?,?)",
                      (chave, json.dumps(valor)))
            return valor
        linha = b.execute("SELECT valor FROM notas WHERE chave=?",
                          (chave,)).fetchone()
    return json.loads(linha["valor"]) if linha else None
