import json
from contexto_ferramentas import mensagens_economicas


def test_repeticao_preserva_primeiro_log_e_estado_atual_sem_reenvio():
    cache={}
    def message(state,output,id):return {'role':'tool','tool_call_id':id,'content':json.dumps(dict(trabalho='j',estado=state,saida=output,ok=True))}
    first=message('executando','log longo'*1000,'1')
    assert mensagens_economicas([first],cache)==[first]
    second=json.loads(mensagens_economicas([message('concluido','log longo'*1000,'2')],cache)[0]['content'])
    assert second['estado']=='concluido' and second['saida']=='' and second['saida_referencia_tool_call_id']=='1'
    third=message('concluido','log novo','3')
    assert mensagens_economicas([third],cache)==[third]
    assert mensagens_economicas([{'content':'texto normal'}],cache)==[{'content':'texto normal'}]


def _troca(indice, texto):
    return [
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": f"c{indice}", "type": "function", "function": {
                "name": "executar_terminal", "arguments": '{"comando":"python -m unittest"}',
            }},
        ]},
        {"role": "tool", "tool_call_id": f"c{indice}", "content": texto},
    ]


def test_limita_reenvio_de_ferramentas_preservando_pares_e_falas(tmp_path, monkeypatch):
    import contexto_chat
    from contexto_ferramentas import compactar_trilha
    from saida_ferramentas import normalizar_pares

    monkeypatch.setattr(contexto_chat, "ROOT", tmp_path)
    humano = {"role": "user", "content": "Use a pasta de exemplo. Não publique."}
    rodada = [{"role": "system", "content": "Instruções"}, humano]
    for i in range(10):
        rodada.extend(_troca(i, f"relatório {i} " + "dados do teste " * 500))
    curta = compactar_trilha(rodada, contexto_chat.arquivar_verificado)
    assert humano in curta and curta[0] == rodada[0]
    assert len(curta) < len(rodada)
    assert normalizar_pares(curta) == curta
    assert curta[-1]["tool_call_id"] == "c9"
    assert contexto_chat.estimate(curta) < contexto_chat.estimate(rodada) / 2
    assert any("Arquivo original:" in m.get("content", "") for m in curta)
    assert any("relatório 0" in p.read_text(encoding="utf-8") for p in tmp_path.glob("*.json"))


def test_revisor_recebe_recibos_sem_reenviar_logs_e_persona():
    from contexto_ferramentas import registro_para_revisao

    rodada = [{"role": "system", "content": "persona não pertinente"},
              {"role": "user", "content": "Corrija o cálculo."}]
    rodada.extend(_troca(1, "Código de saída: 0\n" + "compilação " * 9000))
    registro = registro_para_revisao(rodada)
    assert registro[0]["content"] == "Corrija o cálculo."
    assert json.loads(registro[-1]["content"])[0]["resultado"].startswith("Código de saída: 0")
    assert len(json.dumps(registro)) < 1000 and "persona" not in json.dumps(registro)


def test_revisor_conserva_edicao_teste_e_diff_apos_compactar():
    from contexto_ferramentas import registro_para_revisao
    from ferramentas import ResultadoFerramenta
    from laco_ferramentas import Execucao

    def recibo(nome, texto, args=None, mudou=False):
        return Execucao(nome=nome, id_chamada=nome, argumentos=args or {},
                       resultado=ResultadoFerramenta(texto, ok=True, mudou=mudou))

    execucoes = [
        recibo("aplicar_patch", "README.md editado", mudou=True),
        recibo("executar_terminal", "Código de saída: 0\nExemplo confere",
               {"comando": "@'\nassert 1 == 1\n'@ | python -B -"}),
        recibo("revisar_mudancas", "Diff do README.md"),
    ] + [recibo("ler_arquivo", f"Consulta posterior {i}") for i in range(20)]
    mensagens = [{"role": "user", "content": "Documente o exemplo e confira o diff."}]

    evidencias = json.loads(registro_para_revisao(mensagens, execucoes)[-1]["content"])

    assert [e["ferramenta"] for e in evidencias[:3]] == [
        "aplicar_patch", "executar_terminal", "revisar_mudancas",
    ]
    assert evidencias[0]["mudou"] is True
    assert "Exemplo confere" in evidencias[1]["resultado"]
    assert len(evidencias) == 9


