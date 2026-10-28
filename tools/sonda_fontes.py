"""Sonda temporária: quais fontes de pesquisa respondem daqui e o que trazem.

Só leitura. As fontes grátis não usam chave. As da Brave usam a chave do .env
(cada chamada gasta 1 requisição da cota; são 3 no total) e nunca imprimem a chave.
"""
import json
import os
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) EmilyPesquisa/1.0"}


def provar(nome, url, *, headers=None, params=None, resumo=None):
    t0 = time.monotonic()
    try:
        r = requests.get(url, headers={**UA, **(headers or {})}, params=params, timeout=12)
        ms = (time.monotonic() - t0) * 1000
        extra = ""
        if r.ok and resumo:
            try:
                extra = resumo(r)
            except Exception as e:  # noqa: BLE001
                extra = f"(não li: {type(e).__name__})"
        print(f"{nome:28} HTTP {r.status_code} {ms:5.0f}ms {extra}"[:260])
    except Exception as e:  # noqa: BLE001
        print(f"{nome:28} FALHOU {type(e).__name__}: {str(e)[:80]}")


def itens_rss(r, n=3):
    import re
    titulos = re.findall(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", r.text)[1:n + 1]
    return " | ".join(t.strip()[:50] for t in titulos)


provar("Google Trends RSS (BR)", "https://trends.google.com/trending/rss",
       params={"geo": "BR"}, resumo=itens_rss)
provar("Google News RSS (busca)", "https://news.google.com/rss/search",
       params={"q": "RTX 5090 preço", "hl": "pt-BR", "gl": "BR", "ceid": "BR:pt-419"}, resumo=itens_rss)
provar("Reddit busca .json", "https://www.reddit.com/search.json",
       params={"q": "rtx 5090", "limit": 3, "sort": "relevance"},
       resumo=lambda r: " | ".join(c["data"]["title"][:45] for c in r.json()["data"]["children"]))
provar("Hacker News (Algolia)", "https://hn.algolia.com/api/v1/search",
       params={"query": "rtx 5090", "hitsPerPage": 3},
       resumo=lambda r: " | ".join((h.get("title") or "")[:45] for h in r.json()["hits"]))
provar("Wikipedia resumo (pt)", "https://pt.wikipedia.org/api/rest_v1/page/summary/Cruzeiro_Esporte_Clube",
       resumo=lambda r: r.json().get("extract", "")[:90])
provar("Wikipedia mais vistas (pt)",
       "https://wikimedia.org/api/rest_v1/metrics/pageviews/top/pt.wikipedia/all-access/2026/10/15",
       resumo=lambda r: " | ".join(a["article"] for a in r.json()["items"][0]["articles"][2:6]))
provar("GDELT notícias", "https://api.gdeltproject.org/api/v2/doc/doc",
       params={"query": "cruzeiro sourcelang:portuguese", "mode": "artlist", "maxrecords": 3, "format": "json"},
       resumo=lambda r: " | ".join(a["title"][:45] for a in r.json().get("articles", [])))
provar("YouTube RSS de canal", "https://www.youtube.com/feeds/videos.xml",
       params={"channel_id": "UC_x5XG1OV2P6uZZ5FSM9Ttw"}, resumo=itens_rss)
provar("YouTube oEmbed (vídeo)", "https://www.youtube.com/oembed",
       params={"url": "https://www.youtube.com/watch?v=Q-88qnPNWPI", "format": "json"},
       resumo=lambda r: f"{r.json().get('title','')[:50]} · {r.json().get('author_name','')}")
provar("Bluesky busca pública", "https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts",
       params={"q": "rtx 5090", "limit": 3},
       resumo=lambda r: " | ".join(p["record"].get("text", "")[:45].replace("\n", " ") for p in r.json().get("posts", [])))

print("\nyt-dlp instalado:", bool(__import__("shutil").which("yt-dlp")))
chave_yt = os.getenv("YOUTUBE_API_KEY") or os.getenv("GOOGLE_API_KEY")
print("Chave YouTube/Google no .env:", "sim" if chave_yt else "não")

chave = os.getenv("BRAVE_API_KEY", "")
if not chave:
    print("Sem BRAVE_API_KEY: pulei os testes da Brave.")
    sys.exit()
h = {"X-Subscription-Token": chave, "Accept": "application/json"}
base = "https://api.search.brave.com/res/v1/"
provar("Brave News", base + "news/search", headers=h,
       params={"q": "RTX 5090", "country": "BR", "search_lang": "pt-br", "count": 5, "freshness": "pw"},
       resumo=lambda r: f"{len(r.json().get('results', []))} notícias · " + " | ".join(
           f"{x.get('age','')} {x['title'][:35]}" for x in r.json().get("results", [])[:2]))
time.sleep(1.1)
provar("Brave Videos", base + "videos/search", headers=h,
       params={"q": "RTX 5090 review", "country": "BR", "count": 5},
       resumo=lambda r: f"{len(r.json().get('results', []))} vídeos · " + " | ".join(
           f"{(x.get('video') or {}).get('views','?')} views {x['title'][:30]}" for x in r.json().get("results", [])[:2]))
time.sleep(1.1)
provar("Brave Web (discussões/FAQ)", base + "web/search", headers=h,
       params={"q": "RTX 5090 vale a pena", "country": "BR", "search_lang": "pt-br", "count": 5,
               "result_filter": "web,discussions,faq,news,videos", "extra_snippets": "true"},
       resumo=lambda r: "blocos: " + ", ".join(k for k in ("web", "discussions", "faq", "news", "videos")
                                               if r.json().get(k)) +
       f" · extra_snippets: {sum(len(x.get('extra_snippets') or []) for x in r.json().get('web', {}).get('results', []))}")
