"""Pesquisa de instalação respeita o sistema em que a Emily está rodando."""

from types import SimpleNamespace


def test_busca_sem_brave_consulta_fontes_publicas(monkeypatch):
    import pesquisa
    monkeypatch.setattr(pesquisa, "BRAVE_API_KEY", "")
    tarefas = pesquisa._tarefas_gratis("exemplo", {"nome": "rápida"}, "geral")
    assert {"wikipedia", "noticias"} <= tarefas.keys()


def test_chaves_de_busca_respeitam_perfil(monkeypatch, tmp_path):
    import emily_bootstrap as bootstrap
    import emily_paths
    import emily_primeiro_inicio

    monkeypatch.setattr(bootstrap, "os", SimpleNamespace(name="nt", getenv=bootstrap.os.getenv,
                                                        environ=bootstrap.os.environ))
    privado = tmp_path / "busca.env"
    privado.write_text("BRAVE_API_KEY=privada\nYOUTUBE_API_KEY=video\nOUTRA_CHAVE=ignorada\n")
    monkeypatch.setattr(emily_paths, "arquivo_dados", lambda nome: privado)
    monkeypatch.setattr(emily_primeiro_inicio, "pasta_perfil", lambda: tmp_path / "publico")
    for nome in ("BRAVE_API_KEY", "YOUTUBE_API_KEY", "OUTRA_CHAVE", "EMILY_PUBLIC_MODE"):
        monkeypatch.delenv(nome, raising=False)
    bootstrap.carregar_chave_busca_local()
    assert bootstrap.os.getenv("BRAVE_API_KEY") == "privada"
    assert bootstrap.os.getenv("YOUTUBE_API_KEY") == "video"
    assert bootstrap.os.getenv("OUTRA_CHAVE") is None

    monkeypatch.setenv("EMILY_PUBLIC_MODE", "1")
    bootstrap.carregar_chave_busca_local()
    assert bootstrap.os.getenv("BRAVE_API_KEY") is None
    assert bootstrap.os.getenv("YOUTUBE_API_KEY") is None

    dados_publicos = tmp_path / "publico" / "dados"
    dados_publicos.mkdir(parents=True)
    (dados_publicos / "busca.env").write_text("BRAVE_API_KEY=publica\n")
    bootstrap.carregar_chave_busca_local()
    assert bootstrap.os.getenv("BRAVE_API_KEY") == "publica"


def test_pesquisa_de_comando_no_windows_nao_recomenda_linux(monkeypatch):
    import pesquisa

    consultas = []

    class Resposta:
        status_code = 200
        ok = True

        def json(self):
            return {"web": {"results": [{"title": "Instalação oficial", "url": "https://example.com"}]}}

    monkeypatch.setattr(pesquisa, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(pesquisa, "BRAVE_API_KEY", "chave-de-teste")
    monkeypatch.setattr(pesquisa.requests, "get", lambda *args, **kwargs:
                        consultas.append(kwargs["params"]["q"]) or Resposta())

    resposta = pesquisa.pesquisar_comando("exemplo")

    assert "Windows 11" in consultas[0]
    assert "linux" not in consultas[0].lower()
    assert "Windows 11" in resposta
    assert "distro" not in resposta.lower()
