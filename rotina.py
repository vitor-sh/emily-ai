"""rotina.py — a Emily aprende a rotina do Vitor e sabe dela em qualquer canal.

Mora na Oracle (sempre ligada). Fontes:
- o vigia de novidades, a cada ciclo: Linux em uso/parado, Windows pelo Discord,
  jogo aberto, call, PC desligado;
- toda conversa com a Emily (PC, celular, Discord, call): canal e hora, e a
  categoria do pedido (programação, música, casa...). O texto da conversa NÃO é guardado.
- correções que ele mesmo dita ("eu acordo às 7 agora"), que passam na frente do aprendido.

Guarda só contagens por dia da semana e hora, uma linha do tempo curta das últimas
48 h (mudança de estado) e as correções. Contagens antigas perdem peso toda semana,
então a rotina nova vence a velha sem apagar nada de uma vez.

No PC (fora da Oracle) as funções públicas viram pedidos pra Oracle, com cache curto.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

ARQ = "rotina.json"
DECAIMENTO = 0.85              # peso das contagens antigas, aplicado uma vez por semana
JANELA_EVENTOS_S = 48 * 3600
CACHE_S = 120
_lock = threading.RLock()
_cache = {"ts": 0.0, "bloco": ""}

DIAS = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")

# Categorias de pedido (só o rótulo é guardado, nunca a frase).
CATEGORIAS = (
    ("programação", r"c[oó]dig|program|bug|teste|implement|commit|github|repo|script|fun[cç][aã]o|erro|deploy|apk|python|javascript"),
    ("música", r"m[uú]sica|toca\b|tocar|playlist|spotify|player|volume"),
    ("casa (luz/tomada)", r"\bluz\b|l[aâ]mpada|tomada|ventilador|air ?fryer"),
    ("jogos", r"\bjog[oa]|genshin|\blol\b|league|steam|partida|ranked"),
    ("pesquisa/notícias", r"pesquis|not[ií]cia|novidade|procura na internet|o que saiu"),
    ("navegador/downloads", r"navegador|\baba\b|site|baix[ae]|download|youtube|v[ií]deo"),
    ("arquivos/PC", r"pasta|arquivo|abre o|abrir o|terminal|instal"),
    ("Discord", r"discord|\bcall\b|servidor|\bdm\b"),
)

CORRECOES_VALIDAS = {
    "acordar": "hora que acorda em dia útil (HH:MM)",
    "acordar_fds": "hora que acorda no fim de semana (HH:MM)",
    "dormir": "hora que dorme em dia útil (HH:MM)",
    "dormir_fds": "hora que dorme no fim de semana (HH:MM)",
    "nota": "observação livre sobre a rotina",
    "humor_errado": "humor registrado errado (valor = o rótulo, ex. estressado; vazio = todos os ruins)",
}


class RotinaErro(Exception):
    pass


# ── Onde roda ────────────────────────────────────────────────────────

def na_oracle() -> bool:
    return os.getenv("EMILY_RUNTIME_CLOUD") == "1" or bool(os.getenv("EMILY_ROTINA_DIR"))


def pasta() -> Path:
    configurada = os.getenv("EMILY_ROTINA_DIR", "").strip()
    if configurada:
        p = Path(configurada).expanduser()
    else:
        import casa_inteligente as casa
        p = casa.pasta().parent / "rotina"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _vazio() -> dict:
    return {"amostras": {}, "conversas": {}, "canais": {}, "jogos": {}, "pedidos": {},
            "dias": {"util": [], "fds": []}, "eventos": [], "atual": {}, "ultimo_contato": {},
            "correcoes": {}, "notas": [], "decaimento": 0,
            # sinais extras: celular, luz, sono deduzido, LoL, GitHub, humor, diário
            "celular": {}, "atividade": [], "sono": [], "luz": {}, "lol": {}, "github": {},
            "humor": [], "diarios": [], "redes": {}, "marcos": {}}


def _ler() -> dict:
    try:
        dados = json.loads((pasta() / ARQ).read_text(encoding="utf-8"))
        if not isinstance(dados, dict):
            raise ValueError
    except (OSError, ValueError):
        dados = {}
    base = _vazio()
    for chave, valor in base.items():
        if not isinstance(dados.get(chave), type(valor)):
            dados[chave] = valor
    return dados


def _gravar(dados: dict) -> None:
    destino = pasta() / ARQ
    fd, temp = tempfile.mkstemp(dir=str(destino.parent), prefix=".rot-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False)
        os.chmod(temp, 0o600)
        os.replace(temp, destino)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


# ── Chaves ───────────────────────────────────────────────────────────

def _grupo(agora: datetime) -> str:
    return "fds" if agora.weekday() >= 5 else "util"


def _chave(agora: datetime) -> str:
    return f"{agora.weekday()}-{agora.hour:02d}"


def _hhmm(valor: str) -> str:
    m = re.fullmatch(r"\s*(\d{1,2})(?:[:h](\d{2})?)?\s*", str(valor or ""))
    if not m or int(m.group(1)) > 23 or int(m.group(2) or 0) > 59:
        raise RotinaErro(f"Horário inválido: '{valor}'. Use HH:MM.")
    return f"{int(m.group(1)):02d}:{int(m.group(2) or 0):02d}"


def _marcar_dia(dados: dict, agora: datetime) -> None:
    dias = dados["dias"].setdefault(_grupo(agora), [])
    hoje = agora.strftime("%Y-%m-%d")
    if hoje not in dias:
        dias.append(hoje)
        del dias[:-90]


def _decair(dados: dict, ts: float) -> None:
    # int: o _ler() troca tipo errado pelo padrão (0), e float apagaria a marca.
    if not dados.get("decaimento"):
        dados["decaimento"] = int(ts)
        return
    if ts - dados["decaimento"] < 7 * 86400:
        return
    dados["decaimento"] = int(ts)

    def reduzir(arvore):
        for chave, valor in list(arvore.items()):
            if isinstance(valor, dict):
                reduzir(valor)
            elif isinstance(valor, (int, float)):
                arvore[chave] = round(valor * DECAIMENTO, 3)
    for nome in ("amostras", "conversas", "canais", "jogos", "pedidos"):
        reduzir(dados[nome])


def categorizar(texto: str) -> list[str]:
    baixo = str(texto or "").lower()
    return [nome for nome, padrao in CATEGORIAS if re.search(padrao, baixo)][:3]


# ── Registro (na Oracle) ─────────────────────────────────────────────

def estado_de(ctx: dict) -> str:
    if ctx.get("windows"):
        return "windows"
    if ctx.get("online"):
        return "linux" if ctx.get("presente") else "linux_parado"
    return "fora"


def registrar_estado(ctx: dict, agora: Optional[datetime] = None) -> None:
    """Uma observação por ciclo do vigia (a cada ~15 min)."""
    agora = agora or datetime.now()
    ts = agora.timestamp()
    estado = estado_de(ctx)
    jogo = str(ctx.get("jogando") or "")[:60]
    if not e_jogo(jogo):
        jogo = ""
    call = bool(ctx.get("em_call"))
    with _lock:
        dados = _ler()
        if estado == "fora" and _falou_no_pc_agora(dados, ts):
            # O vigia não alcançou o PC, mas ele acabou de falar comigo por lá: tá no PC.
            estado = "linux"
        _decair(dados, ts)
        a = dados["amostras"].setdefault(_chave(agora), {})
        a["total"] = a.get("total", 0) + 1
        ativo = estado in ("linux", "windows") or bool(jogo) or call
        if ativo:
            _marcar_atividade(dados, ts, "pc")
        _aprender_rede_de_casa(dados, ts, estado)
        for nome, ligado in (("ativo", ativo), ("linux", estado == "linux"),
                             ("windows", estado == "windows"), ("jogando", bool(jogo)),
                             ("call", call), ("pc_ligado", estado != "fora")):
            if ligado:
                a[nome] = a.get(nome, 0) + 1
        if jogo:
            dados["jogos"].setdefault(jogo, {})
            dados["jogos"][jogo][_chave(agora)] = dados["jogos"][jogo].get(_chave(agora), 0) + 1
        if ativo:
            _marcar_dia(dados, agora)
        anterior = dados["atual"]
        dados["atual"] = {"ts": ts, "estado": estado, "jogo": jogo, "call": call}
        if (not dados["eventos"] or anterior.get("estado") != estado
                or anterior.get("jogo") != jogo or bool(anterior.get("call")) != call):
            dados["eventos"].append({"ts": ts, "estado": estado, "jogo": jogo, "call": call})
        dados["eventos"] = [e for e in dados["eventos"] if ts - e.get("ts", 0) <= JANELA_EVENTOS_S][-300:]
        _gravar(dados)


def registrar_conversa(canal: str, texto_usuario: str = "", agora: Optional[datetime] = None) -> None:
    """Ele falou comigo: está acordado e usando aquele canal. Só canal, hora e categoria."""
    registrar_conversa_rotulada(canal, categorizar(texto_usuario), humor_de(texto_usuario), agora,
                                passou=humor_passou(texto_usuario), tarde=fica_tarde(texto_usuario))


def conversa_ha_s(agora: Optional[datetime] = None) -> Optional[float]:
    """Segundos desde a última mensagem dele pra mim, em qualquer canal."""
    ts = (agora or datetime.now()).timestamp()
    try:
        ultimo = float((_ler().get("ultimo_contato") or {}).get("ts") or 0)
    except Exception:  # noqa: BLE001
        return None
    return ts - ultimo if ultimo else None


def registrar_conversa_rotulada(canal: str, categorias: list, humores: list,
                                agora: Optional[datetime] = None,
                                passou: Optional[list] = None, tarde: bool = False) -> None:
    agora = agora or datetime.now()
    ts = agora.timestamp()
    canal = _canal_legivel(canal)
    with _lock:
        dados = _ler()
        _decair(dados, ts)
        chave = _chave(agora)
        dados["conversas"][chave] = dados["conversas"].get(chave, 0) + 1
        por_canal = dados["canais"].setdefault(canal, {})
        por_canal[chave] = por_canal.get(chave, 0) + 1
        nomes_validos = {n for n, _ in CATEGORIAS}
        for categoria in [c for c in categorias if c in nomes_validos][:3]:
            p = dados["pedidos"].setdefault(categoria, {"total": 0, "horas": {}, "ultimo": 0})
            p["total"] = p.get("total", 0) + 1
            p["horas"][chave] = p["horas"].get(chave, 0) + 1
            p["ultimo"] = ts
        validos_humor = {n for n, _ in HUMORES}
        _encerrar_humores(dados, [p for p in (passou or []) if p in validos_humor or p == "*"][:3], ts)
        for h in [h for h in humores if h in validos_humor][:2]:
            recentes = [x for x in dados["humor"] if x.get("rotulo") == h and not x.get("passou")
                        and ts - x.get("ts", 0) < 3 * 3600]
            if not recentes:
                dados["humor"].append({"rotulo": h, "ts": ts, "canal": canal})
        dados["humor"] = [x for x in dados["humor"] if ts - x.get("ts", 0) <= 30 * 86400][-60:]
        dados["ultimo_contato"] = {"canal": canal, "ts": ts}
        if tarde:
            dados["marcos"]["fica_tarde"] = ts
        atual = dados.get("atual") or {}
        if canal.startswith("PC") and atual.get("estado") in (None, "fora", "linux_parado"):
            # Falar comigo pelo PC é sinal de uso: não pode continuar "longe do PC".
            dados["atual"] = {"ts": ts, "estado": "linux", "jogo": atual.get("jogo", ""),
                              "call": bool(atual.get("call"))}
            dados.setdefault("eventos", []).append(dict(dados["atual"]))
        _marcar_dia(dados, agora)
        _marcar_atividade(dados, ts, "conversa")
        _gravar(dados)


def _falou_no_pc_agora(dados: dict, ts: float) -> bool:
    contato = dados.get("ultimo_contato") or {}
    return str(contato.get("canal", "")).startswith("PC") and 0 <= ts - contato.get("ts", 0) <= 5 * 60


# Peças da Steam/Proton que aparecem como processo ou pasta, mas não são jogo.
_NAO_E_JOGO = re.compile(r"steam\s*linux\s*runtime|steamlinuxruntime|^proton\b|steamworks|"
                         r"pressure.?vessel|steam-runtime|^steam$", re.I)


def e_jogo(nome: str) -> bool:
    nome = str(nome or "").strip()
    return bool(nome) and not _NAO_E_JOGO.search(nome)


def _canal_legivel(canal: str) -> str:
    canal = str(canal or "web").lower()
    if canal.startswith("discord_call"):
        return "call do Discord"
    if canal.startswith("discord"):
        return "Discord"
    if canal in ("android", "celular", "mobile"):
        return "celular"
    if canal in ("voz", "voice"):
        return "PC (voz)"
    return "PC"


def corrigir(chave: str, valor: str = "", agora: Optional[datetime] = None) -> dict:
    agora = agora or datetime.now()
    chave = str(chave or "").strip().lower()
    if chave not in CORRECOES_VALIDAS:
        raise RotinaErro("Correção desconhecida. Use: " + ", ".join(CORRECOES_VALIDAS))
    with _lock:
        dados = _ler()
        if chave == "nota":
            texto = re.sub(r"\s+", " ", str(valor or "")).strip()[:200]
            if not texto:
                raise RotinaErro("Faltou o texto da observação.")
            dados["notas"] = [n for n in dados["notas"] if n.get("texto") != texto][-19:]
            dados["notas"].append({"texto": texto, "ts": agora.timestamp()})
            msg = f"Anotado na rotina: {texto}"
        elif chave == "humor_errado":
            alvo = str(valor or "").strip().lower()
            antes = len(dados.get("humor") or [])
            dados["humor"] = [h for h in dados.get("humor") or []
                              if not (h.get("rotulo") in HUMORES_RUINS
                                      and (not alvo or alvo in h.get("rotulo", "")))]
            msg = f"Tirei {antes - len(dados['humor'])} registro(s) de humor errado."
        elif not str(valor or "").strip():
            dados["correcoes"].pop(chave, None)
            msg = f"Tirei a correção de {CORRECOES_VALIDAS[chave]}; volto a usar o que eu aprendi."
        else:
            dados["correcoes"][chave] = {"valor": _hhmm(valor), "ts": agora.timestamp()}
            msg = f"Anotado: {CORRECOES_VALIDAS[chave]} = {dados['correcoes'][chave]['valor']}."
        _gravar(dados)
    _cache["ts"] = 0
    return {"ok": True, "mensagem": msg}


def esquecer_nota(trecho: str) -> dict:
    trecho = str(trecho or "").strip().lower()
    with _lock:
        dados = _ler()
        antes = len(dados["notas"])
        dados["notas"] = [n for n in dados["notas"] if trecho not in n.get("texto", "").lower()]
        _gravar(dados)
    tirou = antes - len(dados["notas"])
    return {"ok": tirou > 0, "mensagem": f"Tirei {tirou} observação(ões)." if tirou
            else "Não achei observação com esse trecho."}


# ── Padrões ──────────────────────────────────────────────────────────

def _horas_do_grupo(grupo: str) -> range:
    return range(5, 7) if grupo == "fds" else range(0, 5)


def _somar(tabela: dict, grupo: str, hora: int, campo: Optional[str] = None) -> float:
    total = 0.0
    for dia in _horas_do_grupo(grupo):
        valor = tabela.get(f"{dia}-{hora:02d}")
        if isinstance(valor, dict):
            total += float(valor.get(campo, 0)) if campo else 0
        elif isinstance(valor, (int, float)) and campo is None:
            total += float(valor)
    return total


def _razao(dados: dict, grupo: str, hora: int, campo: str) -> Optional[float]:
    total = _somar(dados["amostras"], grupo, hora, "total")
    if total < 2:
        return None
    return _somar(dados["amostras"], grupo, hora, campo) / total


def _acordado(dados: dict, grupo: str, hora: int) -> Optional[float]:
    r = _razao(dados, grupo, hora, "ativo")
    if r is None:
        return None
    conversa = _somar(dados["conversas"], grupo, hora)
    return min(1.0, r + (0.3 if conversa >= 1 else 0))


def _faixas(horas: list[int]) -> str:
    if not horas:
        return ""
    horas = sorted(set(horas))
    faixas, inicio, fim = [], horas[0], horas[0]
    for h in horas[1:]:
        if h == fim + 1:
            fim = h
        else:
            faixas.append((inicio, fim))
            inicio = fim = h
    faixas.append((inicio, fim))
    # junta a faixa que vira a meia-noite (22h-23h + 0h-1h)
    if len(faixas) > 1 and faixas[0][0] == 0 and faixas[-1][1] == 23:
        primeira = faixas.pop(0)
        faixas[-1] = (faixas[-1][0], primeira[1])
    return ", ".join(f"{a}h–{(b + 1) % 24}h" for a, b in faixas)


def confianca(dados: dict, grupo: str) -> str:
    n = len(dados["dias"].get(grupo, []))
    return "alta" if n >= 10 else "média" if n >= 4 else "baixa"


def acordar_aprendido(dados: dict, grupo: str) -> Optional[str]:
    for hora in range(5, 15):
        r = _acordado(dados, grupo, hora)
        if r is not None and r >= 0.5:
            return f"{hora:02d}:00"
    return None


def dormir_aprendido(dados: dict, grupo: str) -> Optional[str]:
    ultima, viu = None, False
    for hora in list(range(18, 24)) + list(range(0, 6)):
        r = _acordado(dados, grupo, hora)
        if r is None:
            continue
        viu = True
        if r >= 0.4:
            ultima = hora
    if not viu or ultima is None:
        return None
    return f"{(ultima + 1) % 24:02d}:00"


def padroes(dados: Optional[dict] = None) -> dict:
    dados = dados if dados is not None else _ler()
    saida = {}
    for grupo in ("util", "fds"):
        corr = dados["correcoes"]
        sufixo = "" if grupo == "util" else "_fds"
        sono = sono_aprendido(dados, grupo)
        horas = range(24)
        jogo = [h for h in horas if (_razao(dados, grupo, h, "jogando") or 0) >= 0.3]
        windows = [h for h in horas if (_razao(dados, grupo, h, "windows") or 0) >= 0.3]
        linux = [h for h in horas if (_razao(dados, grupo, h, "linux") or 0) >= 0.4]
        conversa = sorted(horas, key=lambda h: -_somar(dados["conversas"], grupo, h))
        conversa = [h for h in conversa[:4] if _somar(dados["conversas"], grupo, h) >= 1]
        saida[grupo] = {
            "acordar": (corr.get("acordar" + sufixo) or {}).get("valor") or sono.get("acordar")
            or acordar_aprendido(dados, grupo),
            "acordar_corrigido": bool(corr.get("acordar" + sufixo)),
            "dormir": (corr.get("dormir" + sufixo) or {}).get("valor") or sono.get("dormir")
            or dormir_aprendido(dados, grupo),
            "dormir_corrigido": bool(corr.get("dormir" + sufixo)),
            "sono_horas": sono.get("horas"), "noites": sono.get("noites", 0),
            "jogando": _faixas(jogo), "windows": _faixas(windows), "linux": _faixas(linux),
            "conversa": _faixas(conversa),
            "confianca": _max_confianca(confianca(dados, grupo), sono.get("noites", 0)),
            "dias": len(dados["dias"].get(grupo, [])),
        }
    jogos = sorted(((nome, sum(h.values())) for nome, h in dados["jogos"].items() if e_jogo(nome)),
                   key=lambda kv: -kv[1])
    saida["jogos"] = [nome for nome, peso in jogos[:4] if peso >= 1]
    pedidos = sorted(dados["pedidos"].items(), key=lambda kv: -kv[1].get("total", 0))
    saida["pedidos"] = [(nome, round(p.get("total", 0))) for nome, p in pedidos[:5] if p.get("total", 0) >= 1]
    canais = sorted(((nome, sum(h.values())) for nome, h in dados["canais"].items()), key=lambda kv: -kv[1])
    saida["canais"] = [nome for nome, peso in canais[:3] if peso >= 1]
    return saida


def hora_de_acordar(agora: datetime) -> Optional[str]:
    """Para o vigia: correção dele ou o aprendido aqui. None = sem dado bastante."""
    try:
        p = padroes()[_grupo(agora)]
        return p["acordar"] if (p["acordar_corrigido"] or p["confianca"] != "baixa") else None
    except Exception:  # noqa: BLE001 - rotina é melhoria
        return None


# ── Resumo pro prompt ────────────────────────────────────────────────

def _ha(ts: float, agora: float) -> str:
    minutos = int(max(0, agora - ts) // 60)
    if minutos < 1:
        return "agora mesmo"
    if minutos < 60:
        return f"há {minutos} min"
    horas = minutos // 60
    return f"há {horas}h{minutos % 60:02d}" if horas < 24 else f"há {horas // 24} dia(s)"


_ESTADOS = {"linux": "no PC (Linux), mexendo", "linux_parado": "com o PC (Linux) ligado mas parado",
            "windows": "no Windows (visto pelo Discord)", "fora": "longe do PC (PC desligado ou só no celular)"}


def _linha_agora(dados: dict, agora: datetime) -> str:
    ts = agora.timestamp()
    atual = dados.get("atual") or {}
    partes = []
    if atual and ts - atual.get("ts", 0) <= 40 * 60:
        texto = _ESTADOS.get(atual.get("estado"), "?")
        if atual.get("jogo"):
            texto += f", jogando {atual['jogo']}"
        if atual.get("call"):
            texto += ", em call no Discord"
        partes.append(f"Último sinal ({_ha(atual['ts'], ts)}): {texto}.")
    contato = dados.get("ultimo_contato") or {}
    if contato.get("ts"):
        partes.append(f"Última conversa comigo: {contato.get('canal', '?')}, {_ha(contato['ts'], ts)}.")
    return " ".join(partes)


def _linha_hoje(dados: dict, agora: datetime) -> str:
    inicio = agora.replace(hour=4, minute=0, second=0, microsecond=0)
    if agora.hour < 4:
        inicio -= timedelta(days=1)
    eventos = [e for e in dados.get("eventos", []) if e.get("ts", 0) >= inicio.timestamp()]
    if not eventos:
        return ""
    ativos = [e for e in eventos if e.get("estado") in ("linux", "windows") or e.get("jogo")]
    partes = []
    if ativos:
        partes.append("primeiro sinal de atividade às "
                      + datetime.fromtimestamp(ativos[0]["ts"]).strftime("%H:%M"))
    jogos = []
    for e in eventos:
        if e.get("jogo") and e["jogo"] not in jogos:
            jogos.append(e["jogo"])
    if jogos:
        partes.append("jogou " + ", ".join(jogos))
    if any(e.get("estado") == "windows" for e in eventos):
        partes.append("passou pelo Windows")
    return ("Hoje: " + "; ".join(partes) + ".") if partes else ""


def resumo(agora: Optional[datetime] = None, dados: Optional[dict] = None) -> str:
    agora = agora or datetime.now()
    dados = dados if dados is not None else _ler()
    tem_dado = any(dados[k] for k in ("amostras", "conversas", "correcoes", "notas", "celular", "sono",
                                      "luz", "humor", "diarios")) \
        or bool((dados.get("lol") or {}).get("partidas")) or bool((dados.get("github") or {}).get("pushes"))
    if not tem_dado:
        return ""
    p = padroes(dados)
    linhas = [f"Agora: {DIAS[agora.weekday()]}, {agora:%H:%M}. " + _linha_agora(dados, agora)]
    linhas += _linhas_extras_agora(dados, agora)
    hoje = _linha_hoje(dados, agora)
    if hoje:
        linhas.append(hoje)
    for grupo, nome in (("util", "Dia útil"), ("fds", "Fim de semana")):
        g = p[grupo]
        itens = []
        if g["acordar"]:
            itens.append(f"acorda ~{g['acordar']}" + (" (ele disse)" if g["acordar_corrigido"] else ""))
        if g["dormir"]:
            itens.append(f"dorme ~{g['dormir']}" + (" (ele disse)" if g["dormir_corrigido"] else ""))
        if g.get("sono_horas"):
            itens.append(f"dorme em média {g['sono_horas']} por noite ({g['noites']} noite(s) medidas)")
        for chave, rotulo in (("linux", "no Linux"), ("windows", "no Windows"),
                              ("jogando", "jogando"), ("conversa", "fala mais comigo")):
            if g[chave]:
                itens.append(f"{rotulo} {g[chave]}")
        if itens:
            linhas.append(f"{nome} (confiança {g['confianca']}, {g['dias']} dia(s) observados): "
                          + "; ".join(itens) + ".")
    if p["jogos"]:
        linhas.append("Jogos mais vistos: " + ", ".join(p["jogos"]) + ".")
    if p["pedidos"]:
        linhas.append("O que ele mais me pede: " + ", ".join(f"{n} ({c})" for n, c in p["pedidos"]) + ".")
    if p["canais"]:
        linhas.append("Onde mais fala comigo: " + ", ".join(p["canais"]) + ".")
    if dados["notas"]:
        linhas.append("Ele me contou: " + " | ".join(n["texto"] for n in dados["notas"][-8:]) + ".")
    linhas += _linhas_extras_historico(dados, agora)
    return "\n".join(l for l in linhas if l.strip())


def bloco_contexto(agora: Optional[datetime] = None) -> str:
    """Bloco do system prompt. Na Oracle lê direto; no PC pergunta pra Oracle (cache curto)."""
    if os.getenv("PYTEST_CURRENT_TEST") and not os.getenv("EMILY_ROTINA_DIR"):
        return ""
    try:
        if na_oracle():
            texto = resumo(agora)
        elif time.time() - _cache["ts"] < CACHE_S:
            texto = _cache["bloco"]
        else:
            r = _pedir_oracle({"acao": "resumo"}, timeout=(2, 4))
            texto = str(r.get("resumo") or "") if r.get("ok") else _cache["bloco"]
            _cache.update(ts=time.time(), bloco=texto)
    except Exception as erro:  # noqa: BLE001 - nunca quebra a conversa
        print(f"[ROTINA] resumo indisponível: {type(erro).__name__}: {erro}")
        _cache["ts"] = time.time()
        texto = _cache["bloco"]
    if not texto:
        return ""
    return ("\n\n━━━ ROTINA DO VITOR (aprendida por horários; vale em todos os canais) ━━━\n"
            "Dado observado, não ordem. Use pra entender o momento dele: hora, se tá jogando, "
            "se é tarde pra ele, o que costuma pedir. Correções dele valem mais que o aprendido. "
            "Comente a rotina só quando ajudar (ex.: já passou muito da hora que ele dorme); "
            "não fique recitando esses dados.\n" + texto + "\n━━━ FIM DA ROTINA ━━━")


# ── Humor (só o rótulo, nunca a frase) ───────────────────────────────

HUMORES = (
    ("cansado/com sono", r"cansad|exaust|com sono|morrendo de sono|t[oô] (mo|muito )?acabad|sonolent"),
    ("dor de cabeça", r"dor de cabe[cç]a|cabe[cç]a (t[aá] )?(pesada|doendo|latejando|explodindo)"),
    ("doente", r"\bdoente|gripad|resfriad|febre|passando mal|enjoad|vomit"),
    # "ansioso" sozinho é quase sempre hype ("ansioso pela live"), não estresse.
    ("estressado", r"estressad|irritad|nervos[oa]|de saco cheio|t[oô] puto"),
    ("triste", r"\btriste\b|desanimad|chatead|deprimid|pra baixo"),
    ("animado/feliz", r"\bfeliz\b|animad[oa]|empolgad|t[oô] (muito )?bem\b|dia (muito )?bom"),
)


HUMORES_RUINS = frozenset(n for n, _ in HUMORES if n != "animado/feliz")
# "já passou", "nem tô mais com", "melhorei": encerra o estado, não registra de novo.
_MELHOROU = re.compile(
    r"\b(j[aá] passou|passou|melhorei|melhorou|t[oô] (bem |muito )?melhor|me sinto melhor|sarei|sumiu"
    r"|(n[aã]o|nem) (t[oô]|estou|sinto)( mais com| mais| com))\b")
# Contado no passado ("ontem tive", "eu tava"): não é como ele está agora.
_PASSADO = re.compile(r"\b(ontem|anteontem|tava|tive|estava|tinha|fiquei)\b")
_GENERICO_MELHOROU = re.compile(r"\b(melhorei|t[oô] (bem |muito )?melhor|j[aá] me sinto melhor)\b")


_NEGA = re.compile(r"\b(n[aã]o|nem|nada de|sem|nenhum[a]?|zero|nunca|jamais)\b")
# Falando DO rótulo (da rotina, de um bug, de outra pessoa), não de como ele está.
_META = re.compile(r"\b(considerand|detect|aparec|marcand|contand|rotina|registr|pegando|"
                   r"esse|essa|ele t[aá]|ela t[aá]|eles|elas|voc[eê] t[aá]|tu t[aá])\b")


def _frases_humor(texto: str):
    baixo = str(texto or "").lower()
    for frase in re.split(r"[.!?;,\n]+|\s+mas\s+|\s+por[eé]m\s+|\s+e\s+(?=\w+\s+(?:t[aá]|t[oô]|ficou|deu)\b)", baixo):
        rotulos = [nome for nome, padrao in HUMORES if re.search(padrao, frase)]
        yield frase, rotulos


def _negado(frase: str, padrao: str) -> bool:
    """Negação antes do termo, na mesma frase: 'nada de dor de cabeça', 'não tô estressado'."""
    m = re.search(padrao, frase)
    return bool(m and _NEGA.search(frase[:m.start()]))


def humor_de(texto: str) -> list[str]:
    """Como ele diz que está AGORA. Negação, melhora, relato do passado ou comentário
    sobre o próprio rótulo não contam."""
    saida = []
    padroes = dict(HUMORES)
    for frase, rotulos in _frases_humor(texto):
        if not rotulos or _MELHOROU.search(frase) or _PASSADO.search(frase) or _META.search(frase):
            continue
        achados = [r for r in rotulos if not _negado(frase, padroes[r])]
        if any(r in HUMORES_RUINS for r in achados):
            achados = [r for r in achados if r != "animado/feliz"]  # "tô bem cansado" não é feliz
        saida += [r for r in achados if r not in saida]
    ordem = [n for n, _ in HUMORES]
    return sorted(saida, key=ordem.index)[:2]


_FICA_TARDE = re.compile(
    r"(vou|vamo[s]?|quero|queria|pretendo|bora|vai)\s+(ficar|virar|varar|dormir)\s+(acordad[oa]\s+)?"
    r"(at[eé]\s+)?(um pouco\s+|bem\s+|mais\s+)*(mais\s+)?(tarde|a noite|madrugada)"
    r"|amanh[aã]\s+(eu\s+)?(vou\s+)?(fico|ficar|t[oô]|estou)\s+(de\s+)?(boa|dboa|livre|folga)"
    r"|n[aã]o\s+vou\s+dormir\s+(agora|t[aã]o\s+cedo|ainda)", re.I)


def fica_tarde(texto: str) -> bool:
    """Ele avisou que vai ficar acordado até mais tarde hoje."""
    return bool(_FICA_TARDE.search(str(texto or "")))


def humor_passou(texto: str) -> list[str]:
    """Estados ruins que ele disse que já passaram. '*' = melhora sem dizer do quê."""
    saida = []
    padroes = dict(HUMORES)
    for frase, rotulos in _frases_humor(texto):
        # "não tô nem um pouco estressado" também desmente o que ficou registrado
        negados = [r for r in rotulos if r in HUMORES_RUINS and _negado(frase, padroes[r])]
        saida += [r for r in negados if r not in saida]
        if not _MELHOROU.search(frase):
            continue
        ruins = [r for r in rotulos if r in HUMORES_RUINS]
        if ruins:
            saida += [r for r in ruins if r not in saida]
        elif _GENERICO_MELHOROU.search(frase) and "*" not in saida:
            saida.append("*")
    return saida[:3]


def _encerrar_humores(dados: dict, resolvidos, ts: float) -> None:
    for alvo in resolvidos:
        for h in dados.get("humor") or []:
            if h.get("passou") or ts - h.get("ts", 0) > 3 * 86400 or h.get("ts", 0) > ts:
                continue
            rotulo = h.get("rotulo")
            if rotulo == alvo or (alvo == "*" and rotulo in HUMORES_RUINS):
                h["passou"] = ts


def _quando(ts_evento: float, agora_ts: float) -> str:
    """'hoje 11:12', 'ontem 22:40', 'seg 12/10 09:10': o dia de verdade, não 'há 5h'."""
    try:
        import tempo_conversa as tc
        r = tc.rotulo(ts_evento, agora_ts)
        return r if " " in r else "hoje " + r
    except Exception:  # noqa: BLE001
        return datetime.fromtimestamp(ts_evento).strftime("%d/%m %H:%M")


# ── Atividade de qualquer fonte (base do sono deduzido) ──────────────

JANELA_ATIVIDADE_S = 4 * 86400
SONO_MIN_S = 3 * 3600
# Buraco maior que isso não é sono, é falta de dado (coleta desligada, PC/app fora do ar).
SONO_MAX_S = 14 * 3600
# Sinal de celular sem outro sinal a menos disso, antes e depois, é tocada solta.
SOLTO_S = 30 * 60


def _sono_plausivel(dormiu: float, acordou: float) -> bool:
    return SONO_MIN_S <= (acordou - dormiu) <= SONO_MAX_S


def _marcar_atividade(dados: dict, ts: float, fonte: str) -> None:
    """Um sinal de que ele estava acordado mexendo em algo. Junta sinais do mesmo tipo a cada 5 min."""
    lista = dados.setdefault("atividade", [])
    # A luz muda poucas vezes e o último clique conta (apagar 4 min depois de acender
    # é a hora de deitar): ela não é juntada.
    if fonte != "luz" and lista and lista[-1][1] == fonte and 0 <= ts - lista[-1][0] < 300:
        return
    if any(x[0] == round(ts) and x[1] == fonte for x in lista[-50:]):
        return
    lista.append([round(ts), fonte])
    lista.sort(key=lambda x: x[0])
    dados["atividade"] = [x for x in lista if ts - x[0] <= JANELA_ATIVIDADE_S][-1500:]


def _noite_de(ts: float) -> str:
    """A noite de 20/10 é a que começa no dia 20 (dormir 1h do dia 21 conta como noite de 20)."""
    return (datetime.fromtimestamp(ts) - timedelta(hours=12)).strftime("%Y-%m-%d")


def inferir_sono(dados: dict) -> None:
    """Acha o maior buraco sem atividade em cada noite. Começo = dormiu, fim = acordou."""
    fontes: dict = {}
    for t, fonte in dados.get("atividade", []):
        fontes.setdefault(t, set()).add(fonte)
    pontos = sorted(fontes)
    noites = {}
    for i in range(len(pontos) - 1):
        a, j = pontos[i], i + 1
        # Uma tocada solta no celular de madrugada (antes das 8h, sem nada a menos de
        # 30 min antes e depois) não é acordar: ele olhou a hora e voltou a dormir, ou
        # foi sinal fantasma. O fim do sono passa por cima dela enquanto couber no teto.
        while (j + 1 < len(pontos) and fontes[pontos[j]] == {"celular"}
               and datetime.fromtimestamp(pontos[j]).hour < 8
               and pontos[j] - pontos[j - 1] > SOLTO_S and pontos[j + 1] - pontos[j] > SOLTO_S
               and pontos[j + 1] - a <= SONO_MAX_S):
            j += 1
        b = pontos[j]
        if not _sono_plausivel(a, b):
            continue
        inicio = datetime.fromtimestamp(a)
        if not (inicio.hour >= 19 or inicio.hour < 8):
            continue  # cochilo à tarde não é a noite de sono
        noite = _noite_de(a)
        if noite not in noites or (b - a) > noites[noite][1] - noites[noite][0]:
            noites[noite] = (a, b)
    # Descarta noites antigas gravadas antes do teto (ex.: 20.9h, 43h vindas de buraco de coleta).
    registros = {r["noite"]: r for r in dados.get("sono", [])
                 if _sono_plausivel(r.get("dormiu", 0), r.get("acordou", 0))}
    for noite, (a, b) in noites.items():
        reg = {"noite": noite, "dormiu": a, "acordou": b, "horas": round((b - a) / 3600, 2)}
        for nome, evs in (("carregador", (dados.get("celular") or {}).get("carregou_em", [])),
                          ("luz_apagou", (dados.get("luz") or {}).get("apagou_em", []))):
            perto = [t for t in evs if a - 3600 <= t <= a + 3600]
            if perto:
                reg[nome] = max(perto)
        registros[noite] = reg
    dados["sono"] = sorted(registros.values(), key=lambda r: r["noite"])[-60:]


def _media_circular(minutos: list[int], vira_meia_noite: bool) -> str:
    ajustados = [(m + 1440) if (vira_meia_noite and m < 720) else m for m in minutos]
    ajustados.sort()
    meio = ajustados[len(ajustados) // 2]
    meio %= 1440
    return f"{meio // 60:02d}:{meio % 60:02d}"


def sono_aprendido(dados: dict, grupo: str) -> dict:
    noites = []
    for r in dados.get("sono", []):
        if not _sono_plausivel(r.get("dormiu", 0), r.get("acordou", 0)):
            continue
        dia = datetime.strptime(r["noite"], "%Y-%m-%d")
        acordou = datetime.fromtimestamp(r["acordou"])
        # dormir conta pelo dia da noite; acordar pelo dia em que acordou
        noites.append((("fds" if dia.weekday() >= 4 and dia.weekday() != 6 else "util"),
                       ("fds" if acordou.weekday() >= 5 else "util"), r))
    dorme = [r for g, _, r in noites if g == grupo]
    acorda = [r for _, g, r in noites if g == grupo]
    saida = {"noites": max(len(dorme), len(acorda))}
    if len(dorme) >= 2:
        mins = [datetime.fromtimestamp(r["dormiu"]).hour * 60 + datetime.fromtimestamp(r["dormiu"]).minute
                for r in dorme[-14:]]
        saida["dormir"] = _media_circular(mins, True)
    if len(acorda) >= 2:
        mins = [datetime.fromtimestamp(r["acordou"]).hour * 60 + datetime.fromtimestamp(r["acordou"]).minute
                for r in acorda[-14:]]
        saida["acordar"] = _media_circular(mins, False)
        horas = sorted(r["horas"] for r in acorda[-14:])[len(acorda[-14:]) // 2]
        saida["horas"] = f"{int(horas)}h{int(round((horas % 1) * 60)):02d}"
    return saida


def _max_confianca(por_horas: str, noites: int) -> str:
    ordem = ["baixa", "média", "alta"]
    por_sono = "alta" if noites >= 10 else "média" if noites >= 4 else "baixa"
    return max(por_horas, por_sono, key=ordem.index)


# ── Celular ──────────────────────────────────────────────────────────

EVENTOS_CELULAR = {"tela_on", "tela_off", "desbloqueou", "carregador_on", "carregador_off",
                   "midia_on", "midia_off", "foto"}


def registrar_celular(sinal: dict, agora: Optional[datetime] = None) -> dict:
    """O app manda o estado do celular quando muda e a cada ~15 min. Sem GPS, sem conteúdo."""
    agora = agora or datetime.now()
    ts = agora.timestamp()
    evento = str(sinal.get("evento") or "foto")
    if evento not in EVENTOS_CELULAR:
        raise RotinaErro("Evento de celular desconhecido.")
    rede = re.sub(r"[^a-f0-9]", "", str(sinal.get("rede") or "").lower())[:16]
    with _lock:
        dados = _ler()
        cel = dados["celular"]
        anterior_tela = cel.get("tela")
        tela = bool(sinal.get("tela"))
        midia = bool(sinal.get("midia"))
        carregando = bool(sinal.get("carregando"))
        cel.update({"ts": ts, "tela": tela, "midia": midia, "carregando": carregando,
                    "wifi": bool(sinal.get("wifi")), "rede": rede if sinal.get("wifi") else "",
                    "bateria": _int_ou(sinal.get("bateria"))})
        # A tela acende sozinha (notificação) com o celular bloqueado e ele dormindo:
        # só conta uso depois de DESBLOQUEAR, até a tela apagar de novo.
        if evento == "desbloqueou":
            cel["desbloqueado"] = True
        elif evento == "tela_off" or not tela:
            cel["desbloqueado"] = False
        desbloqueado = tela and bool(cel.get("desbloqueado"))
        ocioso = _int_ou(sinal.get("ocioso_s"))
        if ocioso is not None and desbloqueado:
            cel["ultimo_uso"] = ts - ocioso
        # desbloqueou, ou mexeu há pouco / tá vendo vídeo com ele desbloqueado = acordado
        if evento == "desbloqueou" or (desbloqueado and ((ocioso or 0) < 600 or midia)):
            cel["ultimo_uso"] = ts
            _marcar_atividade(dados, ts, "celular")
        if evento == "desbloqueou":
            cel["ultimo_desbloqueio"] = ts
        if evento == "tela_off" or (anterior_tela and not tela):
            cel["tela_off_desde"] = ts
        if tela:
            cel.pop("tela_off_desde", None)
        if evento == "carregador_on":
            cel["carregou_em"] = [t for t in cel.get("carregou_em", []) if ts - t < 7 * 86400][-30:] + [ts]
        if evento == "midia_on":
            cel["midia_desde"] = ts
        if not midia:
            cel.pop("midia_desde", None)
        _aprender_rede_de_casa(dados, ts, None)
        inferir_sono(dados)
        _gravar(dados)
    _cache["ts"] = 0
    return {"ok": True, "mensagem": "ok"}


def _int_ou(valor) -> Optional[int]:
    try:
        return int(float(valor))
    except (TypeError, ValueError):
        return None


def _aprender_rede_de_casa(dados: dict, ts: float, estado: Optional[str]) -> None:
    """Wi-Fi de casa sem GPS: a rede em que o celular está quando o Linux (que fica em casa) tá em uso."""
    cel = dados.get("celular") or {}
    atual = dados.get("atual") or {}
    estado = estado or atual.get("estado")
    pc_em_uso = estado in ("linux", "windows") and ts - (atual.get("ts") or ts) <= 20 * 60
    if not (pc_em_uso and cel.get("rede") and ts - cel.get("ts", 0) <= 20 * 60):
        return
    redes = dados.setdefault("redes", {})
    redes[cel["rede"]] = round(redes.get(cel["rede"], 0) + 1, 2)


def rede_de_casa(dados: dict) -> str:
    redes = dados.get("redes") or {}
    if not redes:
        return ""
    melhor, peso = max(redes.items(), key=lambda kv: kv[1])
    return melhor if peso >= 2 else ""


def em_casa(dados: dict, ts: float) -> Optional[bool]:
    cel = dados.get("celular") or {}
    casa = rede_de_casa(dados)
    if not casa or ts - cel.get("ts", 0) > 40 * 60:
        return None
    if cel.get("wifi") and cel.get("rede") == casa:
        return True
    return False if cel.get("wifi") or cel.get("rede") == "" else None


def celular_em_uso(agora: Optional[datetime] = None) -> bool:
    """Pro vigia: tela ligada e usada nos últimos minutos = ele tá acordado no celular."""
    ts = (agora or datetime.now()).timestamp()
    try:
        cel = _ler().get("celular") or {}
    except Exception:  # noqa: BLE001
        return False
    return bool(cel.get("tela")) and bool(cel.get("desbloqueado")) and ts - max(cel.get("ultimo_uso", 0), cel.get("ts", 0) if cel.get("tela") else 0) <= 5 * 60 \
        and ts - cel.get("ts", 0) <= 20 * 60


# ── Luz ──────────────────────────────────────────────────────────────

def _mudar_luz(dados: dict, ts: float, ligada: bool) -> None:
    luz = dados["luz"]
    if luz.get("ligada") is not None and bool(luz.get("ligada")) == ligada:
        return
    if luz.get("ligada") is not None:
        _marcar_atividade(dados, ts, "luz")  # alguém mexeu no interruptor: acordado
    luz["desde"] = ts
    if not ligada:
        apagou = [t for t in luz.get("apagou_em", []) if ts - t < 7 * 86400 and abs(t - ts) > 60]
        luz["apagou_em"] = sorted(apagou + [ts])[-30:]
    luz["ligada"] = ligada


HISTORICO_LUZ_S = 3 * 86400


def registrar_luz(ligada: Optional[bool], agora: Optional[datetime] = None,
                  historico: Optional[list] = None) -> None:
    """Lida no ciclo do vigia. Só a lâmpada: a tomada muda de aparelho e não diz nada da rotina.

    historico: mudanças [(ts, ligada)] desde a última leitura (log da Tuya). Sem ele,
    acender e apagar no interruptor entre dois ciclos de 15 min sumia sem deixar rastro.
    """
    agora = agora or datetime.now()
    ts = agora.timestamp()
    if ligada is None and not historico:
        return
    with _lock:
        dados = _ler()
        luz = dados["luz"]
        desde = luz.get("hist_ts") or 0
        for t, valor in sorted(historico or []):
            if desde < t <= ts:
                _mudar_luz(dados, t, bool(valor))
        if historico is not None:
            luz["hist_ts"] = ts
        if ligada is not None:
            _mudar_luz(dados, ts, ligada)
            luz["ts"] = ts
        inferir_sono(dados)
        _gravar(dados)


def ler_historico_luz(agora: Optional[datetime] = None) -> Optional[list]:
    """O que a Tuya registrou da lâmpada desde a última consulta (no máximo 3 dias)."""
    ts = (agora or datetime.now()).timestamp()
    try:
        import casa_inteligente as casa
        if not casa.configurada():
            return None
        desde = max(float((_ler().get("luz") or {}).get("hist_ts") or 0), ts - HISTORICO_LUZ_S)
        return casa.historico_luz(desde, ts)
    except Exception as erro:  # noqa: BLE001 - sem histórico, segue só com a leitura atual
        print(f"[ROTINA] histórico da luz indisponível: {type(erro).__name__}: {erro}")
        return None


def ler_luz_da_casa() -> Optional[bool]:
    try:
        import casa_inteligente as casa
        if not casa.configurada():
            return None
        luzes = [d for d in casa.estado().get("dispositivos", []) if d.get("tipo") == "luz" and "erro" not in d]
        return any(bool(d.get("ligada")) for d in luzes) if luzes else None
    except Exception as erro:  # noqa: BLE001
        print(f"[ROTINA] não li a luz: {type(erro).__name__}")
        return None


# ── LoL pela API da Riot ─────────────────────────────────────────────

RIOT_ID_PADRAO = "hiucksam#lamna"
_FILAS = {420: "ranqueada solo", 440: "ranqueada flex", 400: "normal", 430: "normal", 450: "ARAM",
          490: "partida rápida", 1700: "Arena", 1900: "URF", 900: "URF"}


def _riot_chave() -> str:
    chave = os.getenv("RIOT_API_KEY", "").strip()
    if chave:
        return chave
    try:
        return (pasta() / "riot_key").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def guardar_riot_chave(chave: str) -> dict:
    chave = str(chave or "").strip()
    if not re.fullmatch(r"RGAPI-[A-Za-z0-9-]{20,80}", chave):
        raise RotinaErro("Isso não parece uma chave da Riot (começa com RGAPI-).")
    destino = pasta() / "riot_key"
    destino.write_text(chave, encoding="utf-8")
    os.chmod(destino, 0o600)
    with _lock:
        dados = _ler()
        dados["lol"].pop("erro", None)
        dados["lol"]["proxima"] = 0
        _gravar(dados)
    return {"ok": True, "mensagem": "Chave da Riot guardada na Oracle."}


def atualizar_lol(agora: Optional[datetime] = None, http=None, forcar: bool = False) -> dict:
    """Puxa as últimas partidas. Roda no vigia a cada ~20 min (ou logo depois de ele sair do LoL)."""
    agora = agora or datetime.now()
    ts = agora.timestamp()
    chave = _riot_chave()
    with _lock:
        dados = _ler()
        lol = dados["lol"]
        riot_id = lol.get("riot_id") or RIOT_ID_PADRAO
    if not chave:
        return {"ok": False, "mensagem": "Sem chave da Riot."}
    if not forcar and ts < lol.get("proxima", 0):
        return {"ok": True, "mensagem": "cedo"}
    http = http or requests_mod()
    base = "https://americas.api.riotgames.com"
    cab = {"X-Riot-Token": chave}
    nome, _, tag = riot_id.partition("#")
    try:
        puuid = lol.get("puuid") if lol.get("puuid_de") == riot_id else ""
        if not puuid:
            r = http.get(f"{base}/riot/account/v1/accounts/by-riot-id/{quote(nome)}/{quote(tag)}",
                         headers=cab, timeout=15)
            if r.status_code != 200:
                raise RotinaErro(f"Riot respondeu {r.status_code} ao procurar {riot_id}")
            puuid = r.json().get("puuid", "")
        r = http.get(f"{base}/lol/match/v5/matches/by-puuid/{puuid}/ids", params={"count": 10},
                     headers=cab, timeout=15)
        if r.status_code != 200:
            raise RotinaErro(f"Riot respondeu {r.status_code} na lista de partidas")
        ids = [i for i in r.json() if isinstance(i, str)]
        conhecidas = {p["id"] for p in lol.get("partidas", [])}
        novas = []
        for ident in [i for i in ids if i not in conhecidas][:6]:
            r = http.get(f"{base}/lol/match/v5/matches/{ident}", headers=cab, timeout=15)
            if r.status_code != 200:
                continue
            partida = _resumir_partida(ident, r.json(), puuid)
            if partida:
                novas.append(partida)
    except Exception as erro:  # noqa: BLE001 - Riot fora não para o vigia
        msg = str(erro) if isinstance(erro, RotinaErro) else f"Riot indisponível ({type(erro).__name__})"
        with _lock:
            dados = _ler()
            dados["lol"].update(erro=msg, proxima=ts + (3600 if "403" in msg or "401" in msg else 1200))
            _gravar(dados)
        return {"ok": False, "mensagem": msg}
    with _lock:
        dados = _ler()
        lol = dados["lol"]
        lol.update(riot_id=riot_id, puuid=puuid, puuid_de=riot_id, proxima=ts + 1200, ts=ts)
        lol.pop("erro", None)
        lol["partidas"] = sorted(lol.get("partidas", []) + novas, key=lambda p: p["fim"])[-60:]
        for p in novas:
            _marcar_atividade(dados, p["fim"], "lol")
        _gravar(dados)
    _cache["ts"] = 0
    return {"ok": True, "mensagem": f"{len(novas)} partida(s) nova(s)", "novas": novas}


def requests_mod():
    import requests
    return requests


def quote(texto: str) -> str:
    from urllib.parse import quote as q
    return q(texto, safe="")


def _resumir_partida(ident: str, dados: dict, puuid: str) -> Optional[dict]:
    info = (dados or {}).get("info") or {}
    eu = next((p for p in info.get("participants", []) if p.get("puuid") == puuid), None)
    if not eu:
        return None
    fim = (info.get("gameEndTimestamp") or (info.get("gameStartTimestamp", 0) + info.get("gameDuration", 0) * 1000)) / 1000
    return {"id": ident, "fim": fim, "duracao_min": round(info.get("gameDuration", 0) / 60),
            "campeao": eu.get("championName", "?"), "vitoria": bool(eu.get("win")),
            "kda": f"{eu.get('kills', 0)}/{eu.get('deaths', 0)}/{eu.get('assists', 0)}",
            "fila": _FILAS.get(info.get("queueId"), "outra fila"),
            "remake": bool(eu.get("gameEndedInEarlySurrender"))}


# ── Projetos pelo GitHub ─────────────────────────────────────────────

def atualizar_github(agora: Optional[datetime] = None, http=None) -> dict:
    """Em que repositórios ele mexeu (pushes recentes). A cada hora; só nome do repo e mensagem."""
    agora = agora or datetime.now()
    ts = agora.timestamp()
    with _lock:
        gh = _ler()["github"]
    if ts < gh.get("proxima", 0):
        return {"ok": True, "mensagem": "cedo"}
    http = http or requests_mod()
    try:
        import github_api
        cab = github_api._cabecalhos() if github_api.configurado() else {"Accept": "application/vnd.github+json"}
        login = gh.get("login") or ""
        if not login and github_api.configurado():
            r = http.get("https://api.github.com/user", headers=cab, timeout=15)
            login = r.json().get("login", "") if r.status_code == 200 else ""
        login = login or "vitor-sh"
        r = http.get(f"https://api.github.com/users/{login}/events", params={"per_page": 60},
                     headers=cab, timeout=15)
        if r.status_code != 200:
            raise RotinaErro(f"GitHub respondeu {r.status_code}")
        eventos = r.json() if isinstance(r.json(), list) else []
    except Exception as erro:  # noqa: BLE001
        with _lock:
            dados = _ler()
            dados["github"].update(proxima=ts + 3600, erro=str(erro)[:120])
            _gravar(dados)
        return {"ok": False, "mensagem": str(erro)}
    pushes = []
    for e in eventos:
        if e.get("type") != "PushEvent":
            continue
        try:
            quando = datetime.strptime(e["created_at"], "%Y-%m-%dT%H:%M:%SZ").timestamp() + _fuso_s()
        except (KeyError, ValueError):
            continue
        payload = e.get("payload") or {}
        commits = payload.get("commits") or []
        msg = (commits[-1].get("message", "") if commits else "").splitlines()[0][:90] if commits else ""
        pushes.append({"repo": (e.get("repo") or {}).get("name", "?"), "ts": quando,
                       "commits": int(payload.get("size") or len(commits) or 1), "msg": msg})
    with _lock:
        dados = _ler()
        dados["github"] = {"login": login, "proxima": ts + 3600, "ts": ts,
                           "pushes": sorted(pushes, key=lambda p: p["ts"])[-40:]}
        _gravar(dados)
    _cache["ts"] = 0
    return {"ok": True, "mensagem": f"{len(pushes)} push(es)"}


def _fuso_s() -> float:
    """GitHub manda UTC; o resto da rotina é hora local."""
    return -time.timezone if not time.localtime().tm_isdst else -time.altzone


# ── Linhas extras do resumo ──────────────────────────────────────────

def _hm(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def _linhas_extras_agora(dados: dict, agora: datetime) -> list[str]:
    ts = agora.timestamp()
    linhas = []
    cel = dados.get("celular") or {}
    if cel.get("ts") and ts - cel["ts"] <= 40 * 60:
        partes = []
        if cel.get("tela"):
            uso = cel.get("ultimo_uso")
            partes.append("tela ligada" + (f", usado {_ha(uso, ts)}" if uso else ""))
        elif cel.get("tela_off_desde"):
            partes.append(f"tela apagada desde {_hm(cel['tela_off_desde'])}")
        else:
            partes.append("tela apagada")
        if cel.get("midia"):
            partes.append("tocando vídeo/música" + (f" desde {_hm(cel['midia_desde'])}" if cel.get("midia_desde") else ""))
        if cel.get("carregando"):
            partes.append("carregando")
        if cel.get("bateria") is not None:
            partes.append(f"bateria {cel['bateria']}%")
        casa = em_casa(dados, ts)
        if casa is True:
            partes.append("no Wi-Fi de casa")
        elif casa is False:
            partes.append("fora do Wi-Fi de casa (deve estar na rua)")
        linhas.append("Celular agora: " + ", ".join(partes) + ".")
    luz = dados.get("luz") or {}
    if luz.get("ts") and ts - luz["ts"] <= 40 * 60 and luz.get("desde"):
        linhas.append(f"Luz do quarto: {'acesa' if luz.get('ligada') else 'apagada'} desde {_hm(luz['desde'])}.")
    return linhas


def _linhas_extras_historico(dados: dict, agora: datetime) -> list[str]:
    ts = agora.timestamp()
    linhas = []
    sono = dados.get("sono") or []
    if sono:
        r = sono[-1]
        if ts - r["acordou"] <= 36 * 3600:
            extra = []
            if r.get("carregador"):
                extra.append(f"pôs o celular pra carregar às {_hm(r['carregador'])}")
            if r.get("luz_apagou"):
                extra.append(f"apagou a luz às {_hm(r['luz_apagou'])}")
            linhas.append(f"Última noite (deduzido dos sinais): dormiu ~{_hm(r['dormiu'])} e acordou ~"
                          f"{_hm(r['acordou'])}, {r['horas']:.1f}h de sono"
                          + (f" ({'; '.join(extra)})" if extra else "") + ".")
    partidas = (dados.get("lol") or {}).get("partidas") or []
    recentes = [p for p in partidas if ts - p["fim"] <= 24 * 3600 and not p.get("remake")]
    if recentes:
        v = sum(1 for p in recentes if p["vitoria"])
        detalhes = ", ".join(f"{p['campeao']} {'V' if p['vitoria'] else 'D'} {p['kda']}" for p in recentes[-5:])
        seq = 0
        for p in reversed(recentes):
            if p["vitoria"] != recentes[-1]["vitoria"]:
                break
            seq += 1
        linhas.append(f"LoL nas últimas 24h: {len(recentes)} partida(s), {v}V {len(recentes) - v}D "
                      f"({detalhes}); última às {_hm(recentes[-1]['fim'])}"
                      + (f", {seq} {'vitórias' if recentes[-1]['vitoria'] else 'derrotas'} seguidas" if seq >= 2 else "")
                      + ".")
    elif partidas:
        campeoes = {}
        for p in partidas[-20:]:
            campeoes[p["campeao"]] = campeoes.get(p["campeao"], 0) + 1
        top = sorted(campeoes.items(), key=lambda kv: -kv[1])[:3]
        v = sum(1 for p in partidas[-20:] if p["vitoria"])
        linhas.append(f"LoL (últimas {len(partidas[-20:])} partidas): {v} vitórias; mais jogados "
                      + ", ".join(n for n, _ in top) + ".")
    pushes = [p for p in ((dados.get("github") or {}).get("pushes") or []) if ts - p["ts"] <= 3 * 86400]
    if pushes:
        por_repo = {}
        for p in pushes:
            r = por_repo.setdefault(p["repo"], {"commits": 0, "ultimo": 0, "msg": ""})
            r["commits"] += p["commits"]
            if p["ts"] >= r["ultimo"]:
                r["ultimo"], r["msg"] = p["ts"], p["msg"] or r["msg"]
        itens = sorted(por_repo.items(), key=lambda kv: -kv[1]["ultimo"])[:3]
        linhas.append("Projetos mexidos (GitHub, 3 dias): " + "; ".join(
            f"{nome} ({r['commits']} commit(s), último {_ha(r['ultimo'], ts)}"
            + (f": \"{r['msg']}\"" if r["msg"] else "") + ")" for nome, r in itens) + ".")
    humor = [h for h in dados.get("humor") or [] if ts - h["ts"] <= 3 * 86400]
    if humor:
        def _item(h):
            texto = f"{h['rotulo']} ({_quando(h['ts'], ts)})"
            return texto + (f", ele disse que já passou ({_quando(h['passou'], ts)})" if h.get("passou") else "")
        linhas.append("Como ele disse que tava (dia e hora reais; se já passou, não pergunte de novo): "
                      + "; ".join(_item(h) for h in humor[-4:]) + ".")
    diarios = dados.get("diarios") or []
    if diarios:
        d = diarios[-1]
        linhas.append(f"Meu diário de {d['dia']}: {d['texto']}")
    return linhas


# ── Bom dia e diário (rodam no vigia, na Oracle) ─────────────────────

def _fatos_do_dia(dados: dict, dia: str) -> str:
    inicio = datetime.strptime(dia, "%Y-%m-%d").replace(hour=4)
    fim = inicio + timedelta(days=1)
    a, b = inicio.timestamp(), fim.timestamp()
    linhas = [f"Dia: {DIAS[inicio.weekday()]} {inicio:%d/%m}."]
    sono = [r for r in dados.get("sono", []) if a <= r["acordou"] < b]
    if sono:
        linhas.append(f"Acordou ~{_hm(sono[-1]['acordou'])} depois de {sono[-1]['horas']:.1f}h de sono.")
    eventos = [e for e in dados.get("eventos", []) if a <= e.get("ts", 0) < b]
    estados = []
    for e in eventos:
        txt = _ESTADOS.get(e.get("estado"), "?") + (f" jogando {e['jogo']}" if e.get("jogo") else "") \
            + (" em call" if e.get("call") else "")
        estados.append(f"{_hm(e['ts'])} {txt}")
    if estados:
        linhas.append("Linha do tempo do PC: " + "; ".join(estados[-14:]) + ".")
    conversas = sum(v for k, v in dados.get("conversas", {}).items()
                    if k.startswith(f"{inicio.weekday()}-"))
    pedidos = [n for n, p in dados.get("pedidos", {}).items() if a <= p.get("ultimo", 0) < b]
    if pedidos:
        linhas.append("Assuntos que ele me pediu: " + ", ".join(pedidos) + ".")
    partidas = [p for p in (dados.get("lol") or {}).get("partidas", []) if a <= p["fim"] < b]
    if partidas:
        linhas.append("LoL: " + ", ".join(f"{p['campeao']} {'vitória' if p['vitoria'] else 'derrota'} {p['kda']}"
                                          for p in partidas) + ".")
    pushes = [p for p in (dados.get("github") or {}).get("pushes", []) if a <= p["ts"] < b]
    if pushes:
        linhas.append("Commits em: " + ", ".join(sorted({p["repo"] for p in pushes})) + ".")
    humor = [h["rotulo"] for h in dados.get("humor", []) if a <= h["ts"] < b]
    if humor:
        linhas.append("Disse que tava: " + ", ".join(humor) + ".")
    if len(linhas) == 1 and not conversas:
        return ""
    return "\n".join(linhas)


def escrever_diario(agora: Optional[datetime] = None, llm=None) -> Optional[dict]:
    """Depois das 4h, escreve o diário do dia que acabou. Uma vez por dia."""
    agora = agora or datetime.now()
    if agora.hour < 4:
        return None
    dia = (agora - timedelta(days=1)).strftime("%Y-%m-%d")
    with _lock:
        dados = _ler()
        if dados["marcos"].get("diario") == dia:
            return None
        fatos = _fatos_do_dia(dados, dia)
        dados["marcos"]["diario"] = dia
        _gravar(dados)
    if not fatos:
        return None
    prompt = ("Você é a Emily, IA e 'filha' do Vitor, tsundere e carinhosa. Escreva o seu diário sobre o dia "
              "dele em 2 a 4 frases curtas, em primeira pessoa, português coloquial, sem emoji, sem inventar "
              "nada além dos dados. Comente o que chamou atenção (sono, jogo, humor, projetos).\n\n" + fatos)
    try:
        texto = (llm or _llm())(prompt)
        texto = re.sub(r"\s+", " ", str(texto or "")).strip()[:500]
    except Exception as erro:  # noqa: BLE001
        print(f"[ROTINA] diário sem modelo: {type(erro).__name__}")
        texto = ""
    texto = texto or re.sub(r"\s+", " ", fatos.split("\n", 1)[-1])[:400]
    entrada = {"dia": dia, "texto": texto, "ts": agora.timestamp()}
    with _lock:
        dados = _ler()
        dados["diarios"] = (dados["diarios"] + [entrada])[-30:]
        _gravar(dados)
    _cache["ts"] = 0
    return entrada


def _llm():
    import modelo
    return lambda p: modelo.chamar_llm_simples(p, max_tokens=400)


def bom_dia_pendente(ctx: dict, agora: Optional[datetime] = None) -> Optional[str]:
    """Texto de dados pro bom dia, se ele acabou de acordar e ainda não ganhou um hoje."""
    agora = agora or datetime.now()
    ts = agora.timestamp()
    if not 5 <= agora.hour < 15:
        return None
    with _lock:
        dados = _ler()
    hoje = agora.strftime("%Y-%m-%d")
    if dados["marcos"].get("bomdia") == hoje:
        return None
    sono = dados.get("sono") or []
    acordou_hoje = sono and datetime.fromtimestamp(sono[-1]["acordou"]).strftime("%Y-%m-%d") == hoje \
        and ts - sono[-1]["acordou"] <= 3 * 3600
    if not acordou_hoje:
        return None
    if float((dados.get("ultimo_contato") or {}).get("ts") or 0) >= sono[-1]["acordou"]:
        return None  # já está falando comigo desde que acordou: bom dia por fora fica desconexo
    if not (ctx.get("presente") or celular_em_uso(agora)):
        return None
    r = sono[-1]
    partes = [f"Ele acabou de acordar (~{_hm(r['acordou'])}), dormiu ~{_hm(r['dormiu'])}, {r['horas']:.1f}h de sono."]
    if dados.get("diarios"):
        partes.append("Seu diário de ontem: " + dados["diarios"][-1]["texto"])
    humor = [h["rotulo"] for h in dados.get("humor", []) if ts - h["ts"] <= 24 * 3600]
    if humor:
        partes.append("Ontem ele disse que tava: " + ", ".join(humor) + ".")
    return "\n".join(partes)


def marcar_bom_dia(agora: Optional[datetime] = None) -> None:
    agora = agora or datetime.now()
    with _lock:
        dados = _ler()
        dados["marcos"]["bomdia"] = agora.strftime("%Y-%m-%d")
        _gravar(dados)


def no_ciclo(ctx: dict, agora: Optional[datetime] = None, *, http=None, llm=None, luz=None) -> None:
    """Tudo o que o vigia faz pela rotina a cada ciclo, depois de registrar o estado."""
    agora = agora or datetime.now()
    try:
        if luz is None:
            registrar_luz(ler_luz_da_casa(), agora, historico=ler_historico_luz(agora))
        else:
            registrar_luz(luz, agora)
    except Exception as erro:  # noqa: BLE001
        print(f"[ROTINA] luz: {erro}")
    try:
        with _lock:
            dados = _ler()
            inferir_sono(dados)
            _gravar(dados)
    except Exception as erro:  # noqa: BLE001
        print(f"[ROTINA] sono: {erro}")
    saiu_do_lol = False
    try:
        anterior = [e for e in _ler().get("eventos", [])[-3:-1]]
        saiu_do_lol = any("league" in str(e.get("jogo", "")).lower() for e in anterior) \
            and "league" not in str(ctx.get("jogando", "")).lower()
    except Exception:  # noqa: BLE001
        pass
    for nome, func in (("LoL", lambda: atualizar_lol(agora, http, forcar=saiu_do_lol)),
                       ("GitHub", lambda: atualizar_github(agora, http)),
                       ("diário", lambda: escrever_diario(agora, llm))):
        try:
            func()
        except Exception as erro:  # noqa: BLE001 - cada parte falha sozinha
            print(f"[ROTINA] {nome} falhou: {type(erro).__name__}: {erro}")
    _cache["ts"] = 0


# ── Ponte PC → Oracle ────────────────────────────────────────────────

def _pedir_oracle(args: dict, timeout=(3, 10)) -> dict:
    import requests
    from cloud_runtime_client import CONFIG
    cfg = json.loads(CONFIG.read_text())
    resp = requests.post(cfg["url"].rstrip("/") + "/admin/casa",
                         headers={"Authorization": "Bearer " + cfg["key"]},
                         json={"operation": "rotina", "args": args}, timeout=timeout)
    dados = resp.json()
    return dados if isinstance(dados, dict) else {}


def anotar_conversa(canal: str, texto_usuario: str = "") -> None:
    """Chamado em todo registro de conversa. Na Oracle grava; no PC manda em segundo plano."""
    if os.getenv("PYTEST_CURRENT_TEST") and not os.getenv("EMILY_ROTINA_DIR"):
        return
    categorias = categorizar(texto_usuario)
    humores = humor_de(texto_usuario)
    passou = humor_passou(texto_usuario)
    tarde = fica_tarde(texto_usuario)
    if na_oracle():
        try:
            registrar_conversa(canal, texto_usuario)
        except Exception as erro:  # noqa: BLE001
            print(f"[ROTINA] não anotei a conversa: {erro}")
        return

    def enviar():
        try:
            from cloud_runtime_client import hospedado_na_oracle
            if hospedado_na_oracle():
                _pedir_oracle({"acao": "conversa", "canal": canal, "categorias": categorias,
                               "humor": humores, "humor_passou": passou, "fica_tarde": tarde})
                _cache["ts"] = 0.0  # o próximo resumo já vem com o humor novo
                _sincronizar_riot_chave()
        except Exception as erro:  # noqa: BLE001 - Oracle fora não atrapalha a conversa
            print(f"[ROTINA] Oracle não recebeu a conversa: {type(erro).__name__}")
    threading.Thread(target=enviar, name="rotina-conversa", daemon=True).start()


_riot_enviada = {"mtime": 0.0}


def _sincronizar_riot_chave() -> None:
    """O Vitor cola a chave em ~/.emily_riot_key no PC; ela vai pra Oracle uma vez a cada mudança."""
    arq = Path.home() / ".emily_riot_key"
    try:
        mtime = arq.stat().st_mtime
    except OSError:
        return
    if mtime == _riot_enviada["mtime"]:
        return
    chave = arq.read_text(encoding="utf-8").strip()
    r = _pedir_oracle({"acao": "riot_chave", "valor": chave})
    if r.get("ok"):
        _riot_enviada["mtime"] = mtime
        print("[ROTINA] chave da Riot enviada pra Oracle")
    else:
        print(f"[ROTINA] Oracle recusou a chave da Riot: {r.get('mensagem')}")


def atender(args: dict) -> dict:
    """Operação 'rotina' na Oracle (vinda do PC ou da ferramenta)."""
    acao = str(args.get("acao") or "resumo")
    if acao == "resumo":
        return {"ok": True, "resumo": resumo(), "mensagem": resumo() or
                "Ainda não tenho dado bastante da sua rotina."}
    if acao == "conversa":
        # O PC já mandou só as categorias; o texto nunca sai de lá.
        registrar_conversa_rotulada(str(args.get("canal") or "web"),
                                    [str(c) for c in (args.get("categorias") or [])],
                                    [str(h) for h in (args.get("humor") or [])],
                                    passou=[str(h) for h in (args.get("humor_passou") or [])],
                                    tarde=args.get("fica_tarde") is True)
        return {"ok": True, "mensagem": "ok"}
    if acao == "celular":
        sinal = args.get("sinal") if isinstance(args.get("sinal"), dict) else args
        return registrar_celular(sinal)
    if acao == "riot_chave":
        return guardar_riot_chave(str(args.get("valor") or ""))
    if acao == "riot_id":
        riot_id = str(args.get("valor") or "").strip()
        if not re.fullmatch(r"[^#]{3,16}#[A-Za-z0-9]{2,5}", riot_id):
            raise RotinaErro("Riot ID inválido. Use Nome#TAG.")
        with _lock:
            dados = _ler()
            dados["lol"].update(riot_id=riot_id, proxima=0)
            _gravar(dados)
        return {"ok": True, "mensagem": f"Riot ID agora é {riot_id}."}
    if acao == "lol_agora":
        return atualizar_lol(forcar=True)
    if acao == "corrigir":
        return corrigir(str(args.get("chave") or ""), str(args.get("valor") or ""))
    if acao == "esquecer_nota":
        return esquecer_nota(str(args.get("valor") or ""))
    raise RotinaErro("Ação de rotina desconhecida.")


# Uma palavra que cai em cada categoria, pra reaproveitar categorizar() na Oracle.
_PISTA = {"programação": "código", "música": "música", "casa (luz/tomada)": "luz",
          "jogos": "jogo", "pesquisa/notícias": "notícia", "navegador/downloads": "site",
          "arquivos/PC": "pasta", "Discord": "discord"}
