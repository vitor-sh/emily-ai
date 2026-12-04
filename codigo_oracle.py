"""Código da Emily na Oracle: cópia em git editável com o PC desligado.

Na Oracle, PASTA é um clone de repo.git e cada aplicação vira um commit.
No PC, um espelho do repo.git guarda a última base sincronizada. Arquivo que
mudou só de um lado é copiado; mudou dos dois lados é conflito, e então nada
é gravado até alguém resolver.
"""
from __future__ import annotations
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import time

from trava_arquivo import travar_arquivo

PASTA = Path(os.getenv('EMILY_CODIGO_ORACLE', str(Path.home()/'emily-src/work')))
ESPELHO = Path(os.getenv('EMILY_CODIGO_ESPELHO', str(Path.home()/'.local/share/emily/codigo-oracle-espelho')))
REMOTO = os.getenv('EMILY_CODIGO_REMOTO', 'ubuntu@163.176.97.174:emily-src/repo.git')
ESTADO = Path(os.getenv('EMILY_CODIGO_ESTADO', str(Path.home()/'.local/share/emily/codigo-oracle-sincronia.json')))
BASE_REF = 'refs/sincronia/base'
# A sincronia leva também o instalador e os arquivos protegidos, pra Oracle ter
# o código completo. A edição pelo chat continua barrada por programacao.safe.
EXTRA_PASTAS = ('installer',)
EXTRA_EXT = {'.iss', '.ico', '.png', '.bmp', '.txt', '.md'}
# Sem IPQoS=none a conexão com a Oracle dá timeout nesta rede.
SSH = ('ssh -F /dev/null -4 -o IPQoS=none -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 '
       # as_posix: no Windows o git passa isso por um shell que come a barra invertida.
       '-o ServerAliveInterval=10 -i "' + (Path.home()/'.ssh/emily-oracle-ed25519').as_posix() + '"')
AUTOR = ['-c', 'user.name=Emily', '-c', 'user.email=emily@oracle.local']

def _git(pasta, *args, check=True):
    env = dict(os.environ, GIT_SSH_COMMAND=SSH, GIT_TERMINAL_PROMPT='0', LC_ALL='C')
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    r = subprocess.run(['git', '-C', str(pasta), *args], capture_output=True,
                       timeout=300, env=env, creationflags=flags)
    if check and r.returncode:
        raise RuntimeError('git ' + next(a for a in args if not a.startswith('-') and '=' not in a) + ': '
                           + r.stderr.decode(errors='replace').strip()[-400:])
    return r

def _texto(pasta, *args): return _git(pasta, *args).stdout.decode().strip()

def _extra_valido(nome):
    import programacao
    if not isinstance(nome, str) or not nome or '\\' in nome or len(nome) > 500: return False
    rel = Path(nome)
    if rel.is_absolute() or any(p.startswith('.') or p in ('..',) for p in rel.parts): return False
    if len(rel.parts) == 1: return rel.name in programacao.PROTECTED
    return rel.parts[0] in EXTRA_PASTAS and rel.suffix.lower() in EXTRA_EXT

def _caminho(root, nome):
    """Destino de um arquivo sincronizado: o filtro normal ou os extras."""
    import programacao
    try: return programacao.safe(root, nome)
    except ValueError:
        if not _extra_valido(nome): raise
    root = Path(root).resolve()
    dest = root/nome
    if not dest.resolve().is_relative_to(root) or any(p.is_symlink() for p in [dest, *dest.parents] if p != root.parent):
        raise ValueError('Links externos não podem ser sincronizados.')
    return dest

def _lista(root):
    """Arquivos que a sincronia leva: os editáveis, o instalador e os protegidos."""
    import programacao
    root = Path(root)
    nomes = list(programacao.files(root))
    for nome in sorted(programacao.PROTECTED):
        if (root/nome).is_file() and not (root/nome).is_symlink(): nomes.append(nome)
    for pasta in EXTRA_PASTAS:
        base = root/pasta
        if not base.is_dir() or base.is_symlink(): continue
        for p in sorted(base.rglob('*')):
            nome = p.relative_to(root).as_posix()
            if p.is_file() and not p.is_symlink() and _extra_valido(nome) and p.stat().st_size <= 8*1024*1024:
                nomes.append(nome)
    return list(dict.fromkeys(nomes))

