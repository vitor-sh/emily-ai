"""Reproduz a pausa de 09/12 (22:55): publicação feita, resposta final retida sem fim.

Um teste rodado num comando combinado não limpou a pendência "editou código e não
testou". A Emily já tinha publicado e tentou responder; o portão reteve cada
resposta, ela escreveu "chegou vazia" 16 vezes e o controle pausou a tarefa.

Rodar: veja WINDOWS.md, seção "Testes".
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tarefa_continuacao import agent as _agent_antigo  # noqa: E402


@pytest.fixture
def agent(_agent_antigo, monkeypatch):
    import modelo as m
    # O fixture antigo é de antes do parâmetro `codigo`.
    monkeypatch.setattr(m, '_mensagens_para_turno', lambda *a, **k: [])
    return _agent_antigo


def test_resposta_final_sai_apos_tres_cobrancas(agent, monkeypatch):
    run, m, t, requests = agent
    import trabalho_codigo as tc
    monkeypatch.setattr(tc, 'pendencias', lambda _ident: [
        'você editou código e ainda não rodou nada que teste a mudança'])
    resposta = 'Publiquei, Vitor. O commit cc38a91 está no port-windows.'
    result = run([0] + [resposta] * 10, [], pedido='Pode publicar a mudança.')
    assert result == resposta
    # 1 ferramenta + 3 respostas retidas + a que sai. Antes eram dezenas até pausar.
    assert len(requests) == 5
    assert 'Pausei a tarefa' not in result


def test_pendencia_ainda_cobra_antes_do_limite(agent, monkeypatch):
    run, m, t, requests = agent
    import trabalho_codigo as tc, ferramentas as f
    estado = {'testou': False}
    tool = f.CATALOGO['teste_etapa_continuacao']
    executar = tool.executar

    def executar_e_testar(indice=0):
        if indice == 1:
            estado['testou'] = True
        return executar(indice=indice)
    monkeypatch.setattr(tool, 'executar', executar_e_testar)
    monkeypatch.setattr(tc, 'pendencias', lambda _ident: [] if estado['testou'] else ['falta testar'])
    result = run([0, 'Pronto.', 1, 'Pronto, testado.'],
                 [{'continuar': False, 'tarefa_encerrada': True}], pedido='Pode publicar a mudança.')
    # A primeira resposta foi retida e ela voltou a trabalhar: a cobrança segue valendo.
    assert result == 'Pronto, testado.'
    assert len(requests) == 4
