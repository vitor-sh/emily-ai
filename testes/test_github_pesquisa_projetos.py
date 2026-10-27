"""Pesquisa de projetos de referência no GitHub (github_api.pesquisar_projetos).

A API é simulada: nenhum teste vai à rede.
"""
import base64
from datetime import datetime, timezone
from urllib.parse import unquote

import pytest

import github_api

AGORA = datetime(2026, 10, 18, tzinfo=timezone.utc)


def _b64(texto):
    return {"content": base64.b64encode(texto.encode()).decode()}


def _repo(nome, estrelas, pushed="2026-09-01T00:00:00Z", issues=10,
          licenca="MIT", archived=False, fork=False):
    return {
        "full_name": nome, "html_url": f"https://github.com/{nome}",
        "description": f"descrição de {nome}", "language": "Python",
        "stargazers_count": estrelas, "forks_count": estrelas // 10,
        "open_issues_count": issues, "pushed_at": pushed, "archived": archived,
        "fork": fork, "topics": ["assistant"],
        "license": {"spdx_id": licenca} if licenca else None,
    }


def test_query_monta_filtros():
    q = github_api._montar_query("voice assistant", linguagem="python",
                                 estrelas_min=100, atualizado_meses=12,
                                 topico="Speech Recognition", agora=AGORA)
    assert "voice assistant" in q
    assert "topic:speech-recognition" in q
    assert "language:python" in q
    assert "stars:>=100" in q
    assert "pushed:>=2025-10-23" in q
    assert "archived:false" in q


def test_confianca_projeto_saudavel_vs_abandonado():
    bom = github_api.avaliar_confianca(_repo("a/bom", 20000, issues=300),
                                       contribuidores=100, tem_release=True,
                                       scorecard=7.5, agora=AGORA)
    assert bom["rotulo"] == "confiável" and bom["nota"] >= 85

    velho = github_api.avaliar_confianca(
        _repo("a/velho", 20000, pushed="2022-01-01T00:00:00Z"),
        contribuidores=50, tem_release=True, agora=AGORA)
    assert velho["rotulo"] == "abandonado"

    arquivado = github_api.avaliar_confianca(_repo("a/arq", 5000, archived=True),
                                             agora=AGORA)
    assert arquivado["rotulo"] == "abandonado"
    assert any("ARQUIVADO" in m for m in arquivado["motivos"])


def test_estrela_sozinha_nao_garante_confianca():
    # muita estrela, mas sem licença, 1 contribuidor e issues demais
    av = github_api.avaliar_confianca(_repo("a/hype", 3000, issues=2000, licenca=None),
                                      contribuidores=1, tem_release=False, agora=AGORA)
    assert av["rotulo"] in ("ok", "fraco")
    assert any("licença" in m for m in av["motivos"])


class FakeAPI:
    def __init__(self, repos, readmes=None, raiz=None, docs=None):
        self.repos = repos
        self.readmes = readmes or {}
        self.raiz = raiz or {}
        self.docs = docs or {}
        self.chamadas = []

    def __call__(self, method, path, corpo=None):
        self.chamadas.append(path)
        assert method == "GET", "pesquisa nunca pode escrever"
        if path.startswith("/search/repositories"):
            return {"items": self.repos}
        nome = "/".join(path.split("/")[2:4])
        resto = path.split(nome, 1)[1]
        if resto.startswith("/contributors"):
            return [{}] * 30
        if resto.startswith("/releases"):
            return [{"tag_name": "v1"}]
        if resto == "/readme":
            if nome in self.readmes:
                return _b64(self.readmes[nome])
            raise github_api.ErroGitHub("404")
        if resto == "/contents":
            return self.raiz.get(nome, [])
        if resto.startswith("/contents/"):
            caminho = unquote(resto[len("/contents/"):])
            if caminho == "docs":
                return [{"path": p, "type": "file"} for p in self.docs.get(nome, {})
                        if p.startswith("docs/")]
            if caminho in self.docs.get(nome, {}):
                return _b64(self.docs[nome][caminho])
        raise github_api.ErroGitHub("404")


@pytest.fixture
def sem_rede(monkeypatch):
    monkeypatch.setattr(github_api, "_nota_scorecard", lambda nome: None)


