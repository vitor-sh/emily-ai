"""lore_genshin.py — biblioteca de lore do Genshin Impact da Emily (mora na Oracle).

Por que existe: pesquisar lore assunto por assunto deixa pontas soltas, porque a lore
fica espalhada em livros, descrições de item, cutscenes e falas. Aqui fica tudo num
índice local (SQLite FTS5) e cada pergunta puxa só os trechos relevantes, com fonte.

Fontes
──────
- Textos do jogo (datamine público DimbreathBot/AnimeGameData): Readable (livros,
  cartas, descrições longas), Subtitle (cutscenes) e as strings longas do TextMap.
  Inglês é o principal; português também é indexado.
- Wiki do Genshin (Fandom, pela API): páginas da categoria Lore e as páginas
  "<Personagem>/Lore" dos jogáveis.
- Leaks e notícias que o vigia de novidades coleta (r/Genshin_Impact_Leaks e canal
  oficial), sempre com o tipo separado.
- Caderno de teorias nosso, que também entra no índice como tipo "teoria".

Tipos (nunca misturados na resposta): jogo (cânone, texto do próprio jogo), wiki
(resumo da comunidade com referências ao jogo), oficial (post/vídeo oficial), leak, teoria.

Montar a biblioteca é a única parte pesada (download + índice) e roda uma vez em
segundo plano, sem modelo nenhum. Depois o vigia confere de tempos em tempos se o
datamine mudou (versão nova) e reindexa sozinho.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional

REPO = "DimbreathBot/AnimeGameData"
RAW = f"https://raw.githubusercontent.com/{REPO}/" + "{ref}/{path}"
API = f"https://api.github.com/repos/{REPO}"
WIKI = "https://genshin-impact.fandom.com/api.php"
WIKI_PAGINA = "https://genshin-impact.fandom.com/wiki/"
IDIOMAS = ("EN", "PT")
TEXTMAP_MIN = 220             # string do TextMap menor que isso é UI, nome ou fala solta
TRECHO = 1100                 # tamanho alvo de cada trecho indexado
CHECAR_VERSAO_S = 6 * 3600
DOWNLOADS_PARALELOS = 12
MIN_TRECHOS = 50              # menos que isso é download quebrado: mantém a biblioteca anterior
TIPOS = ("jogo", "wiki", "oficial", "leak", "teoria")
# Formato do índice. 2: trechos da wiki marcados com a versão do jogo (versoes.json).
# Biblioteca com formato diferente é remontada sozinha pelo vigia.
FORMATO = "2"
LIMITE_QUESTS_WIKI = 3000
_SECOES_VERSAO = {"personagens": ("new characters", "playable characters"), "quests": ("new quests",),
                  "areas": ("new areas",), "eventos": ("new events",)}
_QUESTS_GENERICAS = {"archon quest", "story quest", "world quest", "hangout event", "travelers' tales",
                     "event quest", "commission", "commissions", "daily commissions", "random quest"}
_TERMOS_COMUNS = {"Traveler", "Teyvat", "Archon", "Seven", "Vision"}
_RE_VERSAO = re.compile(r"(?<![\d.])(\d)\.(\d)(?![\d])")
_RE_LUNA = re.compile(r"\bluna\s+(viii|vii|vi|iv|v|iii|ii|i|ix|x)\b", re.I)
UA = {"User-Agent": "Emily-lore/1.0 (assistente pessoal; uso privado)"}

# Entidades fixas pra etiquetar trechos. Os personagens jogáveis entram da wiki.
ENTIDADES_BASE = [
    "Mondstadt", "Liyue", "Inazuma", "Sumeru", "Fontaine", "Natlan", "Snezhnaya",
    "Nod-Krai", "Khaenri'ah", "Celestia", "Teyvat", "Abyss", "Abyss Order", "Fatui",
    "Harbinger", "Tsaritsa", "Heavenly Principles", "Primordial One", "Second Who Came",
    "Sustainer of Heavenly Principles", "Descender", "Traveler", "Abyss Herald",
    "Shadows", "Seven", "Archon", "Archon War", "Cataclysm", "Irminsul", "Ley Line",
    "Vision", "Gnosis", "Delusion", "Hydro Dragon", "Dragon Sovereign", "Nibelung",
    "Remus", "Deshret", "Rhinedottir", "Gold", "Alberich", "Dainsleif", "Hexenzirkel",
    "Alice", "Barbatos", "Morax", "Rex Lapis", "Beelzebul", "Makoto", "Ei",
    "Buer", "Rukkhadevata", "Focalors", "Egeria", "Murata", "Xbalanque", "Pierro",
    "Il Dottore", "Arlecchino", "Columbina", "Capitano", "Sandrone", "Pantalone",
    "Scaramouche", "Wanderer", "Kairagi", "Moon", "Crimson Moon", "Moon Sisters",
    "Sinner", "Nine Pillars", "Eclipse Dynasty", "Deus Auri", "Phanes", "Nahida",
    "Ronova", "Istaroth", "Naberius", "Asmoday", "Skirk", "Surtalogi", "Varka",
]
ENTIDADES_PT = {"Celestia": "Celestia", "Abismo": "Abyss", "Ordem do Abismo": "Abyss Order",
                "Princípios Celestiais": "Heavenly Principles", "Cataclismo": "Cataclysm",
                "Visão": "Vision", "Lua Carmesim": "Crimson Moon", "Viajante": "Traveler",
                "Arconte": "Archon", "Guerra dos Arcontes": "Archon War"}

_lock = threading.RLock()
_construcao = {"rodando": False, "fase": "", "erro": "", "inicio": 0.0, "fim": 0.0}


class LoreErro(Exception):
    pass


# ── Arquivos ─────────────────────────────────────────────────────────

def pasta() -> Path:
    configurada = os.getenv("EMILY_LORE_DIR", "").strip()
    if configurada:
        p = Path(configurada).expanduser()
    else:
        import casa_inteligente as casa
        p = casa.pasta().parent / "lore"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _db_caminho() -> Path:
    return pasta() / "lore.sqlite"


def _conectar(caminho: Optional[Path] = None) -> sqlite3.Connection:
    con = sqlite3.connect(str(caminho or _db_caminho()), timeout=30)
    con.execute("CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT)")
    con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS trechos USING fts5("
                "texto, titulo, etiquetas, fonte UNINDEXED, tipo UNINDEXED, idioma UNINDEXED,"
                " link UNINDEXED, ts UNINDEXED, versao UNINDEXED,"
                " tokenize='unicode61 remove_diacritics 2')")
    return con


def _tem_coluna_versao(con) -> bool:
    """Biblioteca montada antes do formato 2 não tem a coluna (até o vigia remontar)."""
    try:
        return any(linha[1] == "versao" for linha in con.execute("PRAGMA table_info(trechos)"))
    except sqlite3.Error:
        return False


def _meta(con, chave, padrao=""):
    linha = con.execute("SELECT valor FROM meta WHERE chave=?", (chave,)).fetchone()
    return linha[0] if linha else padrao


def _set_meta(con, chave, valor):
    con.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (chave, str(valor)))


def _ler_json(nome: str, padrao):
    try:
        dados = json.loads((pasta() / nome).read_text(encoding="utf-8"))
        return dados if isinstance(dados, type(padrao)) else json.loads(json.dumps(padrao))
    except (OSError, ValueError):
        return json.loads(json.dumps(padrao))


def _gravar_json(nome: str, dados) -> None:
    destino = pasta() / nome
    fd, temp = tempfile.mkstemp(dir=str(destino.parent), prefix=".lore-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False)
        os.chmod(temp, 0o600)
        os.replace(temp, destino)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


# ── Limpeza de texto ─────────────────────────────────────────────────

def limpar_jogo(texto: str) -> str:
    """Tira a marcação do jogo: cores, apelido do jogador, variantes de gênero."""
    t = str(texto or "").replace("\\n", "\n")
    t = re.sub(r"#?\{M#([^}]*)\}\{F#[^}]*\}", r"\1", t)       # fala masc/fem: fica a primeira
    t = re.sub(r"\{NICKNAME\}", "Traveler", t)
    t = re.sub(r"\{[A-Z_#0-9]+[^}]*\}", "", t)
    t = re.sub(r"</?[a-zA-Z]+(=[^>]*)?>", "", t)
    t = t.lstrip("#")
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", t)).strip()


def limpar_srt(texto: str) -> str:
    linhas = []
    for linha in str(texto or "").splitlines():
        linha = linha.strip()
        if not linha or linha.isdigit() or "-->" in linha:
            continue
        linhas.append(limpar_jogo(linha))
    saida = []
    for linha in linhas:  # legenda repete linha quebrada; junta sem duplicar
        if not saida or saida[-1] != linha:
            saida.append(linha)
    return "\n".join(saida)


def limpar_wiki(texto: str) -> str:
    t = str(texto or "")
    t = re.sub(r"<ref[^>]*/>", "", t)
    t = re.sub(r"<ref[^>]*>.*?</ref>", "", t, flags=re.S)
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
    for _ in range(4):  # templates aninhados, de dentro pra fora
        novo = re.sub(r"\{\{[^{}]*\}\}", "", t)
        if novo == t:
            break
        t = novo
    t = re.sub(r"\{\|.*?\|\}", "", t, flags=re.S)          # tabelas
    t = re.sub(r"\[\[(?:File|Category|Image):[^\]]*\]\]", "", t)
    t = re.sub(r"\[\[([^\]|]*)\|([^\]]*)\]\]", r"\2", t)
    t = re.sub(r"\[\[([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"\[https?://\S+ ([^\]]*)\]", r"\1", t)
    t = re.sub(r"'{2,}", "", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"^=+\s*(.*?)\s*=+\s*$", r"\n\1:", t, flags=re.M)
    t = re.sub(r"^[*#:;]+\s*", "", t, flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def cortar(texto: str, tamanho: int = TRECHO) -> list[str]:
    """Corta em trechos por parágrafo, sem quebrar frase no meio quando dá."""
    blocos, atual = [], ""
    for par in re.split(r"\n\s*\n|\n", texto):
        par = par.strip()
        if not par:
            continue
        while len(par) > tamanho * 1.5:
            corte = par.rfind(". ", 0, tamanho)
            corte = corte + 1 if corte > tamanho // 3 else tamanho
            blocos.append((atual + "\n" + par[:corte]).strip() if atual else par[:corte].strip())
            atual, par = "", par[corte:].strip()
        if len(atual) + len(par) + 1 > tamanho and atual:
            blocos.append(atual.strip())
            atual = par
        else:
            atual = (atual + "\n" + par) if atual else par
    if atual.strip():
        blocos.append(atual.strip())
    return [b for b in blocos if len(b) >= 40]


# ── Etiquetas ────────────────────────────────────────────────────────

def _entidades() -> list[str]:
    extras = _ler_json("personagens.json", [])
    vistos, saida = set(), []
    for nome in ENTIDADES_BASE + [str(e) for e in extras]:
        chave = nome.lower()
        if nome and chave not in vistos:
            vistos.add(chave)
            saida.append(nome)
    return saida


def _compilar_entidades(entidades: list[str]):
    pares = [(e, e) for e in entidades] + list(ENTIDADES_PT.items())
    pares.sort(key=lambda p: -len(p[0]))
    return [(re.compile(r"(?<![\w'])" + re.escape(termo) + r"(?![\w'])"), alvo) for termo, alvo in pares]


def etiquetar(texto: str, padroes) -> str:
    achadas = []
    for padrao, alvo in padroes:
        if alvo not in achadas and padrao.search(texto):
            achadas.append(alvo)
        if len(achadas) >= 12:
            break
    return ", ".join(achadas)


# ── Rede ─────────────────────────────────────────────────────────────

def _http():
    import requests
    return requests


def _get(http, url, *, params=None, timeout=60, headers=None):
    h = dict(UA)
    if headers:
        h.update(headers)
    resp = http.get(url, params=params, timeout=timeout, headers=h)
    if getattr(resp, "status_code", 200) >= 400:
        raise LoreErro(f"HTTP {resp.status_code} em {url}")
    return resp


def _gh_headers() -> dict:
    try:
        import github_api
        token = getattr(github_api, "GITHUB_TOKEN", "") or ""
    except Exception:  # noqa: BLE001 - sem token: API pública, limite menor
        token = ""
    return {"Authorization": f"Bearer {token}"} if token else {}


def versao_remota(http=None) -> str:
    """SHA do último commit do datamine: muda quando sai versão/patch novo."""
    http = http or _http()
    dados = _get(http, f"{API}/commits", params={"per_page": 1}, timeout=20,
                 headers=_gh_headers()).json()
    if not isinstance(dados, list) or not dados:
        raise LoreErro("o GitHub não devolveu o último commit do datamine")
    return f"{dados[0]['sha']}|{dados[0].get('commit', {}).get('message', '')[:80]}"


def _arquivos_pasta(http, ref: str, caminho: str) -> list[str]:
    raiz = _get(http, f"{API}/contents/{caminho}", params={"ref": ref}, timeout=30,
                headers=_gh_headers()).json()
    saida = []
    for item in raiz if isinstance(raiz, list) else []:
        if item.get("name") in IDIOMAS and item.get("type") == "dir":
            arvore = _get(http, f"{API}/git/trees/{item['sha']}", timeout=60,
                          headers=_gh_headers()).json()
            saida += [f"{caminho}/{item['name']}/{x['path']}" for x in arvore.get("tree", [])
                      if x.get("type") == "blob"]
    return saida


def _titulo_arquivo(caminho: str) -> str:
    nome = Path(caminho).stem
    nome = re.sub(r"_(EN|PT)$", "", nome)
    nome = re.sub(r"^Cs_\d+_", "Cutscene ", nome)
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", nome).replace("_", " ").strip()


# ── Construção ───────────────────────────────────────────────────────

def _inserir(con, padroes, texto, titulo, fonte, tipo, idioma, link="", ts=None, versao="") -> int:
    n = 0
    for pedaco in cortar(texto):
        valores = (pedaco, titulo, etiquetar(titulo + "\n" + pedaco, padroes), fonte, tipo,
                   idioma, link, ts or time.time())
        try:
            con.execute("INSERT INTO trechos (texto,titulo,etiquetas,fonte,tipo,idioma,link,ts,versao) "
                        "VALUES (?,?,?,?,?,?,?,?,?)", valores + (versao or "",))
        except sqlite3.OperationalError:
            # Biblioteca antiga sem a coluna versao: grava sem ela até o vigia remontar.
            con.execute("INSERT INTO trechos (texto,titulo,etiquetas,fonte,tipo,idioma,link,ts) "
                        "VALUES (?,?,?,?,?,?,?,?)", valores)
        n += 1
    return n


# ── Versões do jogo (wiki: páginas Version/*) ───────────────────────

def _num_versao(texto) -> str:
    m = re.search(r"(?<![\d.])(\d)\.(\d)(?!\d)", str(texto or ""))
    return f"{m.group(1)}.{m.group(2)}" if m else ""


def versao_no_texto(texto: str) -> str:
    """Primeira versão citada (ex.: título de leak 'Dainsleif returns in 7.2')."""
    return _num_versao(texto)


def _links(linha: str) -> list[str]:
    linha = linha.split(" (", 1)[0]  # "(requires player to have [[Nefer]] ...)" não é conteúdo da versão
    saida = []
    for alvo in re.findall(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]", linha):
        alvo = alvo.strip()
        if (not alvo or re.match(r"(file|image|category|template):", alvo, re.I)
                or alvo.lower() in _QUESTS_GENERICAS or re.fullmatch(r"Chapter [IVXLC]+", alvo)):
            continue
        saida.append(alvo)
    return saida


def _sem_markup(texto: str) -> str:
    texto = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", str(texto or ""))
    return re.sub(r"<[^>]+>|\{\{[^}]*\}\}|'''?", "", texto).strip()


def ler_pagina_versao(titulo: str, conteudo: str) -> dict:
    """Extrai número, nome, data e o que entrou (personagens, quests, áreas, eventos)."""
    campos = {k.lower(): v for k, v in re.findall(r"^\|\s*(\w+)\s*=\s*(.*?)\s*$", conteudo, re.M)}
    numero = (_num_versao(campos.get("number")) or _num_versao(campos.get("version"))
              or _num_versao(titulo.split("/", 1)[-1]))
    sufixo = titulo.split("/", 1)[-1].strip()
    # Version/Gallery, CB1.0.0 e betas 0.x não são versões lançadas.
    if not numero or numero.startswith("0.") or not (re.fullmatch(r"\d\.\d", sufixo) or "luna" in sufixo.lower()):
        return {}
    info = {"numero": numero, "nome": _sem_markup(campos.get("version")) or numero, "pagina": titulo,
            "titulo": _sem_markup(campos.get("title")), "titulo2": _sem_markup(campos.get("title2")),
            "data": str(campos.get("date") or "")[:10]}
    for chave in _SECOES_VERSAO:
        info[chave] = []
    secao = None
    for linha in conteudo.split("\n"):
        s = linha.strip()
        if s.startswith((";", "==")):
            nome = re.sub(r"\[\[|\]\]", "", s.lstrip(";=").strip()).lower()
            secao = next((k for k, inicios in _SECOES_VERSAO.items() if nome.startswith(inicios)), None)
            continue
        if secao and s.startswith("*"):
            for alvo in _links(s):
                if alvo not in info[secao]:
                    info[secao].append(alvo)
    return info


def _coletar_versoes(http) -> dict:
    titulos, cont = [], {}
    for _ in range(5):
        params = {"action": "query", "list": "allpages", "apprefix": "Version/", "apnamespace": 0,
                  "aplimit": 500, "apfilterredir": "nonredirects", "format": "json", **cont}
        dados = _get(http, WIKI, params=params, timeout=30).json()
        titulos += [p["title"] for p in dados.get("query", {}).get("allpages", [])]
        cont = dados.get("continue") or {}
        if not cont:
            break
    versoes = {}
    for titulo, conteudo in _paginas_wiki(http, titulos):
        info = ler_pagina_versao(titulo, conteudo)
        if info and info["numero"] not in versoes:
            versoes[info["numero"]] = info
    return dict(sorted(versoes.items(), key=lambda kv: tuple(int(x) for x in kv[0].split("."))))


def _versao_por_pagina(versoes: dict) -> dict:
    """Página da wiki -> versão em que ela entrou (a primeira vence)."""
    mapa = {}
    for numero, v in versoes.items():
        for chave in ("quests", "eventos", "areas"):
            for titulo in v.get(chave, []):
                mapa.setdefault(titulo, numero)
        for personagem in v.get("personagens", []):
            mapa.setdefault(f"{personagem}/Lore", numero)
    return mapa


def _texto_versao(v: dict) -> str:
    nome = f"Version {v['numero']}" + (f" ({v['nome']})" if v.get("nome") and v["nome"] != v["numero"] else "")
    cab = nome + (f': "{v["titulo"]}"' if v.get("titulo") else "")
    if v.get("titulo2"):
        cab += f' / "{v["titulo2"]}"'
    if v.get("data"):
        cab += f", released {v['data']}"
    partes = [cab + f". Versão {v['numero']} do Genshin Impact."]
    for chave, rotulo in (("personagens", "New characters"), ("quests", "New quests"),
                          ("areas", "New areas"), ("eventos", "New events")):
        if v.get(chave):
            partes.append(f"{rotulo}: {', '.join(v[chave][:40])}.")
    return "\n".join(partes)


def _fase(texto: str) -> None:
    _construcao["fase"] = texto
    print(f"[LORE] {texto}", flush=True)


def _coletar_personagens(http) -> list[str]:
    nomes, cont = [], {}
    for _ in range(10):
        params = {"action": "query", "list": "categorymembers", "cmtitle": "Category:Playable Characters",
                  "cmlimit": 500, "cmnamespace": 0, "format": "json", **cont}
        dados = _get(http, WIKI, params=params, timeout=30).json()
        nomes += [m["title"] for m in dados.get("query", {}).get("categorymembers", [])]
        cont = dados.get("continue") or {}
        if not cont:
            break
    return [n for n in nomes if "/" not in n]


def _titulos_lore(http, limite: int = 1500) -> list[str]:
    titulos, cont = [], {}
    while len(titulos) < limite:
        params = {"action": "query", "list": "categorymembers", "cmtitle": "Category:Lore",
                  "cmlimit": 500, "cmnamespace": 0, "format": "json", **cont}
        dados = _get(http, WIKI, params=params, timeout=30).json()
        titulos += [m["title"] for m in dados.get("query", {}).get("categorymembers", [])]
        cont = dados.get("continue") or {}
        if not cont:
            break
    return titulos[:limite]


def _paginas_wiki(http, titulos: list[str]):
    """Conteúdo das páginas, 50 por pedido (limite da API do MediaWiki)."""
    for i in range(0, len(titulos), 50):
        params = {"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
                  "titles": "|".join(titulos[i:i + 50]), "format": "json", "formatversion": 2,
                  "redirects": 1}
        dados = _get(http, WIKI, params=params, timeout=60).json()
        consulta = dados.get("query", {})
        # Título pedido que era redirecionamento volta com o nome do destino: devolve o pedido,
        # senão a página perde a versão marcada pra ela.
        origem = {}
        for item in consulta.get("normalized", []) + consulta.get("redirects", []):
            origem[item.get("to")] = origem.get(item.get("from"), item.get("from"))
        for pagina in consulta.get("pages", []):
            revs = pagina.get("revisions") or []
            if pagina.get("missing") or not revs:
                continue
            yield (origem.get(pagina["title"], pagina["title"]),
                   revs[0].get("slots", {}).get("main", {}).get("content", ""))
        time.sleep(0.3)


def construir(http=None, *, versao: str = "", incluir_textmap: bool = True) -> dict:
    """Monta a biblioteca do zero num arquivo novo e troca pelo antigo no fim (sem índice pela metade)."""
    http = http or _http()
    versao = versao or versao_remota(http)
    ref = versao.split("|")[0]
    temp = pasta() / "lore.sqlite.novo"
    if temp.exists():
        temp.unlink()
    con = _conectar(temp)
    contagem = {t: 0 for t in TIPOS}
    try:
        _fase("lendo a lista de personagens da wiki")
        try:
            personagens = _coletar_personagens(http)
            if personagens:
                _gravar_json("personagens.json", personagens)
        except Exception as erro:  # noqa: BLE001 - etiqueta sem personagens ainda funciona
            print(f"[LORE] personagens da wiki falharam: {erro}", flush=True)
        padroes = _compilar_entidades(_entidades())

        for caminho_base in ("Readable", "Subtitle"):
            _fase(f"baixando {caminho_base} do jogo")
            caminhos = _arquivos_pasta(http, ref, caminho_base)

            def baixar(caminho):
                try:
                    return caminho, _get(http, RAW.format(ref=ref, path=caminho), timeout=30).text
                except Exception:  # noqa: BLE001 - um arquivo ruim não derruba o resto
                    return caminho, None

            # Milhares de arquivos pequenos: em série passa de meia hora, em paralelo são minutos.
            # O SQLite continua sendo escrito só por esta thread.
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=DOWNLOADS_PARALELOS) as pool:
                baixados = list(pool.map(baixar, caminhos))
            _fase(f"indexando {len(baixados)} arquivos de {caminho_base}")
            for caminho, bruto in baixados:
                if bruto is None:
                    continue
                idioma = caminho.split("/")[1].lower()
                texto = limpar_srt(bruto) if caminho.endswith(".srt") else limpar_jogo(bruto)
                fonte = ("Cutscene" if caminho_base == "Subtitle" else "Texto do jogo") + \
                    f": {_titulo_arquivo(caminho)} ({caminho.split('/')[-1]})"
                contagem["jogo"] += _inserir(con, padroes, texto, _titulo_arquivo(caminho), fonte,
                                             "jogo", idioma)
            con.commit()

        if incluir_textmap:
            for idioma in IDIOMAS:
                _fase(f"baixando TextMap {idioma} (descrições, histórias e diálogos longos)")
                mapa = _get(http, RAW.format(ref=ref, path=f"TextMap/TextMap{idioma}.json"),
                            timeout=600).json()
                vistos = set()
                for ident, texto in (mapa.items() if isinstance(mapa, dict) else []):
                    if not isinstance(texto, str) or len(texto) < TEXTMAP_MIN:
                        continue
                    limpo = limpar_jogo(texto)
                    marca = hashlib.sha1(limpo.encode()).hexdigest()
                    if len(limpo) < TEXTMAP_MIN or marca in vistos:
                        continue
                    vistos.add(marca)
                    titulo = limpo.split("\n", 1)[0][:80]
                    contagem["jogo"] += _inserir(con, padroes, limpo, titulo,
                                                 f"Texto do jogo (TextMap {idioma} #{ident})", "jogo",
                                                 idioma.lower())
                del mapa
                con.commit()

        _fase("lendo as versões do jogo na wiki")
        try:
            versoes = _coletar_versoes(http)
            if versoes:
                _gravar_json("versoes.json", versoes)
        except Exception as erro:  # noqa: BLE001 - sem mapa de versões a busca comum continua
            print(f"[LORE] versões da wiki falharam: {erro}", flush=True)
        versoes = _ler_json("versoes.json", {})
        por_pagina = _versao_por_pagina(versoes)
        for numero, v in versoes.items():
            contagem["wiki"] += _inserir(con, padroes, _texto_versao(v), f"Version {numero}",
                                         f"Wiki: {v.get('pagina') or 'Version/' + numero}", "wiki", "en",
                                         WIKI_PAGINA + str(v.get("pagina") or "").replace(" ", "_"),
                                         versao=numero)

        _fase("lendo a wiki (páginas de lore, lore dos personagens e quests de cada versão)")
        titulos = (_titulos_lore(http) + [f"{p}/Lore" for p in _ler_json("personagens.json", [])]
                   + list(por_pagina)[:LIMITE_QUESTS_WIKI])
        for titulo, conteudo in _paginas_wiki(http, list(dict.fromkeys(titulos))):
            texto = limpar_wiki(conteudo)
            contagem["wiki"] += _inserir(con, padroes, texto, titulo, f"Wiki: {titulo}", "wiki", "en",
                                         WIKI_PAGINA + titulo.replace(" ", "_"),
                                         versao=por_pagina.get(titulo, ""))
        con.commit()

        # Leaks, oficiais e teorias sobrevivem à reconstrução.
        for item in _ler_json("extras.json", []):
            contagem[item["tipo"]] = contagem.get(item["tipo"], 0) + _inserir(
                con, padroes, item["texto"], item["titulo"], item["fonte"], item["tipo"],
                item.get("idioma", "en"), item.get("link", ""), item.get("ts"),
                versao=versao_no_texto(item["titulo"]))
        for teoria in _ler_json("teorias.json", []):
            contagem["teoria"] += _inserir(con, padroes, _texto_teoria(teoria), teoria["titulo"],
                                           f"Caderno de teorias: {teoria['titulo']}", "teoria", "pt")
        _set_meta(con, "versao", versao)
        _set_meta(con, "formato", FORMATO)
        _set_meta(con, "construida", time.time())
        _set_meta(con, "contagem", json.dumps(contagem))
        con.commit()
        total = con.execute("SELECT count(*) FROM trechos").fetchone()[0]
        if total < MIN_TRECHOS:
            raise LoreErro(f"a biblioteca saiu com só {total} trechos; mantive a anterior")
        con.execute("INSERT INTO trechos(trechos) VALUES('optimize')")
        con.commit()
    except Exception:
        con.close()
        temp.unlink(missing_ok=True)
        raise
    con.close()
    anterior = _versao_local()
    with _lock:
        os.replace(temp, _db_caminho())
        os.chmod(_db_caminho(), 0o600)
    if anterior and anterior.split("|")[0] != ref:
        _anotar_bomba("versao", f"versao:{ref[:12]}",
                      f"O datamine do Genshin atualizou ({versao.split('|')[-1]}). A biblioteca de lore "
                      f"foi reindexada com {contagem['jogo']} trechos de texto do jogo.")
    _fase(f"pronta: {total} trechos")
    return {"total": total, "contagem": contagem, "versao": versao}


def _versao_local() -> str:
    if not _db_caminho().exists():
        return ""
    try:
        con = _conectar()
        try:
            return _meta(con, "versao")
        finally:
            con.close()
    except sqlite3.Error:
        return ""


def construir_em_segundo_plano(http=None, motivo: str = "") -> bool:
    with _lock:
        if _construcao["rodando"]:
            return False
        _construcao.update(rodando=True, erro="", inicio=time.time(), fim=0.0, fase="começando")

    def tarefa():
        try:
            construir(http)
        except Exception as erro:  # noqa: BLE001 - fica registrado no status
            _construcao["erro"] = f"{type(erro).__name__}: {erro}"
            print(f"[LORE] construção falhou: {_construcao['erro']}", flush=True)
        finally:
            _construcao.update(rodando=False, fim=time.time())

    threading.Thread(target=tarefa, name="lore-genshin", daemon=True).start()
    print(f"[LORE] montando a biblioteca em segundo plano ({motivo or 'pedido'})", flush=True)
    return True


def no_ciclo(agora_ts: Optional[float] = None, http=None) -> None:
    """Chamado pelo vigia: monta se não existe e reindexa quando o datamine muda."""
    agora_ts = agora_ts or time.time()
    if _construcao["rodando"]:
        return
    estado = _ler_json("estado.json", {})
    if not _db_caminho().exists():
        if agora_ts - estado.get("ultima_tentativa", 0) >= 3600:
            estado["ultima_tentativa"] = agora_ts
            _gravar_json("estado.json", estado)
            construir_em_segundo_plano(http, "biblioteca ainda não existe")
        return
    if _formato_local() != FORMATO:
        # Índice de formato antigo: remonta já, sem esperar a checagem de 6 h (tenta 1x por hora).
        if agora_ts - estado.get("ultima_tentativa_formato", 0) >= 3600:
            estado["ultima_tentativa_formato"] = agora_ts
            _gravar_json("estado.json", estado)
            construir_em_segundo_plano(http, "formato novo do índice (versões do jogo)")
        return
    if agora_ts - estado.get("ultima_checagem", 0) < CHECAR_VERSAO_S:
        return
    estado["ultima_checagem"] = agora_ts
    _gravar_json("estado.json", estado)
    remota = versao_remota(http)
    if remota.split("|")[0] != _versao_local().split("|")[0]:
        construir_em_segundo_plano(http, "versão nova do datamine")


def _formato_local() -> str:
    try:
        con = _conectar()
        try:
            return _meta(con, "formato", "1")
        finally:
            con.close()
    except sqlite3.Error:
        return ""


# ── Consulta ─────────────────────────────────────────────────────────

_PARADAS = set("""a an the of in on at to for and or is are was were be been do does did what who whom
whose which why how when where that this these those it its with from by as about into than then
there their they he she his her them you your i me my we our o os as um uma de da do das dos em no na
nos nas por para com que qual quais quem como quando onde porque e ou se sobre ao à lore genshin
version versao versão patch update atualizacao atualização luna""".split())

_ROMANOS = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}


def versoes_citadas(perguntas, versoes: Optional[dict] = None) -> list[str]:
    """'7.1', 'versão 4.2', 'patch 5.3', 'Luna II' -> números de versão que existem no mapa."""
    versoes = _ler_json("versoes.json", {}) if versoes is None else versoes
    por_nome = {str(v.get("nome", "")).lower(): n for n, v in versoes.items()}
    achadas = []
    for texto in perguntas:
        for m in _RE_VERSAO.finditer(str(texto)):
            numero = f"{m.group(1)}.{m.group(2)}"
            if (numero in versoes or not versoes) and numero not in achadas:
                achadas.append(numero)
        for m in _RE_LUNA.finditer(str(texto)):
            numero = por_nome.get(f"luna {m.group(1).lower()}")
            if not numero:
                # nome não está no mapa: Luna I = 6.0, Luna II = 6.1...
                numero = f"6.{_ROMANOS[m.group(1).lower()] - 1}"
                numero = numero if (numero in versoes or not versoes) else ""
            if numero and numero not in achadas:
                achadas.append(numero)
    return achadas[:3]


def _frase_fts(nome: str) -> str:
    termos = re.findall(r"[\w']+", str(nome).lower())
    return ('"' + " ".join(termos).replace('"', "") + '"') if termos else ""


def _buscas_da_versao(v: dict) -> list[str]:
    """Nomes do que entrou na versão viram buscas exatas: puxam o texto do jogo dessas missões
    e personagens, que não vem marcado com versão no datamine."""
    nomes = [v.get("titulo"), v.get("titulo2")] + v.get("quests", [])[:8] + \
        [p for p in v.get("personagens", [])[:6] if p not in _TERMOS_COMUNS] + v.get("areas", [])[:3]
    return [f for f in dict.fromkeys(_frase_fts(n) for n in nomes if n) if f]


def _consulta_fts(pergunta: str) -> str:
    termos = [t for t in re.findall(r"[\w']+", pergunta.lower()) if t not in _PARADAS and len(t) > 1]
    termos = list(dict.fromkeys(termos))[:12]
    if not termos:
        return ""
    partes = ['"' + t.replace('"', "") + '"' for t in termos]
    return " OR ".join(partes)


def consultar(perguntas, *, limite: int = 12, incluir_leaks: bool = True, idioma: str = "",
              tipos: Optional[list] = None) -> dict:
    """Várias buscas no mesmo tema, fundidas por posição (RRF) e com no máximo 3 trechos por fonte."""
    if isinstance(perguntas, str):
        perguntas = [perguntas]
    perguntas = [str(p).strip() for p in (perguntas or []) if str(p).strip()][:8]
    if not perguntas:
        raise LoreErro("Preciso de pelo menos uma pergunta ou termo pra procurar.")
    if not _db_caminho().exists():
        raise LoreErro(_texto_status_sem_biblioteca())
    limite = max(3, min(int(limite or 12), 25))
    permitidos = [t for t in (tipos or TIPOS) if t in TIPOS]
    if not incluir_leaks:
        permitidos = [t for t in permitidos if t != "leak"]
    pontos, linhas = {}, {}
    versoes = _ler_json("versoes.json", {})
    citadas = versoes_citadas(perguntas, versoes)
    filtro_tipo = f"tipo IN ({','.join('?' * len(permitidos))})"

    def somar(achados, peso=1.0):
        for pos, linha in enumerate(achados):
            pontos[linha[0]] = pontos.get(linha[0], 0.0) + peso / (60 + pos)
            linhas[linha[0]] = linha

    with _lock:
        con = _conectar()
        try:
            com_coluna = _tem_coluna_versao(con)

            def buscar(fts, extra_sql="", extra_args=(), limite_sql=60):
                sql = ("SELECT rowid, texto, titulo, etiquetas, fonte, tipo, idioma, link, "
                       "bm25(trechos, 1.0, 3.0, 2.0) AS r FROM trechos WHERE trechos MATCH ? "
                       f"AND {filtro_tipo}{extra_sql}")
                args = [fts, *permitidos, *extra_args]
                if idioma:
                    sql += " AND idioma = ?"
                    args.append(idioma.lower())
                sql += f" ORDER BY r LIMIT {int(limite_sql)}"
                try:
                    return con.execute(sql, args).fetchall()
                except sqlite3.OperationalError:
                    return []

            temas = []
            for pergunta in perguntas:
                fts = _consulta_fts(pergunta)
                if not fts:
                    continue
                temas.append(fts)
                somar(buscar(fts))

            # Versão citada ("7.1", "versão 4.2", "Luna II"): o datamine não diz em que versão
            # cada texto entrou, então a busca vai pelo que a wiki diz que entrou nela.
            for numero in citadas:
                v = versoes.get(numero, {})
                if com_coluna:
                    # Resumo da versão e páginas da wiki das quests/personagens dela.
                    for fts in temas or [""]:
                        if fts:
                            somar(buscar(fts, " AND versao = ?", (numero,), 40), 2.0)
                    if not temas:
                        try:
                            achados = con.execute(
                                "SELECT rowid, texto, titulo, etiquetas, fonte, tipo, idioma, link, 0 "
                                f"FROM trechos WHERE versao = ? AND {filtro_tipo} "
                                "ORDER BY (titulo LIKE 'Version %') DESC LIMIT 40",
                                [numero, *permitidos]).fetchall()
                        except sqlite3.OperationalError:
                            achados = []
                        somar(achados, 2.0)
                    resumo = con.execute(
                        "SELECT rowid, texto, titulo, etiquetas, fonte, tipo, idioma, link, 0 FROM trechos "
                        "WHERE versao = ? AND titulo = ? LIMIT 1", (numero, f"Version {numero}")).fetchall()
                    somar(resumo, 3.0)
                # Texto do jogo das missões dessa versão, pelo nome delas.
                nomes = _buscas_da_versao(v)
                if nomes:
                    ou_nomes = " OR ".join(nomes)
                    for fts in temas:
                        somar(buscar(f"({fts}) AND ({ou_nomes})", limite_sql=40), 1.5)
                    somar(buscar(ou_nomes, limite_sql=40), 1.0)
        finally:
            con.close()
    por_fonte, saida = {}, []
    for rowid in sorted(pontos, key=lambda r: -pontos[r]):
        _, texto, titulo, etiquetas, fonte, tipo, idioma_t, link, _ = linhas[rowid]
        if por_fonte.get(fonte, 0) >= 3:
            continue
        por_fonte[fonte] = por_fonte.get(fonte, 0) + 1
        saida.append({"tipo": tipo, "fonte": fonte, "titulo": titulo, "idioma": idioma_t,
                      "etiquetas": etiquetas, "link": link, "texto": texto[:900]})
        if len(saida) >= limite:
            break
    return {"ok": True, "trechos": saida, "perguntas": perguntas,
            "versoes": [dict(versoes.get(n, {"numero": n})) for n in citadas]}


def formatar(resultado: dict) -> str:
    trechos = resultado.get("trechos") or []
    if not trechos:
        return ("Não achei nada na biblioteca de lore pra isso. Tente outros termos em inglês "
                "(nomes próprios, regiões, eventos) ou pesquise na internet.")
    rotulo = {"jogo": "CÂNONE (texto do jogo)", "wiki": "WIKI (resumo da comunidade)",
              "oficial": "OFICIAL (post/vídeo da HoYoverse)", "leak": "LEAK (não confirmado)",
              "teoria": "TEORIA NOSSA (caderno)"}
    cabecalho = []
    for v in resultado.get("versoes") or []:
        if v.get("titulo") or v.get("quests"):
            cabecalho.append("VERSÃO CITADA: " + _texto_versao(v).replace("\n", " "))
    partes = cabecalho + [f"{len(trechos)} trechos da biblioteca de lore. Cite a fonte e nunca trate leak ou teoria "
              "como cânone; o que não aparecer aqui, diga que é suposição."]
    for n, t in enumerate(trechos, 1):
        cab = f"[{n}] {rotulo.get(t['tipo'], t['tipo'])} · {t['fonte']}"
        if t.get("etiquetas"):
            cab += f" · {t['etiquetas']}"
        if t.get("link"):
            cab += f" · {t['link']}"
        partes.append(cab + "\n" + t["texto"])
    return "\n\n".join(partes)


# ── Leaks e notícias que o vigia coleta ──────────────────────────────

def _tipo_novidade(item: dict) -> str:
    fonte = f"{item.get('fonte', '')} {item.get('link', '')}".lower()
    if "leak" in fonte or "reddit.com" in fonte:
        return "leak"
    if "oficial" in fonte or "youtube.com" in fonte:
        return "oficial"
    return ""


def registrar_novidades(itens: list) -> int:
    """Leaks e posts oficiais de Genshin viram trechos da biblioteca (sem modelo)."""
    novos = []
    extras = _ler_json("extras.json", [])
    ids = {e.get("id") for e in extras}
    for item in itens or []:
        if str(item.get("tema", "")).lower() != "genshin":
            continue
        tipo = _tipo_novidade(item)
        if not tipo or item.get("id") in ids:
            continue
        texto = (str(item.get("titulo") or "") + "\n" + str(item.get("resumo") or item.get("texto") or "")).strip()
        if len(texto) < 15:
            continue
        registro = {"id": item.get("id"), "tipo": tipo, "titulo": str(item.get("titulo") or "")[:160],
                    "texto": texto[:3000], "fonte": f"{'Leak' if tipo == 'leak' else 'Oficial'}: "
                    f"{item.get('fonte') or 'vigia'}", "link": item.get("link", ""),
                    "ts": item.get("ts") or time.time()}
        novos.append(registro)
        ids.add(registro["id"])
    if not novos:
        return 0
    extras = (extras + novos)[-4000:]
    _gravar_json("extras.json", extras)
    if _db_caminho().exists():
        with _lock:
            con = _conectar()
            try:
                padroes = _compilar_entidades(_entidades())
                for r in novos:
                    _inserir(con, padroes, r["texto"], r["titulo"], r["fonte"], r["tipo"], "en",
                             r["link"], r["ts"], versao=versao_no_texto(r["titulo"]))
                con.commit()
            finally:
                con.close()
    _cruzar_com_teorias(novos)
    return len(novos)


# ── Caderno de teorias ───────────────────────────────────────────────

def _texto_teoria(t: dict) -> str:
    partes = [t.get("ideia", "")]
    if t.get("apoia"):
        partes.append("Apoia: " + "; ".join(t["apoia"]))
    if t.get("contradiz"):
        partes.append("Contradiz: " + "; ".join(t["contradiz"]))
    if t.get("palavras"):
        partes.append("Palavras-chave: " + ", ".join(t["palavras"]))
    return "\n".join(p for p in partes if p)


def _lista(valor) -> list:
    if isinstance(valor, list):
        return [str(v).strip() for v in valor if str(v).strip()]
    return [v.strip() for v in re.split(r"[;\n]", str(valor or "")) if v.strip()]


def teoria_salvar(titulo: str, ideia: str = "", apoia="", contradiz="", palavras="",
                  status: str = "") -> dict:
    titulo = str(titulo or "").strip()
    if not titulo:
        raise LoreErro("A teoria precisa de um título.")
    with _lock:
        teorias = _ler_json("teorias.json", [])
        atual = next((t for t in teorias if t["titulo"].lower() == titulo.lower()), None)
        if atual is None:
            if not str(ideia or "").strip():
                raise LoreErro("Teoria nova precisa da ideia escrita.")
            atual = {"id": hashlib.sha1(f"{titulo}{time.time()}".encode()).hexdigest()[:10],
                     "titulo": titulo[:120], "ideia": "", "apoia": [], "contradiz": [], "palavras": [],
                     "status": "aberta", "criada": time.time()}
            teorias.append(atual)
        if str(ideia or "").strip():
            atual["ideia"] = str(ideia).strip()[:3000]
        for campo, valor in (("apoia", apoia), ("contradiz", contradiz), ("palavras", palavras)):
            for item in _lista(valor):
                if item not in atual[campo]:
                    atual[campo].append(item[:400])
        if status in ("aberta", "confirmada", "derrubada"):
            atual["status"] = status
        atual["mexida"] = time.time()
        _gravar_json("teorias.json", teorias)
        _reindexar_teoria(atual)
    return {"ok": True, "mensagem": f"Teoria '{atual['titulo']}' salva no caderno ({atual['status']}).",
            "teoria": atual}


def _reindexar_teoria(teoria: dict) -> None:
    if not _db_caminho().exists():
        return
    con = _conectar()
    try:
        fonte = f"Caderno de teorias: {teoria['titulo']}"
        con.execute("DELETE FROM trechos WHERE fonte = ?", (fonte,))
        if teoria is not None and not teoria.get("_apagar"):
            _inserir(con, _compilar_entidades(_entidades()), _texto_teoria(teoria), teoria["titulo"],
                     fonte, "teoria", "pt")
        con.commit()
    finally:
        con.close()


def teoria_listar(trecho: str = "") -> dict:
    teorias = _ler_json("teorias.json", [])
    trecho = str(trecho or "").lower().strip()
    if trecho:
        teorias = [t for t in teorias if trecho in (t["titulo"] + " " + t.get("ideia", "")).lower()]
    if not teorias:
        return {"ok": True, "mensagem": "O caderno de teorias tá vazio" + (" pra isso." if trecho else "."),
                "teorias": []}
    linhas = []
    for t in teorias[-30:]:
        linhas.append(f"- {t['titulo']} [{t['status']}]: {t.get('ideia', '')[:400]}"
                      + (f"\n  apoia: {'; '.join(t['apoia'][-5:])}" if t.get("apoia") else "")
                      + (f"\n  contradiz: {'; '.join(t['contradiz'][-5:])}" if t.get("contradiz") else ""))
    return {"ok": True, "mensagem": "Caderno de teorias:\n" + "\n".join(linhas), "teorias": teorias}


def teoria_esquecer(titulo: str) -> dict:
    titulo = str(titulo or "").strip().lower()
    with _lock:
        teorias = _ler_json("teorias.json", [])
        alvo = next((t for t in teorias if t["titulo"].lower() == titulo), None) or \
            next((t for t in teorias if titulo and titulo in t["titulo"].lower()), None)
        if not alvo:
            raise LoreErro("Não achei essa teoria no caderno.")
        teorias.remove(alvo)
        _gravar_json("teorias.json", teorias)
        _reindexar_teoria(dict(alvo, _apagar=True))
    return {"ok": True, "mensagem": f"Tirei '{alvo['titulo']}' do caderno."}


# ── Bombas de lore (viram iniciativa) ────────────────────────────────

def _anotar_bomba(tipo: str, chave: str, dados: str) -> None:
    with _lock:
        bombas = _ler_json("bombas.json", [])
        if any(b["chave"] == chave for b in bombas):
            return
        bombas.append({"tipo": tipo, "chave": chave, "dados": dados[:1500], "ts": time.time()})
        _gravar_json("bombas.json", bombas[-50:])


def _cruzar_com_teorias(registros: list) -> None:
    teorias = [t for t in _ler_json("teorias.json", []) if t.get("status") == "aberta"]
    for teoria in teorias:
        termos = [p.lower() for p in teoria.get("palavras") or [] if len(p) > 2]
        if not termos:
            continue
        for r in registros:
            texto = (r["titulo"] + " " + r["texto"]).lower()
            batidas = [p for p in termos if p in texto]
            if len(batidas) >= min(2, len(termos)):
                _anotar_bomba("teoria", f"teoria:{teoria['id']}:{r['id']}",
                              f"Saiu {('um leak' if r['tipo'] == 'leak' else 'algo oficial')} que mexe na "
                              f"nossa teoria '{teoria['titulo']}' ({teoria.get('ideia', '')[:300]}). "
                              f"Novidade: {r['titulo']} ({r.get('link', '')}). Bate em: {', '.join(batidas)}.")


def bomba_pendente(vistos: dict, agora_ts: Optional[float] = None) -> Optional[dict]:
    agora_ts = agora_ts or time.time()
    for b in _ler_json("bombas.json", []):
        if b["chave"] not in vistos and agora_ts - b.get("ts", 0) <= 2 * 86400:
            return {"tipo": "lore", "chave": "lore:" + b["chave"], "dados": b["dados"]}
    return None


# ── Status e ponto de entrada da ferramenta ─────────────────────────

def _texto_status_sem_biblioteca() -> str:
    if _construcao["rodando"]:
        return (f"A biblioteca de lore ainda está sendo montada ({_construcao['fase']}). "
                "Por enquanto use a pesquisa normal.")
    if _construcao["erro"]:
        return f"A montagem da biblioteca de lore falhou: {_construcao['erro']}"
    return "A biblioteca de lore ainda não foi montada. Use acao=atualizar_agora pra montar."


def status() -> dict:
    partes = []
    if _db_caminho().exists():
        con = _conectar()
        try:
            total = con.execute("SELECT count(*) FROM trechos").fetchone()[0]
            por_tipo = dict(con.execute("SELECT tipo, count(*) FROM trechos GROUP BY tipo").fetchall())
            versao = _meta(con, "versao")
            quando = float(_meta(con, "construida", "0") or 0)
        finally:
            con.close()
        tamanho = _db_caminho().stat().st_size / 1e6
        partes.append(f"Biblioteca pronta: {total} trechos ({', '.join(f'{k} {v}' for k, v in por_tipo.items())}), "
                      f"{tamanho:.0f} MB, montada em {time.strftime('%d/%m %H:%M', time.localtime(quando))}, "
                      f"versão do datamine: {versao.split('|')[-1] or '?'}.")
    else:
        partes.append(_texto_status_sem_biblioteca())
    if _construcao["rodando"] and _db_caminho().exists():
        partes.append(f"Reindexando agora: {_construcao['fase']}.")
    elif _construcao["erro"] and _db_caminho().exists():
        partes.append(f"Última reindexação falhou: {_construcao['erro']}")
    partes.append(f"Teorias no caderno: {len(_ler_json('teorias.json', []))}.")
    return {"ok": True, "mensagem": " ".join(partes)}


def atender(args: dict) -> dict:
    acao = str(args.get("acao") or "consultar")
    if acao == "consultar":
        r = consultar(args.get("perguntas") or args.get("pergunta") or [],
                      limite=args.get("limite") or 12,
                      incluir_leaks=args.get("incluir_leaks", True) is not False,
                      idioma=str(args.get("idioma") or ""))
        return {"ok": True, "mensagem": formatar(r)}
    if acao == "status":
        return status()
    if acao == "atualizar_agora":
        iniciou = construir_em_segundo_plano(motivo="pedido do Vitor")
        return {"ok": True, "mensagem": ("Comecei a montar a biblioteca em segundo plano; leva alguns minutos."
                                         if iniciou else "A biblioteca já está sendo montada agora.")}
    if acao == "teoria_salvar":
        return teoria_salvar(args.get("titulo", ""), args.get("ideia", ""), args.get("apoia", ""),
                             args.get("contradiz", ""), args.get("palavras", ""), args.get("status", ""))
    if acao == "teoria_listar":
        r = teoria_listar(args.get("titulo", ""))
        return {"ok": True, "mensagem": r["mensagem"]}
    if acao == "teoria_esquecer":
        return teoria_esquecer(args.get("titulo", ""))
    raise LoreErro(f"Ação desconhecida: {acao}")


def na_oracle() -> bool:
    return os.getenv("EMILY_RUNTIME_CLOUD") == "1" or bool(os.getenv("EMILY_LORE_DIR"))


def _pedir_oracle(args: dict, timeout=(4, 30)) -> dict:
    import requests
    from cloud_runtime_client import CONFIG
    cfg = json.loads(CONFIG.read_text())
    resp = requests.post(cfg["url"].rstrip("/") + "/admin/casa",
                         headers={"Authorization": "Bearer " + cfg["key"]},
                         json={"operation": "lore", "args": args}, timeout=timeout)
    dados = resp.json()
    return dados if isinstance(dados, dict) else {}
