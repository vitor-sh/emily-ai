"""Percepção (acessibilidade + marcas), localizador separado, reflexão, memória visual e painel."""

from __future__ import annotations

import base64
import sys
from io import BytesIO
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import agente_ui  # noqa: E402
import desktop_backend  # noqa: E402
import percepcao_ui  # noqa: E402

GEOMETRIA = {"left": 0, "top": 0, "width": 1280, "height": 720}


def _png(cor=(40, 40, 40)) -> str:
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (1280, 720), cor).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class LeitorFalso:
    def __init__(self, itens):
        self.itens = itens

    def ler(self, geometria):
        return [dict(i) for i in self.itens]


ITENS = [
    {"papel": "botão", "nome": "Salvar", "x": 100, "y": 50, "largura": 80, "altura": 30},
    {"papel": "botão", "nome": "Cancelar", "x": 200, "y": 50, "largura": 80, "altura": 30},
    {"papel": "campo", "nome": "Pesquisar", "x": 400, "y": 50, "largura": 200, "altura": 30},
    {"papel": "aba", "nome": "Geral", "x": 10, "y": 10, "largura": 60, "altura": 24},
    {"papel": "botão", "nome": "Desabilitado", "x": 10, "y": 300, "largura": 60, "altura": 24,
     "habilitado": False},
    {"papel": "botão", "nome": "Fora", "x": 5000, "y": 10, "largura": 60, "altura": 24},
]


@pytest.fixture(autouse=True)
def _sem_contexto(monkeypatch):
    monkeypatch.setattr(agente_ui, "_contexto_fixo_padrao", lambda: "")


def _percepcao():
    return percepcao_ui.PercepcaoUI(leitor=LeitorFalso(ITENS), usar_ocr=False)


def test_percepcao_numera_em_ordem_de_leitura_e_filtra_invisiveis():
    resultado = _percepcao().perceber(_png(), GEOMETRIA)

    nomes = [e.nome for e in resultado.elementos]
    assert nomes == ["Geral", "Salvar", "Cancelar", "Pesquisar"]
    assert [e.numero for e in resultado.elementos] == [1, 2, 3, 4]
    assert resultado.por_numero(2).centro == (140, 65)
    assert '[2] botão "Salvar"' in resultado.texto()
    # As marcas mudam a imagem enviada ao modelo.
    assert resultado.imagem != _png()


def test_marcas_ficam_em_cima_do_elemento():
    from PIL import Image
    resultado = _percepcao().perceber(_png((0, 0, 0)), GEOMETRIA)
    figura = Image.open(BytesIO(base64.b64decode(resultado.imagem))).convert("RGB")
    # Borda esquerda da caixa do "Salvar" (x=100, y=50..80) pintada de ciano.
    r, g, b = figura.getpixel((100, 70))
    assert b > 200 and g > 150 and r < 60
    assert figura.getpixel((140, 65)) == (0, 0, 0)  # centro livre: texto continua visível


def test_localizar_por_nome_exige_nome_unico():
    elementos = _percepcao().perceber(_png(), GEOMETRIA).elementos
    assert percepcao_ui.localizar_por_nome(elementos, "botão Salvar").nome == "Salvar"
    assert percepcao_ui.localizar_por_nome(elementos, "inexistente") is None
    duplicados = elementos + [percepcao_ui.ElementoUI(9, "botão", "Salvar", 0, 600, 10, 10)]
    assert percepcao_ui.localizar_por_nome(duplicados, "Salvar") is None


def test_ocr_agrupa_linhas_e_ignora_rotulos_da_grade():
    tsv = "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext\n"
    tsv += "5\t1\t1\t1\t1\t1\t10\t20\t30\t10\t95\tAbrir\n"
    tsv += "5\t1\t1\t1\t1\t2\t45\t20\t40\t10\t91\tarquivo\n"
    tsv += "5\t1\t1\t1\t2\t1\t0\t0\t12\t10\t96\tB3\n"
    tsv += "5\t1\t1\t1\t3\t1\t0\t50\t12\t10\t20\tlixo\n"
    linhas = percepcao_ui.agrupar_linhas_ocr(tsv, 2.0, 2.0, 100, 0)
    assert len(linhas) == 1
    assert linhas[0]["nome"] == "Abrir arquivo"
    assert (linhas[0]["x"], linhas[0]["y"], linhas[0]["largura"]) == (120, 40, 150)
    assert linhas[0]["posicao_confiavel"] is False


