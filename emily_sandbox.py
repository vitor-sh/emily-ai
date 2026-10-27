"""Caixa de areia da Emily: roda a própria Emily (ou qualquer programa) numa
tela virtual isolada, sem aparecer no monitor do Vitor e sem mexer nos dados dele.

Camadas, de fora pra dentro:

- bwrap: o disco inteiro entra SOMENTE LEITURA; HOME, /tmp e /run/user viram
  pastas vazias; PID e IPC separados (nada lá dentro enxerga ou mata processo
  daqui de fora). A única pasta gravável é a da própria caixa.
- dbus-run-session: barramento próprio, sem falar com o Plasma do Vitor.
- kwin_wayland --virtual: compositor que desenha num framebuffer na memória.
  Não abre janela nenhuma na tela real. O print (spectacle) é tirado dele.
- Agente de controle (este mesmo arquivo, modo _interno): sobe o programa,
  tira prints, roda comandos lá dentro e repassa JavaScript para a interface
  da Emily, tudo por HTTP em 127.0.0.1 com token.

A ideia é a mesma das sandboxes de agentes (OpenHands, SWE-agent e os
"computer use" com Xvfb): processo descartável, tela virtual, e um canal de
controle explícito em vez de mouse/teclado de verdade.
"""

from __future__ import annotations

import argparse
import hmac
import http.server
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

RAIZ = Path(os.getenv("EMILY_SANDBOX_DIR") or Path.home() / ".local" / "share" / "emily" / "sandbox")
LARGURA, ALTURA = 1280, 800
OCIOSO_S = int(os.getenv("EMILY_SANDBOX_OCIOSO_S", "1800"))
SOCKET_WL = "emily-sbx"
_NOME_OK = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
PASTAS_PESSOAIS = ("Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos")

# Da cópia do .env só vai o que faz os MODELOS funcionarem. Discord, GitHub,
# AWS, Firebase, ponte, Oracle e casa ficam de fora: a Emily da caixa não tem
# como falar em nome do Vitor nem mexer na casa dele.
_PREFIXOS_ENV = ("EMILY_PROVEDOR_", "EMILY_MODELO", "EMILY_ROTAS_", "EMILY_CLAUDE_",
                 "EMILY_LLM_", "FIREWORKS_", "GROQ_", "ZENMUX_", "BRAVE_API_KEY",
                 "SUSPECT_API_", "EMILY_IMAGE_", "EMILY_TOOL_CALLING", "EMILY_ORCAMENTO_")
_LINHA_VAR = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")

_IGNORAR_COPIA = shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", "node_modules",
                                        "dist", "build", ".sandbox_capturas", ".env*", "*.pyc")


class ErroSandbox(RuntimeError):
    pass


# ── Utilidades puras (testáveis sem subir nada) ────────────────────────

def filtrar_env(texto: str) -> str:
    """Mantém marcadores de provedor e variáveis de modelo, mais as chaves que
    elas referenciam (EMILY_PROVEDOR_X_CHAVE=NOME_DA_VAR)."""
    linhas = texto.splitlines()
    valores = {}
    for linha in linhas:
        m = _LINHA_VAR.match(linha)
        if m:
            valores[m.group(1)] = m.group(2).strip().strip("'\"")
    manter = {n for n in valores if n.startswith(_PREFIXOS_ENV)}
    for n in list(manter):
        if n.endswith("_CHAVE") and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", valores[n] or ""):
            manter.add(valores[n])
    saida = []
    for linha in linhas:
        if linha.lstrip().startswith(("# >>> provedor:", "# <<< provedor:")):
            saida.append(linha)
            continue
        m = _LINHA_VAR.match(linha)
        if m and m.group(1) in manter:
            saida.append(linha)
    return "\n".join(saida) + "\n"


def nome_valido(nome: str) -> str:
    nome = (nome or "padrao").strip().lower()
    if not _NOME_OK.match(nome):
        raise ErroSandbox("Nome de caixa inválido: use letras minúsculas, números, - ou _.")
    return nome