def test_revisor_sabe_que_a_pergunta_do_cartao_foi_concluida_antes_da_pausa():
    from contexto_ferramentas import registro_para_revisao

    falas = [{"role": "user", "content": "Antes de editar, me pergunte o título."},
             {"role": "user", "content": "Saída JSON"}]
    anterior = [
        {"ferramenta": "perguntar_usuario_tarefa", "situacao_anterior": "Concluída"},
        {"ferramenta": "aplicar_patch", "situacao_anterior": "Falhou"},
    ]

    registro = registro_para_revisao(falas, retomada=anterior)

    assert registro[:2] == falas
    assert json.loads(registro[-1]["content"]) == anterior[:1]


def test_orcamento_reserva_entrada_e_saida_e_nao_vaza_entre_turnos(monkeypatch):
    import pytest
    import llm

    monkeypatch.setenv("EMILY_ORCAMENTO_TURNO_TOKENS", "5000")

    @llm.limitar_tokens_do_turno
    def rodar():
        reserva = llm._reserva_do_turno.get()
        reserva.reservar(3000, 1000)
        with pytest.raises(llm.ErroOrcamentoTokens):
            reserva.reservar(800, 201)
        reserva.reservar(800, 200)
        assert reserva.restantes == 0

    rodar()
    assert llm._reserva_do_turno.get() is None
    rodar()


def test_mesa_enxuta_mantem_descoberta_das_demais_ferramentas():
    import mesa_ferramentas
    import contexto_chat

    antiga = mesa_ferramentas.mesa_geral(extras_base=mesa_ferramentas.ENTRADA_PROGRAMACAO)
    nova = mesa_ferramentas.mesa_geral(para_codigo=True)
    nomes = {item["function"]["name"] for item in nova.esquemas()}
    assert {"ler_arquivo", "revisar_mudancas", "inspecionar_projeto", "buscar_ferramentas"} <= nomes
    assert "controlar_luz" not in nomes and nova.permite("controlar_luz")
    assert contexto_chat.estimate(nova.esquemas()) < contexto_chat.estimate(antiga.esquemas()) / 2


def test_programacao_restringe_navegador_pessoal_no_catalogo_e_na_execucao(monkeypatch):
    import ferramentas as f
    import llm
    import laco_ferramentas
    import mesa_ferramentas

    geral = mesa_ferramentas.mesa_geral()
    assert geral.permite("abrir_site")
    geral.abrir(["abrir_site_em_nova_aba"])
    geral.restringir_navegador_pessoal()
    for mesa in (geral, mesa_ferramentas.mesa_geral(para_codigo=True)):
        nomes = {e['function']['name'] for e in mesa.esquemas()}
        assert {"navegador_interno_abrir", "navegador_interno_interagir", "perguntar_usuario_tarefa"} <= nomes
        assert not nomes.intersection(f.FERRAMENTAS_NAVEGADOR_PESSOAL)
        assert not mesa.permite("abrir_site_em_nova_aba")
        assert "abrir_site_em_nova_aba:" not in mesa.tratar("buscar_ferramentas", {"consulta": "abrir site nova aba"})

    contexto = {"so_navegador_interno": True}
    motor = laco_ferramentas.Motor(catalogo=geral.esquemas(), mesa=geral, contexto_execucao=contexto)
    chamada = llm.ChamadaFerramenta(id="pessoal", nome="abrir_site_em_nova_aba", argumentos='{"url":"https://example.org"}')
    execucao, = motor.executar([chamada])
    assert execucao.resultado.erro == "navegador_pessoal_na_programacao"
    assert "perguntar_usuario_tarefa" in execucao.resultado.texto
    for comando in ("Start-Process 'https://example.org'", 'chrome.exe https://example.org',
                    'xdg-open https://example.org'):
        resposta = f.executar_estruturado("executar_terminal", {"comando": comando}, contexto)
        assert resposta.erro == "navegador_pessoal_na_programacao"
    assert not f.bloqueio_navegador_pessoal("executar_terminal", {"comando": "git grep example.org"}, contexto)
    assert not f.bloqueio_navegador_pessoal("navegador_interno_abrir", {"endereco": "https://example.org"}, contexto)


def test_recibo_de_uso_libera_apenas_a_reserva_nao_consumida():
    from types import SimpleNamespace
    from llm import _ReservaDeTokens

    reserva = _ReservaDeTokens(10000)
    conciliar = reserva.reservar(3000, 2500)
    assert reserva.restantes == 4500
    conciliar(SimpleNamespace(prompt_tokens=2100, completion_tokens=300))
    assert reserva.restantes == 7600
    conciliar(SimpleNamespace(prompt_tokens=2100, completion_tokens=300))
    assert reserva.restantes == 7600


