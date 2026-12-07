"""Um segundo envio no chat deve entrar no turno ativo sem abrir outra LLM."""

import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def test_duas_mensagens_rapidas_sao_processadas_em_serie():
    import interface_web
    import modelo

    iniciou = threading.Event()
    continuar = threading.Event()
    terminou = threading.Event()
    chamadas = []
    simultaneas = [0, 0]

    def callback(texto):
        simultaneas[0] += 1
        simultaneas[1] = max(simultaneas)
        chamadas.append(texto)
        if len(chamadas) == 1:
            iniciou.set()
            assert continuar.wait(3)
        simultaneas[0] -= 1
        if len(chamadas) == 2:
            terminou.set()

    class Janela:
        _cid = "conversa-teste"

        def __init__(self):
            self.registradas = []
            self.callback_texto = callback

        def _registrar_na_conversa(self, papel, texto, **_kwargs):
            self.registradas.append((papel, texto))

        def _push(self, *_):
            pass

        def _chamar_cb(self, cb, texto):
            cb(texto)

        def _titular(self, *_):
            pass

    janela = Janela()
    api = interface_web.Api(janela)
    try:
        assert api.enviar("Abra o site", origem="teste") == janela._cid
        assert iniciou.wait(3)
        assert api.enviar("Veja também o preço de sexta", origem="teste") == janela._cid
        assert chamadas == ["Abra o site"]
        continuar.set()
        assert terminou.wait(3)
        assert chamadas == ["Abra o site", "Veja também o preço de sexta"]
        assert simultaneas[1] == 1
        assert janela.registradas == [("user", "Abra o site"),
                                      ("user", "Veja também o preço de sexta")]
    finally:
        continuar.set()
        modelo.web_turno_liberar(janela._cid)


def test_pergunta_de_tarefa_espera_resposta_e_retoma():
    import interface_web

    chegou = threading.Event()
    eventos = []

    class Janela:
        _janela = object()
        _visivel = True
        _cid = "conversa-teste"

        def _push(self, nome, dados):
            eventos.append((nome, dados))
            chegou.set()

        def _registrar_na_conversa(self, *_, **_k):
            pass

        def add_mensagem_usuario(self, *_):
            pass

    anterior = interface_web._api_registrada
    janela = Janela()
    interface_web._api_registrada = SimpleNamespace(_j=janela)
    resposta = []
    thread = threading.Thread(target=lambda: resposta.append(
        interface_web.perguntar_usuario_tarefa("Faça login e me avise", "login")))
    try:
        thread.start()
        assert chegou.wait(3)
        assert thread.is_alive()
        nome, dados = eventos[0]
        assert nome == "pergunta_usuario" and dados["tipo"] == "login"
        assert interface_web.Api.responder_pergunta_usuario(
            SimpleNamespace(_j=janela), dados["id"], "Já entrei")
        thread.join(3)
        assert resposta == ["Já entrei"]
        assert eventos[-1] == ("pergunta_usuario_fim", {"id": dados["id"]})
    finally:
        interface_web._api_registrada = anterior


def test_mensagem_interativa_so_entra_na_thread_dona():
    import modelo

    cid = "turno-isolado"
    assert modelo.web_turno_receber(cid, "pedido inicial") == "novo"
    modelo.web_turno_vincular(cid)
    try:
        assert modelo.web_turno_cid() == cid
        outra_thread = []
        thread = threading.Thread(target=lambda: outra_thread.append(modelo.web_turno_cid()))
        thread.start()
        thread.join(3)
        assert outra_thread == [""]
        assert modelo.web_turno_receber(cid, "instrução nova") == "adicionada"
        assert modelo.web_turno_drenar(cid) == ["instrução nova"]
    finally:
        modelo.web_turno_liberar(cid)


def test_laco_em_thread_sem_vinculo_le_mensagem_no_meio():
    """O main.py roda o laço numa thread própria, sem web_turno_vincular.
    Mesmo assim a mensagem nova tem que ser drenada no próximo passo."""
    import modelo

    cid = "turno-thread-gerar"
    assert modelo.web_turno_receber(cid, "pedido inicial") == "novo"
    try:
        visto = []

        def laco():  # simula a thread gerar() do main.py
            meu_cid = modelo.web_turno_cid_do_laco()
            visto.append(meu_cid)
            assert modelo.web_turno_receber(cid, "chegou no meio") == "adicionada"
            visto.append(modelo.web_turno_drenar(meu_cid))

        t = threading.Thread(target=laco)
        t.start()
        t.join(3)
        assert visto == [cid, ["chegou no meio"]]
        assert modelo.web_turno_concluir(cid) == []
    finally:
        modelo.web_turno_liberar(cid)
    assert modelo.web_turno_cid_do_laco() == ""


