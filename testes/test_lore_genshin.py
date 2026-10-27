"""Biblioteca de lore do Genshin: limpeza, índice, consulta com fonte, teorias e bombas."""
import json
from datetime import datetime

import pytest

import lore_genshin as lore


@pytest.fixture(autouse=True)
def isolado(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_LORE_DIR", str(tmp_path / "lore"))
    monkeypatch.setattr(lore, "_gh_headers", lambda: {})
    lore._construcao.update(rodando=False, erro="", fase="")
    yield


class Resp:
    def __init__(self, dados=None, texto="", status=200):
        self._dados, self.text, self.status_code = dados, texto, status

    def json(self):
        return self._dados


LIVRO_EN = ("—The Fall of Khaenri'ah—\nFive hundred years ago the Eclipse Dynasty of Khaenri'ah was "
            "destroyed by the gods of Celestia. Dainsleif survived the Cataclysm and carries the curse "
            "of immortality. Gold, also called Rhinedottir, created monsters that ravaged Teyvat.\n\n"
            "The Abyss Order now plots revenge against the Heavenly Principles.")
LIVRO_PT = ("—A Queda—\nHá quinhentos anos Khaenri'ah foi destruída pelos deuses de Celestia "
            "no Cataclismo, e a Ordem do Abismo nasceu dessa ruína.")
SRT = ("1\n00:00:01,000 --> 00:00:03,000\nFocalors: I judged myself.\n\n2\n00:00:03,000 --> "
       "00:00:05,000\nFocalors: I judged myself.\n\n3\n00:00:05,000 --> 00:00:09,000\n"
       "Fontaine's people were freed from the prophecy of the Hydro Dragon, Neuvillette.\n"
       "The Heavenly Principles lost their hold over the Primordial Sea.\n")
_ESPADA = ("A blade forged in the Eclipse Dynasty of Khaenri'ah. Its wielder swore "
           "to protect the royal family until the Cataclysm consumed the nation. "
           "The knights of the Crimson Moon carried such blades in battle long ago, "
           "before the Sinner's name was erased from every record.")
TEXTMAP = {"1": "Sword", "2": _ESPADA, "3": _ESPADA}
WIKI_FURINA = ("{{Character Infobox|name=Furina}}\n== Character Story ==\n'''Furina''' played the role "
               "of the [[Hydro Archon]] for five hundred years so that [[Focalors]] could fool the "
               "[[Heavenly Principles]].<ref>{{Ref/Quest|Masquerade}}</ref> She endured alone in "
               "Fontaine while the prophecy loomed over everyone in the court of justice for centuries.")
WIKI_ABYSS = ("== Overview ==\nThe [[Abyss]] is a realm of forbidden knowledge connected to the "
              "fall of [[Khaenri'ah]] and the Cataclysm. Dainsleif warns that it corrupts everything "
              "it touches, and the Abyss Order spreads that corruption across Teyvat.")


WIKI_V71 = ("{{Stub}}\n{{Version\n|title    = A Rekviem for the Underworld\n|version  = 7.1\n"
            "|date     = 2026-09-23\n}}\n==New Content==\n;New Characters\n"
            "* [[File:Vesna Icon.png|35x35px]] \"Snowy Banquet's Sharp Blade\" [[Vesna]] (5-Star)\n"
            ";New Weapons\n* [[Beyond the Chrysalis]]\n;New Quests\n* [[Archon Quest]]\n** [[Chapter VII]]\n"
            "*** Act III - [[White Night, Like a Dream Upon Waking]]\n* [[World Quest]]\n"
            "** [[Upstream Variations]] (requires player to have [[Nefer]])\n;New Areas\n* [[Zapolyarny Palace]]\n")
WIKI_V42 = ("{{Version\n|title    = Masquerade of the Guilty\n|version  = 4.2\n|date     = 2023-11-08\n}}\n"
            ";New Characters\n* [[Furina]]\n;New Quests\n** [[Chapter IV]]: Act V - [[Masquerade of the Guilty]]\n")
WIKI_ATO3 = ("{{Act Infobox|chapter=Chapter VII}}\nThe Tsaritsa returned to Zapolyarny Palace. Vesna used the "
             "Seals of Life against Ronova, who lost her divine authority over death in the snowstorm.")
CUTSCENE_71 = ("1\n00:00:01,000 --> 00:00:04,000\nRonova: The Seals of Life cannot save you, Vesna.\n\n"
               "2\n00:00:04,000 --> 00:00:08,000\nVesna: The White Night ends tonight, like a dream upon waking.\n")


class FakeHttp:
    """Datamine e wiki simulados: o mesmo formato das APIs reais."""

    def __init__(self, sha="abc123"):
        self.sha = sha
        self.pedidos = []

    def get(self, url, params=None, timeout=None, headers=None):
        self.pedidos.append(url)
        p = params or {}
        if url.endswith("/commits"):
            return Resp([{"sha": self.sha, "commit": {"message": "CNRELWin7.1.0"}}])
        if url.endswith("/contents/Readable"):
            return Resp([{"name": "EN", "type": "dir", "sha": "rEN"}, {"name": "PT", "type": "dir", "sha": "rPT"},
                         {"name": "JP", "type": "dir", "sha": "rJP"}])
        if url.endswith("/contents/Subtitle"):
            return Resp([{"name": "EN", "type": "dir", "sha": "sEN"}])
        if url.endswith("/git/trees/rEN"):
            return Resp({"tree": [{"type": "blob", "path": "Book100_EN.txt"}]})
        if url.endswith("/git/trees/rPT"):
            return Resp({"tree": [{"type": "blob", "path": "Book100_PT.txt"}]})
        if url.endswith("/git/trees/sEN"):
            return Resp({"tree": [{"type": "blob", "path": "Cs_4006_FurinaTrial_EN.srt"},
                                  {"type": "blob", "path": "Cs_7101_Snowstorm_EN.srt"}]})
        if url.endswith("Cs_7101_Snowstorm_EN.srt"):
            return Resp(texto=CUTSCENE_71)
        if url.endswith("Book100_EN.txt"):
            return Resp(texto=LIVRO_EN)
        if url.endswith("Book100_PT.txt"):
            return Resp(texto=LIVRO_PT)
        if url.endswith(".srt"):
            return Resp(texto=SRT)
        if "TextMapEN.json" in url:
            return Resp(TEXTMAP)
        if "TextMapPT.json" in url:
            return Resp({})
        if url == lore.WIKI:
            if p.get("list") == "categorymembers" and "Playable" in p.get("cmtitle", ""):
                return Resp({"query": {"categorymembers": [{"title": "Furina"}, {"title": "Furina/Gallery"}]}})
            if p.get("list") == "categorymembers":
                return Resp({"query": {"categorymembers": [{"title": "Abyss"}]}})
            if p.get("list") == "allpages":
                return Resp({"query": {"allpages": [{"title": "Version/7.1"}, {"title": "Version/4.2"},
                                                    {"title": "Version/Gallery"}]}})
            if p.get("prop") == "revisions":
                paginas = []
                for titulo in p["titles"].split("|"):
                    conteudo = {"Abyss": WIKI_ABYSS, "Furina/Lore": WIKI_FURINA,
                                "Version/7.1": WIKI_V71, "Version/4.2": WIKI_V42,
                                "Version/Gallery": "galeria", "White Night, Like a Dream Upon Waking":
                                WIKI_ATO3}.get(titulo)
                    paginas.append({"title": titulo, "missing": True} if conteudo is None else
                                   {"title": titulo, "revisions": [{"slots": {"main": {"content": conteudo}}}]})
                return Resp({"query": {"pages": paginas}})
        return Resp(status=404)


@pytest.fixture
def montada(monkeypatch):
    monkeypatch.setattr(lore, "_paginas_wiki", _paginas_sem_pausa)
    monkeypatch.setattr(lore, "MIN_TRECHOS", 3)  # o fake é pequeno; o mínimo real é pra biblioteca de verdade
    http = FakeHttp()
    return lore.construir(http), http


def _paginas_sem_pausa(http, titulos):
    for i in range(0, len(titulos), 50):
        params = {"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
                  "titles": "|".join(titulos[i:i + 50]), "format": "json", "formatversion": 2}
        for pagina in http.get(lore.WIKI, params=params).json()["query"]["pages"]:
            if not pagina.get("missing"):
                yield pagina["title"], pagina["revisions"][0]["slots"]["main"]["content"]


# (fim dos auxiliares do fake)

# ── Limpeza ──────────────────────────────────────────────────────────

def test_limpa_marcacao_do_jogo_e_legenda_repetida():
    t = lore.limpar_jogo("#<color=#FFD780FF>{NICKNAME}</color>, {M#he}{F#she} came.\\nOk")
    assert t == "Traveler, he came.\nOk"
    s = lore.limpar_srt(SRT)
    assert s.count("I judged myself") == 1 and "-->" not in s


def test_limpa_wiki_sem_template_ref_nem_link():
    t = lore.limpar_wiki(WIKI_FURINA)
    assert "{{" not in t and "<ref" not in t and "[[" not in t
    assert "Hydro Archon" in t and "Character Story:" in t


def test_corta_em_trechos_sem_perder_texto():
    texto = ("Frase longa sobre Khaenri'ah. " * 120).strip()
    partes = lore.cortar(texto, 500)
    assert len(partes) > 3 and all(len(p) <= 760 for p in partes)


def test_etiqueta_entidades_em_ingles_e_portugues():
    padroes = lore._compilar_entidades(lore._entidades())
    assert "Khaenri'ah" in lore.etiquetar(LIVRO_EN, padroes)
    assert "Dainsleif" in lore.etiquetar(LIVRO_EN, padroes)
    assert "Abyss Order" in lore.etiquetar(LIVRO_PT, padroes)  # "Ordem do Abismo"


# ── Construção e consulta ────────────────────────────────────────────

def test_constroi_com_jogo_wiki_cutscene_e_textmap_sem_duplicar(montada):
    r, http = montada
    assert r["contagem"]["jogo"] >= 4 and r["contagem"]["wiki"] >= 2
    assert not any("rJP" in u for u in http.pedidos)          # só EN e PT
    con = lore._conectar()
    fontes = [f for (f,) in con.execute("SELECT fonte FROM trechos").fetchall()]
    con.close()
    assert sum("TextMap EN" in f for f in fontes) == 1          # string repetida entra uma vez
    assert any(f.startswith("Cutscene") for f in fontes)
    assert any(f == "Wiki: Furina/Lore" for f in fontes)


def test_consulta_varias_buscas_junta_pontas_com_fonte(montada):
    r = lore.consultar(["Khaenri'ah cataclysm", "Rhinedottir Gold monsters", "Focalors judged"])
    fontes = " ".join(t["fonte"] for t in r["trechos"])
    assert "Book100" in fontes and "Cutscene" in fontes
    texto = lore.formatar(r)
    assert "CÂNONE (texto do jogo)" in texto and "nunca trate leak" in texto


def test_consulta_por_idioma_e_sem_resultado(montada):
    so_pt = lore.consultar(["Khaenri'ah Celestia"], idioma="pt")
    assert so_pt["trechos"] and all(t["idioma"] == "pt" for t in so_pt["trechos"])
    vazio = lore.consultar(["xyzzyinexistente"])
    assert "Não achei nada" in lore.formatar(vazio)


def test_consulta_sem_biblioteca_explica_em_vez_de_quebrar():
    with pytest.raises(lore.LoreErro, match="ainda não foi montada"):
        lore.consultar(["Furina"])


def test_construcao_que_falha_mantem_biblioteca_anterior(montada):
    class Quebrado(FakeHttp):
        def get(self, url, **kw):
            if "TextMapEN" in url:
                raise lore.LoreErro("caiu no meio")
            return super().get(url, **kw)
    with pytest.raises(lore.LoreErro):
        lore.construir(Quebrado(sha="novo"))
    assert lore._versao_local().startswith("abc123")
    assert lore.consultar(["Dainsleif"])["trechos"]


# ── Leaks, teorias e bombas ──────────────────────────────────────────

def test_leak_do_vigia_entra_separado_e_pode_ser_filtrado(montada):
    n = lore.registrar_novidades([
        {"id": "r1", "tema": "genshin", "titulo": "Khaenri'ah princess leak: Dainsleif returns in 7.2",
         "fonte": "r/Genshin_Impact_Leaks", "link": "https://reddit.com/x", "ts": 1},
        {"id": "x1", "tema": "ia_modelos", "titulo": "GPT novo", "fonte": "Blog oficial da OpenAI"},
    ])
    assert n == 1
    com = lore.consultar(["Dainsleif returns"])
    assert any(t["tipo"] == "leak" for t in com["trechos"])
    sem = lore.consultar(["Dainsleif returns"], incluir_leaks=False)
    assert all(t["tipo"] != "leak" for t in sem["trechos"])
    assert "LEAK (não confirmado)" in lore.formatar(com)


def test_teoria_salva_entra_no_indice_e_sobrevive_a_reconstrucao(montada):
    lore.teoria_salvar("Dainsleif é o Sinner", "Dainsleif seria o Sinner de Khaenri'ah",
                       apoia="fala da maldição", palavras="Dainsleif; Sinner")
    lore.teoria_salvar("Dainsleif é o Sinner", contradiz="Sinner é mais antigo")
    teorias = lore.teoria_listar()["teorias"]
    assert len(teorias) == 1 and teorias[0]["contradiz"] == ["Sinner é mais antigo"]
    assert any(t["tipo"] == "teoria" for t in lore.consultar(["Sinner Dainsleif"])["trechos"])
    lore.construir(FakeHttp())
    assert any(t["tipo"] == "teoria" for t in lore.consultar(["Sinner Dainsleif"])["trechos"])
    assert lore.teoria_esquecer("sinner")["ok"]
    assert not any(t["tipo"] == "teoria" for t in lore.consultar(["Sinner Dainsleif"])["trechos"])


def test_leak_que_bate_na_teoria_vira_bomba_e_iniciativa(montada):
    lore.teoria_salvar("Dainsleif é o Sinner", "ideia", palavras="Dainsleif; Sinner")
    lore.registrar_novidades([{"id": "r9", "tema": "genshin", "fonte": "r/Genshin_Impact_Leaks",
                               "titulo": "Dainsleif confirmed as the Sinner in 7.3", "link": "l"}])
    bomba = lore.bomba_pendente({})
    assert bomba and bomba["tipo"] == "lore" and "Dainsleif é o Sinner" in bomba["dados"]
    import iniciativas as ini
    import novidades as nov
    import rotina
    evs = [e for e in ini.detectar({"presente": True}, rotina._vazio(), {"vistos": {}}, datetime.now())
           if e["tipo"] == "lore"]
    assert evs and evs[0]["chave"] == bomba["chave"]
    assert lore.bomba_pendente({bomba["chave"][len("lore:"):]: 1}) is None


def test_versao_nova_do_datamine_reindexa_e_anota_bomba(montada):
    lore.construir(FakeHttp(sha="def456"))
    assert lore._versao_local().startswith("def456")
    assert "datamine do Genshin atualizou" in lore.bomba_pendente({})["dados"]


# ── Versões do jogo ──────────────────────────────────────────────────

def test_le_pagina_de_versao_da_wiki():
    v = lore.ler_pagina_versao("Version/7.1", WIKI_V71)
    assert v["numero"] == "7.1" and v["titulo"] == "A Rekviem for the Underworld" and v["data"] == "2026-09-23"
    assert v["personagens"] == ["Vesna"]
    assert v["quests"] == ["White Night, Like a Dream Upon Waking", "Upstream Variations"]  # sem Nefer/Chapter
    assert v["areas"] == ["Zapolyarny Palace"]
    assert lore.ler_pagina_versao("Version/Gallery", "galeria") == {}
    luna = lore.ler_pagina_versao("Version/Luna II", "{{Version\n|version  = Luna II\n|number   = 6.1\n}}")
    assert luna["numero"] == "6.1" and luna["nome"] == "Luna II"


def test_reconhece_versao_citada_de_varios_jeitos():
    versoes = {"4.2": {"nome": "4.2"}, "6.1": {"nome": "Luna II"}, "7.1": {"nome": "7.1"}}
    assert lore.versoes_citadas(["o que teve na 7.1?"], versoes) == ["7.1"]
    assert lore.versoes_citadas(["quest da versão 4.2 da Furina"], versoes) == ["4.2"]
    assert lore.versoes_citadas(["lore da Luna II"], versoes) == ["6.1"]
    assert lore.versoes_citadas(["9.9 inexistente", "Pyro 5 estrelas"], versoes) == []


def test_busca_por_versao_puxa_resumo_wiki_e_texto_do_jogo_da_versao(montada):
    assert lore.json.loads(json.dumps(lore._ler_json("versoes.json", {})))["7.1"]["quests"]
    r = lore.consultar(["7.1"])
    fontes = [t["fonte"] for t in r["trechos"]]
    assert fontes[0] == "Wiki: Version/7.1"                              # resumo da versão primeiro
    assert any("White Night" in f for f in fontes)                       # página da quest, marcada 7.1
    assert any(f.startswith("Cutscene") and "Snowstorm" in f for f in fontes)  # texto do jogo pelo nome
    assert not any("Furina" in f for f in fontes)                        # nada da 4.2
    texto = lore.formatar(r)
    assert texto.startswith("VERSÃO CITADA: Version 7.1")
    # Versão + tema: o tema dentro da versão vem na frente.
    r2 = lore.consultar(["Ronova 7.1", "Seals of Life"])
    assert r2["trechos"][0]["texto"].count("Ronova") or "Ronova" in r2["trechos"][1]["texto"]
    con = lore._conectar()
    marcadas = dict(con.execute("SELECT titulo, versao FROM trechos WHERE tipo='wiki'").fetchall())
    con.close()
    assert marcadas["White Night, Like a Dream Upon Waking"] == "7.1"
    assert marcadas["Version 4.2"] == "4.2" and marcadas["Abyss"] == ""


def test_biblioteca_de_formato_antigo_e_remontada_e_continua_consultavel(montada, monkeypatch):
    con = lore._conectar()
    con.execute("INSERT OR REPLACE INTO meta VALUES ('formato', '1')")
    con.commit()
    con.close()
    pedidos = []
    monkeypatch.setattr(lore, "construir_em_segundo_plano", lambda http=None, motivo="": pedidos.append(motivo))
    lore.no_ciclo(agora_ts=10**10)
    assert pedidos and "formato" in pedidos[0]
    # Índice antigo, sem a coluna versao: consulta não quebra.
    caminho = lore._db_caminho()
    caminho.unlink()
    velho = lore.sqlite3.connect(str(caminho))
    velho.execute("CREATE TABLE meta (chave TEXT PRIMARY KEY, valor TEXT)")
    velho.execute("CREATE VIRTUAL TABLE trechos USING fts5(texto, titulo, etiquetas, fonte UNINDEXED, "
                  "tipo UNINDEXED, idioma UNINDEXED, link UNINDEXED, ts UNINDEXED)")
    velho.execute("INSERT INTO trechos VALUES ('Vesna sang in the White Night snow', 'x', '', 'Cutscene: x', "
                  "'jogo', 'en', '', 0)")
    velho.commit()
    velho.close()
    r = lore.consultar(["7.1"])
    assert any("Vesna" in t["texto"] for t in r["trechos"])


def test_no_ciclo_so_reindexa_quando_a_versao_muda(montada, monkeypatch):
    chamadas = []
    monkeypatch.setattr(lore, "construir_em_segundo_plano", lambda http=None, motivo="": chamadas.append(motivo))
    lore.no_ciclo(10**10, FakeHttp())                  # mesma versão
    assert chamadas == []
    lore._gravar_json("estado.json", {})
    lore.no_ciclo(10**10, FakeHttp(sha="zzz"))
    assert chamadas == ["versão nova do datamine"]


def test_atender_pela_ferramenta(montada):
    assert "Biblioteca pronta" in lore.atender({"acao": "status"})["mensagem"]
    assert "Book100" in lore.atender({"acao": "consultar", "perguntas": ["Eclipse Dynasty"]})["mensagem"]
    with pytest.raises(lore.LoreErro):
        lore.atender({"acao": "inventada"})


def test_ferramenta_registrada_e_roda_na_oracle():
    import ferramentas as f
    import cloud_runtime_client as c
    assert "lore_genshin" in f.CATALOGO
    assert "lore_genshin" in c.FERRAMENTAS_LOCAIS_NA_NUVEM
