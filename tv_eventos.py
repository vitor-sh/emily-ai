"""Eventos do app Emily TV, tratados na Oracle (funciona com o PC desligado).

O app manda pro relay eventos como 'voz' (o Vitor falou pelo controle) e
'luz' (apertou o botão da luz no protetor de tela). Aqui um laço lê
/admin/tv/eventos a partir do último id visto, responde a voz falando na
própria TV e executa a luz pela casa inteligente. O último id fica gravado
em arquivo, então reiniciar não repete nada; na primeira vez os eventos
antigos são só marcados como vistos.
"""
import json
import os
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import requests

INTERVALO_S = 1.0
ACOES_LUZ = ("ligar", "desligar", "alternar")
_iniciado = False


def _arquivo_estado() -> Path:
    return Path(os.environ.get("EMILY_DATA_DIR", ".")) / "tv-eventos-estado.json"


def ler_ultimo_id() -> Optional[int]:
    try:
        return int(json.loads(_arquivo_estado().read_text()).get("ultimo_id"))
    except (OSError, ValueError, TypeError):
        return None


def gravar_ultimo_id(ultimo: int) -> None:
    arq = _arquivo_estado()
    arq.parent.mkdir(parents=True, exist_ok=True)
    tmp = arq.with_suffix(".tmp")
    tmp.write_text(json.dumps({"ultimo_id": int(ultimo)}))
    os.replace(tmp, arq)


class Relay:
    """Fala com o relay usando a chave de admin da própria Oracle."""

    def __init__(self, cfg: Optional[dict] = None):
        if cfg is None:
            cfg = json.loads(Path(os.environ["EMILY_RELAY_CONFIG"]).read_text())
        self.base = str(cfg["public_base"]).rstrip("/")
        self.headers = {"Authorization": "Bearer " + cfg["upload_key"]}

    def eventos(self, desde: int) -> list:
        r = requests.get(self.base + "/admin/tv/eventos", params={"desde": desde},
                         headers=self.headers, timeout=(3, 10))
        r.raise_for_status()
        return list(r.json().get("eventos") or [])

    def comando(self, tipo: str, dados: dict, device_id: str = "") -> None:
        corpo = {"tipo": tipo, "dados": dados}
        if device_id:
            corpo["device_id"] = device_id
        r = requests.post(self.base + "/admin/tv/comando", json=corpo,
                          headers=self.headers, timeout=(3, 10))
        r.raise_for_status()

    def audio(self, mp3: bytes) -> str:
        """Sobe o MP3 da fala pro relay e devolve o id que a TV baixa."""
        r = requests.post(self.base + "/admin/tv/audio", data=mp3,
                          headers={**self.headers, "Content-Type": "audio/mpeg"},
                          timeout=(3, 20))
        r.raise_for_status()
        return str(r.json().get("id") or "")


def audio_padrao(texto: str) -> Optional[bytes]:
    import voz_tv
    return voz_tv.gerar_mp3(texto)


def responder_voz_padrao(texto: str) -> str:
    """A fala do controle vira mensagem do Vitor, com a mesma mesa da DM dele."""
    import discord_bot as bot
    import modelo
    uid = int(bot._config.get("usuario_id", 0) or 0)
    historico = ""
    try:
        import historico_dm
        historico = historico_dm.formatar(uid) if uid else ""
    except Exception:  # noqa: BLE001 - histórico é extra
        pass
    resposta = modelo.responder_dm_discord(
        mensagens=[f"[falou pelo microfone do controle da TV; a resposta sai em voz e "
                   f"legenda na TV, então responde curto e falado, sem lista nem markdown. "
                   f"Pra mexer na TV use as ferramentas de TV] {texto}"],
        nome="Vitor", user_id=uid, eh_dono=bool(uid), historico_dm_txt=historico)
    resposta = (resposta or "").strip()
    if uid and resposta:
        try:
            import historico_dm
            historico_dm.adicionar(uid, "Vitor", "pessoa", f"(pela TV) {texto}")
            historico_dm.adicionar(uid, "Vitor", "emily", resposta)
        except Exception:  # noqa: BLE001
            pass
    return resposta


def luz_padrao(acao: str) -> dict:
    import cloud_runtime_server as crs
    return crs.executar_casa("controlar_luz", {"acao": acao})


def registrar_local_padrao(texto: str, resposta: str) -> None:
    """Guarda no histórico da DM o que a TV resolveu sozinha, pra memória continuar junta."""
    try:
        import discord_bot as bot
        import historico_dm
        uid = int(bot._config.get("usuario_id", 0) or 0)
        if uid:
            historico_dm.adicionar(uid, "Vitor", "pessoa", f"(pela TV) {texto}")
            historico_dm.adicionar(uid, "Vitor", "emily", resposta)
    except Exception:  # noqa: BLE001 - histórico é extra
        pass


