"""Sincronização da memória unificada entre o PC e a Oracle (a Oracle é o centro).

A cada ciclo o PC manda o que é novo nele e recebe o que é novo na Oracle:
- eventos do journal (as trocas) viajam por ordem de inserção local;
- fatos viajam por `atualizado_em` e o mais recente vence. Esquecer ou substituir
  um fato é só um status novo, então também atravessa por aqui.

Eventos recebidos entram já como processados: quem os criou é quem extrai os fatos,
e os fatos chegam por este mesmo caminho. Sem isso as duas máquinas extrairiam os
mesmos eventos e a memória ficaria cheia de fatos repetidos.

Só o dono (dono_id) e o pool "general" atravessam. Memória de outras pessoas do
Discord e o pool de código ficam onde nasceram.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from .modelos import EventoMemoria, FatoMemoria

LIMITE_EVENTOS = 300
LIMITE_FATOS = 100
# Teto de quem recebe. Maior que o limite de envio de propósito: o envio passa do
# limite para não partir um empate de instante, e cortar aqui perderia esses itens.
MAX_RECEBIDOS = 5_000
MAX_TEXTO = 20_000
POOL = "general"
ARQUIVO_ESTADO = "sync-oracle.json"


# ── Conversão ─────────────────────────────────────────────────────────

def _evento_dict(evento: EventoMemoria) -> Dict[str, Any]:
    return {
        "id": evento.id, "papel": evento.papel, "texto": evento.texto,
        "canal": evento.canal, "timestamp": evento.timestamp,
        "conversa_id": evento.conversa_id, "external_id": evento.external_id,
        "privacy_scope": evento.privacy_scope,
    }


def _dict_evento(dados: Any, dono: str) -> Optional[EventoMemoria]:
    """Evento recebido, já com o dono local. Inválido vira None (nunca derruba o lote)."""
    try:
        texto = str(dados["texto"])
        if not texto.strip() or len(texto) > MAX_TEXTO:
            return None
        return EventoMemoria(
            owner_user_id=dono, papel=str(dados["papel"]), texto=texto,
            canal=str(dados["canal"])[:60], id=str(dados["id"])[:80],
            timestamp=float(dados["timestamp"]),
            conversa_id=str(dados.get("conversa_id") or "")[:200],
            external_id=str(dados.get("external_id") or "")[:300],
            privacy_scope=str(dados.get("privacy_scope") or "owner_private"),
            memory_pool=POOL,
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _fato_dict(fato: FatoMemoria) -> Dict[str, Any]:
    return {"id": fato.id, "texto": fato.texto, "metadata": fato.para_metadata()}


def _dict_fato(dados: Any, dono: str) -> Optional[FatoMemoria]:
    try:
        metadata = dict(dados["metadata"])
        if str(metadata.get("memory_pool") or POOL) != POOL:
            return None
        metadata["owner_user_id"] = dono
        texto = str(dados["texto"])
        if not texto.strip() or len(texto) > MAX_TEXTO:
            return None
        return FatoMemoria.de_registro(str(dados["id"])[:80], texto, metadata)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


# ── Exportar e aplicar ────────────────────────────────────────────────

def exportar(journal, armazenamento, dono: str, cursor_eventos: float, cursor_fatos: float,
             ignorar_eventos: Iterable[str] = (), ignorar_fatos: Iterable[str] = ()) -> Dict[str, Any]:
    """O que é novo aqui depois dos cursores. Os ids ignorados avançam o cursor sem viajar."""
    pares = journal.exportar_eventos(dono, cursor_eventos, LIMITE_EVENTOS, pools=(POOL,))
    sem_eco = set(ignorar_eventos)
    eventos = [_evento_dict(e) for e, _ in pares if e.id not in sem_eco]
    novo_eventos = pares[-1][1] if pares else cursor_eventos

    fatos: List[Dict[str, Any]] = []
    novo_fatos = cursor_fatos
    mais_fatos = False
    if hasattr(armazenamento, "exportar_fatos"):
        lista = armazenamento.exportar_fatos(dono, cursor_fatos, LIMITE_FATOS, pools=(POOL,))
        sem_eco_fatos = set(ignorar_fatos)
        fatos = [_fato_dict(f) for f in lista if f.id not in sem_eco_fatos]
        if lista:
            novo_fatos = lista[-1].atualizado_em
        mais_fatos = len(lista) >= LIMITE_FATOS
    return {
        "eventos": eventos, "fatos": fatos,
        "cursor": {"eventos": novo_eventos, "fatos": novo_fatos},
        "mais": len(pares) >= LIMITE_EVENTOS or mais_fatos,
    }


def aplicar(journal, armazenamento, dono: str, eventos: List[Any], fatos: List[Any],
            cursor_fatos: float) -> Dict[str, Any]:
    """Aplica o que veio do outro lado.

    `fatos_ate` é até onde os fatos (em ordem crescente) foram aplicados; o remetente
    só avança o cursor dele até aí, então uma falha no meio é repetida no próximo ciclo.
    """
    validos = [e for e in (_dict_evento(d, dono) for d in eventos[:MAX_RECEBIDOS]) if e]
    resultado: Dict[str, Any] = {
        "eventos_ok": False, "eventos_novos": 0, "ids_eventos": [e.id for e in validos],
        "fatos_ate": float(cursor_fatos), "fatos_mudados": 0, "ids_fatos": [],
    }
    try:
        resultado["eventos_novos"] = journal.importar_eventos(validos)
        resultado["eventos_ok"] = True
    except Exception as erro:  # noqa: BLE001 - o próximo ciclo repete
        resultado["erro_eventos"] = f"{type(erro).__name__}: {erro}"

    if not hasattr(armazenamento, "mesclar_fatos"):
        return resultado
    for dados in fatos[:MAX_RECEBIDOS]:
        fato = _dict_fato(dados, dono)
        if fato is None:
            try:
                resultado["fatos_ate"] = max(resultado["fatos_ate"],
                                             float(dados["metadata"]["updated_at"]))
            except (KeyError, TypeError, ValueError):
                pass
            continue
        try:
            resultado["fatos_mudados"] += armazenamento.mesclar_fatos(dono, [fato])
        except Exception as erro:  # noqa: BLE001 - embeddings fora do ar, por exemplo
            resultado["erro_fatos"] = f"{type(erro).__name__}: {erro}"
            break
        resultado["ids_fatos"].append(fato.id)
        resultado["fatos_ate"] = max(resultado["fatos_ate"], fato.atualizado_em)
    return resultado


def responder_troca(journal, armazenamento, dono: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Lado da Oracle: aplica o envio do PC e devolve o que é novo para ele."""
    envio = args.get("envio") if isinstance(args.get("envio"), dict) else {}
    cursor = args.get("cursor") if isinstance(args.get("cursor"), dict) else {}
    aplicado = aplicar(journal, armazenamento, dono,
                       list(envio.get("eventos") or []), list(envio.get("fatos") or []),
                       float(envio.get("cursor_fatos") or 0.0))
    recebido = exportar(journal, armazenamento, dono,
                        float(cursor.get("eventos") or 0.0), float(cursor.get("fatos") or 0.0),
                        ignorar_eventos=aplicado["ids_eventos"])
    return {
        "ok": True,
        "aceitos": {"eventos": aplicado["eventos_ok"], "fatos_ate": aplicado["fatos_ate"]},
        "recebido": recebido,
    }


