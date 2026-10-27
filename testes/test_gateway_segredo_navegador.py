import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "emily-gateway-service"))


def _carregar(monkeypatch, tmp_path):
    monkeypatch.setenv("EMILY_HK_PERMANENTE", "0")
    monkeypatch.setenv("EMILY_BROWSER_PERMANENTE", "0")
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    sys.modules.pop("emily_gateway", None)
    import emily_gateway
    return emily_gateway


def _arquivo(tmp_path):
    return tmp_path / ".local/share/emily/ponte_navegador_local.secret"


def test_reimportar_nao_troca_segredo(monkeypatch, tmp_path):
    gw = _carregar(monkeypatch, tmp_path)
    primeiro = _arquivo(tmp_path).read_text()
    assert gw._segredo_navegador_local == primeiro
    gw2 = _carregar(monkeypatch, tmp_path)
    assert _arquivo(tmp_path).read_text() == primeiro
    assert gw2._segredo_navegador_local == primeiro


def test_servico_aceita_segredo_regravado_por_outro_processo(monkeypatch, tmp_path):
    gw = _carregar(monkeypatch, tmp_path)
    gw._browser_bridge = type("B", (), {"status": lambda self: {"ok": True, "conectado": True}})()
    novo = "x" * 43
    _arquivo(tmp_path).write_text(novo)
    cliente = gw.APP.test_client()
    base = {"REMOTE_ADDR": "127.0.0.1"}
    r = cliente.get("/local/navegador/status", headers={"X-Emily-Local": novo}, environ_base=base)
    assert r.status_code == 200
    errado = cliente.get("/local/navegador/status", headers={"X-Emily-Local": "y" * 43}, environ_base=base)
    assert errado.status_code != 200
    vazio = cliente.get("/local/navegador/status", environ_base=base)
    assert vazio.status_code != 200
