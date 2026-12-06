"""
Terminal para a Emily: Bash no Linux e PowerShell no Windows, com portão de segurança.

Por que módulo próprio e não dentro de ferramentas.py: a classificação de
comando é regra local, NUNCA julgamento do modelo. Se dependesse do modelo,
uma frase bem construída convenceria a Emily de que "format c:" é inofensivo
— mesma lição do portão do enxada.py (ver comentário lá em _COMANDOS_LIVRES).

Três caminhos, decididos por regex sobre o comando cru:

  LIVRE      -> roda direto. Só leitura ou inofensivo.
  CONFIRMAR  -> normalmente recusa a primeira vez e guarda o comando; só roda
                numa segunda chamada com confirmado=True e comando idêntico.
                No modo experimental, uma ordem explícita do dono pode chegar
                com autorização_direta=True e pular apenas esse vaivém.
  BLOQUEADO  -> recusa sempre. Operações como formatar disco ou apagar
                arquivos centrais do sistema não têm confirmação liberadora.

A execução usa Bash no Linux ou PowerShell no Windows. Comando administrativo
simples no Linux passa pelo pkexec e pela autorização nativa do desktop; a
Emily nunca recebe a senha. A saída é truncada antes de voltar ao modelo.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import signal
import subprocess
import threading
import time
from typing import Optional

LIVRE = "livre"
CONFIRMAR = "confirmar"
BLOQUEADO = "bloqueado"

MAX_SAIDA = 4000            # legado; o orçamento real é saida_ferramentas.LIMITE_TOKENS
_EXPIRA_CONFIRMACAO = 300   # segundos até a confirmação pendente morrer

# Um terminal, dois shells: PowerShell no Windows, Bash/Zsh no Linux.
# O portão de segurança (classificação, confirmação, cancelamento) é o MESMO
# nos dois — só a sintaxe do comando muda.
_E_LINUX = os.name == "posix"

if _E_LINUX:
    _SHELL = os.environ.get("SHELL", "/bin/bash")
    if "bash" not in _SHELL and "zsh" not in _SHELL:
        _SHELL = "/bin/bash"
    _POWERSHELL = None
else:
    _SHELL = None
    _POWERSHELL = "powershell.exe"


def _log(msg: str) -> None:
    print(f"[TERMINAL] {msg}")


# ═════════════════════════════════════════════════════════════════
# BLOQUEADOS — irreversível ou catastrófico. Recusa SEMPRE.
#
# Regex sobre o texto cru, case-insensitive. É blocklist, não whitelist:
# tudo que não casa com ela nem com os confirmáveis é LIVRE. Isso erra pro
# lado de deixar passar comando estranho (que no pior caso falha sozinho)
# em vez de travar a ferramenta toda hora — mas os padrões abaixo são os
# que não têm volta, então são pegos antes de qualquer coisa.
# ═════════════════════════════════════════════════════════════════

_BLOQUEADOS = (
    # Formatar / particionar / limpar disco inteiro.
    # 'format' so é perigoso apontando pra uma unidade (format C:, format /fs...).
    # \bformat\b solto casaria com '-Format' de Get-ChildItem/Get-Date e travaria
    # comando inocente — falso positivo medido em teste.
    r"\bformat(\.com)?\s+/?[a-z]:",
    r"format-volume\b",
    r"\bdiskpart\b",
    r"\bclear-disk\b",
    r"\binitialize-disk\b",
# Apagar em massa em raízes e pastas de sistema
    r"remove-item\s+[^;\n]*-recurse[^;\n]*\s+[\"']?[a-z]:\\?\s*$",
    r"remove-item\s+[^;\n]*[\"'](c:\\windows|[a-z]:\\)([\\\"' ]|$)",
    r"rd\s+/s\s+/q",
    r"rmdir\s+/s",
    r"del\s+/[fsq]",
    # Registro: hives e chaves inteiras
    r"reg\s+delete\s+hkey_(local_machine|users|current_user|classes_root)\s*$",
    r"reg\s+delete\s+.*/f\s*$",          # reg delete com força é quase sempre chave grande
    r"remove-item\s+[^;\n]*hklm:",
    r"remove-item\s+[^;\n]*hkcu:\\?$",
    # Boot, recuperação e backup do sistema
    r"\bbcdedit\b",
    r"vssadmin\s+delete\s+shadows",
    r"wbadmin\s+delete",
    r"disable[- ]computerrestore",
    # Segurança do Windows (energia é confirmável mais abaixo).
    r"logoff",
    r"set-executionpolicy\s+(unrestricted|bypass)",
    r"add-mpppreference",                # isentar arquivos do Defender
    r"set-mppreference\s+[^;\n]*disable",
    r"net\s+(user|localgroup)\s+.*\s/add",
    # Download-and-run cego
    r"iex\s*\(\s*(new-object|invoke-webrequest|iwr|curl)",
    r"invoke-expression\s*\(\s*(new-object|invoke-webrequest|iwr)",
    r"irm\s+\S+\s*\|\s*iex",
    # Matar processo do sistema crítico ou da própria Emily
    r"stop-process\s+[^;\n]*\s-(name|id)\s+(\s*|\S*\s*)(wininit|winlogon|csrss|services|lsass|smss)",
    r"taskkill\s+/f\s+/im\s+(wininit|winlogon|csrss|services\.exe|lsass|smss)",
    # ── Linux (bash): irreversível ou catastrófico ──
    # Formatar / apagar disco inteiro
    r"\bmkfs(\.\w+)?\b",
    r"\bwipefs\b",
    r"\bdd\b[^;\n]*\bof=/dev/(sd|nvme|vd|hd|mmcblk)",
    r"[><]\s*/dev/(sd[a-z]+|nvme\d+n\d+|mmcblk\d+|hd[a-z])",   # echo x > /dev/sda
    r"\b(fdisk|sfdisk|cfdisk|parted)\b",
    # Apagar em massa: raiz, pastas de sistema e a home inteira
    r"\brm\b[^;\n]*\s+/\s*(;|$)",
    r"\brm\b[^;\n]*\s+/(boot|etc|usr|var|lib|bin|sbin|opt)\b",
    r"\brm\b[^;\n]*\s+~/?\s*(;|$)",
    r"\brm\b[^;\n]*\s+\$home/?\s*(;|$)",
    r"\bshred\b[^;\n]*\s+/(boot|etc|usr|var|bin|sbin)\b",
    # Alterações de boot e disco continuam bloqueadas; energia é confirmável.
    r"\binit\s+[06]\b",
    # Fork bomb e módulos do kernel em uso
    r":\(\)\s*\{[^}]*\}\s*;\s*:",
    r"\brmmod\b\s+(usbcore|ext4|xfs|btrfs)",
)

_RE_BLOQUEADOS = tuple(re.compile(p, re.IGNORECASE) for p in _BLOQUEADOS)
_ENERGIA_WINDOWS = re.compile(
    r"(stop|restart|shutdown)[- ]computer|\b(shutdown|reboot|poweroff|halt)\b|"
    r"\bsystemctl\s+(poweroff|reboot|halt|hibernate|suspend)\b",
    re.IGNORECASE,
)


# ═════════════════════════════════════════════════════════════════
# CONFIRMÁVEIS — muda o mundo de forma visível, mas reversível ou
# cotidiana. Primeira chamada pergunta ao Vitor; segunda executa.
# ═════════════════════════════════════════════════════════════════

_CONFIRMaveis = (
    # Desligar, reiniciar ou suspender só após a autorização da ação exata.
    r"(stop|restart|shutdown)[- ]computer",
    r"\b(shutdown|reboot|poweroff|halt)\b",
    r"\bsystemctl\s+(poweroff|reboot|halt|hibernate|suspend)\b",
    # Elevação de privilégios nunca passa como leitura livre.
    r"\b(sudo|pkexec)\s+",
    # Instalar / desinstalar programas
    r"\bwinget\s+(install|uninstall|upgrade)",
    r"\bchoco\s+(install|uninstall)",
    r"\bpip\s+(install|uninstall)",
    r"\bnpm\s+(install|-g)\b.*--global",
    # Desinstalar pelo painel clássico
    r"appwiz\.cpl",
    r"\buninstall\b",
    # Matar processo de usuário (fechar à força)
    r"stop-process\b",
    r"taskkill\b",
    # Serviços
    r"(start|stop|restart)-service\b",
    r"net\s+(start|stop)\b",
    # Apagar arquivo/pasta pontual FORA das pastas seguras (não-casou com bloqueados)
    r"remove-item\b",
    r"\bdel\b\s+\S",
    r"\brd\b\s",
    r"\brmdir\b",
    # Mudanças de sistema visíveis
    r"set-executionpolicy",
    r"\bsfc\b",
    r"\bdism\b",
    r"ipconfig\s+/(flushdns|release|renew)",
    r"clear-recyclebin",
    # ── Linux (bash): muda o mundo de forma visível; pergunta antes ──
    r"\bdnf5?\s+(install|remove|erase|reinstall|downgrade|autoremove|upgrade)\b",
    r"\byum\s+(install|remove|erase|update|upgrade|autoremove)\b",
    r"\bapt(-get)?\s+(install|remove|purge|autoremove|upgrade|full-upgrade|dist-upgrade)\b",
    r"\bpacman\s+-(S|R|U)\S*\b",
    r"\bzypper\s+(install|remove|update|upgrade|dup)\b",
    r"\brpm\s+-(e|i|U)\b",
    r"\b(snap|flatpak)\s+(install|remove|uninstall|reset|refresh)\b",
    r"\bpip3?\s+(install|uninstall)\b",
    r"\bnpm\s+(install|uninstall)\b[^;\n]*-g\b",
    r"\buninstall\b",
    # Matar processo de usuário
    r"\bkill(all)?\b", r"\bpkill\b",
    # Serviços
    r"\bsystemctl\s+(start|stop|restart|disable|enable|mask|unmask)\b",
    r"\bservice\s+\S+\s+(start|stop|restart)\b",
    # Apagar arquivo/pasta pontual (qualquer rm pergunta antes; os catastróficos
    # já caíram nos bloqueados acima)
    r"\brm\b",
    r"\bshred\b",
    r"\btruncate\b",
    # Contas e permissões de sistema
    r"\b(userdel|groupdel)\b",
    r"\bch(mod|own)\b[^;\n]*\s+/(etc|usr|var|boot|bin|sbin|lib|opt)\b",
    r"\bcrontab\s+-r\b",
    r"\b(timedatectl|hostnamectl|localectl)\s+set-\S+",
)

_RE_CONFIRMAR = tuple(re.compile(p, re.IGNORECASE) for p in _CONFIRMaveis)


def classificar(comando: str) -> str:
    """
    Decide o destino do comando ANTES de qualquer coisa.

    Ordem importa: bloqueado ganha de confirmável, que ganha de livre.
    """
    if not _E_LINUX and _ENERGIA_WINDOWS.search(comando):
        return BLOQUEADO
    for rx in _RE_BLOQUEADOS:
        if rx.search(comando):
            return BLOQUEADO
    for rx in _RE_CONFIRMAR:
        if rx.search(comando):
            return CONFIRMAR
    if _E_LINUX:
        try:
            partes = shlex.split(comando)
        except ValueError:
            partes = []
        if partes:
            prefixo = os.path.basename(partes[0]).lower() in {"sudo", "pkexec"}
            alvo = partes[1:] if prefixo else partes
            if alvo and alvo[0] == "--":
                alvo = alvo[1:]
            if alvo and _precisa_admin_linux(
                    os.path.basename(alvo[0]).lower(), alvo[1:], prefixo):
                return CONFIRMAR
    return LIVRE


# ═════════════════════════════════════════════════════════════════
# CONFIRMAÇÃO PENDENTE
#
# Guarda O COMANDO EXATO que foi recusado. A segunda chamada só passa se o
# comando vier idêntico (normalizado) — assim o modelo não pode recusar um
# `winget install x` e voltar com `Remove-Item` + confirmado=true. Expira.
# ═════════════════════════════════════════════════════════════════

_lock_pendente = threading.Lock()
_pendente: Optional[tuple] = None   # (comando_normalizado, pasta, timestamp)


def _normalizar_para_comparar(cmd: str) -> str:
    return re.sub(r"\s+", " ", (cmd or "").strip()).lower()


def guardar_pendente(comando: str, pasta: str = "") -> None:
    global _pendente
    with _lock_pendente:
        _pendente = (_normalizar_para_comparar(comando), pasta, time.monotonic())


def consumir_pendente(comando: str, pasta: str = "") -> bool:
    """True se há confirmação válida PARA ESTE COMANDO exato."""
    global _pendente
    with _lock_pendente:
        if _pendente is None:
            return False
        cmd_guardado, pasta_guardada, quando = _pendente
        if time.monotonic() - quando > _EXPIRA_CONFIRMACAO:
            _pendente = None
            return False
        if cmd_guardado == _normalizar_para_comparar(comando) and pasta_guardada == pasta:
            _pendente = None
            return True
        return False


def descartar_pendente() -> None:
    global _pendente
    with _lock_pendente:
        _pendente = None


_CMDLET_PS = re.compile(
    r"^(?:New|Set|Add|Get|Remove|Start|Stop|Invoke|Copy|Move|Rename|Test|Out|"
    r"Write|Select|Where|ForEach|Clear|Expand|Compress|Import|Export)-[A-Za-z]+$",
    re.IGNORECASE,
)
_DRIVE_WINDOWS = re.compile(r"^[A-Za-z]:[\\/]")
_SEPARADORES_SHELL = re.compile(r"&&|\|\||[;|\n]")
_PREFIXOS_SHELL = frozenset({"sudo", "pkexec", "env", "time", "nohup", "exec", "command"})
_PROGRAMAS_WINE = frozenset({"wine", "wine64", "winepath", "wineconsole", "wineserver"})
_MSG_WINDOWS_NO_LINUX = (
    "Este PC usa Linux; esse comando roda um programa ou caminho do Windows "
    "que não existe aqui. Refaça a ação com ferramentas de arquivo ou sintaxe "
    "Linux (para PowerShell no Linux, chame pwsh explicitamente)."
)


_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def _trechos_shell(cmd: str) -> list[str]:
    """Separa o comando em ;, &, | e quebra de linha FORA de aspas.

    O corpo de heredoc (<<EOF ... EOF) é dado, não comando: fica de fora.
    """
    trechos: list[str] = []
    atual: list[str] = []
    aspas = ""
    heredocs: list[str] = []
    i = 0
    n = len(cmd)
    while i < n:
        c = cmd[i]
        if aspas:
            if c == "\\" and aspas == '"' and i + 1 < n:
                atual.append(cmd[i:i + 2])
                i += 2
                continue
            if c == aspas:
                aspas = ""
            atual.append(c)
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            atual.append(cmd[i:i + 2])
            i += 2
            continue
        if c in "'\"":
            aspas = c
            atual.append(c)
            i += 1
            continue
        if c in ";&|\n":
            trecho = "".join(atual)
            heredocs.extend(m.group(2) for m in _HEREDOC.finditer(trecho))
            trechos.append(trecho)
            atual = []
            if c == "\n" and heredocs:
                # pula as linhas do corpo até cada delimitador
                while heredocs and i < n:
                    fim = cmd.find("\n", i + 1)
                    linha = cmd[i + 1:fim if fim >= 0 else n]
                    i = fim if fim >= 0 else n
                    if linha.strip() == heredocs[0]:
                        heredocs.pop(0)
            i += 1
            continue
        atual.append(c)
        i += 1
    trechos.append("".join(atual))
    return trechos


def _parece_windows_no_linux(cmd: str) -> bool:
    """True só quando o PROGRAMA executado é do Windows.

    Olha o primeiro programa de cada trecho (separado por ;, &&, || ou |), e
    não a palavra solta: 'dnf install powershell' ou uma URL da Microsoft
    passam; 'New-Item ...', 'powershell.exe ...' ou 'C:\\x' como programa não.
    pwsh/powershell só passam se estiverem instalados aqui.
    """
    import shutil
    for trecho in _trechos_shell(cmd or ""):
        trecho = trecho.strip()
        if not trecho:
            continue
        try:
            partes = shlex.split(trecho)
        except ValueError:
            partes = trecho.split()
        # 'VAR=$(ls C:/.../x.exe)' só guarda texto numa variável: o shlex
        # quebra a substituição em pedaços e o '.exe' parecia o programa.
        if partes and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=\$\(", partes[0]):
            continue
        i = 0
        while i < len(partes) and (
            os.path.basename(partes[i]).lower() in _PREFIXOS_SHELL
            or partes[i].startswith("-")
            or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", partes[i])
        ):
            i += 1
        if i >= len(partes):
            continue
        programa = partes[i]
        base = os.path.basename(programa).lower()
        if _CMDLET_PS.match(programa) or _DRIVE_WINDOWS.match(programa):
            return True
        if base.endswith(".exe") or base in {"cmd", "cmd.exe"}:
            return True
        if base in {"powershell", "pwsh"} and not shutil.which(base):
            return True
        # Caminho do Windows como argumento só denuncia comando de Windows
        # quando o programa não existe aqui ('copy C:\x D:\y'). Programa do
        # Linux recebendo esse texto ('rg "C:\\Users" log') é só busca/dado.
        if base not in _PROGRAMAS_WINE and not shutil.which(programa) and any(
                _DRIVE_WINDOWS.match(p) for p in partes[i + 1:]):
            return True
    return False
_SHELL_ESPECIAL = re.compile(r"[;&|<>`\n]|\$\(")
_INTERPRETADORES = frozenset({
    "bash", "sh", "zsh", "fish", "python", "python3", "perl", "ruby", "node",
    "env", "su", "sudo", "pkexec",
})
_GERENCIADORES = frozenset({"dnf", "dnf5", "apt", "apt-get", "yum", "pacman", "zypper", "snap", "rpm"})
_MUTACOES_PACOTE = frozenset({
    "install", "remove", "erase", "purge", "autoremove", "upgrade",
    "update", "reinstall", "downgrade", "full-upgrade", "dist-upgrade",
    "refresh", "dup",
})
_MUTACOES_SYSTEMCTL = frozenset({
    "start", "stop", "restart", "reload", "enable", "disable", "mask", "unmask",
    "poweroff", "reboot", "halt", "hibernate", "suspend",
})


def _precisa_admin_linux(primeiro: str, argumentos: list[str],
                         prefixo_elevado: bool = False) -> bool:
    subcomando = next((a for a in argumentos if not a.startswith("-")), "").lower()
    mutacao_por_flag = (
        (primeiro == "pacman" and any(a.startswith(("-S", "-R", "-U")) for a in argumentos))
        or (primeiro == "rpm" and any(a in ("-i", "-U", "-e") for a in argumentos))
    )
    return prefixo_elevado or mutacao_por_flag or (
        (primeiro in _GERENCIADORES and subcomando in _MUTACOES_PACOTE)
        or (primeiro == "systemctl" and "--user" not in argumentos
            and subcomando in _MUTACOES_SYSTEMCTL)
        or primeiro in {"shutdown", "reboot", "poweroff", "halt"}
        or (primeiro in {"timedatectl", "hostnamectl", "localectl"}
            and subcomando.startswith("set-"))
    )


def _preparar_linux(cmd: str):
    """Escolhe Bash comum ou autenticação gráfica para um comando administrativo simples."""
    if _parece_windows_no_linux(cmd):
        return None, _MSG_WINDOWS_NO_LINUX
    try:
        partes = shlex.split(cmd)
    except ValueError as e:
        return None, f"Comando incompleto: {e}"
    if not partes:
        return None, "O comando veio vazio."

    primeiro = os.path.basename(partes[0]).lower()
    prefixo_elevado = primeiro in {"sudo", "pkexec"}
    if prefixo_elevado:
        partes = partes[1:]
        if partes and partes[0] == "--":
            partes = partes[1:]
        if not partes or partes[0].startswith("-"):
            return None, "Use um único comando administrativo após sudo, sem opções de sudo."
        primeiro = os.path.basename(partes[0]).lower()

    argumentos = partes[1:]
    requer_admin = _precisa_admin_linux(primeiro, argumentos, prefixo_elevado)
    if not requer_admin:
        return [_SHELL, "-c", cmd], None
    if _SHELL_ESPECIAL.search(cmd) or primeiro in _INTERPRETADORES:
        return None, ("Para autenticação do Linux, envie uma única ação administrativa "
                      "direta, sem encadear comandos nem abrir outro shell.")
    autenticador = shutil.which("pkexec")
    executavel = shutil.which(partes[0])
    if not autenticador or not executavel:
        return None, ("Não encontrei o autenticador gráfico do Linux ou o comando. "
                      "Confira se pkexec e o programa estão instalados.")
    argumentos = [os.path.expanduser(a) if a == "~" or a.startswith("~/") else a
                  for a in argumentos]
    return [autenticador, executavel, *argumentos], None


# ═════════════════════════════════════════════════════════════════
# EXECUÇÃO
#
# Sem timeout: se o Vitor pediu, é pra terminar. O preço disso é um comando
# preso travar a thread da ferramenta para sempre — por isso existe
# cancelar_terminal(), que mata o processo ativo. A Emily roda as ferramentas
# fora do laço de fala, então um comando preso não congela a voz dela; só
# aquela ação fica pendurada até ser cancelada.
# ═════════════════════════════════════════════════════════════════

def _truncar(texto: str, limite: int = MAX_SAIDA) -> str:
    """Compatibilidade: corte de começo+fim, com `limite` em caracteres."""
    import saida_ferramentas
    return saida_ferramentas.truncar_meio((texto or "").strip(),
                                          max(1, limite // saida_ferramentas.BYTES_POR_TOKEN))


_lock_processo = threading.Lock()
_processo_ativo: Optional[subprocess.Popen] = None


def cancelar() -> str:
    """Para os comandos em execução (inclusive os em segundo plano)."""
    import processos
    parados = processos.cancelar_todos()
    if parados:
        _log(f"cancelado pelo Vitor: {parados} processo(s)")
        return "Comando interrompido." if parados == 1 else f"{parados} comandos interrompidos."
    with _lock_processo:
        p = _processo_ativo
    if p is None or p.poll() is not None:
        return "Não tem nenhum comando rodando agora."
    try:
        if _E_LINUX:
            # SIGKILL no GRUPO inteiro: o bash pode ter filhos (instaladores etc.)
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        else:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(p.pid)],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        _log(f"cancelado pelo Vitor: pid {p.pid}")
        return "Comando interrompido."
    except (OSError, ProcessLookupError) as e:
        _log(f"falhou ao cancelar pid {p.pid}: {e}")
        return f"Não consegui matar o processo ({e}). Ele pode ter terminado sozinho."


def tem_pendente(comando: str, pasta: str = "") -> bool:
    """Há uma confirmação guardada para este comando exato (sem consumir)?"""
    with _lock_pendente:
        return bool(_pendente and _pendente[0] == _normalizar_para_comparar(comando)
                    and _pendente[1] == pasta
                    and time.monotonic() - _pendente[2] <= _EXPIRA_CONFIRMACAO)


_TEXTO_CONFIRMAR = (
    "Esse comando precisa da aprovação do Vitor ({motivo}). NÃO execute de novo "
    "ainda. Explique o que ele faz e pergunte se pode. Quando ele confirmar, "
    "chame de novo com o MESMO comando e confirmado=true.")


MSG_REAVALIAR = "Chegou uma nova instrução antes do comando. Reavalie o comando com a mensagem atual."


def executar(comando: str, confirmado: bool = False, entrada: str = "",
             autorizacao_direta: bool = False, cancelar_evento=None, aprovar=None,
             esperar_ms=None, interativo: bool = False, pasta: str = "", ao_resultado=None,
             interromper_espera=None):
    """
    Roda o comando ou explica por que não rodou.

    Quem decide se roda, se pergunta e se vai pra sandbox é o
    permissoes.decidir_comando (modo nas configurações + regras + comandos
    seguros), no desenho do Codex. BLOQUEADO continua bloqueado sempre.

    entrada — texto mandado ao stdin do processo, pra comando que pergunta
    ("continuar? [S/N]"). Nunca senha; admin no Linux usa pkexec.

    aprovar(pedido) -> "sim" | "sempre" | "nao" | "" — pergunta ao Vitor na hora
    (cartão do chat). "" = não deu pra perguntar: cai no vaivém antigo, em que
    o modelo pergunta e repete com confirmado=true.

    autorizacao_direta — sinal interno do executor: dono confirmado, autonomia
    experimental ligada e pedido explícito neste turno. Pula a pergunta, menos
    no modo "sempre perguntar". Nunca libera BLOQUEADO.

    Devolve (texto, ok). ok=False é recusa ou falha.
    """
    import permissoes
    cmd = (comando or "").strip()
    if not cmd:
        return ("O comando veio vazio. Peça ao Vitor o que ele quer executar.", False)

    if pasta:
        from programacao_ambiente import pasta_local
        try:
            pasta = str(pasta_local(pasta))
        except (ValueError, OSError) as exc:
            return str(exc), False

    if _E_LINUX and _parece_windows_no_linux(cmd):
        return (_MSG_WINDOWS_NO_LINUX, False)

    decisao = permissoes.decidir_comando(cmd)

    if decisao.acao == permissoes.PROIBIDO:
        _log(f"BLOQUEADO: {cmd[:120]}")
        descartar_pendente()
        return (
            "Esse comando foi bloqueado pela camada de segurança porque é "
            "irreversível ou pode danificar o sistema (formatação, registro, "
            "boot ou backup). Não existe confirmação que libere "
            "ele. Diga ao Vitor que isso precisa ser feito à mão, e NÃO tente "
            "variações do mesmo comando.",
            False,
        )

    sandbox = decisao.sandbox
    if decisao.acao == permissoes.PERGUNTAR:
        if confirmado and consumir_pendente(cmd, pasta):
            sandbox = False
        elif autorizacao_direta and decisao.modo != "sempre_perguntar":
            # O dono confirmou a intenção na própria ordem e habilitou o modo
            # experimental. Pula somente o vaivém; BLOQUEADO já retornou acima.
            descartar_pendente()
            sandbox = False
            _log(f"autorização direta do dono: {cmd[:120]}")
        else:
            resposta = _perguntar(aprovar, cmd, decisao.motivo, decisao.prefixo, pasta=pasta)
            if resposta == "reavaliar" or (interromper_espera and interromper_espera()):
                descartar_pendente()
                return MSG_REAVALIAR, False
            if resposta == "nao":
                descartar_pendente()
                return ("O Vitor NEGOU este comando. Não tente de novo nem por outro "
                        "caminho; diga que não rodou e pergunte como ele prefere seguir.", False)
            if resposta in ("sim", "sempre", "chat"):
                if resposta == "sempre" and decisao.prefixo:
                    permissoes.lembrar_regra(decisao.prefixo)
                if resposta == "chat":
                    _liberar_no_chat(cmd)
                # Aprovado pra este comando: roda como o Vitor rodaria.
                sandbox = False
            else:
                if confirmado:
                    return (
                        "Não tem confirmação válida para ESTE comando (expirou, já foi "
                        "usada, ou o comando mudou desde a recusa). Refaça a consulta "
                        "ao Vitor: explique de novo e espere ele confirmar antes de "
                        "executar com confirmado=true.",
                        False,
                    )
                guardar_pendente(cmd, pasta)
                _log(f"aguardando confirmação: {cmd[:120]}")
                return (_TEXTO_CONFIRMAR.format(motivo=decisao.motivo) +
                        (f" Pasta: {pasta}." if pasta else ""), False)
    elif confirmado and consumir_pendente(cmd, pasta):
        # Confirmação de uma escalada (falhou dentro da sandbox): roda fora dela.
        sandbox = False

    def rodar(com_sandbox: bool):
        extras = {}
        if interromper_espera:
            if interromper_espera():
                return MSG_REAVALIAR, False
            extras["interromper_espera"] = interromper_espera
        if pasta:
            extras["pasta"] = pasta
        if ao_resultado is not None:
            extras["ao_resultado"] = ao_resultado
        if com_sandbox:
            extras["sandbox"] = True
        if esperar_ms is not None:
            extras["esperar_ms"] = esperar_ms
        if interativo:
            extras["interativo"] = True
        if cancelar_evento is not None:
            if cancelar_evento.is_set():
                return "Comando cancelado antes de iniciar.", False
            extras["cancelar_evento"] = cancelar_evento
        return _rodar_shell(cmd, entrada, **extras)

    texto, ok = rodar(sandbox)
    if ok or not sandbox:
        return texto, ok
    codigo = _codigo_de(texto)
    if not permissoes.parece_negacao_da_sandbox(codigo, texto):
        return texto, ok

    # Escalada, como no Codex (orchestrator.rs): falhou porque a sandbox não
    # deixou escrever. Pergunta se pode rodar fora dela.
    _log(f"sandbox negou: {cmd[:120]}")
    motivo = ("a sandbox impediu: ele precisa escrever fora das pastas liberadas "
              "(Emily, Downloads e temporárias)")
    resposta = _perguntar(aprovar, cmd, motivo, decisao.prefixo, escalada=True, pasta=pasta)
    if resposta == "reavaliar" or (interromper_espera and interromper_espera()):
        return MSG_REAVALIAR, False
    if resposta == "nao":
        return (texto + "\n\nO Vitor NÃO autorizou rodar fora da sandbox. Diga que não "
                "deu e pergunte como ele prefere seguir.", False)
    if resposta in ("sim", "sempre", "chat"):
        if resposta == "sempre" and decisao.prefixo:
            permissoes.lembrar_regra(decisao.prefixo)
        if resposta == "chat":
            _liberar_no_chat(cmd)
        return rodar(False)
    guardar_pendente(cmd, pasta)
    return (texto + "\n\nA sandbox impediu este comando de escrever fora das pastas "
            "liberadas. Ele pode ter feito parte do trabalho. Explique ao Vitor e, se "
            "ele autorizar, repita o MESMO comando com confirmado=true para rodar fora "
            "da sandbox.", False)


def _codigo_de(texto: str):
    m = re.match(r"Código de saída: (-?\d+)", texto or "")
    return int(m.group(1)) if m else None


def _perguntar(aprovar, cmd: str, motivo: str, prefixo, escalada: bool = False,
               pasta: str = "") -> str:
    if not callable(aprovar):
        return ""
    import permissoes
    no_chat = permissoes.prefixo_para_chat(cmd) if permissoes.chat_atual() else None
    try:
        resposta = aprovar({
            "tipo": "terminal", "titulo": ("Rodar fora da sandbox?" if escalada
                                           else "Permitir este comando?"),
            "detalhe": cmd + (f"\nPasta: {pasta}" if pasta else ""), "motivo": motivo,
            "sempre": " ".join(prefixo) if prefixo else "",
            "chat": ("Neste chat: " + " ".join(no_chat)) if no_chat else "",
        })
    except Exception as e:  # noqa: BLE001 - sem cartão, vale o vaivém antigo
        _log(f"não consegui perguntar: {e}")
        return ""
    return resposta if resposta in ("sim", "sempre", "nao", "chat", "reavaliar") else ""


def _liberar_no_chat(cmd: str) -> None:
    import permissoes
    prefixo = permissoes.prefixo_para_chat(cmd)
    if prefixo:
        permissoes.conceder_no_chat("comando", list(prefixo))


def _rodar_shell(cmd: str, entrada: str = "", cancelar_evento=None, sandbox: bool = False,
                esperar_ms=None, interativo: bool = False, pasta: str = "", ao_resultado=None,
                interromper_espera=None):
    _log(f"executando{' na sandbox' if sandbox else ''}: {cmd[:120]}")

    if _E_LINUX:
        # O pkexec mostra a autorização nativa do desktop quando a ação
        # precisa de privilégios. Nunca pedimos ou guardamos senha no chat.
        argv, erro = _preparar_linux(cmd)
        if erro:
            return (erro, False)
        if sandbox:
            import permissoes
            argv = permissoes.argv_sandbox(argv)
    else:
        # -NonInteractive continua: o POWERSHELL HOST é quem não pode pedir nada
        # (senão fica esperando pra sempre). O programa DENTRO do comando pode
        # perguntar via stdin — isso é alimentado por 'entrada'.
        argv = [_POWERSHELL, "-NoProfile", "-NonInteractive", "-Command"]
        if entrada:
            argv.append(f"{cmd}\n$resp = [Console]::In.ReadToEnd()")
        else:
            argv.append(cmd)

    # Roda pelo gerenciador de processos (processos.py, unified exec do
    # Codex): espera até esperar_ms; se não terminou, devolve a saída até
    # agora e um sessao_id, e o comando continua em segundo plano.
    import processos
    global _processo_ativo
    popen_atual = []

    def ao_iniciar(popen):
        # O processo em primeiro plano continua visível em _processo_ativo
        # (cancelar_terminal e o agente visual dependem disso).
        global _processo_ativo
        popen_atual.append(popen)
        with _lock_processo:
            _processo_ativo = popen

    try:
        texto, ok, terminou, codigo = processos.rodar(
            argv, cmd, esperar_ms=esperar_ms, cancelar=cancelar_evento, entrada=entrada,
            ao_iniciar=ao_iniciar, interativo=interativo, cwd=pasta or None,
            ao_resultado=ao_resultado,
            **({"interromper_espera": interromper_espera} if interromper_espera else {}))
    except FileNotFoundError:
        return (f"{argv[0]} não foi encontrado nesta máquina.", False)
    except OSError as e:
        return (f"Falha ao iniciar o shell: {e}", False)
    finally:
        with _lock_processo:
            if popen_atual and _processo_ativo is popen_atual[0]:
                _processo_ativo = None
    if not terminou:
        return (texto, True)
    if cancelar_evento is not None and cancelar_evento.is_set():
        return ("Comando cancelado.\n" + texto, False)
    if _E_LINUX and os.path.basename(argv[0]) == "pkexec" and codigo != 0:
        erro_lower = texto.lower()
        if "must be setuid root" in erro_lower or "no authentication agent" in erro_lower:
            return ("A autenticação administrativa do Linux não está disponível "
                    "nesta sessão. A ação não foi executada. Verifique o pkexec "
                    "e o agente de autenticação do ambiente gráfico.", False)
        if codigo == 126:
            return ("A autenticação do sistema foi cancelada ou negada; "
                    "a ação não foi executada.", False)
    return (texto, ok)
