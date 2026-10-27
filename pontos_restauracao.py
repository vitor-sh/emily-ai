"""
pontos_restauracao.py — fotografia do projeto antes de a Emily mexer nele.

Por que esse arquivo existe
───────────────────────────
O desfazer antigo (desfazer.py) guardava as 10 últimas ações na memória e
sumia quando a Emily reiniciava. Para uma refatoração grande, ou para a Emily
mexer no próprio código, isso não protege nada.

O Codex tira um "ghost commit" do repositório antes de cada turno que edita:
um commit fora de qualquer branch, feito com um índice temporário, que não
toca no stage nem no histórico do usuário. Aqui é o mesmo:

  - Repositório git: `git add -A` num índice TEMPORÁRIO → write-tree →
    commit-tree → guardado em refs/emily/pontos/<id>. O branch, o stage e os
    arquivos do Vitor não mudam. Respeita o .gitignore.
  - Fora de git: cópia dos arquivos antes de cada primeira alteração no
    turno, em ~/.local/share/emily/pontos/<id>/.

Um ponto por pasta por turno, criado sozinho antes da primeira edição
(editar_arquivo, aplicar_patch, terminal que não é só leitura). Restaurar
cria antes um ponto do estado atual, então restaurar também se desfaz.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PASTA = Path(os.getenv("EMILY_PONTOS_DIR", str(Path.home() / ".local/share/emily/pontos")))
REF = "refs/emily/pontos/"
_FORA_DO_PONTO = tuple(f":(exclude,glob)**/{d}/**" for d in (
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules", ".gradle",
    ".venv", "venv", ".tox", "dist", "build", ".next", "target"))
MANTER = 40                 # pontos guardados por repositório
_lock = threading.RLock()
_do_turno: Dict[Tuple[str, str], str] = {}   # (turno, raiz) -> id do ponto


def _log(msg: str) -> None:
    print(f"[PONTOS] {msg}")


def ativo() -> bool:
    return os.getenv("EMILY_PONTOS", "1").strip() != "0"


def _git(raiz: Path, *args, env=None, entrada: Optional[bytes] = None, timeout: float = 60):
    return subprocess.run(["git", "-C", str(raiz), *args], capture_output=True,
                          input=entrada, env=env, timeout=timeout)


def raiz_git(caminho) -> Optional[Path]:
    """Raiz do repositório git que contém o caminho (arquivo ou pasta), ou None."""
    p = Path(caminho).expanduser()
    pasta = p if p.is_dir() else p.parent
    while not pasta.exists() and pasta != pasta.parent:
        pasta = pasta.parent
    if not shutil.which("git"):
        return None
    try:
        r = _git(pasta, "rev-parse", "--show-toplevel", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return Path(r.stdout.decode().strip())


# ═════════════════════════════════════════════════════════════════
# GIT
# ═════════════════════════════════════════════════════════════════

def _arvore_atual(raiz: Path) -> str:
    """Tree do estado ATUAL da pasta (com não rastreados), sem tocar no índice real."""
    with tempfile.TemporaryDirectory(prefix="emily-ponto-") as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        tem_head = _git(raiz, "rev-parse", "--verify", "-q", "HEAD", env=env).returncode == 0
        if tem_head:
            _git(raiz, "read-tree", "HEAD", env=env)
        # Cache de build/teste não é trabalho de ninguém: fica fora do ponto e
        # do diff mesmo quando o projeto não tem .gitignore pra eles.
        r = _git(raiz, "add", "-A", "--", ".", *_FORA_DO_PONTO, env=env, timeout=120)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode(errors="replace")[:300])
        r = _git(raiz, "write-tree", env=env)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode(errors="replace")[:300])
        return r.stdout.decode().strip()


def _criar_git(raiz: Path, motivo: str) -> str:
    arvore = _arvore_atual(raiz)
    pai = _git(raiz, "rev-parse", "--verify", "-q", "HEAD")
    args = ["commit-tree", arvore, "-m", f"emily: ponto de restauração — {motivo}"[:300]]
    if pai.returncode == 0:
        args[2:2] = ["-p", pai.stdout.decode().strip()]
    env = {**os.environ, "GIT_AUTHOR_NAME": "Emily", "GIT_AUTHOR_EMAIL": "emily@local",
           "GIT_COMMITTER_NAME": "Emily", "GIT_COMMITTER_EMAIL": "emily@local"}
    r = _git(raiz, *args, env=env)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace")[:300])
    commit = r.stdout.decode().strip()
    ident = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    _git(raiz, "update-ref", REF + ident, commit)
    _podar_git(raiz)
    return ident


def _podar_git(raiz: Path) -> None:
    r = _git(raiz, "for-each-ref", "--sort=-refname", "--format=%(refname)", REF)
    refs = r.stdout.decode().split()
    for ref in refs[MANTER:]:
        _git(raiz, "update-ref", "-d", ref)


def _listar_git(raiz: Path) -> List[dict]:
    r = _git(raiz, "for-each-ref", "--sort=-refname",
             "--format=%(refname:lstrip=3)%09%(objectname)%09%(contents:subject)", REF)
    saida = []
    for linha in r.stdout.decode().splitlines():
        partes = linha.split("\t")
        if len(partes) == 3:
            saida.append({"id": partes[0], "commit": partes[1],
                          "motivo": partes[2].replace("emily: ponto de restauração — ", ""),
                          "raiz": str(raiz), "tipo": "git"})
    return saida


def _mudancas_git(raiz: Path, ident: str) -> List[Tuple[str, str]]:
    """[(status, caminho)] do ponto até agora. A=criado depois, D=apagado depois, M=mudou."""
    atual = _arvore_atual(raiz)
    r = _git(raiz, "diff", "--name-status", "--no-renames", REF + ident, atual)
    saida = []
    for linha in r.stdout.decode().splitlines():
        status, _, caminho = linha.partition("\t")
        if caminho:
            saida.append((status[:1], caminho))
    return saida


def _restaurar_git(raiz: Path, ident: str) -> List[str]:
    mexidos = []
    for status, caminho in _mudancas_git(raiz, ident):
        alvo = raiz / caminho
        if status == "A":
            # Criado depois do ponto: some. (Ignorados pelo .gitignore nunca
            # entram no ponto, então nunca são apagados aqui.)
            if alvo.is_file() or alvo.is_symlink():
                alvo.unlink()
        else:
            # --filters aplica o mesmo eol/smudge do checkout (core.autocrlf no
            # Windows); o blob cru voltaria com LF e o arquivo ficaria "modificado".
            r = _git(raiz, "cat-file", "--filters", f"{REF}{ident}:{caminho}")
            if r.returncode != 0:
                r = _git(raiz, "show", f"{REF}{ident}:{caminho}")
            if r.returncode != 0:
                continue
            alvo.parent.mkdir(parents=True, exist_ok=True)
            alvo.write_bytes(r.stdout)
            modo = _git(raiz, "ls-tree", REF + ident, "--", caminho).stdout.decode().split(" ")[0]
            if modo == "100755":
                alvo.chmod(alvo.stat().st_mode | 0o111)
        mexidos.append(f"{status} {caminho}")
    return mexidos


def diff(ident: str, raiz: Optional[str] = None, limite: int = 60000) -> str:
    """O que mudou desde o ponto, em formato diff (para revisar antes de concluir)."""
    p = _achar(ident, raiz)
    if p is None:
        return f"Não achei o ponto {ident}."
    if p["tipo"] != "git":
        return _diff_copia(p, limite)
    base = Path(p["raiz"])
    atual = _arvore_atual(base)
    stat = _git(base, "diff", "--stat", REF + ident, atual).stdout.decode()
    corpo = _git(base, "diff", REF + ident, atual).stdout.decode(errors="replace")
    import saida_ferramentas
    return ((stat or "(nenhuma mudança desde o ponto)") + "\n"
            + saida_ferramentas.truncar_meio(corpo, limite // 4))


# ═════════════════════════════════════════════════════════════════
# FORA DE GIT (cópia de arquivos)
# ═════════════════════════════════════════════════════════════════

def _manifesto(ident: str) -> Path:
    return PASTA / ident / "manifesto.json"


def _criar_copia(raiz: Path, motivo: str) -> str:
    ident = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    (PASTA / ident / "arquivos").mkdir(parents=True, exist_ok=True)
    _manifesto(ident).write_text(json.dumps({"raiz": str(raiz), "motivo": motivo,
                                             "criado": time.time(), "arquivos": {}}),
                                 encoding="utf-8")
    _podar_copias()
    return ident


def _guardar_arquivo(ident: str, caminho: Path) -> None:
    """Antes da primeira alteração do arquivo neste ponto: guarda como era (ou que não existia)."""
    with _lock:
        man = json.loads(_manifesto(ident).read_text(encoding="utf-8"))
        chave = str(caminho.resolve())
        if chave in man["arquivos"]:
            return
        if caminho.is_file():
            destino = PASTA / ident / "arquivos" / uuid.uuid4().hex
            shutil.copy2(caminho, destino)
            man["arquivos"][chave] = destino.name
        else:
            man["arquivos"][chave] = None   # não existia: restaurar apaga
        _manifesto(ident).write_text(json.dumps(man), encoding="utf-8")


def _restaurar_copia(ident: str) -> List[str]:
    man = json.loads(_manifesto(ident).read_text(encoding="utf-8"))
    mexidos = []
    for chave, guardado in man["arquivos"].items():
        alvo = Path(chave)
        if guardado is None:
            if alvo.is_file():
                alvo.unlink()
                mexidos.append(f"A {alvo}")
        else:
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(PASTA / ident / "arquivos" / guardado, alvo)
            mexidos.append(f"M {alvo}")
    return mexidos


def _diff_copia(p: dict, limite: int) -> str:
    import difflib
    man = json.loads(_manifesto(p["id"]).read_text(encoding="utf-8"))
    partes = []
    for chave, guardado in man["arquivos"].items():
        antes = ((PASTA / p["id"] / "arquivos" / guardado).read_text(encoding="utf-8", errors="replace")
                 if guardado else "")
        depois = Path(chave).read_text(encoding="utf-8", errors="replace") if Path(chave).is_file() else ""
        partes.extend(difflib.unified_diff(antes.splitlines(), depois.splitlines(),
                                           fromfile=chave, tofile=chave, lineterm=""))
    import saida_ferramentas
    return saida_ferramentas.truncar_meio("\n".join(partes) or "(nenhuma mudança desde o ponto)", limite // 4)


def _podar_copias() -> None:
    if not PASTA.is_dir():
        return
    antigos = sorted((d for d in PASTA.iterdir() if d.is_dir()), reverse=True)[MANTER * 3:]
    for d in antigos:
        shutil.rmtree(d, ignore_errors=True)


def _listar_copias() -> List[dict]:
    saida = []
    if not PASTA.is_dir():
        return saida
    for d in sorted((d for d in PASTA.iterdir() if d.is_dir()), reverse=True):
        try:
            man = json.loads((d / "manifesto.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        saida.append({"id": d.name, "motivo": man.get("motivo", ""), "raiz": man.get("raiz", ""),
                      "tipo": "copia", "arquivos": len(man.get("arquivos", {}))})
    return saida


# ═════════════════════════════════════════════════════════════════
# API
# ═════════════════════════════════════════════════════════════════

def garantir(caminho, turno: str = "", motivo: str = "") -> Optional[str]:
    """
    Garante um ponto antes de alterar `caminho` neste turno. Devolve o id.

    Chamado pelas ferramentas de edição ANTES de escrever. Um ponto por
    (turno, pasta): a refatoração inteira de um pedido volta de uma vez.
    """
    if not ativo():
        return None
    caminho = Path(caminho).expanduser()
    raiz = raiz_git(caminho)
    chave_raiz = str(raiz) if raiz else "copia"
    chave = (turno or "sem-turno", chave_raiz)
    with _lock:
        ident = _do_turno.get(chave)
        try:
            if ident is None:
                if raiz:
                    ident = _criar_git(raiz, motivo or f"antes de editar {caminho.name}")
                else:
                    ident = _criar_copia(caminho.parent, motivo or f"antes de editar {caminho.name}")
                _do_turno[chave] = ident
                if len(_do_turno) > 500:
                    _do_turno.clear()
                    _do_turno[chave] = ident
                _log(f"ponto {ident} em {raiz or caminho.parent}")
            if not raiz:
                _guardar_arquivo(ident, caminho)
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as e:
            # Sem ponto, a edição segue: a ferramenta avisa no resultado.
            _log(f"não consegui criar ponto para {caminho}: {e}")
            return None
    return ident


def criar(pasta, motivo: str = "pedido do Vitor") -> str:
    pasta = Path(pasta).expanduser()
    raiz = raiz_git(pasta)
    if raiz:
        return _criar_git(raiz, motivo)
    raise ValueError("Essa pasta não está num repositório git. Fora de git, o ponto é criado "
                     "sozinho antes de cada arquivo que eu editar.")


def listar(pasta=None) -> List[dict]:
    pontos = []
    raizes = set()
    if pasta:
        r = raiz_git(pasta)
        if r:
            raizes.add(r)
    for (turno, raiz) in list(_do_turno):
        if raiz != "copia":
            raizes.add(Path(raiz))
    for r in raizes:
        pontos.extend(_listar_git(r))
    pontos.extend(_listar_copias())
    return pontos


def _achar(ident: str, raiz=None) -> Optional[dict]:
    for p in listar(raiz):
        if p["id"] == ident:
            return p
    return None


def restaurar(ident: str, raiz=None) -> dict:
    """Volta a pasta ao ponto. Antes, guarda o estado atual (restaurar também se desfaz)."""
    p = _achar(ident, raiz)
    if p is None:
        raise ValueError(f"Não achei o ponto {ident}. Use listar para ver os pontos.")
    if p["tipo"] == "git":
        base = Path(p["raiz"])
        antes = _criar_git(base, f"antes de restaurar {ident}")
        mexidos = _restaurar_git(base, ident)
    else:
        antes = None
        mexidos = _restaurar_copia(ident)
    _log(f"restaurado {ident}: {len(mexidos)} arquivo(s)")
    return {"ponto": ident, "arquivos": mexidos, "ponto_do_estado_anterior": antes}
