"""Cartão de perguntas das tarefas: formato, respostas e travas contra perguntar em círculo.

Um cartão tem de 1 a 3 perguntas. Cada pergunta tem um título curto, o texto,
até 3 opções (rótulo + uma frase de efeito, a recomendada primeiro) e o campo
"Outra resposta", que a interface sempre mostra. O formato antigo (uma
pergunta com opções em texto) continua valendo para o agente visual e o celular.

As travas valem por turno de tarefa: a mesma pergunta não volta depois de
respondida ou pulada, e um turno só abre alguns cartões. Pular significa
"siga com seu melhor julgamento", nunca "pergunte de novo".
"""
from __future__ import annotations

import difflib
import re
import threading
from collections import OrderedDict

MAX_PERGUNTAS = 3
MAX_OPCOES = 3
MAX_OPCOES_SIMPLES = 4      # formato antigo, em texto
TITULO_MAX = 24
ROTULO_MAX = 80
DESCRICAO_MAX = 200
PERGUNTA_MAX = 12000
RESPOSTA_MAX = 2000
LIMITE_CARTOES_TURNO = 4
LIMITE_LOGIN_TURNO = 3
_TURNOS_GUARDADOS = 64

MASCARA = "••••••"
TEXTO_PULADA = (
    "O Vitor pulou o cartão sem responder. Não pergunte isso de novo: siga com o seu "
    "melhor julgamento e diga, na resposta final, qual suposição você usou.")
TEXTO_SEM_RESPOSTA_ITEM = "sem resposta (siga com o seu melhor julgamento e declare a suposição)"
_LEMBRETE_LOGIN = (
    "Confira a página no navegador interno antes de seguir; não presuma que o login deu certo.")


def _uma_linha(valor, limite: int) -> str:
    if not isinstance(valor, (str, int, float)) or isinstance(valor, bool):
        return ""
    return " ".join(str(valor).split())[:limite]


def opcoes_simples(opcoes) -> list[str]:
    """Formato antigo: até 4 textos distintos, sem repetir por maiúsculas."""
    unicas = {}
    for opcao in opcoes if isinstance(opcoes, (list, tuple)) else ():
        if isinstance(opcao, str) and (texto := opcao.strip()[:240]):
            unicas.setdefault(texto.casefold(), texto)
            if len(unicas) == MAX_OPCOES_SIMPLES:
                break
    return list(unicas.values())


def _opcoes_estruturadas(opcoes) -> tuple[list[dict], bool]:
    saida, vistas, recomendada = [], set(), None
    for opcao in opcoes if isinstance(opcoes, (list, tuple)) else ():
        if isinstance(opcao, str):
            rotulo, descricao, marcada = opcao, "", False
        elif isinstance(opcao, dict):
            rotulo = opcao.get("rotulo") or opcao.get("label") or opcao.get("texto") or ""
            descricao = opcao.get("descricao") or opcao.get("description") or ""
            marcada = opcao.get("recomendada") is True
        else:
            continue
        rotulo, descricao = _uma_linha(rotulo, ROTULO_MAX), _uma_linha(descricao, DESCRICAO_MAX)
        if not rotulo or rotulo.casefold() in vistas:
            continue
        vistas.add(rotulo.casefold())
        item = {"rotulo": rotulo, "descricao": descricao}
        if marcada and recomendada is None:
            recomendada = item
        saida.append(item)
        if len(saida) == MAX_OPCOES:
            break
    if recomendada is not None:
        saida.remove(recomendada)
        saida.insert(0, recomendada)
    return saida, recomendada is not None


