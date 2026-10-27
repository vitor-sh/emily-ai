"""
sessao_longa.py — a Emily trabalhando sozinha numa tarefa por várias rodadas.

Pedido do Vitor (22/10/2026): sessões longas de trabalho sem ele mandar
mensagem a cada passo, testando com terminal, agente visual e o que precisar.

Como funciona
─────────────
- Ficha da tarefa (iniciar): objetivo, como saber que ficou pronto e limites
  (minutos e rodadas). Fica presa ao chat, gravada em disco.
- Cada rodada é um turno normal do modelo. No fim da rodada a Emily anota no
  diário (registrar) o que fez, o que falta e o erro atual, se houver.
- Quando o turno termina, o laço do chat (interface_web) pergunta a
  proxima_rodada(): se a sessão segue ativa e dentro dos limites, vem a
  mensagem de continuação e o modelo é acordado de novo.
- Para sozinha quando: ela encerra (pronto ou travou), estourou tempo ou
  rodadas, o mesmo erro apareceu 3 vezes, 2 rodadas seguidas sem anotar nada
  (sinal de que ela está só conversando) ou o Vitor apertou parar.
- Permissões continuam as do chat (permissoes.py): o que não foi liberado
  antes ainda abre o cartão e a rodada espera ele.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Optional

ATIVA = "ativa"
CONCLUIDA = "concluida"
PAUSADA = "pausada"

LIMITE_MINUTOS_PADRAO = 120
LIMITE_RODADAS_PADRAO = 30
LIMITE_MINUTOS_MAX = 12 * 60
LIMITE_RODADAS_MAX = 200
ERROS_IGUAIS_PARA_PARAR = 3
RODADAS_SEM_REGISTRO_PARA_PARAR = 2

PREFIXO_CONTINUACAO = "[sessão longa: continuação automática]"

_lock = threading.RLock()


def _log(msg: str) -> None:
    print(f"[SESSAO_LONGA] {msg}")


def _arquivo() -> Path:
    try:
        import emily_paths
        return emily_paths.arquivo_dados("sessoes_longas.json")
    except Exception:  # noqa: BLE001
        return Path(os.getenv("EMILY_DATA_DIR", str(Path.home() / ".local/share/emily"))) / "sessoes_longas.json"


def _ler() -> dict:
    try:
        dados = json.loads(_arquivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _gravar(dados: dict) -> None:
    caminho = _arquivo()
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        tmp = caminho.with_suffix(".tmp")
        tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, caminho)
    except OSError as e:
        _log(f"não gravei: {e}")


def _chat() -> str:
    try:
        import permissoes
        return permissoes.chat_atual()
    except Exception:  # noqa: BLE001
        return ""


def _limitar(valor, padrao: int, maximo: int) -> int:
    try:
        n = int(valor)
    except (TypeError, ValueError):
        return padrao
    return max(1, min(n, maximo))


def _norm_erro(erro: str) -> str:
    # Números e caminhos mudam a cada tentativa; o erro "igual" é a forma dele.
    texto = re.sub(r"\d+", "#", str(erro or "").lower())
    return re.sub(r"\s+", " ", texto).strip()[:200]


def estado(chat: Optional[str] = None) -> Optional[dict]:
    chat = chat if chat is not None else _chat()
    if not chat:
        return None
    with _lock:
        item = _ler().get(chat)
    return dict(item) if isinstance(item, dict) else None


def ativa(chat: Optional[str] = None) -> bool:
    s = estado(chat)
    return bool(s and s.get("estado") == ATIVA)


def iniciar(objetivo: str, criterio_pronto: str, limite_minutos=None, limite_rodadas=None,
            chat: Optional[str] = None) -> str:
    chat = chat if chat is not None else _chat()
    if not chat:
        return "Não sei em qual chat estou; sessão longa só funciona no chat do PC."
    objetivo = str(objetivo or "").strip()
    criterio = str(criterio_pronto or "").strip()
    if not objetivo or not criterio:
        return "Faltou o objetivo ou o critério de pronto. Sem isso eu não sei quando parar."
    agora = time.time()
    ficha = {
        "estado": ATIVA, "objetivo": objetivo[:2000], "criterio_pronto": criterio[:1000],
        "limite_minutos": _limitar(limite_minutos, LIMITE_MINUTOS_PADRAO, LIMITE_MINUTOS_MAX),
        "limite_rodadas": _limitar(limite_rodadas, LIMITE_RODADAS_PADRAO, LIMITE_RODADAS_MAX),
        "inicio": agora, "rodada": 1, "diario": [], "erros": {},
        "rodadas_sem_registro": 0, "registrou_nesta_rodada": False,
        "motivo_fim": "", "relatorio": "",
    }
    with _lock:
        dados = _ler()
        anterior = dados.get(chat)
        if isinstance(anterior, dict) and anterior.get("estado") == ATIVA:
            return ("Já tem uma sessão longa ativa neste chat: "
                    f"{anterior.get('objetivo', '')[:200]}. Encerre ela antes de abrir outra.")
        dados[chat] = ficha
        _gravar(dados)
    _log(f"iniciada em {chat[:12]}: {objetivo[:80]}")
    return (f"Sessão longa aberta: até {ficha['limite_rodadas']} rodadas ou "
            f"{ficha['limite_minutos']} minutos. Trabalhe agora; no fim de CADA rodada use "
            "sessao_longa_registrar. Quando o critério de pronto for verificado, ou se "
            "travar de vez, use sessao_longa_encerrar com o relatório.")


def registrar(feito: str, proximo: str = "", erro: str = "", chat: Optional[str] = None) -> str:
    chat = chat if chat is not None else _chat()
    with _lock:
        dados = _ler()
        s = dados.get(chat)
        if not isinstance(s, dict) or s.get("estado") != ATIVA:
            return "Não tem sessão longa ativa neste chat."
        entrada = {"rodada": s.get("rodada", 1), "quando": time.time(),
                   "feito": str(feito or "")[:1200], "proximo": str(proximo or "")[:600],
                   "erro": str(erro or "")[:600]}
        if s.get("registrou_nesta_rodada"):
            # Já anotou nesta rodada: está emendando rodadas num turno só.
            return ("Esta rodada já foi registrada. PARE agora: termine a resposta com uma "
                    "frase curta. A próxima rodada começa sozinha; não faça o passo seguinte aqui.")
        s.setdefault("diario", []).append(entrada)
        s["diario"] = s["diario"][-80:]
        s["registrou_nesta_rodada"] = True
        aviso = ""
        chave = _norm_erro(erro)
        if chave:
            erros = s.setdefault("erros", {})
            erros[chave] = int(erros.get(chave, 0)) + 1
            if erros[chave] >= ERROS_IGUAIS_PARA_PARAR:
                s["estado"] = PAUSADA
                s["motivo_fim"] = f"o mesmo erro apareceu {erros[chave]} vezes: {str(erro)[:200]}"
                aviso = (" O mesmo erro já apareceu 3 vezes, então pausei a sessão. Pare de "
                         "insistir e escreva o relatório: o que tentou, a causa provável e o "
                         "que o Vitor precisa decidir.")
            elif erros[chave] == ERROS_IGUAIS_PARA_PARAR - 1:
                aviso = (" Esse erro já se repetiu. Na próxima rodada, mude de abordagem "
                         "em vez de ajustar o mesmo detalhe.")
        dados[chat] = s
        _gravar(dados)
    if s.get("estado") != ATIVA:
        return "Anotado no diário." + aviso
    return ("Anotado no diário da rodada " + str(entrada["rodada"]) + "." + aviso +
            " Rodada encerrada: NÃO faça o próximo passo nesta resposta. Termine com uma "
            "frase curta; eu te acordo sozinha para a próxima rodada.")


def encerrar(motivo: str, relatorio: str, concluida: bool = True, chat: Optional[str] = None) -> str:
    chat = chat if chat is not None else _chat()
    with _lock:
        dados = _ler()
        s = dados.get(chat)
        if not isinstance(s, dict):
            return "Não tem sessão longa neste chat."
        s["estado"] = CONCLUIDA if concluida else PAUSADA
        s["motivo_fim"] = str(motivo or "")[:400]
        s["relatorio"] = str(relatorio or "")[:6000]
        s["fim"] = time.time()
        dados[chat] = s
        _gravar(dados)
    _log(f"encerrada em {chat[:12]}: {motivo[:80]}")
    return ("Sessão encerrada. Agora escreva pro Vitor o relatório: o que mudou, como você "
            "verificou, o que falhou e o que ficou pra ele decidir.")


def pausar(chat: str, motivo: str) -> None:
    with _lock:
        dados = _ler()
        s = dados.get(chat)
        if isinstance(s, dict) and s.get("estado") == ATIVA:
            s["estado"] = PAUSADA
            s["motivo_fim"] = motivo
            dados[chat] = s
            _gravar(dados)
            _log(f"pausada em {chat[:12]}: {motivo}")


def _resumo_diario(s: dict, ultimas: int = 6) -> str:
    linhas = []
    for e in (s.get("diario") or [])[-ultimas:]:
        linha = f"- rodada {e.get('rodada')}: {e.get('feito', '')}"
        if e.get("erro"):
            linha += f" | erro: {e['erro']}"
        if e.get("proximo"):
            linha += f" | próximo: {e['proximo']}"
        linhas.append(linha)
    return "\n".join(linhas) or "- (nada anotado ainda)"


def proxima_rodada(chat: str, cancelado: bool = False) -> Optional[str]:
    """
    Chamada quando um turno do chat termina. Devolve a mensagem que acorda a
    Emily de novo, ou None se a sessão parou (e grava por quê).
    """
    if not chat:
        return None
    with _lock:
        dados = _ler()
        s = dados.get(chat)
        if not isinstance(s, dict) or s.get("estado") != ATIVA:
            return None
        motivo = ""
        if cancelado:
            motivo = "o Vitor apertou parar"
        decorrido = (time.time() - float(s.get("inicio", time.time()))) / 60
        if not motivo and decorrido >= s.get("limite_minutos", LIMITE_MINUTOS_PADRAO):
            motivo = f"bateu o limite de {s.get('limite_minutos')} minutos"
        if not motivo and s.get("rodada", 1) >= s.get("limite_rodadas", LIMITE_RODADAS_PADRAO):
            motivo = f"bateu o limite de {s.get('limite_rodadas')} rodadas"
        if not motivo:
            if s.get("registrou_nesta_rodada"):
                s["rodadas_sem_registro"] = 0
            else:
                s["rodadas_sem_registro"] = int(s.get("rodadas_sem_registro", 0)) + 1
                if s["rodadas_sem_registro"] >= RODADAS_SEM_REGISTRO_PARA_PARAR:
                    motivo = "duas rodadas seguidas sem anotar progresso"
        if motivo:
            s["estado"] = PAUSADA
            s["motivo_fim"] = motivo
            dados[chat] = s
            _gravar(dados)
            _log(f"parou em {chat[:12]}: {motivo}")
            return None
        s["rodada"] = int(s.get("rodada", 1)) + 1
        s["registrou_nesta_rodada"] = False
        dados[chat] = s
        _gravar(dados)
    restante = max(0, int(s.get("limite_minutos", 0) - decorrido))
    return (
        f"{PREFIXO_CONTINUACAO} Rodada {s['rodada']} de {s.get('limite_rodadas')} "
        f"(sobram ~{restante} min). O Vitor não está acompanhando: siga sozinha.\n"
        f"Objetivo: {s.get('objetivo')}\n"
        f"Pronto quando: {s.get('criterio_pronto')}\n"
        f"Diário até aqui:\n{_resumo_diario(s)}\n"
        "Faça o próximo passo concreto com as ferramentas (terminal, tela, navegador, "
        "programação). Verifique o resultado de verdade, não presuma. No fim da rodada "
        "chame sessao_longa_registrar. Critério de pronto verificado, ou travou num ponto "
        "que só o Vitor resolve: chame sessao_longa_encerrar e escreva o relatório. "
        "Não repita ações que o diário já mostra como feitas."
    )


def mensagem_de_fim(chat: str) -> str:
    """Texto curto para o chat quando a sessão para por limite ou trava."""
    s = estado(chat) or {}
    if s.get("estado") != PAUSADA or not s.get("motivo_fim") or s.get("relatorio"):
        return ""
    return (f"Parei a sessão longa: {s['motivo_fim']}. Fiz {len(s.get('diario') or [])} "
            "anotações no diário; me chama com \"continua\" que eu retomo de onde parei.")


def retomar(chat: Optional[str] = None, minutos_extra=None, rodadas_extra=None) -> str:
    chat = chat if chat is not None else _chat()
    with _lock:
        dados = _ler()
        s = dados.get(chat)
        if not isinstance(s, dict):
            return "Não tem sessão longa neste chat pra retomar."
        if s.get("estado") == ATIVA:
            return "A sessão já está ativa."
        s["estado"] = ATIVA
        s["motivo_fim"] = ""
        s["relatorio"] = ""
        s["erros"] = {}
        s["rodadas_sem_registro"] = 0
        s["registrou_nesta_rodada"] = False
        decorrido = (time.time() - float(s.get("inicio", time.time()))) / 60
        s["limite_minutos"] = min(LIMITE_MINUTOS_MAX, int(decorrido) + _limitar(
            minutos_extra, LIMITE_MINUTOS_PADRAO, LIMITE_MINUTOS_MAX))
        s["limite_rodadas"] = min(LIMITE_RODADAS_MAX, int(s.get("rodada", 1)) + _limitar(
            rodadas_extra, LIMITE_RODADAS_PADRAO, LIMITE_RODADAS_MAX))
        dados[chat] = s
        _gravar(dados)
    return ("Sessão retomada. Diário até aqui:\n" + _resumo_diario(s, 10) +
            "\nSiga do próximo passo pendente e registre cada rodada.")