def test_andamento_responde_sem_interromper_busca_em_curso():
    import modelo

    cid = "turno-andamento-imediato"
    assert modelo.web_turno_receber(cid, "Corrija o código.") == "novo"
    try:
        sinal = modelo.web_turno_sinal(cid)
        modelo.web_turno_andamento(cid, "Estou acompanhando os testes.")
        registros = []
        assert modelo.web_turno_receber(cid, "Como tá indo?", registrar=registros.append) == "andamento"
        assert registros == [True]
        assert not sinal.is_set()
        assert modelo.web_turno_andamento(cid) == "Estou acompanhando os testes."
        assert modelo.web_turno_drenar(cid) == []
    finally:
        modelo.web_turno_liberar(cid)


def test_fala_nova_destrava_cartao_sem_virar_aprovacao(monkeypatch):
    import interface_web
    import modelo

    cid = "cartao-reavaliado"
    mostrou = threading.Event()
    eventos = []

    def push(nome, dados):
        eventos.append((nome, dados))
        if nome == "aprovacao":
            mostrou.set()

    janela = SimpleNamespace(_janela=object(), _visivel=True, _cid="chat-em-outra-aba",
                            _turno_ao_vivo_cid=lambda: cid, _push=push)
    monkeypatch.setattr(interface_web, "_api_ativa", lambda: SimpleNamespace(_j=janela))
    assert modelo.web_turno_receber(cid, "Aplique ao projeto.") == "novo"
    respostas = []
    t = threading.Thread(target=lambda: respostas.append(interface_web.pedir_aprovacao({"titulo": "Aplicar?"})))
    t.start()
    try:
        assert mostrou.wait(2)
        assert eventos[0][1]["cid"] == cid
        assert modelo.web_turno_receber("outro-chat", "qualquer coisa") == "outra_conversa"
        assert t.is_alive()
        assert modelo.web_turno_receber(cid, "Pera, só faça o teste primeiro.") == "adicionada"
        t.join(2)
        assert respostas == ["reavaliar"]
        assert eventos[-1][0] == "aprovacao_fim"
        assert modelo.web_turno_drenar(cid) == ["Pera, só faça o teste primeiro."]
    finally:
        modelo.web_turno_liberar(cid)


def test_mensagem_no_meio_de_lote_preserva_primeiro_resultado():
    from llm import ChamadaFerramenta
    from laco_ferramentas import Motor

    motor = Motor([])
    chamadas = [ChamadaFerramenta("a", "ler_arquivo"), ChamadaFerramenta("b", "editar_arquivo")]
    sinal = threading.Event()

    motor._executar_uma = lambda chamada: executar_primeira(chamada)

    def executar_primeira(chamada):
        from ferramentas import consulta
        from laco_ferramentas import Execucao

        assert chamada.id == "a", "executou uma edição obsoleta"
        sinal.set()
        return Execucao(chamada.nome, chamada.id, {}, consulta("leitura concluída"))

    resultados = motor.executar(chamadas, reavaliar=sinal.is_set)
    assert [r.id_chamada for r in resultados] == ["a", "b"]
    assert resultados[0].resultado.ok and resultados[1].resultado.erro == "instrucao_nova"
    assert len(motor.execucoes) == 1
    assert [m["tool_call_id"] for m in motor.mensagens(resultados)] == ["a", "b"]


def test_terminal_libera_chat_sem_matar_processo_em_andamento():
    import time
    import re
    import processos

    sinal = threading.Event()
    t = threading.Timer(0.15, sinal.set)
    t.start()
    inicio = time.monotonic()
    texto, ok, terminou, _ = processos.rodar(
        [sys.executable, "-c", "import time; time.sleep(1.8); print('teste terminou')"],
        "teste", esperar_ms=10000, interromper_espera=sinal.is_set)
    t.join()
    assert ok and not terminou and time.monotonic() - inicio < 1.7
    sessao = int(re.search(r"sessao_id: (\d+)", texto)[1])
    saida, ok = processos.ler(sessao)
    assert ok and "Código de saída: 0" in saida and "teste terminou" in saida


def test_envio_atrasado_de_outra_aba_nao_entra_no_chat_visivel():
    import interface_web

    janela = SimpleNamespace(_cid="nova-aba")
    janela._registrar_na_conversa = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("gravou no chat errado"))
    api = interface_web.Api(janela)
    assert api.enviar("Troque o plano", cid_destino="aba-anterior") is None
    assert api.enviar_arquivos(["qualquer.txt"], "nova referência", cid_destino="aba-anterior") is None


