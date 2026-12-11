"""Cartão de perguntas: várias perguntas, pular, travas contra repetição e histórico."""
import threading
from types import SimpleNamespace

import interface_web
import perguntas_cartao


class _Janela:
    _janela = True
    _visivel = True
    _cid = "chat-p"

    def __init__(self):
        self.eventos, self.registros = [], []
        self.chegou = threading.Event()

    def _push(self, nome, dados):
        self.eventos.append((nome, dados))
        self.chegou.set()

    def _registrar_na_conversa(self, papel, texto, **kw):
        self.registros.append((papel, texto, kw))


def _preparar(monkeypatch):
    janela = _Janela()
    monkeypatch.setattr(interface_web, "_api_ativa", lambda: SimpleNamespace(_j=janela))
    monkeypatch.setattr(interface_web, "_chamado_abrir", lambda *a, **kw: None)
    monkeypatch.setattr(interface_web, "_chamado_resposta", lambda *a: None)
    monkeypatch.setattr(interface_web, "_chamado_fechar", lambda *a: None)
    return janela


PERGUNTAS = [
    {"id": "banco", "titulo": "Banco de dados", "pergunta": "Qual banco usar?",
     "opcoes": [{"rotulo": "SQLite", "descricao": "Arquivo local, sem servidor."},
                {"rotulo": "Postgres", "descricao": "Servidor, mais recursos.", "recomendada": True},
                {"rotulo": "sqlite", "descricao": "repetida"},
                {"rotulo": "MySQL"}]},
    {"id": "chave", "titulo": "Chave", "pergunta": "Qual a chave da API de teste?", "secreta": True},
    {"pergunta": "Pode apagar a pasta build?"},
    {"pergunta": "Quarta pergunta ignorada"},
]


def test_normalizar_limita_e_poe_recomendada_primeiro():
    lista = perguntas_cartao.normalizar(perguntas=PERGUNTAS)
    assert [p["id"] for p in lista] == ["banco", "chave", "p3"]
    banco = lista[0]
    assert [o["rotulo"] for o in banco["opcoes"]] == ["Postgres", "SQLite", "MySQL"]
    assert banco["recomendar_primeira"] and banco["titulo"] == "Banco de dados"
    assert lista[1]["secreta"] and not lista[1]["opcoes"]
    # Formato antigo continua: uma pergunta com opções em texto.
    antiga = perguntas_cartao.normalizar("Opção?", ["Um", "um", "Dois"], True)
    assert antiga[0]["opcoes"] == [{"rotulo": "Um", "descricao": ""}, {"rotulo": "Dois", "descricao": ""}]
    assert antiga[0]["recomendar_primeira"]


def test_cartao_com_varias_perguntas_responde_mascara_e_guarda_historico(monkeypatch):
    janela = _preparar(monkeypatch)
    janela._turno_ao_vivo_cid = lambda: "chat-p"
    lista = perguntas_cartao.normalizar(perguntas=PERGUNTAS)
    saida = []
    t = threading.Thread(target=lambda: saida.append(interface_web.perguntar_usuario_tarefa(
        "", perguntas=lista, detalhado=True)), daemon=True)
    t.start()
    assert janela.chegou.wait(3)
    nome, dados = janela.eventos[0]
    assert nome == "pergunta_usuario" and len(dados["perguntas"]) == 3
    assert dados["opcoes"] == []  # várias perguntas: nada de opções soltas no formato antigo
    api = SimpleNamespace(_j=janela)
    responder = interface_web.Api.responder_pergunta_usuario
    assert not responder(api, dados["id"], {"respostas": {"outra": "x"}}, "chat", "chat-p")
    assert responder(api, dados["id"], {"respostas": {
        "banco": {"resposta": "Postgres", "opcao": 0},
        "chave": {"resposta": "abc123"}}}, "chat", "chat-p")
    t.join(3)
    r = saida[0]
    assert r["situacao"] == "respondida"
    assert r["respostas"]["banco"] == {"resposta": "Postgres", "opcao": 0}
    papel, texto, kw = janela.registros[0]
    assert papel == "user" and "abc123" not in texto and "Banco de dados: Postgres" in texto
    cartao = kw["cartao"]
    assert [p["resposta"] for p in cartao["perguntas"]] == ["Postgres", perguntas_cartao.MASCARA, ""]
    para_modelo = perguntas_cartao.texto_para_o_modelo(lista, r["respostas"])
    assert "abc123" in para_modelo and "sem resposta" in para_modelo
    assert janela.eventos[-1] == ("pergunta_usuario_fim", {"id": dados["id"]})