class Decisor:
    """Decisor que aceita percepção, igual ao padrão, e grava o que recebeu."""

    aceita_percepcao = True

    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    def __call__(self, imagem, objetivo, historico, contexto, fixo, **extras):
        self.chamadas.append({"imagem": imagem, "historico": list(historico), **extras})
        return self.respostas.pop(0) if self.respostas else {"acao": "concluido", "mensagem": "ok"}


def _sessao(decisor, localizador=None, **kw):
    backend = desktop_backend.BackendDesktopFalso(capturas=[_png(), _png((60, 60, 60))], geometria=GEOMETRIA)
    sessao = agente_ui.SessaoAgenteUI(
        backend=backend, decisor=decisor, percepcao=_percepcao(),
        localizador=localizador or (lambda *a: None),
        intervalo_passos=0, timeout_total=30, timeout_sem_progresso=30,
        verificar_resultado=False, renovar_limites=False, **kw,
    )
    return sessao, backend


def _cliques(backend):
    return [a[1] for a in backend.acoes if a[0] == "clicar"]


def test_clique_por_numero_usa_posicao_exata_sem_zoom():
    decisor = Decisor([{"acao": "clicar", "elemento": 2, "descricao": "Salvar",
                        "pensamento": "salvar o arquivo"}])
    sessao, backend = _sessao(decisor, verificar_cliques=True)

    assert sessao.iniciar("salvar", em_thread=False)

    assert _cliques(backend) == [(140, 65)]
    assert not any(a[0] == "capturar_verificacao" for a in backend.acoes)
    assert '[2] botão "Salvar"' in decisor.chamadas[0]["elementos_texto"]
    passo = sessao.retrato()["passos"][0]
    assert passo["resultado"] == "ok" and "Salvar" in passo["alvo"]
    assert passo["pensamento"] == "salvar o arquivo"
    assert passo["miniatura"]  # JPEG do passo com o alvo marcado
    assert "miniatura" not in sessao.retrato(miniaturas=False)["passos"][0]


def test_numero_inexistente_falha_sem_clicar():
    decisor = Decisor([{"acao": "clicar", "elemento": 42, "descricao": "?"}])
    sessao, backend = _sessao(decisor)
    sessao.iniciar("x", em_thread=False)
    assert _cliques(backend) == []
    assert sessao.retrato()["passos"][0]["resultado"] == "falha"


def test_alvo_por_nome_resolve_sem_chamar_localizador():
    chamadas = []
    decisor = Decisor([{"acao": "clicar", "alvo": "botão Cancelar", "descricao": "cancelar"}])
    sessao, backend = _sessao(decisor, localizador=lambda *a: chamadas.append(a))
    sessao.iniciar("x", em_thread=False)
    assert _cliques(backend) == [(240, 65)]
    assert chamadas == []


def test_alvo_desconhecido_vai_pro_localizador_separado():
    chamadas = []

    def localizador(imagem, alvo, elementos):
        chamadas.append(alvo)
        return {"encontrado": True, "celula": "J9", "offset_x": 50, "offset_y": 50}

    decisor = Decisor([{"acao": "clicar", "alvo": "ícone de engrenagem", "descricao": "config"}])
    # Posição vinda da grade não é exata: na sessão real passa pelo zoom de
    # conferência. Aqui o teste cobre só o encaminhamento ao localizador.
    sessao, backend = _sessao(decisor, localizador=localizador, verificar_cliques=False)
    sessao.iniciar("x", em_thread=False)
    assert chamadas == ["ícone de engrenagem"]
    assert _cliques(backend) == [(1216, 684)]


def test_alvo_da_grade_ainda_passa_pelo_zoom():
    decisor = Decisor([{"acao": "clicar", "alvo": "engrenagem", "descricao": "config"}])
    sessao, backend = _sessao(
        decisor, verificar_cliques=True,
        localizador=lambda *a: {"encontrado": True, "celula": "J9", "offset_x": 50, "offset_y": 50},
    )
    sessao.iniciar("x", em_thread=False)
    assert ("capturar_verificacao", (1216, 684), {}) in backend.acoes
    assert _cliques(backend) == []  # o decisor falso não confirmou o alvo


def test_localizador_sem_resultado_nao_clica():
    decisor = Decisor([{"acao": "clicar", "alvo": "fantasma", "descricao": "x"}])
    sessao, backend = _sessao(decisor, localizador=lambda *a: {"encontrado": False, "motivo": "não vi"})
    sessao.iniciar("x", em_thread=False)
    assert _cliques(backend) == []
    assert "não vi" in sessao.retrato()["passos"][0]["detalhe"]


