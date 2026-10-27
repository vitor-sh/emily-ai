import struct

import cursor_agente as c


class _ApiFalsa:
    def __init__(self, falhar=False):
        self.trocados, self.restaurou, self.falhar = [], 0, falhar

    def LoadCursorFromFileW(self, caminho):
        assert caminho.endswith(".cur")
        return 123

    def SetSystemCursor(self, hcur, ocr):
        if self.falhar:
            return 0
        self.trocados.append(ocr)
        return 1

    def SystemParametersInfoW(self, acao, *a):
        assert acao == c._SPI_SETCURSORS
        self.restaurou += 1
        return 1


def _cursor(monkeypatch, tmp_path, api):
    monkeypatch.setattr(c, "_no_windows", lambda: True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(c, "_user32", lambda: api)
    monkeypatch.setattr(c.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("sem KDE no Windows")))
    cur = c.CursorAgente(True)
    c.atexit.unregister(cur.restaurar)
    return cur


def test_cur_gerado_tem_cabecalho_de_cursor():
    data = c.gerar_cur_windows()
    reservado, tipo, n = struct.unpack_from("<HHH", data, 0)
    assert (reservado, tipo, n) == (0, 2, 1)
    assert data[6] == 32 and struct.unpack_from("<HH", data, 10) == (1, 1)


def test_windows_troca_e_restaura_uma_vez(monkeypatch, tmp_path):
    api = _ApiFalsa()
    cur = _cursor(monkeypatch, tmp_path, api)
    assert cur.habilitado
    cur.ativar()
    cur.ativar()
    assert api.trocados == list(c._OCR_TROCADOS)
    cur.restaurar()
    cur.restaurar()
    assert api.restaurou == 1


def test_windows_falha_ao_trocar_restaura(monkeypatch, tmp_path):
    api = _ApiFalsa(falhar=True)
    cur = _cursor(monkeypatch, tmp_path, api)
    cur.ativar()
    assert api.restaurou == 1
    assert cur._lock_file is None