def test_pesquisa_le_readme_e_docs_e_ordena(monkeypatch, sem_rede):
    fake = FakeAPI(
        repos=[_repo("x/pequeno", 80, issues=50, licenca=None),
               _repo("x/grande", 9000, issues=100)],
        readmes={"x/grande": "# Grande\nComo funciona", "x/pequeno": "# Pequeno"},
        raiz={"x/grande": [{"path": "src", "type": "dir"},
                           {"path": "docs", "type": "dir"},
                           {"path": "ARCHITECTURE.md", "type": "file"}]},
        docs={"x/grande": {"ARCHITECTURE.md": "camadas: core e plugins",
                           "docs/design.md": "decisões de design"}},
    )
    monkeypatch.setattr(github_api, "_api", fake)
    saida = github_api.pesquisar_projetos("voice assistant", parar_se_excelente=False)

    assert "x/grande" in saida and "x/pequeno" in saida
    assert saida.index("### x/grande") < saida.index("### x/pequeno")
    assert "Como funciona" in saida
    assert "camadas: core e plugins" in saida
    assert "decisões de design" in saida
    assert "Raiz: src/, docs/, ARCHITECTURE.md" in saida
    assert all(not p.startswith("/repos/x/") or "/git/" not in p for p in fake.chamadas)


def test_para_cedo_quando_acha_um_excelente(monkeypatch):
    monkeypatch.setattr(github_api, "_nota_scorecard", lambda nome: 9.0)
    um = _repo("top/um", 50000, issues=100)
    um.update(description="Agent framework", topics=["agent", "framework"])
    fake = FakeAPI(repos=[um, _repo("top/dois", 40000)],
                   readmes={"top/um": "# ótimo", "top/dois": "# outro"})
    monkeypatch.setattr(github_api, "_api", fake)
    saida = github_api.pesquisar_projetos("agent framework")
    assert "Parei cedo: top/um" in saida
    assert "### top/dois" not in saida
    assert not any(p.startswith("/repos/top/dois") for p in fake.chamadas)


def test_sem_resultado_da_dica(monkeypatch, sem_rede):
    monkeypatch.setattr(github_api, "_api", FakeAPI(repos=[]))
    saida = github_api.pesquisar_projetos("coisa inexistente", estrelas_min=500)
    assert "Não achei" in saida and "inglês" in saida


def test_planeja_buscas_complementares():
    buscas = github_api._planejar_buscas("chat interface llm", alternativas=["chatgpt clone"])
    consultas = [b["consulta"] for b in buscas]
    topicos = [b["topico"] for b in buscas]
    assert "chat interface llm" in consultas
    assert "chatgpt clone" in consultas
    assert "chat OR interface OR llm" in consultas
    assert "llm" in topicos and "chat-interface" in topicos
    assert any(b["ordem"] == "" for b in buscas)  # melhor correspondência também
    assert len(buscas) <= 8


def _repo_desc(nome, estrelas, descricao, topicos):
    r = _repo(nome, estrelas)
    r.update(description=descricao, topics=topicos)
    return r


class BuscaPorQuery(FakeAPI):
    """Devolve repos diferentes conforme a query, como o GitHub (AND de palavras)."""
    def __init__(self, por_palavra, **kw):
        super().__init__(repos=[], **kw)
        self.por_palavra = por_palavra

    def __call__(self, method, path, corpo=None):
        if path.startswith("/search/repositories"):
            self.chamadas.append(path)
            q = unquote(path.split("q=", 1)[1].split("&", 1)[0])
            itens = []
            for chave, repos in self.por_palavra.items():
                if chave in q:
                    itens += repos
            return {"items": itens}
        return super().__call__(method, path, corpo)


def test_acha_projeto_que_nao_tem_todas_as_palavras(monkeypatch, sem_rede):
    # o caso real: 'chat interface llm' não achava o Open WebUI ("AI Interface")
    webui = _repo_desc("open-webui/open-webui", 150000, "User-friendly AI Interface",
                       ["llm", "llm-ui", "webui"])
    pequeno = _repo_desc("x/chat-interface-llm", 600, "chat interface for llm", ["chat"])
    fake = BuscaPorQuery({"chat interface llm": [pequeno], "topic:llm": [webui]})
    monkeypatch.setattr(github_api, "_api", fake)
    saida = github_api.pesquisar_projetos("chat interface llm", max_analisar=0)
    assert "open-webui/open-webui" in saida and "x/chat-interface-llm" in saida
    assert len([p for p in fake.chamadas if p.startswith("/search/")]) > 2


def test_ordem_junta_relevancia_e_estrelas():
    termos = github_api._termos("chat interface llm")
    gigante_fora = _repo_desc("a/gigante", 250000, "The agent that grows with you", [])
    certeiro = _repo_desc("b/webui", 150000, "AI chat interface for LLM", ["llm"])
    assert github_api._ordem_busca(certeiro, termos) > github_api._ordem_busca(gigante_fora, termos)


