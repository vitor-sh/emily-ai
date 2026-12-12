"""Ajustes do aplicativo: aparência, caixa de texto, notificações, início
com o Windows, dados guardados e uso de tokens.

Tudo aqui é local deste PC (nada entra na sincronização de preferências) e
falha de forma silenciosa: um ajuste que não carrega volta ao padrão, nunca
derruba a tela de configurações.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, Tuple

from emily_paths import pasta_dados

ACENTOS = ("", "rosa", "vermelho", "roxo", "azul", "verde", "ambar")
FONTES_CHAT = ("padrao", "serifa", "mono")


# O validador devolve o valor normalizado ou levanta ValueError; assim a tela
# nunca grava algo que a interface não sabe ler.
def _bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    raise ValueError("esperava ligado/desligado")


def _faixa(minimo: float, maximo: float, passo: float = 0.5) -> Callable[[Any], float]:
    def validar(v: Any) -> float:
        if isinstance(v, bool):
            raise ValueError("esperava número")
        n = float(v)
        if not minimo <= n <= maximo:
            raise ValueError(f"fora de {minimo} a {maximo}")
        n = round(round(n / passo) * passo, 2)
        return int(n) if n == int(n) else n
    return validar


def _opcao(*opcoes: Any) -> Callable[[Any], Any]:
    def validar(v: Any) -> Any:
        if isinstance(v, bool) or v not in opcoes:
            raise ValueError("opção desconhecida")
        return v
    return validar


# Atalhos que a tela deixa trocar. Combinações no formato "Ctrl+Shift+K".
ATALHOS_IDS = frozenset({"nova_conversa", "inicio", "barra_lateral", "buscar", "code",
                         "config", "cloud", "musica_play", "musica_proxima", "musica_anterior"})
_COMBO = re.compile(r"^(Ctrl\+)?(Alt\+)?(Shift\+)?([A-Z0-9]|F([1-9]|1[0-2])|Espaço|Arrow(Up|Down|Left|Right)|[,.;/\\\[\]'`=-])$")


def _atalhos(v: Any) -> dict:
    if not isinstance(v, dict):
        raise ValueError("esperava a lista de atalhos")
    limpo = {}
    for chave, combo in v.items():
        if chave not in ATALHOS_IDS or not isinstance(combo, str) or not _COMBO.match(combo):
            raise ValueError(f"atalho inválido: {chave}")
        if not combo.startswith(("Ctrl+", "Alt+")) and not re.match(r"^(Shift\+)?F\d", combo):
            raise ValueError("use Ctrl, Alt ou uma tecla F")
        limpo[chave] = combo
    if len(set(limpo.values())) != len(limpo):
        raise ValueError("duas ações com a mesma combinação")
    return limpo


AJUSTES: Dict[str, Tuple[Any, Callable[[Any], Any]]] = {
    # Aparência
    "ui_fonte_chat_px": (16, _faixa(13, 21, 0.5)),
    "ui_fonte_codigo_px": (12.5, _faixa(11, 17, 0.5)),
    "ui_fonte_chat": ("padrao", _opcao(*FONTES_CHAT)),
    "ui_acento": ("", _opcao(*ACENTOS)),
    "ui_reduzir_animacoes": (False, _bool),
    # Caixa de texto
    "composer_enviar": ("enter", _opcao("enter", "ctrl_enter")),
    "composer_corretor": (False, _bool),
    "composer_durante_tarefa": ("complemento", _opcao("complemento", "fila")),
    # Notificações do Windows (só quando a janela não está em foco)
    "notificar_fim_tarefa": (True, _bool),
    "notificar_aprovacao": (True, _bool),
    # Geral
    "iniciar_oculta": (False, _bool),
    "arquivar_inativas_dias": (0, _opcao(0, 7, 14, 30, 90)),
    "atalhos": ({}, _atalhos),
}


def _ler(chave: str) -> Any:
    padrao, validar = AJUSTES[chave]
    try:
        import preferencias
        return validar(preferencias.obter(chave, padrao))
    except Exception:
        return padrao


def estado() -> dict:
    est = {chave: _ler(chave) for chave in AJUSTES}
    est["inicio_windows"] = inicio_windows_estado()
    return est


def definir(chave: str, valor: Any) -> dict:
    global _ultimo_arquivamento
    if chave == "abrir_com_windows":
        r = definir_inicio_windows(bool(valor))
        return {**r, "estado": estado()}
    if chave not in AJUSTES:
        return {"ok": False, "mensagem": "Ajuste desconhecido."}
    try:
        normalizado = AJUSTES[chave][1](valor)
    except (TypeError, ValueError) as e:
        return {"ok": False, "mensagem": f"Valor inválido ({e})."}
    import preferencias
    if not preferencias.definir(**{chave: normalizado}):
        return {"ok": False, "mensagem": "Não consegui gravar o ajuste."}
    if chave == "iniciar_oculta" and _atalho_inicio().is_file():
        # O atalho de inicialização carrega o argumento: refaz pra valer já.
        definir_inicio_windows(True)
    if chave == "arquivar_inativas_dias":
        _ultimo_arquivamento = 0.0
    return {"ok": True, "estado": estado()}


# ── Abrir com o Windows ──────────────────────────────────────────────

def _pasta_inicializar() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _atalho_inicio() -> Path:
    return _pasta_inicializar() / "Emily.lnk"


def _executavel() -> str:
    """Só o programa empacotado vai pra inicialização: rodar do código fonte
    depende do terminal e do venv de quem está desenvolvendo."""
    return sys.executable if getattr(sys, "frozen", False) else ""


def inicio_windows_estado() -> dict:
    if os.name != "nt":
        return {"disponivel": False, "ativo": False, "motivo": "Só no Windows."}
    ativo = _atalho_inicio().is_file()
    if not _executavel():
        return {"disponivel": False, "ativo": ativo,
                "motivo": "Disponível na Emily instalada, não no modo de desenvolvimento."}
    return {"disponivel": True, "ativo": ativo, "motivo": ""}


def definir_inicio_windows(ativo: bool) -> dict:
    atalho = _atalho_inicio()
    if not ativo:
        try:
            atalho.unlink(missing_ok=True)
            return {"ok": True}
        except OSError as e:
            return {"ok": False, "mensagem": f"Não consegui tirar da inicialização ({e})."}
    est = inicio_windows_estado()
    if not est.get("disponivel"):
        return {"ok": False, "mensagem": est.get("motivo") or "Indisponível neste PC."}
    exe = _executavel()
    # Os caminhos vão por variável de ambiente: nada é interpolado no script.
    env = dict(os.environ, EMILY_LNK=str(atalho), EMILY_ALVO=exe,
               EMILY_ARGS="--oculta" if _ler("iniciar_oculta") else "",
               EMILY_PASTA=str(Path(exe).parent))
    script = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:EMILY_LNK);"
              "$s.TargetPath=$env:EMILY_ALVO;$s.Arguments=$env:EMILY_ARGS;"
              "$s.WorkingDirectory=$env:EMILY_PASTA;$s.IconLocation=$env:EMILY_ALVO+',0';$s.Save()")
    try:
        atalho.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           env=env, capture_output=True, text=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "mensagem": f"Não consegui criar o atalho ({e})."}
    if r.returncode != 0 or not atalho.is_file():
        return {"ok": False, "mensagem": "O Windows recusou criar o atalho de inicialização."}
    return {"ok": True}


# ── Notificações do Windows ──────────────────────────────────────────

def _comando_toast(titulo: str, texto: str) -> list[str]:
    import base64
    from xml.sax.saxutils import escape

    xml = ("<toast><visual><binding template='ToastGeneric'>"
           f"<text>{escape(titulo[:100])}</text><text>{escape(texto[:300])}</text>"
           "</binding></visual></toast>")
    xml_ps = "'" + xml.replace("'", "''") + "'"
    script = (
        "[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]>$null;"
        "[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]>$null;"
        "$x=New-Object Windows.Data.Xml.Dom.XmlDocument;"
        f"$x.LoadXml({xml_ps});"
        "$t=New-Object Windows.UI.Notifications.ToastNotification $x;"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show($t)"
    )
    cod = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
            "-EncodedCommand", cod]


def notificar(tipo: str, titulo: str, texto: str, *, forcar: bool = False) -> bool:
    chave = {"fim_tarefa": "notificar_fim_tarefa", "aprovacao": "notificar_aprovacao"}.get(tipo)
    if not forcar and (not chave or not _ler(chave)):
        return False
    if os.name != "nt":
        return False
    try:
        subprocess.Popen(_comando_toast(str(titulo or "Emily"), str(texto or "")),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True
    except OSError:
        return False


# ── Arquivar conversas paradas ───────────────────────────────────────

_ultimo_arquivamento = 0.0


def arquivar_inativas(*, cid_aberto: str = "", forcar: bool = False) -> int:
    """Arquiva conversas sem mexida há X dias. Roda no máximo a cada 6 h.
    Fixadas, com tarefa pendente e a conversa aberta nunca saem da lista."""
    global _ultimo_arquivamento
    dias = _ler("arquivar_inativas_dias")
    agora = time.time()
    if not dias or (not forcar and agora - _ultimo_arquivamento < 6 * 3600):
        return 0
    _ultimo_arquivamento = agora
    import conversas
    limite = agora - dias * 86400
    feitas = 0
    for c in conversas.listar():
        if (c.get("fixada") or c.get("arquivada") or c.get("pendente")
                or c.get("id") == cid_aberto or float(c.get("mexida") or 0) >= limite):
            continue
        if conversas.arquivar(c["id"], True):
            feitas += 1
    return feitas


# ── Dados e armazenamento ────────────────────────────────────────────

def _tamanho(caminho: Path) -> int:
    try:
        if caminho.is_file():
            return caminho.stat().st_size
        total = 0
        for raiz, _, arquivos in os.walk(caminho):
            for nome in arquivos:
                try:
                    total += os.path.getsize(os.path.join(raiz, nome))
                except OSError:
                    pass
        return total
    except OSError:
        return 0


def pasta_diagnostico() -> Path:
    return Path(os.getenv("EMILY_DIAGNOSTICS_DIR",
                          str(Path.home() / ".local/state/emily/diagnostics")))


def _pasta_navegador() -> Path:
    return Path(pasta_dados()) if os.name == "nt" else Path.home() / ".local/share/emily"


def dados_estado() -> dict:
    base = Path(pasta_dados())
    import conversas
    lista = conversas.listar()
    itens = [
        ("conversas", "Conversas", conversas._caminho_db()),
        ("memoria", "Memória de fatos", base / "memoria.json"),
        ("memoria_unificada", "Memória unificada", base / "memoria_unificada"),
        ("navegador", "Navegador interno (cookies, cache e histórico)", _pasta_navegador() / "navegador-interno"),
        ("parciais", "Downloads que não terminaram", _pasta_navegador() / "navegador-downloads-parciais"),
        ("backups", "Cópias de segurança das atualizações", base / "backups"),
        ("diagnostico", "Registro de desempenho", pasta_diagnostico()),
    ]
    return {
        "pasta": str(base),
        "conversas": len(lista),
        "arquivadas": sum(1 for c in lista if c.get("arquivada")),
        "itens": [{"id": i, "nome": n, "bytes": _tamanho(p), "existe": p.exists()}
                  for i, n, p in itens],
    }


def abrir_pasta_dados() -> bool:
    try:
        pasta = Path(pasta_dados())
        if os.name == "nt":
            os.startfile(str(pasta))  # noqa: S606 - pasta da própria Emily
        else:
            subprocess.Popen(["xdg-open", str(pasta)])
        return True
    except OSError:
        return False


def limpar_downloads_parciais() -> int:
    """Só a pasta de parciais do navegador interno, só arquivos soltos e
    parados há mais de 10 min (um download em andamento fica)."""
    pasta = _pasta_navegador() / "navegador-downloads-parciais"
    removidos = 0
    if not pasta.is_dir():
        return 0
    for item in pasta.iterdir():
        try:
            if item.is_file() and time.time() - item.stat().st_mtime > 600:
                item.unlink()
                removidos += 1
        except OSError:
            pass
    return removidos


def apagar_memoria_fatos() -> int:
    """Esquece todos os fatos sobre o usuário, com registro de exclusão pra a
    sincronização não trazer de volta. As pessoas do Discord ficam."""
    import memoria
    mem = memoria.carregar_memoria()
    fatos = list(mem.get("fatos", []))
    if not fatos:
        return 0
    apagados = mem.setdefault("apagados", {})
    agora = time.time()
    for fato in fatos:
        apagados[memoria._hash_fato(fato)] = agora
    memoria._podar_apagados(apagados)
    mem["fatos"] = []
    memoria.salvar_memoria(mem)
    return len(fatos)


# ── Uso de tokens ────────────────────────────────────────────────────

def uso_tokens(periodo: str = "7d") -> dict:
    """Soma o recibo de tokens de cada chamada ao modelo. O llm.py grava esse
    recibo no registro de desempenho (só números, nenhum texto de conversa)."""
    if periodo not in {"hoje", "7d", "30d", "tudo"}:
        periodo = "7d"
    agora = time.time()
    if periodo == "hoje":
        t = time.localtime(agora)
        inicio = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
    elif periodo == "7d":
        inicio = agora - 7 * 86400
    elif periodo == "30d":
        inicio = agora - 30 * 86400
    else:
        inicio = 0.0
    pasta = pasta_diagnostico()
    modelos: Dict[str, dict] = {}
    mais_antigo = None
    for nome in ("performance.jsonl.2", "performance.jsonl.1", "performance.jsonl"):
        try:
            linhas = (pasta / nome).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for linha in linhas:
            if '"model_tokens"' not in linha:
                continue
            try:
                row = json.loads(linha)
                quando = float(row.get("time") or 0)
            except (ValueError, TypeError, AttributeError):
                continue
            if mais_antigo is None or quando < mais_antigo:
                mais_antigo = quando
            if quando < inicio:
                continue
            provedor, _, modelo = str(row.get("name") or "?").partition(":")
            chave = modelo or provedor
            m = modelos.setdefault(chave, {"modelo": chave, "provedor": provedor if modelo else "",
                                           "chamadas": 0, "entrada": 0, "saida": 0, "cache": 0})
            m["chamadas"] += 1
            for campo, origem in (("entrada", "input_tokens"), ("saida", "output_tokens"),
                                  ("cache", "cached_input_tokens")):
                valor = row.get(origem)
                if isinstance(valor, (int, float)) and not isinstance(valor, bool) and valor > 0:
                    m[campo] += int(valor)
    lista = sorted(modelos.values(), key=lambda m: -(m["entrada"] + m["saida"]))
    total = {campo: sum(m[campo] for m in lista) for campo in ("chamadas", "entrada", "saida", "cache")}
    return {"periodo": periodo, "modelos": lista, "total": total,
            "registro_desde": mais_antigo, "inicio": inicio}
