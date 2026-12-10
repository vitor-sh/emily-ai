"""
fontes_extras.py — fontes grátis que complementam a pesquisa da Brave.

Por que esse arquivo existe
───────────────────────────
A pesquisa da Emily só olhava a web pela Brave. Medido em 16/10/2026 a partir
deste PC (tools/sonda_fontes.py), estas fontes respondem sem chave e sem custo:

  - Google Trends RSS (BR)          o que está em alta agora
  - Google Notícias RSS             manchetes recentes de qualquer assunto, pt-BR
  - Wikipédia (busca + resumo)      fato de base, rápido e estável
  - Wikipédia "mais vistas"         o que as pessoas estão procurando no dia
  - Hacker News (Algolia)           discussão de tecnologia
  - YouTube via yt-dlp              busca de vídeos e detalhes reais (views,
                                    data, canal, descrição) sem API

Ficaram de fora: Reddit e Bluesky (403 sem conta), GDELT (429 instável). A
YouTube Data API oficial entra se houver YOUTUBE_API_KEY no .env; a chave do
Firebase dos apps não serve (a API está desligada naquele projeto).

Cada função devolve uma lista de fontes no mesmo formato do pesquisa.py
({url, titulo, conteudo, origem, data}) e nunca levanta: fonte grátis que
falha é só uma fonte a menos.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Dict, List, Optional
from urllib.parse import quote
from xml.etree import ElementTree

import requests

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) EmilyPesquisa/1.0 (+assistente pessoal)"}
TIMEOUT = (4, 8)
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "")


def _log(msg: str) -> None:
    print(f"[FONTES] {msg}")


def _get(url: str, **params):
    return requests.get(url, params=params or None, headers=UA, timeout=TIMEOUT)


def _sem_tags(texto: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", texto or ""))).strip()


def _data_iso(valor) -> str:
    """Data legível 'AAAA-MM-DD' a partir de RFC 822, ISO ou epoch."""
    if not valor:
        return ""
    try:
        if isinstance(valor, (int, float)):
            return datetime.fromtimestamp(valor, timezone.utc).strftime("%Y-%m-%d")
        texto = str(valor).strip()
        if re.fullmatch(r"\d{8}", texto):
            return f"{texto[:4]}-{texto[4:6]}-{texto[6:]}"
        if re.match(r"\d{4}-\d{2}-\d{2}", texto):
            return texto[:10]
        return parsedate_to_datetime(texto).strftime("%Y-%m-%d")
    except (ValueError, TypeError, OverflowError):
        return ""


def _fonte(url: str, titulo: str, conteudo: str, origem: str, data: str = "") -> dict:
    return {"url": url, "titulo": titulo.strip()[:200], "conteudo": conteudo.strip(),
            "origem": origem, "data": data}


# ═════════════════════════════════════════════════════════════════
# TENDÊNCIAS E NOTÍCIAS
# ═════════════════════════════════════════════════════════════════

_NS_HT = "{https://trends.google.com/trending/rss}"


def tendencias_google(geo: str = "BR", limite: int = 15) -> List[dict]:
    """O que está em alta no Google agora, com volume aproximado e notícias ligadas."""
    try:
        r = _get("https://trends.google.com/trending/rss", geo=geo)
        r.raise_for_status()
        raiz = ElementTree.fromstring(r.content)
    except (requests.RequestException, ElementTree.ParseError) as e:
        _log(f"Google Trends indisponível: {e}")
        return []
    saida = []
    for item in raiz.iter("item"):
        titulo = (item.findtext("title") or "").strip()
        if not titulo:
            continue
        volume = (item.findtext(f"{_NS_HT}approx_traffic") or "").strip()
        noticias = []
        for n in item.findall(f"{_NS_HT}news_item"):
            t = _sem_tags(n.findtext(f"{_NS_HT}news_item_title") or "")
            fonte = (n.findtext(f"{_NS_HT}news_item_source") or "").strip()
            if t:
                noticias.append(f"{t} ({fonte})" if fonte else t)
        conteudo = (f"Em alta no Google ({geo}) agora" + (f", cerca de {volume} buscas" if volume else "")
                    + ". " + (" · ".join(noticias[:3]) if noticias else ""))
        link = next((n.findtext(f"{_NS_HT}news_item_url") for n in item.findall(f"{_NS_HT}news_item")
                     if n.findtext(f"{_NS_HT}news_item_url")), "")
        saida.append(_fonte(link or f"https://trends.google.com/trending?geo={geo}",
                            titulo, conteudo, "Google Trends (em alta)",
                            _data_iso(item.findtext("pubDate"))))
        if len(saida) >= limite:
            break
    return saida


def noticias_google(consulta: str, limite: int = 8, dias: int = 0) -> List[dict]:
    """Manchetes recentes do Google Notícias (pt-BR). `dias` restringe a recência."""
    q = consulta + (f" when:{dias}d" if dias else "")
    try:
        r = _get("https://news.google.com/rss/search", q=q, hl="pt-BR", gl="BR", ceid="BR:pt-419")
        r.raise_for_status()
        raiz = ElementTree.fromstring(r.content)
    except (requests.RequestException, ElementTree.ParseError) as e:
        _log(f"Google Notícias indisponível: {e}")
        return []
    saida = []
    for item in raiz.iter("item"):
        titulo = _sem_tags(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        if not titulo or not link:
            continue
        veiculo = (item.findtext("source") or "").strip()
        # A descrição do Google Notícias costuma repetir a manchete e listar
        # coberturas do mesmo fato em outros veículos: isso é sinal de
        # confirmação independente.
        desc = _sem_tags(item.findtext("description") or "")
        conteudo = f"Manchete ({veiculo or 'veículo não informado'}): {titulo}."
        if desc and desc != titulo:
            conteudo += f" Coberturas relacionadas: {desc[:500]}"
        saida.append(_fonte(link, titulo, conteudo, f"Google Notícias · {veiculo}".strip(" ·"),
                            _data_iso(item.findtext("pubDate"))))
        if len(saida) >= limite:
            break
    return saida


# ═════════════════════════════════════════════════════════════════
# WIKIPÉDIA
# ═════════════════════════════════════════════════════════════════

def wikipedia(consulta: str, limite: int = 2, idioma: str = "pt") -> List[dict]:
    """Resumo dos artigos mais relevantes. Bom pra fato de base, não pra notícia."""
    base = f"https://{idioma}.wikipedia.org"
    try:
        r = _get(base + "/w/api.php", action="query", list="search", srsearch=consulta,
                 srlimit=limite, format="json", utf8=1)
        r.raise_for_status()
        titulos = [h["title"] for h in r.json().get("query", {}).get("search", [])]
    except (requests.RequestException, ValueError, KeyError) as e:
        _log(f"Wikipédia (busca) indisponível: {e}")
        return []
    saida = []
    for titulo in titulos:
        try:
            s = _get(base + "/api/rest_v1/page/summary/" + quote(titulo.replace(" ", "_"), safe=""))
            if not s.ok:
                continue
            d = s.json()
        except (requests.RequestException, ValueError):
            continue
        extrato = (d.get("extract") or "").strip()
        if not extrato:
            continue
        url = (d.get("content_urls") or {}).get("desktop", {}).get("page") or base + "/wiki/" + quote(titulo)
        saida.append(_fonte(url, d.get("title") or titulo, extrato, f"Wikipédia ({idioma})",
                            _data_iso(d.get("timestamp"))))
    return saida


def wikipedia_mais_vistas(idioma: str = "pt", limite: int = 15) -> List[dict]:
    """Artigos mais lidos ontem: um termômetro do que as pessoas estão procurando."""
    ontem = datetime.now(timezone.utc) - timedelta(days=1)
    url = (f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top/{idioma}.wikipedia/"
           f"all-access/{ontem:%Y/%m/%d}")
    try:
        r = _get(url)
        r.raise_for_status()
        artigos = r.json()["items"][0]["articles"]
    except (requests.RequestException, ValueError, KeyError, IndexError) as e:
        _log(f"Wikipédia mais vistas indisponível: {e}")
        return []
    saida = []
    for a in artigos:
        nome = a.get("article", "")
        if not nome or ":" in nome or nome in {"Main_Page", "Wikipédia:Página_principal"}:
            continue
        saida.append(_fonte(f"https://{idioma}.wikipedia.org/wiki/{quote(nome)}", nome.replace("_", " "),
                            f"{a.get('views', 0)} visualizações na Wikipédia em {ontem:%d/%m}.",
                            "Wikipédia (mais vistas)", f"{ontem:%Y-%m-%d}"))
        if len(saida) >= limite:
            break
    return saida


# ═════════════════════════════════════════════════════════════════
# BUSCA DO KIRO (gateway local, Windows)
# ═════════════════════════════════════════════════════════════════

_KIRO_URL = os.getenv("EMILY_KIRO_BUSCA_URL", "http://127.0.0.1:20135/v1/messages")


def _chave_kiro() -> str:
    chave = os.getenv("EMILY_KIRO_GATEWAY_KEY", "")
    if chave or os.name != "nt":
        return chave
    try:
        from dotenv import dotenv_values
        local = os.getenv("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local")
        return dotenv_values(os.path.join(local, "Emily", "KiroGateway", ".env")).get(
            "PROXY_API_KEY") or ""
    except Exception:  # noqa: BLE001 - fonte grátis nunca derruba a pesquisa
        return ""


def kiro_busca(consulta: str, limite: int = 10) -> List[dict]:
    """Links da busca do Kiro, de graça. Traz muitos sites com trechos curtos.

    Usa o web_search nativo do gateway, que chama a busca direto, sem gastar uma
    resposta do modelo. Os trechos são curtos (uma ou duas frases), por isso o
    pipeline lê depois as páginas mais relevantes (_enriquecer_via_http).
    """
    chave = _chave_kiro()
    if not chave:
        return []
    try:
        r = requests.post(_KIRO_URL, timeout=(3, 12), headers={
            "x-api-key": chave, "anthropic-version": "2023-06-01",
            "content-type": "application/json"}, json={
            "model": "kr/claude-haiku-4.5", "max_tokens": 1024,
            "tools": [{"type": "web_search_20250305", "name": "web_search"}],
            "messages": [{"role": "user", "content": consulta[:400]}]})
        r.raise_for_status()
        blocos = r.json().get("content") or []
    except (requests.RequestException, ValueError) as e:
        _log(f"Kiro (busca) indisponível: {e}")
        return []
    saida = []
    for bloco in blocos:
        if bloco.get("type") != "web_search_tool_result":
            continue
        for item in bloco.get("content") or []:
            url = str(item.get("url") or "")
            if not url.startswith(("http://", "https://")):
                continue
            idade = str(item.get("page_age") or "")
            saida.append(_fonte(url, str(item.get("title") or url),
                                str(item.get("encrypted_content") or item.get("snippet") or ""),
                                "Kiro", "" if idade in ("", "None") else idade))
            if len(saida) >= limite:
                return saida
    return saida


# ═════════════════════════════════════════════════════════════════
# HACKER NEWS
# ═════════════════════════════════════════════════════════════════

def hacker_news(consulta: str, limite: int = 4) -> List[dict]:
    try:
        r = _get("https://hn.algolia.com/api/v1/search", query=consulta, hitsPerPage=limite,
                 tags="story")
        r.raise_for_status()
        hits = r.json().get("hits", [])
    except (requests.RequestException, ValueError) as e:
        _log(f"Hacker News indisponível: {e}")
        return []
    saida = []
    for h in hits:
        titulo = h.get("title") or ""
        if not titulo:
            continue
        discussao = f"https://news.ycombinator.com/item?id={h.get('objectID')}"
        conteudo = (f"Discussão no Hacker News: {h.get('points', 0)} pontos, "
                    f"{h.get('num_comments', 0)} comentários. Link original: {h.get('url') or discussao}")
        saida.append(_fonte(discussao, titulo, conteudo, "Hacker News",
                            _data_iso(h.get("created_at"))))
    return saida


# ═════════════════════════════════════════════════════════════════
# YOUTUBE
# ═════════════════════════════════════════════════════════════════

def _yt_dlp() -> Optional[str]:
    return shutil.which("yt-dlp")


def _rodar_yt_dlp(args: List[str], timeout: float = 25) -> List[dict]:
    exe = _yt_dlp()
    if not exe:
        return []
    try:
        r = subprocess.run([exe, "--no-warnings", "--skip-download", "--dump-json", *args],
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        _log(f"yt-dlp falhou: {e}")
        return []
    saida = []
    for linha in r.stdout.splitlines():
        try:
            saida.append(json.loads(linha))
        except ValueError:
            continue
    return saida


def _numero(n) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "?"
    for limite, sufixo in ((1_000_000_000, " bi"), (1_000_000, " mi"), (1_000, " mil")):
        if n >= limite:
            return f"{n / limite:.1f}".rstrip("0").rstrip(".") + sufixo
    return str(n)


def _fonte_de_video(d: dict, origem: str) -> Optional[dict]:
    vid = d.get("id") or ""
    if not vid:
        return None
    url = d.get("webpage_url") or f"https://www.youtube.com/watch?v={vid}"
    data = _data_iso(d.get("upload_date") or d.get("timestamp"))
    partes = [f"Vídeo de {d.get('channel') or d.get('uploader') or 'canal desconhecido'}"
              + (" (canal verificado)" if d.get("channel_is_verified") else "")]
    if d.get("view_count") is not None:
        partes.append(f"{_numero(d.get('view_count'))} visualizações")
    if d.get("like_count") is not None:
        partes.append(f"{_numero(d.get('like_count'))} curtidas")
    if d.get("comment_count") is not None:
        partes.append(f"{_numero(d.get('comment_count'))} comentários")
    if d.get("duration"):
        partes.append(f"duração {int(d['duration']) // 60} min")
    if data:
        partes.append(f"publicado em {data}")
    # Vídeo de música: o YouTube informa artista, álbum e lançamento, que é
    # exatamente o que se pergunta ("quem fez essa música e quando saiu").
    if d.get("track") or d.get("artist"):
        musica = [f"faixa '{d.get('track') or d.get('title')}'"]
        if d.get("artist"):
            musica.append(f"artista {d['artist']}")
        if d.get("album"):
            musica.append(f"álbum '{d['album']}'")
        lancamento = _data_iso(d.get("release_date")) or (str(d["release_year"]) if d.get("release_year") else "")
        if lancamento:
            musica.append(f"lançada em {lancamento}")
        partes.append("dados da música: " + ", ".join(musica))
    conteudo = ", ".join(partes) + "."
    descricao = (d.get("description") or "").strip()
    if descricao:
        conteudo += " Descrição: " + re.sub(r"\s+", " ", descricao)[:900]
    return _fonte(url, d.get("title") or vid, conteudo, origem, data)


def youtube_buscar(consulta: str, limite: int = 5) -> List[dict]:
    """
    Vídeos sobre o assunto, com visualizações, canal e data reais.

    Com YOUTUBE_API_KEY usa a API oficial (search.list conta 1 das 100 buscas
    grátis do dia + videos.list 1 unidade). Sem chave, yt-dlp (grátis, mas
    pode quebrar se o YouTube mudar o site).
    """
    if YOUTUBE_API_KEY:
        api = _youtube_api_buscar(consulta, limite)
        if api:
            return api
    itens = _rodar_yt_dlp([f"ytsearch{limite}:{consulta}"], timeout=35)
    return [f for f in (_fonte_de_video(d, "YouTube (yt-dlp)") for d in itens) if f]


def youtube_video(url: str) -> List[dict]:
    """Detalhes de um vídeo específico (para confirmar quem disse o quê e quando)."""
    itens = _rodar_yt_dlp([url], timeout=25)
    return [f for f in (_fonte_de_video(d, "YouTube (yt-dlp)") for d in itens[:1]) if f]


def _youtube_api_buscar(consulta: str, limite: int) -> List[dict]:
    base = "https://www.googleapis.com/youtube/v3/"
    try:
        r = requests.get(base + "search", params={
            "part": "snippet", "q": consulta, "type": "video", "maxResults": limite,
            "regionCode": "BR", "relevanceLanguage": "pt", "key": YOUTUBE_API_KEY}, timeout=TIMEOUT)
        if not r.ok:
            _log(f"YouTube API search HTTP {r.status_code}: caindo no yt-dlp")
            return []
        ids = [i["id"]["videoId"] for i in r.json().get("items", []) if i.get("id", {}).get("videoId")]
        if not ids:
            return []
        v = requests.get(base + "videos", params={
            "part": "snippet,statistics,contentDetails", "id": ",".join(ids),
            "key": YOUTUBE_API_KEY}, timeout=TIMEOUT)
        v.raise_for_status()
    except (requests.RequestException, ValueError, KeyError) as e:
        _log(f"YouTube API falhou: {e}")
        return []
    saida = []
    for item in v.json().get("items", []):
        sn, st = item.get("snippet", {}), item.get("statistics", {})
        saida.append(_fonte_de_video({
            "id": item.get("id"), "title": sn.get("title"), "channel": sn.get("channelTitle"),
            "description": sn.get("description"), "timestamp": None,
            "upload_date": (sn.get("publishedAt") or "")[:10].replace("-", ""),
            "view_count": st.get("viewCount"), "like_count": st.get("likeCount"),
            "comment_count": st.get("commentCount"),
        }, "YouTube (API oficial)"))
    return [f for f in saida if f]


# ═════════════════════════════════════════════════════════════════
# EM PARALELO, COM TETO DE TEMPO
# ═════════════════════════════════════════════════════════════════

def coletar(tarefas: Dict[str, Callable[[], List[dict]]], prazo_s: float = 12.0) -> Dict[str, List[dict]]:
    """Roda as fontes ao mesmo tempo; o que não responder no prazo fica de fora."""
    if not tarefas:
        return {}
    inicio = time.monotonic()
    pool = ThreadPoolExecutor(max_workers=min(6, len(tarefas)))
    futuros = {pool.submit(fn): nome for nome, fn in tarefas.items()}
    feitos, pendentes = wait(futuros, timeout=prazo_s)
    pool.shutdown(wait=False, cancel_futures=True)
    saida: Dict[str, List[dict]] = {}
    for futuro in feitos:
        nome = futuros[futuro]
        try:
            saida[nome] = futuro.result() or []
        except Exception as e:  # noqa: BLE001 - fonte grátis nunca derruba a pesquisa
            _log(f"{nome} falhou: {e}")
            saida[nome] = []
    for futuro in pendentes:
        _log(f"{futuros[futuro]} passou de {prazo_s:.0f}s; ficou de fora")
    _log("coletado em %.1fs: %s" % (time.monotonic() - inicio,
                                    ", ".join(f"{k}={len(v)}" for k, v in saida.items())))
    return saida
