"""Roda os testes da Emily no Windows sem tocar nos dados reais.

Desliga a leitura do .env (o provedor de verdade não é aceito nos testes) e liga
o HOME isolado do conftest. Uso, a partir da raiz do projeto:
    python testar_windows.py                      # conjunto padrão (laço do agente)
    python testar_windows.py testes/test_x.py -q  # qualquer argumento do pytest
"""
import os
import sys

RAIZ = os.path.dirname(os.path.abspath(__file__))
os.environ["EMILY_PROVEDOR_LLM"] = "claude"
os.environ["EMILY_TESTES_ISOLAR"] = "1"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.dont_write_bytecode = True

import dotenv  # noqa: E402

dotenv.load_dotenv = lambda *args, **kwargs: False
os.chdir(RAIZ)
sys.path.insert(0, RAIZ)

import pytest  # noqa: E402

PADRAO = [
    "-q", "-p", "no:cacheprovider", "--tb=line",
    "testes/test_contexto_esquecimento_windows.py",
    "testes/test_pausa_investigacao_windows.py",
    "testes/test_retencao_resposta_windows.py",
    "testes/test_instalacao_local_windows.py",
    "testes/test_trabalho_codigo.py",
    "testes/test_orcamento_agente.py",
    "testes/test_retomada_acoes.py",
    "testes/test_retomada_tarefa.py",
]
raise SystemExit(pytest.main(sys.argv[1:] or PADRAO))
