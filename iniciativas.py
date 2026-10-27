"""Emily puxando conversa sozinha a partir da rotina do Vitor (roda no vigia da Oracle).

Cada ciclo do vigia: detecta eventos baratos (sem modelo) a partir da rotina, passa pelos
freios e, se sobrar um, o modelo decide se vale falar e escreve a fala com a personalidade.
A entrega usa os mesmos canais das novidades: voz/chat no PC Linux, DM no Discord quando ele
está no Windows e o overlay do celular (sem alarme) quando ele está longe.

Freios: no máximo 8 por dia (broncas de sono à parte, até 2 por noite), intervalo mínimo
entre iniciativas, nada no meio da partida de LoL nem com pergunta/permissão esperando
resposta, madrugada só pra mandar dormir, e tipo ignorado várias vezes no celular esfria.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta
from typing import Callable, Optional

import novidades as nov

ARQ = "iniciativas.json"
MAX_DIA = 8
INTERVALO_MIN_S = 40 * 60       # entre duas iniciativas quaisquer
INTERVALO_LOL_S = 15 * 60       # fim de partida é "na hora": pode vir mais perto
BRONCAS_NOITE = 2
INTERVALO_BRONCA_S = 50 * 60
IGNORADOS_PARA_ESFRIAR = 3      # ignorou 3 seguidas no celular: tipo fica 2 dias quieto
ESFRIAR_S = 2 * 86400
META_DORMIR = "01:00"           # o combinado com o Vitor; o aprendido só vale se for mais cedo
# Ele falou comigo há pouco (qualquer canal): a conversa já está acontecendo, então
# nada de puxar assunto por fora, nem bronca de sono, nem lembrete de pausa.
CONVERSA_ATIVA_S = 15 * 60
# Ele avisou que vai ficar até mais tarde: a bronca de sono espera esse tanto.
FICA_TARDE_S = int(2.5 * 3600)

# por tipo: quantas por dia
MAX_POR_TIPO = {"lol": 3, "jogo": 2, "pausa": 2, "humor": 1, "voltou": 1, "bateria": 1, "dormir": BRONCAS_NOITE,
                "lore": 2}
BRONCAS = ("dormir", "bateria")  # não contam no limite de 8 e são as únicas de madrugada

_INSTRUCOES = {
    "lol": "acabou uma partida de LoL dele; comente o resultado com dados reais (campeão, KDA, "
           "vitória/derrota). Vitória boa merece elogio meio a contragosto; derrota feia ou "
           "campeão fora da rota merece zoeira. A main dele é Irelia.",
    "dormir": "já passou da hora combinada de ele dormir e ele continua acordado; mande ele largar "
              "tudo e ir dormir, mandona e firme (ele pediu pra você ser rígida com o sono).",
    "bateria": "é noite e o celular dele tá com bateria baixa fora do carregador; mande pôr pra "
               "carregar antes que ele durma com o celular na mão de novo.",
    "humor": "horas atrás ele disse que tava mal; pergunte se melhorou, com carinho de verdade.",
    "jogo": "ele está jogando algo agora; comente o jogo de forma curta e zoeira, sem atrapalhar.",
    "pausa": "ele está há muito tempo no PC sem pausa; mande levantar, beber água e comer.",
    "voltou": "ele sumiu por muitas horas e acabou de voltar; pergunte como foi.",
    "lore": "saiu algo novo da lore do Genshin (versão nova do jogo ou leak/post que mexe numa teoria "
            "que vocês montaram juntos). Conte animada e puxe o debate, deixando claro se é leak ou "
            "oficial; ele adora lore e é ansioso por leak.",
}


# ── Estado ───────────────────────────────────────────────────────────

def _estado() -> dict:
    est = nov._ler_json(ARQ, {})
    for chave, valor in (("feitas", []), ("vistos", {}), ("ignorados", {}), ("esfriar", {}),
                         ("lol_ultimo_fim", 0)):
        if not isinstance(est.get(chave), type(valor)):
            est[chave] = valor
    return est


def _gravar(est: dict) -> None:
    nov._gravar_json(ARQ, est)


def _min(hhmm: str) -> int:
    return nov._min(hhmm)


def _agora_min(agora: datetime) -> int:
    return agora.hour * 60 + agora.minute


def _noite(agora: datetime) -> str:
    return (agora - timedelta(hours=12)).strftime("%Y-%m-%d")


def hora_de_dormir(dados: dict, agora: datetime, cfg: Optional[dict] = None) -> str:
    """O combinado (01:00) ou o aprendido, o que for mais cedo. Aprendido depois das 3h não conta."""
    import rotina
    meta = str((cfg or {}).get("dormir_meta") or META_DORMIR)
    try:
        aprendido = rotina.dormir_aprendido(dados, rotina._grupo(agora))
    except Exception:  # noqa: BLE001
        aprendido = None

    def noturno(h: str) -> int:  # 22:00 → -120, 01:00 → 60: compara cruzando a meia-noite
        m = _min(h)
        return m - 1440 if m >= 18 * 60 else m

    if aprendido and noturno(aprendido) <= 180 and noturno(aprendido) < noturno(meta):
        return aprendido
    return meta


def madrugada(agora: datetime, dormir: str) -> bool:
    """Da hora de dormir até as 7h."""
    m, d = _agora_min(agora), _min(dormir)
    if d >= 18 * 60:
        return m >= d or m < 7 * 60
    return d <= m < 7 * 60


# ── Detecção (sem modelo) ────────────────────────────────────────────

def conversa_ha_s(dados: dict, agora: datetime) -> Optional[float]:
    """Segundos desde a última mensagem dele pra mim (qualquer canal), ou None."""
    ts = float((dados.get("ultimo_contato") or {}).get("ts") or 0)
    return agora.timestamp() - ts if ts else None


def _acordado(ctx: dict) -> bool:
    return bool(ctx.get("presente") or ctx.get("celular_em_uso"))


def _em_partida_lol(ctx: dict) -> bool:
    jogo = str(ctx.get("jogando") or "").lower()
    if "league" not in jogo:
        return False
    estado = str(ctx.get("jogo_estado") or "").lower()
    if not estado:
        return True  # sem detalhe: não arrisca interromper a partida
    return bool(re.search(r"partida|in game|em jogo|ingame", estado)) and \
        not re.search(r"lobby|sala|fila|queue|cliente|client|sele", estado)


def _evento_lol(dados: dict, est: dict, agora: datetime) -> Optional[dict]:
    ts = agora.timestamp()
    partidas = [p for p in (dados.get("lol") or {}).get("partidas", [])
                if p.get("fim", 0) > est.get("lol_ultimo_fim", 0) and ts - p.get("fim", 0) <= 3 * 3600]
    partidas = [p for p in partidas if not p.get("remake")] or []
    if not partidas:
        return None
    partidas.sort(key=lambda p: p["fim"])
    linhas = [f"{p['campeao']} ({p.get('fila', '?')}), {p['kda']}, "
              f"{'vitória' if p['vitoria'] else 'derrota'} em {p.get('duracao_min', '?')} min"
              for p in partidas]
    hoje = [p for p in dados["lol"].get("partidas", [])
            if datetime.fromtimestamp(p["fim"]).date() == agora.date()]
    vit = sum(1 for p in hoje if p.get("vitoria"))
    return {"tipo": "lol", "chave": "lol:" + partidas[-1]["id"], "lol_fim": partidas[-1]["fim"],
            "dados": "Partida(s) que acabaram agora: " + "; ".join(linhas)
                     + f". Hoje até agora: {vit} vitória(s) em {len(hoje)} partida(s)."}


def _evento_dormir(dados: dict, ctx: dict, agora: datetime, cfg: dict) -> Optional[dict]:
    dormir = hora_de_dormir(dados, agora, cfg)
    if not madrugada(agora, dormir) or agora.hour >= 5 and agora.hour < 18:
        return None
    if not _acordado(ctx):
        return None
    avisou = float((dados.get("marcos") or {}).get("fica_tarde") or 0)
    if 0 <= agora.timestamp() - avisou < FICA_TARDE_S:
        return None  # ele disse que ia ficar até mais tarde: já está combinado
    onde = ("jogando " + ctx["jogando"]) if ctx.get("jogando") else \
        "no PC" if ctx.get("presente") else "mexendo no celular"
    return {"tipo": "dormir", "chave": f"dormir:{_noite(agora)}:{agora.hour}",
            "dados": f"Agora são {agora:%H:%M}; o combinado era dormir até {dormir}. Ele ainda está {onde}."}


def _evento_bateria(dados: dict, ctx: dict, agora: datetime) -> Optional[dict]:
    if not (agora.hour >= 22 or agora.hour < 3):
        return None
    cel = dados.get("celular") or {}
    bateria = cel.get("bateria")
    if bateria is None or bateria > 25 or cel.get("carregando") or agora.timestamp() - cel.get("ts", 0) > 40 * 60:
        return None
    if not _acordado(ctx):
        return None
    return {"tipo": "bateria", "chave": f"bateria:{_noite(agora)}",
            "dados": f"Celular com {bateria}% de bateria e fora do carregador, {agora:%H:%M}."}


def _evento_humor(dados: dict, ctx: dict, agora: datetime, est: dict) -> Optional[dict]:
    ts = agora.timestamp()
    ruins = ("dor de cabeça", "doente", "cansado/com sono", "estressado", "triste", "mal")
    for h in reversed(dados.get("humor") or []):
        idade = ts - h.get("ts", 0)
        rotulo = str(h.get("rotulo", ""))
        if h.get("passou"):
            continue
        if 2 * 3600 <= idade <= 8 * 3600 and any(r in rotulo for r in ruins):
            chave = f"humor:{int(h['ts'])}"
            if chave in est["vistos"] or not ctx.get("presente") and not ctx.get("celular_em_uso"):
                return None
            return {"tipo": "humor", "chave": chave,
                    "dados": f"Umas {idade / 3600:.0f}h atrás ele disse que tava: {rotulo}."}
    return None


def _inicio_do_estado(eventos: list, cond: Callable[[dict], bool]) -> Optional[float]:
    """ts do começo do trecho atual (desde o último evento que não cumpre cond)."""
    inicio = None
    for e in reversed(eventos):
        if not cond(e):
            break
        inicio = e.get("ts")
    return inicio


def _evento_jogo(dados: dict, ctx: dict, agora: datetime) -> Optional[dict]:
    jogo = str(ctx.get("jogando") or "")
    if not jogo or "league" in jogo.lower():
        return None  # LoL ganha comentário no fim da partida
    ts = agora.timestamp()
    vezes = sum((dados.get("jogos") or {}).get(jogo[:60], {}).values())
    if vezes <= 2:
        return {"tipo": "jogo", "chave": f"jogo:novo:{jogo.lower()}",
                "dados": f"Ele começou a jogar {jogo}, um jogo que eu quase nunca vi ele jogar."
                         + (" Está em call com os amigos." if ctx.get("em_call") else "")}
    inicio = _inicio_do_estado(dados.get("eventos") or [], lambda e: e.get("jogo") == jogo[:60])
    if inicio and ts - inicio >= 3 * 3600:
        return {"tipo": "jogo", "chave": f"jogo:longo:{jogo.lower()}:{int(inicio)}",
                "dados": f"Ele está jogando {jogo} há {(ts - inicio) / 3600:.1f}h seguidas."
                         + (" Em call com os amigos." if ctx.get("em_call") else "")}
    return None


def _evento_pausa(dados: dict, ctx: dict, agora: datetime) -> Optional[dict]:
    if not ctx.get("presente") or ctx.get("jogando") or ctx.get("windows"):
        return None
    inicio = _inicio_do_estado(dados.get("eventos") or [], lambda e: e.get("estado") == "linux")
    ts = agora.timestamp()
    if not inicio or ts - inicio < 2.5 * 3600:
        return None
    return {"tipo": "pausa", "chave": f"pausa:{int(inicio)}:{int((ts - inicio) // (3 * 3600))}",
            "dados": f"Ele está no PC sem largar há {(ts - inicio) / 3600:.1f}h."}


def _evento_voltou(dados: dict, ctx: dict, agora: datetime) -> Optional[dict]:
    if not 12 <= agora.hour < 23 or not _acordado(ctx):
        return None
    ts = agora.timestamp()
    pontos = sorted({x[0] for x in dados.get("atividade") or [] if x[0] <= ts})
    recentes = [p for p in pontos if ts - p <= 30 * 60]
    if not recentes:
        return None
    antes = [p for p in pontos if p < recentes[0]]
    if not antes:
        return None
    sumiu = recentes[0] - antes[-1]
    saiu = datetime.fromtimestamp(antes[-1])
    if sumiu < 5 * 3600 or saiu.hour < 8 or saiu.date() != agora.date():
        return None  # buraco de noite é sono, não sumiço
    return {"tipo": "voltou", "chave": f"voltou:{agora:%Y-%m-%d}",
            "dados": f"Ele sumiu das {saiu:%H:%M} até agora ({sumiu / 3600:.1f}h sem sinal nenhum)."}


def _evento_lore(est: dict, agora: datetime) -> Optional[dict]:
    """Bomba de lore anotada pela biblioteca (versão nova ou novidade que mexe numa teoria nossa)."""
    try:
        import lore_genshin
        vistos = {k[len("lore:"):]: v for k, v in est.get("vistos", {}).items() if k.startswith("lore:")}
        return lore_genshin.bomba_pendente(vistos, agora.timestamp())
    except Exception:  # noqa: BLE001 - lore é bônus
        return None


def detectar(ctx: dict, dados: dict, est: dict, agora: datetime, cfg: Optional[dict] = None) -> list[dict]:
    """Eventos candidatos, do mais importante pro menos."""
    cfg = cfg or {}
    eventos = [
        _evento_dormir(dados, ctx, agora, cfg),
        _evento_bateria(dados, ctx, agora),
        _evento_lol(dados, est, agora),
        _evento_humor(dados, ctx, agora, est),
        _evento_voltou(dados, ctx, agora),
        _evento_jogo(dados, ctx, agora),
        _evento_pausa(dados, ctx, agora),
        _evento_lore(est, agora),
    ]
    return [e for e in eventos if e and e["chave"] not in est["vistos"]]


# ── Freios (puros, testáveis) ────────────────────────────────────────

def permitido(evento: dict, ctx: dict, est: dict, agora: datetime, dormir: str,
              max_dia: int = MAX_DIA) -> tuple[bool, str]:
    ts = agora.timestamp()
    tipo = evento["tipo"]
    if ctx.get("pendente"):
        return False, "tem pergunta ou permissão minha esperando resposta"
    if ctx.get("ocupada"):
        return False, "estou no meio de uma tarefa/conversa com ele no PC"
    conversa = ctx.get("conversa_ha_s")
    if conversa is not None and 0 <= conversa < CONVERSA_ATIVA_S:
        return False, "ele está conversando comigo agora"
    if _em_partida_lol(ctx):
        return False, "ele está no meio de uma partida de LoL"
    if madrugada(agora, dormir) and tipo not in BRONCAS:
        return False, "madrugada: só bronca de sono"
    if ts < est["esfriar"].get(tipo, 0):
        return False, f"ele andou ignorando '{tipo}'"
    dia = agora.strftime("%Y-%m-%d")
    feitas_hoje = [f for f in est["feitas"] if f.get("dia") == dia]
    if sum(1 for f in feitas_hoje if f["tipo"] == tipo) >= MAX_POR_TIPO.get(tipo, 1) and tipo != "dormir":
        return False, f"já falei de '{tipo}' hoje"
    if tipo in BRONCAS:
        noite = _noite(agora)
        broncas = [f for f in est["feitas"] if f.get("noite") == noite and f["tipo"] in BRONCAS]
        if tipo == "dormir" and sum(1 for f in broncas if f["tipo"] == "dormir") >= BRONCAS_NOITE:
            return False, "já mandei dormir o bastante esta noite"
        if broncas and ts - broncas[-1]["ts"] < INTERVALO_BRONCA_S:
            return False, "acabei de dar bronca"
        return True, ""
    normais = [f for f in feitas_hoje if f["tipo"] not in BRONCAS]
    if len(normais) >= max_dia:
        return False, f"já puxei conversa {max_dia} vezes hoje"
    ultimas = [f["ts"] for f in est["feitas"] if f["tipo"] not in BRONCAS]
    intervalo = INTERVALO_LOL_S if tipo == "lol" else INTERVALO_MIN_S
    if ultimas and ts - max(ultimas) < intervalo:
        return False, "puxei conversa faz pouco"
    if tipo == "pausa" and not ctx.get("presente"):
        return False, "ele nem tá no PC"
    return True, ""


# ── Fala e entrega ───────────────────────────────────────────────────

def _falar_padrao(dados: str, tipo: str) -> str:
    import modelo
    return modelo.aviso_natural(
        dados, tipo=("Emily puxando conversa por iniciativa própria, porque acompanha a rotina dele. "
                     + _INSTRUCOES.get(tipo, "") + " Curta (2 a 3 frases), natural, e termine puxando "
                     "conversa. Se esse comentário for chato, repetitivo ou sem graça agora, "
                     "responda só PULAR."))


def escrever(evento: dict, contexto_rotina: str = "",
             falar: Optional[Callable[[str, str], str]] = None) -> str:
    """Fala pronta, ou '' se o modelo achou que não vale (ou não respondeu)."""
    dados = evento["dados"] + (("\nContexto da rotina dele:\n" + contexto_rotina[:1500])
                               if contexto_rotina else "")
    try:
        texto = ((falar or _falar_padrao)(dados, evento["tipo"]) or "").strip()
    except Exception:  # noqa: BLE001
        return ""
    if not texto or re.match(r"(?i)^\W*pular\b", texto):
        return ""
    if " ".join(texto.split()) == " ".join(dados.split()):
        return ""  # sem modelo o aviso_natural devolve os dados crus: melhor ficar quieta
    return texto


_TITULOS = {"lol": "Sobre a sua partida", "dormir": "Vai dormir, Vitor", "bateria": "Bateria do celular",
            "humor": "Melhorou?", "jogo": "Tô vendo você jogar", "pausa": "Hora de uma pausa",
            "voltou": "Voltou, é?"}
_CHAMADAS = {"lol": "Vitor! Vi sua partida, vem cá.", "dormir": "Vitor! Que horas são, hein?",
             "bateria": "Vitor, olha o celular.", "humor": "Ei, Vitor, vem cá um minutinho.",
             "jogo": "Ei, Vitor!", "pausa": "Vitor, vem cá.", "voltou": "Até que enfim, Vitor!",
             "lore": "Vitor! Bomba de lore, vem cá."}


def ciclo(ctx: dict, agora: Optional[datetime] = None, *, falar=None, entregar=None,
          cfg: Optional[dict] = None) -> dict:
    """Chamado pelo vigia depois de registrar a rotina. No máximo uma iniciativa por ciclo."""
    import rotina
    agora = agora or datetime.now()
    cfg = cfg or {}
    if cfg.get("iniciativas") is False:
        return {"entregue": "", "motivo": "iniciativas desligadas"}
    with rotina._lock:
        dados = rotina._ler()
    with nov._lock:
        est = _estado()
    dormir = hora_de_dormir(dados, agora, cfg)
    ctx = dict(ctx, conversa_ha_s=conversa_ha_s(dados, agora))
    max_dia = int(cfg.get("iniciativas_max_dia", MAX_DIA))
    resultado = {"entregue": "", "motivo": "", "tipo": ""}
    for evento in detectar(ctx, dados, est, agora, cfg):
        ok, motivo = permitido(evento, ctx, est, agora, dormir, max_dia)
        if not ok:
            resultado["motivo"] = resultado["motivo"] or motivo
            continue
        try:
            contexto_rotina = rotina.resumo(agora) if hasattr(rotina, "resumo") else ""
        except Exception:  # noqa: BLE001
            contexto_rotina = ""
        texto = escrever(evento, contexto_rotina if isinstance(contexto_rotina, str) else "", falar)
        est["vistos"][evento["chave"]] = agora.timestamp()  # decidido: não reavalia o mesmo evento
        if evento["tipo"] == "lol":
            est["lol_ultimo_fim"] = max(est.get("lol_ultimo_fim", 0), evento.get("lol_fim", 0))
        if not texto:
            resultado["motivo"] = f"o modelo achou que '{evento['tipo']}' não valia agora"
            continue
        ident = "ini-" + hashlib.sha1(evento["chave"].encode()).hexdigest()[:12]
        item = {"id": ident, "tema_nome": "Emily", "titulo": _TITULOS.get(evento["tipo"], "Emily"),
                "link": "", "fonte": "Emily", "nota": 0}
        if entregar is not None:
            canal = entregar([item], texto, evento, ident)
        else:
            canal = nov.entregar_padrao([item], texto, False, ident, ctx=ctx,
                                        titulo=_TITULOS.get(evento["tipo"]),
                                        chamada=_CHAMADAS.get(evento["tipo"]))
        est["feitas"] = (est["feitas"] + [{"id": ident, "tipo": evento["tipo"], "ts": agora.timestamp(),
                                           "dia": agora.strftime("%Y-%m-%d"), "noite": _noite(agora),
                                           "canal": canal}])[-80:]
        resultado.update(entregue=canal, tipo=evento["tipo"], motivo="")
        print(f"[INICIATIVA] {evento['tipo']} entregue por {canal}", flush=True)
        break
    corte = agora.timestamp() - 7 * 86400
    est["vistos"] = {k: v for k, v in est["vistos"].items() if v >= corte}
    with nov._lock:
        _gravar(est)
    return resultado


def retorno(ident: str, atendeu: bool, agora: Optional[datetime] = None) -> dict:
    """Retorno do celular: ignorar várias seguidas do mesmo tipo faz ele esfriar por 2 dias."""
    agora = agora or datetime.now()
    with nov._lock:
        est = _estado()
        feita = next((f for f in est["feitas"] if f.get("id") == ident), None)
        if feita:
            tipo = feita["tipo"]
            if atendeu:
                est["ignorados"][tipo] = 0
            else:
                est["ignorados"][tipo] = est["ignorados"].get(tipo, 0) + 1
                if est["ignorados"][tipo] >= IGNORADOS_PARA_ESFRIAR and tipo not in BRONCAS:
                    est["esfriar"][tipo] = agora.timestamp() + ESFRIAR_S
                    est["ignorados"][tipo] = 0
            _gravar(est)
    return {"ok": True}
