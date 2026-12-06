"""
processos.py — comandos longos que continuam rodando enquanto a Emily conversa.

Por que esse arquivo existe
───────────────────────────
O executar_terminal esperava o comando terminar. Um build, um download ou um
servidor deixava a ferramenta pendurada, e o laço inteiro esperando junto; a
única saída era cancelar_terminal, que matava tudo e perdia a saída.

O desenho é o do unified exec do Codex (core/src/unified_exec/):

  - o comando roda e a ferramenta espera até `esperar_ms` (padrão 10 s,
    entre 250 ms e 30 s);
  - terminou nesse tempo: volta como antes (código, tempo, saída);
  - não terminou: volta a saída até agora e um `sessao_id`. Depois o modelo
    usa processo_ler(sessao_id) para acompanhar, mandar texto ao stdin
    ("s", Ctrl-C) ou parar.

Constantes iguais às do Codex: MIN_YIELD 250 ms, MAX_YIELD 30 s, leitura
vazia espera pelo menos 5 s (evita o modelo consultar sem parar), no máximo 64
processos, e a poda protege os 8 usados mais recentemente. A saída fica num
buffer começo+fim de 1 MiB (saida_ferramentas.CabecaCauda) e só o trecho NOVO
volta em cada leitura.
"""

from __future__ import annotations

import os
import random
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

import saida_ferramentas

ESPERA_PADRAO_MS = 10_000
ESPERA_MIN_MS = 250
ESPERA_MAX_MS = 30_000
LEITURA_VAZIA_MIN_MS = 5_000
LEITURA_VAZIA_MAX_MS = 300_000
MAX_PROCESSOS = 64
PROTEGIDOS_RECENTES = 8
BUFFER_BYTES = 1 << 20
# Comando que ninguém mais consulta não fica vivo para sempre.
VIDA_MAXIMA_S = 6 * 3600

_E_LINUX = os.name == "posix"
_lock = threading.Lock()


def _log(msg: str) -> None:
    print(f"[PROCESSOS] {msg}")


def _limitar(valor, minimo: int, maximo: int, padrao: int) -> int:
    try:
        valor = int(valor)
    except (TypeError, ValueError):
        valor = padrao
    return max(minimo, min(maximo, valor))


@dataclass
class Processo:
    ident: int
    comando: str
    popen: subprocess.Popen
    inicio: float = field(default_factory=time.monotonic)
    ultimo_uso: float = field(default_factory=time.monotonic)
    buffer: saida_ferramentas.CabecaCauda = field(
        default_factory=lambda: saida_ferramentas.CabecaCauda(BUFFER_BYTES))
    # Quanto do fluxo total já foi devolvido ao modelo.
    total_bytes: int = 0
    entregue_bytes: int = 0
    # O trecho ainda não entregue também é começo+fim: numa saída enorme o
    # modelo vê o início e o erro do final, não só o final.
    novo: saida_ferramentas.CabecaCauda = field(
        default_factory=lambda: saida_ferramentas.CabecaCauda(BUFFER_BYTES))
    evento: threading.Event = field(default_factory=threading.Event)
    fim: threading.Event = field(default_factory=threading.Event)
    lendo: bool = False
    # Lado mestre do pseudo-terminal (modo interativo). None = pipes comuns.
    mestre: Optional[int] = None
    ao_resultado: Optional[Callable[[int], None]] = None
    cancelamento: Optional[threading.Event] = None
    interrompido: bool = False

    @property
    def terminou(self) -> bool:
        return self.fim.is_set()

    def codigo(self) -> Optional[int]:
        return self.popen.poll()


_processos: Dict[int, Processo] = {}


def _ler_saida(proc: Processo) -> None:
    """Thread: copia stdout+stderr para o buffer e marca o trecho novo."""
    fd = proc.mestre if proc.mestre is not None else proc.popen.stdout.fileno()
    try:
        while True:
            dados = os.read(fd, 8192)
            if not dados:
                break
            with _lock:
                proc.buffer.escrever(dados)
                proc.total_bytes += len(dados)
                proc.novo.escrever(dados)
            proc.evento.set()
    except (OSError, ValueError):
        pass
    finally:
        proc.popen.wait()
        if proc.mestre is not None:
            try:
                os.close(proc.mestre)
            except OSError:
                pass
        proc.fim.set()
        proc.evento.set()


def _novo_id() -> int:
    while True:
        ident = random.randint(1000, 99_999)
        if ident not in _processos:
            return ident