def test_afrouxa_filtro_quando_vem_pouco(monkeypatch, sem_rede):
    velho = _repo("v/velho", 120, pushed="2023-01-01T00:00:00Z")
    fake = BuscaPorQuery({"stars:>=100": [velho]})  # só aparece com filtro afrouxado
    monkeypatch.setattr(github_api, "_api", fake)
    saida = github_api.pesquisar_projetos("coisa rara", estrelas_min=500, max_analisar=0)
    assert "v/velho" in saida and "menos estrelas" in saida


def test_limite_de_busca_no_meio_usa_o_que_ja_tem(monkeypatch, sem_rede):
    chamadas = []

    def api(method, path, corpo=None):
        if path.startswith("/search/"):
            chamadas.append(path)
            if len(chamadas) > 1:
                raise github_api.ErroGitHub("GitHub negou acesso (403). rate limit")
            return {"items": [_repo("ok/um", 900)]}
        raise github_api.ErroGitHub("404")

    monkeypatch.setattr(github_api, "_api", api)
    saida = github_api.pesquisar_projetos("voice assistant", max_analisar=0)
    assert "ok/um" in saida and "403" not in saida


def test_nao_para_cedo_em_projeto_fora_do_tema(monkeypatch):
    monkeypatch.setattr(github_api, "_nota_scorecard", lambda nome: 9.0)
    fake = FakeAPI(repos=[_repo("top/um", 50000, issues=100), _repo("top/dois", 40000)],
                   readmes={"top/um": "# ótimo", "top/dois": "# outro"})
    monkeypatch.setattr(github_api, "_api", fake)
    saida = github_api.pesquisar_projetos("agent framework")
    assert "Parei cedo" not in saida and "### top/dois" in saida


def test_erro_da_api_vira_texto(monkeypatch):
    def quebra(*a, **k):
        raise github_api.ErroGitHub("GitHub negou acesso (403). rate limit")
    monkeypatch.setattr(github_api, "_api", quebra)
    assert "403" in github_api.pesquisar_projetos("qualquer")


def test_ferramenta_registrada_e_somente_leitura(monkeypatch):
    import ferramentas
    f = ferramentas.CATALOGO["github_pesquisar_projetos"]
    assert f.grupo == "github" and f.somente_leitura and f.paralelizavel
    assert f.obrigatorios == ["consulta"]
    capturado = {}

    def fake(consulta, **kw):
        capturado.update(kw, consulta=consulta)
        return "ok"
    monkeypatch.setattr(github_api, "pesquisar_projetos", fake)
    assert f.executar(consulta="rag", linguagem="python", estrelas_min="200") == "ok"
    assert capturado["estrelas_min"] == 200 and capturado["linguagem"] == "python"
    assert capturado["max_analisar"] == 5 and capturado["parar_se_excelente"] is True


# ---- expansão por tópicos, listas awesome e cache --------------------------

@pytest.fixture(autouse=True)
def _cache_limpo():
    github_api.limpar_cache()
    yield
    github_api.limpar_cache()


class APIRoteada(FakeAPI):
    """Busca por pedaço de query + repos individuais (/repos/dono/nome)."""
    def __init__(self, por_query, avulsos=None, **kw):
        super().__init__(repos=[], **kw)
        self.por_query = por_query
        self.avulsos = avulsos or {}

    def __call__(self, method, path, corpo=None):
        assert method == "GET"
        if path.startswith("/search/repositories"):
            self.chamadas.append(path)
            q = unquote(path.split("q=", 1)[1].split("&", 1)[0])
            itens = []
            for chave, repos in self.por_query.items():
                if chave in q:
                    itens += [r for r in repos if r not in itens]
            return {"items": itens}
        partes = path.split("?")[0].split("/")
        if len(partes) == 4 and partes[1] == "repos":
            self.chamadas.append(path)
            nome = f"{partes[2]}/{partes[3]}"
            if nome in self.avulsos:
                return self.avulsos[nome]
            raise github_api.ErroGitHub("404")
        return super().__call__(method, path, corpo)


def _buscas(fake):
    return [unquote(p) for p in fake.chamadas if p.startswith("/search/")]


