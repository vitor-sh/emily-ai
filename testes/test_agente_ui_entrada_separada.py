"""Mouse do Vitor separado do da Emily, janela alvo na frente e tarefa visual no chat."""

from __future__ import annotations

import base64
import sys
import threading
from io import BytesIO
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import agente_ui  # noqa: E402
import desktop_backend  # noqa: E402
import entrada_windows  # noqa: E402
import ferramentas  # noqa: E402

GEOMETRIA = {"left": 0, "top": 0, "width": 1280, "height": 720}


def _png(cor=(40, 40, 40)) -> str:
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (1280, 720), cor).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture(autouse=True)
def _sem_contexto(monkeypatch):
    monkeypatch.setattr(agente_ui, "_contexto_fixo_padrao", lambda: "")


class Decisor:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = 0

    def __call__(self, imagem, objetivo, historico, contexto, fixo, **extras):
        self.chamadas += 1
        return self.respostas.pop(0) if self.respostas else {"acao": "concluido", "mensagem": "ok"}


class VigiaFalso:
    """Simula o Vitor mexendo no mouse entre a captura e a ação."""

    def __init__(self, mexidas_por_contagem=(), largou=True):
        self.ativo = True
        self._n = 0
        self._mexidas = list(mexidas_por_contagem)
        self.largou = largou
        self.esperas = 0

    def iniciar(self):
        return True

    def parar(self):
        self.ativo = False

    def contagem(self):
        # Cada leitura pode "ver" uma mexida nova, na ordem da lista.
        if self._mexidas:
            self._n += self._mexidas.pop(0)
        return self._n

    def esperar_vitor_largar(self, cancelar=None, **kw):
        self.esperas += 1
        return self.largou


def _sessao(decisor, vigia=None, capturas=3):
    backend = desktop_backend.BackendDesktopFalso(
        capturas=[_png((40 + i, 40, 40)) for i in range(capturas)], geometria=GEOMETRIA)
    sessao = agente_ui.SessaoAgenteUI(
        backend=backend, decisor=decisor, localizador=lambda *a: None, intervalo_passos=0,
        timeout_total=30, timeout_sem_progresso=30, verificar_resultado=False,
        verificar_cliques=False, renovar_limites=False)
    sessao._vigia_entrada = vigia
    return sessao, backend


# ── mouse separado ──────────────────────────────────────────────────

def test_clicar_e_voltar_manda_ida_clique_e_volta_num_lote_so(monkeypatch):
    lotes = []
    monkeypatch.setattr(entrada_windows, "posicao_cursor", lambda: (50, 60))
    monkeypatch.setattr(entrada_windows, "_absoluto", lambda x, y: (x * 10, y * 10))
    monkeypatch.setattr(entrada_windows, "_enviar", lambda entradas: lotes.append(entradas))

    entrada_windows.clicar_e_voltar(300, 400, cliques=2)

    assert len(lotes) == 1
    pontos = [(e.u.mi.dx, e.u.mi.dy) for e in lotes[0]]
    # vai até o alvo, desce/sobe duas vezes e volta para onde o Vitor deixou o mouse
    assert pontos[0] == (3000, 4000) and pontos[-1] == (500, 600)
    assert len(lotes[0]) == 1 + 2 * 2 + 1
    flags = [e.u.mi.dwFlags & 0x0006 for e in lotes[0][1:-1]]
    assert flags == [0x0002, 0x0004, 0x0002, 0x0004]


def test_rolar_e_voltar_devolve_o_cursor(monkeypatch):
    lotes = []
    monkeypatch.setattr(entrada_windows, "posicao_cursor", lambda: (5, 6))
    monkeypatch.setattr(entrada_windows, "_absoluto", lambda x, y: (x, y))
    monkeypatch.setattr(entrada_windows, "_enviar", lambda entradas: lotes.append(entradas))

    entrada_windows.rolar_e_voltar(100, 200, -1)

    (lote,) = lotes
    assert (lote[0].u.mi.dx, lote[0].u.mi.dy) == (100, 200)
    assert lote[1].u.mi.dwFlags & 0x0800 and lote[1].u.mi.mouseData == (-120) & 0xFFFFFFFF
    assert (lote[-1].u.mi.dx, lote[-1].u.mi.dy) == (5, 6)