def argv_bwrap(pasta: Path, chdir: Path, interno: list[str]) -> list[str]:
    home = Path.home()
    uid = os.getuid()
    a = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--dev-bind-try", "/dev/dri", "/dev/dri",
         "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", str(home), "--tmpfs", f"/run/user/{uid}"]
    # Só leitura: pacotes Python do usuário, navegadores do Playwright e Node.
    for extra in (".local/lib", ".local/bin", ".cache/ms-playwright", ".nvm"):
        a += ["--ro-bind-try", str(home / extra), str(home / extra)]
    a += ["--bind", str(pasta), str(pasta),
          "--setenv", "HOME", str(pasta / "home"),
          "--setenv", "PYTHONUSERBASE", str(home / ".local"),
          "--setenv", "XDG_RUNTIME_DIR", f"/run/user/{uid}",
          "--unsetenv", "DISPLAY", "--unsetenv", "WAYLAND_DISPLAY",
          "--unsetenv", "DBUS_SESSION_BUS_ADDRESS", "--unsetenv", "XDG_SESSION_TYPE",
          "--unsetenv", "SESSION_MANAGER",
          "--unshare-pid", "--unshare-ipc", "--new-session",
          "--chdir", str(chdir), "--", "dbus-run-session", "--"] + interno
    return a


def disponivel() -> Optional[str]:
    """None se dá pra subir caixa aqui; senão o motivo."""
    if not sys.platform.startswith("linux"):
        return "a caixa de areia só existe no Linux"
    if os.getenv("EMILY_SANDBOX") == "1":
        return "já estou dentro de uma caixa de areia"
    for prog in ("bwrap", "dbus-run-session", "kwin_wayland", "spectacle"):
        if not shutil.which(prog):
            return f"falta o programa {prog}"
    return None


# ── Lado de fora: criar, controlar e encerrar ──────────────────────────

def _pasta(nome: str) -> Path:
    return RAIZ / nome_valido(nome)


def _estado(nome: str) -> dict:
    try:
        return json.loads((_pasta(nome) / "agente.json").read_text())
    except (OSError, ValueError):
        return {}


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except (OSError, TypeError):
        return False


def _chamar(nome: str, rota: str, dados: Optional[dict] = None, teto: float = 60.0) -> dict:
    est = _estado(nome)
    if not est.get("porta"):
        raise ErroSandbox("Essa caixa não está rodando. Use iniciar primeiro.")
    token = (_pasta(nome) / "token").read_text().strip()
    req = urllib.request.Request(f"http://127.0.0.1:{est['porta']}/{rota}",
                                 data=json.dumps(dados or {}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=teto) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read() or b"{}")
        except ValueError:
            return {"ok": False, "erro": f"HTTP {e.code}"}
    except OSError as e:
        raise ErroSandbox(f"A caixa não respondeu ({e}).")


