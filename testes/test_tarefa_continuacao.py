"""Regressões da parada prematura e da retomada sem perder evidências."""
import json
import pytest

@pytest.fixture
def agent(monkeypatch, tmp_path):
    import modelo as m, llm, ferramentas as f, politica_agente as p, tarefa_pendente as t, contexto_chat
    tool = f.Ferramenta(nome='teste_etapa_continuacao', descricao='Leitura local de teste',
        propriedades={'indice': {'type': 'integer'}}, obrigatorios=[], somente_leitura=True,
        executar=lambda indice=0: 'etapa verificada '+str(indice))
    monkeypatch.setitem(f.CATALOGO, tool.nome, tool)
    esquemas_originais = f.esquemas_com_dominios
    raiz_original = m._mensagens_para_turno
    monkeypatch.setattr(f, 'esquemas_com_dominios', lambda *a, **k: [{'type':'function','function':{
        'name':tool.nome,'parameters':{'type':'object','properties':{'indice':{'type':'integer'}}}}}])
    for name in ['_registrar_memoria_unificada','_envelhecer_dominios','registrar_ferramenta_executada']:
        monkeypatch.setattr(m, name, lambda *a, **k: None)
    monkeypatch.setattr(m, '_mensagens_para_turno', lambda extra='', **kwargs: [])
    monkeypatch.setattr(m, '_memoria_unificada_ativa', lambda: True)
    monkeypatch.setattr(m, 'web_turno_cid', lambda: 'conversa-teste')
    monkeypatch.setattr(t, 'ROOT', tmp_path/'pending')
    monkeypatch.setattr(contexto_chat, 'ROOT', tmp_path/'archives')
    old = m.historico.copy()
    m.historico.clear()
    requests=[]
    real_review = p.revisar_apos_ferramentas
    def run(sequence, reviews, pedido='Rode os testes do projeto e confirme o resultado.', structured=False,
            canal='web', medir=False):
        if medir:
            monkeypatch.setattr(f, 'esquemas_com_dominios', esquemas_originais)
            monkeypatch.setattr(m, '_mensagens_para_turno', raiz_original)
            monkeypatch.setattr(m, '_bloco_memoria_unificada', lambda *a, **k: "")
            monkeypatch.setattr(m, '_bloco_pagina_fixada', lambda: "")
            monkeypatch.setattr(m, '_bloco_ferramentas_executadas', lambda: "")
        seq=iter(sequence); rev=iter(reviews)
        class Flow:
            def __init__(self, step):
                self.step=step;self.preambulo='';self.chamadas=[]
                if isinstance(step,int):
                    self.chamadas=[llm.ChamadaFerramenta(id=str(len(requests)),nome=tool.nome,argumentos=json.dumps({'indice':step}))]
                elif isinstance(step,tuple):
                    nome,args=step
                    self.chamadas=[llm.ChamadaFerramenta(id=str(len(requests)),nome=nome,argumentos=json.dumps(args))]
            def quer_ferramenta(self): return self.step is None or isinstance(self.step,(int,tuple))
            def texto(self): return iter([self.step if isinstance(self.step,str) else ''])
        def request(messages, **kw):
            request.kwargs.append(kw.copy())
            requests.append(messages.copy())
            if medir:
                from types import SimpleNamespace
                entrada = contexto_chat.estimate(messages) + contexto_chat.estimate(kw['ferramentas'])
                reserva = llm._reserva_do_turno.get()
                conciliar = reserva.reservar(entrada, kw.get("max_tokens") or 4096)
                # Recibo sintético sem desconto de cache. O estimador local
                # conserva margem para a representação de mensagens e schemas.
                conciliar(SimpleNamespace(prompt_tokens=(entrada * 3 + 4) // 5,
                                           completion_tokens=140))
            passo = next(seq)
            return Flow(passo() if callable(passo) else passo)
        request.kwargs = []
        monkeypatch.setattr(llm,'chamar_com_ferramentas',request)
        if structured:
            monkeypatch.setattr(p,'revisar_apos_ferramentas',real_review)
            monkeypatch.setattr(llm,'chamar',lambda *a,**kw:json.dumps(next(rev)))
        else:
            monkeypatch.setattr(p,'revisar_apos_ferramentas',lambda pedido,texto,*a:dict(next(rev),texto=texto))
        return m.conversar_com_ferramentas(pedido,canal=canal)
    yield run,m,t,requests
    m.historico[:]=old