def normalizar(pergunta: str = "", opcoes=None, recomendar_primeira=False,
               perguntas=None) -> list[dict]:
    """Lista de perguntas pronta para a interface; nunca vazia se houver texto."""
    lista, ids = [], set()
    for i, item in enumerate(perguntas if isinstance(perguntas, (list, tuple)) else ()):
        if isinstance(item, str):
            item = {"pergunta": item}
        if not isinstance(item, dict):
            continue
        texto = str(item.get("pergunta") or item.get("texto") or item.get("question") or "").strip()
        if not texto:
            continue
        estruturadas, marcada = _opcoes_estruturadas(item.get("opcoes") or item.get("options"))
        ident = re.sub(r"[^\w-]", "", str(item.get("id") or ""))[:40] or f"p{i + 1}"
        while ident in ids:
            ident += "_"
        ids.add(ident)
        lista.append({
            "id": ident,
            "titulo": _uma_linha(item.get("titulo") or item.get("header"), TITULO_MAX),
            "pergunta": texto[:PERGUNTA_MAX],
            "opcoes": estruturadas,
            "recomendar_primeira": bool(estruturadas) and (
                marcada or item.get("recomendar_primeira") is True),
            "secreta": item.get("secreta") is True,
        })
        if len(lista) == MAX_PERGUNTAS:
            break
    if lista:
        return lista
    texto = str(pergunta or "").strip()[:PERGUNTA_MAX]
    if not texto:
        return []
    simples = opcoes_simples(opcoes)
    return [{"id": "p1", "titulo": "", "pergunta": texto,
             "opcoes": [{"rotulo": o, "descricao": ""} for o in simples],
             "recomendar_primeira": bool(simples) and bool(recomendar_primeira),
             "secreta": False}]


def normalizar_respostas(perguntas: list[dict], respostas) -> dict:
    """{id: {"resposta": texto, "opcao": índice|None}} só para ids do cartão."""
    if not isinstance(respostas, dict):
        return {}
    validas = {p["id"]: p for p in perguntas}
    saida = {}
    for ident, valor in respostas.items():
        if ident not in validas:
            continue
        if isinstance(valor, str):
            valor = {"resposta": valor}
        if not isinstance(valor, dict):
            continue
        texto = str(valor.get("resposta") or "").strip()[:RESPOSTA_MAX]
        opcao = valor.get("opcao")
        opcao = opcao if isinstance(opcao, int) and not isinstance(opcao, bool) and (
            0 <= opcao < len(validas[ident]["opcoes"])) else None
        if texto:
            saida[ident] = {"resposta": texto, "opcao": opcao}
    return saida


def _texto_visivel(pergunta: dict, resposta: str) -> str:
    return MASCARA if pergunta.get("secreta") and resposta else resposta


def resumo(perguntas: list[dict], respostas: dict, *, visivel: bool = True) -> str:
    """Uma linha por pergunta; com uma pergunta só, a própria resposta."""
    if len(perguntas) == 1:
        texto = respostas.get(perguntas[0]["id"], {}).get("resposta", "")
        return _texto_visivel(perguntas[0], texto) if visivel else texto
    linhas = []
    for p in perguntas:
        texto = respostas.get(p["id"], {}).get("resposta", "")
        if not texto:
            continue
        rotulo = p["titulo"] or _uma_linha(p["pergunta"], 60)
        linhas.append(f"{rotulo}: {_texto_visivel(p, texto) if visivel else texto}")
    return "\n".join(linhas)


def cartao_para_historico(perguntas: list[dict], respostas: dict) -> dict:
    """O que o chat guarda para desenhar "Perguntou N coisas" ao reabrir."""
    return {"perguntas": [{
        "titulo": p["titulo"],
        "pergunta": p["pergunta"][:600],
        "resposta": _texto_visivel(p, respostas.get(p["id"], {}).get("resposta", "")),
    } for p in perguntas]}


def texto_para_o_modelo(perguntas: list[dict], respostas: dict, *, tipo: str = "duvida",
                        livre: str = "") -> str:
    """Resultado da ferramenta: cada pergunta com a resposta, ou o que fazer sem ela."""
    if len(perguntas) <= 1:
        texto = "Resposta do Vitor: " + (resumo(perguntas, respostas, visivel=False) or livre)
    elif not respostas and livre:
        texto = "Resposta do Vitor (texto livre para o cartão inteiro): " + livre
    else:
        linhas = ["Respostas do Vitor:"]
        for p in perguntas:
            dado = respostas.get(p["id"], {})
            rotulo = p["titulo"] or _uma_linha(p["pergunta"], 120)
            linhas.append(f"- {rotulo} ({_uma_linha(p['pergunta'], 200)}): "
                          f"{dado.get('resposta') or TEXTO_SEM_RESPOSTA_ITEM}")
        texto = "\n".join(linhas)
    if tipo == "login":
        texto += "\n" + _LEMBRETE_LOGIN
    return texto


