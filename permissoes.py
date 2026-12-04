"""
permissoes.py — quando a Emily age sozinha, quando pergunta e onde ela pode escrever.

Por que esse arquivo existe
───────────────────────────
Antes, toda ação que não era só leitura (abrir app, ligar a luz, criar pasta)
pagava uma chamada extra de LLM (politica_agente.autorizador) com a conversa
inteira, só pra decidir se podia rodar. E o terminal não tinha sandbox: a única
proteção era uma lista de regex.

O desenho aqui é o do Codex CLI:

  - Modos de aprovação (protocol.rs::AskForApproval) viram três modos:
        sempre_perguntar  ≈ untrusted     pergunta antes de qualquer mudança
        padrao            ≈ on-request    + sandbox workspace-write
        irrestrito        ≈ never         + danger-full-access
  - Decisão por comando (core/src/exec_policy.rs): o comando é dividido em
    `&&`, `||`, `;` e `|`; cada pedaço passa pelas regras (permitir, perguntar,
    proibido) e por uma lista de comandos sabidamente seguros
    (shell-command/src/command_safety).
  - Regras com exemplos que são testes (execpolicy: match / not_match).
  - "Sempre permitir" grava uma regra de prefixo, como o
    append_amendment_and_update do Codex. Não vale para comandos destrutivos
    nem para interpretadores (o Codex recusa ["python3"] pelo mesmo motivo).
  - Sandbox Linux com bwrap (linux-sandbox/src/bwrap.rs): tudo somente leitura,
    só as pastas liberadas graváveis. Rede liberada, a pedido do Vitor.
  - Falhou por permissão dentro da sandbox (sandboxing/src/denial.rs)? Pergunta
    se pode rodar fora dela.

O que fica de fora: BLOQUEADO (formatar, boot, registro...) continua bloqueado
em qualquer modo, e a tomada do PC tem uma chave própria (casa_inteligente).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
import contextlib
import contextvars
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

MODOS = ("sempre_perguntar", "padrao", "irrestrito")
MODO_PADRAO = "padrao"

PERMITIR = "permitir"
PERGUNTAR = "perguntar"
PROIBIDO = "proibido"
_ORDEM = {PERMITIR: 0, PERGUNTAR: 1, PROIBIDO: 2}

_E_LINUX = os.name == "posix"
_lock = threading.Lock()


def _log(msg: str) -> None:
    print(f"[PERMISSOES] {msg}")


# ═════════════════════════════════════════════════════════════════
# PREFERÊNCIAS
# ═════════════════════════════════════════════════════════════════

def _pref(chave: str, padrao):
    try:
        import preferencias
        return preferencias.obter(chave, padrao)
    except Exception:  # noqa: BLE001 - sem preferências, vale o padrão seguro
        return padrao


def modo() -> str:
    valor = str(_pref("permissoes_modo", MODO_PADRAO) or MODO_PADRAO)
    return valor if valor in MODOS else MODO_PADRAO


def definir_modo(valor: str) -> bool:
    if valor not in MODOS:
        return False
    import preferencias
    return bool(preferencias.definir(permissoes_modo=valor))


def tomada_pc_pergunta() -> bool:
    """Cortar a energia do PC sempre pede confirmação? Padrão: sim."""
    return bool(_pref("tomada_pc_perguntar", True))


# ═════════════════════════════════════════════════════════════════
# PASTAS LIBERADAS (graváveis dentro da sandbox)
# ═════════════════════════════════════════════════════════════════

def _pasta_downloads() -> Optional[Path]:
    if _E_LINUX and shutil.which("xdg-user-dir"):
        try:
            saida = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True,
                                   text=True, timeout=3).stdout.strip()
            if saida and Path(saida) != Path.home():
                return Path(saida)
        except (OSError, subprocess.SubprocessError):
            pass
    candidata = Path.home() / "Downloads"
    return candidata if candidata.is_dir() else None


def pastas_padrao() -> List[Path]:
    """As pastas que o Vitor liberou em 15/10/2026: Emily, Downloads e temporárias."""
    projeto = Path(__file__).resolve().parent
    pastas = [projeto]
    # "Projeto Emily" guarda o PC, o Android e as referências: tudo é da Emily.
    if projeto.parent != Path.home() and projeto.parent != Path(projeto.anchor):
        pastas.append(projeto.parent)
    extras = [os.getenv("EMILY_DATA_DIR", ""),
              str(Path.home() / ".local/share/emily"),
              str(Path.home() / ".local/state/emily")]
    if os.name == "nt":
        local = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        extras.append(str(Path(local) / "Emily"))
    for extra in extras:
        if extra:
            pastas.append(Path(extra).expanduser())
    downloads = _pasta_downloads()
    if downloads:
        pastas.append(downloads)
    # Temporárias e cache: escrever ali não tem efeito durável pro Vitor, e sem
    # elas pip/npm/compiladores falhariam por nada.
    temporarias = ["/tmp", "/var/tmp", os.getenv("TMPDIR", ""), str(Path.home() / ".cache")]
    if os.name == "nt":
        import tempfile
        temporarias += [os.getenv("TEMP", ""), os.getenv("TMP", ""), tempfile.gettempdir()]
    for tmp in temporarias:
        if tmp:
            pastas.append(Path(tmp))
    return _unicas(pastas)


def pastas_extras() -> List[Path]:
    valor = _pref("permissoes_pastas_extras", []) or []
    return _unicas(Path(str(p)).expanduser() for p in valor if str(p).strip())


def pastas_liberadas() -> List[Path]:
    return _unicas([*pastas_padrao(), *pastas_extras(), *pastas_do_chat()])


def _unicas(pastas) -> List[Path]:
    vistas, saida = set(), []
    for p in pastas:
        try:
            chave = str(Path(p).resolve())
        except OSError:
            chave = str(p)
        if chave not in vistas:
            vistas.add(chave)
            saida.append(Path(chave))
    return saida


def adicionar_pasta(caminho: str) -> Tuple[bool, str]:
    p = Path(str(caminho or "").strip()).expanduser()
    if not str(caminho or "").strip() or not p.is_absolute():
        return False, "Use um caminho completo, começando por / ou ~."
    if not p.is_dir():
        return False, "Essa pasta não existe."
    if p.resolve() in (Path("/"), Path.home().resolve()):
        return False, "Liberar a raiz ou a home inteira é o mesmo que o modo irrestrito."
    import preferencias
    atuais = [str(x) for x in pastas_extras()]
    if str(p.resolve()) not in atuais:
        atuais.append(str(p.resolve()))
    return bool(preferencias.definir(permissoes_pastas_extras=atuais)), str(p.resolve())


def remover_pasta(caminho: str) -> bool:
    import preferencias
    alvo = str(Path(str(caminho)).expanduser().resolve())
    atuais = [str(x) for x in pastas_extras() if str(x) != alvo]
    return bool(preferencias.definir(permissoes_pastas_extras=atuais))


def dentro_das_liberadas(caminho) -> bool:
    try:
        alvo = Path(caminho).expanduser().resolve()
    except (OSError, TypeError, ValueError):
        return False
    for raiz in pastas_liberadas():
        try:
            alvo.relative_to(raiz)
            return True
        except ValueError:
            continue
    return False


# ═════════════════════════════════════════════════════════════════
# PERMISSÕES DO CHAT
#
# Pedido do Vitor (22/10/2026): o que hoje é barrado (pasta fora das
# liberadas, ferramenta que pergunta, comando confirmável) pode ser liberado
# UMA vez e valer até o fim daquele chat. Fica preso ao id da conversa: chat
# novo começa sem nada. BLOQUEADO (formatar, boot...) continua bloqueado, e
# a tomada do PC mantém a chave própria.
# ═════════════════════════════════════════════════════════════════

_chat_var: contextvars.ContextVar = contextvars.ContextVar("emily_chat_id", default="")
_lock_chat = threading.RLock()
_EXPIRA_CHAT_S = 30 * 24 * 3600

# Comandos que nem no chat viram liberação: apagam, formatam ou viram root.
_NUNCA_NO_CHAT = frozenset({
    "rm", "rmdir", "unlink", "shred", "dd", "mkfs", "wipefs", "truncate", "fdisk",
    "parted", "sudo", "pkexec", "su", "doas", "chmod", "chown", "eval", "exec", "xargs",
})
# Interpretadores só com um segundo pedaço fixo ("python3 build.py"), nunca sozinhos.
_SO_COM_ALVO = frozenset({
    "python", "python3", "bash", "sh", "zsh", "dash", "env", "node", "perl", "ruby",
    "nohup", "setsid", "timeout", "find", "curl", "wget", "mv",
})


@contextlib.contextmanager
def no_chat(cid: str):
    """Marca o chat dono das ações desta thread (e das que ela copiar)."""
    token = _chat_var.set(str(cid or ""))
    try:
        yield
    finally:
        _chat_var.reset(token)


def chat_atual() -> str:
    return _chat_var.get() or ""


def _arquivo_chat() -> Path:
    try:
        import emily_paths
        return emily_paths.arquivo_dados("permissoes_chat.json")
    except Exception:  # noqa: BLE001
        return Path(__file__).resolve().parent / "permissoes_chat.json"


def _ler_chats() -> dict:
    try:
        dados = json.loads(_arquivo_chat().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _gravar_chats(dados: dict) -> bool:
    agora = time.time()
    dados = {k: v for k, v in dados.items()
             if isinstance(v, dict) and agora - float(v.get("atualizado", 0) or 0) < _EXPIRA_CHAT_S}
    caminho = _arquivo_chat()
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        tmp = caminho.with_suffix(".tmp")
        tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, caminho)
        return True
    except OSError as e:
        _log(f"não gravei as permissões do chat: {e}")
        return False


def permissoes_do_chat(cid: Optional[str] = None) -> dict:
    cid = str(cid if cid is not None else chat_atual())
    vazio = {"pastas": [], "ferramentas": [], "comandos": []}
    if not cid:
        return vazio
    with _lock_chat:
        item = _ler_chats().get(cid) or {}
    return {k: list(item.get(k) or []) for k in vazio}


def prefixo_valido_no_chat(prefixo: Sequence[str]) -> bool:
    prefixo = tuple(str(p) for p in (prefixo or ()) if str(p))
    if not prefixo:
        return False
    nome = os.path.basename(prefixo[0])
    if nome in _NUNCA_NO_CHAT:
        return False
    if nome in _SO_COM_ALVO and len(prefixo) < 2:
        return False
    return not any(_COMPLEXO.search(p) or p in _SEPARADORES for p in prefixo)


def conceder_no_chat(tipo: str, valor, cid: Optional[str] = None) -> Tuple[bool, str]:
    """Libera uma pasta, ferramenta ou prefixo de comando até o fim do chat."""
    cid = str(cid if cid is not None else chat_atual())
    if not cid:
        return False, "Não sei em qual chat estou, então não dá pra liberar só nele."
    if tipo == "pasta":
        p = Path(str(valor or "").strip()).expanduser()
        if not p.is_absolute():
            return False, "A pasta precisa de caminho completo."
        p = p.resolve()
        if p in (Path("/"), Path.home().resolve()):
            return False, "Liberar a raiz ou a home inteira não vale nem por chat."
        if not p.is_dir():
            return False, f"A pasta {p} não existe."
        chave, item = "pastas", str(p)
    elif tipo == "ferramenta":
        nome = str(valor or "").strip()
        if not nome:
            return False, "Faltou o nome da ferramenta."
        chave, item = "ferramentas", nome
    elif tipo == "comando":
        if isinstance(valor, str):
            try:
                valor = shlex.split(valor)
            except ValueError:
                return False, "Não entendi esse comando."
        prefixo = [str(x) for x in (valor or []) if str(x)]
        if not prefixo_valido_no_chat(prefixo):
            return False, ("Esse comando não pode ser liberado nem por chat (apaga, "
                           "formata, vira administrador ou é um interpretador sem alvo).")
        chave, item = "comandos", prefixo
    else:
        return False, "Tipo desconhecido: use pasta, ferramenta ou comando."
    with _lock_chat:
        dados = _ler_chats()
        atual = dados.get(cid) or {}
        lista = list(atual.get(chave) or [])
        if item not in lista:
            lista.append(item)
        atual[chave] = lista
        atual["atualizado"] = time.time()
        dados[cid] = atual
        ok = _gravar_chats(dados)
    if ok:
        _log(f"liberado no chat {cid[:8]}: {tipo} {item}")
    return ok, (" ".join(item) if isinstance(item, list) else item)


def revogar_chat(cid: Optional[str] = None) -> bool:
    cid = str(cid if cid is not None else chat_atual())
    with _lock_chat:
        dados = _ler_chats()
        if cid not in dados:
            return False
        dados.pop(cid, None)
        return _gravar_chats(dados)


# Matar processo: no chat vale só o comando exato ("pkill -f Jogo"), nunca o
# programa inteiro ("pkill" liberaria matar qualquer coisa).
_EXATO_NO_CHAT = frozenset({"kill", "killall", "pkill", "systemctl", "flatpak", "dnf", "rpm", "pip", "pip3", "npm"})


def prefixo_para_chat(comando: str) -> Optional[Tuple[str, ...]]:
    """O que o botão "Neste chat" libera para este comando, ou None."""
    seg = segmentar(comando)
    if len(seg.partes) != 1 or seg.complexo or seg.canaliza_para_shell:
        return None
    argv = tuple(seg.partes[0])
    nome = os.path.basename(argv[0]) if argv else ""
    if nome in _EXATO_NO_CHAT:
        candidato = argv
    else:
        candidato = prefixo_sugerido(comando) or argv[:2]
    return tuple(candidato) if prefixo_valido_no_chat(candidato) else None


def pastas_do_chat() -> List[Path]:
    return [Path(p) for p in permissoes_do_chat()["pastas"]]


def ferramenta_liberada_no_chat(nome: str) -> bool:
    return bool(nome) and nome in permissoes_do_chat()["ferramentas"]


def comando_liberado_no_chat(seg: "Segmentos") -> bool:
    """Todos os pedaços do comando casam um prefixo liberado neste chat."""
    prefixos = [tuple(p) for p in permissoes_do_chat()["comandos"] if prefixo_valido_no_chat(p)]
    if not prefixos or not seg.partes or seg.complexo:
        return False
    for argv in seg.partes:
        nome = os.path.basename(argv[0]) if argv else ""
        if nome in _NUNCA_NO_CHAT:
            return False
        alvo = (nome, *argv[1:])
        if not any(len(alvo) >= len(p) and alvo[:len(p)] == (os.path.basename(p[0]), *p[1:])
                   for p in prefixos):
            return False
    return True


# ═════════════════════════════════════════════════════════════════
# SEGMENTAÇÃO DO COMANDO
# ═════════════════════════════════════════════════════════════════

_SEPARADORES = {"&&", "||", ";", "|", "&", "|&", ";;"}
_COMPLEXO = re.compile(r"\$\(|`|<\(|>\(|\$\{")


@dataclass
class Segmentos:
    partes: List[List[str]]
    complexo: bool          # substituição, redirecionamento ou sintaxe que não sabemos ler
    em_segundo_plano: bool  # termina com & (ou usa nohup/setsid/disown)
    canaliza_para_shell: bool = False  # ... | sh  (baixar e rodar às cegas)


def segmentar(comando: str) -> Segmentos:
    """
    Divide 'a && b | c; d' em [[a], [b], [c], [d]].

    Como no Codex (bash.rs::parse_shell_lc_plain_commands), redirecionamento,
    substituição de comando e variáveis marcam o comando como complexo: ele
    nunca casa uma regra de permitir sozinho.
    """
    texto = comando or ""
    complexo = bool(_COMPLEXO.search(texto)) or "\n" in texto.strip()
    try:
        lex = shlex.shlex(texto, posix=True, punctuation_chars=";&|<>")
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return Segmentos([], True, False)
    partes: List[List[str]] = [[]]
    separadores: List[str] = []
    for tok in tokens:
        if tok in _SEPARADORES:
            separadores.append(tok)
            partes.append([])
        elif set(tok) <= set("<>&") and tok:
            complexo = True  # >, >>, 2>&1, <
            partes[-1].append(tok)
        else:
            partes[-1].append(tok)
    partes = [p for p in partes if p]
    nomes = {os.path.basename(p[0]) for p in partes}
    segundo_plano = bool(separadores and separadores[-1] == "&") or bool(
        nomes & {"nohup", "setsid", "disown"})
    canaliza = False
    for i, sep in enumerate(separadores):
        if sep in {"|", "|&"} and i + 1 < len(partes):
            alvo = os.path.basename(partes[i + 1][0]) if partes[i + 1] else ""
            if alvo in {"sh", "bash", "zsh", "dash", "python", "python3", "sudo"}:
                canaliza = True
    return Segmentos(partes, complexo, segundo_plano, canaliza)


# ═════════════════════════════════════════════════════════════════
# COMANDOS SABIDAMENTE SEGUROS (só leem)
#
# Mesma ideia do is_known_safe_command do Codex: não perguntam nem no modo
# "sempre perguntar". Opções que escrevem ou executam (find -exec, -delete,
# sed -i, git com subcomando que muda algo) tiram o comando da lista.
# ═════════════════════════════════════════════════════════════════

_SEGUROS = frozenset("""
ls ll la cat head tail wc grep egrep fgrep rg ag echo printf pwd whoami id uname hostname
date cal df du free uptime ps pgrep which whereis type file stat readlink realpath basename
dirname env printenv lsblk lscpu lsusb lspci lsmod nproc sensors tree less more sort uniq
cut tr nl column diff cmp md5sum sha1sum sha256sum true false test seq sleep locale
journalctl ip ss nmcli hostnamectl timedatectl loginctl inxi neofetch fastfetch xdg-user-dir
""".split())

_SUBCOMANDOS_SEGUROS = {
    "git": {"status", "log", "diff", "show", "branch", "remote", "rev-parse", "describe",
            "ls-files", "blame", "shortlog", "tag", "config"},
    "systemctl": {"status", "is-active", "is-enabled", "is-failed", "list-units",
                  "list-unit-files", "show", "cat", "list-timers"},
    "dnf": {"list", "info", "search", "repolist", "history", "provides", "repoquery", "check-update"},
    "dnf5": {"list", "info", "search", "repolist", "history", "provides", "repoquery", "check-update"},
    "rpm": {"-q", "-qa", "-qi", "-ql", "-qf"},
    "flatpak": {"list", "info", "search", "remotes"},
    "pip": {"list", "show", "freeze", "--version"},
    "pip3": {"list", "show", "freeze", "--version"},
    "npm": {"ls", "list", "view", "--version", "-v"},
    "docker": {"ps", "images", "version", "info", "logs"},
    "nvidia-smi": None, "python3": {"--version", "-V"}, "python": {"--version", "-V"},
    "node": {"--version", "-v"}, "uv": {"--version"},
}

_OPCOES_PERIGOSAS = {
    "find": {"-exec", "-execdir", "-ok", "-delete", "-fprint", "-fls"},
    "sed": {"-i", "--in-place"},
    "sort": {"-o", "--output"},
    "git": {"--output"},
    "rg": {"--pre"},
}


def _segmento_seguro(argv: Sequence[str]) -> bool:
    if not argv:
        return True
    nome = os.path.basename(argv[0])
    resto = list(argv[1:])
    perigosas = _OPCOES_PERIGOSAS.get(nome, set())
    if any(a in perigosas or any(a.startswith(p + "=") for p in perigosas) for a in resto):
        return False
    if nome in _SEGUROS:
        return True
    if nome == "sed":
        return True
    if nome == "find":
        return True
    if nome in _SUBCOMANDOS_SEGUROS:
        permitidos = _SUBCOMANDOS_SEGUROS[nome]
        if permitidos is None:
            return True
        sub = next((a for a in resto if not a.startswith("-") or a in permitidos), "")
        if nome == "git" and sub == "config":
            return "--get" in resto or "--list" in resto or "-l" in resto
        if nome == "systemctl":
            sub = next((a for a in resto if not a.startswith("-")), "")
        return sub in permitidos
    return False


def comando_seguro(comando: str) -> bool:
    seg = segmentar(comando)
    return bool(seg.partes) and not seg.complexo and not seg.em_segundo_plano and all(
        _segmento_seguro(p) for p in seg.partes)


# ═════════════════════════════════════════════════════════════════
# REGRAS
#
# Formato inspirado no prefix_rule do Codex. `exemplos` e `nao_exemplos` são
# testados (testes/test_permissoes.py): uma regra que não casa o próprio
# exemplo falha no teste, não em produção.
# ═════════════════════════════════════════════════════════════════

@dataclass
class Regra:
    prefixo: Tuple[str, ...]
    decisao: str
    justificativa: str = ""
    # A regra de permitir dispensa a sandbox (Codex: bypass_sandbox quando
    # todos os segmentos casam uma regra allow explícita).
    sem_sandbox: bool = True
    exemplos: Tuple[str, ...] = ()
    nao_exemplos: Tuple[str, ...] = ()
    salva: bool = False

    def casa(self, argv: Sequence[str]) -> bool:
        if len(argv) < len(self.prefixo):
            return False
        for esperado, real in zip(self.prefixo, argv):
            if esperado == "*":
                continue
            opcoes = esperado.split("|")
            if real not in opcoes and os.path.basename(real) not in opcoes:
                return False
        return True


REGRAS_PADRAO: Tuple[Regra, ...] = (
    # Abrir apps: precisam rodar FORA da sandbox. Um app aberto dentro dela
    # herda a home somente leitura e não consegue salvar nada.
    Regra(("xdg-open",), PERMITIR, "abre arquivo/site/app no programa padrão",
          exemplos=("xdg-open https://example.com",)),
    Regra(("gtk-launch",), PERMITIR, "abre app pelo .desktop", exemplos=("gtk-launch firefox",)),
    Regra(("gio", "open"), PERMITIR, "abre no programa padrão", exemplos=("gio open ~/Downloads",),
          nao_exemplos=("gio trash x",)),
    Regra(("flatpak", "run"), PERMITIR, "abre app flatpak",
          exemplos=("flatpak run com.spotify.Client",), nao_exemplos=("flatpak uninstall x",)),
    Regra(("notify-send",), PERMITIR, "mostra notificação", exemplos=("notify-send oi",)),
    Regra(("playerctl",), PERMITIR, "controla a mídia tocando", exemplos=("playerctl pause",)),
    Regra(("wpctl|pactl|amixer",), PERMITIR, "controla o volume",
          exemplos=("wpctl set-volume @DEFAULT_AUDIO_SINK@ 50%",)),
    # Git que reescreve histórico ou descarta trabalho: sempre pergunta.
    Regra(("git", "reset", "--hard"), PERGUNTAR, "descarta mudanças não salvas",
          exemplos=("git reset --hard HEAD~1",), nao_exemplos=("git reset --soft HEAD~1",)),
    Regra(("git", "clean"), PERGUNTAR, "apaga arquivos não versionados", exemplos=("git clean -fd",)),
    Regra(("git", "push", "--force|-f|--force-with-lease"), PERGUNTAR, "reescreve o histórico remoto",
          exemplos=("git push --force origin main", "git push -f"), nao_exemplos=("git push origin main",)),
    Regra(("git", "checkout", "--"), PERGUNTAR, "descarta mudanças de arquivos",
          exemplos=("git checkout -- app.py",)),
)

# Prefixos que nunca viram regra de "sempre permitir": destrutivos e
# interpretadores (permitir 'python3' ou 'bash' seria permitir qualquer coisa).
_NUNCA_SEMPRE = frozenset({
    "rm", "rmdir", "unlink", "shred", "dd", "mkfs", "wipefs", "truncate", "kill", "killall",
    "pkill", "chmod", "chown", "mv", "python", "python3", "bash", "sh", "zsh", "dash", "env",
    "node", "perl", "ruby", "eval", "exec", "xargs", "find", "sudo", "pkexec", "su", "doas",
    "nohup", "setsid", "time", "nice", "timeout", "watch", "curl", "wget",
})


def _arquivo_regras() -> Path:
    try:
        import emily_paths
        return emily_paths.arquivo_dados("regras_terminal.json")
    except Exception:  # noqa: BLE001
        return Path(__file__).resolve().parent / "regras_terminal.json"


def regras_salvas() -> List[Regra]:
    try:
        dados = json.loads(_arquivo_regras().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    saida = []
    for item in dados if isinstance(dados, list) else []:
        prefixo = item.get("prefixo") if isinstance(item, dict) else None
        decisao = item.get("decisao", PERMITIR) if isinstance(item, dict) else ""
        if (isinstance(prefixo, list) and prefixo and all(isinstance(p, str) and p for p in prefixo)
                and decisao in _ORDEM):
            saida.append(Regra(tuple(prefixo), decisao, str(item.get("justificativa") or ""),
                               salva=True))
    return saida


def _gravar_regras(regras: List[Regra]) -> bool:
    caminho = _arquivo_regras()
    dados = [{"prefixo": list(r.prefixo), "decisao": r.decisao,
              "justificativa": r.justificativa} for r in regras]
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        tmp = caminho.with_suffix(".tmp")
        tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, caminho)
        return True
    except OSError as e:
        _log(f"não consegui gravar as regras: {e}")
        return False


def prefixo_sugerido(comando: str) -> Optional[Tuple[str, ...]]:
    """
    O prefixo que um "sempre permitir" gravaria, ou None se não cabe regra.

    Só para comando simples (um segmento, sem redirecionamento): o programa e
    o subcomando ('dnf install', 'git pull'), nunca os argumentos.
    """
    seg = segmentar(comando)
    if len(seg.partes) != 1 or seg.complexo or seg.em_segundo_plano:
        return None
    argv = seg.partes[0]
    nome = os.path.basename(argv[0])
    if nome in _NUNCA_SEMPRE or "/" in argv[0] and nome in _NUNCA_SEMPRE:
        return None
    prefixo = [nome]
    sub = next((a for a in argv[1:] if not a.startswith("-")), None)
    if sub and len(argv) > 1 and argv[1] == sub and re.fullmatch(r"[a-z][a-z0-9-]*", sub):
        prefixo.append(sub)
    return tuple(prefixo)


def lembrar_regra(prefixo: Sequence[str], decisao: str = PERMITIR, justificativa: str = "") -> bool:
    prefixo = tuple(prefixo or ())
    if not prefixo or prefixo[0] in _NUNCA_SEMPRE or decisao not in _ORDEM:
        return False
    with _lock:
        regras = [r for r in regras_salvas() if r.prefixo != prefixo]
        regras.append(Regra(prefixo, decisao, justificativa or "aprovado com 'sempre permitir'",
                            salva=True))
        ok = _gravar_regras(regras)
    if ok:
        _log(f"regra salva: {' '.join(prefixo)} -> {decisao}")
    return ok


def remover_regra(prefixo: Sequence[str]) -> bool:
    prefixo = tuple(prefixo or ())
    with _lock:
        regras = regras_salvas()
        restantes = [r for r in regras if r.prefixo != prefixo]
        if len(restantes) == len(regras):
            return False
        return _gravar_regras(restantes)


def _decisao_por_regras(seg: Segmentos) -> Tuple[Optional[str], Optional[Regra], bool]:
    """
    (pior decisão encontrada, regra dela, todos os segmentos casaram 'permitir').

    Regra salva pelo Vitor ganha da regra padrão com o mesmo prefixo.
    """
    regras = [*regras_salvas(), *REGRAS_PADRAO]
    pior, regra_pior = None, None
    todos_permitidos = bool(seg.partes)
    for argv in seg.partes:
        casadas = [r for r in regras if r.casa(argv)]
        if not casadas:
            todos_permitidos = False
            continue
        # A regra mais específica (prefixo mais longo) decide; salva desempata.
        r = max(casadas, key=lambda x: (len(x.prefixo), x.salva))
        if r.decisao != PERMITIR:
            todos_permitidos = False
        if pior is None or _ORDEM[r.decisao] > _ORDEM[pior]:
            pior, regra_pior = r.decisao, r
    return pior, regra_pior, todos_permitidos


# ═════════════════════════════════════════════════════════════════
# DECISÃO
# ═════════════════════════════════════════════════════════════════

@dataclass
class Decisao:
    acao: str                    # permitir | perguntar | proibido
    sandbox: bool = False        # rodar dentro da sandbox
    motivo: str = ""
    prefixo: Optional[Tuple[str, ...]] = None   # para "sempre permitir"
    modo: str = MODO_PADRAO


def decidir_comando(comando: str, *, modo_atual: Optional[str] = None) -> Decisao:
    import terminal
    m = modo_atual or modo()
    nivel = terminal.classificar(comando)
    if nivel == terminal.BLOQUEADO:
        return Decisao(PROIBIDO, motivo="operação irreversível (formatar, boot, registro...)", modo=m)
    seg = segmentar(comando)
    pior, regra, todos_permitidos = _decisao_por_regras(seg)
    if pior == PROIBIDO:
        return Decisao(PROIBIDO, motivo=regra.justificativa or "proibido por regra", modo=m)
    prefixo = prefixo_sugerido(comando)
    if m == "irrestrito":
        return Decisao(PERMITIR, sandbox=False, motivo="modo irrestrito", modo=m)
    if comando_liberado_no_chat(seg):
        return Decisao(PERMITIR, sandbox=False, motivo="liberado neste chat", modo=m)
    if todos_permitidos and not seg.complexo:
        return Decisao(PERMITIR, sandbox=False, motivo="permitido por regra", modo=m)
    if pior == PERGUNTAR:
        return Decisao(PERGUNTAR, motivo=regra.justificativa or "regra pede confirmação",
                       prefixo=prefixo, modo=m)
    if nivel == terminal.CONFIRMAR:
        return Decisao(PERGUNTAR, motivo="instala, remove, mexe em serviço, processo ou energia",
                       prefixo=prefixo, modo=m)
    if seg.canaliza_para_shell:
        return Decisao(PERGUNTAR, motivo="baixa e executa código sem conferir", modo=m)
    if comando_seguro(comando):
        return Decisao(PERMITIR, sandbox=False, motivo="só leitura", modo=m)
    if m == "sempre_perguntar":
        return Decisao(PERGUNTAR, motivo="o modo 'sempre perguntar' está ligado", prefixo=prefixo, modo=m)
    if seg.em_segundo_plano:
        # Programa largado em segundo plano normalmente é app: dentro da
        # sandbox ele abriria sem conseguir salvar nada.
        return Decisao(PERMITIR, sandbox=False, motivo="processo em segundo plano", modo=m)
    return Decisao(PERMITIR, sandbox=sandbox_disponivel(), motivo="padrão", modo=m)


# ═════════════════════════════════════════════════════════════════
# FERRAMENTAS (fora do terminal)
# ═════════════════════════════════════════════════════════════════

# Ferramentas que falam com o mundo de fora ou têm efeito grande: continuam
# passando pela revisão semântica (politica_agente.autorizador) no modo padrão.
ALTO_RISCO = frozenset({
    "mandar_mensagem_discord", "responder_mensagem_discord", "mandar_dm_discord",
    "executar_javascript_na_pagina", "submeter_formulario_navegador",
    "preencher_formularios_navegador", "compartilhar_tela_pc_tv", "comando_do_pc",
    "limpar_disco",
})
GRUPOS_ALTO_RISCO = frozenset({"discord", "github", "nuvem", "oracle", "programacao", "code"})


def nivel_ferramenta(f) -> str:
    """leitura | baixo | alto."""
    if getattr(f, "somente_leitura", False):
        return "leitura"
    if f.nome in FERRAMENTAS_ARQUIVO or f.nome == "executar_terminal":
        # Arquivo e terminal são decididos pelo caminho/comando, não por revisão.
        return "baixo"
    if getattr(f, "destrutiva", False) or f.nome in ALTO_RISCO or f.grupo in GRUPOS_ALTO_RISCO:
        return "alto"
    return "baixo"


# Ferramentas de arquivo: o que vale é ONDE elas escrevem (pastas liberadas).
FERRAMENTAS_ARQUIVO = frozenset({
    "criar_pasta", "criar_arquivo_txt", "mover_arquivo", "copiar_arquivo",
    "renomear_arquivo", "deletar_arquivo", "extrair_arquivo", "organizar_downloads",
    "editar_arquivo", "restaurar_ponto",
})


def alvos_arquivo(nome: str, args: dict) -> Optional[List[Path]]:
    """
    Onde a ferramenta de arquivo vai escrever (ou apagar). None = não deu pra
    saber; nesse caso a própria ferramenta vai dizer que não achou.
    """
    try:
        import automacao
    except Exception:  # noqa: BLE001
        return None
    args = args or {}

    def pasta(hint, drive=""):
        if not hint and not drive:
            return automacao._resolver_destino_criar("", "")
        return automacao._resolver_destino_criar(str(hint or ""), str(drive or ""))

    def arquivo(nome_arq, onde=""):
        return automacao._buscar_arquivo_fuzzy(str(nome_arq or ""), str(onde or ""))

    def destino(texto):
        texto = str(texto or "")
        absoluto = Path(os.path.expanduser(texto))
        if absoluto.is_absolute():
            return absoluto
        achadas = automacao._resolver_pastas_do_hint(texto)
        return achadas[0] if achadas else None

    try:
        if nome in ("criar_pasta", "criar_arquivo_txt"):
            alvo = pasta(args.get("dentro_de"), args.get("drive", ""))
            return [alvo] if alvo else None
        if nome == "restaurar_ponto":
            pasta = str(args.get("pasta") or "")
            return [Path(os.path.expanduser(pasta))] if pasta and Path(os.path.expanduser(pasta)).is_absolute() else None
        if nome == "editar_arquivo":
            caminho = Path(os.path.expanduser(str(args.get("caminho") or "")))
            return [caminho] if caminho.is_absolute() else None
        if nome == "organizar_downloads":
            d = _pasta_downloads()
            return [d] if d else None
        if nome == "copiar_arquivo":
            alvo = destino(args.get("destino"))
            return [alvo] if alvo else None
        if nome == "mover_arquivo":
            origem = arquivo(args.get("arquivo"), args.get("origem", ""))
            alvo = destino(args.get("destino"))
            return [x for x in (origem, alvo) if x] or None
        if nome in ("renomear_arquivo", "deletar_arquivo", "extrair_arquivo"):
            alvo = arquivo(args.get("arquivo"), args.get("dentro_de", ""))
            return [alvo] if alvo else None
    except Exception as e:  # noqa: BLE001 - resolver é melhor esforço
        _log(f"não resolvi o alvo de {nome}: {e}")
    return None


def _e_pc(aparelho: str) -> bool:
    try:
        import casa_inteligente as casa
        nome = casa.limpar_aparelho(aparelho or "") or ((casa.ultimo_aparelho() or {}).get("nome") or "")
        return bool(nome) and casa.eh_pc(nome)
    except Exception:  # noqa: BLE001
        return False


def corta_energia_do_pc(nome: str, args: dict) -> bool:
    args = args or {}
    if nome == "controlar_tomada":
        return str(args.get("acao") or "").lower() == "desligar" and _e_pc(args.get("aparelho", ""))
    if nome == "agendar_casa":
        return (args.get("acao") == "agendar" and args.get("ferramenta") == "controlar_tomada"
                and str(args.get("acao_aparelho") or "").lower() == "desligar"
                and _e_pc(args.get("aparelho", "")))
    return False


def ferramentas_sempre() -> set:
    return {str(n) for n in (_pref("permissoes_ferramentas_sempre", []) or [])}


def lembrar_ferramenta(nome: str) -> bool:
    import preferencias
    atuais = sorted(ferramentas_sempre() | {nome})
    return bool(preferencias.definir(permissoes_ferramentas_sempre=atuais))


@dataclass
class DecisaoFerramenta:
    acao: str                       # permitir | perguntar
    motivo: str = ""
    revisar: bool = False           # passa pela revisão semântica (alto risco)
    sempre: str = ""                # rótulo do botão "Sempre"
    sempre_pasta: str = ""          # "Sempre" libera esta pasta
    sempre_ferramenta: str = ""     # "Sempre" libera esta ferramenta
    chat: str = ""                  # rótulo do botão "Liberar neste chat"


def decidir_ferramenta(f, args: dict, *, modo_atual: Optional[str] = None) -> DecisaoFerramenta:
    """Decisão para o dono. Quem pede por outra pessoa segue a revisão antiga."""
    m = modo_atual or modo()
    nome = f.nome
    if nome in {"perguntar_usuario_tarefa", "code_perguntar"}:
        return DecisaoFerramenta(PERMITIR, revisar=True)
    if corta_energia_do_pc(nome, args) and tomada_pc_pergunta():
        # Chave própria nas configurações: vale em qualquer modo.
        return DecisaoFerramenta(PERGUNTAR, "cortar a energia da tomada do PC")
    nivel = nivel_ferramenta(f)
    if nivel == "leitura" or nome == "executar_terminal":
        return DecisaoFerramenta(PERMITIR)
    if m == "irrestrito":
        return DecisaoFerramenta(PERMITIR, "modo irrestrito")
    if ferramenta_liberada_no_chat(nome):
        return DecisaoFerramenta(PERMITIR, "liberada neste chat")
    if m == "sempre_perguntar":
        if nome in ferramentas_sempre() and not getattr(f, "destrutiva", False):
            return DecisaoFerramenta(PERMITIR, "liberada com 'sempre'")
        return DecisaoFerramenta(PERGUNTAR, "o modo 'sempre perguntar' está ligado",
                                 sempre=("" if getattr(f, "destrutiva", False) else nome),
                                 sempre_ferramenta=("" if getattr(f, "destrutiva", False) else nome),
                                 chat=("Neste chat" if chat_atual() else ""))
    if nome in FERRAMENTAS_ARQUIVO:
        alvos = alvos_arquivo(nome, args)
        fora = [a for a in (alvos or []) if not dentro_das_liberadas(a)]
        if fora:
            pasta = fora[0] if fora[0].is_dir() else fora[0].parent
            rotulo = str(pasta).replace(str(Path.home()), "~", 1)
            libera = pasta.resolve() not in (Path("/"), Path.home().resolve())
            return DecisaoFerramenta(PERGUNTAR, f"mexe fora das pastas liberadas ({rotulo})",
                                     sempre=(f"Sempre em {rotulo}" if libera else ""),
                                     sempre_pasta=(str(pasta) if libera else ""),
                                     chat=(f"Neste chat em {rotulo}" if libera and chat_atual() else ""))
        return DecisaoFerramenta(PERMITIR, "dentro das pastas liberadas")
    return DecisaoFerramenta(PERMITIR, revisar=(nivel == "alto"))


# Confirmações pelo chat quando não há cartão (voz, Discord, Oracle). Como no
# pc_terminal: a mesma chamada só passa num turno DIFERENTE do que pediu, ou
# seja, depois de uma resposta nova do Vitor.
_pendentes_ferramenta: dict = {}
_EXPIRA_PENDENTE_S = 300


def _chave(nome: str, args: dict) -> str:
    limpos = {k: v for k, v in (args or {}).items() if k not in ("comentario_progresso", "aprovado")}
    return nome + ":" + json.dumps(limpos, sort_keys=True, ensure_ascii=False, default=str)


def confirmacao_pendente(nome: str, args: dict, turno: str) -> bool:
    """True se esta chamada foi pedida num turno anterior e ainda vale (consome)."""
    agora = time.monotonic()
    with _lock:
        for k, (_, quando) in list(_pendentes_ferramenta.items()):
            if agora - quando > _EXPIRA_PENDENTE_S:
                _pendentes_ferramenta.pop(k, None)
        item = _pendentes_ferramenta.get(_chave(nome, args))
        if item and turno and item[0] != turno:
            _pendentes_ferramenta.pop(_chave(nome, args), None)
            return True
    return False


def guardar_confirmacao(nome: str, args: dict, turno: str) -> None:
    with _lock:
        _pendentes_ferramenta[_chave(nome, args)] = (turno or "", time.monotonic())


# ═════════════════════════════════════════════════════════════════
# SANDBOX (Linux, bwrap)
# ═════════════════════════════════════════════════════════════════

_sandbox_ok: Optional[bool] = None


def sandbox_disponivel() -> bool:
    """bwrap existe e consegue criar o namespace? Testado uma vez por processo."""
    global _sandbox_ok
    if os.getenv("EMILY_SANDBOX", "1").strip() == "0" or not _E_LINUX:
        return False
    if _sandbox_ok is None:
        exe = shutil.which("bwrap")
        if not exe:
            _sandbox_ok = False
        else:
            try:
                r = subprocess.run(argv_sandbox(["/bin/true"], verificar=False),
                                   capture_output=True, timeout=5)
                _sandbox_ok = r.returncode == 0
                if not _sandbox_ok:
                    _log(f"bwrap não funciona aqui: {r.stderr.decode(errors='replace')[:160]}")
            except (OSError, subprocess.SubprocessError) as e:
                _log(f"bwrap indisponível: {e}")
                _sandbox_ok = False
    return _sandbox_ok


def argv_sandbox(argv: Sequence[str], *, verificar: bool = True) -> List[str]:
    """
    Embrulha o comando no bwrap.

    Tudo somente leitura; as pastas liberadas por cima, graváveis. /dev é o do
    sistema (GPU, áudio), /run/user fica acessível (D-Bus, systemctl --user,
    notificações) e a rede NÃO é isolada — decisão do Vitor.
    """
    args = ["bwrap", "--ro-bind", "/", "/", "--dev-bind", "/dev", "/dev", "--proc", "/proc"]
    for pasta in pastas_liberadas():
        if pasta.is_dir():
            args += ["--bind", str(pasta), str(pasta)]
    if _E_LINUX:
        args += ["--bind-try", f"/run/user/{os.getuid()}", f"/run/user/{os.getuid()}"]
    args += ["--die-with-parent", "--"]
    return args + list(argv)


# Mesmas palavras do Codex (sandboxing/src/denial.rs), mais as do coreutils em
# português — o Fedora do Vitor responde "Sistema de arquivos somente para leitura".
_MARCAS_NEGACAO = (
    "operation not permitted", "permission denied", "read-only file system",
    "operação não permitida", "permissão negada", "somente para leitura",
    "failed to write file", "sandbox", "seccomp",
)


def parece_negacao_da_sandbox(codigo: Optional[int], saida: str) -> bool:
    if codigo in (None, 0, 2, 126, 127):
        return False
    baixo = (saida or "").lower()
    return any(m in baixo for m in _MARCAS_NEGACAO)


def resumo() -> dict:
    """O que a tela de configurações mostra."""
    return {
        "modo": modo(),
        "modos": list(MODOS),
        "tomada_pc_perguntar": tomada_pc_pergunta(),
        "sandbox": sandbox_disponivel(),
        "pastas_padrao": [str(p) for p in pastas_padrao()],
        "pastas_extras": [str(p) for p in pastas_extras()],
        "regras": [{"prefixo": list(r.prefixo), "decisao": r.decisao,
                    "justificativa": r.justificativa} for r in regras_salvas()],
        "ferramentas_sempre": sorted(ferramentas_sempre()),
    }
