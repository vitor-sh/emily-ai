"""Tarefa rodando num chat enquanto o Vitor navega por outros chats."""
import sys
import threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _janela(monkeypatch):
    import interface_web
    j = interface_web.JanelaEmily.__new__(interface_web.JanelaEmily)
    j._cid = None
    j._turno_cid = None
    j._turno_eventos = []
    j._turno_lock = threading.Lock()
    j._lock = threading.Lock()
    j._fila_inicial = []
    j._pronta = threading.Event()
    j._pronta.set()
    enviados = []
    monkeypatch.setattr(j, "_lote_js_ativo", lambda: False)
    monkeypatch.setattr(j, "_avaliar_js", lambda script: enviados.append(script), raising=False)
    return j, enviados


def test_eventos_do_turno_levam_cid_e_ficam_para_replay(monkeypatch):
    j, enviados = _janela(monkeypatch)
    j._turno_ao_vivo_iniciar("chat-tarefa")
    j._cid = "outro-chat"  # o Vitor trocou de conversa no meio da tarefa
    j._push("progresso", {"fase": "ferramenta", "dados": {"nome": "programacao_ler"}})
    j._push("status", {"estado": "pensando"})
    j._push("toast", {"texto": "isso não é do turno"})
    eventos = j._turno_ao_vivo_eventos("chat-tarefa")
    assert [e["e"] for e in eventos] == ["progresso", "status"]
    assert all(e["d"]["cid"] == "chat-tarefa" for e in eventos)
    assert '"cid": "chat-tarefa"' in enviados[0]
    # Outro chat não recebe o replay da tarefa.
    assert j._turno_ao_vivo_eventos("outro-chat") == []


def test_turno_longo_nao_perde_o_comeco_do_progresso(monkeypatch):
    """Milhares de deltas/status não podem empurrar pra fora os primeiros passos."""
    j, _ = _janela(monkeypatch)
    j._turno_ao_vivo_iniciar("chat-tarefa")
    j._push("progresso", {"fase": "inicio", "dados": {}})
    j._push("progresso", {"fase": "ferramenta", "dados": {"nome": "programacao_iniciar"}})
    for i in range(3000):
        j._push("delta", {"texto": "a"})
        j._push("status", {"estado": "pensando"})
    j._push("progresso", {"fase": "ferramenta", "dados": {"nome": "programacao_ler"}})
    for i in range(3000):
        j._push("delta", {"texto": "b"})
    eventos = j._turno_ao_vivo_eventos("chat-tarefa")
    fases = [e["d"].get("fase") for e in eventos if e["e"] == "progresso"]
    assert fases[:2] == ["inicio", "ferramenta"]
    nomes = [e["d"]["dados"].get("nome") for e in eventos
             if e["e"] == "progresso" and e["d"].get("fase") == "ferramenta"]
    assert nomes == ["programacao_iniciar", "programacao_ler"]
    texto = "".join(e["d"]["texto"] for e in eventos if e["e"] == "delta")
    assert texto == "a" * 3000 + "b" * 3000
    assert len(eventos) <= j._LIMITE_EVENTOS_TURNO


def test_resposta_grava_no_chat_da_tarefa_e_nao_no_da_tela(monkeypatch):
    import conversas
    import modelo
    j, _ = _janela(monkeypatch)
    gravadas = []
    monkeypatch.setattr(conversas, "acrescentar",
                        lambda cid, papel, texto, **k: gravadas.append((cid, papel, texto)) or 3)
    monkeypatch.setattr(conversas, "para_o_modelo", lambda cid: [{"role": "user", "content": cid}])
    historicos = []
    monkeypatch.setattr(modelo, "definir_historico", lambda h: historicos.append(h))
    j._turno_ao_vivo_iniciar("chat-tarefa")
    j._cid = "outro-chat"
    j._registrar_na_conversa("emily", "Terminei.")
    assert gravadas == [("chat-tarefa", "emily", "Terminei.")]
    j._turno_ao_vivo_encerrar("chat-tarefa")
    # Ao fim, o contexto do modelo vira o do chat aberto e o replay é limpo.
    assert historicos == [[{"role": "user", "content": "outro-chat"}]]
    assert j._turno_ao_vivo_cid() is None
    assert j._turno_ao_vivo_eventos("chat-tarefa") == []


