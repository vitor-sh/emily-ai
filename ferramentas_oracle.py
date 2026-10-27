"""Ferramentas para ver e operar a Oracle (o servidor da Emily na nuvem).

Quando o Vitor fala "nuvem" quase sempre é isto. O Arquivo da Emily (Emily
Cloud, o disco de arquivos) é outro domínio, "nuvem", e só entra quando o
assunto são arquivos guardados.

Tudo passa por SSH com a chave que a publicação já usa. O `-F /dev/null` ignora
a config global do ssh, que já quebrou aqui por permissão de arquivo do
sistema ("Bad owner or permissions") e derrubava todo comando.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Optional, Tuple

HOST = os.getenv("EMILY_ORACLE_HOST", "ubuntu@163.176.97.174")
CHAVE = Path.home() / ".ssh" / "emily-oracle-ed25519"
PUBLICADO = Path.home() / ".config" / "emily-cloud-oracle" / "runtime-published.txt"
REMOTO = "/home/ubuntu/emily-runtime-cloud"

# Só estes serviços podem ser lidos ou reiniciados. Nome que vem do modelo
# nunca vai direto pro comando.
SERVICOS = {
    "emily-cloud": "pesquisa e Discord permanentes",
    "emily-relay": "ponte do Android e atualizações",
}

_SEGREDO = re.compile(
    r"(?i)((?:authorization|token|key|senha)[\"':= ]+(?:bearer\s+)?|bearer\s+)[^\s\"',]+")

_SCRIPT_STATUS = (
    "for s in " + " ".join(SERVICOS) + "; do echo \"servico $s $(systemctl is-active $s)\"; done; "
    "echo \"release $(basename \"$(readlink -f " + REMOTO + "/current)\")\"; "
    "echo \"uptime $(uptime -p)\"; "
    "echo \"carga $(cut -d' ' -f1-3 /proc/loadavg)\"; "
    "echo \"disco $(df -h / | tail -1 | awk '{print $3\" de \"$2\" usados (\"$5\")\"}')\"; "
    "echo \"memoria $(free -h | awk '/Mem/ {print $3\" de \"$2\" usados\"}')\""
)


def _comando_ssh(remoto: str) -> list:
    return ["ssh", "-F", "/dev/null", "-4", "-i", str(CHAVE),
            "-o", "IPQoS=none", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3",
            HOST, remoto]


def _ssh(remoto: str, timeout: int = 30) -> Tuple[int, str]:
    """(código, saída). Código -1 quando nem chegou a rodar."""
    if not CHAVE.is_file():
        return -1, "A chave de acesso à Oracle não está neste PC."
    try:
        r = subprocess.run(_comando_ssh(remoto), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return -1, "A Oracle não respondeu a tempo."
    except OSError as e:
        return -1, f"Não consegui rodar o ssh ({type(e).__name__})."
    saida = (r.stdout or "").strip()
    if r.returncode and not saida:
        saida = (r.stderr or "").strip()[-300:]
    return r.returncode, saida


def _limpar(texto: str) -> str:
    return _SEGREDO.sub(lambda m: m.group(1) + "<oculto>", texto)


def _servico_valido(nome: str) -> Optional[str]:
    nome = str(nome or "").strip().lower()
    nome = nome[:-len(".service")] if nome.endswith(".service") else nome
    return nome if nome in SERVICOS else None


def _publicado_local() -> str:
    try:
        return PUBLICADO.read_text().strip()
    except OSError:
        return ""


def formatar_status(saida: str, local: str = "") -> Tuple[bool, str]:
    """Transforma a saída do script de status em texto legível."""
    campos = {}
    servicos = []
    for linha in saida.splitlines():
        partes = linha.split(" ", 2)
        if partes[0] == "servico" and len(partes) == 3:
            servicos.append((partes[1], partes[2].strip()))
        elif len(partes) >= 2:
            campos[partes[0]] = linha.split(" ", 1)[1].strip()
    linhas = ["Oracle no ar."]
    for nome, estado in servicos:
        linhas.append(f"- {nome} ({SERVICOS.get(nome, '')}): {estado}")
    for rotulo, chave in (("Ligada", "uptime"), ("Carga", "carga"),
                          ("Disco", "disco"), ("Memória", "memoria")):
        if campos.get(chave):
            linhas.append(f"- {rotulo}: {campos[chave]}")
    remoto = campos.get("release", "")
    if remoto:
        if local and remoto == local:
            linhas.append(f"- Código na Oracle: {remoto}, igual ao último publicado deste PC.")
        elif local:
            linhas.append(f"- Código na Oracle: {remoto}; último publicado daqui: {local}. Diferem.")
        else:
            linhas.append(f"- Código na Oracle: {remoto}.")
    inativos = [n for n, e in servicos if e != "active"]
    if inativos:
        linhas.append("Atenção, parados: " + ", ".join(inativos) + ".")
    return not inativos, "\n".join(linhas)


def status() -> Tuple[bool, str]:
    codigo, saida = _ssh(_SCRIPT_STATUS)
    if codigo != 0:
        return False, f"Não consegui falar com a Oracle: {saida or 'sem resposta'}"
    return formatar_status(saida, _publicado_local())


def logs(servico: str, linhas: int = 40) -> Tuple[bool, str]:
    nome = _servico_valido(servico)
    if not nome:
        return False, f"Serviço desconhecido. Os que eu conheço: {', '.join(SERVICOS)}."
    try:
        n = max(1, min(int(linhas), 200))
    except (TypeError, ValueError):
        n = 40
    codigo, saida = _ssh(f"sudo -n journalctl -u {nome} -n {n} --no-pager -o short-iso")
    if codigo != 0:
        return False, f"Não consegui ler o log: {saida or 'sem resposta'}"
    return True, _limpar(saida)[-6000:] or "Log vazio."


EVENTOS_DIR = "/home/ubuntu/emily-relay/data/diagnostics"


def eventos_android(linhas: int = 80, tipo: str = "") -> Tuple[bool, str]:
    """Últimas linhas do log de eventos que o app mandou pro relay (todos os aparelhos).

    Só rótulos e estados, sem texto de mensagem. `tipo` filtra (ex.: bolha, passo).
    """
    try:
        n = max(1, min(int(linhas), 400))
    except (TypeError, ValueError):
        n = 80
    filtro = str(tipo or "").strip()
    if filtro and not re.fullmatch(r"[A-Za-z0-9_]{1,40}", filtro):
        return False, "Tipo de evento inválido."
    grep = f" | grep -F '\"tipo\":\"{filtro}\"'" if filtro else ""
    codigo, saida = _ssh(
        f"cd {EVENTOS_DIR} 2>/dev/null || {{ echo SEM_LOG; exit 0; }}; "
        f"for d in */; do d=${{d%/}}; echo \"== aparelho $d\"; "
        f"cat \"$d/eventos.1.jsonl\" \"$d/eventos.jsonl\" 2>/dev/null{grep} | tail -n {n}; done")
    if codigo != 0:
        return False, f"Não consegui ler os eventos: {saida or 'sem resposta'}"
    if not saida or saida.strip() == "SEM_LOG":
        return True, "O celular ainda não mandou nenhum evento pra Oracle."
    return True, _limpar(saida)[-12000:]


def reiniciar(servico: str) -> Tuple[bool, str]:
    nome = _servico_valido(servico)
    if not nome:
        return False, f"Serviço desconhecido. Os que eu conheço: {', '.join(SERVICOS)}."
    codigo, saida = _ssh(
        f"sudo -n systemctl restart {nome} && sleep 4 && systemctl is-active {nome}", timeout=60)
    if codigo != 0:
        return False, f"O restart de {nome} falhou: {saida or 'sem resposta'}"
    estado = saida.splitlines()[-1] if saida else "?"
    return estado == "active", f"{nome} reiniciado; estado agora: {estado}."


def registrar_tudo(registrar, Ferramenta, consulta, recusa, ResultadoFerramenta) -> int:
    """Registra as ferramentas do domínio oracle. Devolve quantas entraram."""

    def como_resultado(par, mudou=False):
        ok, texto = par
        if not ok and not mudou:
            return recusa(texto)
        return ResultadoFerramenta(texto=texto, ok=ok, mudou=mudou)

    registrar(Ferramenta(
        nome="oracle_status", grupo="oracle", somente_leitura=True, paralelizavel=True,
        descricao=(
            "Vê como está a Oracle, o servidor da Emily na nuvem: se os serviços estão no ar, "
            "há quanto tempo está ligada, carga, disco, memória e qual versão do código roda lá. "
            "Quando o Vitor fala 'a nuvem' sem falar de arquivos, é isto. Arquivos guardados "
            "no disco da Emily são outro domínio (nuvem_*)."),
        propriedades={}, executar=lambda: como_resultado(status()),
    ))
    registrar(Ferramenta(
        nome="oracle_logs", grupo="oracle", somente_leitura=True, paralelizavel=True,
        descricao=("Lê as últimas linhas do log de um serviço da Oracle (emily-cloud ou emily-relay) "
                   "para achar a causa de um erro. Segredos saem ocultos."),
        propriedades={
            "servico": {"type": "string", "enum": sorted(SERVICOS)},
            "linhas": {"type": "integer", "description": "Quantas linhas (1 a 200, padrão 40)."},
        },
        obrigatorios=["servico"],
        executar=lambda servico, linhas=40: como_resultado(logs(servico, linhas)),
    ))
    registrar(Ferramenta(
        nome="oracle_eventos_android", grupo="oracle", somente_leitura=True, paralelizavel=True,
        descricao=("Lê o log de eventos que o app Android mandou pra Oracle: o que o chat recebeu "
                   "e o que a tela mostrou ou escondeu (bolha de trabalho, passos, stream, turnos). "
                   "Use pra depurar o app sem print do Vitor. Não tem texto de mensagem."),
        propriedades={
            "linhas": {"type": "integer", "description": "Quantas linhas por aparelho (1 a 400, padrão 80)."},
            "tipo": {"type": "string", "description": "Filtra por tipo de evento (bolha, passo, stream, turno_inicio, turno_fim). Vazio = todos."},
        },
        executar=lambda linhas=80, tipo="": como_resultado(eventos_android(linhas, tipo)),
    ))
    registrar(Ferramenta(
        nome="oracle_reiniciar", grupo="oracle",
        descricao=("Reinicia um serviço da Oracle (emily-cloud ou emily-relay). Só quando o Vitor pedir "
                   "isso de forma explícita: reiniciar o relay derruba por instantes a ponte do Android. "
                   "Confira o resultado com oracle_status depois."),
        propriedades={"servico": {"type": "string", "enum": sorted(SERVICOS)}},
        obrigatorios=["servico"],
        executar=lambda servico: como_resultado(reiniciar(servico), mudou=True),
    ))
    return 3