def test_descobre_topico_repetido_e_acha_projeto_que_escapava(monkeypatch, sem_rede):
    # LibreChat não tem 'chat interface llm', mas os melhores resultados
    # compartilham o tópico 'chatgpt', que leva até ele.
    a = _repo_desc("a/chat-ui", 5000, "chat interface for llm", ["chatgpt", "llm", "python"])
    b = _repo_desc("b/llm-chat", 3000, "llm chat interface", ["chatgpt", "llm", "python"])
    libre = _repo_desc("danny-avila/LibreChat", 46000, "Enhanced ChatGPT Clone", ["chatgpt"])
    fake = APIRoteada({"chat interface llm": [a, b], "topic:chatgpt": [libre]})
    monkeypatch.setattr(github_api, "_api", fake)
    saida = github_api.pesquisar_projetos("chat interface llm", max_analisar=0,
                                          usar_awesome=False)
    assert "danny-avila/LibreChat" in saida
    assert "Tópicos descobertos" in saida and "chatgpt" in saida
    # genérico (linguagem) não vira sinônimo
    assert not any("topic:python" in q for q in _buscas(fake))
    # a busca do tópico vai junto das palavras da consulta, não sozinha
    assert any("topic:chatgpt" in q and "chat OR interface OR llm" in q
               for q in _buscas(fake))


def test_topico_descoberto_sobe_na_ordem():
    termos = github_api._termos("chat interface llm")
    base = [_repo_desc(f"z/r{i}", 90000 - i, "chat interface llm", ["llm"]) for i in range(20)]
    libre = _repo_desc("l/libre", 46000, "Enhanced ChatGPT Clone", ["chatgpt", "openai"])
    ordem = sorted(base + [libre], key=lambda r: github_api._ordem_busca(r, termos),
                   reverse=True)
    assert [r["full_name"] for r in ordem[:15]].count("l/libre") == 0
    final = github_api._reservar_vagas(ordem, [libre], termos, ["chatgpt", "openai"])
    nomes = [r["full_name"] for r in final]
    assert nomes.index("l/libre") == 5          # entra no topo
    assert nomes[:5] == [r["full_name"] for r in ordem[:5]]  # sem empurrar os certeiros
    assert len(final) == len(ordem)


def test_lista_awesome_fora_do_tema_e_ignorada(monkeypatch, sem_rede):
    principal = _repo_desc("x/fm", 900, "terminal file manager", [])
    react = _repo_desc("y/awesome-react-generator", 500,
                       "generate react files from the terminal", ["react"])
    react["name"] = "awesome-react-generator"
    fake = APIRoteada({"terminal file manager": [principal], "awesome": [react]})
    monkeypatch.setattr(github_api, "_api", fake)
    saida = github_api.pesquisar_projetos("terminal file manager", max_analisar=0)
    assert "Lista awesome" not in saida


def test_ia_generico_nao_vira_sinonimo():
    termos = github_api._termos("chat interface llm")
    repos = [_repo_desc("a/x", 900, "chat interface llm", ["ai", "chatgpt"]),
             _repo_desc("b/y", 800, "llm chat interface", ["ai", "chatgpt"])]
    assert github_api._topicos_descobertos(repos, termos, set()) == ["chatgpt"]


def test_awesome_tenta_outro_par_de_palavras(monkeypatch, sem_rede):
    principal = _repo_desc("x/chat", 900, "chat interface llm", [])
    lista = _repo_desc("t/awesome-chat-llm", 500, "lista", ["awesome"])
    lista["name"] = "awesome-chat-llm"
    fake = APIRoteada({"chat interface llm": [principal], "awesome chat llm": [lista]},
                      readmes={"t/awesome-chat-llm": "# lista"})
    monkeypatch.setattr(github_api, "_api", fake)
    saida = github_api.pesquisar_projetos("chat interface llm", max_analisar=0)
    assert "Lista awesome consultada: t/awesome-chat-llm" in saida


def test_topico_que_aparece_uma_vez_so_nao_expande():
    termos = github_api._termos("vector database")
    repos = [_repo_desc("a/x", 900, "vector database", ["vector", "embeddings"]),
             _repo_desc("b/y", 800, "vector database fast", ["vector", "ann"])]
    assert github_api._topicos_descobertos(repos, termos, set()) == []