def test_compactacao_mantem_texto_quando_arquivo_nao_pode_ser_gravado(tmp_path, monkeypatch):
    import contexto_chat
    from contexto_ferramentas import compactar_trilha

    def disco_indisponivel(*args, **kwargs):
        raise OSError("disco indisponível")

    monkeypatch.setattr(contexto_chat, "ROOT", tmp_path)
    monkeypatch.setattr(contexto_chat, "_save", disco_indisponivel)
    rodada = [{"role": "user", "content": "Abra o exemplo."}]
    for i in range(8):
        rodada.extend(_troca(i, f"Recibo {i}"))
    assert compactar_trilha(rodada, contexto_chat.arquivar_verificado) == rodada


def test_cache_usa_chave_estavel_em_rota_compativel_e_nao_vaza_cid(monkeypatch):
    from types import SimpleNamespace
    import llm

    capturadas = []
    def criar(**corpo):
        capturadas.append(corpo)
        return iter(())

    cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=criar)))
    monkeypatch.setattr(llm, "_cliente_para_tentativa", lambda cliente, stream: cliente)
    monkeypatch.setitem(llm.PROVEDORES_CONFIG, "openai", SimpleNamespace(tipo="omniroute_codex"))
    compativel = llm.ProvedorOpenAI("openai", "http://localhost:20128/v1", "CHAVE")
    outro = llm.ProvedorOpenAI("outro", "https://provedor.example/v1", "CHAVE")
    monkeypatch.setattr(compativel, "_obter_cliente", lambda: cliente)
    monkeypatch.setattr(outro, "_obter_cliente", lambda: cliente)
    chave = llm.chave_cache_conversa("meu-identificador-do-chat")
    assert chave == llm.chave_cache_conversa("meu-identificador-do-chat")
    assert chave != llm.chave_cache_conversa("outro-chat")
    assert "meu-identificador" not in chave
    marcado = llm._cache_do_prompt.set(chave)
    try:
        mensagens = llm.normalizar_mensagens([{"role":"user","content":"Continue."}])
        for provedor in (compativel, outro):
            provedor.chamar(mensagens, "cx/gpt-6.2-sol", 512, None, "baixo", True)
    finally:
        llm._cache_do_prompt.reset(marcado)
    assert capturadas[0]["extra_body"]["prompt_cache_key"] == chave
    assert "prompt_cache_key" not in capturadas[1].get("extra_body", {})


def test_saida_extensa_vai_resumida_desde_o_primeiro_envio_com_original_recuperavel(tmp_path, monkeypatch):
    import contexto_chat
    from contexto_ferramentas import recibos_para_modelo
    from saida_ferramentas import normalizar_pares

    monkeypatch.setattr(contexto_chat, "ROOT", tmp_path)
    texto = json.dumps({"trabalho": "t", "estado": "falhou", "codigo": 1,
                        "saida": "primeira linha " + "log linha extensa " * 2000 + "último erro"},
                       ensure_ascii=False)
    par = _troca(1, texto)
    curto, = recibos_para_modelo(par[1:], contexto_chat.arquivar_verificado)
    payload = json.loads(curto["content"])
    assert normalizar_pares([par[0], curto]) == [par[0], curto]
    assert payload["estado"] == "falhou" and payload["codigo"] == 1
    assert "primeira linha" in payload["saida"] and "último erro" in payload["saida"]
    assert len(curto["content"]) < len(texto) / 4
    arquivo = payload["contexto_saida"].split()[2].rstrip(".")
    assert contexto_chat.recover(arquivo)["trechos"][0]["mensagem"] == str(json.dumps(par[1], ensure_ascii=False))[:12000]



def test_voltas_com_logs_extensos_nao_acumulam_recibos_no_prompt(tmp_path, monkeypatch):
    import contexto_chat
    from contexto_ferramentas import compactar_trilha, recibos_para_modelo
    from saida_ferramentas import normalizar_pares

    monkeypatch.setattr(contexto_chat, "ROOT", tmp_path)
    trilha = [{"role": "user", "content": "Valide sem alterar a API"}]
    for numero in range(26):
        log = f"Código de saída: 0\nTeste {numero}\n" + "log completo de compilação e teste!\n" * 1400
        chamada, resultado = _troca(numero, log)
        trilha.extend([chamada, *recibos_para_modelo([resultado], contexto_chat.arquivar_verificado)])
        trilha = compactar_trilha(trilha, contexto_chat.arquivar_verificado)
        assert contexto_chat.estimate(trilha) < 6000
        assert normalizar_pares(trilha) == trilha
    assert len(list(tmp_path.glob("*.json"))) >= 26



