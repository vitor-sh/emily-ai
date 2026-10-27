"""A trava de arquivo funciona igual no Linux e no Windows e exclui outro processo."""
import subprocess
import sys
import textwrap
import time

from trava_arquivo import travar_arquivo

def test_trava_reentra_depois_de_liberar(tmp_path):
    alvo = tmp_path / "sub" / "x.lock"
    with travar_arquivo(alvo):
        pass
    with travar_arquivo(alvo):
        pass
    assert alvo.exists()

def test_outro_processo_espera_a_trava(tmp_path):
    alvo = tmp_path / "x.lock"
    marca = tmp_path / "pegou.txt"
    filho = textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {str(__import__('pathlib').Path(__file__).resolve().parents[1])!r})
        from trava_arquivo import travar_arquivo
        with travar_arquivo({str(alvo)!r}):
            open({str(marca)!r}, 'w').write(str(time.time()))
    """)
    with travar_arquivo(alvo):
        proc = subprocess.Popen([sys.executable, "-c", filho])
        time.sleep(1.5)
        assert not marca.exists(), "o outro processo entrou com a trava ocupada"
        liberou = time.time()
    assert proc.wait(timeout=30) == 0
    assert float(marca.read_text()) >= liberou - 0.05
