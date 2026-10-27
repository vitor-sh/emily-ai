"""Chamado do Vitor quando a Emily precisa de uma resposta (pergunta ou permissão).

- Ele mexeu no teclado/mouse (ou falou com a Emily) há pouco: notificação do
  sistema no PC; o cartão normal aparece na interface.
- Ele está longe (sem mexer e sem mídia tocando há 20 s): chamado no celular. O app
  mostra o orb com o botão "Tô aqui", chama por voz, toca o alarme se ele não
  atender em 10 s, fala o assunto e escuta a resposta, que volta para cá.
- Se ele estava no PC mas sumiu sem responder, o chamado sobe para o celular.
- Se a TV está ligada com mídia rodando, o cartão também aparece lá, com o foco do
  controle nele; a resposta volta como evento da TV (chamado_resposta) pela Oracle.

A resposta que chega do celular passa pelo mesmo caminho do cartão: quem espera
(interface_web) lê `resposta(ticket)` no seu laço de espera.
"""

from __future__ import annotations

import os
import random
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from typing import Callable, Optional

import presenca_pc

# "Atividade hiper recente": mexeu no PC, teve mídia tocando ou falou com a
# Emily neste intervalo. Passou disso, o chamado vai pro celular.
JANELA_ATIVO_S = float(os.getenv("EMILY_CHAMADO_ATIVO_S", str(presenca_pc.JANELA_S)))
INTERVALO_VIGIA_S = 5.0
INTERVALO_TV_S = 1.0
# Mídia pausada conta como "assistindo" por um tempo: ele pode ter só pausado pra pegar algo.
PAUSA_RECENTE_S = 600.0
APPS_INICIO = frozenset({"com.google.android.tvlauncher", "com.google.android.leanbacklauncher",
                         "com.tcl.launcherpro", "com.example.emilytv", "com.android.tv.settings"})
RESPOSTAS_APROVACAO = frozenset({"sim", "sempre", "nao", "chat"})

_lock = threading.RLock()
_chamados: dict[str, dict] = {}
_fechados: set[str] = set()

# Trocáveis nos testes.
enviar_celular: Optional[Callable[[dict], bool]] = None
notificar_pc: Optional[Callable[[str, str], None]] = None
resumidor: Optional[Callable[[str], str]] = None
tv_assistindo: Optional[Callable[[], bool]] = None
enviar_tv: Optional[Callable[[dict], bool]] = None
eventos_tv: Optional[Callable[[int], list]] = None


# ── Decisão ──────────────────────────────────────────────────────────

def vitor_no_pc(agora: Optional[float] = None) -> bool:
    parado = presenca_pc.segundos_sem_mexer(agora)
    return parado is not None and parado <= JANELA_ATIVO_S


# ── Textos com a cara da Emily ───────────────────────────────────────

_CHAMADAS = (
    "Vitor! Ô Vitor, vem cá que eu preciso de você.",
    "Vitor, cadê você? Preciso de uma resposta sua.",
    "Ei, Vitor! Larga o que tá fazendo e vem aqui rapidinho.",
    "Vitor, tô te chamando, aparece aí.",
)
_BRONCAS = (
    "Até que enfim, hein! Fiquei aqui berrando igual doida.",
    "Nossa, Vitor, precisou de alarme pra você me ouvir? Tá de brincadeira.",
    "Demorou, né? Achei que você tinha morrido.",
    "Finalmente, criatura. Eu já tava quase desistindo de você.",
)
_ENTENDI_SIM = ("Fechou, liberado. Já mandei pro PC.", "Beleza, pode deixar que eu continuo.")
_ENTENDI_NAO = ("Tá bom, não vou fazer. Avisei o PC.", "Beleza, cancelado então.")
_RESPOSTA_OK = ("Anotado, já mandei pro PC.", "Fechou, levei sua resposta pro PC.")


def _limpar(texto: str, limite: int) -> str:
    texto = re.sub(r"\s+", " ", str(texto or "")).strip()
    return texto if len(texto) <= limite else texto[:limite - 1].rstrip() + "…"


def _resumo_padrao(detalhe: str) -> str:
    nome = re.match(r"\s*([a-z_]+)\(", detalhe or "")
    nome = nome.group(1).replace("_", " ") if nome else "uma ação"
    return f"fazer {nome} no seu PC"