def test_emily_code_recebe_complemento_na_mesma_execucao(monkeypatch):
    from contextlib import nullcontext
    import emily_code
    import interface_web
    import modelo

    cid = "code-teste"
    iniciou, retomar, encerrou = (threading.Event() for _ in range(3))
    chamadas = []
    salvas = []
    def conversar(texto, **kwargs):
        chamadas.append(texto)
        assert modelo.web_turno_cid() == f"code:{cid}"
        iniciou.set()
        assert retomar.wait(3)
        assert modelo.web_turno_drenar(f"code:{cid}") == ["Mantenha a assinatura da função."]
        kwargs["on_progresso"]("fala", {"texto": "Vou manter a assinatura."})
        return "O teste de compatibilidade passou."
    def push(evento, dados):
        if evento == "emily_code" and dados["tipo"] == "resposta":
            encerrou.set()
    monkeypatch.setattr(modelo, "conversar_com_ferramentas", conversar)
    monkeypatch.setattr(emily_code, "code_listar_conversas", lambda: [{"id": cid}])
    monkeypatch.setattr(emily_code, "code_definir_conversa_atual", lambda _: None)
    monkeypatch.setattr(emily_code, "code_acrescentar", lambda *args: salvas.append(args))
    monkeypatch.setattr(emily_code, "code_para_o_modelo", lambda _: [])
    monkeypatch.setattr(emily_code, "code_contexto_conversa", lambda _: nullcontext())
    api = interface_web.Api(SimpleNamespace(_cid="chat-normal", _push=push))
    try:
        assert api.emily_code_enviar("Refatore em vários arquivos.", cid)["ok"]
        assert iniciou.wait(3)
        assert api.emily_code_enviar("Mantenha a assinatura da função.", cid)["complemento"]
        assert chamadas == ["Refatore em vários arquivos."]
        retomar.set()
        assert encerrou.wait(3)
        assert [item[2] for item in salvas] == [
            "Refatore em vários arquivos.", "Mantenha a assinatura da função.",
            "O teste de compatibilidade passou."]
    finally:
        retomar.set()
        modelo.web_turno_liberar(f"code:{cid}")


def test_identidade_rejeita_complemento_atrasado_no_mesmo_chat():
    import modelo

    cid = "mesmo-chat-novo-turno"
    assert modelo.web_turno_receber(cid, "Pedido original") == "novo"
    anterior = modelo.web_turno_id(cid)
    try:
        assert modelo.web_turno_concluir(cid) == []
        assert modelo.web_turno_receber(cid, "Outra tarefa") == "novo"
        ativo = modelo.web_turno_id(cid)
        assert ativo and anterior and ativo != anterior
        gravadas = []
        assert modelo.web_turno_receber(cid, "envio atrasado", gravadas.append,
                                       turno_esperado=anterior) == "turno_expirou"
        assert not gravadas and not modelo.web_turno_sinal(cid).is_set()
        assert modelo.web_turno_receber(cid, "complemento atual", gravadas.append,
                                       turno_esperado=ativo) == "adicionada"
        assert gravadas == [True] and modelo.web_turno_drenar(cid) == ["complemento atual"]
    finally:
        modelo.web_turno_liberar(cid)


def test_leituras_paralelas_deduplicam_e_reavaliam_antes_de_abrir_novo_lote(monkeypatch):
    from ferramentas import consulta
    from laco_ferramentas import Execucao, Motor
    from llm import ChamadaFerramenta
    import laco_ferramentas

    monkeypatch.setattr(laco_ferramentas, "MAX_PARALELAS", 2)
    motor = Motor([])
    sinal = threading.Event()
    feitos = []
    def executar(c):
        feitos.append(c.id)
        sinal.set()
        return Execucao(c.nome, c.id, c.args(), consulta("leitura confirmada"))
    monkeypatch.setattr(motor, "_executar_uma", executar)
    lote = [ChamadaFerramenta(id, "ler_arquivo", argumentos) for id, argumentos in (
        ("a", '{"caminho":"mesmo"}'), ("b", '{"caminho":"mesmo"}'),
        ("c", '{"caminho":"outro"}'))]
    resultados = motor.executar(lote, reavaliar=sinal.is_set)
    assert feitos == ["a"]
    assert [r.id_chamada for r in resultados] == ["a", "b", "c"]
    assert resultados[1].repetida and resultados[2].resultado.erro == "instrucao_nova"
    sinal.clear()
    assert motor.executar(lote[2:], reavaliar=sinal.is_set)[0].resultado.ok
    assert feitos == ["a", "c"]


