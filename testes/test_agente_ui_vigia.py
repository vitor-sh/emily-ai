"""Vigia do agente visual: dorme, compara capturas sem modelo e só acorda quando a tela muda."""
from __future__ import annotations

import base64
import sys
import threading
import time
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agente_ui  # noqa: E402
import desktop_backend  # noqa: E402


def _png(cor=(20, 20, 20), quadrado=None) -> str:
    """Tela 320x180 lisa; `quadrado` = (x0, y0, x1, y1) em proporção pintado de branco."""
    figura = Image.new("RGB", (320, 180), cor)
    if quadrado:
        x0, y0, x1, y1 = quadrado
        figura.paste((250, 250, 250), (int(x0 * 320), int(y0 * 180), int(x1 * 320), int(y1 * 180)))
    buf = BytesIO()
    figura.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


VAZIA = _png()
POPUP = _png(quadrado=(0.40, 0.40, 0.60, 0.60))        # aparece no meio
RELOGIO = _png(quadrado=(0.90, 0.95, 1.00, 1.00))      # muda só no canto


@pytest.fixture(autouse=True)
def _rapido(monkeypatch):
    monkeypatch.setattr(agente_ui, "_contexto_fixo_padrao", lambda: "")
    monkeypatch.setattr(agente_ui, "VIGIA_INTERVALO_MIN", 0.01)


class Decisor:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = 0

    def __call__(self, *_a, **_k):
        self.chamadas += 1
        return self.respostas.pop(0) if self.respostas else {"acao": "concluido", "mensagem": "fim"}


def _sessao(backend, decisor):
    return agente_ui.SessaoAgenteUI(backend=backend, decisor=decisor, intervalo_passos=0,
                                    timeout_total=30, timeout_sem_progresso=30, verificar_cliques=False)


def _capturas(backend):
    return sum(1 for a in backend.acoes if a[0] == "capturar")


def test_tela_parada_nao_chama_o_modelo_e_mudanca_acorda():
    backend = desktop_backend.BackendDesktopFalso(capturas=[VAZIA] * 6 + [POPUP])
    decisor = Decisor([
        {"acao": "vigiar", "intervalo": 0.01, "espera_max": 60, "descricao": "o botão aparecer"},
        {"acao": "clicar", "celula": "E4", "offset_x": 50, "offset_y": 50, "descricao": "clicar no botão"},
        {"acao": "concluido", "mensagem": "Cliquei"},
    ])
    sessao = _sessao(backend, decisor)
    sessao.iniciar("clica no botão quando aparecer", em_thread=False)
    r = sessao.retrato()
    assert r["estado"] == "concluido" and r["modo_vigia"] is True
    assert decisor.chamadas == 3                     # 6 olhadas iguais não custaram nenhuma chamada
    assert _capturas(backend) >= 7
    assert any(a[0] == "clicar" for a in backend.acoes)
    assert any("a tela mudou" in h for h in r["historico"])


def test_mudanca_fora_da_area_vigiada_e_ignorada():
    backend = desktop_backend.BackendDesktopFalso(capturas=[VAZIA, VAZIA, RELOGIO, RELOGIO, POPUP])
    decisor = Decisor([
        {"acao": "vigiar", "intervalo": 0.01, "espera_max": 60, "area": "C3:G6"},
        {"acao": "concluido", "mensagem": "ok"},
    ])
    sessao = _sessao(backend, decisor)
    sessao.iniciar("espera o popup", em_thread=False)
    assert decisor.chamadas == 2
    # 1 do passo, 4 da vigia (calibra, relógio, relógio, popup) e 1 do passo seguinte.
    assert _capturas(backend) == 6


def test_sem_area_qualquer_mudanca_acima_do_ruido_acorda():
    backend = desktop_backend.BackendDesktopFalso(capturas=[VAZIA, VAZIA, RELOGIO])
    decisor = Decisor([{"acao": "vigiar", "intervalo": 0.01, "espera_max": 60}])
    sessao = _sessao(backend, decisor)
    sessao.iniciar("espera", em_thread=False)
    assert _capturas(backend) == 4                   # passo, calibração, a olhada da mudança, passo seguinte


