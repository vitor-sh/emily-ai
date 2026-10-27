"""Tema de modelos de IA: blog da OpenAI (RSS), blog da Anthropic (HTML) e migração da config."""
import json
from datetime import datetime

import novidades as nov

AGORA = datetime(2026, 10, 19, 16, 0).timestamp()

HTML_ANTHROPIC = (
    '<a href="/news/claude-opus-6" class="x"><h2 class="headline">Introducing Claude Opus 6</h2>'
    '<span>Announcements</span><time>Oct 18, 2026</time></a>'
    '<a href="/news/singapore-office-opening" class="y"><span>Oct 14, 2026</span>'
    '<span>Announcements</span><span>Anthropic opens Singapore office</span></a>'
    '<a href="/news/claude-opus-6" class="dup"><h2>Introducing Claude Opus 6</h2></a>'
    '<a href="/news/velho"><span>Jan 2, 2026</span><span>Introducing Claude 9</span></a>'
)

RSS_OPENAI = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Introducing GPT-6.2</title><link>https://openai.com/index/gpt-6-2</link>
<pubDate>Mon, 19 Oct 2026 15:00:00 GMT</pubDate></item>
<item><title>How Itau is building generative AI for its entire customer base</title>
<link>https://openai.com/index/itau</link><pubDate>Mon, 19 Oct 2026 14:00:00 GMT</pubDate></item>
</channel></rss>"""


class Resp:
    def __init__(self, conteudo: bytes):
        self.content = conteudo

    def raise_for_status(self):
        pass


class Http:
    def __init__(self):
        self.urls = []

    def get(self, url, **_):
        self.urls.append(url)
        if url == nov.URL_ANTHROPIC_NEWS:
            return Resp(HTML_ANTHROPIC.encode())
        if "openai.com" in url:
            return Resp(RSS_OPENAI)
        return Resp(b"<rss><channel></channel></rss>")


def test_le_cartoes_da_anthropic_sem_repetir():
    itens = nov.ler_anthropic_news(HTML_ANTHROPIC)
    titulos = [i["titulo"] for i in itens]
    assert titulos == ["Introducing Claude Opus 6", "Anthropic opens Singapore office", "Introducing Claude 9"]
    assert itens[0]["link"] == "https://www.anthropic.com/news/claude-opus-6"
    assert itens[0]["fonte"] == "Blog oficial da Anthropic"
    assert datetime.fromtimestamp(itens[0]["ts"]).date().isoformat() == "2026-10-18"


def test_coleta_so_passa_o_que_parece_modelo():
    http = Http()
    itens = nov.coletar(nov.TEMA_IA_MODELOS, AGORA, http)
    titulos = {i["titulo"] for i in itens}
    assert nov.URL_ANTHROPIC_NEWS in http.urls
    assert "https://openai.com/news/rss.xml" in http.urls
    assert "Introducing Claude Opus 6" in titulos
    assert "Introducing GPT-6.2" in titulos
    # Escritório novo e estudo de caso não chegam no modelo.
    assert "Anthropic opens Singapore office" not in titulos
    assert not any("Itau" in t for t in titulos)
    # Post velho (janeiro) fica de fora pela idade.
    assert "Introducing Claude 9" not in titulos
    fontes = {i["titulo"]: i["fonte"] for i in itens}
    assert fontes["Introducing GPT-6.2"] == "Blog oficial da OpenAI"


def test_anthropic_fora_do_ar_nao_para_o_ciclo():
    class Quebrado(Http):
        def get(self, url, **kw):
            if url == nov.URL_ANTHROPIC_NEWS:
                raise ConnectionError("fora")
            return super().get(url, **kw)

    titulos = {i["titulo"] for i in nov.coletar(nov.TEMA_IA_MODELOS, AGORA, Quebrado())}
    assert "Introducing GPT-6.2" in titulos


def test_config_antiga_ganha_o_tema_uma_vez(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_NOVIDADES_DIR", str(tmp_path))
    antiga = {"temas": [dict(nov.TEMA_GENSHIN)], "max_por_dia": 3}
    (tmp_path / nov.ARQ_CONFIG).write_text(json.dumps(antiga), encoding="utf-8")

    cfg = nov.carregar_config()
    assert [t["id"] for t in cfg["temas"]] == ["genshin", "ia_modelos"]

    # Se o Vitor tirar o tema, ele não volta sozinho.
    cfg["temas"] = [t for t in cfg["temas"] if t["id"] != "ia_modelos"]
    nov.salvar_config(cfg)
    assert [t["id"] for t in nov.carregar_config()["temas"]] == ["genshin"]


def test_config_nova_ja_vem_com_os_dois(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_NOVIDADES_DIR", str(tmp_path))
    ids = [t["id"] for t in nov.carregar_config()["temas"]]
    assert ids == ["genshin", "ia_modelos"]


def test_oficial_passa_na_frente_do_limite_de_40(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_NOVIDADES_DIR", str(tmp_path))
    avaliados = []

    def falso_coletar(tema, ts, http, **k):
        if tema["id"] == "genshin":
            return [{"id": f"g{n}", "titulo": f"g{n}", "fonte": "Google Notícias", "link": "",
                     "tema": "genshin", "tema_nome": "Genshin", "ts": ts} for n in range(45)]
        return [{"id": "oai", "titulo": "Introducing GPT-6.2", "fonte": "Blog oficial da OpenAI",
                 "link": "", "tema": "ia_modelos", "tema_nome": "IA", "ts": ts}]

    def falso_avaliar(itens, temas, llm):
        avaliados.extend(i["id"] for i in itens)
        return []

    monkeypatch.setattr(nov, "coletar", falso_coletar)
    monkeypatch.setattr(nov, "avaliar", falso_avaliar)
    monkeypatch.setattr(nov, "contexto", lambda *a: {"presente": True})
    try:
        nov.ciclo(agora=datetime(2026, 10, 19, 15, 0), pc={"presente": True}, discord={},
                  entregar=lambda *a, **k: None, falar=lambda *a, **k: None)
    except Exception:  # noqa: BLE001 - só interessa o que chegou no modelo
        pass
    assert avaliados and avaliados[0] == "oai" and len(avaliados) == 40


def test_prompt_da_nota_alta_pra_modelo_novo():
    vistos = {}

    def llm(prompt):
        vistos["p"] = prompt
        return '[{"i": 1, "nota": 10, "urgente": true, "resumo": "GPT-6.2 saiu"}]'

    item = {"id": "x", "titulo": "Introducing GPT-6.2", "fonte": "Blog oficial da OpenAI",
            "tema": "ia_modelos", "tema_nome": nov.TEMA_IA_MODELOS["nome"], "link": "l", "ts": AGORA}
    avaliado = nov.avaliar([item], [nov.TEMA_IA_MODELOS], llm)
    assert avaliado[0]["nota"] == 10 and avaliado[0]["urgente"] is True
    assert "OpenAI ou da Anthropic" in vistos["p"]