def _podar() -> None:
    """Abaixo do limite: tira primeiro os terminados mais antigos, depois os parados."""
    agora = time.monotonic()
    for ident, p in list(_processos.items()):
        if p.terminou and agora - p.ultimo_uso > 3600:
            _processos.pop(ident, None)
        elif not p.terminou and agora - p.inicio > VIDA_MAXIMA_S:
            _matar(p)
    if len(_processos) < MAX_PROCESSOS:
        return
    recentes = sorted(_processos.values(), key=lambda p: p.ultimo_uso, reverse=True)
    protegidos = {p.ident for p in recentes[:PROTEGIDOS_RECENTES]}
    candidatos = sorted((p for p in _processos.values()
                         if p.ident not in protegidos and not p.lendo),
                        key=lambda p: (not p.terminou, p.ultimo_uso))
    if candidatos:
        alvo = candidatos[0]
        if not alvo.terminou:
            _matar(alvo)
        _processos.pop(alvo.ident, None)
        _log(f"podei a sessão {alvo.ident} ({alvo.comando[:60]})")


def _matar(p: Processo, forte: bool = False) -> None:
    p.interrompido = True
    if p.popen.poll() is not None:
        return
    try:
        if _E_LINUX:
            os.killpg(os.getpgid(p.popen.pid), signal.SIGKILL if forte else signal.SIGTERM)
        else:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.popen.pid)],
                           capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (ProcessLookupError, OSError):
        pass


COLUNAS_PTY, LINHAS_PTY = 120, 40


def _abrir_pty():
    """(mestre, escravo) com tamanho de janela fixo, para o programa desenhar."""
    import fcntl
    import pty
    import struct
    import termios
    mestre, escravo = pty.openpty()
    fcntl.ioctl(escravo, termios.TIOCSWINSZ, struct.pack("HHHH", LINHAS_PTY, COLUNAS_PTY, 0, 0))
    return mestre, escravo


def iniciar(argv: List[str], comando: str, cwd: Optional[str] = None,
            interativo: bool = False, com_entrada: bool = False) -> Processo:
    """
    interativo=True roda num pseudo-terminal (como o tty do unified exec do
    Codex): para programa que exige terminal de verdade — menu de instalador,
    ssh pedindo confirmação, top, um REPL. A saída é limpa dos códigos de
    controle antes de ir pro modelo.
    """
    extra = {"start_new_session": True} if _E_LINUX else {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    mestre = None
    if interativo and _E_LINUX:
        mestre, escravo = _abrir_pty()
        env = saida_ferramentas.ambiente_limpo()
        # Programa interativo precisa saber desenhar: terminal "dumb" quebra
        # menus. As cores saem na limpeza, então ficam permitidas aqui.
        env.update(TERM="xterm-256color", COLUMNS=str(COLUNAS_PTY), LINES=str(LINHAS_PTY))
        env.pop("NO_COLOR", None)
        try:
            popen = subprocess.Popen(argv, cwd=cwd or None, env=env, stdin=escravo,
                                     stdout=escravo, stderr=escravo, **extra)
        finally:
            os.close(escravo)
    else:
        # Sem terminal, a entrada fica FECHADA, como no Codex (pipe_stdin: false):
        # com um pipe aberto, ferramentas como `rg padrão` (sem pasta) ficam
        # esperando ler a entrada e o comando trava. Quem precisa responder a
        # perguntas usa interativo=true (PTY) ou o parâmetro 'entrada'.
        popen = subprocess.Popen(argv, cwd=cwd or None, env=saida_ferramentas.ambiente_limpo(),
                                 stdin=subprocess.PIPE if com_entrada else subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **extra)
    with _lock:
        _podar()
        proc = Processo(_novo_id(), comando, popen, mestre=mestre)
        _processos[proc.ident] = proc
    threading.Thread(target=_ler_saida, args=(proc,), daemon=True,
                     name=f"processo-{proc.ident}").start()
    return proc


def _coletar(proc: Processo, esperar_ms: int, cancelar=None, interromper_espera=None) -> None:
    """Espera até terminar, até o prazo, ou até um cancelamento."""
    prazo = time.monotonic() + esperar_ms / 1000
    while not proc.fim.is_set():
        resto = prazo - time.monotonic()
        if resto <= 0:
            break
        if cancelar is not None and cancelar.is_set():
            _matar(proc, forte=True)
            proc.fim.wait(2)
            break
        if interromper_espera and interromper_espera():
            break
        proc.evento.wait(min(0.2, resto))
        proc.evento.clear()
    if proc.fim.is_set():
        # Saída que chegou junto do fim (o Codex dá uma pequena folga igual).
        time.sleep(0.05)


_ANSI = __import__("re").compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"      # CSI: cor, cursor, limpar tela
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC: título da janela
    r"|\x1b[()][0-9A-Za-z]|\x1b[=>78NOM]")