def test_backend_com_mouse_separado_nao_arrasta_o_cursor(monkeypatch):
    backend = desktop_backend.BackendPyAutoGUI.__new__(desktop_backend.BackendPyAutoGUI)
    monkeypatch.setattr(desktop_backend.BackendPyAutoGUI, "_mouse_separado", True)
    monkeypatch.setattr(backend, "_py", lambda: pytest.fail("pyautogui não pode mexer no mouse real"),
                        raising=False)
    feitos, rolagens = [], []
    monkeypatch.setattr(entrada_windows, "clicar_e_voltar", lambda x, y, botao="left", cliques=1:
                        feitos.append((x, y, botao, cliques)))
    monkeypatch.setattr(entrada_windows, "rolar_e_voltar", lambda x, y, q: rolagens.append((x, y, q)))

    backend.mover(10, 20, 0.3)
    backend.clicar(10, 20, "right", 1)
    backend.rolar_em(10, 20, -15)

    assert feitos == [(10, 20, "right", 1)]
    assert rolagens == [(10, 20, -1)]


def test_vigia_sem_mexida_nao_espera():
    vigia = entrada_windows.VigiaEntrada()
    vigia.ativo = True
    assert vigia.esperar_vitor_largar(quieto=0.5, maximo=0.1)


def test_vigia_espera_o_vitor_largar_e_desiste_no_maximo(monkeypatch):
    vigia = entrada_windows.VigiaEntrada()
    vigia.ativo = True
    vigia._marcar()
    assert vigia.contagem() == 1
    assert not vigia.esperar_vitor_largar(quieto=5.0, maximo=0.15)


def test_vigia_cancelado_para_de_esperar():
    vigia = entrada_windows.VigiaEntrada()
    vigia.ativo = True
    vigia._marcar()
    cancelar = threading.Event()
    cancelar.set()
    assert not vigia.esperar_vitor_largar(cancelar, quieto=5.0, maximo=5.0)


# ── agente: o Vitor mexeu depois da captura ─────────────────────────

def test_mexida_do_vitor_depois_da_captura_adia_a_acao_e_olha_de_novo():
    clique = {"acao": "clicar", "x": 100, "y": 100, "descricao": "botão"}
    decisor = Decisor([clique, clique])
    # contagem lida: início (0), pós-captura 1 (0), conferência (1 = mexeu),
    # depois da espera (1), pós-captura 2 (1), conferência (1 = parado)
    vigia = VigiaFalso([0, 0, 1])
    sessao, backend = _sessao(decisor, vigia)

    sessao.iniciar("teste", em_thread=False)

    assert [a[1] for a in backend.acoes if a[0] == "clicar"] == [(100, 100)]
    assert vigia.esperas == 1
    passos = sessao.retrato()["passos"]
    assert passos[0]["resultado"] == "falha" and "mexeu no mouse" in passos[0]["detalhe"]
    assert passos[1]["resultado"] == "ok"


def test_vitor_que_nao_larga_o_mouse_adia_sem_clicar():
    clique = {"acao": "clicar", "x": 100, "y": 100, "descricao": "botão"}
    vigia = VigiaFalso([0, 0, 1], largou=False)
    sessao, backend = _sessao(Decisor([clique]), vigia)

    sessao.iniciar("teste", em_thread=False)

    assert not [a for a in backend.acoes if a[0] == "clicar"]
    assert "continua usando" in sessao.retrato()["passos"][0]["detalhe"]


def test_esc_fisico_cancela_a_tarefa():
    sessao, _ = _sessao(Decisor([{"acao": "esperar", "tempo": 5}]))
    sessao.estado.estado = "rodando"
    sessao._esc_fisico()
    assert sessao._cancelar.is_set()
    assert any("Esc" in h for h in sessao._historico)


