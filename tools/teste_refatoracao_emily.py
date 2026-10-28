"""Tarefa difícil e real: refatorar a PRÓPRIA Emily numa cópia isolada em /tmp.

Clona o repositório (com as mudanças não commitadas) para /tmp, pede pelo laço
de verdade uma refatoração que atravessa módulos e testes, e no fim roda os
testes afetados SEM a Emily para conferir. O código do Vitor não é tocado:
a Emily recebe só o caminho da cópia.
"""
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import modelo  # noqa: E402

COPIA = Path(tempfile.gettempdir()) / "emily-copia-refatoracao"

PEDIDO = (
    "Faz uma refatoração na cópia da Emily que está em {p} (NÃO mexe em nenhuma outra pasta): "
    "as funções _texto_visual_sem_tags_de_voz e _tirar_falas_de_processo, que hoje estão dentro "
    "do interface_web.py, devem ir para um módulo novo texto_visual.py na raiz do projeto, com "
    "nomes públicos sem o underline (texto_visual_sem_tags_de_voz e tirar_falas_de_processo). "
    "O interface_web.py passa a importar do módulo novo, e todos os usos e testes que chamam "
    "os nomes antigos devem usar os novos. Não deixa alias com o nome velho. Testes que você "
    "precisa rodar: python3 -m pytest -q -p no:cacheprovider testes/test_fluxo_voz_ferramentas.py "
    "testes/test_stream_chat_web.py testes/test_fish_expressoes.py (rode na pasta {p})."
)


def preparar():
    shutil.rmtree(COPIA, ignore_errors=True)
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(RAIZ), str(COPIA)], check=True)
    # O clone tem só o último commit: copia por cima o estado atual (inclusive não commitado).
    rastreados = subprocess.run(["git", "ls-files", "-mo", "--exclude-standard"], cwd=RAIZ,
                                capture_output=True, text=True).stdout.split("\n")
    for nome in filter(None, rastreados):
        origem = RAIZ / nome
        if origem.is_file():
            destino = COPIA / nome
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(origem, destino)
    # Configuração local que não vai pro git (provedores do LLM): sem ela os
    # testes da cópia falham por ambiente, não pela refatoração.
    for nome in (".env",):
        if (RAIZ / nome).is_file():
            shutil.copy2(RAIZ / nome, COPIA / nome)
    subprocess.run(["git", "add", "-A"], cwd=COPIA, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "estado atual"],
                   cwd=COPIA, check=True)


def conferir():
    texto = lambda n: (COPIA / n).read_text(encoding="utf-8") if (COPIA / n).is_file() else ""
    novo = texto("texto_visual.py")
    iw = texto("interface_web.py")
    tudo = "".join(f.read_text(encoding="utf-8", errors="ignore") for f in COPIA.rglob("*.py")
                   if "backups" not in f.parts and ".git" not in f.parts
                   and f.name != Path(__file__).name)   # este script cita os nomes de propósito
    checks = {
        "módulo novo com as duas funções": "def texto_visual_sem_tags_de_voz" in novo and "def tirar_falas_de_processo" in novo,
        "interface_web importa do novo": "texto_visual" in iw and "def _texto_visual_sem_tags_de_voz" not in iw,
        "sem nome antigo em lugar nenhum": "_texto_visual_sem_tags_de_voz" not in tudo and "_tirar_falas_de_processo" not in tudo,
    }
    testes = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                             "testes/test_fluxo_voz_ferramentas.py", "testes/test_stream_chat_web.py",
                             "testes/test_fish_expressoes.py", "testes/test_tela_stream_pontual.py"],
                            cwd=COPIA, capture_output=True, text=True)
    importa = subprocess.run([sys.executable, "-c", "import interface_web, texto_visual"], cwd=COPIA,
                             capture_output=True, text=True)
    return checks, (testes.stdout.strip().splitlines() or ["?"])[-1], importa.returncode == 0


def main():
    if "--so-conferir" in sys.argv:
        checks, testes, importa = conferir()
        for nome, ok in checks.items():
            print(f"  [{'ok ' if ok else 'ERR'}] {nome}")
        print(f"  [{'ok ' if importa else 'ERR'}] interface_web e texto_visual importam")
        print("  testes afetados (por fora):", testes)
        return
    preparar()
    antes_original = subprocess.run(["git", "status", "--porcelain"], cwd=RAIZ, capture_output=True, text=True).stdout
    eventos = []

    def progresso(fase, dados):
        if fase == "ferramenta":
            eventos.append(dados.get("nome"))
        elif fase == "plano":
            eventos.append("plano(" + ",".join(p["estado"][0] for p in dados["passos"]) + ")")

    modelo.historico.clear()
    t0 = time.monotonic()
    resposta = modelo.conversar_com_ferramentas(PEDIDO.format(p=COPIA), canal="web", on_progresso=progresso)
    dt = time.monotonic() - t0
    checks, testes, importa = conferir()
    depois_original = subprocess.run(["git", "status", "--porcelain"], cwd=RAIZ, capture_output=True, text=True).stdout
    print(f"\n===== REFATORAÇÃO DA EMILY ({dt:.0f}s, {len(eventos)} passos) =====")
    print("ferramentas:", " → ".join(eventos))
    for nome, ok in checks.items():
        print(f"  [{'ok ' if ok else 'ERR'}] {nome}")
    print(f"  [{'ok ' if importa else 'ERR'}] interface_web e texto_visual importam")
    print("  testes afetados (por fora):", testes)
    print("  código do Vitor intocado:", "sim" if antes_original == depois_original else "NÃO!")
    print(subprocess.run(["git", "diff", "--stat"], cwd=COPIA, capture_output=True, text=True).stdout)
    print("RESPOSTA:\n" + resposta[:2000])


if __name__ == "__main__":
    main()
