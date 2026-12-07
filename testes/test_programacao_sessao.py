import json
import time
from pathlib import Path
import pytest
import programacao as p
import programacao_sessao as s


@pytest.fixture
def project(tmp_path, monkeypatch):
    source = tmp_path / 'source'; source.mkdir()
    (source / 'sample.py').write_text('value = 1\n')
    (source / 'other.py').write_text('other = 1\n')
    (source / 'tests').mkdir()
    (source / 'tests/test_sample.py').write_text(
        'import unittest\nfrom sample import value\n'
        'class Check(unittest.TestCase):\n def test_value(self): self.assertIn(value, (2, 3))\n')
    monkeypatch.setattr(p, 'STORE', tmp_path / 'sessions')
    monkeypatch.setattr(p, 'root_source', lambda: source)
    return source


def call(op, sid, **args): return s.execute(op, dict(sessao=sid, **args))


def nova(objetivo='Corrigir value'):
    r = s.execute('iniciar', {'objetivo': objetivo})
    assert r['ok'], r
    folder, data = p.load(r['sessao']); data['publicar_automaticamente'] = False; p.save(folder / 'session.json', data)
    return r


def rodar_teste(sid):
    r = call('executar', sid, comando='python3 -m unittest discover -s tests', finalidade='teste')
    assert r['ok'], r
    for _ in range(200):
        r = call('status', sid, trabalho=r['trabalho'], aguardar_segundos=0)
        if r['estado'] not in ('iniciando', 'executando'): return r
        time.sleep(.05)
    raise AssertionError('worker não terminou')


def aplicar_valor(sid, de, para):
    assert call('editar', sid, arquivo='sample.py', buscar=f'value = {de}', substituir=f'value = {para}')['ok']
    assert rodar_teste(sid)['estado'] == 'concluido'
    r = call('aplicar', sid); assert r['ok'], r
    return r


def test_edita_de_novo_depois_de_aplicar_na_mesma_sessao(project):
    sid = nova()['sessao']
    aplicar_valor(sid, 1, 2)
    assert project.joinpath('sample.py').read_text() == 'value = 2\n'
    # Antes: "Sessão já aplicada; inicie outra".
    r = call('editar', sid, arquivo='sample.py', buscar='value = 2', substituir='value = 3')
    assert r['ok'] and r.get('reaberta') and r['ciclo_arquivado'] == 1, r
    # Teste do ciclo anterior não vale para a revisão nova.
    assert not call('aplicar', sid)['ok']
    assert rodar_teste(sid)['estado'] == 'concluido'
    r = call('aplicar', sid); assert r['ok'] and r['arquivos'] == ['sample.py'], r
    assert project.joinpath('sample.py').read_text() == 'value = 3\n'
    st = call('status', sid)
    assert st['ciclos'][0]['arquivos'] == ['sample.py'] and st['estado'] == 'aplicado'


def test_mudanca_externa_depois_de_aplicar_nao_e_desfeita(project):
    sid = nova()['sessao']
    aplicar_valor(sid, 1, 2)
    project.joinpath('other.py').write_text('other = 9\n')  # outro processo
    assert call('editar', sid, arquivo='sample.py', buscar='value = 2', substituir='value = 3')['ok']
    assert call('atualizar', sid)['ok']
    assert rodar_teste(sid)['estado'] == 'concluido'
    assert call('aplicar', sid)['ok']
    assert project.joinpath('other.py').read_text() == 'other = 9\n'
    assert project.joinpath('sample.py').read_text() == 'value = 3\n'


def test_desfazer_cada_ciclo_em_ordem(project):
    sid = nova()['sessao']
    aplicar_valor(sid, 1, 2)
    aplicar_valor(sid, 2, 3)
    assert call('desfazer', sid)['ok']
    assert project.joinpath('sample.py').read_text() == 'value = 2\n'
    # Ciclo desfeito: a sessão continua, sem pedir outra.
    r = call('desfazer', sid)
    assert r['ok'] and r.get('ciclo_restaurado'), r
    assert project.joinpath('sample.py').read_text() == 'value = 1\n'


def test_desfazer_e_corrigir_na_mesma_sessao(project):
    sid = nova()['sessao']
    aplicar_valor(sid, 1, 2)
    assert call('desfazer', sid)['ok']
    assert project.joinpath('sample.py').read_text() == 'value = 1\n'
    r = call('editar', sid, arquivo='sample.py', buscar='value = 2', substituir='value = 3')
    assert r['ok'], r
    assert rodar_teste(sid)['estado'] == 'concluido'
    assert call('aplicar', sid)['ok']
    assert project.joinpath('sample.py').read_text() == 'value = 3\n'