@contextmanager
def _trava(pasta):
    with travar_arquivo(Path(pasta)/'.git'/'emily-sincronia.lock'):
        yield

# ── Oracle ──────────────────────────────────────────────────────────
def atualizar():
    """Traz o que o PC enviou antes de começar ou aplicar uma sessão."""
    with _trava(PASTA):
        _git(PASTA, 'pull', '-q', '--ff-only', 'origin', 'main')

def registrar(mensagem):
    """Grava o estado aplicado num commit e envia ao repo.git. Devolve o commit."""
    import programacao
    with _trava(PASTA):
        _git(PASTA, 'add', '-u')
        novos = _lista(PASTA)
        for i in range(0, len(novos), 200): _git(PASTA, 'add', '--', *novos[i:i+200])
        if _git(PASTA, 'diff', '--cached', '--quiet', check=False).returncode:
            _git(PASTA, *AUTOR, 'commit', '-q', '-m', mensagem)
        for _ in range(3):
            if _git(PASTA, 'push', '-q', 'origin', 'HEAD:main', check=False).returncode == 0: break
            _git(PASTA, *AUTOR, 'pull', '-q', '--rebase', 'origin', 'main')
        else:
            raise RuntimeError('o repositório recusou o envio três vezes')
        return _texto(PASTA, 'rev-parse', '--short=12', 'HEAD')

# ── PC ──────────────────────────────────────────────────────────────
def _blob(commit, nome):
    r = _git(ESPELHO, 'cat-file', 'blob', f'{commit}:{nome}', check=False)
    return r.stdout if r.returncode == 0 else None

def _executavel(commit, nome):
    return _texto(ESPELHO, 'ls-tree', commit, '--', nome).startswith('100755')

def _gravar(dest, dados, executavel):
    dest.parent.mkdir(parents=True, exist_ok=True)
    modo = dest.stat().st_mode & 0o777 if dest.exists() else (0o755 if executavel else 0o644)
    tmp = dest.with_name(dest.name + '.sincronia.tmp')
    tmp.write_bytes(dados); os.chmod(tmp, modo); os.replace(tmp, dest)

def _versao(dados):
    try: return int(dados.decode().strip())
    except (AttributeError, ValueError): return None

def _salvar_estado(**dados):
    ESTADO.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = ESTADO.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(dados, quando=time.time()), ensure_ascii=False, indent=2))
    os.replace(tmp, ESTADO)

