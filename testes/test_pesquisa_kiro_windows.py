"""Pesquisa unificada (10/12/2026): links do Kiro somados ao conteúdo da Brave.

O Kiro acha cerca de 10 sites com uma ou duas frases cada. A Brave acha 2 ou 3
com trechos longos. A pesquisa junta os dois e lê as páginas que só o Kiro achou.
"""
import pesquisa
import fontes_extras as fx


class _Resposta:
    def __init__(self, dados, ok=True):
        self._dados, self.ok = dados, ok

    def raise_for_status(self):
        if not self.ok:
            raise fx.requests.HTTPError("500")

    def json(self):
        return self._dados


def _kiro(*itens):
    return {"content": [{"type": "server_tool_use"},
                        {"type": "web_search_tool_result", "content": list(itens)},
                        {"type": "text", "text": "resumo do modelo, ignorado"}]}


def test_kiro_busca_le_os_resultados_nativos(monkeypatch):
    monkeypatch.setattr(fx, "_chave_kiro", lambda: "chave")
    enviado = {}

    def post(url, **kw):
        enviado.update(kw["json"], headers=kw["headers"])
        return _Resposta(_kiro(
            {"url": "https://a.com/x", "title": "A", "encrypted_content": "trecho a", "page_age": "None"},
            {"url": "javascript:alert(1)", "title": "ruim"},
            {"url": "https://b.com/y", "title": "B", "snippet": "trecho b", "page_age": "2026-12-01"}))

    monkeypatch.setattr(fx.requests, "post", post)
    itens = fx.kiro_busca("viajante estátua")
    assert [i["url"] for i in itens] == ["https://a.com/x", "https://b.com/y"]
    assert itens[0]["conteudo"] == "trecho a" and itens[0]["data"] == ""
    assert itens[1]["data"] == "2026-12-01" and itens[1]["origem"] == "Kiro"
    # Busca nativa: chama a ferramenta do servidor, não pede resposta ao modelo.
    assert enviado["tools"][0]["type"].startswith("web_search")
    assert enviado["headers"]["x-api-key"] == "chave"


def test_kiro_fora_do_ar_nao_derruba_a_pesquisa(monkeypatch):
    monkeypatch.setattr(fx, "_chave_kiro", lambda: "chave")

    def falha(*a, **k):
        raise fx.requests.ConnectionError("gateway desligado")

    monkeypatch.setattr(fx.requests, "post", falha)
    assert fx.kiro_busca("qualquer coisa") == []
    monkeypatch.setattr(fx, "_chave_kiro", lambda: "")
    assert fx.kiro_busca("qualquer coisa") == []


def test_kiro_entra_nas_fontes_gratis_e_pode_ser_desligado(monkeypatch):
    perfil = pesquisa._perfil_pesquisa("rapida")
    monkeypatch.setenv("EMILY_PESQUISA_KIRO", "1")
    assert "kiro" in pesquisa._tarefas_gratis("viajante", perfil, "geral")
    monkeypatch.setenv("EMILY_PESQUISA_KIRO", "0")
    assert "kiro" not in pesquisa._tarefas_gratis("viajante", perfil, "geral")


def test_paginas_achadas_so_pelo_kiro_sao_lidas(monkeypatch):
    fontes = {}
    pesquisa._adicionar_fonte(fontes, url="https://brave.com/guia", titulo="Viajante elemento estátua",
                              conteudo="Viajante troca elemento na estátua " * 60,
                              origem="Brave LLM Context")
    for n in range(4):
        pesquisa._adicionar_fonte(fontes, url=f"https://site{n}.com/p", titulo=f"Viajante estátua {n}",
                                  conteudo="Viajante troca elemento na estátua.", origem="Kiro")
    lidas = []

    def ler(url, limite):
        lidas.append(url)
        return "Conteúdo completo sobre o viajante, o elemento e a estátua. " * 30

    monkeypatch.setattr(pesquisa, "_extrair_conteudo_pagina", ler)
    perfil = pesquisa._perfil_pesquisa("rapida")
    pesquisa._ler_paginas_kiro(fontes, perfil, "viajante troca elemento estátua")
    assert len(lidas) == pesquisa.PAGINAS_KIRO["rápida"]
    assert "https://brave.com/guia" not in lidas
    lidos = [f for f in fontes.values() if "HTTP invisível" in f["origens"]]
    assert len(lidos) == len(lidas) and all(len(f["conteudo"]) > 900 for f in lidos)


def test_redirecionamento_para_barra_final_nao_vira_laco(monkeypatch):
    # /pagina -> 301 /pagina/. Antes, a validação tirava a barra de novo e o
    # leitor redirecionava até desistir, sem ler nada.
    monkeypatch.setattr(pesquisa.socket, "getaddrinfo",
                        lambda *a, **k: [(None, None, None, None, ("93.184.216.34", 443))])
    pedidos = []

    class R:
        def __init__(self, status, local="", corpo=""):
            self.status_code, self.text, self.ok = status, corpo, status == 200
            self.headers = {"Location": local, "Content-Type": "text/html"}

    def get(url, **kw):
        pedidos.append(url)
        if not url.endswith("/"):
            return R(301, url + "/")
        return R(200, corpo="<html><body><main>" + "Viajante e estátua. " * 40 + "</main></body></html>")

    monkeypatch.setattr(pesquisa.requests, "get", get)
    texto = pesquisa._extrair_conteudo_pagina("https://exemplo.com/guia", 2800)
    assert texto and "Viajante" in texto
    assert pedidos == ["https://exemplo.com/guia", "https://exemplo.com/guia/"]


def test_validacao_continua_bloqueando_rede_local(monkeypatch):
    import pytest
    monkeypatch.setattr(pesquisa.socket, "getaddrinfo",
                        lambda *a, **k: [(None, None, None, None, ("192.168.0.10", 80))])
    with pytest.raises(ValueError):
        pesquisa._validar_url_publica("http://roteador.casa/admin/")
    with pytest.raises(ValueError):
        pesquisa._validar_url_publica("http://localhost:5000/")