def limpar_terminal(texto: str) -> str:
    """
    Tira os códigos de controle de um pseudo-terminal e resolve o \r.

    Barra de progresso redesenha a mesma linha com \r: fica só o último
    estado de cada linha, que é o que uma pessoa veria.
    """
    texto = _ANSI.sub("", texto or "").replace("\r\n", "\n")
    linhas = []
    for linha in texto.split("\n"):
        if "\r" in linha:
            linha = [parte for parte in linha.split("\r") if parte][-1:] or [""]
            linha = linha[0]
        linhas.append("".join(c for c in linha if c == "\t" or c >= " " or c == "\x08").replace("\x08", ""))
    return "\n".join(linhas)


def _trecho_novo(proc: Processo) -> str:
    with _lock:
        texto = proc.novo.texto() if len(proc.novo) else ""
        proc.novo = saida_ferramentas.CabecaCauda(BUFFER_BYTES)
        proc.entregue_bytes = proc.total_bytes
    return limpar_terminal(texto) if proc.mestre is not None else texto


def relatorio(proc: Processo, segundos: float, limite_tokens: int = saida_ferramentas.LIMITE_TOKENS) -> str:
    """Resultado no formato fixo: com código se terminou, com sessão se não."""
    codigo = proc.codigo() if proc.fim.is_set() else None
    corpo = _trecho_novo(proc).strip()
    linhas = []
    if codigo is not None:
        linhas.append(f"Código de saída: {codigo}")
    else:
        linhas.append(f"Processo ainda rodando, sessao_id: {proc.ident}")
    linhas.append(f"Tempo: {max(0.0, segundos):.2f} s")
    if not corpo:
        corpo = ("(o comando terminou sem imprimir nada)" if codigo is not None
                 else "(sem saída nova até agora)")
    reserva = saida_ferramentas.tokens_aproximados("\n".join(linhas)) + 8
    corpo = saida_ferramentas.truncar_meio(corpo, max(256, limite_tokens - reserva))
    texto = "\n".join(linhas) + "\nSaída:\n" + corpo
    if codigo is None:
        texto += ("\n\nO comando continua em segundo plano. Use processo_ler com esse "
                  "sessao_id para acompanhar, responder ao que ele perguntar ou parar. "
                  "Não diga que terminou.")
    return texto


def _notificar_resultado(proc: Processo, codigo: Optional[int]) -> None:
    with _lock:
        callback, proc.ao_resultado = proc.ao_resultado, None
    if (callback is not None and codigo is not None and not proc.interrompido
            and not (proc.cancelamento is not None and proc.cancelamento.is_set())):
        callback(codigo)


def rodar(argv: List[str], comando: str, esperar_ms=None, cancelar=None,
          entrada: str = "", cwd: Optional[str] = None, ao_iniciar=None,
          interativo: bool = False, ao_resultado=None, interromper_espera=None):
    """Inicia e espera até esperar_ms. Devolve (texto, ok, terminou, codigo)."""
    esperar_ms = _limitar(esperar_ms, ESPERA_MIN_MS, ESPERA_MAX_MS, ESPERA_PADRAO_MS)
    inicio = time.monotonic()
    proc = iniciar(argv, comando, cwd, interativo=interativo, com_entrada=bool(entrada))
    proc.ao_resultado = ao_resultado
    proc.cancelamento = cancelar
    if callable(ao_iniciar):
        ao_iniciar(proc.popen)
    if entrada:
        # No terminal interativo a entrada é digitada e o programa segue vivo;
        # nos pipes, a entrada fecha o stdin (o programa vê fim de arquivo).
        escrever(proc, entrada if entrada.endswith("\n") else entrada + "\n",
                 fechar=not interativo)
    proc.lendo = True
    try:
        _coletar(proc, esperar_ms, cancelar, interromper_espera)
    finally:
        proc.lendo = False
        proc.ultimo_uso = time.monotonic()
    terminou = proc.terminou
    codigo = proc.codigo() if terminou else None
    texto = relatorio(proc, time.monotonic() - inicio)
    if terminou:
        _notificar_resultado(proc, codigo)
        with _lock:
            _processos.pop(proc.ident, None)
    return texto, (codigo == 0) if terminou else True, terminou, codigo


def escrever(proc: Processo, texto: str, fechar: bool = False) -> bool:
    if proc.popen.poll() is not None:
        return False
    if proc.mestre is not None:
        try:
            os.write(proc.mestre, texto.encode("utf-8") + (b"\x04" if fechar else b""))
            return True
        except OSError:
            return False
    if proc.popen.stdin is None:
        return False
    try:
        proc.popen.stdin.write(texto.encode("utf-8"))
        proc.popen.stdin.flush()
        if fechar:
            proc.popen.stdin.close()
        return True
    except (BrokenPipeError, OSError, ValueError):
        return False


