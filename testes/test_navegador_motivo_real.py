import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import navegador  # noqa: E402


class _Resp:
    def __init__(self, dados=None, status=200):
        self._d, self.status_code = dados or {}, status
        self.ok = 200 <= status < 300

    def json(self):
        return self._d


@pytest.fixture
def ambiente(monkeypatch, tmp_path):
    segredo = tmp_path / "s.secret"
    segredo.write_text("abc")
    monkeypatch.setattr(navegador, "_CAMINHO_SEGREDO_GATEWAY", segredo)
    monkeypatch.setattr(navegador, "_clientes", set())
    navegador._cache_status_gateway.update(quando=0.0, conectado=False)
    return segredo


def _get(monkeypatch, fn):
    import requests
    monkeypatch.setattr(requests, "get", fn)


def test_senha_recusada_nao_culpa_extensao(monkeypatch, ambiente):
    _get(monkeypatch, lambda *a, **k: _Resp(status=401))
    assert navegador.esta_conectado() is False
    msg = navegador.mensagem_sem_extensao()
    assert "recusou a senha" in msg and "não mexer na extensão" in msg


def test_gateway_fora_do_ar(monkeypatch, ambiente):
    def explode(*a, **k):
        raise ConnectionError("recusado")
    _get(monkeypatch, explode)
    assert "não respondeu" in navegador.mensagem_sem_extensao()


def test_sem_arquivo_de_senha(monkeypatch, ambiente):
    ambiente.unlink()
    assert "não existe" in navegador.mensagem_sem_extensao()


def test_extensao_realmente_desligada(monkeypatch, ambiente):
    _get(monkeypatch, lambda *a, **k: _Resp({"conectado": False}))
    assert "nenhuma extensão" in navegador.mensagem_sem_extensao()


def test_conectada_sem_motivo(monkeypatch, ambiente):
    _get(monkeypatch, lambda *a, **k: _Resp({"conectado": True}))
    assert navegador.esta_conectado() is True
    assert navegador.motivo_desconexao() == ""


def test_ferramenta_repassa_motivo(monkeypatch, ambiente):
    import ferramentas
    _get(monkeypatch, lambda *a, **k: _Resp(status=403))
    r = ferramentas._ver_formularios()
    assert not r.ok and "recusou a senha" in r.texto