def test_muitas_correcoes_com_progresso_nao_encerram_tarefa(agent):
    run,m,t,requests=agent
    sequence=[];reviews=[]
    for i in range(5):
        sequence += [i, 'Corrigi o teste; falta verificar e aplicar.']
        reviews += [{'continuar':True}]
    sequence += [5,'Tudo testado e aplicado.']
    reviews += [{'continuar':False,'tarefa_encerrada':True}]
    assert run(sequence,reviews)=='Tudo testado e aplicado.'
    assert len(requests)==12
    assert t.restore(':conversa-teste',m.historico) is None


def test_rascunhos_repetidos_nao_substituem_a_acao_nem_exigem_novo_turno(agent):
    run,m,t,requests=agent
    result=run(
        [0]+['Vou continuar.']*4+[1,'Agora testei e apliquei.'],
        [{'continuar':True}]*4+[{'continuar':False,'tarefa_encerrada':True}],
    )
    assert result=='Agora testei e apliquei.'
    assert 'Vou continuar.' not in result
    assert len(requests)==7
    assert t.restore(':conversa-teste',m.historico) is None


def test_revisao_recebe_confirmacao_atual_de_teste_e_diff(agent, monkeypatch):
    run, _, _, requests = agent
    import trabalho_codigo

    monkeypatch.setattr(trabalho_codigo, "revisao_local_confirmada", lambda _: True)
    resultado = run(
        [0, "A alteração local foi testada e o diff foi revisado."],
        [{"continuar": False, "tarefa_encerrada": True}],
        pedido="Corrija a função e publique a release.",
    )

    assert resultado == "A alteração local foi testada e o diff foi revisado."
    assert any("alterações locais testadas" in m.get("content", "") for m in requests[-1])
    assert not trabalho_codigo.verificacao_local_concluida("qualquer", "publique a release")


@pytest.mark.parametrize("entrega_externa", [False, True])
def test_retomada_classifica_pelo_pedido_original(agent, monkeypatch, entrega_externa):
    run, _, tarefa, requests = agent
    import conversas
    import trabalho_codigo

    pedido = "Corrija a função e rode os testes."
    if entrega_externa:
        pedido += " Publique a release."
    monkeypatch.setattr(conversas, "pedidos_da_retomada", lambda _cid: pedido)
    monkeypatch.setattr(tarefa, "restore", lambda *_: {"role": "system", "content": tarefa.MARKER})
    monkeypatch.setattr(trabalho_codigo, "revisao_local_confirmada", lambda _: True)
    monkeypatch.setattr(trabalho_codigo, "plano_atual", lambda _: [
        {"passo": "verificar a mudança", "estado": "concluido"},
    ])
    revisoes = [{"continuar": False, "tarefa_encerrada": True}] if entrega_externa else []

    saida = run([0, "A versão local está verificada."], revisoes, pedido=conversas.PEDIDO_RETOMAR_TURNO)

    assert saida == "A versão local está verificada."
    assert len(requests) == 2