def test_orcamento_desconta_so_cache_confirmado_e_preserva_teto_bruto():
    from types import SimpleNamespace as NS
    import pytest
    from llm import ErroOrcamentoTokens, _ReservaDeTokens

    reserva = _ReservaDeTokens(10000)
    uso_cache = NS(prompt_tokens=8000, completion_tokens=100,
                   prompt_tokens_details=NS(cached_tokens=8000))
    debitar = reserva.reservar(8000, 1000)
    debitar(uso_cache)
    debitar(uso_cache)
    assert reserva.restantes == 9100

    # Saldo ponderado teria espaço, mas o teto bruto barra a próxima rodada.
    reserva.reservar(8000, 1000)(uso_cache)
    reserva.reservar(7500, 500)(NS(prompt_tokens=7500, completion_tokens=100,
                                   prompt_tokens_details=NS(cached_tokens=7500)))
    assert reserva.restantes == 7350
    with pytest.raises(ErroOrcamentoTokens):
        reserva.reservar(6000, 1000)


def test_orcamento_ignora_recibo_de_cache_impossivel_e_mantem_estima_sem_recibo():
    from types import SimpleNamespace as NS
    from llm import _ReservaDeTokens

    reserva = _ReservaDeTokens(10000)
    reserva.reservar(2000, 1000)(None)
    reserva.reservar(2000, 1000)(
        NS(prompt_tokens=2000, completion_tokens=100,
           prompt_tokens_details=NS(cached_tokens=2001)))
    assert reserva.restantes == 4900


def test_turno_sem_teto_acumulado_ainda_mede_uso_do_stream(monkeypatch):
    from types import SimpleNamespace as NS
    import llm

    monkeypatch.delenv("EMILY_ORCAMENTO_TURNO_TOKENS", raising=False)
    cfg = llm.Rota("openai", "cx/gpt-6.2-sol", max_tokens=4096)
    monkeypatch.setattr(llm, "rota", lambda _: cfg)
    monkeypatch.setattr(llm, "limitador_de", lambda *args: NS(adquirir=lambda **kw: True))
    monkeypatch.setitem(llm.PROVEDORES_CONFIG, "openai", NS(tipo="omniroute_codex", rpm=60))
    provedor = llm.ProvedorOpenAI("openai", "http://localhost:20128/v1", "teste")
    monkeypatch.setitem(llm.PROVEDORES, "openai", provedor)
    monkeypatch.setattr(llm, "_cliente_para_tentativa", lambda cliente, stream: cliente)
    consumos = []
    monkeypatch.setattr(llm, "_evento_execucao", lambda tipo, *args, **kw:
                        consumos.append(kw) if tipo == "model_tokens" else None)

    def criar(**corpo):
        assert corpo["stream_options"] == {"include_usage": True}
        yield NS(choices=[NS(delta=NS(content="etapa concluída"))])
        yield NS(choices=[], usage=NS(prompt_tokens=20_000, completion_tokens=250))

    cliente = NS(chat=NS(completions=NS(create=criar)))
    monkeypatch.setattr(provedor, "_obter_cliente", lambda: cliente)

    @llm.limitar_tokens_do_turno
    def checar():
        for _ in range(70):
            fluxo = llm.chamar([{"role": "user", "content": "Continue a análise."}], stream=True)
            assert list(fluxo) == ["etapa concluída"]

    checar()
    assert len(consumos) == 70
    assert sum(recibo["input_tokens"] for recibo in consumos) == 1_400_000



