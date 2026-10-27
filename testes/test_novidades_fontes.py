"""Fontes do vigia: YouTube oficial (vídeos sem Shorts + posts) e Reddit em alta."""
import json
from datetime import datetime

import pytest

import novidades as nov

AGORA = datetime(2026, 10, 19, 16, 0).timestamp()
CANAL = "UCiS882YPwZt1NfaM0gR0D9Q"

VIDEOS = """<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Version 7.2 Trailer | Genshin Impact</title>
<link rel="alternate" href="https://www.youtube.com/watch?v=abc"/><published>2026-10-19T12:00:00+00:00</published></entry>
<entry><title>Short engraçado</title>
<link rel="alternate" href="https://www.youtube.com/shorts/xyz"/><published>2026-10-19T12:00:00+00:00</published></entry>
</feed>"""

POSTS = {"contents": {"tabs": [{"items": [
    {"backstagePostRenderer": {"postId": "Ugk1", "contentText": {"runs": [{"text": "Special Program "},
                                                                         {"text": "on Friday!"}]},
                               "backstageAttachment": {"backstageImageRenderer": {}},
                               "publishedTimeText": {"runs": [{"text": "2 hours ago"}]}}},
    {"backstagePostRenderer": {"postId": "Ugk2", "contentText": {"runs": []},
                               "backstageAttachment": {"backstageImageRenderer": {}},
                               "publishedTimeText": {"runs": [{"text": "5 days ago"}]}}},
]}]}}
HTML_POSTS = "<script>var ytInitialData = " + json.dumps(POSTS) + ";</script>"

REDDIT = """<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>General Question and Discussion Megathread</title><link href="https://r/m"/>
<updated>2026-10-19T12:00:00+00:00</updated></entry>
<entry><title>7.4 character kit via sakiko</title><link href="https://r/1"/>
<updated>2026-10-19T12:00:00+00:00</updated></entry>
<entry><title>[ GI - 7.2 ] Statue of the seven changes</title><link href="https://r/2"/>
<updated>2026-10-19T12:00:00+00:00</updated></entry>
</feed>"""


class _Resp:
    def __init__(self, corpo):
        self.content = corpo.encode()

    def raise_for_status(self):
        pass


class _Http:
    def __init__(self, rotas):
        self.rotas, self.urls = rotas, []

    def get(self, url, **k):
        self.urls.append(url)
        for pedaco, corpo in self.rotas.items():
            if pedaco in url:
                return _Resp(corpo)
        return _Resp("<rss><channel></channel></rss>")


@pytest.fixture
def http():
    return _Http({"playlist_id=UULF": VIDEOS, "/posts": HTML_POSTS, "reddit.com": REDDIT})


def test_genshin_padrao_usa_youtube_e_reddit_em_alta():
    assert nov.TEMA_GENSHIN["youtube"] == [CANAL]
    assert nov.TEMA_GENSHIN["feeds"] == ["https://www.reddit.com/r/Genshin_Impact_Leaks/hot/.rss?limit=50"]
    assert nov.INTERVALO_S == 900 or nov.os.getenv("EMILY_NOVIDADES_INTERVALO_S")


def test_videos_vem_da_playlist_sem_shorts_e_descarta_short(http):
    itens = nov.coletar(dict(nov.TEMA_GENSHIN, consultas=[], feeds=[]), AGORA, http)
    assert any("playlist_id=UULF" + CANAL[2:] in u for u in http.urls)
    titulos = [i["titulo"] for i in itens]
    assert "Version 7.2 Trailer | Genshin Impact" in titulos
    assert "Short engraçado" not in titulos
    video = next(i for i in itens if i["titulo"].startswith("Version"))
    assert video["fonte"] == "Vídeo oficial no YouTube"


def test_posts_da_comunidade_com_texto_e_imagem():
    itens = nov.ler_posts_youtube(HTML_POSTS, AGORA)
    assert itens[0]["titulo"] == "Special Program on Friday! [post com imagem]"
    assert itens[0]["link"] == "https://www.youtube.com/post/Ugk1"
    assert itens[0]["fonte"] == "Post oficial no YouTube"
    assert itens[0]["ts"] == AGORA - 2 * 3600
    assert itens[1]["titulo"] == "Post com imagem"   # só imagem também conta


def test_post_velho_e_cortado_na_coleta(http):
    itens = nov.coletar(dict(nov.TEMA_GENSHIN, consultas=[], feeds=[]), AGORA, http)
    titulos = [i["titulo"] for i in itens]
    assert "Special Program on Friday! [post com imagem]" in titulos
    assert "Post com imagem" not in titulos   # 5 dias > IDADE_MAX_S


def test_pagina_de_posts_mudada_nao_quebra():
    assert nov.ler_posts_youtube("<html>nada aqui</html>", AGORA) == []
    assert nov.ler_posts_youtube("var ytInitialData = {quebrado;</script>", AGORA) == []


def test_reddit_tira_megathread_antes_do_modelo(http):
    itens = nov.coletar(dict(nov.TEMA_GENSHIN, consultas=[], youtube=[]), AGORA, http)
    titulos = [i["titulo"] for i in itens]
    assert "7.4 character kit via sakiko" in titulos
    assert "[ GI - 7.2 ] Statue of the seven changes" in titulos   # hífen não corta leak
    assert not any("Megathread" in t for t in titulos)


def test_config_antiga_da_oracle_e_migrada(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_NOVIDADES_DIR", str(tmp_path))
    antigo = dict(nov.TEMA_GENSHIN, feeds=["https://www.reddit.com/r/Genshin_Impact_Leaks/top/.rss?t=day"])
    antigo.pop("youtube")
    nov.salvar_config(dict(nov.PADRAO, temas=[antigo]))
    tema = nov.carregar_config()["temas"][0]
    assert tema["feeds"] == ["https://www.reddit.com/r/Genshin_Impact_Leaks/hot/.rss?limit=50"]
    assert tema["youtube"] == [CANAL]


def test_avaliacao_vai_em_lote_numa_chamada_so():
    chamadas = []
    itens = [dict(titulo=f"n{n}", tema_nome="Genshin", fonte="x") for n in range(5)]
    nov.avaliar(itens, [nov.TEMA_GENSHIN], llm=lambda p: chamadas.append(p) or "[]")
    assert len(chamadas) == 1 and "oficial no YouTube" in chamadas[0]