def test_pendencia_deterministica_impede_sucesso_prematuro_e_perda_do_checkpoint(agent, monkeypatch):
    run,m,t,requests=agent
    import ferramentas as f
    import trabalho_codigo as tc
    liberado={'valor':False}
    tool=f.CATALOGO['teste_etapa_continuacao']
    executar=tool.executar
    def executar_e_liberar(indice=0):
        if indice==1:
            liberado['valor']=True
        return executar(indice=indice)
    monkeypatch.setattr(tool,'executar',executar_e_liberar)
    monkeypatch.setattr(tc,'pendencias',lambda _ident: [] if liberado['valor'] else ['verificação ainda pendente'])
    # Até 3 cobranças: o rascunho otimista é retido e a Emily volta a agir.
    # Com a pendência aberta, o executor retém sem consultar a revisão.
    result=run(
        [0]+['Tudo concluído.']*2+[1,'Tudo concluído.'],
        [{'continuar':False,'tarefa_encerrada':True}],
    )
    assert result=='Tudo concluído.'
    assert 'Ainda não verificado' not in result
    assert len(requests)==5
    assert t.restore(':conversa-teste',m.historico) is None


def test_tool_call_incompleta_tenta_nova_decisao_sem_executar_fragmento(agent):
    run,m,t,requests=agent
    result=run([None,0,'Concluído e verificado.'],[
        {'continuar':False,'tarefa_encerrada':True},
    ])
    assert result=='Concluído e verificado.'
    assert len(requests)==3
    assert t.restore(':conversa-teste',m.historico) is None


def test_emily_code_preserva_checkpoint_na_conversa_propria(agent, monkeypatch):
    run,m,t,requests=agent
    import emily_code
    monkeypatch.setattr(emily_code,'code_conversa_atual',lambda:'code-1')
    result=run([0,None,None,None],[],canal='emily_code')
    assert 'três decisões incompletas' in result
    assert t.restore(':code:code-1',m.historico) is not None
    t.clear(':code:code-1')


def test_registro_nao_vaza_conversas_nem_ramos(monkeypatch,tmp_path):
    import tarefa_pendente as t, contexto_chat
    monkeypatch.setattr(t,'ROOT',tmp_path/'pending')
    monkeypatch.setattr(contexto_chat,'ROOT',tmp_path/'archive')
    history=[{'role':'user','content':'Corrija o botão'}]
    messages=history+[{'role':'tool','content':'teste passou; falta aplicar'}]
    t.save('a',history,messages)
    assert t.restore('a',history+[{'role':'assistant','content':'interrupção'}])
    assert t.restore('b',history) is None
    assert t.restore('a',[{'role':'user','content':'Não faça nada'}]) is None
    record=json.loads(t._path('a').read_text())
    assert contexto_chat.recover(record['archive'])


def test_revisao_retomada_usa_objetivo_antigo_e_evidencia(monkeypatch):
    import politica_agente as p, llm, tarefa_pendente as t
    received=[]
    monkeypatch.setattr(llm,'chamar',lambda messages,**kw:received.append(json.loads(messages[-1]['content'])) or
                        '{"continuar":true,"texto":"Ainda falta aplicar.","tarefa_encerrada":false}')
    messages=[{'role':'user','content':'Corrija, teste e aplique.'}]+[
        {'role':'assistant','content':'etapa '+str(i)} for i in range(30)]+[
        {'role':'system','content':t.MARKER+'Teste aprovado; falta aplicar.'},
        {'role':'user','content':'Por que você parou?'}]
    result=p.revisar_apos_ferramentas('Por que você parou?','Vou continuar.',messages,'conversa')
    assert result['continuar'] and not result['tarefa_encerrada']
    assert received[0]['registro'][0]==messages[0]


def test_explica_sem_executar_e_preserva_pendencia_ate_cancelamento(agent):
    run,m,t,requests=agent
    m.historico[:]=[{'role':'user','content':'Corrija, teste e aplique a mudança.'}]
    t.save(':conversa-teste',m.historico,
           m.historico+[{'role':'tool','content':'teste passou; falta aplicar'}])
    result=run(['Vou explicar o motivo.'],[{'continuar':False,'tarefa_encerrada':False}],
               'Só explique, não continue agora.')
    assert result=='Vou explicar o motivo.'
    assert t.restore(':conversa-teste',m.historico)
    result=run(['Cancelei a tarefa.'],[{'continuar':False,'tarefa_encerrada':True}],
               'Cancele essa tarefa.')
    assert result=='Cancelei a tarefa.'
    assert t.restore(':conversa-teste',m.historico) is None