def iniciar(nome: str = "padrao", fonte: Optional[str] = None, comando: Optional[list] = None,
            largura: int = LARGURA, altura: int = ALTURA, env_origem: Optional[str] = None,
            emily: Optional[bool] = None, espera: float = 40.0) -> dict:
    """Sobe uma caixa. Com fonte = pasta da Emily, roda main.py dela com dados
    zerados e só as chaves de modelo. Com comando, roda o que for pedido."""
    motivo = disponivel()
    if motivo:
        raise ErroSandbox(f"Não dá pra subir a caixa: {motivo}.")
    nome = nome_valido(nome)
    if status(nome).get("rodando"):
        return dict(status(nome), reaproveitada=True)
    pasta = _pasta(nome)
    if pasta.exists():
        shutil.rmtree(pasta)
    for sub in ("home", "dados", "capturas", "casa"):
        (pasta / sub).mkdir(parents=True, exist_ok=True)
    # Pastas pessoais padrão, como numa home de verdade: sem elas "área de
    # trabalho", "downloads" etc. não resolvem e a caixa não reflete o PC.
    for sub in PASTAS_PESSOAIS:
        (pasta / "home" / sub).mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(24)
    (pasta / "token").write_text(token)
    os.chmod(pasta / "token", 0o600)

    app_dir = pasta / "home"
    if fonte:
        origem = Path(fonte).expanduser().resolve()
        if not origem.is_dir():
            raise ErroSandbox(f"Pasta não encontrada: {origem}")
        app_dir = pasta / "app"
        shutil.copytree(origem, app_dir, ignore=_IGNORAR_COPIA, symlinks=True)
    if emily is None:
        emily = bool(fonte) and (app_dir / "main.py").is_file() and (app_dir / "interface_web.py").is_file()

    env = {"EMILY_SANDBOX": "1", "EMILY_SANDBOX_TOKEN": token,
           "EMILY_SANDBOX_CONTROLE": str(pasta / "controle_app.json")}
    if emily:
        env_real = Path(env_origem).expanduser() if env_origem else Path(fonte or "") / ".env"
        if not env_real.is_file():
            env_real = Path.home() / "My Projects" / "Projeto Emily" / "minha-ia" / ".env"
        if env_real.is_file():
            destino_env = app_dir / ".env"
            destino_env.write_text(filtrar_env(env_real.read_text(encoding="utf-8", errors="replace")))
            os.chmod(destino_env, 0o600)
            env["EMILY_CONFIG_FILE"] = str(destino_env)
        env.update({"EMILY_DATA_DIR": str(pasta / "dados"), "EMILY_MEMORIA_UNIFICADA": "0",
                    "EMILY_CASA_DIR": str(pasta / "casa"), "EMILY_INICIAR_OCULTA": "0",
                    "EMILY_UI": "web", "PYTHONDONTWRITEBYTECODE": "1"})
        comando = comando or [sys.executable if sys.executable.startswith("/usr") else "python3", "main.py"]
    if not comando:
        raise ErroSandbox("Diga o comando a rodar ou a pasta da Emily.")

    agente = pasta / "agente.py"
    shutil.copy2(Path(__file__).resolve(), agente)
    (pasta / "config.json").write_text(json.dumps(
        {"comando": list(comando), "env": env, "cwd": str(app_dir), "largura": int(largura),
         "altura": int(altura), "emily": bool(emily), "ocioso_s": OCIOSO_S}))
    interno = ["python3", str(agente), "_interno", "--pasta", str(pasta)]
    with open(pasta / "caixa.log", "ab") as log:
        proc = subprocess.Popen(argv_bwrap(pasta, app_dir, interno), stdout=log, stderr=log,
                                stdin=subprocess.DEVNULL, start_new_session=True)
    (pasta / "caixa.pid").write_text(str(proc.pid))
    limite = time.time() + espera
    while time.time() < limite:
        if proc.poll() is not None:
            raise ErroSandbox("A caixa fechou ao subir: " + _cauda(pasta / "caixa.log"))
        if _estado(nome).get("porta"):
            break
        time.sleep(0.3)
    else:
        parar(nome)
        raise ErroSandbox("A caixa não ficou pronta a tempo: " + _cauda(pasta / "caixa.log"))
    if emily:
        _esperar_app(nome, max(5.0, limite - time.time() + 60))
    return status(nome)


def _esperar_app(nome: str, teto: float) -> None:
    limite = time.time() + teto
    while time.time() < limite:
        st = status(nome)
        if st.get("app_pronto"):
            return
        if not st.get("app_rodando"):
            raise ErroSandbox("A Emily da caixa fechou ao abrir: " + st.get("log_app", ""))
        time.sleep(1)
    raise ErroSandbox("A interface da Emily na caixa não respondeu a tempo.")


def _cauda(arquivo: Path, n: int = 1500) -> str:
    try:
        return arquivo.read_text(errors="replace")[-n:]
    except OSError:
        return ""


def status(nome: str = "padrao") -> dict:
    nome = nome_valido(nome)
    pasta = _pasta(nome)
    try:
        pid = int((pasta / "caixa.pid").read_text())
    except (OSError, ValueError):
        pid = 0
    if not pid or not _vivo(pid) or not _estado(nome).get("porta"):
        return {"ok": True, "nome": nome, "rodando": False, "pasta": str(pasta),
                "log_app": _cauda(pasta / "app.log", 800)}
    try:
        r = _chamar(nome, "status", teto=10)
    except ErroSandbox as e:
        return {"ok": False, "nome": nome, "rodando": False, "erro": str(e)}
    return dict(r, nome=nome, rodando=True, pasta=str(pasta))


def js(nome: str, script: str, teto: float = 30.0):
    r = _chamar(nome, "js", {"script": script}, teto=teto + 5)
    if not r.get("ok"):
        raise ErroSandbox(r.get("erro") or "o JavaScript falhou")
    return r.get("valor")