def test_lista_awesome_traz_projetos_citados(monkeypatch, sem_rede):
    principal = _repo_desc("x/vector-db", 900, "vector database", ["vector-database"])
    lista = _repo_desc("someone/awesome-vector-database", 2000, "awesome list", ["awesome"])
    lista["name"] = "awesome-vector-database"
    readme = ("# Awesome\n"
              "- [Qdrant](https://github.com/qdrant/qdrant) - vector database in Rust\n"
              "- [Sponsor](https://github.com/sponsors/fulano)\n"
              "- [Velho](https://github.com/velho/arquivado) - vector database\n"
              "- [Fraco](https://github.com/pouca/estrela) - vector database\n")
    qdrant = _repo_desc("qdrant/qdrant", 20000, "High-performance search engine", [])
    arquivado = _repo_desc("velho/arquivado", 5000, "old", [])
    arquivado["archived"] = True
    fraco = _repo_desc("pouca/estrela", 3, "tiny", [])
    fake = APIRoteada({"vector database": [principal], "awesome vector": [lista]},
                      avulsos={"qdrant/qdrant": qdrant, "velho/arquivado": arquivado,
                               "pouca/estrela": fraco},
                      readmes={"someone/awesome-vector-database": readme})
    monkeypatch.setattr(github_api, "_api", fake)
    saida = github_api.pesquisar_projetos("vector database", max_analisar=0)
    assert "Lista awesome consultada: someone/awesome-vector-database" in saida
    assert "qdrant/qdrant" in saida and "[awesome]" in saida
    assert "velho/arquivado" not in saida      # arquivado fica de fora
    assert "pouca/estrela" not in saida        # abaixo das estrelas mínimas
    assert not any("sponsors" in p for p in fake.chamadas)


def test_links_da_lista_priorizam_linhas_do_tema():
    readme = ("- [A](https://github.com/a/nada) - outra coisa\n"
              "- [B](https://github.com/b/vetor) - vector database\n"
              "- [B de novo](https://github.com/b/vetor)\n"
              "- [Mais listas](https://github.com/sindresorhus/awesome) - vector\n")
    links = github_api._links_da_lista(readme, ["vector", "database"], "eu/awesome")
    assert links == ["b/vetor", "a/nada"]


def test_awesome_com_erro_nao_derruba_a_pesquisa(monkeypatch, sem_rede):
    principal = _repo_desc("x/vector-db", 900, "vector database", ["vector-database"])
    fake = APIRoteada({"vector database": [principal]})
    def api(method, path, corpo=None):
        if "awesome" in unquote(path):
            raise github_api.ErroGitHub("GitHub negou acesso (403). rate limit")
        return fake(method, path, corpo)
    monkeypatch.setattr(github_api, "_api", api)
    saida = github_api.pesquisar_projetos("vector database", max_analisar=0)
    assert "x/vector-db" in saida and "Lista awesome" not in saida


def test_cache_evita_repetir_chamadas(monkeypatch, sem_rede):
    fake = FakeAPI(repos=[_repo("x/grande", 9000)], readmes={"x/grande": "# oi"})
    monkeypatch.setattr(github_api, "_api", fake)
    github_api.pesquisar_projetos("voice assistant", parar_se_excelente=False)
    antes = len(fake.chamadas)
    saida = github_api.pesquisar_projetos("voice assistant", parar_se_excelente=False)
    assert len(fake.chamadas) == antes          # nada novo foi ao GitHub
    assert "Reaproveitei" in saida


def test_cache_expira(monkeypatch, sem_rede):
    fake = FakeAPI(repos=[_repo("x/a", 900)])
    monkeypatch.setattr(github_api, "_api", fake)
    relogio = [1000.0]
    monkeypatch.setattr(github_api.time, "monotonic", lambda: relogio[0])
    github_api.buscar_repos("tema")
    github_api.buscar_repos("tema")
    assert len(fake.chamadas) == 1
    relogio[0] += github_api._CACHE_TTL + 1
    github_api.buscar_repos("tema")
    assert len(fake.chamadas) == 2


def test_cache_nao_guarda_erro(monkeypatch):
    estado = {"n": 0}
    def api(method, path, corpo=None):
        estado["n"] += 1
        if estado["n"] == 1:
            raise github_api.ErroGitHub("GitHub respondeu 502: erro")
        return {"items": []}
    monkeypatch.setattr(github_api, "_api", api)
    with pytest.raises(github_api.ErroGitHub):
        github_api.buscar_repos("tema")
    assert github_api.buscar_repos("tema") == []


def test_cache_devolve_copia(monkeypatch):
    monkeypatch.setattr(github_api, "_api", lambda *a, **k: {"items": [{"full_name": "a/b"}]})
    github_api.buscar_repos("tema")[0]["full_name"] = "estragado"
    assert github_api.buscar_repos("tema")[0]["full_name"] == "a/b"