def test_revisao_invalida_tem_recuperacao_e_nao_encerra_pendencia(monkeypatch):
    import llm, politica_agente as p
    replies=iter(['inválido','{"continuar":true,"texto":"Falta aplicar.","tarefa_encerrada":false}'])
    monkeypatch.setattr(llm,'chamar',lambda *a,**kw:next(replies))
    messages=[{'role':'tool','content':'testes passaram; não aplicado'}]
    assert p.revisar_apos_ferramentas('Teste e aplique.','Falta aplicar.',messages,'conversa')['continuar']
    monkeypatch.setattr(llm,'chamar',lambda *a,**kw:'inválido')
    result=p.revisar_apos_ferramentas('Teste e aplique.','Pronto.',messages,'conversa')
    assert not result['tarefa_encerrada'] and result['revisao_indisponivel']
    assert 'pendente' in result['texto']


def test_revisor_aceita_desfecho_sem_repetir_rascunho(monkeypatch):
    import llm, politica_agente as p
    chamadas = []

    def revisar(*args, **kwargs):
        chamadas.append(kwargs)
        return '{"desfecho":"concluido","evidencia_conclusao":"teste e aplicação confirmados"}'

    monkeypatch.setattr(llm, 'chamar', revisar)
    resultado = p.revisar_resposta('Teste e aplique.', 'Testado e aplicado.', [], 'conversa')
    assert resultado['tarefa_encerrada']
    assert resultado['texto'] == 'Testado e aplicado.'
    assert len(chamadas) == 1


def test_conclusao_sem_campo_de_evidencia_refaz_a_revisao(monkeypatch):
    import llm
    import politica_agente

    respostas = iter([
        '{"desfecho":"concluido","pendencias":[]}',
        '{"desfecho":"concluido","evidencia_conclusao":"A saída foi conferida"}',
    ])
    chamadas = []

    def revisar(mensagens, **_kw):
        chamadas.append(mensagens[0]["content"])
        return next(respostas)

    monkeypatch.setattr(llm, "chamar", revisar)
    resultado = politica_agente.revisar_resposta(
        "Confira o exemplo.", "A saída do exemplo foi conferida.", [], "conversa",
    )

    assert resultado["tarefa_encerrada"]
    assert resultado["texto"] == "A saída do exemplo foi conferida."
    assert len(chamadas) == 2
    assert all("evidencia_conclusao" in mensagem for mensagem in chamadas)


def test_conversa_nao_depende_do_revisor_por_ferramenta_antiga(monkeypatch):
    import llm, politica_agente as p
    monkeypatch.setattr(llm, 'chamar', lambda *a, **k: pytest.fail('revisor chamado'))
    mensagens = [{'role': 'tool', 'content': 'resultado de outro pedido'},
                 {'role': 'user', 'content': 'O que você acha?'}]
    rascunho = 'Não tenho preferência. Você gosta mais dessa opção?'
    resultado = p.revisar_se_preciso('O que você acha?', rascunho, mensagens, 'conversa')
    assert resultado['texto'] == rascunho
    assert resultado['desfecho'] == 'conversa'


def test_tarefa_real_continua_apos_mais_de_180_rodadas(agent):
    run,m,t,requests=agent
    assert run(list(range(200))+['Testado e aplicado.'],[{'continuar':False,'tarefa_encerrada':True}]) == 'Testado e aplicado.'
    assert len(requests)==201
    assert t.restore(':conversa-teste',m.historico) is None


