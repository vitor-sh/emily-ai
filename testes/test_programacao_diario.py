"""Diário, histórico, rascunho e checagem de saúde do ambiente de programação."""
import json
from pathlib import Path
import pytest
import programacao as p
import programacao_diario as d
import programacao_ambiente as amb


@pytest.fixture
def sessao(tmp_path, monkeypatch):
    source = tmp_path / 'source'; source.mkdir()
    (source / 'sample.py').write_text('value = 1\n')
    monkeypatch.setattr(p, 'STORE', tmp_path / 'sessions')
    monkeypatch.setattr(p, 'root_source', lambda: source)
    args = {'objetivo': 'Corrigir value'}
    res = p.execute('iniciar', args)
    assert res['ok'], res
    d.registrar('iniciar', args, res)
    return res['sessao']


def _op(op, sid, **args):
    args = dict(sessao=sid, **args)
    res = p.execute(op, args)
    d.registrar(op, args, res)
    return res


def test_diario_registra_edicoes_falhas_e_pendencias(sessao):
    assert _op('editar', sessao, arquivo='sample.py', buscar='value = 1', substituir='value = 2')['ok']
    falha = _op('editar', sessao, arquivo='sample.py', buscar='nao existe', substituir='x')
    assert not falha['ok']
    _op('ler', sessao, arquivo='sample.py')  # leitura não polui o diário
    d.execute('diario', {'sessao': sessao, 'texto': 'testar no Windows', 'tipo': 'pendencia'})
    d.execute('diario', {'sessao': sessao, 'texto': 'trocar ícone', 'tipo': 'pendencia'})
    d.execute('diario', {'sessao': sessao, 'texto': 'testar no Windows', 'tipo': 'resolvido'})
    r = d.execute('diario', {'sessao': sessao})
    assert r['ok'] and r['objetivo'] == 'Corrigir value'
    texto = '\n'.join(r['entradas'])
    assert 'Sessão aberta' in texto and 'Editado sample.py' in texto and 'falhou' in texto
    assert 'ler' not in texto
    assert r['pendencias'] == ['trocar ícone']


def test_historico_guarda_aplicacao_com_testes(sessao, tmp_path):
    folder, data = p.load(sessao)
    data['publicar_automaticamente'] = False
    p.save(folder / 'session.json', data)
    # Simula a sequência real: teste aprovado registrado, depois aplicar ok.
    d.registrar('executar', {'sessao': sessao, 'finalidade': 'teste', 'comando': 'pytest x'},
                {'ok': True, 'trabalho': 'abc', 'estado': 'executando'})
    d.registrar('aplicar', {'sessao': sessao},
                {'ok': True, 'sessao': sessao, 'arquivos': ['sample.py'], 'backup': '/tmp/b'})
    h = d.execute('historico', {})
    assert h['total'] == 1
    item = h['aplicacoes'][0]
    assert item['arquivos'] == ['sample.py'] and item['objetivo'] == 'Corrigir value'
    assert 'pytest x' in item['testes'][0]
    assert d.execute('historico', {'arquivo': 'outro.py'})['total'] == 0
    # Aplicação recusada não entra no histórico
    d.registrar('aplicar', {'sessao': sessao}, {'ok': False, 'mensagem': 'sem teste'})
    assert d.execute('historico', {})['total'] == 1


def test_rascunho_guarda_le_lista_apaga_e_persiste(sessao):
    assert d.execute('rascunho', {'acao': 'guardar', 'nome': 'erro', 'conteudo': 'Traceback\nlinha 2', 'sessao': sessao})['ok']
    assert d.execute('rascunho', {'acao': 'ler', 'nome': 'erro'})['conteudo'] == 'Traceback\nlinha 2'
    lista = d.execute('rascunho', {'acao': 'listar', 'sessao': sessao})['itens']
    assert [i['nome'] for i in lista] == ['erro'] and 'Traceback linha 2' in lista[0]['previa']
    assert json.loads(d._arquivo_rascunho().read_text())['erro']['sessao'] == sessao
    grande = d.execute('rascunho', {'acao': 'guardar', 'nome': 'grande', 'conteudo': 'x' * (d.LIMITE_RASCUNHO + 5)})
    assert grande['cortado']
    assert d.execute('rascunho', {'acao': 'apagar', 'nome': 'erro'})['ok']
    assert not d.execute('rascunho', {'acao': 'ler', 'nome': 'erro'})['ok']
    assert not d.execute('rascunho', {'acao': 'guardar', 'nome': '', 'conteudo': 'a'})['ok']
    assert not d.execute('rascunho', {'acao': 'voar'})['ok']


def test_sessao_invalida_e_registro_nunca_quebra(sessao):
    assert not d.execute('diario', {'sessao': '../x'})['ok']
    d.registrar('editar', {'sessao': 'f' * 32}, {'ok': True})  # sessão inexistente: silencioso
    d.registrar('editar', None, None)


def test_saude_aponta_o_que_falta_e_como_resolver(tmp_path):
    for n in amb.SCRIPTS_AUXILIARES[:-1]:
        (tmp_path / n).write_text('')
    py = {'versao': '3.14', 'pacotes': {'pytest': True, 'playwright': False}}
    r = amb.saude(py, None, tmp_path)
    assert not r['ok']
    itens = {x['item']: x for x in r['problemas']}
    assert itens['scripts']['faltando'] == ['programacao_ambiente.py']
    assert itens['pacotes_python']['faltando'] == ['playwright']
    assert 'playwright install chromium' in itens['navegador']['como_resolver']
    assert amb.saude({'versao': None}, None, tmp_path)['problemas'][1]['item'] == 'python'
    (tmp_path / 'programacao_ambiente.py').write_text('')
    ok = amb.saude({'versao': '3', 'pacotes': {'pytest': True, 'playwright': True}}, '/bin/chrome', tmp_path)
    assert ok == {'ok': True, 'problemas': []}


def test_ambiente_real_traz_saude(sessao):
    r = p.execute('ambiente', {'sessao': sessao})
    assert r['ok'] and 'saude' in r and isinstance(r['saude']['problemas'], list)
    # os scripts estão ao lado do módulo na fonte
    assert not any(x['item'] == 'scripts' for x in r['saude']['problemas'])


def test_ferramentas_registradas_e_ligadas(sessao):
    import ferramentas as f
    for nome in ('programacao_diario', 'programacao_historico', 'programacao_rascunho'):
        assert nome in f.CATALOGO
        assert f.CATALOGO[nome].grupo == 'programacao'
    assert f.CATALOGO['programacao_historico'].somente_leitura
    # A ferramenta real de editar grava no diário sozinha.
    res = f.CATALOGO['programacao_editar'].executar(sessao=sessao, arquivo='sample.py',
                                                     buscar='value = 1', substituir='value = 3')
    assert res.ok
    texto = '\n'.join(d.diario(sessao)['entradas'])
    assert 'Editado sample.py' in texto
    g = f.CATALOGO['programacao_rascunho'].executar(acao='guardar', nome='cmd', conteudo='pytest -q')
    assert g.ok and g.mudou
    assert not f.CATALOGO['programacao_rascunho'].executar(acao='listar').mudou
