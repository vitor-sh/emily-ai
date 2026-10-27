"""Os scripts que a programação roda num Python separado precisam ir como
ARQUIVO para _internal nos builds Linux e Windows (regressão de 17/10)."""
import ast
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ESPERADOS = {"programacao_worker.py", "programacao_preview.py",
             "programacao_deploy.py", "programacao_ambiente.py"}


def _possiveis_dados_linux():
    arvore = ast.parse((RAIZ / "build_emily_linux.py").read_text(encoding="utf-8"))
    for no in arvore.body:
        if isinstance(no, ast.Assign) and any(
                isinstance(a, ast.Name) and a.id == "possiveis_dados" for a in no.targets):
            return ast.literal_eval(no.value)
    raise AssertionError("possiveis_dados não encontrado no build Linux")


def test_build_linux_inclui_scripts_na_raiz_do_internal():
    dados = dict(_possiveis_dados_linux())
    for nome in ESPERADOS:
        assert dados.get(nome) == ".", nome


def test_build_linux_falha_se_script_sumir_do_pacote():
    texto = (RAIZ / "build_emily_linux.py").read_text(encoding="utf-8")
    assert "SCRIPTS_PROGRAMACAO" in texto
    assert re.search(r"if _scripts_faltando:\s*\n\s*sys\.exit", texto)


def test_build_windows_inclui_scripts():
    import build_emily_windows as bw
    assert ESPERADOS <= set(bw.ARQUIVOS_DADOS)
    # destino calculado pelo build é a raiz de _internal
    for nome in ESPERADOS:
        assert str(Path(nome).parent) == "."


def test_scripts_existem_e_dependencias_locais_vao_junto():
    for nome in ESPERADOS:
        assert (RAIZ / nome).is_file(), nome
    # o worker importa programacao_ambiente: tem que estar na lista também
    worker = (RAIZ / "programacao_worker.py").read_text(encoding="utf-8")
    assert "from programacao_ambiente import" in worker
    assert "programacao_ambiente.py" in ESPERADOS