def test_ruido_constante_nao_acorda_mas_janela_nova_acorda():
    """Um contador que muda sozinho a cada olhada (como o do Claude Code) não pode acordar a vigia."""
    contador_a = _png(quadrado=(0.30, 0.80, 0.34, 0.83))
    contador_b = _png(quadrado=(0.31, 0.80, 0.35, 0.83))
    janela = _png(quadrado=(0.25, 0.55, 0.75, 0.83))
    backend = desktop_backend.BackendDesktopFalso(
        capturas=[contador_a, contador_b, contador_a, contador_b, contador_a, janela])
    decisor = Decisor([{"acao": "vigiar", "intervalo": 0.01, "espera_max": 60, "area": "B5:H8"}])
    sessao = _sessao(backend, decisor)
    sessao.iniciar("aprova os pedidos", em_thread=False)
    assert _capturas(backend) == 7                   # só acordou na janela, não nas trocas do contador
    assert decisor.chamadas == 2


def test_mudanca_grande_na_primeira_olhada_acorda_direto():
    backend = desktop_backend.BackendDesktopFalso(capturas=[VAZIA, POPUP])
    decisor = Decisor([{"acao": "vigiar", "intervalo": 0.01, "espera_max": 60}])
    sessao = _sessao(backend, decisor)
    sessao.iniciar("espera", em_thread=False)
    assert _capturas(backend) == 3


def test_prazo_da_espera_vence_e_devolve_a_decisao_ao_modelo():
    backend = desktop_backend.BackendDesktopFalso(capturas=[VAZIA])
    decisor = Decisor([{"acao": "vigiar", "intervalo": 0.01, "espera_max": 0.05}])
    sessao = _sessao(backend, decisor)
    sessao.iniciar("espera", em_thread=False)
    r = sessao.retrato()
    assert r["estado"] == "concluido" and decisor.chamadas == 2
    assert any("nada mudou" in h for h in r["historico"])


def test_vigia_repetida_nao_e_tratada_como_loop():
    backend = desktop_backend.BackendDesktopFalso(capturas=[VAZIA])
    vigia = {"acao": "vigiar", "intervalo": 0.01, "espera_max": 0.03}
    decisor = Decisor([dict(vigia) for _ in range(5)])
    sessao = _sessao(backend, decisor)
    sessao.iniciar("espera", em_thread=False)
    r = sessao.retrato()
    assert r["estado"] == "concluido"
    assert not any("LOOP DETECTADO" in h for h in r["historico"])


def test_teto_total_da_vigia_encerra_com_limite(monkeypatch):
    monkeypatch.setattr(agente_ui, "VIGIA_TOTAL_MAX", 0.05)
    backend = desktop_backend.BackendDesktopFalso(capturas=[VAZIA])
    vigia = {"acao": "vigiar", "intervalo": 0.01, "espera_max": 0.03}
    sessao = _sessao(backend, Decisor([dict(vigia) for _ in range(20)]))
    sessao.iniciar("espera", em_thread=False)
    r = sessao.retrato()
    assert r["estado"] == "limite" and "vigiei" in r["mensagem"]


def test_cancelar_durante_a_vigia_para_rapido():
    backend = desktop_backend.BackendDesktopFalso(capturas=[VAZIA])
    sessao = _sessao(backend, Decisor([{"acao": "vigiar", "intervalo": 30, "espera_max": 600}]))
    sessao.iniciar("espera", em_thread=True)
    limite = time.monotonic() + 3
    while sessao.retrato()["estado"] != "vigiando" and time.monotonic() < limite:
        time.sleep(0.01)
    assert sessao.retrato()["estado"] == "vigiando"
    inicio = time.monotonic()
    sessao.cancelar()
    assert sessao.aguardar(3)
    assert time.monotonic() - inicio < 2.5
    assert sessao.retrato()["estado"] == "cancelado"


