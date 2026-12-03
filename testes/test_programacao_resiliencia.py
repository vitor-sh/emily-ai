
"""Regressões de reconexão, progresso e preservação de tarefas no Windows."""
from types import SimpleNamespace

import pytest

import llm
import orcamento_agente
from recuperacao_rede import RecuperacaoRede
from test_resiliencia_turno_pc import _pedaco


def _quebrar_rede():
    raise ConnectionError("gateway indisponível")
    yield


def test_reabertura_texto_tenta_de_novo_apos_falha_ao_abrir(monkeypatch):
    respostas = iter([llm.ErroTransporte("ainda fora"), iter(["Recuperado"])])

    def reabrir():
        item = next(respostas)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(llm, "_espera_backoff", lambda _: 0)
    monkeypatch.setattr(llm, "fechar_pools_http", lambda: None)
    fluxo = llm.FluxoTextoRecuperavel(_quebrar_rede(), reabrir, RecuperacaoRede())
    assert "".join(fluxo) == "Recuperado"


def test_rascunho_bufferizado_descarta_prefixo_quando_cai_no_meio(monkeypatch):
    def inicial():
        yield _pedaco("Prefixo incompleto que não deve aparecer na resposta.")
        raise ConnectionError("gateway caiu")

    monkeypatch.setattr(llm, "_espera_backoff", lambda _: 0)
    monkeypatch.setattr(llm, "fechar_pools_http", lambda: None)
    fluxo = llm.FluxoComFerramentas(inicial())
    fluxo.configurar_reconexao(lambda: iter([_pedaco("Resposta final")]),
                               recuperacao=RecuperacaoRede())
    assert not fluxo.quer_ferramenta()
    assert fluxo.texto_integral() == "Resposta final"


def test_tentativas_de_abertura_gastam_um_unico_orcamento(monkeypatch):
    orcamento = RecuperacaoRede(max_tentativas=3)
    chamadas = []

    def falha(*a, **kw):
        assert kw["recuperacao"] is orcamento
        assert orcamento.reservar_tentativa()
        chamadas.append(True)
        raise llm.ErroTransporte("fora")

    monkeypatch.setattr(llm, "chamar", falha)
    monkeypatch.setattr(llm, "fechar_pools_http", lambda: None)
    monkeypatch.setattr(llm, "_espera_backoff", lambda _: 0)
    with pytest.raises(llm.ErroTransporte, match="fora"):
        llm.chamar_com_ferramentas([], ferramentas=[], recuperacao=orcamento)
    assert len(chamadas) == 3


def test_status_ativo_sem_mudar_limita_polls_e_ignora_ruido():
    agora = [0]
    orcamento = orcamento_agente.OrcamentoAgente(
        clock=lambda: agora[0], limite_espera=20, repeticoes=2)
    for segundo in (0, 10, 21, 25):
        agora[0] = segundo
        chamada = SimpleNamespace(
            repetida=False, nome="programacao_status",
            argumentos={"trabalho": "job", "aguardar_segundos": segundo},
            resultado=SimpleNamespace(ok=True, texto=(
                '{"ok":true,"trabalho":"job","estado":"executando","tempo":%d}' % segundo)))
        evidencias, aguardando = orcamento_agente.evidencias_do_lote([chamada], codigo=True)
        orcamento.registrar(evidencias, aguardando=aguardando)
    assert orcamento.interromper()


def test_erro_diferente_junto_de_sucesso_repetido_nao_renova_orcamento():
    orcamento = orcamento_agente.OrcamentoAgente(repeticoes=2)
    resultado_ok = SimpleNamespace(repetida=False, nome="leitura", argumentos={},
                                   resultado=SimpleNamespace(ok=True, texto="mesmo conteúdo"))
    for i in range(3):
        erro = SimpleNamespace(repetida=False, nome="teste", argumentos={},
                               resultado=SimpleNamespace(ok=False, texto=f"erro {i}"))
        evidencias, aguardando = orcamento_agente.evidencias_do_lote(
            [resultado_ok, erro], codigo=True)
        orcamento.registrar(evidencias, aguardando=aguardando)
    assert orcamento.interromper()