def texto_para_celular(perguntas: list[dict]) -> str:
    if len(perguntas) == 1:
        return perguntas[0]["pergunta"]
    return "\n".join(f"{i}. {p['pergunta']}" for i, p in enumerate(perguntas, 1))


# ── Travas por turno ────────────────────────────────────────────────
_turnos: "OrderedDict[str, dict]" = OrderedDict()
_lock = threading.Lock()


def chave(texto: str) -> str:
    sem_pontuacao = re.sub(r"[^\w\s]", " ", str(texto or "").casefold())
    return " ".join(sem_pontuacao.split())[:400]


def _estado(turno: str) -> dict:
    estado = _turnos.get(turno)
    if estado is None:
        estado = _turnos[turno] = {"cartoes": 0, "logins": 0, "feitas": {}}
        while len(_turnos) > _TURNOS_GUARDADOS:
            _turnos.popitem(last=False)
    return estado


def _parecida(alvo: str, feitas: dict):
    if alvo in feitas:
        return alvo
    numeros = re.findall(r"\d+", alvo)
    for anterior in feitas:
        # Perguntas que só mudam um número (porta, versão, linha) são diferentes.
        if (re.findall(r"\d+", anterior) == numeros
                and difflib.SequenceMatcher(None, alvo, anterior).ratio() >= 0.9):
            return anterior
    return None


def avaliar(turno: str, perguntas: list[dict], tipo: str = "duvida"):
    """Motivo para NÃO abrir o cartão, ou None se ele pode abrir."""
    if not turno:
        return None
    with _lock:
        estado = _estado(turno)
        if tipo == "login":
            if estado["logins"] >= LIMITE_LOGIN_TURNO:
                return ("O Vitor já foi chamado para login várias vezes neste trabalho. Não abra "
                        "outro cartão: confira a página, relate o que ainda bloqueia e siga com o "
                        "que não depende do login.")
            return None
        if estado["cartoes"] >= LIMITE_CARTOES_TURNO:
            return (f"Você já abriu {estado['cartoes']} cartões de pergunta neste trabalho. Não abra "
                    "outro: siga com o seu melhor julgamento, declare as suposições na resposta e, se "
                    "algo realmente depender do Vitor, explique isso no relato final.")
        for p in perguntas:
            anterior = _parecida(chave(p["pergunta"]), estado["feitas"])
            if anterior is None:
                continue
            resposta = estado["feitas"][anterior]
            if resposta is None:
                return ("O Vitor pulou essa pergunta antes. Não pergunte de novo: siga com o seu "
                        "melhor julgamento e diga qual suposição usou.")
            return ("Você já fez essa pergunta neste trabalho e o Vitor respondeu: «"
                    + resposta[:500] + "». Use essa resposta e não pergunte de novo.")
    return None


def registrar(turno: str, perguntas: list[dict], tipo: str, respostas: dict, *, pulada: bool) -> None:
    """Conta um cartão que o Vitor viu e guardou a resposta (ou o pulo)."""
    if not turno:
        return
    with _lock:
        estado = _estado(turno)
        estado["logins" if tipo == "login" else "cartoes"] += 1
        if tipo == "login":
            return
        for p in perguntas:
            dado = respostas.get(p["id"], {}).get("resposta", "")
            visivel = _texto_visivel(p, dado)
            estado["feitas"][chave(p["pergunta"])] = None if pulada or not dado else visivel


def disponivel(turno: str) -> bool:
    """Ainda cabe um cartão comum neste turno."""
    if not turno:
        return True
    with _lock:
        return _estado(turno)["cartoes"] < LIMITE_CARTOES_TURNO


def esquecer(turno: str) -> None:
    with _lock:
        _turnos.pop(turno, None)