# ── janela alvo ────────────────────────────────────────────────────

def test_janela_alvo_volta_para_a_frente_antes_de_cada_captura(monkeypatch):
    import janelas_windows
    monkeypatch.setattr(agente_ui.os, "name", "nt")
    trazidas = []
    monkeypatch.setattr(janelas_windows, "janela_em_foco", lambda: 999)
    monkeypatch.setattr(janelas_windows, "trazer_para_frente", lambda hwnd, tempo=1.5: trazidas.append(hwnd) or True)
    sessao, _ = _sessao(Decisor([]))
    sessao._definir_alvo(janelas_windows.Janela(42, "Steam", 1, "steam.exe"))

    sessao._trazer_alvo_para_frente()

    assert trazidas == [42]
    assert "Trabalhando na janela: Steam" in sessao._contexto_telas


def test_janela_alvo_ja_na_frente_nao_e_mexida(monkeypatch):
    import janelas_windows
    monkeypatch.setattr(agente_ui.os, "name", "nt")
    monkeypatch.setattr(janelas_windows, "janela_em_foco", lambda: 42)
    monkeypatch.setattr(janelas_windows, "trazer_para_frente", lambda *a, **k: pytest.fail("já estava na frente"))
    sessao, _ = _sessao(Decisor([]))
    sessao._janela_alvo = 42
    sessao._trazer_alvo_para_frente()


def test_abrir_app_no_windows_usa_o_catalogo_e_define_o_alvo(monkeypatch):
    import janelas_windows
    janela = janelas_windows.Janela(77, "Steam", 1, "steamwebhelper.exe")
    pedidos = []

    def abrir(nome, cancelar=None, **kw):
        pedidos.append(nome)
        return janelas_windows.ResultadoAbrir(True, "abri 'Steam'", janela)

    monkeypatch.setattr(janelas_windows, "abrir_ou_focar", abrir)
    monkeypatch.setattr(janelas_windows, "janelas_do_app", lambda nome, janelas=None: [])
    monkeypatch.setattr(agente_ui.SessaoAgenteUI, "_usa_janelas_windows", lambda self: True)
    monkeypatch.setattr(agente_ui.SessaoAgenteUI, "_trazer_alvo_para_frente", lambda self: None)
    decisor = Decisor([{"acao": "abrir_app", "texto": "steam", "descricao": "abrir a Steam"}])
    sessao, backend = _sessao(decisor)

    sessao.iniciar("abre a steam", em_thread=False)

    assert pedidos == ["steam"]
    assert sessao._janela_alvo == 77
    assert any("JANELA ALVO" in h for h in sessao.retrato()["historico"])
    # Nada de Win+R, terminal ou "start steam".
    assert not [a for a in backend.acoes if a[0] in {"atalho", "digitar"}]


# ── tarefa visual dentro do chat ────────────────────────────────────

class SessaoFalsa:
    def __init__(self, estados):
        self.estados = list(estados)
        self.mensagens = []

    def aguardar(self, timeout=None):
        return False


def test_chat_acompanha_o_agente_ate_o_fim_e_devolve_o_resumo(monkeypatch):
    estados = [
        {"ativo": True, "estado": "rodando", "mensagem": "Analisando a tela", "passos": []},
        {"ativo": True, "estado": "executando", "passos": [
            {"numero": 1, "descricao": "abrir a Steam", "resultado": "executando"}]},
        {"ativo": True, "estado": "executando", "passos": [
            {"numero": 1, "descricao": "abrir a Steam", "resultado": "ok"},
            {"numero": 2, "descricao": "clicar em Biblioteca", "resultado": "executando"}]},
    ]
    final = {"ativo": False, "estado": "concluido", "mensagem": "Biblioteca aberta", "passos": [
        {"numero": 1, "descricao": "abrir a Steam", "resultado": "ok"},
        {"numero": 2, "descricao": "clicar em Biblioteca", "resultado": "ok"}],
        "historico": ["Passo 1: abriu", "Passo 2: clicou"]}
    fila = estados + [final, final]
    monkeypatch.setattr(agente_ui, "estado_agente_ui", lambda miniaturas=True: fila.pop(0) if len(fila) > 1 else fila[0])
    monkeypatch.setattr(agente_ui, "sessao_agente_ui", lambda: SessaoFalsa([]))
    eventos = []

    resultado = ferramentas._acompanhar_agente_visual(lambda fase, dados: eventos.append((fase, dados)))

    textos = [d["texto"] for f, d in eventos if f == "etapa"]
    assert textos == ["Analisando a tela", "Passo 1: abrir a Steam", "Passo 2: clicar em Biblioteca"]
    assert all(d["ferramenta"] == "executar_na_tela" for _, d in eventos)
    assert resultado.ok and "concluido" in resultado.texto and "2 de 2" in resultado.texto
    assert "Biblioteca aberta" in resultado.texto


