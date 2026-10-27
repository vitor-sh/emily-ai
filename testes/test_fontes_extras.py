"""Fontes grátis da pesquisa e o pipeline combinado, sem rede (respostas simuladas)."""
import json

import pytest

import fontes_extras as fx
import pesquisa as p

# Estes testes simulam a rede por conta própria (monkeypatch em requests/coletar).
pytestmark = pytest.mark.fontes_reais


class _Resp:
    def __init__(self, status=200, texto="", dados=None):
        self.status_code = status
        self.ok = status < 400
        self.content = texto.encode("utf-8")
        self.text = texto
        self._dados = dados
        self.headers = {}

    def json(self):
        return self._dados

    def raise_for_status(self):
        if not self.ok:
            import requests
            raise requests.HTTPError(str(self.status_code))


TRENDS = """<?xml version="1.0"?><rss xmlns:ht="https://trends.google.com/trending/rss"><channel>
<item><title>ponte preta x atlético-go</title><ht:approx_traffic>50 mil+</ht:approx_traffic>
<pubDate>Thu, 16 Oct 2026 18:00:00 -0700</pubDate>
<ht:news_item><ht:news_item_title>Ponte vence em casa</ht:news_item_title>
<ht:news_item_url>https://ge.globo.com/x</ht:news_item_url><ht:news_item_source>ge</ht:news_item_source></ht:news_item></item>
</channel></rss>"""

NEWS = """<?xml version="1.0"?><rss><channel><title>Google Notícias</title>
<item><title>RTX 5090 some das lojas - Tecnoblog</title><link>https://news.google.com/a</link>
<pubDate>Thu, 16 Oct 2026 10:00:00 GMT</pubDate><source url="https://tecnoblog.net">Tecnoblog</source>
<description>&lt;a&gt;RTX 5090 some das lojas&lt;/a&gt; Tecnoblog</description></item>
</channel></rss>"""


def test_tendencias_google_le_volume_e_noticias(monkeypatch):
    monkeypatch.setattr(fx.requests, "get", lambda *a, **k: _Resp(texto=TRENDS))
    [t] = fx.tendencias_google()
    assert t["titulo"] == "ponte preta x atlético-go"
    assert "50 mil+" in t["conteudo"] and "Ponte vence em casa (ge)" in t["conteudo"]
    assert t["url"] == "https://ge.globo.com/x" and t["data"] == "2026-10-16"


def test_noticias_google_tem_veiculo_e_data(monkeypatch):
    monkeypatch.setattr(fx.requests, "get", lambda *a, **k: _Resp(texto=NEWS))
    [n] = fx.noticias_google("rtx 5090")
    assert n["origem"] == "Google Notícias · Tecnoblog" and n["data"] == "2026-10-16"


def test_fonte_que_falha_nao_derruba(monkeypatch):
    import requests
    def falha(*a, **k): raise requests.ConnectionError("sem rede")
    monkeypatch.setattr(fx.requests, "get", falha)
    assert fx.tendencias_google() == [] and fx.noticias_google("x") == []
    assert fx.wikipedia("x") == [] and fx.hacker_news("x") == []


def test_coletar_respeita_prazo():
    import time
    saida = fx.coletar({"rapida": lambda: [1], "lenta": lambda: time.sleep(3) or [2]}, prazo_s=0.5)
    assert saida == {"rapida": [1]}


def test_video_do_yt_dlp_vira_fonte_com_dados_reais():
    f = fx._fonte_de_video({"id": "abc", "title": "Review", "channel": "Canal X",
                            "channel_is_verified": True, "view_count": 1534000,
                            "like_count": 42000, "upload_date": "20261001",
                            "description": "Teste completo da placa."}, "YouTube (yt-dlp)")
    assert f["url"] == "https://www.youtube.com/watch?v=abc" and f["data"] == "2026-10-01"
    assert "1.5 mi visualizações" in f["conteudo"] and "canal verificado" in f["conteudo"]


@pytest.mark.parametrize("consulta,foco", [
    ("o que tá em alta no brasil agora", "tendencias"),
    ("review da rtx 5090 no youtube", "youtube"),
    ("https://youtu.be/abc quem fez esse vídeo", "youtube"),
    ("preço da rtx 5090 hoje", "noticias"),
    ("a versão atual do Python?", "geral"),
    ("história do cruzeiro", "geral"),
])
def test_detectar_foco(consulta, foco):
    assert p.detectar_foco(consulta) == foco


def test_confirmacoes_precisam_de_sites_diferentes():
    fontes = [{"url": "https://a.com/1", "titulo": "", "conteudo": "Custa R$ 15.999 hoje"},
              {"url": "https://a.com/2", "titulo": "", "conteudo": "R$ 15.999"},
              {"url": "https://b.com/1", "titulo": "", "conteudo": "por R$ 15.999, e 2x1"}]
    assert p._confirmacoes(fontes) == ["R$ 15.999 — em 2 sites (a.com, b.com)"]