# Teclas que o modelo pode mandar pelo nome, como o "\u0003" do Codex.
_TECLAS = {"ctrl-c": "\x03", "ctrl-d": "\x04", "enter": "\r", "esc": "\x1b",
           "tab": "\t", "cima": "\x1b[A", "baixo": "\x1b[B", "direita": "\x1b[C",
           "esquerda": "\x1b[D", "espaco": " ", "q": "q"}


def ler(sessao_id, enviar: str = "", esperar_ms=None, parar: bool = False, interromper_espera=None) -> tuple:
    """Acompanha um processo em segundo plano. Devolve (texto, ok)."""
    try:
        ident = int(sessao_id)
    except (TypeError, ValueError):
        return ("sessao_id inválido.", False)
    with _lock:
        proc = _processos.get(ident)
    if proc is None:
        return (f"Não existe processo com sessao_id {sessao_id} (já terminou e foi lido, "
                "ou foi encerrado).", False)
    inicio = time.monotonic()
    proc.ultimo_uso = inicio
    if parar:
        _matar(proc)
        if not proc.fim.wait(3):
            _matar(proc, forte=True)
            proc.fim.wait(2)
        texto = relatorio(proc, time.monotonic() - proc.inicio)
        with _lock:
            _processos.pop(ident, None)
        return ("Processo encerrado a pedido.\n" + texto, True)
    if enviar:
        tecla = _TECLAS.get(enviar.strip().lower())
        if tecla == "\r" and proc.mestre is None:
            tecla = "\n"
        if tecla == "\x03":
            proc.interrompido = True
        if tecla == "\x03" and _E_LINUX and proc.mestre is None:
            try:
                os.killpg(os.getpgid(proc.popen.pid), signal.SIGINT)
            except (ProcessLookupError, OSError):
                pass
        # Resposta digitada ("s", "n", um nome) vai com Enter, como quem digita.
        elif proc.mestre is None and proc.popen.stdin is None:
            return ("Este comando não está num terminal interativo, então não recebe "
                    "texto. Para programa que faz perguntas, rode de novo com "
                    "interativo=true e responda com processo_ler.\n"
                    + relatorio(proc, time.monotonic() - proc.inicio), False)
        elif not escrever(proc, tecla or (enviar if enviar.endswith(("\n", "\r"))
                                          else enviar + ("\r" if proc.mestre is not None else "\n"))):
            return ("Não consegui escrever: o processo já fechou a entrada.\n"
                    + relatorio(proc, time.monotonic() - proc.inicio), False)
        padrao = 250
        esperar_ms = _limitar(esperar_ms, ESPERA_MIN_MS, ESPERA_MAX_MS, padrao)
    else:
        esperar_ms = _limitar(esperar_ms, LEITURA_VAZIA_MIN_MS, LEITURA_VAZIA_MAX_MS,
                              LEITURA_VAZIA_MIN_MS)
    proc.lendo = True
    try:
        _coletar(proc, esperar_ms, interromper_espera=interromper_espera)
    finally:
        proc.lendo = False
        proc.ultimo_uso = time.monotonic()
    texto = relatorio(proc, time.monotonic() - proc.inicio)
    if proc.terminou:
        codigo = proc.codigo()
        _notificar_resultado(proc, codigo)
        with _lock:
            _processos.pop(ident, None)
            _ultimos_comandos[str(ident)] = proc.comando
            if len(_ultimos_comandos) > 200:
                _ultimos_comandos.clear()
        return (texto, codigo == 0)
    return (texto, True)


def comando_de(sessao_id) -> str:
    """O comando de uma sessão (mesmo depois de terminar, enquanto está na tabela)."""
    try:
        proc = _processos.get(int(sessao_id))
    except (TypeError, ValueError):
        return ""
    if proc is not None:
        return proc.comando
    return _ultimos_comandos.get(str(sessao_id), "")


_ultimos_comandos: Dict[str, str] = {}


def listar() -> str:
    with _lock:
        itens = list(_processos.values())
    if not itens:
        return "Nenhum processo em segundo plano."
    agora = time.monotonic()
    linhas = []
    for p in sorted(itens, key=lambda x: x.inicio):
        estado = f"terminou (código {p.codigo()})" if p.fim.is_set() else "rodando"
        linhas.append(f"- {p.ident}: {p.comando[:100]} — {estado}, há {agora - p.inicio:.0f} s")
    return "\n".join(linhas)


def cancelar_todos() -> int:
    """Usado pelo cancelar_terminal: para tudo que está rodando."""
    with _lock:
        itens = [p for p in _processos.values() if not p.fim.is_set()]
    for p in itens:
        _matar(p, forte=True)
    return len(itens)