def test_chat_parado_pelo_vitor_encerra_o_agente(monkeypatch):
    import modelo
    monkeypatch.setattr(agente_ui, "estado_agente_ui",
                        lambda miniaturas=True: {"ativo": True, "estado": "rodando", "passos": []})
    monkeypatch.setattr(agente_ui, "sessao_agente_ui", lambda: SessaoFalsa([]))
    parou = []
    monkeypatch.setattr(agente_ui, "parar_agente_ui", lambda: parou.append(True) or "ok")
    monkeypatch.setattr(modelo, "turno_cancelado", threading.Event())
    modelo.turno_cancelado.set()

    resultado = ferramentas._acompanhar_agente_visual(None)

    assert parou == [True]
    assert not resultado.ok and resultado.erro == "cancelado"


def test_mensagem_do_vitor_no_chat_vai_ao_agente_ao_vivo(monkeypatch):
    import modelo
    estados = [{"ativo": True, "estado": "rodando", "passos": []},
               {"ativo": False, "estado": "concluido", "passos": [], "historico": []},
               {"ativo": False, "estado": "concluido", "passos": [], "historico": []}]
    monkeypatch.setattr(agente_ui, "estado_agente_ui", lambda miniaturas=True: estados.pop(0))
    monkeypatch.setattr(agente_ui, "sessao_agente_ui", lambda: SessaoFalsa([]))
    monkeypatch.setattr(modelo, "turno_cancelado", threading.Event())
    monkeypatch.setattr(modelo, "web_turno_cid_do_laco", lambda: "c1")
    pendentes = ["usa a conta secundária"]
    monkeypatch.setattr(modelo, "web_turno_pendente", lambda cid: cid == "c1" and bool(pendentes))
    monkeypatch.setattr(modelo, "web_turno_drenar", lambda cid: [pendentes.pop()])
    recebidas = []
    monkeypatch.setattr(agente_ui, "enviar_mensagem_ao_vivo", lambda m: recebidas.append(m) or True)

    resultado = ferramentas._acompanhar_agente_visual(None)

    assert recebidas == ["usa a conta secundária"]
    assert "usa a conta secundária" in resultado.texto


def test_executor_liga_o_acompanhamento_so_no_chat(monkeypatch):
    chamadas = []

    def falso(objetivo, progresso=None, _acompanhar=False):
        chamadas.append((objetivo, _acompanhar, progresso))
        return "ok"

    ferramenta = ferramentas.CATALOGO["executar_na_tela"]
    monkeypatch.setattr(ferramenta, "executar", falso)
    progresso = lambda f, d: None  # noqa: E731
    ferramentas._executar_estruturado("executar_na_tela", {"objetivo": "abrir a steam"},
                                      {"acompanhar_agente_visual": True, "on_progresso": progresso,
                                       "pedido_explicito": True})
    ferramentas._executar_estruturado("executar_na_tela", {"objetivo": "abrir a steam"},
                                      {"pedido_explicito": True, "on_progresso": progresso})
    assert [(o, a) for o, a, _ in chamadas] == [("abrir a steam", True), ("abrir a steam", False)]
    assert chamadas[0][2] is progresso


