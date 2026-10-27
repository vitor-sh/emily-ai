"""novidades.py — a Emily procura novidades dos temas do Vitor e conta por iniciativa própria.

Roda na Oracle, que fica sempre ligada. A cada ciclo (padrão 30 min):

1. Coleta: Google Notícias (pt e en) e feeds RSS/Atom de cada tema ativo.
2. Filtro: tira o que já viu, e o modelo dá nota de 0 a 10 e marca o que é urgente.
   Nota alta vira chamado; nota média espera o resumo do dia; o resto é descartado.
3. Contexto do Vitor: hora local, se ele está no PC (teclado/mouse/mídia), se está
   jogando (Steam no PC ou presença do Discord), horário de silêncio, janelas de
   ocupado que ele configurou e o horário em que costuma acordar (aprendido pelas
   amostras de atividade de cada hora da semana).
4. Entrega: no PC em uso vira notificação + mensagem no chat; longe do PC vira um
   chamado de novidade no celular (overlay com "Tô aqui", sem alarme, depois conversa
   normal). Tarde da noite e longe do PC, espera até a manhã.

Limite de chamadas por dia e intervalo mínimo entre elas; o que é urgente fura os
dois (mas não acorda ninguém de madrugada). O que não coube vai pro resumo.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import tempfile
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote_plus

import requests

ARQ_CONFIG = "config.json"
ARQ_ESTADO = "estado.json"
# Ler fonte é só pedido HTTP: o modelo só entra quando aparece item novo.
INTERVALO_S = float(os.getenv("EMILY_NOVIDADES_INTERVALO_S", "900"))
IDADE_MAX_S = 3 * 86400          # notícia mais velha que isso nem entra
ESPERA_MAX_S = 36 * 3600         # chamado que esperou demais vira resumo
CONVERSA_ATIVA_S = 15 * 60       # ele falou comigo há pouco: novidade espera a conversa acalmar
MAX_POR_CHAMADA = 3
UA = "Mozilla/5.0 (X11; Linux x86_64) EmilyNovidades/1.0"

_lock = threading.RLock()
_iniciado = False

TEMA_GENSHIN = {
    "id": "genshin",
    "nome": "Genshin Impact",
    "descricao": ("datas e anúncio de versão nova, live especial, personagens novos e banners, "
                  "eventos grandes, códigos de cristal e leaks confiáveis"),
    "consultas": ["Genshin Impact", "Genshin Impact nova versão", "Genshin Impact novo personagem",
                  "Genshin Impact leak"],
    # "hot" pega o leak enquanto ele sobe; o "top do dia" só via horas depois.
    "feeds": ["https://www.reddit.com/r/Genshin_Impact_Leaks/hot/.rss?limit=50"],
    # Canal oficial: vídeos longos (sem Shorts) + posts da comunidade (texto e imagem).
    "youtube": ["UCiS882YPwZt1NfaM0gR0D9Q"],
    "ativo": True,
}

TEMA_IA_MODELOS = {
    "id": "ia_modelos",
    "nome": "Modelos de IA (OpenAI e Anthropic)",
    "descricao": ("lançamento ou anúncio oficial de modelo novo da OpenAI (GPT, o-series, Codex) "
                  "ou da Anthropic (Claude Opus, Sonnet, Haiku). Estudo de caso, parceria, "
                  "política e evento da empresa não interessam"),
    "consultas": ["OpenAI new model", "Anthropic Claude new model", "OpenAI lança modelo",
                  "Anthropic lança Claude"],
    # Blog oficial da OpenAI tem RSS; o da Anthropic não, então a página é lida direto.
    "feeds": ["https://openai.com/news/rss.xml"],
    "paginas": ["anthropic"],
    # Os blogs oficiais publicam muito estudo de caso: só passa título com cara de modelo.
    "filtro_oficial": (r"\b(introduc\w*|launch\w*|announc\w*|releas\w*|meet|available|preview)\b|"
                       r"\bgpt[-\s]?\d|\bo\d\b|\bclaude\b|\bopus\b|\bsonnet\b|\bhaiku\b|\bmodel"),
    "ativo": True,
}

# Temas padrão que entram sozinhos numa config antiga (uma vez só: se o Vitor tirar, não volta).
_TEMAS_NOVOS = [TEMA_IA_MODELOS]

URL_ANTHROPIC_NEWS = "https://www.anthropic.com/news"

# Configs antigas guardadas na Oracle ainda apontam pro feed velho.
_FEEDS_TROCADOS = {
    "https://www.reddit.com/r/Genshin_Impact_Leaks/top/.rss?t=day":
        "https://www.reddit.com/r/Genshin_Impact_Leaks/hot/.rss?limit=50",
}

# Post fixo de discussão do sub: nunca é novidade.
_RUIDO_REDDIT = re.compile(r"megathread|general question|discussion thread|weekly .*thread|"
                           r"daily .*thread|\bmeta\b|rule (change|reminder)|subreddit", re.I)

PADRAO = {
    "temas": [TEMA_GENSHIN, TEMA_IA_MODELOS],
    "temas_padrao_vistos": [TEMA_IA_MODELOS["id"]],
    "max_por_dia": 3,
    "intervalo_min": 60,
    "silencio": {"inicio": "23:30", "fim": "08:00"},
    "acordar": "09:30",
    "resumo_hora": "21:00",
    "ocupado": [],      # [{"dias": [0..6], "inicio": "08:00", "fim": "12:00", "motivo": "aula"}]
    "nota_chamar": 8,
    "nota_resumo": 5,
}

DIAS = {"seg": 0, "ter": 1, "qua": 2, "qui": 3, "sex": 4, "sab": 5, "dom": 6}


class NovidadesErro(Exception):
    pass


# ── Arquivos ─────────────────────────────────────────────────────────

def pasta() -> Path:
    configurada = os.getenv("EMILY_NOVIDADES_DIR", "").strip()
    if configurada:
        p = Path(configurada).expanduser()
    else:
        import casa_inteligente as casa
        p = casa.pasta().parent / "novidades"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _ler_json(nome: str, padrao: dict) -> dict:
    try:
        dados = json.loads((pasta() / nome).read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else json.loads(json.dumps(padrao))
    except (OSError, ValueError):
        return json.loads(json.dumps(padrao))


def _gravar_json(nome: str, dados: dict) -> None:
    destino = pasta() / nome
    fd, temp = tempfile.mkstemp(dir=str(destino.parent), prefix=".nov-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False)
        os.chmod(temp, 0o600)
        os.replace(temp, destino)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def carregar_config() -> dict:
    with _lock:
        cfg = _ler_json(ARQ_CONFIG, PADRAO)
        antiga = "temas_padrao_vistos" not in cfg
        for chave, valor in PADRAO.items():
            cfg.setdefault(chave, json.loads(json.dumps(valor)))
        if antiga:
            cfg["temas_padrao_vistos"] = []
        ids = {t.get("id") for t in cfg.get("temas", []) if isinstance(t, dict)}
        for novo in _TEMAS_NOVOS:
            if novo["id"] not in cfg["temas_padrao_vistos"]:
                cfg["temas_padrao_vistos"].append(novo["id"])
                if novo["id"] not in ids and len(cfg["temas"]) < 15:
                    cfg["temas"].append(json.loads(json.dumps(novo)))
        for tema in cfg.get("temas", []):
            if isinstance(tema, dict):
                tema["feeds"] = [_FEEDS_TROCADOS.get(f, f) for f in tema.get("feeds", [])]
                if tema.get("id") == TEMA_GENSHIN["id"] and "youtube" not in tema:
                    tema["youtube"] = list(TEMA_GENSHIN["youtube"])
        return cfg


def salvar_config(cfg: dict) -> None:
    with _lock:
        _gravar_json(ARQ_CONFIG, cfg)


def _estado() -> dict:
    est = _ler_json(ARQ_ESTADO, {})
    for chave, valor in (("vistos", {}), ("fila", []), ("entregues", []), ("chamadas", []),
                         ("amostras", {}), ("resumo_dia", ""), ("ultimo_ciclo", 0)):
        est.setdefault(chave, valor)
    if not isinstance(est.get("marcos_versao"), dict):
        # Estado antigo: tira os marcos do que já foi entregue, pra não repetir a versão atual.
        est["marcos_versao"] = {}
        marcar_marcos(est, [i for e in est["entregues"] if isinstance(e, dict)
                            for i in e.get("itens") or [] if isinstance(i, dict)])
    return est


# ── Hora ─────────────────────────────────────────────────────────────

def _min(hhmm: str) -> int:
    m = re.fullmatch(r"\s*(\d{1,2})(?::|h)?(\d{2})?\s*", str(hhmm or ""))
    if not m or int(m.group(1)) > 23 or int(m.group(2) or 0) > 59:
        raise NovidadesErro(f"Horário inválido: '{hhmm}'. Use HH:MM.")
    return int(m.group(1)) * 60 + int(m.group(2) or 0)


def _na_janela(agora: datetime, inicio: str, fim: str) -> bool:
    """Janela que pode virar a meia-noite (23:30-08:00)."""
    m, a, b = agora.hour * 60 + agora.minute, _min(inicio), _min(fim)
    return a <= m < b if a <= b else (m >= a or m < b)


def _fim_de_semana(agora: datetime) -> bool:
    return agora.weekday() >= 5


def _chave_amostra(agora: datetime) -> str:
    return f"{'fds' if _fim_de_semana(agora) else 'util'}-{agora.hour:02d}"


def registrar_amostra(est: dict, agora: datetime, ativo: bool) -> None:
    """Uma observação por ciclo: o Vitor estava ativo nessa hora (dia útil ou fim de semana)?"""
    contagem = est["amostras"].setdefault(_chave_amostra(agora), [0, 0])
    contagem[0] += 1 if ativo else 0
    contagem[1] += 1


def acordar_aprendido(est: dict, agora: datetime) -> Optional[str]:
    """Primeira hora da manhã em que ele costuma estar ativo, se já há dados bastantes."""
    grupo = "fds" if _fim_de_semana(agora) else "util"
    for hora in range(5, 14):
        ativos, total = est.get("amostras", {}).get(f"{grupo}-{hora:02d}", [0, 0])
        if total >= 3 and ativos / total >= 0.5:
            return f"{hora:02d}:00"
    return None


def hora_de_acordar(cfg: dict, est: dict, agora: datetime) -> str:
    # O perfil de rotina (com correção dele) manda; depois o aprendido antigo, a config e o padrão.
    try:
        import rotina
        da_rotina = rotina.hora_de_acordar(agora) if os.getenv("EMILY_ROTINA_DIR") or \
            os.getenv("EMILY_RUNTIME_CLOUD") == "1" else None
    except Exception:  # noqa: BLE001
        da_rotina = None
    return da_rotina or acordar_aprendido(est, agora) or cfg.get("acordar") or "09:30"


def _ocupado(cfg: dict, agora: datetime) -> str:
    for janela in cfg.get("ocupado", []):
        try:
            if agora.weekday() in janela.get("dias", range(7)) and \
                    _na_janela(agora, janela["inicio"], janela["fim"]):
                return janela.get("motivo") or "ocupado"
        except (KeyError, NovidadesErro, TypeError):
            continue
    return ""


# ── Decisão (pura, testável) ─────────────────────────────────────────

def decidir(ctx: dict, cfg: dict, est: dict, agora: datetime, *, urgente: bool,
            resumo: bool = False) -> tuple[str, str]:
    """('agora' | 'esperar' | 'resumo', motivo)."""
    presente = bool(ctx.get("presente"))
    if not presente and not ctx.get("celular_em_uso"):
        silencio = cfg.get("silencio") or {}
        if silencio and _na_janela(agora, silencio.get("inicio", "23:30"), silencio.get("fim", "08:00")):
            return "esperar", "tarde da noite e ele longe do PC: fica pra manhã"
        acordar = hora_de_acordar(cfg, est, agora)
        fim_silencio = (silencio or {}).get("fim", "08:00")
        if _min(fim_silencio) <= agora.hour * 60 + agora.minute < _min(acordar) \
                and _min(fim_silencio) < _min(acordar):
            return "esperar", f"ele costuma acordar umas {acordar}"
    if ctx.get("jogando") and not urgente:
        return "esperar", f"ele está jogando {ctx['jogando']}"
    if ctx.get("ocupada") or ctx.get("pendente"):
        return "esperar", "estou no meio de uma conversa/tarefa com ele"
    conversa = ctx.get("conversa_ha_s")
    if conversa is not None and 0 <= conversa < CONVERSA_ATIVA_S and not urgente:
        return "esperar", "ele está conversando comigo agora"
    ocupado = _ocupado(cfg, agora)
    if ocupado and not urgente:
        return "esperar", f"horário de {ocupado}"
    if resumo or urgente:
        return "agora", "urgente" if urgente else "resumo do dia"
    inicio_dia = agora.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    hoje = [t for t in est.get("chamadas", []) if t >= inicio_dia]
    if len(hoje) >= int(cfg.get("max_por_dia", 3)):
        return "resumo", "limite de chamadas do dia"
    if hoje and agora.timestamp() - max(hoje) < float(cfg.get("intervalo_min", 60)) * 60:
        return "esperar", "chamei há pouco"
    return "agora", ""


# ── Coleta ───────────────────────────────────────────────────────────

def _normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]+", " ", t).split(" - ")[0].strip()


def _sem_fonte(titulo: str) -> str:
    # O Google Notícias termina o título com " - Nome do site".
    return re.sub(r"\s+-\s+[^-]{2,40}$", "", titulo or "").strip()


def chave(titulo: str) -> str:
    base = re.sub(r"\s+", " ", _normalizar(_sem_fonte(titulo)))[:90]
    return hashlib.sha1(base.encode()).hexdigest()[:16]


def _data(texto: str) -> float:
    if not texto:
        return 0.0
    try:
        return parsedate_to_datetime(texto).timestamp()
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(texto.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def ler_feed(conteudo: bytes, fonte: str) -> list[dict]:
    """RSS 2.0 ou Atom -> [{titulo, link, fonte, ts}]."""
    try:
        raiz = ET.fromstring(conteudo)
    except ET.ParseError:
        return []
    itens = []
    for it in raiz.iter("item"):
        titulo = (it.findtext("title") or "").strip()
        origem = it.find("source")
        itens.append({"titulo": titulo, "link": (it.findtext("link") or "").strip(),
                      "fonte": (origem.text.strip() if origem is not None and origem.text else fonte),
                      "ts": _data(it.findtext("pubDate") or "")})
    atom = "{http://www.w3.org/2005/Atom}"
    for e in raiz.iter(atom + "entry"):
        link = e.find(atom + "link")
        itens.append({"titulo": (e.findtext(atom + "title") or "").strip(),
                      "link": link.get("href", "") if link is not None else "",
                      "fonte": fonte,
                      "ts": _data(e.findtext(atom + "updated") or e.findtext(atom + "published") or "")})
    return [i for i in itens if i["titulo"]]


def _url_google(consulta: str, idioma: str) -> str:
    hl, gl, ceid = ("pt-BR", "BR", "BR:pt-419") if idioma == "pt" else ("en-US", "US", "US:en")
    return (f"https://news.google.com/rss/search?q={quote_plus(consulta + ' when:2d')}"
            f"&hl={hl}&gl={gl}&ceid={ceid}")


# ── YouTube oficial ──────────────────────────────────────────────────

def _url_videos(canal: str) -> str:
    # A playlist UULF é a de uploads sem Shorts (o feed do canal mistura os dois).
    return "https://www.youtube.com/feeds/videos.xml?playlist_id=UULF" + canal[2:]


_UNIDADES = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 7 * 86400,
             "month": 30 * 86400, "year": 365 * 86400}


def _tempo_relativo(texto: str, agora: float) -> float:
    """'16 hours ago' / '2 days ago (edited)' -> timestamp aproximado. Sem par: 0."""
    m = re.search(r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago", texto or "", re.I)
    return agora - int(m.group(1)) * _UNIDADES[m.group(2).lower()] if m else 0.0


def _texto_runs(campo) -> str:
    if not isinstance(campo, dict):
        return ""
    if "simpleText" in campo:
        return str(campo["simpleText"])
    return "".join(str(r.get("text", "")) for r in campo.get("runs", []) if isinstance(r, dict))


def _achar_posts(no):
    if isinstance(no, dict):
        if "backstagePostRenderer" in no:
            yield no["backstagePostRenderer"]
        for valor in no.values():
            yield from _achar_posts(valor)
    elif isinstance(no, list):
        for valor in no:
            yield from _achar_posts(valor)


def ler_posts_youtube(html: str, agora: float) -> list[dict]:
    """Aba Posts do canal (não tem feed): lê o ytInitialData da página."""
    m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});\s*</script>", html or "", re.S)
    if not m:
        return []
    try:
        dados = json.loads(m.group(1))
    except ValueError:
        return []
    itens = []
    for post in _achar_posts(dados):
        texto = re.sub(r"\s+", " ", _texto_runs(post.get("contentText"))).strip()
        anexo = post.get("backstageAttachment") or {}
        tipo = ("imagem" if "backstageImageRenderer" in anexo or "postMultiImageRenderer" in anexo
                else "vídeo" if "videoRenderer" in anexo
                else "enquete" if "pollRenderer" in anexo else "")
        if not texto and not tipo:
            continue
        titulo = texto[:220] or f"Post com {tipo}"
        if tipo and texto:
            titulo += f" [post com {tipo}]"
        pid = str(post.get("postId") or "")
        itens.append({"titulo": titulo,
                      "link": f"https://www.youtube.com/post/{pid}" if pid else "",
                      "fonte": "Post oficial no YouTube",
                      "ts": _tempo_relativo(_texto_runs(post.get("publishedTimeText")), agora)})
    return itens


def _fontes_youtube(tema: dict) -> list[tuple[str, str]]:
    fontes = []
    for canal in tema.get("youtube", [])[:3]:
        if re.fullmatch(r"UC[\w-]{22}", str(canal)):
            fontes.append((_url_videos(canal), "Vídeo oficial no YouTube"))
            fontes.append((f"https://www.youtube.com/channel/{canal}/posts", "posts"))
    return fontes


# ── Blog oficial da Anthropic (sem RSS) ──────────────────────────────

_MESES = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

def ler_anthropic_news(html: str) -> list[dict]:
    """Cartões de anthropic.com/news -> [{titulo, link, fonte, ts}]."""
    itens, vistos = [], set()
    for m in re.finditer(r'<a href="(/news/[a-z0-9\-]+)"[^>]*>(.*?)</a>', html, re.S):
        caminho = m.group(1)
        if caminho in vistos:
            continue
        corpo = m.group(2)
        titulo = re.search(r"<h[1-4][^>]*>(.*?)</h[1-4]>", corpo, re.S)
        if titulo:
            titulo = re.sub(r"<[^>]+>", "", titulo.group(1))
        else:
            # Lista simples: data | categoria | título, em spans soltos.
            partes = [p.strip() for p in re.sub(r"<[^>]+>", "|", corpo).split("|") if p.strip()]
            partes = [p for p in partes if not re.fullmatch(r"[A-Z][a-z]{2} \d{1,2}, \d{4}", p)]
            titulo = max(partes, key=len) if partes else ""
        titulo = re.sub(r"\s+", " ", titulo).replace("&amp;", "&").replace("&#x27;", "'").strip()
        if not titulo:
            continue
        ts = 0.0
        d = re.search(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", corpo)
        if d and d.group(1).lower() in _MESES:
            ts = datetime(int(d.group(3)), _MESES[d.group(1).lower()], int(d.group(2)), 12).timestamp()
        vistos.add(caminho)
        itens.append({"titulo": titulo, "link": "https://www.anthropic.com" + caminho,
                      "fonte": "Blog oficial da Anthropic", "ts": ts})
    return itens

def _passa_filtro_oficial(tema: dict, titulo: str) -> bool:
    padrao = tema.get("filtro_oficial")
    return not padrao or bool(re.search(padrao, titulo, re.I))

def _ruido_reddit(item: dict) -> bool:
    return item.get("fonte") == "Reddit" and bool(_RUIDO_REDDIT.search(item.get("titulo", "")))


# ── Versão do jogo: notícia de versão velha não é novidade ───────────
# Site de notícia reindexa matéria antiga e o Google Notícias devolve ela com data
# nova (foi assim que a 6.4 apareceu como novidade em plena 7.2). A data da fonte
# não basta: o número da versão no título denuncia o que já passou.
# "1.5 million", "2.5x", "4.0 GB" não são versão.
_RE_VERSAO = re.compile(
    r"(?<![\d.,$])([1-9])\.(\d)(?![\d%]|\.\d|\s*(?:x\b|k\b|m\b|mi\b|bi\b|mil\b|milh|bilh|million|billion"
    r"|gb\b|mb\b|hours?\b|h\b|stars?\b|estrelas?\b))", re.I)
# Versão oficial de partida: o vigia sobe sozinho quando vê vídeo/post oficial mais novo.
VERSAO_OFICIAL_PADRAO = {"genshin": (7, 1)}


def _versoes(titulo: str) -> list[tuple[int, int]]:
    return [(int(a), int(b)) for a, b in _RE_VERSAO.findall(titulo or "")]


def _usa_versao(tema: dict) -> bool:
    return bool(tema.get("versoes")) or tema.get("id") == TEMA_GENSHIN["id"]


def _piso(oficial: Optional[tuple]) -> Optional[tuple]:
    """Versão oficial mais nova vista -> a mais velha que ainda conta (a anterior)."""
    if not oficial:
        return None
    maior, menor = oficial
    return (maior, menor - 1) if menor > 0 else (maior - 1, 8)


def versao_oficial(itens: list[dict]) -> Optional[tuple]:
    """Maior versão citada em vídeo/post oficial (leak não conta: fala de versão futura)."""
    vs = [v for i in itens if "oficial" in str(i.get("fonte", "")).lower()
          for v in _versoes(i.get("titulo", ""))]
    return max(vs) if vs else None


def _versao_velha(titulo: str, piso: Optional[tuple]) -> bool:
    vs = _versoes(titulo)
    return bool(piso and vs and max(vs) < piso)


# ── Marcos de versão: cada versão do Genshin rende no máximo três avisos ─
# A 7.2 virou "novidade" dezenas de vezes porque cada site escreve a mesma coisa
# ("a 7.2 sai dia 4") com outro título, e a chave do item é o título. O Vitor quer
# só: a live marcada, o que a live revelou (personagens, banners, data) e o dia em
# que a versão fica jogável. Depois que um marco sai, manchete daquela versão no
# mesmo marco (ou num anterior) não volta. Leak segue o caminho normal.
FASES_VERSAO = ("live_marcada", "live_revelou", "lancou")
_RE_VERSAO_GENSHIN = re.compile(r"(?<![\d.,$])([1-9])\.(\d)(?![\d%]|\.\d)")
_RE_LEAK = re.compile(r"\bleaks?\b|vazad|vazament|\bbeta\b|rumor", re.I)
_RE_LANCOU = re.compile(
    r"out now|j[aá] (est[aá] )?dispon[ií]vel|dispon[ií]vel agora|now available|now live|"
    r"chegou hoje|lan[cç]ou hoje|launch(es|ed)? today|released today|manuten[cç][aã]o|maintenance|"
    r"pr[eé][- ]?(download|instala)|pre-?(load|install)", re.I)
_RE_LIVE = re.compile(r"\blive\b|livestream|special program|programa especial|transmiss", re.I)
# Antes da live: anúncio, prévia, "hoje à noite". Vence as palavras de pós-live.
_RE_PRE_LIVE = re.compile(
    r"announc|anunci|preview|pr[eé]via|date and time|tonight|tomorrow|amanh[aã]|hoje [aà]s|"
    r"vai ser|ser[aá] (dia|hoje)|estreia|marcad|when is|quando [eé]", re.I)
_RE_POS_LIVE = re.compile(
    r"c[oó]digos?|\bcodes?\b|revel|reveal|recap|resumo|tudo (o )?que|everything|trailer|"
    r"sai dia|release date|data de lan|chega (dia|em)|arrives", re.I)
_RE_REVELOU = re.compile(
    r"personage|characters?\b|banners?|trailer|revel|reveal|sai dia|sai em|release date|"
    r"data de lan|chega (dia|em)|arrives|launch(es)? on|c[oó]digos?|\bcodes?\b", re.I)


def fase_versao(item: dict) -> str:
    """Em que marco da versão a manchete está. O modelo marca; sem ele, pelas palavras."""
    fase = str(item.get("fase") or "")
    if fase in FASES_VERSAO + ("leak", "outro"):
        return fase
    texto = f"{item.get('titulo', '')} {item.get('resumo', '')}"
    if item.get("fonte") == "Reddit" or _RE_LEAK.search(texto):
        return "leak"
    if _RE_LANCOU.search(texto):
        return "lancou"
    if _RE_LIVE.search(texto):
        if _RE_PRE_LIVE.search(texto):
            return "live_marcada"
        return "live_revelou" if _RE_POS_LIVE.search(texto) else "live_marcada"
    if _RE_REVELOU.search(texto):
        return "live_revelou"
    return "outro"


def _marco(item: dict) -> Optional[tuple[str, str]]:
    if item.get("tema") != TEMA_GENSHIN["id"]:
        return None
    # Regex própria: a geral descarta "7.2 Hour of Ruin" achando que é "7,2 horas".
    vs = [(int(a), int(b)) for a, b in _RE_VERSAO_GENSHIN.findall(item.get("titulo", ""))]
    if not vs:
        return None
    maior = max(vs)
    return f"{maior[0]}.{maior[1]}", fase_versao(item)


def marco_repetido(est: dict, item: dict) -> bool:
    marco = _marco(item)
    if not marco or marco[1] == "leak":
        return False
    versao, fase = marco
    feitos = (est.get("marcos_versao") or {}).get(versao) or []
    if fase not in FASES_VERSAO:
        return bool(feitos)  # notícia genérica de uma versão que já foi avisada
    nivel = FASES_VERSAO.index(fase)
    return any(FASES_VERSAO.index(f) >= nivel for f in feitos if f in FASES_VERSAO)


def filtrar_marcos(est: dict, itens: list[dict]) -> list[dict]:
    """Tira o que repete marco já avisado e deixa um item só por marco."""
    saida, vistos = [], set()
    for item in itens:
        marco = _marco(item)
        if marco and marco[1] != "leak":
            if marco in vistos or marco_repetido(est, item):
                continue
            vistos.add(marco)
        saida.append(item)
    return saida


def marcar_marcos(est: dict, itens: list[dict]) -> None:
    reg = est.setdefault("marcos_versao", {})
    for item in itens:
        marco = _marco(item)
        if marco and marco[1] != "leak":
            feitos = reg.setdefault(marco[0], [])
            if marco[1] not in feitos:
                feitos.append(marco[1])


# ── Modelo de IA velho: notícia de modelo que já saiu não é novidade ─
# O "GPT-6 Astra" voltou duas vezes como novidade porque site de notícia segue
# falando dele dias depois e o filtro de 3 dias só olha a data da MATÉRIA, não
# a do modelo. Cada modelo citado ganha a data em que o vigia o viu pela
# primeira vez; notícia que só fala de modelo já avisado ou visto há mais de
# MODELO_VELHO_S fica de fora.
MODELO_VELHO_S = 2 * 86400
_RE_MODELO = re.compile(
    r"\b(gpt)[-\s]?(\d+(?:\.\d+)?)(?:[-\s]([a-z][a-z0-9]{1,14}))?"
    r"|\b(?:claude[-\s]+)?(opus|sonnet|haiku)[-\s]+(\d+(?:\.\d+)?)"
    r"|\bclaude[-\s]+(\d+(?:\.\d+)?)[-\s]+(opus|sonnet|haiku)"
    r"|\b(o\d)(?:[-\s](mini|pro))?\b", re.I)
_PALAVRA_NAO_MODELO = {
    "model", "models", "modelo", "modelos", "is", "and", "vs", "with", "com", "para", "for",
    "the", "lan", "launch", "launches", "chega", "now", "agora", "novo", "nova", "new", "e",
    "da", "do", "de", "em", "no", "na", "que", "will", "can", "beats", "bate", "supera",
    "release", "released", "arrives", "chegou", "sai", "saiu", "ganha", "gets", "has", "tem"}


def modelos_citados(titulo: str) -> set[str]:
    """'OpenAI lança GPT-6 Astra' -> {'gpt-6 astra'}; 'Claude Opus 5.5' -> {'claude opus 5.5'}."""
    achados = set()
    for m in _RE_MODELO.finditer(titulo or ""):
        g = [x.lower() if x else "" for x in m.groups()]
        if g[0]:
            sufixo = g[2] if g[2] and g[2] not in _PALAVRA_NAO_MODELO else ""
            achados.add(f"gpt-{g[1]}" + (f" {sufixo}" if sufixo else ""))
        elif g[3]:
            achados.add(f"claude {g[3]} {g[4]}")
        elif g[5]:
            achados.add(f"claude {g[6]} {g[5]}")
        elif g[7]:
            achados.add(g[7] + (f"-{g[8]}" if g[8] else ""))
    return achados


def _usa_modelos(tema: dict) -> bool:
    return bool(tema.get("modelos")) or tema.get("id") == TEMA_IA_MODELOS["id"]


def _registro_modelos(est: dict) -> dict:
    """Modelos conhecidos {nome: {"visto": ts, "avisado": bool}}; semeado pelo que já foi entregue."""
    reg = est.setdefault("modelos", {})
    if not est.get("modelos_semeados"):
        for entrega in est.get("entregues", []):
            for item in entrega.get("itens", []):
                for nome in modelos_citados(item.get("titulo", "")):
                    atual = reg.setdefault(nome, {"visto": entrega.get("ts", 0)})
                    atual["visto"] = min(atual.get("visto") or entrega.get("ts", 0), entrega.get("ts", 0))
                    atual["avisado"] = True
        est["modelos_semeados"] = True
    if not est.get("modelos_lancados_semeados"):
        for nome in MODELOS_JA_LANCADOS:
            reg.setdefault(nome, {"visto": 0})["avisado"] = True
        est["modelos_lancados_semeados"] = True
    return reg


# Modelos que já tinham saído antes do vigia existir: sem isso, a primeira
# matéria que cita um deles (ex.: "Sonnet 5.5" na Exame) parecia lançamento.
MODELOS_JA_LANCADOS = (
    "claude haiku 4.5", "claude sonnet 4.5", "claude sonnet 4.6", "claude opus 4.8",
    "claude sonnet 5", "claude opus 5", "claude sonnet 5.5", "claude opus 5.5",
    "gpt-6 astra", "gpt-6 sol", "gpt-6 luna", "gpt-6.1 sol")


def _familia_versao(nome: str) -> Optional[tuple]:
    """'claude sonnet 5.5' -> ('claude sonnet', (5, 5)); 'gpt-6 astra' -> ('gpt astra', (6,))."""
    m = re.fullmatch(r"claude (opus|sonnet|haiku) (\d+(?:\.\d+)?)", nome)
    if m:
        return f"claude {m.group(1)}", tuple(int(x) for x in m.group(2).split("."))
    m = re.fullmatch(r"gpt-(\d+(?:\.\d+)?)(?: (\w+))?", nome)
    if m:
        return f"gpt {m.group(2) or ''}".strip(), tuple(int(x) for x in m.group(1).split("."))
    return None


def _superado(nome: str, reg: dict) -> bool:
    """Já existe versão MAIS NOVA da mesma família: o citado não é o mais recente."""
    fv = _familia_versao(nome)
    if not fv:
        return False
    return any((o := _familia_versao(n)) and o[0] == fv[0] and o[1] > fv[1] for n in reg)


def _modelo_velho(titulo: str, reg: dict, agora: float) -> bool:
    nomes = modelos_citados(titulo)
    if not nomes:
        return False
    return all(n in reg and (reg[n].get("avisado") or agora - reg[n].get("visto", agora) > MODELO_VELHO_S)
               or _superado(n, reg) for n in nomes)


def filtrar_modelos_velhos(est: dict, itens: list[dict], agora: float) -> list[dict]:
    """Tira notícia de modelo já avisado/visto faz tempo e registra os modelos novos."""
    reg = _registro_modelos(est)
    saida = []
    for item in itens:
        if _modelo_velho(item.get("titulo", ""), reg, agora):
            continue
        saida.append(item)
    for item in itens:
        for nome in modelos_citados(item.get("titulo", "")):
            reg.setdefault(nome, {"visto": item.get("ts") or agora})
    if len(reg) > 400:
        est["modelos"] = dict(sorted(reg.items(), key=lambda kv: kv[1].get("visto", 0))[-400:])
    return saida


def coletar(tema: dict, agora: float, http=None, versao_conhecida: Optional[tuple] = None) -> list[dict]:
    http = http or requests
    usa_versao = _usa_versao(tema)
    oficial_max = tuple(versao_conhecida) if versao_conhecida else (
        VERSAO_OFICIAL_PADRAO.get(tema.get("id", "")) if usa_versao else None)
    fontes = _fontes_youtube(tema)   # oficial primeiro: ganha o empate de manchete repetida
    if "anthropic" in tema.get("paginas", []):
        fontes.append((URL_ANTHROPIC_NEWS, "anthropic"))
    fontes += [(url, "Reddit" if "reddit.com" in url else
                ("Blog oficial da OpenAI" if "openai.com" in url else "feed"))
               for url in tema.get("feeds", [])[:4]]
    fontes += [(_url_google(c, idioma), "Google Notícias")
               for c in tema.get("consultas", [])[:6] for idioma in ("pt", "en")]
    achados: dict[str, dict] = {}
    brutos: list[tuple[str, dict]] = []
    for url, nome in fontes:
        try:
            # Accept-Language fixa o "16 hours ago" dos posts em inglês.
            r = http.get(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.8"},
                         cookies={"CONSENT": "YES+1"}, timeout=15)
            r.raise_for_status()
            if nome == "posts":
                itens = ler_posts_youtube(r.content.decode("utf-8", "replace"), agora)
            elif nome == "anthropic":
                itens = ler_anthropic_news(r.content.decode("utf-8", "replace"))
                if not itens:
                    print("[NOVIDADES] blog da Anthropic veio sem posts (página mudou?)", flush=True)
            else:
                itens = ler_feed(r.content, nome)
                itens = [i for i in itens if "/shorts/" not in i["link"] and not _ruido_reddit(i)]
        except Exception as erro:  # noqa: BLE001 - uma fonte fora não para o ciclo
            print(f"[NOVIDADES] fonte falhou ({nome}): {type(erro).__name__}", flush=True)
            continue
        if nome == "posts" and not itens:
            print("[NOVIDADES] aba Posts do YouTube veio sem posts (página mudou?)", flush=True)
        oficial = nome.startswith("Blog oficial") or nome == "anthropic"
        for item in itens[:25]:
            ts_item = item.get("ts") or 0
            # Sem data não dá pra provar que é recente: fica de fora. Só o blog oficial
            # passa (a página às vezes esconde a data, e o "vistos" segura repetição).
            if not ts_item and not oficial:
                continue
            if ts_item and agora - ts_item > IDADE_MAX_S:
                continue
            if oficial and not _passa_filtro_oficial(tema, item["titulo"]):
                continue
            brutos.append((nome, item))
    # O que o canal oficial mostra hoje define a versão atual; sem ele, a última conhecida.
    if usa_versao:
        vista = versao_oficial([i for _, i in brutos])
        oficial_max = max(v for v in (oficial_max, vista) if v) if (oficial_max or vista) else None
    piso = _piso(oficial_max) if usa_versao else None
    for nome, item in brutos:
        # Só o Google Notícias põe " - Nome do site" no fim; em leak do Reddit
        # ("[ GI - 7.2 ] ...") esse corte comia o título.
        titulo = _sem_fonte(item["titulo"]) if nome == "Google Notícias" else item["titulo"].strip()
        if _versao_velha(titulo, piso):
            continue
        k = chave(titulo)
        achados.setdefault(k, dict(item, id=k, tema=tema.get("id", ""),
                                   tema_nome=tema.get("nome", ""), titulo=titulo))
    return list(achados.values())


# ── Avaliação ────────────────────────────────────────────────────────

def _llm_padrao(prompt: str) -> str:
    import modelo
    return modelo.chamar_llm_simples(prompt, max_tokens=1500)


def avaliar(itens: list[dict], temas: list[dict], llm: Optional[Callable[[str], str]] = None) -> list[dict]:
    """Nota de 0 a 10, urgente e resumo curto. Sem modelo: tudo vira resumo, nada chama."""
    if not itens:
        return []
    descricoes = "\n".join(f"- {t['nome']}: {t.get('descricao', '')}" for t in temas)
    lista = "\n".join(f"{n}. [{i['tema_nome']}] {i['titulo']} ({i['fonte']})"
                      for n, i in enumerate(itens, 1))
    prompt = (
        "Você filtra notícias para o Vitor. Ele quer saber disto:\n" + descricoes +
        "\n\nDê nota de 0 a 10 para cada manchete pelo quanto ele gostaria de ser avisado AGORA.\n"
        "- 9-10: fato novo e grande (versão nova com data anunciada, personagem novo revelado, "
        "live de anúncio marcada, leak grande de fonte confiável).\n"
        "- 6-8: novidade real, mas menor.\n"
        "- 0-5: guia, tier list, opinião, clickbait, repetido, rumor fraco, assunto fora dos temas.\n"
        "Vídeo ou post oficial no YouTube é fonte confirmada: trailer, live, personagem ou banner "
        "anunciado ali vale nota alta; post de bate-papo/fanart oficial vale pouco.\n"
        "Modelos de IA: lançamento ou anúncio oficial de modelo NOVO da OpenAI ou da Anthropic "
        "(post no blog oficial delas, ou notícia confirmando) vale 9-10 e urgente=true. Estudo de "
        "caso, cliente usando modelo que já existe, parceria, escritório, política ou rumor vale 0-4.\n"
        "Matéria sobre modelo que JÁ tinha sido lançado antes (comparativo, review, 'como usar', "
        "benchmark novo de modelo antigo) não é lançamento: vale 0-4.\n"
        "urgente=true só se perder a hora faz diferença (live começando, código que expira hoje, "
        "lançamento hoje).\n"
        "Para Genshin, diga também a fase da versão citada: \"live_marcada\" (anunciaram a data da "
        "live), \"live_revelou\" (o que a live mostrou: personagens, banners, códigos, data de "
        "lançamento), \"lancou\" (a versão saiu hoje/está jogável), \"leak\" ou \"outro\". Nos outros "
        "temas, \"outro\".\n"
        "Responda SÓ um JSON: [{\"i\": 1, \"nota\": 7, \"urgente\": false, \"fase\": \"outro\", "
        "\"resumo\": \"frase curta em português\"}]\n\nManchetes:\n" + lista)
    try:
        bruto = (llm or _llm_padrao)(prompt)
        m = re.search(r"\[.*\]", bruto or "", re.S)
        notas = {int(n["i"]): n for n in json.loads(m.group(0)) if isinstance(n, dict) and "i" in n} if m else {}
    except Exception as erro:  # noqa: BLE001
        print(f"[NOVIDADES] avaliação falhou: {type(erro).__name__}: {erro}", flush=True)
        notas = {}
    saida = []
    for n, item in enumerate(itens, 1):
        nota = notas.get(n)
        if nota is None:
            saida.append(dict(item, nota=5, urgente=False, resumo=item["titulo"], sem_modelo=True))
            continue
        try:
            valor = max(0, min(10, int(nota.get("nota", 0))))
        except (TypeError, ValueError):
            valor = 0
        saida.append(dict(item, nota=valor, urgente=nota.get("urgente") is True,
                          resumo=str(nota.get("resumo") or item["titulo"])[:240],
                          fase=str(nota.get("fase") or "")[:20]))
    return saida


# ── Contexto do Vitor ────────────────────────────────────────────────

def _relay_cfg() -> dict:
    return json.loads(Path(os.environ["EMILY_RELAY_CONFIG"]).read_text())


def presenca_do_pc() -> dict:
    """Pergunta ao PC se ele está lá. PC desligado/fora do ar = ausente."""
    try:
        cfg = _relay_cfg()
        r = requests.post(cfg["pc_url"].rstrip("/") + "/internal/presenca",
                          headers={"Authorization": "Bearer " + cfg["pc_token"],
                                   "X-Emily-Cloud-Key": cfg["upload_key"]},
                          json={}, timeout=(2, 8))
        if r.status_code != 200:
            return {"online": False, "presente": False}
        dados = r.json()
        return {"online": True, "presente": bool(dados.get("presente")),
                "parado_s": dados.get("parado_s"), "jogando": str(dados.get("jogando") or ""),
                "pendente": bool(dados.get("pendente")), "ocupada": bool(dados.get("ocupada"))}
    except Exception:  # noqa: BLE001 - PC desligado é o caso comum
        return {"online": False, "presente": False}


def presenca_no_discord() -> dict:
    """O que o Discord mostra do Vitor: status, se está online pelo computador,
    o jogo e a call. Precisa dos intents de presença e de membros."""
    vazio = {"status": "offline", "desktop": False, "jogando": "", "jogo_estado": "", "em_call": ""}
    try:
        import discord
        import discord_bot as bot
        uid = int(bot._config.get("usuario_id", 0) or 0)
        if not uid:
            return vazio
        saida = dict(vazio)
        for guild in bot._client.guilds:
            membro = guild.get_member(uid)
            if membro is None:
                continue
            status = str(getattr(membro, "status", "offline"))
            if status != "offline":
                saida["status"] = status
            if str(getattr(membro, "desktop_status", "offline")) not in ("offline", "invisible"):
                saida["desktop"] = True
            for atividade in getattr(membro, "activities", ()) or ():
                if getattr(atividade, "type", None) == discord.ActivityType.playing \
                        and getattr(atividade, "name", "") and not saida["jogando"]:
                    saida["jogando"] = str(atividade.name)
                    # Rich presence do LoL: "In Lobby", "In Queue", "Champion Select", "In Game"...
                    saida["jogo_estado"] = str(getattr(atividade, "state", "") or "")[:60]
            canal = getattr(getattr(membro, "voice", None), "channel", None)
            if canal is not None and not saida["em_call"]:
                saida["em_call"] = f"{canal.name} ({guild.name})"
        return saida
    except Exception:  # noqa: BLE001
        return vazio


def jogando_no_discord() -> str:
    """Jogo que aparece no perfil do Vitor."""
    return presenca_no_discord()["jogando"]


def no_windows(dc: dict) -> bool:
    """Linux sem sinal + Discord conectado pelo computador = ele está no Windows
    (dual boot), não com o PC desligado. Qualquer status visível conta, inclusive
    'ausente' (idle): o Vitor deixa ausente só pelo ícone, não porque saiu."""
    if not dc.get("desktop"):
        return False
    return dc.get("status") in ("online", "dnd", "idle") or bool(dc.get("jogando") or dc.get("em_call"))


def contexto(pc: Optional[Callable[[], dict]] = None,
             discord: Optional[Callable[[], object]] = None) -> dict:
    ctx = (pc or presenca_do_pc)()
    dc = (discord or presenca_no_discord)()
    if isinstance(dc, str):  # compatibilidade: fonte antiga só com o nome do jogo
        dc = {"jogando": dc}
    dc = dc or {}
    if not ctx.get("jogando"):
        ctx["jogando"] = str(dc.get("jogando") or "")
    if dc.get("jogo_estado") and str(dc.get("jogando") or "") == ctx["jogando"]:
        ctx["jogo_estado"] = str(dc["jogo_estado"])
    ctx["em_call"] = str(dc.get("em_call") or "")
    if not ctx.get("online") and no_windows(dc):
        # Acordado e no PC, só que no Windows: vale como presente (sem horário de
        # silêncio), e a entrega vai por DM no Discord em vez do celular.
        ctx["windows"] = True
        ctx["presente"] = True
    try:
        import rotina
        if rotina.na_oracle():
            # Celular aceso e usado agora: ele tá acordado, mesmo com o PC desligado de madrugada.
            ctx["celular_em_uso"] = rotina.celular_em_uso()
            ctx["conversa_ha_s"] = rotina.conversa_ha_s()
    except Exception:  # noqa: BLE001
        pass
    return ctx


# ── Entrega ──────────────────────────────────────────────────────────

_CHAMADAS = (
    "Ei, Vitor! Vem cá que eu tenho novidade pra você.",
    "Vitor! Saiu coisa nova de {tema}, vem ver.",
    "Psiu, Vitor. Tenho uma fofoca de {tema} pra te contar.",
    "Vitor, larga isso um minutinho que saiu novidade de {tema}.",
)


def _dados_brutos(itens: list[dict], resumo: bool) -> str:
    cabecalho = ("Resumo do dia das novidades que eu guardei:" if resumo
                 else "Achei isso sozinha e acho que o Vitor vai querer saber:")
    linhas = [f"- [{i['tema_nome']}] {i.get('resumo') or i['titulo']} (fonte: {i['fonte']})" for i in itens]
    return cabecalho + "\n" + "\n".join(linhas)


def montar_fala(itens: list[dict], resumo: bool, falar: Optional[Callable[[str], str]] = None) -> str:
    dados = _dados_brutos(itens, resumo)
    if falar is None:
        def falar(d):
            import modelo
            return modelo.aviso_natural(
                d, tipo=("resumo do dia de novidades" if resumo else "novidade que a Emily achou "
                         "sozinha e conta por iniciativa própria; termine puxando conversa"))
    try:
        texto = (falar(dados) or "").strip()
    except Exception:  # noqa: BLE001
        texto = ""
    return texto or dados


def _avisar_pc(titulo: str, texto: str, itens: list[dict]) -> tuple[bool, str]:
    try:
        cfg = _relay_cfg()
        r = requests.post(cfg["pc_url"].rstrip("/") + "/internal/novidade",
                          headers={"Authorization": "Bearer " + cfg["pc_token"],
                                   "X-Emily-Cloud-Key": cfg["upload_key"]},
                          json={"titulo": titulo, "texto": texto,
                                "links": [{"titulo": i["titulo"], "link": i["link"]} for i in itens]},
                          timeout=(2, 15))
        if r.status_code != 200:
            return False, f"PC respondeu HTTP {r.status_code}"
        dados = r.json()
        return bool(dados.get("entregue")), str(dados.get("motivo") or "")
    except Exception as erro:  # noqa: BLE001
        return False, f"PC indisponível ({type(erro).__name__})"


def _chamar_celular(ident: str, chamada: str, texto: str) -> None:
    import aviso_casa
    aviso_casa.enviar_push_dados({"type": "chamado", "tipo": "novidade", "id": ident,
                                  "chamada": chamada, "bronca": "", "assunto": texto[:900]})


def link_real(link: str, http=None) -> str:
    """
    Link do Google Notícias -> endereço do site, quando dá pra descobrir.

    O link de RSS do Google (news.google.com/rss/articles/...) não tem prévia
    no Discord e é ilegível. Segue o redirecionamento; se o Google não soltar
    o destino (às vezes ele só redireciona por JavaScript), fica o original.
    """
    if "news.google.com" not in (link or ""):
        return link
    http = http or requests
    try:
        r = http.get(link, headers={"User-Agent": UA}, cookies={"CONSENT": "YES+1"},
                     timeout=8, allow_redirects=True)
        final = str(getattr(r, "url", "") or "")
        if final.startswith("http") and "google." not in final.split("/")[2]:
            return final
        corpo = getattr(r, "text", "") or ""
        m = re.search(r'data-n-au="(https?://[^"]+)"|<a[^>]+href="(https?://(?![^"]*google\.)[^"]+)"', corpo)
        if m:
            return m.group(1) or m.group(2)
    except Exception:  # noqa: BLE001 - sem destino, usa o link do Google
        pass
    return link


def links_para_discord(itens: list[dict], http=None) -> list[str]:
    """
    Uma mensagem por notícia: '**Fonte**: título' + link solto.

    Antes os links iam todos colados no fim do texto, embrulhados em <...>
    (que DESLIGA a prévia no Discord) e cortados em 900 caracteres, por isso
    chegavam crus, embolados e o último pela metade.
    """
    saida, vistos = [], set()
    for item in itens:
        bruto = item.get("link") or ""
        if not bruto:
            continue
        url = link_real(bruto, http)
        if url in vistos:
            continue
        vistos.add(url)
        titulo = re.sub(r"\s+", " ", str(item.get("titulo") or "")).strip()[:180]
        fonte = str(item.get("fonte") or "").strip()
        rotulo = f"**{fonte}**: {titulo}" if fonte else titulo
        if "news.google.com" in url:
            # Sem o destino real não há prévia de qualquer jeito: link mascarado fica limpo.
            saida.append(f"{rotulo}\n[abrir a notícia](<{url}>)")
        else:
            saida.append(f"{rotulo}\n{url}")
    return saida


def _contexto_aviso(itens: list[dict]) -> str:
    return "; ".join(f"[{i.get('tema_nome', '')}] {i.get('titulo', '')} (fonte: {i.get('fonte', '')})"
                     for i in itens)


def _dm_discord(texto: str, itens: list[dict]) -> bool:
    try:
        import discord_bot as bot
        return bot.mandar_dm_dono(texto, extras=links_para_discord(itens),
                                  contexto=_contexto_aviso(itens))
    except Exception as erro:  # noqa: BLE001
        print(f"[NOVIDADES] DM falhou: {type(erro).__name__}: {erro}", flush=True)
        return False


def entregar_padrao(itens: list[dict], texto: str, resumo: bool, ident: str,
                    ctx: Optional[dict] = None, dm: Optional[Callable[[str, list], bool]] = None,
                    titulo: Optional[str] = None, chamada: Optional[str] = None) -> str:
    titulo = titulo or ("Resumo do dia da Emily" if resumo else f"Novidade de {itens[0]['tema_nome']}")
    if (ctx or {}).get("windows"):
        # No Windows a Emily do Linux está desligada: DM no Discord aparece por cima do jogo.
        if (dm or _dm_discord)(texto, itens):
            return "discord"
        print("[NOVIDADES] no Windows, mas a DM falhou: vai pro celular", flush=True)
        motivo = "DM do Discord falhou"
    else:
        ok, motivo = _avisar_pc(titulo, texto, itens)
        if ok:
            return "pc"
    tema = itens[0]["tema_nome"] or "um assunto seu"
    _chamar_celular(ident, chamada or random.choice(_CHAMADAS).format(tema=tema), texto)
    print(f"[NOVIDADES] chamado no celular ({motivo})", flush=True)
    return "celular"


# ── Ciclo ────────────────────────────────────────────────────────────

def _entregar(est: dict, itens: list[dict], resumo: bool, agora: datetime, entregar, falar,
              ctx: Optional[dict] = None) -> str:
    ident = "nov-" + hashlib.sha1("".join(i["id"] for i in itens).encode()).hexdigest()[:12]
    texto = montar_fala(itens, resumo, falar)
    if entregar is None:
        canal = entregar_padrao(itens, texto, resumo, ident, ctx=ctx)
    else:
        canal = entregar(itens, texto, resumo, ident)
    ids = {i["id"] for i in itens}
    est["fila"] = [i for i in est["fila"] if i["id"] not in ids]
    # Modelo avisado uma vez não volta como novidade em outra manchete.
    reg_modelos = _registro_modelos(est)
    for item in itens:
        for nome in modelos_citados(item.get("titulo", "")):
            reg_modelos.setdefault(nome, {"visto": agora.timestamp()})["avisado"] = True
    marcar_marcos(est, itens)
    est["fila"] = filtrar_marcos(est, est["fila"])
    est["entregues"] = (est["entregues"] + [{"id": ident, "ts": agora.timestamp(), "canal": canal,
                                              "resumo": resumo, "texto": texto, "itens": itens}])[-40:]
    if not resumo:
        est["chamadas"] = [t for t in est["chamadas"] if agora.timestamp() - t < 2 * 86400] \
            + [agora.timestamp()]
    print(f"[NOVIDADES] {'resumo' if resumo else 'novidade'} entregue por {canal}: "
          f"{len(itens)} item(ns)", flush=True)
    return canal


def ciclo(agora: Optional[datetime] = None, *, http=None, llm=None, pc=None, discord=None,
          entregar=None, falar=None, coletar_agora: bool = True) -> dict:
    agora = agora or datetime.now()
    ts = agora.timestamp()
    with _lock:
        cfg = carregar_config()
        est = _estado()
        temas = [t for t in cfg["temas"] if t.get("ativo", True)]
        novos = []
        if coletar_agora:
            versoes = est.setdefault("versoes", {})
            for tema in temas:
                tid = tema.get("id", "")
                conhecida = versoes.get(tid) or VERSAO_OFICIAL_PADRAO.get(tid)
                coletados = coletar(tema, ts, http, versao_conhecida=tuple(conhecida) if conhecida else None)
                vista = versao_oficial(coletados) if _usa_versao(tema) else None
                if vista and (not conhecida or vista > tuple(conhecida)):
                    versoes[tid] = list(vista)
                if _usa_modelos(tema):
                    coletados = filtrar_modelos_velhos(est, coletados, ts)
                novos += [i for i in coletados if i["id"] not in est["vistos"]]
            # O que já estava na fila antes de uma versão nova sair também fica velho.
            def _piso_tema(tid):
                v = versoes.get(tid) or VERSAO_OFICIAL_PADRAO.get(tid)
                return _piso(tuple(v)) if v else None
            est["fila"] = [i for i in est["fila"]
                           if not _versao_velha(i.get("titulo", ""), _piso_tema(i.get("tema", "")))]
            # Modelo que já foi avisado (ou envelheceu esperando) sai da fila também.
            reg_modelos = _registro_modelos(est)
            est["fila"] = [i for i in est["fila"]
                           if i.get("tema") != TEMA_IA_MODELOS["id"]
                           or not _modelo_velho(i.get("titulo", ""), reg_modelos, ts)]
            for item in novos:
                est["vistos"][item["id"]] = ts
            try:  # leaks e posts oficiais de Genshin entram na biblioteca de lore (sem modelo)
                import lore_genshin
                if lore_genshin.na_oracle() and novos:
                    lore_genshin.registrar_novidades(novos)
            except Exception as erro:  # noqa: BLE001 - lore é bônus, o vigia segue
                print(f"[LORE] novidades não registradas: {erro}", flush=True)
            est["vistos"] = dict(sorted(est["vistos"].items(), key=lambda kv: kv[1])[-3000:])
            # Só 40 vão pro modelo: fonte oficial passa na frente pra nunca ficar de fora.
            novos.sort(key=lambda i: "oficial" not in str(i.get("fonte", "")).lower())
            limite_resumo = int(cfg.get("nota_resumo", 5))
            for item in avaliar(novos[:40], temas, llm):
                if item["nota"] >= limite_resumo:
                    est["fila"].append(dict(item, achado=ts))
        est["fila"] = filtrar_marcos(est, est["fila"])
        ctx = contexto(pc, discord)
        registrar_amostra(est, agora, bool(ctx.get("presente")))
        try:
            import rotina
            if rotina.na_oracle():
                rotina.registrar_estado(ctx, agora)
                rotina.no_ciclo(ctx, agora, llm=llm)
                _bom_dia(ctx, agora, entregar, falar, est)
        except Exception as erro:  # noqa: BLE001 - rotina é melhoria, o vigia segue
            print(f"[NOVIDADES] rotina não registrada: {erro}")
        try:
            import rotina
            if rotina.na_oracle() and entregar is None:
                import iniciativas
                r = iniciativas.ciclo(ctx, agora, cfg=cfg)
                if r.get("motivo") and not r.get("entregue"):
                    print(f"[INICIATIVA] fiquei quieta: {r['motivo']}", flush=True)
        except Exception as erro:  # noqa: BLE001 - iniciativa é bônus, o vigia segue
            print(f"[INICIATIVA] falhou: {type(erro).__name__}: {erro}", flush=True)
        try:  # monta a biblioteca se não existe e reindexa quando sai versão nova
            import lore_genshin
            if lore_genshin.na_oracle() and coletar_agora and http is None:
                lore_genshin.no_ciclo(ts)
        except Exception as erro:  # noqa: BLE001
            print(f"[LORE] checagem falhou: {type(erro).__name__}: {erro}", flush=True)
        nota_chamar = int(cfg.get("nota_chamar", 8))
        for item in est["fila"]:
            if not item.get("so_resumo") and ts - item.get("achado", ts) > ESPERA_MAX_S:
                item["so_resumo"] = True
        candidatos = sorted((i for i in est["fila"] if not i.get("so_resumo")
                             and (i["nota"] >= nota_chamar or i.get("urgente"))),
                            key=lambda i: (not i.get("urgente"), -i["nota"]))
        resultado = {"novos": len(novos), "fila": len(est["fila"]), "entregue": "", "motivo": ""}
        if candidatos:
            urgente = any(i.get("urgente") for i in candidatos)
            acao, motivo = decidir(ctx, cfg, est, agora, urgente=urgente)
            resultado["motivo"] = motivo
            if acao == "agora":
                resultado["entregue"] = _entregar(est, candidatos[:MAX_POR_CHAMADA], False, agora,
                                                  entregar, falar, ctx)
            elif acao == "resumo":
                for item in candidatos:
                    item["so_resumo"] = True
        hoje = agora.strftime("%Y-%m-%d")
        if (not resultado["entregue"] and est["fila"] and est["resumo_dia"] != hoje
                and agora.hour * 60 + agora.minute >= _min(cfg.get("resumo_hora", "21:00"))):
            acao, motivo = decidir(ctx, cfg, est, agora, urgente=False, resumo=True)
            if acao == "agora":
                itens = sorted(est["fila"], key=lambda i: -i["nota"])[:6]
                resultado["entregue"] = _entregar(est, itens, True, agora, entregar, falar, ctx)
                est["fila"] = []
                est["resumo_dia"] = hoje
            else:
                resultado["motivo"] = resultado["motivo"] or motivo
        est["ultimo_ciclo"] = ts
        _gravar_json(ARQ_ESTADO, est)
        return resultado


def retorno(ident: str, atendeu: bool, agora: Optional[datetime] = None) -> dict:
    """O celular conta se ele atendeu. Ignorado volta pro resumo; os dois ensinam a rotina."""
    if str(ident).startswith("ini-"):
        import iniciativas
        with _lock:
            est = _estado()
            registrar_amostra(est, agora or datetime.now(), atendeu)
            _gravar_json(ARQ_ESTADO, est)
        return iniciativas.retorno(ident, atendeu, agora)
    return _retorno(ident, atendeu, agora)


def _bom_dia(ctx: dict, agora: datetime, entregar, falar, est: dict) -> str:
    """Ele acabou de acordar: um bom dia curto com o sono, o diário de ontem e o que tá guardado."""
    import rotina
    dados = rotina.bom_dia_pendente(ctx, agora)
    if not dados:
        return ""
    guardadas = sorted(est.get("fila", []), key=lambda i: -i.get("nota", 0))[:3]
    if guardadas:
        dados += "\nNovidades guardadas pra ele: " + "; ".join(
            f"[{i['tema_nome']}] {i.get('resumo') or i['titulo']}" for i in guardadas)
    rotina.marcar_bom_dia(agora)  # antes de entregar: falha não vira bom dia repetido a cada ciclo
    if falar is None:
        def falar(d):
            import modelo
            return modelo.aviso_natural(d, tipo="bom dia da Emily, que acompanha a rotina dele; curto, "
                                        "comente o sono e termine puxando conversa")
    try:
        texto = (falar(dados) or "").strip()
    except Exception:  # noqa: BLE001
        texto = ""
    texto = texto or "Bom dia, Vitor. Acordou, finalmente."
    ident = "bomdia-" + agora.strftime("%Y%m%d")
    item = {"id": ident, "tema_nome": "bom dia", "titulo": "Bom dia da Emily", "link": "",
            "fonte": "Emily", "nota": 0}
    if entregar is not None:
        canal = entregar([item], texto, False, ident)
    elif ctx.get("windows"):
        canal = "discord" if _dm_discord(texto, []) else ""
    else:
        ok, _ = _avisar_pc("Bom dia da Emily", texto, [])
        canal = "pc" if ok else ""
    if not canal:
        _chamar_celular(ident, "Bom dia, Vitor! Acordou, é? Vem cá.", texto)
        canal = "celular"
    print(f"[NOVIDADES] bom dia entregue por {canal}", flush=True)
    return canal


def _retorno(ident: str, atendeu: bool, agora: Optional[datetime] = None) -> dict:
    """O celular conta se ele atendeu. Ignorado volta pro resumo; os dois ensinam a rotina."""
    agora = agora or datetime.now()
    with _lock:
        est = _estado()
        entrega = next((e for e in est["entregues"] if e["id"] == ident), None)
        registrar_amostra(est, agora, atendeu)
        if entrega is not None and not atendeu and not entrega.get("resumo"):
            ids = {i["id"] for i in est["fila"]}
            est["fila"] += [dict(i, so_resumo=True) for i in entrega["itens"] if i["id"] not in ids]
        _gravar_json(ARQ_ESTADO, est)
    return {"ok": True}


def iniciar(intervalo: float = INTERVALO_S) -> None:
    global _iniciado
    if _iniciado:
        return
    _iniciado = True

    def laco():
        time.sleep(60)  # deixa o bot e o modelo subirem
        while True:
            try:
                r = ciclo()
                print(f"[NOVIDADES] ciclo: {r}", flush=True)
            except Exception as erro:  # noqa: BLE001 - o vigia nunca cai
                print(f"[NOVIDADES] ciclo falhou: {type(erro).__name__}: {erro}", flush=True)
            time.sleep(intervalo)

    threading.Thread(target=laco, name="novidades", daemon=True).start()


# ── Configuração pelo chat ───────────────────────────────────────────

def _id_tema(nome: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _normalizar(nome)).strip("-")[:40] or "tema"


def _achar_tema(cfg: dict, nome: str) -> Optional[dict]:
    alvo = _id_tema(nome)
    return next((t for t in cfg["temas"] if t["id"] == alvo or alvo in t["id"]
                 or alvo in _id_tema(t["nome"])), None)


def _dias(texto: str) -> list[int]:
    # Aqui o hífen importa ("seg-sex"), então não dá pra usar _normalizar, que apaga ele.
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9 ,-]+", " ", t).strip().replace(" a ", "-")
    if not t or t in {"todos", "todo dia", "todos os dias"}:
        return list(range(7))
    if "util" in t:
        return list(range(5))
    if "fim de semana" in t or t == "fds":
        return [5, 6]
    m = re.fullmatch(r"([a-z]{3})\w*\s*-\s*([a-z]{3})\w*", t)
    if m and m.group(1) in DIAS and m.group(2) in DIAS:
        a, b = DIAS[m.group(1)], DIAS[m.group(2)]
        return list(range(a, b + 1)) if a <= b else list(range(a, 7)) + list(range(0, b + 1))
    dias = sorted({DIAS[p[:3]] for p in re.split(r"[ ,e]+", t) if p[:3] in DIAS})
    if not dias:
        raise NovidadesErro(f"Não entendi os dias '{texto}'. Use 'seg-sex', 'fim de semana' ou 'seg, qua'.")
    return dias


def _descrever(cfg: dict, est: dict) -> str:
    agora = datetime.now()
    temas = "; ".join(f"{t['nome']}{'' if t.get('ativo', True) else ' (pausado)'}" for t in cfg["temas"]) or "nenhum"
    silencio = cfg.get("silencio") or {}
    ocupado = "; ".join(f"{j.get('motivo', 'ocupado')} {j['inicio']}-{j['fim']}" for j in cfg.get("ocupado", [])) or "nenhum"
    aprendido = acordar_aprendido(est, agora)
    inicio = agora.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    hoje = len([t for t in est.get("chamadas", []) if t >= inicio])
    return (f"Temas: {temas}. Até {cfg['max_por_dia']} chamadas por dia (hoje: {hoje}), com "
            f"{cfg['intervalo_min']} min entre elas; urgente fura o limite. Silêncio "
            f"{silencio.get('inicio')}-{silencio.get('fim')}, acordar {cfg.get('acordar')}"
            f"{f' (aprendido: {aprendido})' if aprendido else ''}, resumo às {cfg['resumo_hora']}. "
            f"Ocupado: {ocupado}. Guardadas pro resumo: {len(est.get('fila', []))}.")


def configurar(dados: dict) -> dict:
    acao = str(dados.get("acao") or "status")
    with _lock:
        cfg = carregar_config()
        est = _estado()
        if acao == "status":
            return {"ok": True, "mensagem": _descrever(cfg, est)}
        if acao == "recentes":
            ultimas = est["entregues"][-5:]
            if not ultimas:
                return {"ok": True, "mensagem": "Ainda não contei nenhuma novidade."}
            linhas = [f"{datetime.fromtimestamp(e['ts']):%d/%m %H:%M} ({e['canal']}): "
                      + "; ".join(i["titulo"] for i in e["itens"]) for e in ultimas]
            fila = [i["titulo"] for i in est["fila"][:8]]
            return {"ok": True, "mensagem": "Últimas: " + " | ".join(linhas)
                    + (" | Guardadas: " + "; ".join(fila) if fila else "")}
        if acao == "adicionar_tema":
            nome = str(dados.get("nome") or "").strip()
            if not nome:
                raise NovidadesErro("Qual o nome do tema?")
            consultas = [str(c).strip() for c in (dados.get("consultas") or []) if str(c).strip()][:6] or [nome]
            tema = _achar_tema(cfg, nome)
            if tema is None:
                if len(cfg["temas"]) >= 15:
                    raise NovidadesErro("Já tem 15 temas. Tira algum antes.")
                tema = {"id": _id_tema(nome), "nome": nome, "feeds": [], "ativo": True}
                cfg["temas"].append(tema)
            tema.update(nome=nome, consultas=consultas, ativo=True,
                        descricao=str(dados.get("descricao") or tema.get("descricao") or nome)[:300])
            feeds = [str(f) for f in (dados.get("feeds") or []) if str(f).startswith("https://")][:4]
            if feeds:
                tema["feeds"] = feeds
            salvar_config(cfg)
            return {"ok": True, "mensagem": f"Tema '{nome}' salvo. Busco por: {', '.join(consultas)}."}
        if acao in {"remover_tema", "pausar_tema"}:
            tema = _achar_tema(cfg, str(dados.get("nome") or ""))
            if tema is None:
                raise NovidadesErro("Não achei esse tema.")
            if acao == "remover_tema":
                cfg["temas"].remove(tema)
            else:
                tema["ativo"] = False
            salvar_config(cfg)
            return {"ok": True, "mensagem": f"Tema '{tema['nome']}' {'removido' if acao == 'remover_tema' else 'pausado'}."}
        if acao == "ajustar":
            mudou = []
            for campo in ("max_por_dia", "intervalo_min"):
                if dados.get(campo) not in (None, ""):
                    valor = int(dados[campo])
                    if not 0 <= valor <= (20 if campo == "max_por_dia" else 1440):
                        raise NovidadesErro(f"Valor fora do limite pra {campo}.")
                    cfg[campo] = valor
                    mudou.append(campo)
            for campo, destino in (("silencio_inicio", ("silencio", "inicio")),
                                   ("silencio_fim", ("silencio", "fim")),
                                   ("acordar", None), ("resumo_hora", None)):
                if dados.get(campo):
                    _min(dados[campo])
                    if destino:
                        cfg.setdefault("silencio", {})[destino[1]] = str(dados[campo])
                    else:
                        cfg[campo] = str(dados[campo])
                    mudou.append(campo)
            if not mudou:
                raise NovidadesErro("Faltou dizer o que ajustar.")
            salvar_config(cfg)
            return {"ok": True, "mensagem": "Ajustado. " + _descrever(cfg, est)}
        if acao == "ocupado_adicionar":
            _min(dados.get("inicio")), _min(dados.get("fim"))
            janela = {"dias": _dias(str(dados.get("dias") or "")), "inicio": str(dados["inicio"]),
                      "fim": str(dados["fim"]), "motivo": str(dados.get("motivo") or "ocupado")[:40]}
            cfg["ocupado"] = (cfg.get("ocupado", []) + [janela])[-12:]
            salvar_config(cfg)
            return {"ok": True, "mensagem": f"Anotado: {janela['motivo']} das {janela['inicio']} às "
                                            f"{janela['fim']}. Nesse horário só chamo se for urgente."}
        if acao == "ocupado_remover":
            alvo = _normalizar(str(dados.get("motivo") or ""))
            antes = len(cfg.get("ocupado", []))
            cfg["ocupado"] = [j for j in cfg.get("ocupado", []) if alvo not in _normalizar(j.get("motivo", ""))]
            if len(cfg["ocupado"]) == antes:
                raise NovidadesErro("Não achei esse horário ocupado.")
            salvar_config(cfg)
            return {"ok": True, "mensagem": "Tirei esse horário ocupado."}
    if acao == "verificar_agora":
        r = ciclo()
        msg = f"Olhei agora: {r['novos']} manchetes novas, {r['fila']} guardadas."
        if r["entregue"]:
            msg += f" Já entreguei pelo {r['entregue']}."
        elif r["motivo"]:
            msg += f" Não chamei porque {r['motivo']}."
        return {"ok": True, "mensagem": msg}
    raise NovidadesErro(f"Ação '{acao}' não existe.")
