"""Acervo da Oracle: rotas reais do runtime e dois desktops sincronizando por ele."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest


class _SessaoFlask:
    """Leva os pedidos do sincronizacao_desktop para o test_client do runtime."""

    def __init__(self, cliente):
        self.cliente = cliente

    def request(self, metodo, url, headers=None, params=None, json=None, timeout=None):
        # Na produção a Oracle é outro processo. Aqui é o mesmo, então os
        # arquivos do desktop saem de cena durante o pedido e voltam depois.
        import conversas
        import memoria
        caminho = url.split("/acervo", 1)[1]
        antes = conversas.ARQUIVO, memoria.ARQUIVO
        memoria.ARQUIVO = str(Path(os.environ["EMILY_DATA_DIR"]) / "memoria.json")
        try:
            resposta = self.cliente.open("/acervo" + caminho, method=metodo,
                                         headers={"Authorization": "Bearer chave-runtime"},
                                         query_string=params or {}, json=json)
        finally:
            conversas.ARQUIVO, memoria.ARQUIVO = antes
            conversas.recarregar()

        class R:
            status_code = resposta.status_code
            def raise_for_status(self):
                if resposta.status_code >= 400:
                    raise RuntimeError(resposta.get_json())
            def json(self):
                return resposta.get_json()
        return R()


@pytest.fixture
def nuvem(monkeypatch, tmp_path):
    flask = pytest.importorskip("flask")
    del flask
    cfg = tmp_path / "relay.json"
    cfg.write_text(json.dumps({"upload_key": "chave-runtime"}), encoding="utf-8")
    monkeypatch.setenv("EMILY_RELAY_CONFIG", str(cfg))
    monkeypatch.setenv("EMILY_DATA_DIR", str(tmp_path / "oracle"))
    import cloud_runtime_server
    import sync_acervo
    monkeypatch.setattr(sync_acervo, "_preparado", None)
    return cloud_runtime_server.create_app().test_client()


def _usar_desktop(monkeypatch, pasta: Path):
    import conversas
    import memoria
    import preferencias
    import sincronizacao_desktop as sync
    pasta.mkdir(parents=True, exist_ok=True)
    # Sem aviso atrasado à interface: ele vazava pro próximo teste que registra a Api.
    monkeypatch.setattr(conversas, "avisar_mudanca_externa", lambda *_a, **_k: None)
    monkeypatch.setattr(conversas, "ARQUIVO", pasta / "conversas.json")
    monkeypatch.setattr(memoria, "ARQUIVO", str(pasta / "memoria.json"))
    monkeypatch.setattr(preferencias, "ARQUIVO", pasta / "preferencias.json")
    monkeypatch.setattr(sync, "_estado", pasta / "sync.json")
    monkeypatch.setattr(sync, "_config", lambda: ("https://oracle.exemplo/bridge/acervo", "dono"))
    conversas.recarregar()
    preferencias.recarregar()


def test_rotas_do_acervo_exigem_chave_e_respondem(nuvem):
    assert nuvem.get("/acervo/chats/delta").status_code == 401
    h = {"Authorization": "Bearer chave-runtime"}
    assert nuvem.get("/acervo/chats/delta", headers=h).get_json()["conversas"] == []
    r = nuvem.post("/acervo/preferencias/sync", headers=h,
                   json={"campos": {"nome": {"valor": "Vitor", "quando": 10}}})
    assert r.get_json()["campos"]["nome"]["valor"] == "Vitor"
    # Mais antigo não sobrescreve.
    r = nuvem.post("/acervo/preferencias/sync", headers=h,
                   json={"campos": {"nome": {"valor": "Velho", "quando": 5}}})
    assert r.get_json()["campos"]["nome"]["valor"] == "Vitor"
    assert nuvem.get("/acervo/qualquer", headers=h).status_code == 404


def test_fedora_e_windows_trocam_chats_pela_oracle(nuvem, monkeypatch, tmp_path):
    import conversas
    import memoria
    import preferencias
    import sincronizacao_desktop as sync
    sessao = _SessaoFlask(nuvem)
    try:
        # Fedora escreve uma conversa e uma preferência e sobe pra Oracle.
        _usar_desktop(monkeypatch, tmp_path / "fedora")
        cid = conversas.criar("Port do Windows")
        conversas.acrescentar(cid, "user", "passa a sincronia pra Oracle")
        conversas.acrescentar(cid, "emily", "fechou")
        memoria.adicionar_fato("Vitor anima o modelo no Live2D", usar_llm=False)
        preferencias.definir(nome="Vitor")
        assert sync.sincronizar_uma_vez(sessao)

        # Windows, vazio e com o Fedora desligado, puxa tudo da Oracle.
        _usar_desktop(monkeypatch, tmp_path / "windows")
        assert conversas.listar() == []
        assert sync.sincronizar_uma_vez(sessao)
        textos = [m["texto"] for m in conversas.abrir(cid)]
        assert textos == ["passa a sincronia pra Oracle", "fechou"]
        assert "Vitor anima o modelo no Live2D" in memoria.listar_fatos()
        assert preferencias.obter("nome") == "Vitor"
        conversas.acrescentar(cid, "user", "agora pelo Windows")
        assert sync.sincronizar_uma_vez(sessao)

        # De volta ao Fedora: a mensagem do Windows chegou.
        _usar_desktop(monkeypatch, tmp_path / "fedora")
        assert sync.sincronizar_uma_vez(sessao)
        assert conversas.abrir(cid)[-1]["texto"] == "agora pelo Windows"
        # O acervo da nuvem fica numa pasta própria dos dados da Oracle.
        assert (Path(os.environ["EMILY_DATA_DIR"]) / "acervo").is_dir()
    finally:
        conversas.recarregar()
        preferencias.recarregar()


def test_config_prefere_oracle_e_windows_cai_no_fedora(monkeypatch):
    import emily_remote
    import sincronizacao_desktop as sync
    monkeypatch.delenv("EMILY_SYNC_URL", raising=False)
    monkeypatch.setattr(emily_remote, "oracle_url", lambda: "https://oracle.exemplo/bridge")
    monkeypatch.setattr(emily_remote, "token_dono", lambda: "dono")
    assert sync._config() == ("https://oracle.exemplo/bridge/acervo", "dono")
    monkeypatch.setattr(emily_remote, "oracle_url", lambda: "")
    monkeypatch.setattr(sync, "_config_fedora", lambda: ("https://fedora.exemplo", "dono"))
    monkeypatch.setattr(sync.os, "name", "nt")
    assert sync._config() == ("https://fedora.exemplo", "dono")
    monkeypatch.setattr(sync.os, "name", "posix")
    assert sync._config() == ("", "")
