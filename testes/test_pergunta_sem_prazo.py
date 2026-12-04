"""Cartões de pergunta/aprovação pausam a tarefa sem prazo, e a resposta do
cartão chega ao autorizador como fala do Vitor."""
import json
import threading
import time
from types import SimpleNamespace

import interface_web
import politica_agente


class _Janela:
    _janela = True
    _visivel = True
    _cid = "t"

    def __init__(self):
        self.eventos = []
        self.chegou = threading.Event()

    def _push(self, nome, dados):
        self.eventos.append((nome, dados))
        self.chegou.set()

    def _registrar_na_conversa(self, *_, **_k):
        pass

    def add_mensagem_usuario(self, *_):
        pass


def _com_janela(monkeypatch):
    janela = _Janela()
    monkeypatch.setattr(interface_web, "_api_ativa", lambda: SimpleNamespace(_j=janela))
    return janela


def _relogio_adiantado(monkeypatch, horas=10):
    # Simula muitas horas sem resposta: nenhum prazo pode encerrar a espera.
    real = time.monotonic
    monkeypatch.setattr(interface_web.time, "monotonic", lambda: real() + horas * 3600)


def test_pergunta_continua_esperando_depois_de_horas(monkeypatch):
    janela = _com_janela(monkeypatch)
    _relogio_adiantado(monkeypatch)
    resultado = []
    t = threading.Thread(target=lambda: resultado.append(
        interface_web.perguntar_usuario_tarefa("Opção 1 ou 2?")), daemon=True)
    t.start()
    assert janela.chegou.wait(3)
    time.sleep(.5)
    assert t.is_alive() and not resultado
    ticket = janela.eventos[0][1]["id"]
    assert interface_web.Api.responder_pergunta_usuario(SimpleNamespace(_j=janela), ticket, "pode ser a 1")
    t.join(3)
    assert resultado == ["pode ser a 1"]


def test_aprovacao_continua_esperando_e_cancelar_ainda_para(monkeypatch):
    janela = _com_janela(monkeypatch)
    _relogio_adiantado(monkeypatch)
    cancelar = threading.Event()
    resultado = []
    t = threading.Thread(target=lambda: resultado.append(
        interface_web.pedir_aprovacao({"titulo": "Reiniciar relay?"}, cancelar=cancelar)), daemon=True)
    t.start()
    assert janela.chegou.wait(3)
    time.sleep(.5)
    assert t.is_alive() and not resultado
    cancelar.set()
    t.join(3)
    assert resultado == ["nao"]


def test_resposta_do_cartao_chega_ao_autorizador(monkeypatch):
    janela = _com_janela(monkeypatch)
    enviado = []

    def chamar(mensagens, **_):
        enviado.append(json.loads(mensagens[1]["content"]))
        return json.dumps({"autorizado": True, "motivo": "", "precisa_confirmacao": False})

    import llm
    monkeypatch.setattr(llm, "chamar", chamar)
    monkeypatch.setattr(politica_agente, "_texto", lambda r: r)
    autorizar = politica_agente.autorizador("melhora o log do celular", [], "conversa")

    t = threading.Thread(target=lambda: interface_web.perguntar_usuario_tarefa(
        "Opção 1 (relay) ou 2 (programação)?"), daemon=True)
    t.start()
    assert janela.chegou.wait(3)
    ticket = janela.eventos[0][1]["id"]
    interface_web.Api.responder_pergunta_usuario(SimpleNamespace(_j=janela), ticket, "1")
    t.join(3)

    assert autorizar("oracle_reiniciar", {"servico": "emily-relay"}) is True
    cartoes = enviado[-1]["respostas_nos_cartoes"]
    assert cartoes[-1] == {"pergunta": "Opção 1 (relay) ou 2 (programação)?", "resposta_do_vitor": "1"}


def test_resposta_de_turno_anterior_nao_vaza(monkeypatch):
    interface_web._registrar_resposta_cartao("velha?", "sim")
    enviado = []
    import llm
    monkeypatch.setattr(llm, "chamar", lambda m, **_: (enviado.append(json.loads(m[1]["content"])),
                        json.dumps({"autorizado": False, "motivo": "x"}))[1])
    monkeypatch.setattr(politica_agente, "_texto", lambda r: r)
    time.sleep(.01)
    autorizar = politica_agente.autorizador("oi", [], "conversa")
    autorizar("oracle_reiniciar", {"servico": "emily-relay"})
    assert enviado[-1]["respostas_nos_cartoes"] == []


def test_pergunta_isola_chat_e_code_por_ticket(monkeypatch):
    janela = _com_janela(monkeypatch)
    janela._turno_ao_vivo_cid = lambda: 'chat-dono'
    registros, respostas = [], {}
    janela._registrar_na_conversa = lambda papel, texto, **kw: registros.append((papel, texto, kw))
    monkeypatch.setattr(interface_web, '_chamado_abrir', lambda *a, **kw: None)
    monkeypatch.setattr(interface_web, '_chamado_resposta', lambda *a: None)
    monkeypatch.setattr(interface_web, '_chamado_fechar', lambda *a: None)
    import emily_code
    monkeypatch.setattr(emily_code, 'code_acrescentar', lambda *a: registros.append(a))
    cancelar = threading.Event()
    def abrir(chave, **kw):
        t = threading.Thread(target=lambda: respostas.update({chave: interface_web.perguntar_usuario_tarefa(
            'Pergunta longa ' * 150, cancelar=cancelar, **kw)}), daemon=True)
        janela.chegou.clear()
        t.start()
        assert janela.chegou.wait(3)
        return t, janela.eventos[-1][1]
    try:
        chat, a = abrir('chat', opcoes=['Um', '', 'um', 'Dois', 'Três', 'Quatro', 'Cinco'], recomendar_primeira=True)
        code, b = abrir('code', cid_code='code-dono')
        assert len(a['pergunta']) > 1200 and a['opcoes'] == ['Um', 'Dois', 'Três', 'Quatro']
        assert a['recomendar_primeira'] and a['cid'] == 'chat-dono'
        api = SimpleNamespace(_j=janela)
        responder = interface_web.Api.responder_pergunta_usuario
        assert not responder(api, a['id'], 'Errada', 'chat', 't')
        assert not responder(api, b['id'], 'Errada', 'chat', 'code-dono')
        assert not responder(api, a['id'], '  ', 'chat', 'chat-dono')
        assert responder(api, a['id'], 'Dois', 'chat', 'chat-dono')
        assert not responder(api, a['id'], 'Outro', 'chat', 'chat-dono')
        assert responder(api, b['id'], 'Ajuste menor', 'code', 'code-dono')
        chat.join(3)
        code.join(3)
        assert respostas == {'chat': 'Dois', 'code': 'Ajuste menor'}
        assert registros == [('user', 'Dois', {'durante_tarefa': True, 'cid_destino': 'chat-dono'}),
                             ('code-dono', 'user', 'Ajuste menor')]
    finally:
        cancelar.set()
