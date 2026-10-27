"""Código inline (`crases`) no chat do Android precisa ser legível no tema escuro.

A compose-markdown usa por padrão fundo cinza claro para código inline, que com
o texto branco do tema escuro fica ilegível. Aqui conferimos que a bolha da
Emily define as duas cores e que o contraste passa de 4.5:1 (WCAG AA).
"""
import re
import unittest
from pathlib import Path

ARQ = Path(__file__).resolve().parents[1] / "EmilyAPP2/app/src/main/java/com/example/emilyapp/ChatConversationScreen.kt"


def _lum(hex6: str) -> float:
    def canal(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex6[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * canal(r) + 0.7152 * canal(g) + 0.0722 * canal(b)


def _contraste(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@unittest.skipUnless(ARQ.exists(), "EmilyAPP2 não vem neste checkout")
class CodigoInlineTest(unittest.TestCase):
    def setUp(self):
        fonte = ARQ.read_text(encoding="utf-8")
        inicio = fonte.index("private fun MensagemEmily(")
        md = fonte.index("MarkdownText(", inicio)
        self.bloco = fonte[md:fonte.index("// Chip de Fontes", md)]

    def _cor(self, nome: str) -> str:
        m = re.search(nome + r"\s*=\s*Color\(0xFF([0-9A-Fa-f]{6})\)", self.bloco)
        self.assertIsNotNone(m, f"{nome} não definido no MarkdownText da Emily")
        return m.group(1)

    def test_cores_definidas_e_legiveis(self):
        fundo = self._cor("syntaxHighlightColor")
        texto = self._cor("syntaxHighlightTextColor")
        self.assertGreaterEqual(_contraste(fundo, texto), 4.5)

    def test_fundo_escuro_nao_destoa_do_tema(self):
        # Fundo claro era exatamente o bug: tem que ser escuro.
        self.assertLess(_lum(self._cor("syntaxHighlightColor")), 0.1)


if __name__ == "__main__":
    unittest.main()
