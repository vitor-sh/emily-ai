import threading
import pytest
import programacao_dedupe as d


@pytest.fixture(autouse=True)
def arquivo(tmp_path, monkeypatch):
    monkeypatch.setattr(d, 'ARQUIVO', tmp_path / 'dedupe.json')


def _real():
    chamadas = []
    def executar(op, args):
        chamadas.append((op, dict(args)))
        return dict(ok=True, sessao='s%d' % len(chamadas), mensagem='pronta')
    return executar, chamadas


def test_mesmo_objetivo_reenviado_reaproveita_sessao():
    real, chamadas = _real()
    a = d.executar('iniciar', {'objetivo': 'Corrigir  volume'}, real)
    b = d.executar('iniciar', {'objetivo': 'corrigir volume'}, real)
    assert len(chamadas) == 1
    assert b['sessao'] == a['sessao'] and b['reaproveitada'] is True


def test_pedido_id_distinto_abre_sessoes_distintas():
    real, chamadas = _real()
    d.executar('iniciar', {'objetivo': 'x', 'pedido_id': 'p1'}, real)
    d.executar('iniciar', {'objetivo': 'x', 'pedido_id': 'p2'}, real)
    assert len(chamadas) == 2
    assert all('pedido_id' not in a for _, a in chamadas)


def test_janela_expira_e_falha_nao_e_guardada():
    agora = [1000.0]
    falhas = []
    def falha(op, args):
        falhas.append(1)
        return dict(ok=False, mensagem='erro')
    d.executar('iniciar', {'objetivo': 'y'}, falha, clock=lambda: agora[0])
    d.executar('iniciar', {'objetivo': 'y'}, falha, clock=lambda: agora[0])
    assert len(falhas) == 2
    real, chamadas = _real()
    d.executar('iniciar', {'objetivo': 'z'}, real, clock=lambda: agora[0])
    agora[0] += d.JANELA + 1
    d.executar('iniciar', {'objetivo': 'z'}, real, clock=lambda: agora[0])
    assert len(chamadas) == 2


def test_outras_operacoes_passam_direto_sem_pedido_id():
    real, chamadas = _real()
    d.executar('status', {'sessao': 'a', 'pedido_id': 'p'}, real)
    d.executar('status', {'sessao': 'a'}, real)
    assert chamadas == [('status', {'sessao': 'a'}), ('status', {'sessao': 'a'})]


def test_reenvio_simultaneo_nao_duplica():
    chamadas = []
    def lento(op, args):
        chamadas.append(1)
        threading.Event().wait(0.2)
        return dict(ok=True, sessao='unica')
    resultados = []
    ts = [threading.Thread(target=lambda: resultados.append(
        d.executar('iniciar', {'objetivo': 'w'}, lento))) for _ in range(3)]
    for t in ts: t.start()
    for t in ts: t.join()
    assert len(chamadas) == 1
    assert {r['sessao'] for r in resultados} == {'unica'}
