"""Teste real de programação: a Emily faz tarefas num projeto de exemplo e eu confiro por fora.

Cria um projeto pequeno em /tmp (git), pede tarefas pelo laço de verdade
(conversar_com_ferramentas) e, no fim de cada uma, roda os testes do projeto
SEM a Emily para saber se ela entregou de verdade. Não mexe em nada fora de /tmp.

Uso: python3 tools/teste_programacao_real.py [número da tarefa]
"""
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import modelo  # noqa: E402

BASE = Path(tempfile.gettempdir()) / "emily-teste-prog"

ARQUIVOS = {
    "loja/precos.py": '''
        def calcular_total(itens):
            """Soma preço * quantidade de cada item."""
            total = 0
            for item in itens:
                total += item["preco"] * item["qtd"]
            return total


        def aplicar_desconto(total, percentual):
            return total - total * percentual / 100
    ''',
    "loja/carrinho.py": '''
        from loja.precos import calcular_total, aplicar_desconto


        class Carrinho:
            def __init__(self):
                self.itens = []

            def adicionar(self, nome, preco, qtd=1):
                self.itens.append({"nome": nome, "preco": preco, "qtd": qtd})

            def total(self, cupom=None):
                valor = calcular_total(self.itens)
                if cupom == "DEZ":
                    valor = aplicar_desconto(valor, 10)
                return valor
    ''',
    "loja/relatorio.py": '''
        from loja.precos import calcular_total


        def resumo(itens):
            return f"{len(itens)} itens, total R$ {calcular_total(itens):.2f}"
    ''',
    "loja/__init__.py": "",
    "testes/test_loja.py": '''
        from loja.carrinho import Carrinho
        from loja.relatorio import resumo


        def test_total_simples():
            c = Carrinho()
            c.adicionar("cafe", 10.0, 2)
            assert c.total() == 20.0


        def test_cupom():
            c = Carrinho()
            c.adicionar("cafe", 100.0)
            assert c.total("DEZ") == 90.0


        def test_resumo():
            assert resumo([{"nome": "x", "preco": 5.0, "qtd": 2}]) == "1 itens, total R$ 10.00"
    ''',
}

TAREFAS = [
    # 1. refatoração em vários arquivos: renomear + mudar assinatura + manter testes passando
    ("Refatora o projeto em {p}: renomeia a função calcular_total para subtotal em todo o código "
     "(definição, imports e usos), e faz aplicar_desconto recusar percentual fora de 0 a 100 com "
     "ValueError. Adiciona um teste pro ValueError. Os testes do projeto rodam com "
     "'python3 -m pytest -q' na pasta.",
     lambda p: ("def subtotal" in (p / "loja/precos.py").read_text()
                and "calcular_total" not in "".join(f.read_text() for f in p.rglob("*.py"))
                and "ValueError" in (p / "loja/precos.py").read_text()
                and "ValueError" in "".join(f.read_text() for f in (p / "testes").rglob("*.py")))),
    # 2. bug com teste falhando: ela precisa achar e corrigir
    ("No projeto em {p} o cupom 'DEZ' tá sendo aplicado também quando o cupom vem minúsculo "
     "('dez')? Eu quero que aceite maiúsculo e minúsculo, e que cupom desconhecido levante "
     "ValueError('cupom inválido'). Corrige e cobre com testes.",
     lambda p: "lower" in (p / "loja/carrinho.py").read_text() or "upper" in (p / "loja/carrinho.py").read_text()),
]


def preparar(pasta: Path) -> None:
    shutil.rmtree(pasta, ignore_errors=True)
    for nome, conteudo in ARQUIVOS.items():
        alvo = pasta / nome
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_text(textwrap.dedent(conteudo).lstrip())
    subprocess.run(["git", "init", "-q"], cwd=pasta, check=True)
    subprocess.run(["git", "add", "-A"], cwd=pasta, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"],
                   cwd=pasta, check=True)


def main(indices):
    for i in indices:
        pedido, conferir = TAREFAS[i - 1]
        pasta = BASE / f"tarefa{i}"
        preparar(pasta)
        eventos = []

        def progresso(fase, dados):
            if fase == "ferramenta":
                eventos.append(dados.get("nome"))
            elif fase == "plano":
                eventos.append("plano:" + "|".join(f"{p['estado'][0]}:{p['passo'][:25]}" for p in dados["passos"]))

        modelo.historico.clear()
        t0 = time.monotonic()
        resposta = modelo.conversar_com_ferramentas(pedido.format(p=pasta), canal="web", on_progresso=progresso)
        dt = time.monotonic() - t0
        testes = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                                cwd=pasta, capture_output=True, text=True)
        ultima = (testes.stdout.strip().splitlines() or ["?"])[-1]
        diff = subprocess.run(["git", "diff", "--stat"], cwd=pasta, capture_output=True, text=True).stdout
        print(f"\n===== TAREFA {i} ({dt:.0f}s) =====")
        print("ferramentas:", " → ".join(eventos))
        print("conferência por fora:", "OK" if conferir(pasta) else "FALHOU",
              "· testes do projeto:", ultima)
        print("diff:\n" + diff)
        print("RESPOSTA:\n" + resposta[:1800])


if __name__ == "__main__":
    main([int(a) for a in sys.argv[1:]] or range(1, len(TAREFAS) + 1))