def test_destrutiva_por_numero_ainda_passa_pela_conferencia():
    decisor = Decisor([{"acao": "clicar", "elemento": 2, "destrutiva": True, "descricao": "apagar"}])
    sessao, backend = _sessao(decisor, verificar_cliques=True, timeout_confirmacao_destrutiva=0.05)
    sessao.iniciar("apagar", em_thread=False)
    assert _cliques(backend) == []  # sem confirmação humana, nada é clicado


def test_reflexao_marca_sem_efeito_e_alerta_loop():
    decisor = Decisor([
        {"acao": "clicar", "elemento": 2, "descricao": "a"},
        {"acao": "clicar", "elemento": 3, "descricao": "b", "anterior_funcionou": False,
         "reflexao": "a tela não mudou"},
        {"acao": "clicar", "elemento": 4, "descricao": "c", "anterior_funcionou": False,
         "reflexao": "de novo nada"},
    ])
    sessao, _ = _sessao(decisor)
    sessao.iniciar("x", em_thread=False)
    passos = sessao.retrato()["passos"]
    assert [p["resultado"] for p in passos] == ["sem_efeito", "sem_efeito", "ok"]
    historico = " ".join(sessao.retrato()["historico"])
    assert "REFLEXÃO antes do passo 2: a tela não mudou" in historico
    assert "ALERTA DE LOOP" in historico


def test_memoria_visual_envia_prints_anteriores():
    decisor = Decisor([
        {"acao": "clicar", "elemento": 2, "descricao": "a"},
        {"acao": "clicar", "elemento": 3, "descricao": "b"},
    ])
    sessao, _ = _sessao(decisor)
    sessao.iniciar("x", em_thread=False)
    assert "imagens_anteriores" not in decisor.chamadas[0]
    assert len(decisor.chamadas[1]["imagens_anteriores"]) == 1
    assert len(decisor.chamadas[2]["imagens_anteriores"]) == 2


def test_sem_percepcao_a_grade_continua_igual():
    decisor = Decisor([{"acao": "clicar", "celula": "A0", "offset_x": 50, "offset_y": 50, "descricao": "a"}])
    backend = desktop_backend.BackendDesktopFalso(capturas=["captura-falsa"], geometria=GEOMETRIA)
    sessao = agente_ui.SessaoAgenteUI(backend=backend, decisor=decisor, intervalo_passos=0,
                                      verificar_cliques=False, verificar_resultado=False)
    assert sessao.percepcao is None
    sessao.iniciar("x", em_thread=False)
    assert _cliques(backend) == [(64, 36)]


def test_prompt_inclui_elementos_memoria_e_reflexao(monkeypatch):
    import llm
    import config_agente_visual
    import modelo
    monkeypatch.setattr(config_agente_visual, "configuracao", lambda: {})
    enviados = []
    monkeypatch.setattr(llm, "chamar", lambda m, **k: enviados.append(m) or '{"acao":"concluido","mensagem":"ok"}')

    modelo.decidir_proxima_acao_ui("atual", "obj", [], elementos_texto='[1] botão "Salvar"',
                                   imagens_anteriores=["a1", "a2"])
    conteudo = enviados[0][0]["content"]
    assert '[1] botão "Salvar"' in conteudo and "MEMÓRIA VISUAL" in conteudo and '"reflexao"' in conteudo
    assert [i["data"] for i in enviados[0][0]["images"]] == ["atual", "a1", "a2"]

    enviados.clear()
    modelo.decidir_proxima_acao_ui(["tela", "zoom"], "obj", [], elementos_texto="[1] x",
                                   imagens_anteriores=["a1"])
    assert [i["data"] for i in enviados[0][0]["images"]] == ["tela", "zoom"]
    assert "ELEMENTOS MARCADOS" not in enviados[0][0]["content"]


def test_localizador_do_modelo_devolve_json(monkeypatch):
    import llm
    import config_agente_visual
    import modelo
    monkeypatch.setattr(config_agente_visual, "configuracao", lambda: {})
    monkeypatch.setattr(llm, "chamar", lambda m, **k: '```json\n{"encontrado": true, "elemento": 3}\n```')
    assert modelo.localizar_alvo_ui("img", "botão x", "[3] botão x") == {"encontrado": True, "elemento": 3}
    monkeypatch.setattr(llm, "chamar", lambda m, **k: "sei lá")
    assert modelo.localizar_alvo_ui("img", "botão x") is None
