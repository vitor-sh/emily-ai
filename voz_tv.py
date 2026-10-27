"""Voz da Emily pra TV: gera um MP3 com a voz do Fish Audio, sem depender de teclado/tela.

O voz.py do PC importa teclado, mouse e PyAudio, que não existem na Oracle. Aqui fica só o
pedaço que a TV precisa: texto -> MP3 (a TV toca com o MediaPlayer dela).
"""
from __future__ import annotations

import os
import re
from typing import Optional

VOZ_PADRAO = "28d1575c848841de930786be8d1ca40d"
LIMITE_TEXTO = 600


def _config(nome: str) -> str:
    valor = os.getenv(nome, "").strip()
    if valor:
        return valor
    arquivo = os.getenv("EMILY_CONFIG_FILE", "")
    if arquivo:
        try:
            from dotenv import dotenv_values
            return str(dotenv_values(arquivo).get(nome) or "").strip()
        except Exception:  # noqa: BLE001 - sem config, sem voz
            return ""
    return ""


def voz_id() -> str:
    padrao = _config("FISH_VOICE_ID") or VOZ_PADRAO
    try:
        import vozes_fish
        return vozes_fish.id_atual(padrao)
    except Exception:  # noqa: BLE001
        return padrao


def texto_falavel(texto: str) -> str:
    """Tira markdown, links e tags que não fazem sentido falado."""
    t = texto or ""
    try:
        from fish_voz_texto import normalizar_tags
        t = normalizar_tags(t)
    except Exception:  # noqa: BLE001
        pass
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"[*_`#>|]+", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:LIMITE_TEXTO]


def gerar_mp3(texto: str) -> Optional[bytes]:
    """MP3 da fala, ou None se não houver chave/texto ou a Fish falhar."""
    chave = _config("FISH_AUDIO_KEY")
    fala = texto_falavel(texto)
    if not chave or not fala:
        return None
    try:
        from fish_audio_sdk import Session, TTSRequest
        sessao = Session(chave)
        pedido = TTSRequest(text=fala, reference_id=voz_id(), format="mp3",
                            latency="balanced")
        backend = os.getenv("EMILY_FISH_BACKEND", "s2.1-pro-free").strip() or "s2.1-pro-free"
        try:
            partes = sessao.tts(pedido, backend=backend)
        except TypeError:
            partes = sessao.tts(pedido)
        audio = b"".join(partes)
        return audio or None
    except Exception as erro:  # noqa: BLE001 - sem voz a legenda ainda aparece
        print(f"[VOZ-TV] Fish falhou: {type(erro).__name__}: {str(erro)[:120]}", flush=True)
        return None