_JS_LER = r"""JSON.stringify((() => {
  const msgs = [...document.querySelectorAll('#fluxo-in article.msg')].map(a => ({
    autor: a.classList.contains('de-emily') ? 'emily' : 'voce',
    escrevendo: a.classList.contains('escrevendo'),
    texto: (a.querySelector('.msg-corpo')?.innerText || '').trim()}));
  const prog = [...document.querySelectorAll('#fluxo-in .progresso')].map(p => (p.innerText || '').trim()).slice(-6);
  const E = (typeof ESTADO !== 'undefined') ? ESTADO : {};
  return {tela: E.tela || '', ocupada: !!E.ocupada || !!E.turnoCid,
          trabalhando: document.querySelectorAll('#fluxo-in .progresso.trabalhando').length,
          digitando: !!document.getElementById('digitando'),
          mensagens: msgs, progresso: prog};
})())"""


def ler(nome: str = "padrao") -> dict:
    valor = js(nome, _JS_LER)
    return json.loads(valor) if isinstance(valor, str) else (valor or {})


def enviar(nome: str, texto: str) -> dict:
    script = ("JSON.stringify((() => { const t = document.querySelector('#entrada');"
              " if (!t || typeof enviar !== 'function') return {ok:false, erro:'interface sem campo de mensagem'};"
              f" t.value = {json.dumps(texto)}; t.dispatchEvent(new Event('input', {{bubbles:true}}));"
              " enviar(); return {ok:true}; })())")
    valor = js(nome, script)
    r = json.loads(valor) if isinstance(valor, str) else (valor or {})
    if not r.get("ok"):
        raise ErroSandbox(r.get("erro") or "não consegui enviar")
    return r


def resposta_concluida(estado: dict, antes: int) -> bool:
    """O turno acabou: há mensagem nova dela e a interface não está mais
    ocupada (preâmbulo antes das ferramentas não conta como resposta)."""
    dela = [m for m in estado.get("mensagens", []) if m.get("autor") == "emily"]
    return (len(dela) > antes and not estado.get("digitando") and not estado.get("ocupada")
            and not estado.get("trabalhando") and not dela[-1].get("escrevendo"))


def aguardar_resposta(nome: str = "padrao", teto: float = 180.0, antes: Optional[int] = None) -> dict:
    """Espera a Emily da caixa terminar de responder: surge mensagem nova dela,
    sem indicador de espera e com o texto parado por alguns segundos."""
    inicio = time.time()
    if antes is None:
        antes = sum(1 for m in ler(nome).get("mensagens", []) if m["autor"] == "emily")
    ultimo, desde = None, time.time()
    while time.time() - inicio < teto:
        estado = ler(nome)
        dela = [m for m in estado.get("mensagens", []) if m["autor"] == "emily"]
        assinatura = (len(dela), dela[-1]["texto"] if dela else "", estado.get("digitando"),
                      estado.get("ocupada"), estado.get("trabalhando"))
        if assinatura != ultimo:
            ultimo, desde = assinatura, time.time()
        pronta = resposta_concluida(estado, antes)
        if pronta and time.time() - desde >= 4:
            return dict(estado, ok=True, respondeu=True, segundos=round(time.time() - inicio, 1),
                        resposta=dela[-1]["texto"])
        time.sleep(1)
    return dict(ler(nome), ok=False, respondeu=False, erro="a Emily da caixa não terminou de responder a tempo")


def conversar(nome: str, texto: str, teto: float = 180.0) -> dict:
    antes = sum(1 for m in ler(nome).get("mensagens", []) if m["autor"] == "emily")
    enviar(nome, texto)
    return aguardar_resposta(nome, teto, antes)


def capturar(nome: str = "padrao", destino: Optional[str] = None) -> dict:
    r = _chamar(nome, "capturar", teto=30)
    if not r.get("ok"):
        raise ErroSandbox(r.get("erro") or "o print falhou")
    arquivo = Path(r["arquivo"])
    if destino:
        Path(destino).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(arquivo, destino)
        arquivo = Path(destino)
    return {"ok": True, "arquivo": str(arquivo), "largura": r.get("largura"), "altura": r.get("altura")}