def test_instrucao_chega_apos_aviso_sem_iniciar_ferramenta_obsoleta(monkeypatch):
    from ferramentas import consulta
    from laco_ferramentas import Execucao, Motor
    from llm import ChamadaFerramenta

    motor = Motor([])
    nova = threading.Event()
    chamadas = []
    def executar(c):
        chamadas.append(c.id)
        return Execucao(c.nome, c.id, c.args(), consulta("executado"))
    monkeypatch.setattr(motor, "_executar_uma", executar)
    pedido = ChamadaFerramenta("editar", "editar_arquivo", "{}")
    saiu = motor.executar([pedido], antes=lambda *_: nova.set(), reavaliar=nova.is_set)
    assert saiu[0].resultado.erro == "instrucao_nova" and not chamadas
    nova.clear()
    assert motor.executar([pedido], reavaliar=nova.is_set)[0].resultado.ok
    assert chamadas == ["editar"]



def test_cartao_antigo_nao_consumira_resposta_apos_mudanca_de_pedido(monkeypatch):
    import interface_web
    import modelo

    cid = "resposta-atrasada"
    janela = object()
    assert modelo.web_turno_receber(cid, "Importe os dados") == "novo"
    p = {"janela": janela, "cid": cid, "origem": "chat", "turno_id": modelo.web_turno_id(cid)}
    monkeypatch.setitem(interface_web._perguntas_tarefa, "cartao-antigo", p)
    try:
        assert modelo.web_turno_receber(cid, "Faça só uma prévia") == "adicionada"
        assert not interface_web._receber_resposta_pergunta(janela, "cartao-antigo", "Sim")
        assert "respondida" not in p
    finally:
        modelo.web_turno_liberar(cid)



@pytest.mark.parametrize("via_bandeja", [False, True])
def test_parar_sinaliza_antes_de_esperar_limpeza_e_preserva_pedido(monkeypatch, tmp_path, via_bandeja):
    import conversas
    import interface_web
    import modelo
    import voz

    monkeypatch.setattr(conversas, "ARQUIVO", tmp_path / "conversas.json")
    monkeypatch.setattr(conversas, "_cache", None)
    monkeypatch.setattr(conversas, "_cache_id", None)
    cid = conversas.criar("Refatore a função")
    conversas.acrescentar(cid, "user", "Refatore a função")
    eventos = []
    limpar = threading.Event()
    j = interface_web.JanelaEmily.__new__(interface_web.JanelaEmily)
    monkeypatch.setattr(interface_web, "_api_registrada", None)
    j._cid = cid
    j._push = lambda evento, dados: eventos.append((evento, dados))
    api = interface_web.Api(j)
    assert modelo.web_turno_receber(cid, "Refatore a função") == "novo"
    j._turno_ao_vivo_iniciar(cid)
    id_turno = modelo.web_turno_id(cid)

    def cleanup():
        limpar.wait(3)
        api._parada_recursos.set()

    monkeypatch.setattr(api, "_cancelar_recursos_chat", cleanup)
    try:
        assert api.turno_ativo_estado() == {"cid": cid, "turno_id": id_turno, "parado": False}
        if via_bandeja:
            j._cid = "outro-chat"
            j._tray_parar_tarefa()
            j._cid = cid
        else:
            assert api.parar_tudo(id_turno) == {"ok": True, "turno": True}
        assert api.turno_ativo_estado()["parado"] is True
        assert modelo.turno_cancelado.is_set() and voz.parar_fala.is_set()
        assert not api._parada_recursos.is_set()
        assert api.continuar_turno_parado(cid) is False
        limpar.set()
        api._concluir_turno_web(cid)
        assert eventos[-1][1]["parado"]
        assert conversas.turno_pendente_visivel(cid)["parado"]
        assert [m["papel"] for m in conversas.abrir(cid)] == ["user"]
        chamadas = []
        monkeypatch.setattr(api, "enviar", lambda texto, **opts: chamadas.append((texto, opts)) or cid)
        assert api.continuar_turno_parado(cid)
        assert chamadas[0][1] == {"origem": "retomar", "cid_destino": cid}
    finally:
        limpar.set()
        modelo.web_turno_liberar(cid)
        modelo.turno_cancelado.clear()
        voz.parar_fala.clear()



def test_casinha_limpa_selecao_e_ignora_abertura_antiga(monkeypatch):
    import interface_web
    import modelo

    historicos = []
    monkeypatch.setattr(interface_web, "_api_registrada", None)
    monkeypatch.setattr(modelo, "definir_historico", historicos.append)
    janela = SimpleNamespace(_cid="anterior", _turno_ao_vivo_cid=lambda: "anterior")
    api = interface_web.Api(janela)
    assert api.ir_tela_inicial(2)
    assert janela._cid is None and not historicos
    assert api.abrir_conversa("anterior", 1) == {"bloqueada": True}
    assert janela._cid is None
    janela._turno_ao_vivo_cid = lambda: None
    assert api.ir_tela_inicial(3)
    assert historicos == [[]]
