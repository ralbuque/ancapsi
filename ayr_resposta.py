# -*- coding: utf-8 -*-
"""Leitura da resposta do POST /post da Ayrshare, usada pelo ancapsi.py e pelo
redes.py.

Sem o cabeçalho Profile-Key, "id", "postIds" e "errors" vêm no primeiro nível.
Com ele, vêm dentro de uma lista: {"status": ..., "posts": [{...}]}.
Documentação: https://www.ayrshare.com/docs/apis/post/post
"""
import json
import re

_SEGREDO = re.compile(r"key|token|secret|authorization|password", re.I)


def _dicts(valor) -> list:
    return [x for x in valor if isinstance(x, dict)] \
        if isinstance(valor, list) else []


def ler(j) -> dict:
    """Junta os dois formatos: {"id", "postIds", "errors"}. Os erros são
    sempre dicionários com "message"."""
    j = j if isinstance(j, dict) else {}
    pid, feitos, erros = None, [], []
    for parte in [j] + _dicts(j.get("posts")):
        pid = pid or parte.get("id")
        feitos += _dicts(parte.get("postIds"))
        dela = parte.get("errors")
        dela = dela if isinstance(dela, list) else [dela] if dela else []
        if not dela and parte.get("status") == "error" \
                and (parte.get("message") or not _dicts(parte.get("posts"))):
            dela = [parte]          # erro geral, sem a lista "errors"
        for e in dela:
            e = e if isinstance(e, dict) else {"message": str(e)}
            erros.append(e if e.get("message") else
                         {**e, "message": para_log(e)})
    return {"id": pid, "postIds": feitos, "errors": erros}


def para_log(j, limite: int = 800) -> str:
    """Resposta em uma linha, sem chaves de acesso nem o texto do post."""
    def limpar(v):
        if isinstance(v, dict):
            return {k: "***" if _SEGREDO.search(str(k)) else
                    "..." if k == "post" else limpar(x) for k, x in v.items()}
        return [limpar(x) for x in v] if isinstance(v, list) else v
    return json.dumps(limpar(j), ensure_ascii=False)[:limite]