def test_consultas_iguais_ao_teste_ativo_nao_impedem_aplicacao(agent, monkeypatch):
    run,m,t,requests=agent
    import ferramentas as f
    tool=f.CATALOGO['teste_etapa_continuacao']
    monkeypatch.setattr(tool,'nome','programacao_status')
    monkeypatch.setitem(f.CATALOGO,'programacao_status',tool)
    monkeypatch.setattr(tool,'executar',lambda indice=0,**_kw: json.dumps(dict(ok=True,trabalho='job',estado='executando' if indice==0 else 'concluido')))
    assert run([0]*40+[1, 'Teste terminou e mudança aplicada.'],[{'continuar':False,'tarefa_encerrada':True}]) == 'Teste terminou e mudança aplicada.'
    assert len(requests)==42


def test_incomplete_draft_does_not_end_real_loop_or_require_confirmation(agent):
    run,m,t,requests=agent
    answer=run([0,'Preparei a cópia. Quer que eu aplique?',1,'Mudança testada e aplicada.'],[
        {'desfecho':'concluido','continuar':False,'texto':'Preparei a cópia. Quer que eu aplique?',
         'pendencias':['aplicar a mudança autorizada'],'evidencia_conclusao':'cópia preparada'},
        {'desfecho':'concluido','texto':'Mudança testada e aplicada.','pendencias':[],
         'evidencia_conclusao':'ferramentas confirmaram a aplicação'}],structured=True)
    assert answer=='Mudança testada e aplicada.'
    assert len(requests)==4
    assert t.restore(':conversa-teste',m.historico) is None


def test_optional_confirmation_does_not_stop_but_indispensable_decision_does(agent):
    run,m,t,requests=agent
    answer=run([0,'Posso continuar?',1,'Preciso da decisão sobre excluir os dados.'],[
        {'desfecho':'aguardando_usuario','texto':'Posso continuar?',
         'dependencia_humana':False,'motivo_parada':'reconfirmar aplicação já autorizada'},
        {'desfecho':'aguardando_usuario','texto':'Preciso da decisão sobre excluir os dados.',
         'dependencia_humana':True,'motivo_parada':'Exclusão irreversível não autorizada; não há etapa independente.'}],structured=True)
    assert answer=='Preciso da decisão sobre excluir os dados.'
    assert len(requests)==4
    assert t.restore(':conversa-teste',m.historico)


@pytest.mark.parametrize('value,continues',[
    ({'desfecho':'bloqueado','motivo_parada':'primeiro teste falhou','alternativas_esgotadas':False},True),
    ({'desfecho':'bloqueado','motivo_parada':'serviço inacessível após alternativas','alternativas_esgotadas':True},False),
    ({'desfecho':'concluido','evidencia_conclusao':''},True),
    ({'desfecho':'cancelado'},False),
    ({'desfecho':'conversa'},False)])
def test_stopping_condition_is_required(value,continues):
    import politica_agente as p
    assert p.normalizar_revisao(value)['continuar']==continues


def test_bare_false_is_not_valid_completion():
    import politica_agente as p
    with pytest.raises(ValueError):p.normalizar_revisao({'continuar':False,'texto':'Parei.'})


def test_kimi_continuacao_usa_baixo_so_ate_primeira_acao(agent, monkeypatch):
    run, m, _t, _requests = agent
    import llm
    rota = llm.Rota(
        provedor='moonshot', modelo='moonshotai/kimi-k3.1-pro',
        max_tokens=4096, raciocinio='maximo', temperatura=0.85, rpm=36,
    )
    monkeypatch.setattr(m.llm, 'rota', lambda _nome: rota)

    resposta = run(
        ['Vou concluir a validação.', 0, 'Validação concluída.'],
        [{'continuar': True}, {'continuar': False, 'tarefa_encerrada': True}],
    )

    chamadas = m.llm.chamar_com_ferramentas.kwargs
    assert resposta == 'Validação concluída.'
    assert 'raciocinio' not in chamadas[0]
    assert chamadas[1]['raciocinio'] == 'baixo'
    assert 'raciocinio' not in chamadas[2]
    assert rota.raciocinio == 'maximo'


