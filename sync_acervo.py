"""Acervo compartilhado de chats, fatos e preferências.

O mesmo contrato (/chats/*, /memoria/sync, /preferencias/sync) é servido pelo
gateway do Fedora e pela Oracle. A Oracle fica sempre ligada, então Windows e
Fedora sincronizam com ela e nenhum dos dois depende do outro estar ligado.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Tuple

MAX_CAMPOS_PREFS = 500
MAX_TAMANHO_PREFS = 2 * 1024 * 1024

Resposta = Tuple[Dict[str, Any], int]


class PrefsArquivo:
    """Preferências sincronizáveis guardadas sem aplicar no processo.

    Na Oracle o runtime tem preferências próprias (Discord, call). As do PC
    ficam num arquivo separado só para viajar entre os desktops.
    """

    def __init__(self, caminho: Path):
        self.caminho = Path(caminho)
        self._lock = threading.Lock()

    def exportar(self) -> Dict[str, Dict[str, Any]]:
        try:
            dados = json.loads(self.caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(dados, dict):
            return {}
        return {k: v for k, v in dados.items()
                if isinstance(v, dict) and "valor" in v and "quando" in v}

    def mesclar(self, campos: Mapping[str, Any]) -> list[str]:
        with self._lock:
            atuais = self.exportar()
            mudaram: list[str] = []
            for chave, item in campos.items():
                if not isinstance(chave, str) or not chave or len(chave) > 100:
                    continue
                if not isinstance(item, dict) or "valor" not in item:
                    continue
                try:
                    quando = float(item["quando"])
                except (KeyError, TypeError, ValueError):
                    continue
                if quando <= float(atuais.get(chave, {}).get("quando", 0)):
                    continue
                if chave not in atuais and len(atuais) >= MAX_CAMPOS_PREFS:
                    continue
                atuais[chave] = {"valor": item["valor"], "quando": quando}
                mudaram.append(chave)
            if mudaram:
                self.caminho.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.caminho.with_suffix(".tmp")
                tmp.write_text(json.dumps(atuais, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, self.caminho)
            return mudaram


def preferencias(metodo: str, corpo: Any, exportar: Callable[[], dict],
                 mesclar: Callable[[dict], Any], tamanho: int | None = None) -> Resposta:
    if metodo == "POST":
        if tamanho and tamanho > MAX_TAMANHO_PREFS:
            return {"ok": False, "erro": "preferências grandes demais"}, 413
        if not isinstance(corpo, dict) or not isinstance(corpo.get("campos"), dict):
            return {"ok": False, "erro": "campos inválidos"}, 400
        mesclar(corpo["campos"])
    elif metodo != "GET":
        return {"ok": False, "erro": "rota de sincronização inválida"}, 404
    return {"ok": True, "campos": exportar()}, 200


def _meta(conversas, cid: str) -> dict | None:
    return next((c for c in conversas.listar() if c.get("id") == cid), None)


def atender(metodo: str, caminho: str, args: Mapping[str, Any], corpo: Any) -> Resposta:
    """Rotas /chats/* e /memoria/sync sobre os módulos conversas e memoria."""
    import conversas
    import memoria

    # Outro processo pode ter gravado: nunca devolver uma fotografia antiga.
    conversas.recarregar()
    corpo = corpo if isinstance(corpo, dict) else {}
    if caminho == "chats/delta" and metodo == "GET":
        try:
            desde = float(args.get("desde", 0))
        except (TypeError, ValueError):
            desde = 0.0
        return {"ok": True, "agora": time.time(),
                "geracao": conversas.geracao_atual(),
                "conversas": [c for c in conversas.listar() if c.get("mexida", 0) > desde],
                "apagadas": [a for a in conversas.listar_apagadas()
                             if a.get("quando", 0) > desde]}, 200
    if caminho == "chats/espera" and metodo == "GET":
        try:
            geracao = int(args.get("geracao", -1))
        except (TypeError, ValueError):
            geracao = -1
        try:
            timeout = min(25.0, max(0.0, float(args.get("timeout", 25))))
        except (TypeError, ValueError):
            timeout = 25.0
        atual, mudou = conversas.esperar_mudanca(geracao, timeout=timeout)
        return {"ok": True, "geracao": atual, "mudou": mudou}, 200
    if caminho.startswith("chats/abrir/") and metodo == "GET":
        cid = caminho.removeprefix("chats/abrir/")
        meta = _meta(conversas, cid)
        if meta is None:
            return {"ok": False, "erro": "conversa não encontrada"}, 404
        return {"ok": True, "id": cid, "titulo": meta["titulo"],
                "criada": meta["criada"], "mexida": meta["mexida"],
                "ramo": meta.get("ramo", 0), "mensagens": conversas.abrir(cid),
                "versoes": conversas.versoes(cid)}, 200
    if caminho == "chats/versao" and metodo == "POST":
        try:
            cid = str(corpo.get("id") or "").strip()
            pedido, versao = int(corpo.get("pedido")), int(corpo.get("versao"))
        except (TypeError, ValueError):
            return {"ok": False, "erro": "payload inválido"}, 400
        if conversas.trocar_versao(cid, pedido, versao) is None:
            return {"ok": False, "erro": "versão não encontrada"}, 404
        meta = _meta(conversas, cid) or {}
        return {"ok": True, "id": cid, "titulo": meta.get("titulo", "Conversa"),
                "criada": meta.get("criada", 0), "mexida": meta.get("mexida", 0),
                "ramo": meta.get("ramo", 0), "mensagens": conversas.abrir(cid),
                "versoes": conversas.versoes(cid)}, 200
    if caminho == "chats/gravar" and metodo == "POST":
        try:
            ok = conversas.gravar_externa(
                cid=str(corpo.get("id") or "").strip(),
                titulo=str(corpo.get("titulo") or ""),
                criada=float(corpo.get("criada") or 0),
                mexida=float(corpo.get("mexida") or 0),
                mensagens=corpo.get("mensagens") or [],
                ramo=int(corpo.get("ramo") or 0),
            )
        except (TypeError, ValueError) as exc:
            return {"ok": False, "erro": f"payload inválido: {exc}"}, 400
        return {"ok": ok, "pc_mais_novo": not ok}, 200
    if caminho.startswith("chats/apagar/") and metodo == "DELETE":
        conversas.apagar(caminho.removeprefix("chats/apagar/"))
        return {"ok": True}, 200
    if caminho == "memoria/sync" and metodo == "POST":
        try:
            estado = memoria.sincronizar_externa(
                fatos_externos=corpo.get("fatos") or [],
                apagados_externos=corpo.get("apagados") or {},
            )
        except (TypeError, ValueError, OSError) as exc:
            return {"ok": False, "erro": f"sync falhou: {exc}"}, 500
        return {"ok": True, "agora": time.time(), **estado}, 200
    return {"ok": False, "erro": "rota de sincronização inválida"}, 404


_preparado: Path | None = None


def preparar_nuvem(pasta_dados: Path) -> PrefsArquivo:
    """Na Oracle, o acervo dos desktops mora numa pasta própria dos dados."""
    global _preparado
    import conversas
    pasta = Path(pasta_dados) / "acervo"
    if _preparado != pasta:
        pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
        _preparado = pasta
    # A cada pedido: nada mais no runtime da nuvem deve mudar esse destino.
    conversas.ARQUIVO = pasta / "conversas.json"
    return PrefsArquivo(pasta / "preferencias.json")