def resumir_acao(titulo: str, detalhe: str, motivo: str = "") -> str:
    """Uma frase falável do que a ação faz. Nunca devolve o comando cru."""
    base = f"{titulo}\n{detalhe}\n{motivo}".strip()
    fn = resumidor
    if fn is None:
        def fn(texto):
            import modelo
            return modelo.chamar_llm_simples(
                "Resuma em português, numa frase curta e falável (até 18 palavras), o que "
                "esta ação faz no computador. Não copie comandos, caminhos nem códigos; "
                "diga o efeito. Comece com um verbo no infinitivo.\n\n" + texto,
                max_tokens=60, rota="titulo")
    try:
        resumo = _limpar(fn(base[:1500]) or "", 200).rstrip(".")
    except Exception:  # noqa: BLE001 - sem modelo, cai no resumo simples
        resumo = ""
    # Se o modelo devolveu algo com cara de comando, usa o resumo simples.
    if not resumo or re.search(r"[`$|;{}<>]|--|\b(sudo|rm|dnf)\b|/\w+/", resumo):
        resumo = _resumo_padrao(detalhe)
    return resumo[0].lower() + resumo[1:]


def montar_textos(tipo: str, texto: str, *, aprovacao: bool) -> dict:
    if aprovacao:
        assunto = f"Preciso da sua permissão pra {texto}. Posso fazer? Fala sim ou não."
    elif tipo == "login":
        assunto = f"Preciso que você resolva um login pra mim: {texto}"
    elif tipo == "problema":
        assunto = f"Deu um problema que só você resolve: {texto} Me fala o que eu faço."
    else:
        assunto = f"Seguinte: {texto} Me responde aí."
    return {"chamada": random.choice(_CHAMADAS), "bronca": random.choice(_BRONCAS),
            "assunto": _limpar(assunto, 600)}


# ── Interpretação da resposta falada ─────────────────────────────────

def _normalizar(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return re.sub(r"[^a-z ]+", " ", "".join(c for c in t if not unicodedata.combining(c))).strip()


_NAO = re.compile(r"\b(nao|nega|negado|negar|nem|para|cancela|cancelar|nunca|espera)\b")
_SIM = re.compile(r"\b(sim|pode|podes|permito|permitido|libera|liberado|liberar|manda|"
                  r"autorizo|autorizado|beleza|claro|vai|bora|ok|okay|isso|faz|fechou|confirmo)\b")


def interpretar_sim_nao(texto: str) -> str:
    """'sim', 'nao' ou '' quando não dá pra ter certeza. Negação vence."""
    t = _normalizar(texto)
    if not t:
        return ""
    if _NAO.search(t) and not re.search(r"\bpode sim\b", t):
        return "nao"
    return "sim" if _SIM.search(t) else ""


# ── Ciclo de um chamado ──────────────────────────────────────────────

def _comando_toast_windows(titulo: str, texto: str) -> list[str]:
    """Toast nativo do Windows 10/11 via WinRT, sem dependência nova."""
    import base64
    from xml.sax.saxutils import escape

    def _ps(s: str) -> str:
        return "'" + s.replace("'", "''") + "'"

    xml = ("<toast scenario='reminder'><visual><binding template='ToastGeneric'>"
           f"<text>{escape(titulo[:100])}</text><text>{escape(texto[:300])}</text>"
           "</binding></visual></toast>")
    script = (
        "[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]>$null;"
        "[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]>$null;"
        "$x=New-Object Windows.Data.Xml.Dom.XmlDocument;"
        f"$x.LoadXml({_ps(xml)});"
        "$t=New-Object Windows.UI.Notifications.ToastNotification $x;"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show($t)"
    )
    cod = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
            "-EncodedCommand", cod]