def test_chamada_duplicada_exige_alternativa_e_depois_restaura(agent, monkeypatch):
    run, m, _t, _requests = agent
    import ferramentas as f
    original = f.CATALOGO['teste_etapa_continuacao']
    executar_original = original.executar
    chamadas_a=[]
    chamadas_b=[]
    def executar_a(indice=0):
        chamadas_a.append(indice)
        return executar_original(indice=indice)
    monkeypatch.setattr(original, 'executar', executar_a)
    alternativa = f.Ferramenta(
        nome='teste_etapa_alternativa', descricao='Alternativa local de teste',
        propriedades={'indice': {'type': 'integer'}}, obrigatorios=[], somente_leitura=True,
        executar=lambda indice=0: chamadas_b.append(indice) or 'alternativa verificada')
    monkeypatch.setitem(f.CATALOGO, alternativa.nome, alternativa)
    import mesa_ferramentas
    monkeypatch.setattr(mesa_ferramentas, "NUCLEO_PROGRAMACAO", (original.nome, alternativa.nome))

    resposta = run([
        0,                                      # A executa pela primeira vez
        0,                                      # repetição idêntica é rejeitada
        (original.nome, {'indice': 1}),          # invocação direta não contorna
        (alternativa.nome, {'indice': 2}),       # alternativa libera o bloqueio
        (original.nome, {'indice': 1}),          # novos argumentos voltam a funcionar
        'Validação concluída com a alternativa.',
    ], [{'continuar': False, 'tarefa_encerrada': True}])

    assert resposta == 'Validação concluída com a alternativa.'
    assert 'Ainda não verificado' not in resposta
    assert chamadas_a == [0, 1]
    assert chamadas_b == [2]
    catalogos = m.llm.chamar_com_ferramentas.kwargs
    nomes = lambda i: {tool['function']['name'] for tool in catalogos[i]['ferramentas']}
    assert original.nome not in nomes(2) and alternativa.nome in nomes(2)
    assert original.nome in nomes(3) and alternativa.nome in nomes(3)
    assert original.nome in nomes(4) and alternativa.nome in nomes(4)
    assert original.nome in nomes(5) and alternativa.nome in nomes(5)
    assert any(msg.get('role') == 'system' and 'ANTI-LOOP' in msg.get('content', '')
               for msg in _requests[2])


def test_revisao_falha_em_rascunho_parcial_e_tarefa_avanca(agent):
    run, _, _, requests = agent
    resposta = run(
        [0, "Verifiquei um arquivo e preciso executar os testes.", 1, "Testado e aplicado."],
        [
            {"continuar": False, "revisao_indisponivel": True},
            {"continuar": False, "tarefa_encerrada": True},
        ],
    )
    assert resposta == "Testado e aplicado."
    assert len(requests) == 4


def test_resultados_sempre_diferentes_nao_param_a_tarefa(agent):
    # Critério do Fedora (09/12): não há teto de voltas. Cada resultado novo é
    # avanço, e só repetição ou inatividade param a tarefa.
    run, modelo, tarefa, requests = agent
    assert not hasattr(modelo, "LIMITE_VOLTAS_CODIGO")
    assert run(list(range(320)) + ["Testado e aplicado."],
               [{"continuar": False, "tarefa_encerrada": True}]) == "Testado e aplicado."
    assert len(requests) == 321
    assert tarefa.restore(":conversa-teste", modelo.historico) is None