def test_instrucao_do_vitor_acorda_a_vigia():
    backend = desktop_backend.BackendDesktopFalso(capturas=[VAZIA])
    decisor = Decisor([{"acao": "vigiar", "intervalo": 30, "espera_max": 600}])
    sessao = _sessao(backend, decisor)
    sessao.iniciar("espera", em_thread=True)
    limite = time.monotonic() + 3
    while sessao.retrato()["estado"] != "vigiando" and time.monotonic() < limite:
        time.sleep(0.01)
    sessao.enviar_mensagem("pode parar, já resolvi")
    assert sessao.aguardar(3)
    assert decisor.chamadas == 2
    assert any("INSTRUÇÃO AO VIVO" in h for h in sessao.retrato()["historico"])


def test_tempo_vigiando_nao_dispara_o_watchdog_de_progresso():
    backend = desktop_backend.BackendDesktopFalso(capturas=[VAZIA])
    decisor = Decisor([{"acao": "vigiar", "intervalo": 0.01, "espera_max": 0.4}])
    sessao = agente_ui.SessaoAgenteUI(backend=backend, decisor=decisor, intervalo_passos=0,
                                      timeout_total=30, timeout_sem_progresso=0.1, verificar_cliques=False,
                                      renovar_limites=False)
    sessao.iniciar("espera", em_thread=False)
    assert sessao.retrato()["estado"] == "concluido"


@pytest.mark.parametrize("texto,esperado", [
    ("C2:F5", (0.2, 0.2, 0.6, 0.6)), ("F5:C2", (0.2, 0.2, 0.6, 0.6)),
    ("", None), ("Z9:A0", None), ("A0", None),
])
def test_area_da_grade(texto, esperado):
    area = agente_ui.SessaoAgenteUI._area_vigia(texto)
    assert (area is None) if esperado is None else area == pytest.approx(esperado)


def test_usar_monitor_fixa_o_backend_e_registra():
    class Backend(desktop_backend.BackendDesktopFalso):
        fixado = None

        def fixar_monitor(self, numero):
            Backend.fixado = numero
            return {"numero": numero, "nome": "DP-1"}

    backend = Backend(capturas=[VAZIA])
    decisor = Decisor([{"acao": "usar_monitor", "numero": 2}, {"acao": "concluido", "mensagem": "ok"}])
    sessao = _sessao(backend, decisor)
    sessao.iniciar("vigia minha segunda tela", em_thread=False)
    assert Backend.fixado == 2
    assert any("MONITOR FIXADO" in h and "DP-1" in h for h in sessao.retrato()["historico"])


def test_recorte_do_monitor_fixo_no_kde(tmp_path, monkeypatch):
    """Dois monitores com escalas diferentes: o recorte pega só o segundo, no tamanho lógico."""
    b = desktop_backend.BackendKDEWayland.__new__(desktop_backend.BackendKDEWayland)
    b.spectacle = "spectacle"
    b._saida_fixa = "DP-1"
    saidas = [
        {"name": "HDMI-A-2", "pos": {"x": 0, "y": 0}, "scale": 1.25, "priority": 1,
         "size": {"width": 1920, "height": 1080}},
        {"name": "DP-1", "pos": {"x": 1536, "y": 0}, "scale": 1, "priority": 2,
         "size": {"width": 1280, "height": 1024}},
    ]
    monkeypatch.setattr(b, "_saidas_kscreen", lambda: saidas)

    def rodar(argumentos, timeout=0):
        tudo = Image.new("RGB", (5632, 2048), (0, 0, 255))        # escala 2x, como o Spectacle real
        tudo.paste((255, 0, 0), (3072, 0, 5632, 2048))            # o DP-1 em vermelho
        tudo.save(argumentos[-1])

    monkeypatch.setattr(b, "_rodar", rodar)
    imagem = b._capturar_saida_fixa(str(tmp_path / "x.png"), False)
    assert imagem.size == (1280, 1024)
    assert imagem.getpixel((5, 5)) == (255, 0, 0) and imagem.getpixel((1275, 1019)) == (255, 0, 0)
    assert b._ultima_geometria == {"left": 1536, "top": 0, "width": 1280, "height": 1024}
    assert b.fixar_monitor(2)["nome"] == "DP-1" and b.fixar_monitor(1)["nome"] == "HDMI-A-2"
    with pytest.raises(desktop_backend.ErroBackendDesktop):
        b.fixar_monitor(3)


