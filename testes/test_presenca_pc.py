"""Presença do Vitor no PC decide onde os avisos saem."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import presenca_pc as p  # noqa: E402


@pytest.fixture(autouse=True)
def _zerar(monkeypatch):
    for nome in ("_ultima_entrada", "_ultima_midia", "_ultimo_uso_emily"):
        monkeypatch.setattr(p, nome, 0.0)


@pytest.mark.parametrize("nome,teclas,mov,esperado", [
    ("Dell Dell USB Entry Keyboard", True, False, True),
    ("SINOWEALTH Game Mouse", True, True, True),
    ("input-remapper keyboard", True, False, True),
    ("ydotoold virtual device", True, True, False),     # o agente visual
    ("Video Bus", True, False, False),
    ("Power Button", True, False, False),
    ("HDA Intel PCH Front Mic", False, False, False),
])
def test_so_teclado_e_mouse_de_gente_contam(nome, teclas, mov, esperado):
    assert p.dispositivo_do_usuario(nome, teclas, mov) is esperado


def test_janela_de_vinte_segundos(monkeypatch):
    monkeypatch.setattr(p, "JANELA_S", 20.0)
    agora = time.time()
    assert not p.ativo(agora)
    p.registrar_entrada(agora - 19)
    assert p.ativo(agora)
    assert not p.ativo(agora + 2)
    p.registrar_midia(agora)
    assert p.ativo(agora + 2)


def test_janela_padrao_e_20s():
    import os
    if "EMILY_PRESENCA_JANELA_S" in os.environ:
        pytest.skip("janela sobrescrita por variável de ambiente")
    assert p.JANELA_S == 20.0


def test_midia_tocando_conta_em_segundos_sem_mexer():
    agora = time.time()
    p.registrar_entrada(agora - 600)
    p.registrar_midia(agora - 3)
    assert p.segundos_sem_mexer(agora) == pytest.approx(3, abs=0.01)


def test_uso_da_emily_conta():
    p.registrar_uso_emily()
    assert p.ativo() and p.estado()["fontes"]["emily"] == 0


def _rodar(saida):
    return lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=saida)


def test_midia_tocando_so_com_playing():
    assert p.midia_tocando(_rodar("Paused\nPlaying\n"))
    assert not p.midia_tocando(_rodar("Paused\nStopped\n"))
    assert not p.midia_tocando(_rodar(""))


# ── Agente visual: onde o aviso sai ──

import agente_ui  # noqa: E402
import desktop_backend  # noqa: E402


def _sessao(presente, vigia=True, action_id=""):
    falas, celular = [], []
    sessao = agente_ui.SessaoAgenteUI(
        backend=desktop_backend.BackendDesktopFalso(), decisor=lambda *a, **k: None,
        callback_falar=falas.append, avisar_celular=lambda t, x: celular.append(x),
        presenca=lambda: presente)
    sessao.estado.modo_vigia = vigia
    sessao.estado.action_id = action_id
    return sessao, falas, celular


def _esperar(lista):
    limite = time.monotonic() + 2
    while not lista and time.monotonic() < limite:
        time.sleep(0.01)


def test_vitor_no_pc_fala_aqui_e_celular_so_notifica():
    sessao, falas, celular = _sessao(presente=True)
    enviados = []
    sessao._mandar_celular = lambda texto, falar: enviados.append(falar)
    sessao._falar("terminei")
    assert falas == ["terminei"] and enviados == [False]


def test_vitor_longe_so_o_celular_fala():
    sessao, falas, celular = _sessao(presente=False)
    enviados = []
    sessao._mandar_celular = lambda texto, falar: enviados.append((texto, falar))
    sessao._falar("terminei")
    assert falas == [] and enviados == [("terminei", True)]


def test_tarefa_do_celular_nao_manda_push_pelo_pc():
    sessao, falas, celular = _sessao(presente=False, action_id="do-celular")
    enviados = []
    sessao._mandar_celular = lambda texto, falar: enviados.append(falar)
    sessao._falar("terminei")
    assert falas == [] and enviados == []


def test_tarefa_comum_no_pc_presente_nao_notifica_o_celular():
    sessao, falas, celular = _sessao(presente=True, vigia=False)
    enviados = []
    sessao._mandar_celular = lambda texto, falar: enviados.append(falar)
    sessao._falar("abri o firefox")
    assert falas == ["abri o firefox"] and enviados == []


def test_rota_de_aviso_no_pc(monkeypatch):
    import servidor
    monkeypatch.setattr(servidor, "_PONTE_TOKEN", "")
    falados = []
    servidor.definir_callback_aviso_pc(lambda t: (falados.append(t) or True, ""))
    cliente = servidor.app.test_client()
    monkeypatch.setattr(p, "ativo", lambda *a, **k: False)
    r = cliente.post("/aviso/pc", json={"texto": "oi"}).get_json()
    assert r["falou"] is False and r["pc_ativo"] is False and falados == []
    monkeypatch.setattr(p, "ativo", lambda *a, **k: True)
    r = cliente.post("/aviso/pc", json={"texto": "oi"}).get_json()
    assert r["falou"] is True and falados == ["oi"]
    assert cliente.post("/aviso/pc", json={"texto": ""}).status_code == 400


def test_windows_midia_usa_smtc_e_nao_playerctl(monkeypatch):
    import presenca_pc as p
    monkeypatch.setattr(p.os, "name", "nt")
    monkeypatch.setattr(p, "_midia_tocando_windows", lambda: True)
    monkeypatch.setattr(p.shutil, "which", lambda nome: None)
    assert p.midia_tocando() is True
    monkeypatch.setattr(p, "_midia_tocando_windows", lambda: None)
    assert p.midia_tocando() is False


def test_windows_entrada_registra_hora_da_ultima_mexida(monkeypatch):
    import presenca_pc as p
    monkeypatch.setattr(p, "_ms_desde_ultima_entrada_windows", lambda: 3000.0)
    registros = []
    monkeypatch.setattr(p, "registrar_entrada", lambda quando=None: registros.append(quando))

    def _parar(_):
        raise StopIteration
    monkeypatch.setattr(p.time, "sleep", _parar)
    try:
        p._laco_entrada_windows()
    except StopIteration:
        pass
    assert p._entrada_disponivel is True
    assert len(registros) == 1 and abs(p.time.time() - 3.0 - registros[0]) < 1.0
