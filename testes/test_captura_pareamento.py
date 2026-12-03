import asyncio
import base64
import importlib.util
import io
import json
import os
import threading
from pathlib import Path

import pytest

import captura_janela
import pareamento_navegador


def test_captura_escolhe_titulo_sem_trocar_por_outra_janela():
    janelas = [(101, 1, "Arquivo A — Editor", "editor.exe"),
               (102, 1, "Arquivo B — Editor", "editor.exe"),
               (103, 2, "Fotos", "photos.exe")]
    assert captura_janela._escolher("arquivo b", janelas)[0] == 102
    assert captura_janela._escolher("Fotos", janelas)[0] == 103
    with pytest.raises(ValueError, match="Mais de uma janela"):
        captura_janela._escolher("editor", janelas)
    with pytest.raises(ValueError, match="Não encontrei"):
        captura_janela._escolher("terminal", janelas)


@pytest.mark.skipif(os.name != "nt", reason="Usa janelas nativas do Windows")
def test_captura_janela_coberta_sem_mudar_foco():
    import tkinter as tk
    from PIL import Image
    import win32gui

    alvo = tk.Tk()
    alvo.title("Emily teste de captura direcionada")
    alvo.geometry("310x210+120+120")
    alvo.configure(background="#ba262b")
    tk.Label(alvo, text="Janela da captura").pack()
    frente = tk.Toplevel(alvo, background="#1938d1")
    frente.title("Emily janela de cobertura")
    frente.geometry("360x260+100+100")
    frente.attributes("-topmost", True)
    frente.lift()
    alvo.update()
    antes = win32gui.GetForegroundWindow()
    resposta = []
    terminou = threading.Event()

    def capturar():
        try:
            resposta.append(captura_janela.capturar(alvo_title))
        except Exception as exc:
            resposta.append(exc)
        finally:
            terminou.set()

    def conferir_fim():
        if terminou.is_set():
            alvo.quit()
        else:
            alvo.after(30, conferir_fim)

    alvo_title = alvo.title()
    alvo.after(200, lambda: threading.Thread(target=capturar, daemon=True).start())
    alvo.after(230, conferir_fim)
    alvo.after(9000, alvo.quit)
    try:
        alvo.mainloop()
        assert resposta and not isinstance(resposta[0], Exception), resposta
        assert win32gui.GetForegroundWindow() == antes
        imagem, titulo = resposta[0]
        assert titulo == alvo_title
        with Image.open(io.BytesIO(base64.b64decode(imagem))) as foto:
            r, _, b = foto.getpixel((foto.width // 2, foto.height // 2))
            assert r > b + 70
    finally:
        alvo.destroy()


def test_token_persiste_e_autentica_apenas_a_chave_correta(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert pareamento_navegador.ler() == ""
    token = pareamento_navegador.obter_ou_criar()
    assert len(token) == 43
    assert pareamento_navegador.obter_ou_criar() == pareamento_navegador.ler() == token

    fonte = Path(__file__).resolve().parents[1] / "emily-gateway-service" / "browser_bridge.py"
    spec = importlib.util.spec_from_file_location("browser_bridge_teste", fonte)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    ponte = modulo.BrowserBridge(token_provider=lambda: "segredo-legado",
                                 token_pareamento=pareamento_navegador.ler)

    class Socket:
        def __init__(self, chave):
            self.chave = chave
            self.fechado = False

        async def recv(self):
            return json.dumps({"tipo": "autenticar", "token": self.chave})

        async def close(self, **kwargs):
            self.fechado = True

        async def send(self, mensagem):
            assert json.loads(mensagem)["ok"] is True

    invalido = Socket("☠")
    assert asyncio.run(ponte._autenticar(Socket(token)))
    assert asyncio.run(ponte._autenticar(Socket("segredo-legado")))
    assert not asyncio.run(ponte._autenticar(invalido))
    assert invalido.fechado
