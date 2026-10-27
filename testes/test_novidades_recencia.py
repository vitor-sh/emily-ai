"""Vigia só traz novidade recente de verdade: nada sem data, nada de versão que já passou."""
from datetime import datetime

import novidades as nov

AGORA = datetime(2026, 10, 21, 12, 0)
TS = AGORA.timestamp()
CANAL = "UCiS882YPwZt1NfaM0gR0D9Q"
PUB = "Wed, 21 Oct 2026 10:00:00 GMT"

GOOGLE = f"""<rss><channel>
<item><title>Genshin Impact 6.4 Revealed! "Varka" Debuts in Massive 10-Character Update - TechJuice</title>
<link>https://news.google.com/velha</link><pubDate>{PUB}</pubDate></item>
<item><title>Genshin Impact 7.2 livestream date confirmed - Sportskeeda</title>
<link>https://news.google.com/nova</link><pubDate>{PUB}</pubDate></item>
<item><title>Genshin Impact passa de 1.5 million de jogadores - Site</title>
<link>https://news.google.com/num</link><pubDate>{PUB}</pubDate></item>
<item><title>Genshin Impact matéria sem data - Site</title>
<link>https://news.google.com/semdata</link></item>
</channel></rss>"""

VIDEOS = """<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Version 7.3 Special Program | Genshin Impact</title>
<link rel="alternate" href="https://www.youtube.com/watch?v=v73"/><published>2026-10-21T09:00:00+00:00</published></entry>
</feed>"""


class _Resp:
    def __init__(self, corpo):
        self.content = corpo.encode()

    def raise_for_status(self):
        pass


class _Http:
    def __init__(self, rotas):
        self.rotas = rotas

    def get(self, url, **k):
        for pedaco, corpo in self.rotas.items():
            if pedaco in url:
                return _Resp(corpo)
        return _Resp("<rss><channel></channel></rss>")


def _tema(**extra):
    return dict(nov.TEMA_GENSHIN, feeds=[], youtube=[], consultas=["Genshin Impact"], **extra)


def test_versao_velha_do_google_noticias_e_cortada_mesmo_com_data_nova():
    itens = nov.coletar(_tema(), TS, _Http({"news.google.com": GOOGLE}))
    titulos = [i["titulo"] for i in itens]
    assert not any("6.4" in t for t in titulos)
    assert "Genshin Impact 7.2 livestream date confirmed" in titulos


def test_numero_que_nao_e_versao_nao_corta():
    itens = nov.coletar(_tema(), TS, _Http({"news.google.com": GOOGLE}))
    assert any("1.5 million" in i["titulo"] for i in itens)


def test_noticia_sem_data_fica_de_fora():
    itens = nov.coletar(_tema(), TS, _Http({"news.google.com": GOOGLE}))
    assert not any("sem data" in i["titulo"] for i in itens)


def test_video_oficial_sobe_o_piso_na_mesma_coleta():
    tema = dict(nov.TEMA_GENSHIN, feeds=[], consultas=["Genshin Impact"], youtube=[CANAL])
    itens = nov.coletar(tema, TS, _Http({"playlist_id=UULF": VIDEOS, "news.google.com": GOOGLE}))
    titulos = [i["titulo"] for i in itens]
    # Oficial em 7.3: a 7.2 ainda conta (versão anterior), a 6.4 não.
    assert "Version 7.3 Special Program | Genshin Impact" in titulos
    assert "Genshin Impact 7.2 livestream date confirmed" in titulos
    assert not any("6.4" in t for t in titulos)
    assert nov.versao_oficial(itens) == (7, 3)


def test_leak_nao_define_versao_oficial():
    itens = [{"titulo": "[ GI - 8.0 ] kit", "fonte": "Reddit"},
             {"titulo": "Version 7.2 Trailer", "fonte": "Vídeo oficial no YouTube"}]
    assert nov.versao_oficial(itens) == (7, 2)


def test_piso_vira_a_versao_anterior():
    assert nov._piso((7, 2)) == (7, 1)
    assert nov._piso((8, 0)) == (7, 8)
    assert nov._versao_velha("Genshin 6.4 Revealed", (7, 1))
    assert not nov._versao_velha("Genshin 7.1 recap", (7, 1))
    assert not nov._versao_velha("Genshin sem número", (7, 1))


def test_tema_sem_versao_nao_e_filtrado_por_numero():
    tema = dict(nov.TEMA_IA_MODELOS, feeds=[], paginas=[], consultas=["OpenAI new model"])
    rss = f"""<rss><channel><item><title>OpenAI lança GPT-4.5 turbo - Site</title>
    <link>https://news.google.com/g</link><pubDate>{PUB}</pubDate></item></channel></rss>"""
    itens = nov.coletar(tema, TS, _Http({"news.google.com": rss}))
    assert itens and "4.5" in itens[0]["titulo"]


def test_fila_antiga_com_6_4_some_mesmo_sem_video_oficial(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_NOVIDADES_DIR", str(tmp_path))
    tema = dict(nov.TEMA_GENSHIN, feeds=[], consultas=[], youtube=[])
    nov.salvar_config(dict(nov.PADRAO, temas=[tema]))
    nov._gravar_json(nov.ARQ_ESTADO, {"fila": [
        {"id": "v", "tema": "genshin", "titulo": "Genshin Impact 6.4 Revealed! Varka", "nota": 9, "achado": TS}]})
    monkeypatch.setattr(nov, "contexto", lambda *a, **k: {})
    entregues = []
    nov.ciclo(AGORA, http=_Http({}), llm=lambda p: "[]",
              entregar=lambda itens, *a: entregues.append(itens) or "teste", falar=lambda d: d)
    assert nov._estado()["fila"] == [] and not entregues


def test_ciclo_guarda_versao_e_limpa_fila_velha(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_NOVIDADES_DIR", str(tmp_path))
    tema = dict(nov.TEMA_GENSHIN, feeds=[], consultas=[], youtube=[CANAL])
    nov.salvar_config(dict(nov.PADRAO, temas=[tema]))
    nov._gravar_json(nov.ARQ_ESTADO, {"fila": [
        {"id": "a", "tema": "genshin", "titulo": "Genshin 7.0 banner", "nota": 6, "achado": TS},
        {"id": "b", "tema": "genshin", "titulo": "Genshin 7.2 banner", "nota": 6, "achado": TS}]})
    monkeypatch.setattr(nov, "contexto", lambda *a, **k: {})
    nov.ciclo(AGORA, http=_Http({"playlist_id=UULF": VIDEOS}), llm=lambda p: "[]",
              entregar=lambda *a: "teste", falar=lambda d: d)
    est = nov._estado()
    assert est["versoes"]["genshin"] == [7, 3]
    ids = [i["id"] for i in est["fila"]]
    assert "a" not in ids and "b" in ids
