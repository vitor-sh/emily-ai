"""Sincronia PC <-> Oracle com repositórios git locais (sem rede)."""
import shutil
import subprocess
from pathlib import Path
import pytest
import codigo_oracle as co

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git não instalado neste ambiente')

def git(pasta, *args):
    return subprocess.run(['git', '-C', str(pasta), *co.AUTOR, *args], check=True, capture_output=True).stdout.decode().strip()

@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    pc = tmp_path/'pc'; pc.mkdir()
    (pc/'a.py').write_text('a = 1\n', newline='\n'); (pc/'b.py').write_text('b = 1\n', newline='\n')
    (pc/'EmilyAPP2').mkdir(); (pc/'EmilyAPP2/version.properties').write_text('100\n', newline='\n')
    semente = tmp_path/'semente'; semente.mkdir()
    for nome in ('a.py', 'b.py', 'EmilyAPP2/version.properties'):
        (semente/nome).parent.mkdir(parents=True, exist_ok=True); (semente/nome).write_bytes((pc/nome).read_bytes())
    git(semente, 'init', '-q', '-b', 'main'); git(semente, 'add', '-A'); git(semente, 'commit', '-q', '-m', 'base')
    bare = tmp_path/'repo.git'
    subprocess.run(['git', 'clone', '-q', '--bare', str(semente), str(bare)], check=True)
    oracle = tmp_path/'oracle'
    subprocess.run(['git', 'clone', '-q', str(bare), str(oracle)], check=True)
    monkeypatch.setattr(co, 'PASTA', oracle)
    monkeypatch.setattr(co, 'ESPELHO', tmp_path/'espelho')
    monkeypatch.setattr(co, 'REMOTO', str(bare))
    monkeypatch.setattr(co, 'ESTADO', tmp_path/'estado.json')
    co.sincronizar(pc)  # primeira rodada cria o espelho com a base
    return pc, oracle

def test_mudanca_so_na_oracle_chega_no_pc(ambiente):
    pc, oracle = ambiente
    (oracle/'a.py').write_text('a = 2\n', newline='\n'); (oracle/'novo.py').write_text('n = 1\n', newline='\n')
    co.registrar('Emily: teste')
    r = co.sincronizar(pc)
    assert r['ok'] and sorted(r['recebidos']) == ['a.py', 'novo.py']
    assert (pc/'a.py').read_text() == 'a = 2\n' and (pc/'novo.py').is_file()

def test_mudanca_do_pc_vai_pra_oracle(ambiente):
    pc, oracle = ambiente
    (pc/'b.py').write_text('b = 9\n', newline='\n')
    assert co.sincronizar(pc)['enviado']
    co.atualizar()
    assert (oracle/'b.py').read_text() == 'b = 9\n'

def test_dois_lados_no_mesmo_arquivo_e_conflito_sem_gravar(ambiente):
    pc, oracle = ambiente
    (oracle/'a.py').write_text('a = oracle\n', newline='\n'); (oracle/'b.py').write_text('b = oracle\n', newline='\n'); co.registrar('Emily')
    (pc/'a.py').write_text('a = pc\n', newline='\n')
    r = co.sincronizar(pc)
    assert not r['ok'] and r['conflitos'] == ['a.py']
    # Nada gravado: nem o arquivo sem conflito.
    assert (pc/'a.py').read_text() == 'a = pc\n' and (pc/'b.py').read_text() == 'b = 1\n'
    co.atualizar(); assert (oracle/'a.py').read_text() == 'a = oracle\n'

def test_versao_do_apk_dos_dois_lados_fica_com_a_maior(ambiente):
    pc, oracle = ambiente
    (oracle/'EmilyAPP2/version.properties').write_text('103\n', newline='\n'); co.registrar('Emily')
    (pc/'EmilyAPP2/version.properties').write_text('101\n', newline='\n')
    r = co.sincronizar(pc)
    assert r['ok'] and (pc/'EmilyAPP2/version.properties').read_text() == '103\n'

def test_remocao_na_oracle_remove_no_pc(ambiente):
    pc, oracle = ambiente
    (oracle/'b.py').unlink(); co.registrar('Emily')
    assert co.sincronizar(pc)['ok'] and not (pc/'b.py').exists()