def test_refatoracao_longa_recebe_correcoes_sem_disparar_escrita_antiga(agent, monkeypatch):
    run, m, t, requests = agent
    import ferramentas as f
    cid = "conversa-teste"
    executadas = []
    ferramenta = f.CATALOGO["teste_etapa_continuacao"]
    monkeypatch.setattr(ferramenta, "executar", lambda indice=0: executadas.append(indice) or f"arquivo {indice} conferido")
    assert m.web_turno_receber(cid, "Refatore o projeto.") == "novo"

    def trocar_rumo():
        assert m.web_turno_receber(cid, "Preserve a API antiga; siga com os testes.") == "adicionada"
        return 999

    def corrigir_teste():
        assert m.web_turno_receber(cid, "Inclua o teste de compatibilidade também.") == "adicionada"
        return 998

    try:
        # Refatorar é pedido de implementação e o roteiro não edita arquivo: a
        # resposta é cobrada 3 vezes e sai na quarta, como no Fedora.
        passos = [*range(26), trocar_rumo, *range(26, 63), corrigir_teste,
                  *range(63, 85), *["Refatoração e testes concluídos."] * 4]
        # A revisão é consultada a cada resposta, e o portão a sobrepõe nas 3 primeiras.
        resposta = run(passos, [{"continuar": False, "tarefa_encerrada": True}] * 4,
                       pedido="Refatore o código e rode os testes.")
        assert resposta == "Refatoração e testes concluídos."
        assert executadas == list(range(85))
        assert any("Preserve a API antiga" in str(p.get("content")) for p in requests[27])
        assert any("teste de compatibilidade" in str(p.get("content")) for p in requests[-1])
        # 85 etapas + 2 recados + 3 respostas retidas + a que sai.
        assert len(requests) == 91
        assert [i for i, chamada in enumerate(requests)
                if any(p.get("content") == m._AVISO_MENSAGEM_DURANTE_TAREFA for p in chamada)] == [27, 65]
        assert not m.web_turno_pendente(cid)
        # Nenhum arquivo foi editado: a resposta sai, mas a tarefa de
        # implementação continua pendente para o "continua" retomar.
        assert t.restore(":" + cid, m.historico)
    finally:
        m.web_turno_liberar(cid)



def test_trabalho_local_referenciado_conclui_muitas_etapas_sem_cache(agent, monkeypatch):
    run, m, _, chamadas = agent
    import ferramentas

    # 600 mil: desde 09/12 cada resultado chega inteiro até 8.000 tokens (antes 1.200),
    # então as 36 etapas ocupam mais contexto do que os 400 mil antigos.
    monkeypatch.setenv("EMILY_ORCAMENTO_TURNO_TOKENS", "600000")
    saida = "Estado verificado. " + "Resultado da verificação local. " * 35
    monkeypatch.setattr(ferramentas.CATALOGO["inspecionar_projeto"], "executar",
                        lambda caminho: ferramentas.consulta(f"{caminho}: {saida}"))
    etapas = [("inspecionar_projeto", {"caminho": f"pasta-{i}"}) for i in range(36)]
    assert run(etapas + ["Concluí e conferi os resultados."],
               [{"continuar": False, "tarefa_encerrada": True}],
               pedido="Então faz isso aqui pelo PC mesmo, começando pelo primeiro item.",
               medir=True) == "Concluí e conferi os resultados."

    assert len(chamadas) == 37
    normal = chamadas[0][0]["content"]
    trabalho = chamadas[1][0]["content"]
    assert "uma entrega verificável por vez" in trabalho
    assert len(trabalho) < len(normal) * 0.6
    assert all(c[0]["content"] == trabalho for c in chamadas[1:])
    assert all(any(x["role"] == "user" for x in c) for c in chamadas)