def executar(nome: str, comando: str, teto: float = 60.0, fundo: bool = False) -> dict:
    """Roda um comando DENTRO da caixa (mesma tela virtual e mesmo disco só leitura)."""
    return _chamar(nome, "executar", {"comando": comando, "teto": teto, "fundo": fundo}, teto=teto + 10)


def logs(nome: str = "padrao", n: int = 4000) -> dict:
    pasta = _pasta(nome)
    return {"ok": True, "app": _cauda(pasta / "app.log", n), "caixa": _cauda(pasta / "caixa.log", 1500)}


def parar(nome: str = "padrao", limpar: bool = True) -> dict:
    nome = nome_valido(nome)
    pasta = _pasta(nome)
    try:
        _chamar(nome, "parar", teto=10)
    except ErroSandbox:
        pass
    try:
        pid = int((pasta / "caixa.pid").read_text())
    except (OSError, ValueError):
        pid = 0
    limite = time.time() + 10
    while pid and _vivo(pid) and time.time() < limite:
        time.sleep(0.3)
    if pid and _vivo(pid):
        # Só o grupo que ESTA caixa criou (start_new_session): nunca outro processo.
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    for f in ("agente.json", "caixa.pid"):
        (pasta / f).unlink(missing_ok=True)
    if limpar:
        # A cópia do código e o .env filtrado saem; ficam logs e prints.
        shutil.rmtree(pasta / "app", ignore_errors=True)
        shutil.rmtree(pasta / "home", ignore_errors=True)
    return {"ok": True, "nome": nome, "parada": True, "pasta": str(pasta)}


# ── Lado de dentro: agente que roda na caixa ───────────────────────────