# ── Lado do PC ────────────────────────────────────────────────────────

class EstadoSincronia:
    """Cursores do PC: o que já mandamos e o que já recebemos da Oracle."""

    CAMPOS = ("local_eventos", "local_fatos", "remoto_eventos", "remoto_fatos")

    def __init__(self, caminho: Path):
        self.caminho = Path(caminho)
        self.eco_eventos: set = set()   # só em memória: ids recebidos no ciclo anterior
        for campo in self.CAMPOS:
            setattr(self, campo, 0.0)
        try:
            dados = json.loads(self.caminho.read_text(encoding="utf-8"))
            for campo in self.CAMPOS:
                setattr(self, campo, float(dados.get(campo) or 0.0))
        except (OSError, ValueError, AttributeError):
            pass

    def salvar(self) -> None:
        tmp = self.caminho.with_suffix(".tmp")
        try:
            self.caminho.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({c: getattr(self, c) for c in self.CAMPOS}), encoding="utf-8")
            os.replace(tmp, self.caminho)
        except OSError:
            pass


def trocar_uma_vez(journal, armazenamento, dono: str, estado: EstadoSincronia,
                   enviar: Callable[[Dict[str, Any]], Dict[str, Any]],
                   prefs: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Um round-trip com a Oracle. `enviar` faz o POST e devolve o JSON."""
    envio = exportar(journal, armazenamento, dono, estado.local_eventos, estado.local_fatos,
                     ignorar_eventos=estado.eco_eventos)
    args: Dict[str, Any] = {
        "envio": {"eventos": envio["eventos"], "fatos": envio["fatos"],
                  "cursor_fatos": estado.local_fatos},
        "cursor": {"eventos": estado.remoto_eventos, "fatos": estado.remoto_fatos},
    }
    if prefs:
        args["prefs"] = prefs
    resposta = enviar({"operation": "trocar", "args": args})
    if not resposta.get("ok"):
        raise RuntimeError(str(resposta.get("mensagem") or "a Oracle recusou a troca"))

    aceitos = resposta.get("aceitos") or {}
    if aceitos.get("eventos"):
        estado.local_eventos = envio["cursor"]["eventos"]
    estado.local_fatos = max(estado.local_fatos, float(aceitos.get("fatos_ate") or 0.0))

    recebido = resposta.get("recebido") or {}
    aplicado = aplicar(journal, armazenamento, dono, list(recebido.get("eventos") or []),
                       list(recebido.get("fatos") or []), estado.remoto_fatos)
    # Evento recebido entra aqui com horário de agora e voltaria à Oracle no próximo ciclo. Fato não precisa
    # disto: ele guarda o horário de origem e a mesclagem só aplica o que for mais recente.
    estado.eco_eventos = set(aplicado["ids_eventos"])
    cursor = recebido.get("cursor") or {}
    if aplicado["eventos_ok"]:
        estado.remoto_eventos = max(estado.remoto_eventos, float(cursor.get("eventos") or 0.0))
    estado.remoto_fatos = max(estado.remoto_fatos, aplicado["fatos_ate"])
    estado.salvar()
    return {
        "mais": bool(envio["mais"] or recebido.get("mais")),
        "enviados": len(envio["eventos"]), "recebidos": len(recebido.get("eventos") or []),
        "fatos_enviados": len(envio["fatos"]), "fatos_recebidos": aplicado["fatos_mudados"],
        "prefs": resposta.get("prefs"),
    }


class SincroniaOracle:
    """Thread do PC que troca com a Oracle enquanto a Emily estiver aberta."""

    INTERVALO_S = 45.0
    ESPERA_ERRO_MAX_S = 600.0
    RODADAS_MAX = 40

    def __init__(self, obter_componentes: Callable[[], Any], enviar: Callable[[Dict[str, Any]], Dict[str, Any]],
                 dono: str, estado: EstadoSincronia,
                 prefs_locais: Optional[Callable[[], Dict[str, Any]]] = None,
                 aplicar_prefs: Optional[Callable[[Dict[str, Any]], None]] = None):
        self._obter = obter_componentes
        self._enviar = enviar
        self._dono = dono
        self._estado = estado
        self._prefs_locais = prefs_locais
        self._aplicar_prefs = aplicar_prefs
        self._parar = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._falhas = 0

    def ciclo(self) -> bool:
        """Uma passada completa (repete enquanto houver mais). True se falou com a Oracle."""
        componentes = self._obter()
        if componentes is None:
            return False
        journal, armazenamento = componentes
        for _ in range(self.RODADAS_MAX):
            prefs = self._prefs_locais() if self._prefs_locais else None
            resultado = trocar_uma_vez(journal, armazenamento, self._dono, self._estado,
                                       self._enviar, prefs)
            if resultado.get("prefs") and self._aplicar_prefs:
                self._aplicar_prefs(resultado["prefs"])
            if not resultado["mais"]:
                break
        return True

    def _rodar(self) -> None:
        while not self._parar.is_set():
            espera = self.INTERVALO_S
            try:
                self.ciclo()
                self._falhas = 0
            except Exception as erro:  # noqa: BLE001 - a Oracle fora do ar é normal
                self._falhas += 1
                espera = min(self.ESPERA_ERRO_MAX_S, self.INTERVALO_S * (2 ** min(self._falhas, 4)))
                if self._falhas in (1, 5):
                    print(f"[MEMORIA-SINCRONIA] Oracle indisponível ({type(erro).__name__}: {erro}); "
                          f"tento de novo em {espera:.0f}s")
            self._parar.wait(espera)

    def iniciar(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._parar.clear()
        self._thread = threading.Thread(target=self._rodar, name="memoria-sincronia-oracle", daemon=True)
        self._thread.start()

    def encerrar(self) -> None:
        self._parar.set()


__all__ = ["EstadoSincronia", "SincroniaOracle", "aplicar", "exportar", "responder_troca",
           "trocar_uma_vez", "ARQUIVO_ESTADO"]