def test_trilha_fica_no_historico_sem_args_nem_saida_crua(monkeypatch, tmp_path):
    import conversas
    from interface_web import Api

    monkeypatch.setattr(conversas, "ARQUIVO", tmp_path / "conversas.json")
    conversas.recarregar()
    j, _ = _janela(monkeypatch)
    api = Api(j)
    monkeypatch.setattr(api, "_demo_ativo", lambda: False)
    cid = conversas.criar("Testa essa mudança")
    conversas.acrescentar(cid, "user", "Testa essa mudança")
    j._turno_ao_vivo_iniciar(cid)
    for fase, dados in [
        ("fala", {"texto": "Vou rodar os testes."}),
        ("ferramenta", {"nome": "programacao_executar", "args": {"privado": "secreto"}}),
        ("resultado", {"nome": "programacao_executar", "ok": True, "resultado": "saída privada"}),
    ]:
        j._push("progresso", {"fase": fase, "dados": dados})
    assert [ev["d"]["turno_seq"] for ev in api.turno_ao_vivo(cid)] == [1, 2, 3]
    j._registrar_na_conversa("emily", "Passou.")
    j._cid = cid
    j._turno_ao_vivo_encerrar(cid)
    conversas.recarregar()
    mensagens = api.abrir_conversa(cid)
    assert [m["texto"] for m in mensagens] == ["Testa essa mudança", "Passou."]
    assert mensagens[-1]["trilha"] == [
        {"tipo": "fala", "texto": "Vou rodar os testes."},
        {"tipo": "ferramenta", "nome": "programacao_executar", "situacao": "Concluída"},
    ]
    assert conversas._normalizar_externas(conversas.abrir(cid), {"mensagens": conversas.abrir(cid)})[-1]["trilha"] == mensagens[-1]["trilha"]


def test_complementos_iguais_tem_indices_proprios_e_entram_na_trilha(monkeypatch, tmp_path):
    import conversas
    from interface_web import Api

    monkeypatch.setattr(conversas, "ARQUIVO", tmp_path / "conversas.json")
    conversas.recarregar()
    j, _ = _janela(monkeypatch)
    api = Api(j)
    monkeypatch.setattr(api, "_demo_ativo", lambda: False)
    cid = conversas.criar("Investigue a rotina")
    conversas.acrescentar(cid, "user", "Investigue a rotina")
    j._turno_ao_vivo_iniciar(cid)
    j._push("progresso", {"fase": "fala", "dados": {"texto": "Conferindo a fonte."}})
    j._push("progresso", {"fase": "ferramenta", "dados": {"nome": "executar_terminal"}})
    j._registrar_na_conversa("user", "Use o número separado.", durante_tarefa=True,
                             cid_destino=cid, requisicao_id="envio-1")
    j._push("progresso", {"fase": "resultado", "dados": {"nome": "executar_terminal", "ok": True}})
    j._push("progresso", {"fase": "fala", "dados": {"texto": "Achei a configuração."}})
    anexo = tmp_path / "exemplo.txt"
    anexo.write_text("Exemplo", encoding="utf-8")
    j._registrar_na_conversa("user", "Use o número separado.", durante_tarefa=True, anexos=[str(anexo)],
                             cid_destino=cid, requisicao_id="envio-2")
    eventos = [e["d"] for e in api.turno_ao_vivo(cid) if e["e"] == "msg"]
    assert [(e["indice"], e["requisicao_id"]) for e in eventos] == [(1, "envio-1"), (2, "envio-2")]
    assert eventos[1]["anexos"][0]["nome"] == "exemplo.txt"

    j._registrar_na_conversa("emily", "Rotina conferida.")
    assert conversas.abrir(cid)[-1]["trilha"] == [
        {"tipo": "fala", "texto": "Conferindo a fonte."},
        {"tipo": "ferramenta", "nome": "executar_terminal", "situacao": "Concluída"},
        {"tipo": "complemento", "indice": 1},
        {"tipo": "fala", "texto": "Achei a configuração."},
        {"tipo": "complemento", "indice": 2},
    ]


def test_trocar_e_abrir_chat_novo_durante_tarefa_nao_bloqueia(monkeypatch):
    import interface_web
    import conversas
    import modelo
    j, _ = _janela(monkeypatch)
    api = interface_web.Api(j)
    monkeypatch.setattr(api, "_demo_ativo", lambda: False)
    monkeypatch.setattr(conversas, "abrir", lambda cid: [{"papel": "user", "texto": "oi"}])
    monkeypatch.setattr(conversas, "vazia", lambda cid: False)
    historicos = []
    monkeypatch.setattr(modelo, "definir_historico", lambda h: historicos.append(h))
    j._turno_ao_vivo_iniciar("chat-tarefa")
    assert modelo.web_turno_receber("chat-tarefa", "faz a tarefa") == "novo"
    try:
        msgs = api.abrir_conversa("outro-chat")
        assert isinstance(msgs, list) and msgs[0]["texto"] == "oi"
        assert api.nova_conversa() is None
        # O contexto do modelo continua sendo o da tarefa enquanto ela roda.
        assert historicos == []
        # Mas começar uma SEGUNDA tarefa em outro chat continua proibido.
        assert modelo.web_turno_receber("outro-chat", "outra coisa") == "outra_conversa"
        assert api.turno_ao_vivo("chat-tarefa") == []
    finally:
        modelo.web_turno_liberar("chat-tarefa")
