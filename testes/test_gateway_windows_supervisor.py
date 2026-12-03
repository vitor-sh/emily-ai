import gateway_windows_entry as g


class _Proc:
    def __init__(self, pid, codigo=1):
        self.pid = pid
        self._codigo = codigo

    def wait(self):
        return self._codigo


def _isolar(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))


def test_supervisor_religa_o_gateway_quando_ele_cai(monkeypatch, tmp_path):
    _isolar(monkeypatch, tmp_path)
    chamadas, pausas = [], []
    pids = iter([101, 102, 103])

    def popen(cmd, **kw):
        chamadas.append(cmd)
        return _Proc(next(pids))

    g.supervisionar(popen=popen, dormir=pausas.append, voltas=3)
    assert len(chamadas) == 3
    assert all(c[-1] == "--gateway-filho" for c in chamadas)
    assert pausas == [g.ESPERA_REINICIO] * 3
    assert (tmp_path / "Emily" / "estado" / "gateway.pid").read_text() == "103"


def test_pausa_impede_religar_ate_iniciar(monkeypatch, tmp_path):
    _isolar(monkeypatch, tmp_path)
    monkeypatch.setattr(g, "_matar_filho", lambda: True)
    monkeypatch.setattr(g, "gateway_ativo", lambda: False)
    assert g.parar_gateway() is True
    chamadas = []
    g.supervisionar(popen=lambda c, **k: chamadas.append(c) or _Proc(5),
                    dormir=lambda s: None, voltas=2)
    assert chamadas == []
    g.iniciar_gateway()
    g.supervisionar(popen=lambda c, **k: chamadas.append(c) or _Proc(6),
                    dormir=lambda s: None, voltas=1)
    assert len(chamadas) == 1


def test_reiniciar_tira_a_pausa_e_derruba_o_filho(monkeypatch, tmp_path):
    _isolar(monkeypatch, tmp_path)
    mortos = []
    monkeypatch.setattr(g, "_matar_filho", lambda: mortos.append(1) or True)
    (g.pasta_estado() / "gateway.pausado").write_text("1")
    assert g.reiniciar_gateway() is True
    assert mortos == [1]
    assert not (g.pasta_estado() / "gateway.pausado").exists()


def test_sem_pid_valido_nao_mata_nada(monkeypatch, tmp_path):
    _isolar(monkeypatch, tmp_path)
    assert g._matar_filho() is False
    (g.pasta_estado() / "gateway.pid").write_text("lixo")
    assert g._matar_filho() is False
    assert g.gateway_ativo() is False


def test_saida_completa_impede_religar_o_gateway(monkeypatch, tmp_path):
    _isolar(monkeypatch, tmp_path)
    g.encerrar_com_janela()
    chamadas = []
    g.supervisionar(popen=lambda *a, **k: chamadas.append(a), voltas=1)
    assert chamadas == []


def test_supervisor_termina_so_o_proprio_filho_ao_sair(monkeypatch, tmp_path):
    import subprocess

    _isolar(monkeypatch, tmp_path)
    encerrados = []

    class Filho:
        def wait(self, timeout):
            if not encerrados:
                g._arquivo_saida().touch()
                raise subprocess.TimeoutExpired("gateway", timeout)
            return 0

        def poll(self):
            return None

        def terminate(self):
            encerrados.append(self)

    filho = Filho()
    assert g._aguardar_filho(filho, g._arquivo_saida()) == 0
    assert encerrados == [filho]