def test_pular_vira_instrucao_de_seguir_e_trava_repeticao(monkeypatch):
    import ferramentas
    janela = _preparar(monkeypatch)
    janela._turno_ao_vivo_cid = lambda: "chat-p"
    turno = "turno-pular"
    perguntas_cartao.esquecer(turno)
    saida = []
    argumentos = {"perguntas": [{"titulo": "Cor", "pergunta": "Qual cor do botão?",
                                 "opcoes": [{"rotulo": "Azul"}, {"rotulo": "Verde"}]}]}
    t = threading.Thread(target=lambda: saida.append(ferramentas._perguntar_usuario_tarefa(
        _turno_id=turno, **argumentos)), daemon=True)
    t.start()
    assert janela.chegou.wait(3)
    ticket = janela.eventos[0][1]["id"]
    assert interface_web.Api.responder_pergunta_usuario(
        SimpleNamespace(_j=janela), ticket, {"pulada": True}, "chat", "chat-p")
    t.join(3)
    assert saida[0].ok and saida[0].texto == perguntas_cartao.TEXTO_PULADA
    assert janela.registros[0][2]["cartao"]["pulada"] is True
    # A mesma pergunta (com pontuação diferente) não abre de novo.
    de_novo = ferramentas._perguntar_usuario_tarefa(
        pergunta="qual cor do botão", _turno_id=turno)
    assert not de_novo.ok and de_novo.erro == "pergunta_repetida" and "pulou" in de_novo.texto
    perguntas_cartao.esquecer(turno)


def test_limite_de_cartoes_por_turno_e_login_separado():
    turno = "turno-limite"
    perguntas_cartao.esquecer(turno)
    for i in range(perguntas_cartao.LIMITE_CARTOES_TURNO):
        lista = perguntas_cartao.normalizar(f"Pergunta número {i} sobre algo bem diferente {i * 7}?")
        assert perguntas_cartao.avaliar(turno, lista) is None
        perguntas_cartao.registrar(turno, lista, "duvida", {"p1": {"resposta": "ok"}}, pulada=False)
    nova = perguntas_cartao.normalizar("Uma pergunta totalmente nova?")
    assert "Não abra outro" in perguntas_cartao.avaliar(turno, nova)
    assert not perguntas_cartao.disponivel(turno)
    # Login tem a própria conta: o Vitor pode precisar entrar mais de uma vez.
    assert perguntas_cartao.avaliar(turno, nova, "login") is None
    perguntas_cartao.esquecer(turno)


def test_resposta_ja_dada_volta_para_o_modelo():
    turno = "turno-repetida"
    perguntas_cartao.esquecer(turno)
    lista = perguntas_cartao.normalizar("Qual porta o servidor usa?")
    perguntas_cartao.registrar(turno, lista, "duvida", {"p1": {"resposta": "8080"}}, pulada=False)
    motivo = perguntas_cartao.avaliar(turno, perguntas_cartao.normalizar("Qual porta o servidor usa"))
    assert "8080" in motivo
    perguntas_cartao.esquecer(turno)


def test_texto_simples_continua_funcionando_para_celular_e_agente(monkeypatch):
    janela = _preparar(monkeypatch)
    saida = []
    t = threading.Thread(target=lambda: saida.append(
        interface_web.perguntar_usuario_tarefa("Faça login", "login")), daemon=True)
    t.start()
    assert janela.chegou.wait(3)
    dados = janela.eventos[0][1]
    assert dados["perguntas"][0]["pergunta"] == "Faça login"
    assert interface_web.Api.responder_pergunta_usuario(SimpleNamespace(_j=janela), dados["id"], "Já entrei")
    t.join(3)
    assert saida == ["Já entrei"]
    assert "cartao" not in janela.registros[0][2]


def test_conversa_guarda_o_cartao_respondido(tmp_path, monkeypatch):
    import conversas
    cid = conversas.criar("teste do cartão")
    try:
        cartao = {"perguntas": [{"titulo": "Banco", "pergunta": "Qual?", "resposta": "Postgres"}],
                  "tipo": "duvida", "pulada": False}
        conversas.acrescentar(cid, "user", "Banco: Postgres", durante_tarefa=True, cartao=cartao)
        conversas.acrescentar(cid, "user", "sem cartão", durante_tarefa=True, cartao={"perguntas": []})
        mensagens = conversas.abrir(cid)
        assert mensagens[-2]["cartao"] == cartao and "cartao" not in mensagens[-1]
    finally:
        conversas.apagar(cid)