def tratar_evento(ev: dict, relay, responder_voz: Callable[[str], str],
                  luz: Callable[[str], dict],
                  gerar_audio: Optional[Callable[[str], Optional[bytes]]] = None,
                  registrar_local: Optional[Callable[[str, str], None]] = None) -> str:
    """Trata um evento e devolve um rótulo curto pro log."""
    tipo = ev.get("tipo")
    dados = ev.get("dados") if isinstance(ev.get("dados"), dict) else {}
    device = str(ev.get("device_id") or "")
    if tipo == "voz":
        texto = str(dados.get("texto") or "").strip()[:1000]
        if not texto:
            return "voz vazia"
        resposta = responder_voz(texto)
        if resposta:
            dados_fala = {"texto": resposta[:600], "segundos": 12, "origem": "voz"}
            if gerar_audio is not None:
                try:
                    mp3 = gerar_audio(resposta)
                    if mp3:
                        aid = relay.audio(mp3)
                        if aid:
                            dados_fala["audio_id"] = aid
                except Exception as erro:  # noqa: BLE001 - sem voz, a legenda sai igual
                    print(f"[TV-EVENTOS] voz falhou: {type(erro).__name__}", flush=True)
            relay.comando("falar", dados_fala, device)
        return "voz respondida" if resposta else "voz sem resposta"
    if tipo == "voz_local":
        # A TV já resolveu sozinha (ex.: "abre o YouTube"); aqui só fica no histórico.
        texto = str(dados.get("texto") or "").strip()[:1000]
        app = str(dados.get("app") or "").strip()[:80]
        if texto and registrar_local is not None:
            registrar_local(texto, f"Abri o {app}." if app else "Feito.")
        return f"voz local ({app or '?'})"
    if tipo == "luz":
        acao = str(dados.get("acao") or "alternar")
        if acao not in ACOES_LUZ:
            return f"luz ignorada ({acao})"
        res = luz(acao) or {}
        msg = str(res.get("mensagem") or ("Feito." if res.get("ok") else "Não consegui mexer na luz."))
        relay.comando("aviso", {"texto": msg[:200], "segundos": 5}, device)
        if res.get("ok") and acao != "alternar":
            relay.comando("sonho", {"luz": "ligada" if acao == "ligar" else "desligada"}, device)
        return f"luz {acao} {'ok' if res.get('ok') else 'falhou'}"
    return f"ignorado ({tipo})"


def ciclo(relay, responder_voz=responder_voz_padrao, luz=luz_padrao,
          gerar_audio=None, registrar_local=None) -> list:
    """Uma leitura: trata o que é novo e grava o último id. Devolve os rótulos."""
    ultimo = ler_ultimo_id()
    eventos = relay.eventos(ultimo or 0)
    if not eventos:
        if ultimo is None:
            gravar_ultimo_id(0)
        return []
    if ultimo is None:
        # Primeira vez: o que já estava lá é passado, não pedido de agora.
        gravar_ultimo_id(max(int(e["id"]) for e in eventos))
        return ["antigos marcados"]
    feitos = []
    for ev in sorted(eventos, key=lambda e: int(e["id"])):
        if int(ev["id"]) <= ultimo:
            continue
        # Grava antes de tratar: um evento que derruba o laço não repete pra sempre.
        gravar_ultimo_id(int(ev["id"]))
        try:
            feitos.append(tratar_evento(ev, relay, responder_voz, luz, gerar_audio, registrar_local))
        except Exception as erro:  # noqa: BLE001 - um evento ruim não para os outros
            feitos.append(f"{ev.get('tipo')} falhou: {type(erro).__name__}")
    return feitos


def iniciar(intervalo: float = INTERVALO_S) -> None:
    global _iniciado
    if _iniciado:
        return
    _iniciado = True

    def laco():
        time.sleep(20)  # deixa o bot e o modelo subirem
        relay = None
        while True:
            try:
                relay = relay or Relay()
                feitos = ciclo(relay, gerar_audio=audio_padrao, registrar_local=registrar_local_padrao)
                if feitos:
                    print(f"[TV-EVENTOS] {feitos}", flush=True)
            except Exception as erro:  # noqa: BLE001 - o vigia nunca cai
                print(f"[TV-EVENTOS] leitura falhou: {type(erro).__name__}", flush=True)
                time.sleep(15)
            time.sleep(intervalo)

    threading.Thread(target=laco, name="tv-eventos", daemon=True).start()