def sincronizar(root):
    """Junta o que mudou na Oracle com a pasta do projeto e envia o estado do PC."""
    import programacao
    root = Path(root).resolve()
    if not (root/'main.py').is_file():
        # Pasta vazia ou errada apagaria tudo na Oracle no envio.
        return dict(ok=False, recebidos=[], mensagem='Pasta do projeto sem main.py; nada sincronizado.')
    if not (ESPELHO/'.git').is_dir():
        ESPELHO.parent.mkdir(parents=True, exist_ok=True)
        _git(ESPELHO.parent, 'clone', '-q', REMOTO, str(ESPELHO))
        _git(ESPELHO, 'update-ref', BASE_REF, 'origin/main')
    with _trava(ESPELHO):
        _git(ESPELHO, 'fetch', '-q', 'origin')
        base = _texto(ESPELHO, 'rev-parse', BASE_REF)
        topo = _texto(ESPELHO, 'rev-parse', 'origin/main')
        recebidos, conflitos, escritas = [], [], []
        if base != topo:
            saida = _git(ESPELHO, 'diff', '--no-renames', '--name-only', '-z', base, topo).stdout.decode()
            for nome in filter(None, saida.split('\0')):
                try: dest = _caminho(root, nome)
                except ValueError: conflitos.append(nome); continue
                novo, antigo = _blob(topo, nome), _blob(base, nome)
                atual = dest.read_bytes() if dest.is_file() else None
                if atual == novo: continue
                if atual == antigo: escritas.append((dest, novo, nome))
                elif nome.endswith('version.properties') and None not in (_versao(novo), _versao(atual)):
                    # Os dois lados publicaram APK: vale a maior versão.
                    escritas.append((dest, f'{max(_versao(novo), _versao(atual))}\n'.encode(), nome))
                else: conflitos.append(nome)
            if conflitos:
                _salvar_estado(ok=False, conflitos=conflitos, base=base, oracle=topo)
                return dict(ok=False, conflitos=conflitos,
                            mensagem='Mudaram dos dois lados; nada foi gravado no PC nem enviado à Oracle.')
            for dest, dados, nome in escritas:
                if dados is None: dest.unlink(missing_ok=True)
                else: _gravar(dest, dados, _executavel(topo, nome))
                recebidos.append(nome)
        # Espelha o estado do PC por cima do que a Oracle tem.
        _git(ESPELHO, 'checkout', '-q', '-f', '--detach', topo)
        lista = set(_lista(root))
        rastreados = set(filter(None, _git(ESPELHO, 'ls-files', '-z').stdout.decode().split('\0')))
        for nome in rastreados - lista: (ESPELHO/nome).unlink(missing_ok=True)
        for nome in lista:
            origem, alvo = root/nome, ESPELHO/nome
            dados = origem.read_bytes()
            if not alvo.is_file() or alvo.read_bytes() != dados:
                alvo.parent.mkdir(parents=True, exist_ok=True); alvo.write_bytes(dados)
            os.chmod(alvo, origem.stat().st_mode & 0o777)
        _git(ESPELHO, 'add', '-A')
        enviado = False
        if _git(ESPELHO, 'diff', '--cached', '--quiet', check=False).returncode:
            _git(ESPELHO, *AUTOR, 'commit', '-q', '-m', 'PC: sincronização')
            if _git(ESPELHO, 'push', '-q', 'origin', 'HEAD:main', check=False).returncode:
                # A Oracle registrou algo no meio: a próxima rodada junta de novo.
                _salvar_estado(ok=False, recebidos=recebidos, mensagem='Oracle mudou durante o envio.')
                return dict(ok=False, recebidos=recebidos, mensagem='A Oracle mudou durante o envio; repito na próxima rodada.')
            enviado = True
        _git(ESPELHO, 'update-ref', BASE_REF, 'HEAD')
        _salvar_estado(ok=True, recebidos=recebidos, enviado=enviado, base=_texto(ESPELHO, 'rev-parse', 'HEAD'))
        return dict(ok=True, recebidos=recebidos, enviado=enviado)

def preparar_fonte(fonte):
    """Primeira vez num PC sem código (Windows): baixa a cópia completa da Oracle."""
    fonte = Path(fonte)
    if (fonte/'main.py').is_file(): return False
    if not (ESPELHO/'.git').is_dir():
        ESPELHO.parent.mkdir(parents=True, exist_ok=True)
        _git(ESPELHO.parent, 'clone', '-q', REMOTO, str(ESPELHO))
    with _trava(ESPELHO):
        _git(ESPELHO, 'fetch', '-q', 'origin')
        _git(ESPELHO, 'reset', '-q', '--hard', 'origin/main')
        _git(ESPELHO, 'update-ref', BASE_REF, 'origin/main')
        nomes = filter(None, _git(ESPELHO, 'ls-files', '-z').stdout.decode().split('\0'))
        for nome in nomes:
            dest = _caminho(fonte, nome)
            # Lê do git, não da pasta: o Git do Windows pode ter trocado o fim de linha no checkout.
            _gravar(dest, _blob('HEAD', nome), _executavel('HEAD', nome))
    return True

if __name__ == '__main__':
    print(json.dumps(sincronizar(Path(__file__).resolve().parent), ensure_ascii=False))
