"""Reabrir uma conversa não mostra as tags de emoção do Fish, mas o modelo continua recebendo."""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import interface_web  # noqa: E402

SALVAS = [
    {"papel": "user", "texto": "to aprendendo piano [dica] e tá difícil"},
    {"papel": "emily", "texto": "[warm, conversational] Vai ser assim no começo. [short pause] Ver nota [1]."},
    {"papel": "emily", "texto": "[laughing]"},
]


class HistoricoSemTagsFish(unittest.TestCase):
    def test_abrir_conversa_esconde_tags_e_preserva_contexto(self):
        conversas = types.SimpleNamespace(abrir=lambda cid: [dict(m) for m in SALVAS],
                                          versoes=lambda cid: {},
                                          para_o_modelo=lambda cid: list(SALVAS))
        historico = []
        modelo = types.SimpleNamespace(web_turno_ativo=lambda cid=None: False,
                                       definir_historico=historico.extend)
        janela = mock.MagicMock()
        api = interface_web.Api(janela)
        with mock.patch.dict(sys.modules, {"conversas": conversas, "modelo": modelo}), \
             mock.patch.object(api, "_demo_ativo", return_value=False):
            saida = api.abrir_conversa("c1")

        textos = [m["texto"] for m in saida]
        # Texto do Vitor fica intacto; da Emily somem só as tags de voz (a referência [1] fica).
        self.assertEqual(textos[0], "to aprendendo piano [dica] e tá difícil")
        self.assertNotIn("[warm", textos[1])
        self.assertNotIn("[short pause]", textos[1])
        self.assertIn("Vai ser assim no começo.", textos[1])
        self.assertIn("[1]", textos[1])
        # Mensagem que era só tag não vira balão vazio.
        self.assertEqual(len(saida), 2)
        # O contexto do modelo continua com as tags, pra ela seguir expressiva.
        self.assertIn("[warm, conversational]", historico[1]["texto"])


if __name__ == "__main__":
    unittest.main()
