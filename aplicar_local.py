"""Aplica na Emily instalada as mudanças da fonte, sem compilar (Windows).

Uso, a partir da raiz do projeto:
    python aplicar_local.py              # mostra o que mudaria e não grava nada
    python aplicar_local.py --aplicar    # ensaia, aplica e reabre a Emily
    python aplicar_local.py --desfazer   # volta a instalação como estava antes

Só leva para a instalação arquivos que já estão com commit, comparados com o
commit de que o exe instalado foi compilado. Assim a instalação nunca recebe
algo que a fonte não tem, que foi o erro da pasta 1.1.69 (WINDOWS.md).

Os .py vão para _internal/.emily-python-local/<versão>, que o runtime hook põe
na frente dos módulos do exe. Os arquivos de web/ e das outras pastas de dados
vão direto para _internal, onde o app os lê. Antes de gravar, os módulos passam
pelo ensaio de importação do próprio exe (EMILY_PREFLIGHT). O próximo build
substitui tudo isso, porque o instalador apaga o _internal inteiro.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
MARCADOR = ".emily-aplicado-local.json"
BACKUPS = Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "Emily" / "backups"

# Pastas de dados que o app lê de _internal (mesmo conjunto do atualizador).
PASTAS_DADOS = ("web", "static", "img", "assets", "emily-gateway-service",
                "memoria_unificada", "emily_cloud")
# Rodam antes do hook ou ficam fora do pacote: só um build novo muda estes.
SO_NO_BUILD = {"pyi_rhook_emily.py", "emily_bootstrap.py", "emily_acesso_windows.py"}
# Ferramentas de desenvolvimento: não fazem parte do app instalado.
FORA_DO_APP = {"build_emily.py", "build_emily_linux.py", "build_emily_windows.py",
               "aplicar_local.py", "testar_windows.py", "preparar_windows_fonte.py",
               "publicar_windows.py", "interface.py"}
EXIGEM_BUILD = ("requirements", ".spec", "installer/", "windows-build/", ".github/")


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(RAIZ), *args], capture_output=True,
                          text=True, encoding="utf-8", check=True).stdout


def pasta_instalada() -> Path:
    """Pasta da Emily instalada, pelo atalho do menu Iniciar ou da área de trabalho."""
    import winreg
    chave = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, chave) as raiz:
        for i in range(winreg.QueryInfoKey(raiz)[0]):
            with winreg.OpenKey(raiz, winreg.EnumKey(raiz, i)) as item:
                try:
                    nome = winreg.QueryValueEx(item, "DisplayName")[0]
                    local = winreg.QueryValueEx(item, "InstallLocation")[0]
                except OSError:
                    continue
                if nome == "Emily" and (Path(local) / "Emily.exe").is_file():
                    return Path(local)
    raise SystemExit("Não achei a Emily instalada (registro de desinstalação).")


def versao_instalada(internal: Path) -> str:
    return json.loads((internal / "windows-release.json").read_text(encoding="utf-8"))["version"]


def commit_base(internal: Path, versao: str) -> str:
    """Commit de que o exe instalado saiu: o da última aplicação local, ou o do build."""
    marcador = internal / MARCADOR
    if marcador.is_file():
        return json.loads(marcador.read_text(encoding="utf-8"))["base"]
    construido = internal / ".emily-build-commit"
    if construido.is_file():
        return construido.read_text(encoding="utf-8").strip()
    raise SystemExit(
        f"Não sei de qual commit a {versao} instalada foi compilada. Rode uma vez:\n"
        f"    python aplicar_local.py --base <commit>\n"
        "com o commit do build (o build local grava isso sozinho daqui em diante).")


def mudancas(base: str) -> tuple[list[str], list[str], list[str]]:
    """(arquivos para aplicar, removidos, os que pedem build) entre base e HEAD."""
    aplicar, removidos, build = [], [], []
    for linha in _git("diff", "--name-status", "--no-renames", base, "HEAD").splitlines():
        estado, nome = linha.split("\t", 1)
        if (nome.startswith(("testes/", "tests/", "backups/", "docs/")) or nome.endswith(".md")
                or nome in FORA_DO_APP or nome == "windows-build/build-local.ps1"):
            continue
        if nome in SO_NO_BUILD or nome.startswith(EXIGEM_BUILD):
            build.append(nome)
        elif "/" not in nome and nome.endswith(".py") and not nome.startswith("_"):
            (removidos if estado == "D" else aplicar).append(nome)
        elif nome.split("/", 1)[0] in PASTAS_DADOS:
            (removidos if estado == "D" else aplicar).append(nome)
    return aplicar, removidos, build


def destino_de(nome: str, internal: Path, override: Path) -> Path:
    return override / nome if "/" not in nome else internal.joinpath(*nome.split("/"))


def conteudo(nome: str) -> bytes:
    return subprocess.run(["git", "-C", str(RAIZ), "show", f"HEAD:{nome}"],
                          capture_output=True, check=True).stdout


def ensaiar(exe: Path, internal: Path, override: Path, novos: dict[str, bytes]) -> None:
    """Importa, com o Python do exe, os módulos de override atuais mais os novos."""
    with tempfile.TemporaryDirectory(prefix="emily-ensaio-") as tmp:
        pasta = Path(tmp) / "override"
        pasta.mkdir()
        for origem in (internal, override):
            if origem.is_dir():
                for arq in origem.glob("*.py"):
                    shutil.copy2(arq, pasta / arq.name)
        for nome, dados in novos.items():
            if "/" not in nome:
                (pasta / nome).write_bytes(dados)
        saida = Path(tmp) / "preflight.json"
        ambiente = dict(os.environ, EMILY_PREFLIGHT="1", EMILY_OVERRIDE_DIR=str(pasta),
                        EMILY_PREFLIGHT_OUT=str(saida))
        r = subprocess.run([str(exe)], cwd=exe.parent, env=ambiente, timeout=190,
                           capture_output=True, text=True, errors="replace")
        try:
            resultado = json.loads(saida.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise SystemExit("O ensaio do exe não devolveu resultado. Nada foi gravado.") from None
        if r.returncode or resultado.get("rc"):
            raise SystemExit("O ensaio falhou, nada foi gravado:\n  "
                             + "\n  ".join(resultado.get("falhas") or ["sem detalhe"]))
        print(f"Ensaio do exe ok ({resultado.get('total')} módulos importados).")


def emily_aberta() -> bool:
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Emily.exe", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True, errors="replace")
    return "Emily.exe" in r.stdout


def fechar_emily(exe: Path) -> None:
    # Fecha pela bandeja não existe por linha de comando. taskkill sem /F pede
    # para fechar, e a Emily só é forçada se não sair sozinha em 15 s.
    subprocess.run(["taskkill", "/IM", "Emily.exe", "/T"], capture_output=True)
    for _ in range(30):
        if not emily_aberta():
            return
        time.sleep(0.5)
    subprocess.run(["taskkill", "/IM", "Emily.exe", "/T", "/F"], capture_output=True)
    time.sleep(1)


def abrir_emily(exe: Path) -> None:
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(exe), "--gateway"], cwd=exe.parent, creationflags=flags, close_fds=True)
    subprocess.Popen([str(exe)], cwd=exe.parent, creationflags=flags, close_fds=True)


def aplicar(exe: Path, internal: Path, override: Path, base: str, arquivos, removidos) -> None:
    novos = {nome: conteudo(nome) for nome in arquivos}
    ensaiar(exe, internal, override, novos)
    backup = BACKUPS / f"aplicar-local-{time.strftime('%Y%m%d-%H%M%S')}"
    backup.mkdir(parents=True)
    registro = []
    aberta = emily_aberta()
    if aberta:
        print("Fechando a Emily...")
        fechar_emily(exe)
    for nome in [*arquivos, *removidos]:
        destino = destino_de(nome, internal, override)
        copia = None
        if destino.is_file():
            copia = backup / f"{len(registro):03d}-{destino.name}"
            shutil.copy2(destino, copia)
        registro.append({"destino": str(destino), "backup": str(copia) if copia else None})
        if nome in novos:
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(novos[nome])
        elif destino.is_file():
            destino.unlink()
    marcador = internal / MARCADOR
    anterior = marcador.read_bytes() if marcador.is_file() else None
    (backup / "registro.json").write_text(json.dumps(
        {"arquivos": registro, "marcador": anterior.decode("utf-8") if anterior else None},
        ensure_ascii=False, indent=1), encoding="utf-8")
    head = _git("rev-parse", "HEAD").strip()
    marcador.write_text(json.dumps({"base": base, "aplicado": head,
                                    "quando": time.strftime("%Y-%m-%d %H:%M:%S"),
                                    "backup": str(backup)}, ensure_ascii=False),
                        encoding="utf-8")
    print(f"Aplicados {len(arquivos)} arquivo(s), removidos {len(removidos)}. "
          f"Commit {head[:7]}. Backup em {backup}")
    if aberta:
        print("Reabrindo a Emily...")
        abrir_emily(exe)


def desfazer(internal: Path) -> None:
    marcador = internal / MARCADOR
    if not marcador.is_file():
        raise SystemExit("Não há aplicação local para desfazer.")
    backup = Path(json.loads(marcador.read_text(encoding="utf-8"))["backup"])
    dados = json.loads((backup / "registro.json").read_text(encoding="utf-8"))
    exe = internal.parent / "Emily.exe"
    aberta = emily_aberta()
    if aberta:
        fechar_emily(exe)
    for item in reversed(dados["arquivos"]):
        destino = Path(item["destino"])
        if item["backup"]:
            shutil.copy2(item["backup"], destino)
        elif destino.is_file():
            destino.unlink()
    if dados["marcador"]:
        marcador.write_text(dados["marcador"], encoding="utf-8")
    else:
        marcador.unlink()
    print(f"Desfeito a partir de {backup}.")
    if aberta:
        abrir_emily(exe)


def main() -> int:
    op = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    op.add_argument("--aplicar", action="store_true", help="grava e reabre a Emily")
    op.add_argument("--desfazer", action="store_true", help="desfaz a última aplicação")
    op.add_argument("--base", help="commit de que o exe instalado foi compilado (só na 1ª vez)")
    a = op.parse_args()
    if os.name != "nt":
        raise SystemExit("Só para a Emily do Windows.")
    pasta = pasta_instalada()
    exe, internal = pasta / "Emily.exe", pasta / "_internal"
    if a.desfazer:
        desfazer(internal)
        return 0
    versao = versao_instalada(internal)
    override = internal / ".emily-python-local" / versao
    if _git("status", "--porcelain", "--untracked-files=no").strip():
        print("Aviso: há mudanças sem commit. Elas NÃO entram; só o que tem commit é aplicado.")
    if a.base:
        base = _git("rev-parse", "--verify", a.base + "^{commit}").strip()
    else:
        base = commit_base(internal, versao)
    arquivos, removidos, build = mudancas(base)
    print(f"Emily {versao} em {pasta}")
    print(f"Base {base[:7]} -> HEAD {_git('rev-parse', '--short', 'HEAD').strip()}")
    for nome in arquivos:
        print(f"  aplicar  {nome}")
    for nome in removidos:
        print(f"  remover  {nome}")
    if build:
        print("Estes só entram com um build novo (ver WINDOWS.md):")
        for nome in build:
            print(f"  build    {nome}")
    if not arquivos and not removidos:
        print("Nada para aplicar.")
        return 0
    if not a.aplicar:
        print("\nNada foi gravado. Para aplicar: python aplicar_local.py --aplicar")
        return 0
    aplicar(exe, internal, override, base, arquivos, removidos)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
