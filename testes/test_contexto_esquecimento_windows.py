"""Reproduz o loop de releitura de 09/12: o conteúdo lido precisa continuar no contexto.

Rodar: veja WINDOWS.md, seção "Testes".
"""
import inspect
import re

import contexto_ferramentas
import modelo


def test_leitura_media_nao_e_cortada():
    # ~150 linhas de código (~3500 tokens) precisam chegar inteiras ao modelo.
    trecho = "\n".join(f"{i}: def funcao_{i}(x): return x * {i}  # comentario" for i in range(150))
    msgs = [{"role": "tool", "tool_call_id": "1", "content": trecho}]
    saida = contexto_ferramentas.recibos_para_modelo(msgs, lambda m: "arq")
    assert saida[0]["content"] == trecho


def test_laco_nao_poda_trilha_a_cada_volta():
    fonte = inspect.getsource(modelo)
    chamadas = [l for l in fonte.splitlines()
                if re.search(r"^\s*turno\s*=\s*compactar_trilha\(", l)]
    assert chamadas == []


def test_chat_com_ferramentas_nao_economiza_abaixo_do_limite():
    fonte = inspect.getsource(modelo)
    assert "economizar_historico=usou_ferramenta" not in fonte


def test_saida_de_codigo_como_no_fedora():
    assert modelo.TOKENS_SAIDA_CODIGO >= 32000
