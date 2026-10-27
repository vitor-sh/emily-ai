"""Novidade com o Vitor no PC: voz no PC + chat novo; celular não é chamado."""
import time

import pytest

import chamado_celular
import presenca_pc
import servidor


@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.setattr(servidor, "_chave_nuvem_ok", lambda: True)
    for nome in ("_ultima_entrada", "_ultima_midia", "_ultimo_uso_emily"):
        monkeypatch.setattr(presenca_pc, nome, 0.0)
    monkeypatch.setattr(chamado_celular, "JANELA_ATIVO_S", 20.0)
    monkeypatch.setattr(servidor, "jogo_rodando", lambda *a, **k: "")
    return servidor.app.test_client()


def _novidade(cliente):
    return cliente.post("/internal/novidade", json={"titulo": "Novidade de Genshin",
                                                    "texto": "Saiu o trailer novo!", "links": []})


def test_presenca_conta_video_tocando(cliente):
    presenca_pc.registrar_midia(time.time())
    assert cliente.post("/internal/presenca", json={}).get_json()["presente"] is True


def test_presenca_midia_pausada_ha_30s_e_ausente(cliente):
    presenca_pc.registrar_midia(time.time() - 30)
    presenca_pc.registrar_entrada(time.time() - 30)
    assert cliente.post("/internal/presenca", json={}).get_json()["presente"] is False


def test_no_pc_entrega_pelo_pc(cliente, monkeypatch):
    entregas = []
    monkeypatch.setattr(servidor, "_callback_novidade",
                        lambda t, x, l: entregas.append((t, x)) or (True, ""))
    presenca_pc.registrar_entrada(time.time())
    assert _novidade(cliente).get_json()["entregue"] is True
    assert entregas == [("Novidade de Genshin", "Saiu o trailer novo!")]


def test_longe_devolve_falso_para_a_oracle_chamar_o_celular(cliente, monkeypatch):
    entregas = []
    monkeypatch.setattr(servidor, "_callback_novidade",
                        lambda t, x, l: entregas.append(t) or (True, ""))
    presenca_pc.registrar_entrada(time.time() - 60)
    assert _novidade(cliente).get_json()["entregue"] is False
    assert entregas == []