def test_continua_checkpoint_do_orcamento_sem_repetir_a_etapa_salva(agent, monkeypatch):
    import ferramentas

    run, m, pendencias, chamadas = agent
    monkeypatch.delenv("EMILY_ORCAMENTO_TURNO_TOKENS", raising=False)
    feitas = []

    def verificar(indice):
        feitas.append(indice)
        return f"Etapa {indice} verificada."

    monkeypatch.setattr(ferramentas.CATALOGO["teste_etapa_continuacao"], "executar", verificar)
    m.historico[:] = [{"role": "user", "content": "Verifique cada etapa do projeto."}]
    plano = [{"passo": "Inventariar o projeto", "estado": "concluido"},
             {"passo": "Verificar o resultado", "estado": "pendente"}]
    chave = ":conversa-teste"
    inventario = [
        {"role": "assistant", "tool_calls": [{"id": "inventario", "function": {
            "name": "teste_etapa_continuacao", "arguments": '{"indice":0}'}}]},
        {"role": "tool", "tool_call_id": "inventario", "content": "Etapa 0 verificada."},
    ]
    assert pendencias.save(chave, m.historico, m.historico + inventario, {"plano": plano})
    m.historico.append({"role": "assistant", "content": "A tarefa chegou ao orçamento deste turno."})

    concluido = [dict(passo, estado="concluido") for passo in plano]
    assert run([1, ("atualizar_plano", {"plano": concluido}), "Verifiquei o resultado."],
               [{"continuar": False, "tarefa_encerrada": True}],
               pedido="Continua Emily, me fala o que descobriu.") == "Verifiquei o resultado."
    assert feitas == [1]
    registro = next(mensagem for mensagem in chamadas[0] if mensagem.get("meta"))
    assert registro["meta"]["plano"] == plano
    assert "Etapa 0 verificada." in registro["content"]
    assert pendencias.restore(chave, m.historico) is None


def test_replanejar_com_consultas_novas_nao_pausa_a_tarefa(agent):
    # Critério do Fedora (09/12): voltar ao plano entre consultas com resultado
    # novo é trabalho. Antes, cinco voltas assim disparavam a intervenção.
    run, m, pendencias, chamadas = agent
    plano = [{"passo": "Ajustar a rotina", "estado": "em_andamento"}]
    etapas = [("atualizar_plano", {"plano": plano})]
    for indice in range(5):
        etapas.extend([indice, ("atualizar_plano", {"plano": plano, "explicacao": f"Consulta {indice}"})])
    etapas += [91, ("atualizar_plano", {"plano": [dict(plano[0], estado="concluido")]}),
               "Ajustei e conferi a rotina."]
    resultado = run(etapas, [{"continuar": False, "tarefa_encerrada": True}],
                    pedido="Rode os testes da rotina e confirme o resultado.")
    assert resultado == "Ajustei e conferi a rotina."
    assert not any("Intervenção automática de estagnação" in str(x.get("content", ""))
                   for chamada in chamadas for x in chamada)
    assert pendencias.restore(":conversa-teste", m.historico) is None


def test_releitura_das_proprias_saidas_nao_pausa_a_tarefa(agent, monkeypatch):
    # Reler saídas arquivadas do próprio turno é investigação, não estagnação.
    import re
    import ferramentas

    run, m, pendencias, chamadas = agent
    ferramenta = ferramentas.CATALOGO['teste_etapa_continuacao']
    monkeypatch.setattr(ferramenta, 'executar', lambda indice: f'Relatório {indice}\n' + 'Dados do projeto. ' * 2500)
    arquivos = []

    def reler():
        arquivo = next(re.search(r"Arquivo original: ([a-f0-9]{64})", msg['content'])[1]
                       for msg in reversed(chamadas[-1]) if 'Arquivo original: ' in str(msg.get('content')))
        arquivos.append(arquivo)
        return 'contexto_recuperar', {"arquivo": arquivo, "consulta": "Relatório"}

    etapas = [passo for indice in range(5) for passo in (indice, reler)]
    resultado = run(etapas + ["Conferi os cinco relatórios."],
                    [{"continuar": False, "tarefa_encerrada": True}],
                    pedido="Rode os testes da agenda local e confirme o resultado.")
    assert len(set(arquivos)) == 5
    assert resultado == "Conferi os cinco relatórios."
    assert not any("Intervenção automática de estagnação" in str(x.get("content", ""))
                   for chamada in chamadas for x in chamada)
