"""PTT: limpeza do áudio enquanto grava; títulos de chat curtos e sempre gerados."""
from __future__ import annotations

import io
import shutil
import sys
import time
import wave
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import audio_preprocessing as ap  # noqa: E402
import conversas  # noqa: E402
import interface_web  # noqa: E402
import modelo  # noqa: E402


def _voz(segundos=3.0, amplitude=0.05):
    t = np.arange(int(16000 * segundos)) / 16000
    sinal = amplitude * np.sin(2 * np.pi * 220 * t) * (1 + 0.5 * np.sin(2 * np.pi * 3 * t))
    return (sinal * 32767).astype("<i2").tobytes()


def _pcm_do_wav(wav):
    with wave.open(io.BytesIO(wav), "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
        return w.readframes(w.getnframes())


def test_normalizacao_rapida_sobe_o_volume_sem_estourar():
    baixo = _voz(amplitude=0.02)
    alto = np.frombuffer(ap._normalizar_rapido(baixo, ap.AudioPreprocessingConfig()), dtype="<i2")
    original = np.frombuffer(baixo, dtype="<i2")
    assert np.abs(alto).max() > np.abs(original).max() * 2
    assert np.abs(alto).max() / 32768 <= 10 ** (-2.0 / 20) + 0.01      # teto de pico
    silencio = b"\0" * 32000
    assert ap._normalizar_rapido(silencio, ap.AudioPreprocessingConfig()) == silencio


@pytest.mark.skipif(not shutil.which("ffmpeg") or not ap.RNNOISE_MODEL.is_file(),
                    reason="ffmpeg/RNNoise indisponível")
def test_rnnoise_ao_vivo_entrega_o_mesmo_tamanho_e_e_rapido_no_fim():
    cfg = ap.AudioPreprocessingConfig(vad=False)
    p = ap.PreprocessadorPTT(16000, cfg)
    pcm = _voz(segundos=20)
    for i in range(0, len(pcm), 2048):
        p.alimentar(pcm[i:i + 2048])
    # Na gravação real o áudio chega no ritmo da fala e o FFmpeg acompanha; aqui ele
    # chega todo de uma vez, então damos o tempo de ele alcançar antes de soltar o botão.
    limite = time.monotonic() + 10
    while len(p._limpo) < len(pcm) - 16000 and time.monotonic() < limite:
        time.sleep(0.05)
    inicio = time.perf_counter()
    wav = p.finalizar("ptt")
    gasto = time.perf_counter() - inicio
    saida = _pcm_do_wav(wav)
    assert abs(len(saida) - len(pcm)) <= 3200
    assert gasto < 1.5, f"finalizar levou {gasto:.2f}s"


def test_sem_ffmpeg_cai_no_caminho_antigo(monkeypatch):
    monkeypatch.setattr(ap, "_ffmpeg_path", lambda: None)
    chamadas = []
    monkeypatch.setattr(ap, "preprocess_audio",
                        lambda raw, **kw: chamadas.append(len(raw)) or b"RIFFwav")
    p = ap.PreprocessadorPTT(16000, ap.AudioPreprocessingConfig(vad=False))
    p.alimentar(_voz(1.0))
    assert p.finalizar() == b"RIFFwav" and chamadas == [32000]


def test_tudo_desligado_nao_abre_ffmpeg():
    p = ap.PreprocessadorPTT(16000, ap.AudioPreprocessingConfig(denoise=False, normalize=False, vad=False))
    assert p._proc is None
    p.alimentar(_voz(0.5))
    assert len(_pcm_do_wav(p.finalizar())) == 16000


# ── Títulos ──

@pytest.mark.parametrize("bruto,esperado", [
    ("título: ajuda com o pc.", "Ajuda com o pc"),
    ('"Configurar a lâmpada"', "Configurar a lâmpada"),
    ("**Erro no Discord**\nexplicação extra", "Erro no Discord"),
    ("emily, como eu faço pra configurar o meu teclado no linux de novo", "Como eu faço pra configurar"),
    ("", ""),
])
def test_titulo_curto(bruto, esperado):
    assert interface_web._titulo_curto(bruto) == esperado


@pytest.fixture
def chats(monkeypatch, tmp_path):
    monkeypatch.setattr(conversas, "ARQUIVO", tmp_path / "conversas.json")
    monkeypatch.setattr(conversas, "_cache", None)
    monkeypatch.setattr(conversas, "_cache_id", None)
    janela = interface_web.JanelaEmily.__new__(interface_web.JanelaEmily)
    janela._push = lambda *_a: None
    return janela


def _titulo(cid):
    return next(c["titulo"] for c in conversas.listar() if c["id"] == cid)


def test_chat_comecado_com_anexo_ganha_titulo(chats, monkeypatch):
    cid = conversas.criar("Analise os anexos enviados.")
    conversas.acrescentar(cid, "user", "Analise os anexos enviados.", anexos=["/tmp/foto.png"])
    monkeypatch.setattr(modelo, "chamar_llm_simples", lambda *a, **k: "Análise da foto")
    chats._titular(cid, "Analise os anexos enviados.\n[Anexos: foto.png]")
    assert _titulo(cid) == "Análise da foto"


def test_modelo_falhando_vira_titulo_curto_e_com_maiuscula(chats, monkeypatch):
    longa = "me ajuda a entender por que o meu discord fica travando quando eu entro na call"
    cid = conversas.criar(longa)
    conversas.acrescentar(cid, "user", longa)

    def quebra(*_a, **_k):
        raise RuntimeError("sem rede")

    monkeypatch.setattr(modelo, "chamar_llm_simples", quebra)
    chats._titular(cid, longa)
    assert _titulo(cid) == "Me ajuda a entender"


def test_resposta_minuscula_ou_longa_e_arrumada(chats, monkeypatch):
    cid = conversas.criar("oi emily")
    conversas.acrescentar(cid, "user", "oi emily")
    monkeypatch.setattr(modelo, "chamar_llm_simples",
                        lambda *a, **k: "conversa casual sobre o dia e outras coisas aleatórias")
    chats._titular(cid, "oi emily")
    assert _titulo(cid) == "Conversa casual sobre o dia"


def test_titulo_manual_nao_e_sobrescrito(chats, monkeypatch):
    cid = conversas.criar("algo")
    conversas.acrescentar(cid, "user", "algo")
    conversas.renomear(cid, "Meu nome")
    monkeypatch.setattr(modelo, "chamar_llm_simples", lambda *a, **k: "Outro")
    chats._titular(cid, "algo")
    assert _titulo(cid) == "Meu nome"


def _funcao_do_main(nome):
    """Só a função, do texto do main.py: importar o main sobe a Emily inteira."""
    import ast
    import threading
    fonte = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    no = next(n for n in ast.parse(fonte).body if isinstance(n, ast.FunctionDef) and n.name == nome)
    escopo = {"threading": threading}
    exec(compile(ast.Module(body=[no], type_ignores=[]), "main.py", "exec"), escopo)
    return escopo


def test_voz_titula_so_a_primeira_fala_com_o_id_do_chat():
    chamadas = []

    class Janela:
        _cid = None

        def add_mensagem_usuario(self, _t):
            pass

        def _registrar_na_conversa(self, _p, _t, **_k):
            self._cid = self._cid or "chat-voz"

        def _titular(self, *args):
            chamadas.append(args)

    class Thread:
        def __init__(self, target, args=(), **_k):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    escopo = _funcao_do_main("_registrar_entrada_voz_no_chat")
    escopo["janela"] = Janela()
    escopo["threading"] = type("T", (), {"Thread": Thread})
    escopo["_registrar_entrada_voz_no_chat"]("abre o spotify")
    escopo["_registrar_entrada_voz_no_chat"]("e põe uma música")
    assert chamadas == [("chat-voz", "abre o spotify")]
