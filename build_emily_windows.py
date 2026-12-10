"""Build privado Windows 11 x64 a partir da raiz atual de minha-ia.

Executar no Windows com Python 3.13 x64 e Inno Setup 6:
  py -3.13 -m pip install -r requirements-windows.txt
  py -3.13 build_emily_windows.py --version 1.0.0 \
      --gateway-url https://SEU-GATEWAY --include-private-env
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

RAIZ = Path(__file__).resolve().parent
PASTAS_DADOS = ("web", "static", "img", "assets", "extensao_emily",
                "emily-gateway-service", "hollow_knight_emily/art",
                "hollow_knight_emily/mod", "hollow_knight_emily/runtime")
# Rodam num Python separado (python script.py): precisam existir como arquivo.
SCRIPTS_PROGRAMACAO = ("programacao_worker.py", "programacao_preview.py",
                       "programacao_deploy.py", "programacao_ambiente.py")
ARQUIVOS_DADOS = ("emilyimage.png", "emily.gif", "requirements.txt",
                  "regras_servidor.md", "installer/emily.ico", *SCRIPTS_PROGRAMACAO)
PACOTES = ("memoria_unificada", "emily_cloud", "hollow_knight_emily",
           "google.auth", "google.oauth2")
COLETAR = ("discord", "aiohttp", "watchdog", "webview", "pystray",
           "chromadb", "onnxruntime", "tokenizers", "soundcard",
           "flask", "websockets", "playwright",
           # casa_inteligente.py importa tinytuya dentro das funções (invisível ao PyInstaller).
           "tinytuya", "colorama",
           # presenca_pc.py importa winrt (mídia do Windows) dentro de função.
           "winrt",
           # percepcao_ui.py importa comtypes (UI Automation) dentro de função.
           "comtypes")


def modulos_raiz() -> list[str]:
    ignorar = {"emily_bootstrap", "pyi_rhook_emily", "build_emily",
               "build_emily_linux", "build_emily_windows", "publicar_windows",
               "preparar_windows_fonte"}
    return [p.stem for p in RAIZ.glob("*.py")
            if not p.stem.startswith(("_", "test_", "testar_", "test_emily"))
            and p.stem not in ignorar]


def compilar_lancador() -> Path:
    destino = RAIZ / "windows-build" / "EmilyUpdateHelper.exe"
    destino.parent.mkdir(parents=True, exist_ok=True)
    csc = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([str(csc), "/nologo", "/codepage:65001", "/target:winexe", "/reference:System.Windows.Forms.dll",
                    f"/out:{destino}", str(RAIZ / "installer" / "EmilyUpdateHelper.cs")], check=True)
    return destino


def preparar_argumentos(versao: str, gateway_url: str, privado: bool) -> list[str]:
    from acesso_windows import empacotar_privado
    from windows_update import _versao
    _versao(versao)
    senha = os.environ.get("EMILY_MASTER_PASSWORD", "")
    if not senha:
        raise ValueError("configure o segredo EMILY_MASTER_PASSWORD no GitHub Actions (mínimo 8 caracteres)")
    segredo = RAIZ / ".env"
    if not segredo.is_file():
        raise FileNotFoundError("o build com senha exige o .env privado apenas na etapa de empacotamento")
    acesso = RAIZ / "windows-build" / "acesso-privado.json"
    acesso.parent.mkdir(exist_ok=True)
    acesso.write_text(json.dumps(empacotar_privado(senha, segredo.read_bytes())), encoding="utf-8")
    gateway_url = gateway_url.rstrip("/")
    if not gateway_url.startswith("https://"):
        raise ValueError("gateway público precisa de HTTPS")
    metadados = RAIZ / "windows-build" / "windows-release.json"
    metadados.parent.mkdir(exist_ok=True)
    metadados.write_text(json.dumps({"version": versao,
                                     "sync_url": gateway_url,
                                     "update_url": gateway_url + "/windows/update"}),
                         encoding="utf-8")
    args = ["emily_acesso_windows.py", "--name=Emily", "--onedir", "--noconsole",
            "--noconfirm", "--clean", f"--paths={RAIZ}",
            f"--icon={RAIZ / 'installer' / 'emily.ico'}",
            f"--runtime-hook={RAIZ / 'pyi_rhook_emily.py'}",
            # Modo UTF-8 do Python no app congelado: open()/write_text sem
            # encoding deixam de usar cp1252 e não estouram com emoji/acento.
            "--python-option=X utf8_mode=1",
            "--hidden-import=webview.platforms.edgechromium",
            "--hidden-import=mss.windows",
            "--collect-data=certifi",
            "--hidden-import=pynput._util.win32",
            "--hidden-import=pynput.keyboard._win32",
            "--hidden-import=pynput.mouse._win32"]
    for nome in modulos_raiz():
        args.append(f"--hidden-import={nome}")
    for nome in PACOTES:
        args.append(f"--collect-submodules={nome}")
    for nome in COLETAR:
        args.append(f"--collect-all={nome}")
    for nome in PASTAS_DADOS:
        caminho = RAIZ / nome
        if caminho.exists():
            args.append(f"--add-data={caminho}{os.pathsep}{nome}")
    for nome in ARQUIVOS_DADOS:
        caminho = RAIZ / nome
        if caminho.is_file():
            destino = str(Path(nome).parent)
            args.append(f"--add-data={caminho}{os.pathsep}{destino}")
    args.append(f"--add-data={metadados}{os.pathsep}.")
    args.append(f"--add-data={acesso}{os.pathsep}.")
    args.append(f"--add-data={RAIZ / 'windows-build' / 'EmilyUpdateHelper.exe'}{os.pathsep}.")
    # Todo instalador oferece as duas entradas. Nem a senha nem o .env aberto
    # entram no pacote, mesmo quando o build é feito para uso pessoal.
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FileNotFoundError("ffmpeg.exe não encontrado no PATH do Windows de build")
    args.append(f"--add-binary={ffmpeg}{os.pathsep}.")
    browsers = RAIZ / "windows-build" / "playwright-browsers"
    if browsers.is_dir():
        args.append(f"--add-data={browsers}{os.pathsep}playwright-browsers")
    return args


def validar_perfil_publico(exe: Path, ambiente: dict[str, str]) -> None:
    with TemporaryDirectory(prefix="emily-public-preflight-") as pasta:
        config = Path(pasta) / "provedor.env"
        config.write_text(
            "# >>> provedor: publico\n"
            "EMILY_PROVEDOR_PUBLICO_NOME=Compatível com OpenAI\n"
            "EMILY_PROVEDOR_PUBLICO_BASE=http://127.0.0.1:20128/v1\n"
            "EMILY_PROVEDOR_PUBLICO_CHAVE=EMILY_PUBLIC_LLM_KEY\n"
            "EMILY_PROVEDOR_PUBLICO_MODELO=modelo-de-teste\n"
            "EMILY_PROVEDOR_PUBLICO_TIPO=openai\n"
            "# <<< provedor: publico\n",
            encoding="utf-8",
        )
        env = {k: v for k, v in ambiente.items() if not k.startswith("EMILY_")}
        env.update(EMILY_PUBLIC_MODE="1", EMILY_CONFIG_FILE=str(config),
                   EMILY_PUBLIC_HOME=pasta, EMILY_DATA_DIR=str(Path(pasta) / "dados"),
                   EMILY_PUBLIC_LLM_KEY="teste-local", EMILY_PROVEDOR_LLM="publico",
                   PYTHON_DOTENV_DISABLED="1")
        subprocess.run([str(exe), "--public-preflight"], cwd=pasta, env=env,
                       timeout=60, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--gateway-url", required=True)
    parser.add_argument("--include-private-env", action="store_true",
                        help="obsoleto: as credenciais sempre entram somente cifradas")
    op = parser.parse_args()
    if os.name != "nt":
        parser.error("o executável Windows precisa ser gerado no Windows")
    if sys.maxsize <= 2 ** 32:
        parser.error("use Python x64")
    if sys.version_info[:2] != (3, 13):
        parser.error("o build foi preparado para Python 3.13 x64")
    iscc = shutil.which("ISCC.exe") or shutil.which("ISCC")
    if not iscc:
        parser.error("Inno Setup 6 (ISCC.exe) não encontrado no PATH")
    webview2 = RAIZ / "windows-build" / "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
    if not webview2.is_file():
        parser.error("baixe o Evergreen Standalone Installer x64 da Microsoft em "
                     "windows-build/MicrosoftEdgeWebView2RuntimeInstallerX64.exe")
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        parser.error("instale requirements-windows.txt")
    ambiente = dict(os.environ)
    browsers = RAIZ / "windows-build" / "playwright-browsers"
    # O diretório pode existir de um build antigo com outra revisão. O
    # instalador do Playwright é idempotente e garante a revisão atual.
    # Sem --only-shell: o navegador interno usa o Chromium completo (headless
    # novo, menos captcha) e mantém o shell como reserva.
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"],
                   cwd=RAIZ, env={**ambiente, "PLAYWRIGHT_BROWSERS_PATH": str(browsers)},
                   check=True)
    compilar_lancador()
    args = preparar_argumentos(op.version, op.gateway_url, op.include_private_env)
    subprocess.run([sys.executable, "-m", "PyInstaller", *args], cwd=RAIZ,
                   env=ambiente, check=True)
    exe = RAIZ / "dist" / "Emily" / "Emily.exe"
    if not exe.is_file():
        raise RuntimeError("PyInstaller não gerou Emily.exe")
    # aplicar_local.py compara a fonte com o commit de que este exe saiu.
    commit = subprocess.run(["git", "-C", str(RAIZ), "rev-parse", "HEAD"],
                            capture_output=True, text=True)
    if commit.returncode == 0:
        (exe.parent / "_internal" / ".emily-build-commit").write_text(
            commit.stdout.strip(), encoding="utf-8")
    if not (exe.parent / "_internal" / "playwright-browsers").is_dir():
        raise RuntimeError("Chromium do Playwright não entrou no pacote")
    for obrigatorio in ("emilyimage.png", "web/index.html", "web/acesso.html",
                        "web/acesso.js", "web/acesso.css", "installer/emily.ico",
                        "acesso-privado.json", "certifi/cacert.pem", "EmilyUpdateHelper.exe"):
        if not (exe.parent / "_internal" / obrigatorio).is_file():
            raise RuntimeError(f"arquivo da interface/acesso não entrou no pacote: {obrigatorio}")
    if (exe.parent / "_internal" / ".env").exists():
        raise RuntimeError("o .env aberto nunca pode entrar no instalador")
    acesso_empacotado = (exe.parent / "_internal" / "acesso-privado.json").read_bytes()
    if senha_bytes := os.environ.get("EMILY_MASTER_PASSWORD", "").encode("utf-8"):
        if senha_bytes in acesso_empacotado:
            raise RuntimeError("a senha mestra apareceu no pacote")
    if (RAIZ / ".env").read_bytes() in acesso_empacotado:
        raise RuntimeError("as credenciais abertas apareceram no pacote")
    subprocess.run([str(exe)], cwd=RAIZ, env={**ambiente, "EMILY_PREFLIGHT": "1"},
                   timeout=180, check=True)
    validar_perfil_publico(exe, ambiente)
    subprocess.run([str(exe), "--browser-preflight"], cwd=RAIZ, env=ambiente,
                   timeout=90, check=True)
    subprocess.run([str(exe), "--gateway-preflight"], cwd=RAIZ,
                   env={**ambiente, "EMILY_BROWSER_PERMANENTE": "0",
                        "EMILY_HK_PERMANENTE": "0"}, timeout=60, check=True)
    subprocess.run([iscc, f"/DAppVersion={op.version}",
                    str(RAIZ / "installer" / "emily.iss")], cwd=RAIZ,
                   check=True)
    saida = RAIZ / "dist" / "installer" / f"Emily-Setup-{op.version}.exe"
    if not saida.is_file():
        raise RuntimeError("Inno Setup não gerou o instalador")
    print(f"Instalador: {saida}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
