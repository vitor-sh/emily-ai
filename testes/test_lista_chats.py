"""Lista lateral: não lida, ordem das fixadas, ramificar e Markdown."""
import pytest

import conversas


@pytest.fixture
def isolado(monkeypatch, tmp_path):
    monkeypatch.setattr(conversas, "ARQUIVO", tmp_path / "conversas.json")
    conversas.recarregar()
    yield tmp_path
    conversas.recarregar()


def _meta(cid):
    return next(c for c in conversas.listar() if c["id"] == cid)


def test_nao_lida_liga_desliga_sem_mudar_ordem(isolado):
    cid = conversas.criar("a")
    conversas.acrescentar(cid, "user", "oi")
    mexida = _meta(cid)["mexida"]
    assert conversas.marcar_nao_lida(cid)
    assert _meta(cid)["nao_lida"] and _meta(cid)["mexida"] == mexida
    assert conversas.marcar_nao_lida(cid, False)
    assert not _meta(cid)["nao_lida"]
    assert not conversas.marcar_nao_lida("nao-existe")


def test_ordem_das_fixadas_e_limpa_ao_desafixar_ou_arquivar(isolado):
    a, b, c = (conversas.criar(x) for x in "abc")
    for cid in (a, b, c):
        conversas.fixar(cid)
    assert conversas.ordenar_fixadas([c, a, b])
    assert [_meta(x)["ordem_fixa"] for x in (c, a, b)] == [1, 2, 3]
    conversas.fixar(a, False)
    assert _meta(a)["ordem_fixa"] == 0
    conversas.arquivar(b)
    assert _meta(b)["ordem_fixa"] == 0 and not _meta(b)["fixada"]
    assert not conversas.ordenar_fixadas([])


def test_ramificar_copia_caminho_ativo_sem_pendencias(isolado):
    cid = conversas.criar("Plano de viagem")
    conversas.acrescentar(cid, "user", "primeira")
    conversas.acrescentar(cid, "emily", "resposta", fontes=[{"url": "https://exemplo.com", "titulo": "x"}])
    conversas.acrescentar(cid, "user", "segunda")
    conversas.fixar(cid)
    novo = conversas.ramificar(cid)
    assert novo and novo != cid
    copia = conversas.abrir(novo)
    assert [m["texto"] for m in copia] == ["primeira", "resposta", "segunda"]
    meta = _meta(novo)
    assert meta["titulo"] == "Ramo · Plano de viagem"
    assert not meta["fixada"] and not meta["pendente"]
    parcial = conversas.ramificar(cid, 1)
    assert [m["texto"] for m in conversas.abrir(parcial)] == ["primeira", "resposta"]
    # A original continua intacta.
    assert len(conversas.abrir(cid)) == 3 and _meta(cid)["fixada"]
    assert conversas.ramificar("nao-existe") is None


def test_sync_do_celular_preserva_nao_lida_e_ordem(isolado):
    cid = conversas.criar("x")
    conversas.acrescentar(cid, "user", "oi")
    conversas.fixar(cid)
    conversas.ordenar_fixadas([cid])
    conversas.marcar_nao_lida(cid)
    assert conversas.gravar_externa(cid, "x", 1, 10**10,
                                    [{"papel": "user", "texto": "oi", "quando": 1}])
    meta = _meta(cid)
    assert meta["nao_lida"] and meta["ordem_fixa"] == 1 and meta["fixada"]


def test_api_lista_fixadas_na_ordem_manual_e_markdown(isolado, monkeypatch):
    import interface_web
    import modelo
    api = interface_web.Api.__new__(interface_web.Api)
    monkeypatch.setattr(api, "_demo_ativo", lambda: False, raising=False)
    monkeypatch.setattr(modelo, "web_turno_ativo", lambda *_a: False)
    a, b, c = (conversas.criar(x) for x in ("A", "B", "C"))
    for cid in (a, b, c):
        conversas.acrescentar(cid, "user", f"oi {cid}")
    conversas.acrescentar(a, "emily", "Olá **Vitor**")
    conversas.fixar(a)
    conversas.fixar(b)
    assert api.ordenar_fixadas([b, a])
    ids = [x["id"] for x in api.listar_conversas()]
    assert ids[:2] == [b, a] and ids[2] == c
    md = api.conversa_markdown(a)
    assert md.startswith("# A\n\n**Você:**\n\noi ") and md.endswith("**Emily:**\n\nOlá **Vitor**")
    assert api.ramificar_conversa(a)
    assert api.marcar_nao_lida(c) and next(x for x in api.listar_conversas() if x["id"] == c)["nao_lida"]