def _sessao_com_push(backend, decisor, avisos, **kw):
    return agente_ui.SessaoAgenteUI(backend=backend, decisor=decisor, intervalo_passos=0,
                                    timeout_total=30, timeout_sem_progresso=30, verificar_cliques=False,
                                    avisar_celular=lambda t, x: avisos.append((t, x)),
                                    presenca=lambda: False, **kw)


def _esperar_avisos(avisos, n=1):
    limite = time.monotonic() + 2
    while len(avisos) < n and time.monotonic() < limite:
        time.sleep(0.01)


def test_vigia_concluida_no_pc_avisa_o_celular():
    avisos = []
    decisor = Decisor([{"acao": "vigiar", "intervalo": 0.01, "espera_max": 0.03},
                       {"acao": "concluido", "mensagem": "O Claude terminou a tarefa"}])
    sessao = _sessao_com_push(desktop_backend.BackendDesktopFalso(capturas=[VAZIA]), decisor, avisos)
    sessao.iniciar("vigia o claude code", em_thread=False)
    _esperar_avisos(avisos)
    # Título fixo "Emily": a mensagem é a própria fala dela, sem cabeçalho de relatório.
    assert avisos == [("Emily", "O Claude terminou a tarefa")]


def test_tarefa_sem_vigia_com_o_vitor_longe_vai_pro_celular():
    """Regra nova: com o PC sem ninguém, todo aviso sai no celular (não só os de vigia)."""
    avisos = []
    sessao = _sessao_com_push(desktop_backend.BackendDesktopFalso(capturas=[VAZIA]),
                              Decisor([{"acao": "concluido", "mensagem": "abri o firefox"}]), avisos)
    sessao.iniciar("abre o firefox", em_thread=False)
    _esperar_avisos(avisos)
    assert avisos == [("Emily", "abri o firefox")]


def test_tarefa_do_celular_nao_duplica_o_aviso():
    avisos = []
    decisor = Decisor([{"acao": "vigiar", "intervalo": 0.01, "espera_max": 0.03},
                       {"acao": "concluido", "mensagem": "ok"}])
    sessao = _sessao_com_push(desktop_backend.BackendDesktopFalso(capturas=[VAZIA]), decisor, avisos)
    sessao.iniciar("vigia", em_thread=False, action_id="acao-do-celular")
    time.sleep(0.1)
    assert avisos == []


def test_limite_da_vigia_avisa_o_celular(monkeypatch):
    monkeypatch.setattr(agente_ui, "VIGIA_TOTAL_MAX", 0.05)
    avisos = []
    vigia = {"acao": "vigiar", "intervalo": 0.01, "espera_max": 0.03}
    sessao = _sessao_com_push(desktop_backend.BackendDesktopFalso(capturas=[VAZIA]),
                              Decisor([dict(vigia) for _ in range(20)]), avisos)
    sessao.iniciar("espera", em_thread=False)
    _esperar_avisos(avisos)
    assert avisos and avisos[0][0] == "Emily" and "vigiei" in avisos[0][1]


def test_prompt_aprova_pasta_temporaria_e_reconhece_fim_do_claude():
    import inspect
    import modelo
    fonte = inspect.getsource(modelo)
    assert "pastas temporárias ($TMPDIR" in fonte and "se o alvo for temporário" in fonte
    assert "Tarefa concluída" in fonte and "Aguardando o Claude" in fonte
    assert "Nunca volte a vigiar um trabalho que já terminou" in fonte