def test_pagina_recuperada_vai_inteira_uma_vez_sem_criar_outra_copia(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import contexto_chat
    from contexto_ferramentas import compactar_trilha, recibos_para_modelo
    from saida_ferramentas import normalizar_pares

    monkeypatch.setattr(contexto_chat, "ROOT", tmp_path)
    pagina = json.dumps({"ok": True, "arquivo": "a" * 64, "total": 8, "proximo": 2,
                         "trechos": [{"indice": 1, "mensagem": "diagnóstico " * 2000}]})
    chamada, resposta = _troca(1, pagina)
    chamada["tool_calls"][0]["function"]["name"] = "contexto_recuperar"
    execucao = SimpleNamespace(id_chamada="c1", nome="contexto_recuperar")
    recibo, = recibos_para_modelo([resposta], contexto_chat.arquivar_verificado, execucoes=[execucao])

    assert compactar_trilha([chamada, recibo], contexto_chat.arquivar_verificado)[-1] == resposta
    trilha = compactar_trilha([chamada, recibo, *_troca(2, "teste passou")],
                              contexto_chat.arquivar_verificado)
    assert normalizar_pares(trilha) == trilha
    dados = json.loads(trilha[1]["content"])
    assert dados["proximo"] == 2 and dados["arquivo"] == "a" * 64
    assert "trechos" not in dados and not list(tmp_path.glob("*.json"))


def test_historico_extenso_e_reduzido_sem_perder_pedidos_humanos(tmp_path, monkeypatch):
    import contexto_chat

    monkeypatch.setattr(contexto_chat, "ROOT", tmp_path)
    humano = {"role": "user", "content": "Procure o arquivo de configuração, sem editar."}
    antiga = {"role": "assistant", "content": "relatório detalhado " * 3000}
    atual = {"role": "user", "content": "Confirme o nome exato."}
    trilha = [{"role": "system", "content": "Instruções"}, humano, antiga, atual]
    trilha.extend(_troca(1, "resultado novo"))

    argumentos = {"tools": [], "model": "cx/gpt-6.2-sol", "economizar_historico": True}
    curta, medidor = contexto_chat.prepare(trilha, **argumentos)
    assert curta[1] == humano and curta[3] == atual and curta[-2:] == trilha[-2:]
    assert medidor["used"] < contexto_chat.estimate(trilha) / 3
    arquivo = curta[2]["content"].rsplit(" ", 1)[-1].rstrip(".")
    original = contexto_chat.read_message(arquivo, 0, limite=24000)
    assert original["texto"].startswith('{"role": "assistant", "content": "relatório detalhado')
    assert original["proximo"] is not None and trilha[2] == antiga
    assert contexto_chat.prepare(curta, **argumentos)[0] == curta


def test_limites_equivalentes_nao_releem_a_mesma_pagina():
    from laco_ferramentas import Motor
    from llm import ChamadaFerramenta

    motor = Motor(catalogo=[], rotulo="TESTE")
    arquivo = "a" * 64
    def chamada(ident, **args):
        return ChamadaFerramenta(ident, "contexto_recuperar", json.dumps(dict(arquivo=arquivo, **args)))

    assert motor._barrar_repetida(chamada("a", limite=12, consulta="Teste")) is None
    assert motor._barrar_repetida(chamada("b", limite=4, inicio=0, consulta="teste")).repetida
    assert motor._barrar_repetida(chamada("c", limite=8, inicio=1, consulta="teste")) is None



def test_busca_por_dominio_respeita_limite_e_nao_bloqueia_ferramentas_ocultas():
    import mesa_ferramentas as mf

    mesa = mf.mesa_geral()
    anteriores = {e["function"]["name"] for e in mesa.esquemas()}
    resposta = mesa.tratar(mf.NOME_BUSCA, {"dominio": "programacao", "limite": 8})
    novas = {e["function"]["name"] for e in mesa.esquemas()} - anteriores
    assert len(novas) == 8
    restantes = set(mesa.dominios["programacao"]) - novas - anteriores
    assert restantes and all(mesa.permite(n) and n in resposta for n in restantes)

    mesa = mf.mesa_geral()
    mesa.tratar(mf.NOME_BUSCA, {"dominio": "programacao", "consulta": "listar sessões", "limite": 1})
    assert len(mesa.abertas) == 1 and mesa.abertas[0].startswith("programacao_")


def test_catalogo_durante_trabalho_local_mantem_descoberta_e_permissoes():
    import mesa_ferramentas as mf

    mesa = mf.mesa_geral()
    mesa.tratar(mf.NOME_BUSCA, {"dominio": "programacao", "limite": 2})
    completos = mesa.esquemas()
    locais = mf.esquemas_para_trabalho_local(completos, mesa.abertas, ["abrir_pasta"])
    nomes = {e["function"]["name"] for e in locais}
    assert set(mesa.abertas) <= nomes
    assert {"executar_terminal", "pedir_permissoes_chat", "abrir_pasta", mf.NOME_BUSCA} <= nomes
    assert "controlar_tomada" not in nomes and mesa.permite("controlar_tomada")
    assert len(locais) < len(completos) / 2