class _Agente:
    def __init__(self, pasta: Path):
        self.pasta = pasta
        self.cfg = json.loads((pasta / "config.json").read_text())
        self.token = (pasta / "token").read_text().strip()
        self.kwin: Optional[subprocess.Popen] = None
        self.xwayland: Optional[subprocess.Popen] = None
        self.app: Optional[subprocess.Popen] = None
        self.extras: list[subprocess.Popen] = []
        self.ultimo_uso = time.time()
        self.parando = threading.Event()
        self.env = dict(os.environ)

    def subir_tela(self) -> None:
        log = open(self.pasta / "kwin.log", "ab")
        self.kwin = subprocess.Popen(
            ["kwin_wayland", "--virtual", "--width", str(self.cfg["largura"]), "--height", str(self.cfg["altura"]),
             "--socket", SOCKET_WL, "--no-lockscreen", "--no-global-shortcuts"],
            stdout=log, stderr=log, stdin=subprocess.DEVNULL)
        sock = Path(os.environ["XDG_RUNTIME_DIR"]) / SOCKET_WL
        for _ in range(100):
            if sock.exists():
                break
            time.sleep(0.1)
        else:
            raise ErroSandbox("o compositor virtual não subiu")
        self.env.update({"WAYLAND_DISPLAY": SOCKET_WL, "GDK_BACKEND": "wayland",
                         "QT_QPA_PLATFORM": "wayland", "XDG_SESSION_TYPE": "wayland"})
        self._subir_x()

    def _subir_x(self) -> None:
        """Xwayland próprio, com chave própria. O --xwayland do kwin gera uma
        chave que não chega aos filhos, e sem X o pystray/pynput derrubam a
        Emily. O socket abstrato do X real continua alcançável (rede não é
        separada), mas sem a chave dele a conexão é recusada."""
        Path("/tmp/.X11-unix").mkdir(mode=0o1777, exist_ok=True)
        try:
            ocupados = Path("/proc/net/unix").read_text()
        except OSError:
            ocupados = ""
        n = 90
        while f"/tmp/.X11-unix/X{n}\n" in ocupados or Path(f"/tmp/.X11-unix/X{n}").exists():
            n += 1
        xauth = Path(os.environ["XDG_RUNTIME_DIR"]) / "xauth-sbx"
        xauth.touch(mode=0o600)
        cookie = secrets.token_hex(16)
        subprocess.run(["xauth", "-f", str(xauth), "add", f":{n}", ".", cookie], check=True,
                       capture_output=True, timeout=10)
        log = open(self.pasta / "xwayland.log", "ab")
        self.xwayland = subprocess.Popen(["Xwayland", f":{n}", "-rootless", "-noreset", "-auth", str(xauth)],
                                         env=self.env, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
        for _ in range(100):
            if Path(f"/tmp/.X11-unix/X{n}").exists():
                break
            time.sleep(0.1)
        else:
            raise ErroSandbox("o X virtual não subiu")
        self.env.update({"DISPLAY": f":{n}", "XAUTHORITY": str(xauth)})

    def _detectar_x(self) -> None:
        """Compatibilidade: o DISPLAY já é fixado por _subir_x."""

    def subir_app(self) -> None:
        env = dict(self.env, **self.cfg["env"])
        log = open(self.pasta / "app.log", "ab")
        self.app = subprocess.Popen(self.cfg["comando"], cwd=self.cfg["cwd"], env=env, stdout=log,
                                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)

    def porta_app(self) -> int:
        try:
            return int(json.loads((self.pasta / "controle_app.json").read_text())["porta"])
        except (OSError, ValueError, KeyError):
            return 0

    def js(self, script: str, teto: float = 30.0) -> dict:
        porta = self.porta_app()
        if not porta:
            return {"ok": False, "erro": "a interface da caixa ainda não abriu o canal de controle"}
        req = urllib.request.Request(f"http://127.0.0.1:{porta}/js", data=json.dumps({"script": script}).encode(),
                                     method="POST", headers={"X-Token": self.token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=teto) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return {"ok": False, "erro": f"HTTP {e.code}: {e.read()[:300].decode(errors='replace')}"}
        except OSError as e:
            return {"ok": False, "erro": f"interface não respondeu: {e}"}

    def capturar(self) -> dict:
        nome = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}.png"
        destino = self.pasta / "capturas" / nome
        r = subprocess.run(["spectacle", "-b", "-n", "-f", "-o", str(destino)], env=self.env,
                           capture_output=True, text=True, timeout=25)
        if not destino.is_file():
            return {"ok": False, "erro": "spectacle não gerou o print: " + (r.stderr or r.stdout)[-400:]}
        return {"ok": True, "arquivo": str(destino), "largura": self.cfg["largura"], "altura": self.cfg["altura"]}

    def executar(self, comando: str, teto: float, fundo: bool) -> dict:
        self._detectar_x()
        if fundo:
            log = open(self.pasta / "extras.log", "ab")
            p = subprocess.Popen(["bash", "-lc", comando], cwd=self.cfg["cwd"], env=self.env, stdout=log,
                                 stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
            self.extras.append(p)
            return {"ok": True, "fundo": True, "pid_interno": p.pid}
        try:
            r = subprocess.run(["bash", "-lc", comando], cwd=self.cfg["cwd"], env=self.env, capture_output=True,
                               text=True, timeout=max(1.0, min(float(teto), 600.0)))
        except subprocess.TimeoutExpired as e:
            return {"ok": False, "erro": "tempo esgotado", "saida": (e.stdout or "")[-4000:] if isinstance(e.stdout, str) else ""}
        return {"ok": r.returncode == 0, "codigo_saida": r.returncode, "saida": r.stdout[-6000:], "erro_saida": r.stderr[-3000:]}

    def status(self) -> dict:
        app_rodando = bool(self.app and self.app.poll() is None)
        pronto = False
        if self.cfg.get("emily") and app_rodando and self.porta_app():
            pronto = bool(self.js("!!window.Emily && !!document.querySelector('#entrada')", 5).get("valor"))
        return {"ok": True, "app_rodando": app_rodando, "app_pronto": pronto if self.cfg.get("emily") else app_rodando,
                "codigo_saida_app": None if app_rodando or not self.app else self.app.returncode,
                "emily": bool(self.cfg.get("emily")), "display_x": self.env.get("DISPLAY", ""),
                "log_app": _cauda(self.pasta / "app.log", 600)}

    def encerrar(self) -> None:
        self.parando.set()
        for p in [self.app, *self.extras]:
            if p and p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except OSError:
                    pass
        limite = time.time() + 6
        for p in [self.app, *self.extras]:
            while p and p.poll() is None and time.time() < limite:
                time.sleep(0.2)
            if p and p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
        for p in (self.xwayland, self.kwin):
            if p and p.poll() is None:
                p.terminate()
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()

    def servir(self) -> None:
        agente = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _responder(self, codigo: int, dados: dict) -> None:
                corpo = json.dumps(dados, ensure_ascii=False).encode()
                self.send_response(codigo)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)

            def do_POST(self):
                if not hmac.compare_digest(self.headers.get("X-Token", ""), agente.token):
                    return self._responder(403, {"ok": False, "erro": "token inválido"})
                agente.ultimo_uso = time.time()
                try:
                    dados = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                    rota = self.path.strip("/")
                    if rota == "status":
                        return self._responder(200, agente.status())
                    if rota == "js":
                        return self._responder(200, agente.js(str(dados.get("script", ""))))
                    if rota == "capturar":
                        return self._responder(200, agente.capturar())
                    if rota == "executar":
                        return self._responder(200, agente.executar(str(dados.get("comando", "")),
                                                                    float(dados.get("teto", 60)), bool(dados.get("fundo"))))
                    if rota == "parar":
                        threading.Timer(0.2, agente.parando.set).start()
                        return self._responder(200, {"ok": True})
                    return self._responder(404, {"ok": False, "erro": "rota desconhecida"})
                except Exception as e:  # noqa: BLE001 - o agente nunca cai por um pedido ruim
                    return self._responder(500, {"ok": False, "erro": f"{type(e).__name__}: {e}"})

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        tmp = self.pasta / "agente.json.tmp"
        tmp.write_text(json.dumps({"porta": srv.server_address[1], "pid_interno": os.getpid()}))
        tmp.replace(self.pasta / "agente.json")
        while not self.parando.wait(2):
            if time.time() - self.ultimo_uso > self.cfg.get("ocioso_s", OCIOSO_S):
                print("[SANDBOX] ociosa demais, encerrando sozinha", flush=True)
                break
            if self.kwin and self.kwin.poll() is not None:
                print("[SANDBOX] o compositor virtual caiu", flush=True)
                break
        srv.shutdown()
        self.encerrar()


def _rodar_interno(pasta: Path) -> int:
    agente = _Agente(pasta)
    signal.signal(signal.SIGTERM, lambda *_: agente.parando.set())
    try:
        agente.subir_tela()
        agente.subir_app()
        agente.servir()
    except Exception as e:  # noqa: BLE001
        print(f"[SANDBOX] falhou: {type(e).__name__}: {e}", flush=True)
        agente.encerrar()
        return 1
    return 0


def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(description="Caixa de areia da Emily (tela virtual isolada).")
    sub = p.add_subparsers(dest="acao", required=True)
    s = sub.add_parser("_interno"); s.add_argument("--pasta", required=True)
    s = sub.add_parser("iniciar"); s.add_argument("--nome", default="padrao"); s.add_argument("--fonte")
    s.add_argument("--comando"); s.add_argument("--largura", type=int, default=LARGURA)
    s.add_argument("--altura", type=int, default=ALTURA)
    for acao in ("status", "ler", "capturar", "logs", "parar"):
        s = sub.add_parser(acao); s.add_argument("--nome", default="padrao")
        if acao == "capturar":
            s.add_argument("--destino")
    s = sub.add_parser("conversar"); s.add_argument("--nome", default="padrao"); s.add_argument("texto")
    s.add_argument("--teto", type=float, default=180)
    s = sub.add_parser("executar"); s.add_argument("--nome", default="padrao"); s.add_argument("comando")
    s.add_argument("--teto", type=float, default=60)
    s = sub.add_parser("js"); s.add_argument("--nome", default="padrao"); s.add_argument("script")
    a = p.parse_args(argv)
    if a.acao == "_interno":
        return _rodar_interno(Path(a.pasta))
    try:
        if a.acao == "iniciar":
            import shlex
            r = iniciar(a.nome, a.fonte, shlex.split(a.comando) if a.comando else None, a.largura, a.altura)
        elif a.acao == "conversar":
            r = conversar(a.nome, a.texto, a.teto)
        elif a.acao == "executar":
            r = executar(a.nome, a.comando, a.teto)
        elif a.acao == "js":
            r = {"ok": True, "valor": js(a.nome, a.script)}
        elif a.acao == "capturar":
            r = capturar(a.nome, a.destino)
        else:
            r = {"status": status, "ler": ler, "logs": logs, "parar": parar}[a.acao](a.nome)
    except ErroSandbox as e:
        r = {"ok": False, "erro": str(e)}
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