def _pipeline(monkeypatch, gratis, brave_resultados=()):
    """Pesquisa com fontes grátis e Brave simuladas. Devolve (texto, chamadas_brave)."""
    chamadas = []
    monkeypatch.setattr(p, "BRAVE_API_KEY", "teste")
    monkeypatch.setattr(p, "_arquivo_uso_brave", lambda: __import__("pathlib").Path(
        __import__("tempfile").mkdtemp()) / "uso.json")
    monkeypatch.setattr(fx, "coletar", lambda tarefas, prazo_s=10: {
        nome: gratis.get(nome, []) for nome in tarefas})

    def brave(url, *, params, timeout):
        chamadas.append(url.rsplit("/", 2)[-2] + "/" + url.rsplit("/", 1)[-1])
        p._contar_chamada_brave()
        p._uso_turno.usadas = getattr(p._uso_turno, "usadas", 0) + 1
        if url.endswith("/llm/context"):
            return _Resp(dados={"grounding": {"generic": list(brave_resultados)}})
        return _Resp(dados={"web": {"results": []}, "results": [], "query": {}})
    monkeypatch.setattr(p, "_brave_get", brave)
    monkeypatch.setattr(p, "_enriquecer_via_http", lambda *a, **k: None)
    monkeypatch.setattr(p, "_complementar_headless", lambda *a, **k: None)
    return chamadas


def test_pesquisa_simples_gasta_pouca_brave_e_inclui_wikipedia(monkeypatch):
    wiki = [{"url": "https://pt.wikipedia.org/wiki/Cruzeiro", "titulo": "Cruzeiro Esporte Clube",
             "conteudo": "O Cruzeiro Esporte Clube é um clube de futebol de Belo Horizonte fundado em 1921. " * 20,
             "origem": "Wikipédia (pt)", "data": "2026-10-01"}]
    chamadas = _pipeline(monkeypatch, {"wikipedia": wiki})
    texto = p.pesquisa_invisivel("história do cruzeiro esporte clube", profundidade="rapida")
    assert "Wikipédia" in texto and "Data: 2026-10-01" in texto
    assert len(chamadas) <= p.BRAVE_TETO_POR_PESQUISA["rápida"]


def test_tendencias_entram_como_bloco_proprio(monkeypatch):
    trends = [{"url": "https://ge.globo.com/x", "titulo": "ponte preta x atlético-go",
               "conteudo": "Em alta no Google (BR) agora, cerca de 50 mil+ buscas.",
               "origem": "Google Trends (em alta)", "data": "2026-10-16"}]
    _pipeline(monkeypatch, {"tendencias": trends})
    texto = p.pesquisa_invisivel("o que tá em alta no brasil agora", profundidade="normal")
    assert "EM ALTA NO GOOGLE (BR) AGORA" in texto and "ponte preta x atlético-go" in texto
    assert "foco: tendencias" in texto.lower() or "Foco: tendencias" in texto


def test_teto_de_brave_por_pesquisa(monkeypatch):
    chamadas = _pipeline(monkeypatch, {})
    p.pesquisa_invisivel("assunto obscuro sem resultado nenhum xyz", profundidade="profunda")
    assert len(chamadas) <= p.BRAVE_TETO_POR_PESQUISA["profunda"]
    assert p._uso_turno.teto is None  # teto não vaza pra próxima pesquisa


def test_contador_mensal_de_brave(monkeypatch, tmp_path):
    monkeypatch.setattr(p, "_arquivo_uso_brave", lambda: tmp_path / "uso.json")
    for _ in range(3):
        p._contar_chamada_brave()
    uso = p.uso_brave()
    assert uso["chamadas"] == 3 and uso["gratis"] == p.BRAVE_GRATIS_MES
    dados = json.loads((tmp_path / "uso.json").read_text())
    dados["mes"] = "2000-01"
    (tmp_path / "uso.json").write_text(json.dumps(dados))
    assert p.uso_brave()["chamadas"] == 0  # virou o mês, zera


def test_video_de_musica_traz_artista_album_e_lancamento():
    f = fx._fonte_de_video({"id": "Q-88qnPNWPI", "title": "O Mors", "channel": "HOYO-MiX",
                            "upload_date": "20260915", "release_date": "20260914",
                            "artist": "HOYO-MiX", "track": "O Mors",
                            "album": "Genshin Impact - Where Mercy Endures"}, "YouTube (yt-dlp)")
    assert "artista HOYO-MiX" in f["conteudo"] and "lançada em 2026-09-14" in f["conteudo"]
    assert "álbum 'Genshin Impact - Where Mercy Endures'" in f["conteudo"]