def test_dica_do_botao_do_agente_visual_vale_um_turno_so():
    import modelo
    modelo.marcar_pedido_agente_visual("c9")
    assert "executar_na_tela" in modelo._consumir_dica_agente_visual("c9")
    assert modelo._consumir_dica_agente_visual("c9") == ""


# ── trava do navegador pessoal x agente visual pedido pelo Vitor ────

OBJETIVO_SITE = "Abra o navegador e acesse https://gamebanana.com para procurar um mod"


def test_trava_de_programacao_ainda_bloqueia_agente_visual_no_navegador_sem_pedido():
    contexto = {"so_navegador_interno": True}
    bloqueio = ferramentas.bloqueio_navegador_pessoal("executar_na_tela", {"objetivo": OBJETIVO_SITE}, contexto)
    assert bloqueio is not None and bloqueio.erro == "navegador_pessoal_na_programacao"


def test_agente_visual_pedido_pelo_vitor_passa_pela_trava():
    contexto = {"so_navegador_interno": True, "agente_visual_pedido": True}
    assert ferramentas.bloqueio_navegador_pessoal("executar_na_tela", {"objetivo": OBJETIVO_SITE}, contexto) is None
    # A liberação vale só para o agente visual, não para abrir abas do navegador pessoal.
    assert ferramentas.bloqueio_navegador_pessoal(
        "abrir_site_em_nova_aba", {"url": "https://gamebanana.com"}, contexto) is not None


@pytest.mark.parametrize("texto", [
    "É um teste do seu agente visual",
    "usa o agente visual pra entrar no site",
    "faz isso pelo mouse",
    "quero que use o controle visual",
])
def test_pedido_explicito_do_agente_visual_e_reconhecido(texto):
    import modelo
    assert modelo.pede_agente_visual(texto)


@pytest.mark.parametrize("texto", [
    "abre o site do gamebanana",
    "o mouse tá travando, o que pode ser?",
    "me mostra as notificações do github",
])
def test_pedido_comum_nao_e_pedido_do_agente_visual(texto):
    import modelo
    assert not modelo.pede_agente_visual(texto)


def _contexto_do_turno(monkeypatch, texto, dica=False):
    """Roda o começo de conversar_com_ferramentas e devolve o contexto do Motor."""
    import laco_ferramentas
    import modelo
    capturado = {}

    class Parar(Exception):
        pass

    original = laco_ferramentas.Motor.__init__

    def init(self, *a, **kw):
        original(self, *a, **kw)
        capturado.update(self._contexto_execucao)
        raise Parar

    monkeypatch.setattr(laco_ferramentas.Motor, "__init__", init)
    monkeypatch.setattr(modelo, "web_turno_cid_do_laco", lambda: "c-teste")
    if dica:
        modelo.marcar_pedido_agente_visual("c-teste")
    with pytest.raises(Parar):
        modelo.conversar_com_ferramentas(texto, canal="web")
    modelo._consumir_dica_agente_visual("c-teste")
    return capturado


def test_palavra_teste_nao_liga_mais_a_trava_do_navegador(monkeypatch):
    contexto = _contexto_do_turno(monkeypatch, "Oii! Faz um teste: abre o gamebanana e procura um mod")
    assert contexto["so_navegador_interno"] is False
    assert contexto["agente_visual_pedido"] is False


def test_turno_pedindo_o_agente_visual_marca_o_pedido(monkeypatch):
    contexto = _contexto_do_turno(monkeypatch, "É um teste do seu agente visual: entra no gamebanana")
    assert contexto["agente_visual_pedido"] is True


def test_turno_vindo_do_painel_marca_o_pedido(monkeypatch):
    contexto = _contexto_do_turno(monkeypatch, "procura um mod de multiplayer no gamebanana", dica=True)
    assert contexto["agente_visual_pedido"] is True


def test_pedido_de_implementacao_continua_com_a_trava(monkeypatch):
    contexto = _contexto_do_turno(monkeypatch, "implementa a função de login no modelo.py")
    assert contexto["so_navegador_interno"] is True
    assert contexto["agente_visual_pedido"] is False