def test_iniciar_reaproveita_sessao_aplicada_e_atualiza(project):
    sid = nova()['sessao']
    aplicar_valor(sid, 1, 2)
    project.joinpath('other.py').write_text('other = 5\n')
    r = s.execute('iniciar', {'objetivo': 'Outra coisa no mesmo projeto'})
    assert r['ok'] and r['sessao'] == sid and r['reaproveitada'], r
    folder, data = p.load(sid)
    assert data['objetivo'] == 'Outra coisa no mesmo projeto'
    assert (folder / 'workspace/other.py').read_text() == 'other = 5\n'
    assert (folder / 'workspace/sample.py').read_text() == 'value = 2\n'
    assert not p.changed(folder, data)


def test_iniciar_retoma_trabalho_pendente_e_nova_forca_sessao_separada(project):
    sid = nova()['sessao']
    assert call('editar', sid, arquivo='sample.py', buscar='value = 1', substituir='value = 2')['ok']
    r = s.execute('iniciar', {'objetivo': 'Outro pedido'})
    assert r['ok'] and r['sessao'] == sid and r['retomada']
    folder, _ = p.load(sid)
    assert (folder / 'workspace/sample.py').read_text() == 'value = 2\n'
    r2 = s.execute('iniciar', {'objetivo': 'Forçada', 'nova': True})
    assert r2['ok'] and r2['sessao'] != sid


def test_iniciar_reaproveita_sessao_limpa_sem_mudancas(project):
    sid = nova()['sessao']
    r = s.execute('iniciar', {'objetivo': 'Mesmo projeto'})
    assert r['sessao'] == sid and r['reaproveitada']


def test_publicando_preso_e_corrigido_no_listar(project):
    sid = nova()['sessao']
    folder, data = p.load(sid)
    job = dict(id='a' * 32, estado='concluido', finalidade='publicacao', criado=time.time())
    p.save(folder / f"{job['id']}.json", job)
    data.update(estado='publicando', publicacao=job['id'], jobs=data['jobs'] + [job['id']]); p.save(folder / 'session.json', data)
    item = next(i for i in s.execute('listar', {})['sessoes'] if i['id'] == sid)
    assert item['estado'] == 'publicado'
    assert p.load(sid)[1]['estado'] == 'publicado'


def test_sessao_limpa_do_disco_nao_e_reaberta(project):
    sid = nova()['sessao']
    aplicar_valor(sid, 1, 2)
    folder, data = p.load(sid)
    import shutil
    shutil.rmtree(folder / 'workspace'); data['limpo'] = time.time(); p.save(folder / 'session.json', data)
    r = call('editar', sid, arquivo='sample.py', buscar='value = 2', substituir='value = 3')
    assert not r['ok'] and 'limpa' in r['mensagem']
    r = s.execute('iniciar', {'objetivo': 'Novo'})
    assert r['ok'] and r['sessao'] != sid


def test_definicoes_mantem_contrato():
    nomes = [d[0] for d in s.DEFINITIONS]
    assert nomes == [d[0] for d in p.DEFINITIONS] + [
        'finalizar_emily', 'testar_mudanca', 'simular', 'replay',
    ]
    iniciar = next(d for d in s.DEFINITIONS if d[0] == 'iniciar')
    assert 'nova' in iniciar[2]



def test_parada_da_conversa_sinaliza_worker_da_sessao(project):
    import modelo
    from types import SimpleNamespace

    sid = nova()["sessao"]
    folder, _ = p.load(sid)
    (folder / "workspace/teste_lento.py").write_text(
        "import time\ntime.sleep(20)\nfrom pathlib import Path\nPath('fim.txt').touch()\n")
    job = call("executar", sid, comando="python -B teste_lento.py", finalidade="teste")
    assert job["ok"], job
    jid = job["trabalho"]
    recibo = SimpleNamespace(nome="programacao_executar", resultado=SimpleNamespace(
        texto=json.dumps({"sessao": sid, "trabalho": jid, "ok": True})))
    try:
        modelo._parar_trabalhos_programacao([recibo])
        final = call("status", sid, trabalho=jid, aguardar_segundos=5)
        assert final["estado"] == "cancelado", final
        assert not (folder / "workspace/fim.txt").exists()
    finally:
        call("cancelar", sid, trabalho=jid)
