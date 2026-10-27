"""Sonnet 5.5 sem 'Claude' na frente, modelo já lançado/superado e voz da novidade com a Emily ocupada."""

import ast
import threading
from datetime import datetime
from pathlib import Path

import aviso_casa
import novidades as nov

AGORA = datetime(2026, 10, 21, 12).timestamp()


def test_reconhece_sonnet_sem_claude():
    assert "claude sonnet 5.5" in nov.modelos_citados(
        "Respostas mais rápidas e mais baratas; essa é a promessa do novo modelo Sonnet 5.5 da Anthropic")
    assert "claude opus 6" in nov.modelos_citados("Anthropic lança Opus 6")


def test_sonnet_55_ja_lancado_nao_vira_novidade_mesmo_em_estado_vazio():
    saida = nov.filtrar_modelos_velhos(
        {}, [{"titulo": "Anthropic lançou o Sonnet 5.5, mais rápido e barato"}], AGORA)
    assert saida == []


def test_modelo_superado_por_versao_mais_nova_fica_de_fora():
    est = {"modelos": {"claude opus 7": {"visto": AGORA - 3600}}}
    saida = nov.filtrar_modelos_velhos(est, [{"titulo": "Review do Claude Opus 6.5"}], AGORA)
    assert saida == []


def test_modelo_novo_de_verdade_continua_passando():
    saida = nov.filtrar_modelos_velhos({}, [{"titulo": "Anthropic lança Claude Sonnet 6", "ts": AGORA}], AGORA)
    assert [i["titulo"] for i in saida] == ["Anthropic lança Claude Sonnet 6"]
    saida = nov.filtrar_modelos_velhos({}, [{"titulo": "Sonnet 6 bate o Sonnet 5.5", "ts": AGORA}], AGORA)
    assert saida


def _funcao_falar_novidade():
    fonte = Path(__file__).resolve().parents[1].joinpath("main.py").read_text(encoding="utf-8")
    arvore = ast.parse(fonte)
    fn = next(n for n in arvore.body if isinstance(n, ast.FunctionDef) and n.name == "_falar_novidade_pc")
    return ast.get_source_segment(fonte, fn)


class _Voz:
    def __init__(self):
        self.falar_ativo = threading.Event()
        self.escutando_ativo = threading.Event()
        self.mudo = threading.Event()
        self.falas = []

    def falar(self, texto):
        assert self.falar_ativo.is_set()
        self.falas.append(texto)


class _Presenca:
    JANELA_S = 20


class _Orq:
    def __init__(self):
        self.avisos = []

    def registrar_aviso_emitido(self, texto):
        self.avisos.append(texto)


def _montar():
    ns = {"time": __import__("time"), "aviso_casa": aviso_casa}
    ns.update(voz=_Voz(), emily_ocupada=threading.Event(), _trava_aviso_delegacao=threading.Lock(),
              _presenca_pc=_Presenca(), modo_escrito_ativo=False, _orquestrador_voz=_Orq(),
              ESPERA_VOZ_NOVIDADE_S=2, restaurados=[])
    ns["restaurar_status"] = lambda: ns["restaurados"].append(1)
    exec(_funcao_falar_novidade(), ns)
    return ns


def test_novidade_fala_mesmo_com_emily_ocupada_em_tarefa():
    ns = _montar()
    ns["emily_ocupada"].set()            # turno de programação rodando
    falou, motivo = ns["_falar_novidade_pc"]("Vitor, saiu o Claude Sonnet 6")
    assert falou, motivo
    assert ns["voz"].falas == ["Vitor, saiu o Claude Sonnet 6"]
    assert ns["emily_ocupada"].is_set()  # o turno que já rodava continua dono do estado
    assert ns["restaurados"] == []


def test_novidade_livre_libera_estado_depois():
    ns = _montar()
    falou, _ = ns["_falar_novidade_pc"]("oi")
    assert falou and not ns["emily_ocupada"].is_set() and ns["restaurados"] == [1]


def test_novidade_espera_fala_em_curso_e_respeita_mudo():
    ns = _montar()
    ns["voz"].falar_ativo.set()
    threading.Timer(0.6, ns["voz"].falar_ativo.clear).start()
    falou, _ = ns["_falar_novidade_pc"]("depois da fala")
    assert falou and ns["voz"].falas == ["depois da fala"]

    ns = _montar()
    ns["voz"].mudo.set()
    falou, motivo = ns["_falar_novidade_pc"]("x")
    assert not falou and "muda" in motivo
