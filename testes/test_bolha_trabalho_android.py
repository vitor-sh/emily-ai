from pathlib import Path

import pytest

TELA = Path(__file__).resolve().parents[1] / "EmilyAPP2/app/src/main/java/com/example/emilyapp/ChatConversationScreen.kt"
pytestmark = pytest.mark.skipif(not TELA.is_file(), reason="EmilyAPP2 fora deste checkout")


def test_bolha_de_passos_nao_some_com_preambulo_em_streaming():
    src = TELA.read_text(encoding="utf-8")
    # Com passos registrados, o texto do stream não pode esconder a bolha de trabalho.
    assert "(!mostrandoStream || AgentProgress.passos.isNotEmpty())" in src
    # Os dois pontos de renderização usam a mesma chave, em condições exclusivas.
    assert "if (emTrabalho && mostrandoStream)" in src
    assert "if (emTrabalho && !mostrandoStream)" in src
    assert src.count('item(key = "emily-trabalhando")') == 2
    # Com stream ativo, os passos vêm antes do texto parcial.
    assert src.index("if (emTrabalho && mostrandoStream)") < src.index('item(key = "streaming")')