def _notificar_pc_padrao(titulo: str, texto: str) -> None:
    if os.name == "nt":
        try:
            subprocess.Popen(_comando_toast_windows(titulo, texto),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            pass
        return
    if not shutil.which("notify-send"):
        return
    subprocess.Popen(["notify-send", "-a", "Emily", "-u", "critical", "-i", "dialog-question",
                      titulo[:100], texto[:300]],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _enviar_celular_padrao(dados: dict) -> bool:
    try:
        import requests
        import emily_remote
        token = emily_remote._token_gateway()
        if not token:
            return False
        porta = os.getenv("EMILY_GATEWAY_PORTA", "5000")
        r = requests.post(f"http://127.0.0.1:{porta}/android/push/chamado",
                          headers={"Authorization": "Bearer " + token},
                          json=dados, timeout=(3, 20))
        if not r.ok:
            print(f"[CHAMADO] push recusado: HTTP {r.status_code}")
        return r.ok
    except Exception as erro:  # noqa: BLE001
        print(f"[CHAMADO] push falhou: {type(erro).__name__}: {erro}")
        return False


def _mandar_celular(ticket: str) -> None:
    with _lock:
        c = _chamados.get(ticket)
        if not c or c["no_celular"] or c["resposta"] is not None:
            return
        c["no_celular"] = True
        dados = {"id": ticket, "tipo": "aprovacao" if c["aprovacao"] else c["tipo"],
                 **c["textos"]}
    if not (enviar_celular or _enviar_celular_padrao)(dados):
        with _lock:
            if ticket in _chamados:
                _chamados[ticket]["no_celular"] = False   # tenta de novo no próximo ciclo


def _vigiar(ticket: str) -> None:
    while True:
        with _lock:
            c = _chamados.get(ticket)
            if not c or c["resposta"] is not None:
                return
            pendente_celular = not c["no_celular"]
            pendente_tv = not c.get("na_tv")
        if pendente_celular and not vitor_no_pc():
            _mandar_celular(ticket)
        if pendente_tv and _tv_assistindo():
            _mandar_tv(ticket)
        time.sleep(INTERVALO_VIGIA_S)


# ── TV (app Emily TV pela Oracle) ────────────────────────────────────

def _tv_assistindo_padrao() -> bool:
    import controle_tv
    agora = time.time()
    for tv in controle_tv.tv_relay_estado():
        estado_tv = tv.get("estado") or {}
        if not tv.get("online") or estado_tv.get("tela_ligada") is False:
            continue
        midia = estado_tv.get("midia") or {}
        estado = midia.get("estado") if isinstance(midia, dict) else None
        if estado in ("tocando", "carregando"):
            return True
        if estado == "pausado" and agora - float(tv.get("atualizado") or 0) <= PAUSA_RECENTE_S:
            return True
        # Apps como o Shinokai não informam a mídia: vale o app aberto na frente (fora da tela inicial).
        frente = (estado_tv.get("frente") or {}).get("app") or ""
        if frente and frente not in APPS_INICIO and not estado:
            return True
    return False


def _tv_assistindo() -> bool:
    try:
        return bool((tv_assistindo or _tv_assistindo_padrao)())
    except Exception as erro:  # noqa: BLE001 - sem Oracle, sem TV
        print(f"[CHAMADO] estado da TV falhou: {type(erro).__name__}: {erro}")
        return False


def _enviar_tv_padrao(dados: dict) -> bool:
    import controle_tv
    tipo = "chamado_fim" if dados.get("tipo") == "fim" else "chamado"
    r = controle_tv.tv_relay_comando(tipo, dados, esperar=4)
    # Na fila ou entregue também vale: a TV mostra assim que pegar o comando.
    return bool(r.get("ok") or r.get("estado") in ("na_fila", "entregue"))


def _eventos_tv_padrao(desde: int) -> list:
    import controle_tv
    return controle_tv.tv_relay_eventos(desde)


def _mandar_tv(ticket: str) -> None:
    with _lock:
        c = _chamados.get(ticket)
        if not c or c.get("na_tv") or c["resposta"] is not None:
            return
        c["na_tv"] = True   # uma tentativa por chamado: não enche a TV de janela repetida
        dados = {"id": ticket, "tipo": "aprovacao" if c["aprovacao"] else c["tipo"],
                 **c.get("tela", {})}
    try:
        ler = eventos_tv or _eventos_tv_padrao
        desde = max((int(e.get("id") or 0) for e in ler(0)), default=0)
        if not (enviar_tv or _enviar_tv_padrao)(dados):
            print("[CHAMADO] a TV não aceitou o cartão")
            return
    except Exception as erro:  # noqa: BLE001
        print(f"[CHAMADO] TV falhou: {type(erro).__name__}: {erro}")
        return
    threading.Thread(target=_vigiar_tv, args=(ticket, desde), name="chamado-tv",
                     daemon=True).start()


def _vigiar_tv(ticket: str, desde: int) -> None:
    ler = eventos_tv or _eventos_tv_padrao
    while True:
        with _lock:
            c = _chamados.get(ticket)
            if not c or c["resposta"] is not None:
                return
        try:
            for ev in ler(desde):
                desde = max(desde, int(ev.get("id") or 0))
                dados = ev.get("dados") or {}
                if ev.get("tipo") == "chamado_resposta" and dados.get("id") == ticket:
                    responder_da_tv(ticket, str(dados.get("resposta") or ""))
        except Exception as erro:  # noqa: BLE001 - tenta de novo no próximo ciclo
            print(f"[CHAMADO] eventos da TV falharam: {type(erro).__name__}: {erro}")
        time.sleep(INTERVALO_TV_S)


def responder_da_tv(ticket: str, resposta: str) -> bool:
    """Botão ou texto da janela da TV. Aprovação só aceita sim, sempre, nao ou chat."""
    resposta = _limpar(resposta, 2000)
    with _lock:
        c = _chamados.get(str(ticket))
        if c is None or c["resposta"] is not None or not resposta:
            return False
        if c["aprovacao"] and resposta not in RESPOSTAS_APROVACAO:
            return False
        c["resposta"] = resposta
        c["respondido_por"] = "tv"
    return True


def abrir(ticket: str, texto: str, *, tipo: str = "duvida", aprovacao: bool = False,
          titulo: str = "", detalhe: str = "", motivo: str = "", sempre: str = "",
          chat: str = "", opcoes: Optional[list] = None, vigiar: bool = True) -> str:
    """Começa o chamado. Devolve 'pc' ou 'celular' (para onde foi primeiro)."""
    falado = resumir_acao(titulo, detalhe or texto, motivo) if aprovacao else _limpar(texto, 450)
    tela = {"titulo": _limpar(titulo or texto, 160), "texto": _limpar(texto, 1200),
            "detalhe": str(detalhe or "")[:1500], "motivo": _limpar(motivo, 300),
            "sempre": _limpar(sempre, 120), "chat": _limpar(chat, 160),
            "opcoes": [_limpar(o, 80) for o in (opcoes or [])][:4]}
    with _lock:
        # A pergunta pode ter sido respondida enquanto o resumo era gerado.
        if ticket in _fechados:
            _fechados.discard(ticket)
            return ""
        _chamados[ticket] = {"tipo": tipo, "aprovacao": aprovacao, "resposta": None,
                             "no_celular": False, "aberto": time.time(),
                             "na_tv": False, "tela": tela,
                             "textos": montar_textos(tipo, falado, aprovacao=aprovacao)}
    if vitor_no_pc():
        try:
            (notificar_pc or _notificar_pc_padrao)(
                "Emily precisa de permissão" if aprovacao else "Emily tem uma pergunta",
                falado if aprovacao else _limpar(texto, 300))
        except Exception as erro:  # noqa: BLE001
            print(f"[CHAMADO] notificação falhou: {erro}")
        destino = "pc"
    else:
        _mandar_celular(ticket)
        destino = "celular"
    if _tv_assistindo():
        _mandar_tv(ticket)
    if vigiar:
        threading.Thread(target=_vigiar, args=(ticket,), name="chamado-vigia", daemon=True).start()
    return destino


def resposta(ticket: str) -> Optional[str]:
    with _lock:
        c = _chamados.get(ticket)
        return None if c is None else c["resposta"]


def fechar(ticket: str) -> None:
    """A pergunta acabou (respondida no PC, no celular ou cancelada)."""
    with _lock:
        c = _chamados.pop(ticket, None)
        if c is None:
            # Fechou antes de o chamado abrir: impede que ele abra depois.
            _fechados.add(ticket)
            while len(_fechados) > 200:
                _fechados.pop()
    if c and c["no_celular"] and c.get("respondido_por") != "celular":
        # Respondeu no PC ou na TV: o celular para de tocar e fecha a tela.
        threading.Thread(target=lambda: (enviar_celular or _enviar_celular_padrao)(
            {"id": ticket, "tipo": "fim"}), daemon=True).start()
    if c and c.get("na_tv") and c.get("respondido_por") != "tv":
        # Respondeu em outro lugar: a janela da TV some e o controle volta pro vídeo.
        def fim_tv():
            try:
                (enviar_tv or _enviar_tv_padrao)({"id": ticket, "tipo": "fim"})
            except Exception as erro:  # noqa: BLE001
                print(f"[CHAMADO] fim na TV falhou: {erro}")
        threading.Thread(target=fim_tv, daemon=True).start()


def responder_do_celular(ticket: str, texto: str) -> dict:
    """O app manda o que o Vitor falou. Devolve se entendeu e o que falar."""
    texto = _limpar(texto, 2000)
    with _lock:
        c = _chamados.get(str(ticket))
        if c is None or c["resposta"] is not None:
            return {"ok": False, "entendido": True,
                    "fala": "Essa pergunta já foi resolvida, pode relaxar."}
        if not texto:
            return {"ok": True, "entendido": False, "fala": "Não ouvi nada, fala de novo."}
        if c["aprovacao"]:
            decisao = interpretar_sim_nao(texto)
            if not decisao:
                return {"ok": True, "entendido": False,
                        "fala": "Não entendi, Vitor. Responde só sim ou não."}
            c["resposta"] = decisao
            c["respondido_por"] = "celular"
            fala = random.choice(_ENTENDI_SIM if decisao == "sim" else _ENTENDI_NAO)
        else:
            c["resposta"] = texto
            c["respondido_por"] = "celular"
            fala = random.choice(_RESPOSTA_OK)
    return {"ok": True, "entendido": True, "fala": fala}


def ativos() -> list[str]:
    with _lock:
        return list(_chamados)
