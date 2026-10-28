"""Teste real do executor da programação, simulando a Emily empacotada.

Copia programacao.py para uma pasta "_internal" falsa (sem os scripts
auxiliares, como no pacote), cria uma sessão de um projeto de exemplo e roda
um teste pelo executor de verdade. Antes da correção de 17/10 voltava
"interrompido"; agora tem que voltar "concluido" com a saída.
"""
import importlib.util
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

falso = Path(tempfile.mkdtemp(prefix="emily-internal-"))
shutil.copy2(RAIZ / "programacao.py", falso / "programacao.py")
spec = importlib.util.spec_from_file_location("programacao", falso / "programacao.py")
prog = importlib.util.module_from_spec(spec)
sys.modules["programacao"] = prog
spec.loader.exec_module(prog)
assert not (falso / "programacao_worker.py").exists()

projeto = Path(tempfile.mkdtemp(prefix="emily-proj-"))
(projeto / "testes").mkdir()
(projeto / "calc.py").write_text("def soma(a, b):\n    return a + b\n")
(projeto / "testes" / "test_calc.py").write_text(
    f"import sys; sys.path.append({str(RAIZ)!r})\n"
    "import llm  # o import que morria com EMILY_PROVEDOR_LLM herdado\n"
    "from calc import soma\n\ndef test_soma():\n    assert soma(2, 3) == 5\n")

r = prog.start("teste do executor", str(projeto))
sid = r["sessao"]
print("sessão:", sid)
r = prog.execute("executar", {"sessao": sid, "comando": f"{sys.executable} -m pytest -q -p no:cacheprovider",
                              "finalidade": "teste"})
jid = r.get("trabalho")
print("iniciou:", r.get("estado"), r.get("erro") or "")
for _ in range(120):
    r = prog.execute("status", {"sessao": sid, "trabalho": jid})
    if r.get("estado") not in ("iniciando", "executando"):
        break
    time.sleep(0.5)
print("estado final:", r.get("estado"), "· código:", r.get("codigo_saida"))
print("saída:\n" + "\n".join((r.get("saida") or "").strip().splitlines()[-25:]))
print("erro:", r.get("erro") or "-")
shutil.rmtree(prog.STORE / sid, ignore_errors=True)
shutil.rmtree(projeto, ignore_errors=True)
shutil.rmtree(falso, ignore_errors=True)
print("RESULTADO:", "OK" if r.get("estado") == "concluido" else "FALHOU")
