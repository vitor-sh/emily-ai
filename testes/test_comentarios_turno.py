import pytest
from types import SimpleNamespace

@pytest.mark.parametrize('late',[False,True])
def test_preambulos_em_ordem_nao_viram_resposta_final(monkeypatch,late):
    import modelo as m
    import llm, ferramentas as f, politica_agente as p
    # Este teste cobre a ORDEM dos comentários; a frequência tem teste próprio.
    monkeypatch.setattr(m,'INTERVALO_COMENTARIO_S',0)
    monkeypatch.setattr(m,'PASSOS_ENTRE_COMENTARIOS',1)
    events=[];requests=[]
    tool=f.Ferramenta(nome='teste_leitura_progresso',descricao='Leitura de teste',propriedades={'indice':{'type':'integer'}},obrigatorios=[],somente_leitura=True,executar=lambda indice=0:'ok')
    monkeypatch.setitem(f.CATALOGO,tool.nome,tool)
    monkeypatch.setattr(f,'esquemas_com_dominios',lambda *a,**kw:[{'type':'function','function':{'name':tool.nome,'description':tool.descricao,'parameters':{'type':'object','properties':{}}}}])
    for name in ['_registrar_memoria_unificada','_envelhecer_dominios','registrar_ferramenta_executada']:
        monkeypatch.setattr(m,name,lambda *a,**kw:None)
    monkeypatch.setattr(m,'_mensagens_para_turno',lambda *a, **kw:[])
    monkeypatch.setattr(m,'_memoria_unificada_ativa',lambda:True)
    monkeypatch.setattr(p,'revisar_apos_ferramentas',lambda pedido,texto,*a:{'texto':texto,'continuar':False})
    phrases=['Vou começar conferindo o recurso compartilhado.','Encontrei a causa; vou verificar o segundo seletor.']
    class Flow:
        def __init__(self,index):self.index=index;self.preambulo=phrases[index] if index<2 else '';self.chamadas=[] if late or index>=2 else [llm.ChamadaFerramenta(id=str(index),nome=tool.nome,argumentos='{"indice":'+str(self.index)+'}')]
        def quer_ferramenta(self):return self.index<2 and not late
        def texto(self):
            if self.index<2:
                self.chamadas=[llm.ChamadaFerramenta(id=str(self.index),nome=tool.nome,argumentos='{"indice":'+str(self.index)+'}')]
                return iter([phrases[self.index]])
            return iter(['Resultado verificado.'])
    def request(messages,**kw):requests.append(messages.copy());return Flow(len(requests)-1)
    monkeypatch.setattr(llm,'chamar_com_ferramentas',request)
    before=m.historico.copy()
    try:
        m.historico.clear()
        result=m.conversar_com_ferramentas('Confira os dois seletores.',on_progresso=lambda phase,data:events.append((phase,data)),canal='web')
        assert result=='Resultado verificado.'
        assert [data['texto'] for phase,data in events if phase=='fala']==phrases
        phases=[phase for phase,data in events if phase in {'fala','ferramenta','resultado'}]
        assert phases==['fala','ferramenta','resultado','fala','ferramenta','resultado']
        assert requests[1][-2]['content']==phrases[0]
    finally:m.historico[:]=before


def test_comentario_embutido_nao_vaza_para_ferramenta():
    import modelo as m, llm
    original=[{'type':'function','function':{'name':'ler','parameters':{'type':'object','properties':{'arquivo':{'type':'string'}},'required':['arquivo']}}}]
    catalog=m._catalogo_com_comentario(original,inicial=True)
    # Opcional: obrigar o campo fazia o modelo comentar em toda primeira chamada.
    assert 'comentario_progresso' in catalog[0]['function']['parameters']['properties']
    assert 'comentario_progresso' not in catalog[0]['function']['parameters']['required']
    assert 'comentario_progresso' not in original[0]['function']['parameters']['properties']
    calls=[llm.ChamadaFerramenta(id='a',nome='ler',argumentos='{"arquivo":"web/app.js","comentario_progresso":"Vou conferir a interface."}')]
    assert m._extrair_comentarios(calls)==['Vou conferir a interface.']
    assert calls[0].args()=={'arquivo':'web/app.js'}


def test_filtro_deixa_poucos_comentarios_e_agrupa():
    import modelo as m
    agora=[0.0]
    f=m.FiltroComentarios(relogio=lambda:agora[0])
    assert f.deixa('Vou começar pelo arquivo de ferramentas.')
    # Logo em seguida, mesmo com passos, fica quieta.
    for _ in range(10): f.passo()
    assert not f.deixa('Li o próximo trecho.')
    agora[0]+=m.INTERVALO_COMENTARIO_S+1
    assert f.deixa('Achei dois problemas no executor; vou conferir o terceiro.')
    # Depois do intervalo mas sem passos suficientes, não.
    agora[0]+=m.INTERVALO_COMENTARIO_S+1
    f.passo()
    assert not f.deixa('Mais um trecho.')
    # Falha libera o comentário na hora.
    f.passo(ok=False)
    assert f.deixa('O teste falhou; mudando de abordagem.')
    assert not f.deixa('O teste falhou; mudando de abordagem.')  # repetido nunca


def test_filtro_nao_repete_o_mesmo_anuncio_com_outras_palavras():
    import modelo as m
    filtro = m.FiltroComentarios()
    assert filtro.deixa("Vou deixar a publicação para depois e verificar agora como a rotina funciona.")
    filtro.passo(ok=False)
    assert not filtro.deixa("Vou deixar a publicação para depois e conferir agora como a rotina funciona.")
    assert filtro.deixa("A rotina falha ao carregar uma agenda vazia.")


def test_botao_parar_aborta_o_que_falta_e_para_o_turno(monkeypatch):
    import modelo as m, llm, ferramentas as f, laco_ferramentas, json
    rodou=[]
    tool=f.Ferramenta(nome='teste_passo_parar',descricao='t',grupo='geral',somente_leitura=True,
                      executar=lambda i=0: rodou.append(i) or ('ok %d' % i))
    monkeypatch.setitem(f.CATALOGO,tool.nome,tool)
    motor=laco_ferramentas.Motor(catalogo=[{'type':'function','function':{'name':tool.nome}}])
    ev=__import__('threading').Event()
    chamadas=[llm.ChamadaFerramenta(id=str(i),nome=tool.nome,argumentos=json.dumps({'i':i})) for i in range(3)]
    def depois(nome,res): ev.set()
    ex=motor.executar(chamadas,depois=depois,parar=ev)
    assert rodou==[0]
    assert [e.resultado.erro for e in ex]==[None,'abortado','abortado']
    assert len(motor.mensagens(ex))==3  # todo tool_call tem resultado


def test_cancelar_turno_fecha_sem_resposta_e_sem_repetir_a_chamada(monkeypatch):
    import llm
    import modelo as m

    pedidos = []

    def chamada(*args, **kwargs):
        pedidos.append(1)
        m.cancelar_turno()
        raise llm.ErroTransporte("Fluxo fechado")

    monkeypatch.setattr(m, "_mensagens_para_turno", lambda *a, **kw: [])
    monkeypatch.setattr(llm, "chamar_com_ferramentas", chamada)
    antes = m.historico.copy()
    try:
        m.historico.clear()
        assert m.conversar_com_ferramentas("Faz uma tarefa longa.", canal="web") == ""
        assert len(pedidos) == 1
        assert any("interrompeu a tarefa" in str(x.get("content")) for x in m.historico)
        assert not any(x.get("role") == "assistant" for x in m.historico)
    finally:
        m.historico[:] = antes
        m.turno_cancelado.clear()


def test_rotulo_de_vazamento_nao_come_palavra_no_meio_do_stream():
    import modelo as m
    assert m._limpar_vazamento_de_registro(' ferramentas.py na raiz', preservar_inicio=True) == ' ferramentas.py na raiz'
    assert m._limpar_vazamento_de_registro('ferramentas.py tá ok') == 'ferramentas.py tá ok'
    assert m._limpar_vazamento_de_registro('[ferramenta]: abriu') == 'abriu'


def test_fala_retida_so_sai_quando_e_resposta():
    import queue, fala_stream
    fila = queue.Queue()
    a = fala_stream._AcumuladorDeFrases(fila)
    a.segurar()
    a.adicionar('Vou achar o ferramentas.py na raiz do projeto e ler com calma. ')
    a.fechar_frase()
    assert fila.empty()
    a.descartar(); a.segurar()           # virou preâmbulo de ferramenta
    a.adicionar('Vitor, não achei nada grave no arquivo. Só uns detalhes menores.')
    a.finalizar()
    falado = []
    while not fila.empty():
        falado.append(fila.get_nowait())
    assert falado and all('Vou achar' not in f for f in falado)
    assert 'não achei nada grave' in ' '.join(falado)


def test_rascunho_que_vira_ferramenta_sai_da_bolha_e_da_fala(monkeypatch):
    import modelo as m, llm, ferramentas as f, queue
    tool = f.Ferramenta(nome='teste_ler_rascunho', descricao='t', grupo='geral', somente_leitura=True,
                        executar=lambda: 'conteúdo')
    monkeypatch.setitem(f.CATALOGO, tool.nome, tool)
    monkeypatch.setattr(f, 'esquemas_com_dominios', lambda *a, **kw: [{'type': 'function', 'function': {
        'name': tool.nome, 'parameters': {'type': 'object', 'properties': {}}}}])
    for name in ['_registrar_memoria_unificada', '_envelhecer_dominios', 'registrar_ferramenta_executada']:
        monkeypatch.setattr(m, name, lambda *a, **kw: None)
    monkeypatch.setattr(m, '_mensagens_para_turno', lambda *a, **kw: [])
    monkeypatch.setattr(m, '_memoria_unificada_ativa', lambda: True)
    import politica_agente
    monkeypatch.setattr(politica_agente, 'revisar_se_preciso', lambda p, t, *a, **k: {'continuar': False, 'texto': t})

    class Flow:
        def __init__(self, texto, chamadas):
            self._t, self._c, self.preambulo = texto, chamadas, ''
        def quer_ferramenta(self): return False
        def texto(self): return iter([self._t])
        @property
        def chamadas(self): return self._c
        def finish_reason(self): return 'stop'
    respostas = iter([
        Flow('Vou achar o ferramentas.py na raiz do projeto e ler com calma.',
             [llm.ChamadaFerramenta(id='1', nome=tool.nome, argumentos='{}')]),
        Flow('Vitor, não achei nada grave no ferramentas.py.', []),
    ])
    monkeypatch.setattr(llm, 'chamar_com_ferramentas', lambda *a, **kw: next(respostas))
    eventos, fila = [], queue.Queue()
    antes = m.historico.copy()
    try:
        m.historico.clear()
        r = m.conversar_com_ferramentas('analisa os registros', canal='web', fila_frases=fila,
                                        on_progresso=lambda fase, dados: eventos.append((fase, dados)))
    finally:
        m.historico[:] = antes
    fases = [e[0] for e in eventos]
    assert 'descartar_rascunho' in fases
    assert fases.index('descartar_rascunho') < fases.index('ferramenta')
    # Depois do descarte, o texto ao vivo é só a resposta definitiva.
    depois = fases.index('descartar_rascunho')
    deltas = ''.join(d.get('texto', '') for fase, d in eventos[depois:] if fase == 'delta')
    assert 'Vou achar' not in deltas and 'não achei nada grave' in deltas
    falado = []
    while not fila.empty():
        item = fila.get_nowait()
        if item: falado.append(item)
    assert falado and not any('Vou achar' in f for f in falado)
    assert 'Vou achar' not in r


def test_raciocinio_sobe_so_quando_vira_codigo(monkeypatch):
    import modelo as m, llm
    from types import SimpleNamespace as N
    monkeypatch.setattr(llm, 'rota', lambda nome: N(raciocinio='medio'))
    e = lambda nome: N(nome=nome, escalonou=False)
    assert m._raciocinio_para_codigo([], 'conversa') == {}
    assert m._raciocinio_para_codigo([e('controlar_luz')], 'conversa') == {}
    assert m._raciocinio_para_codigo([e('ler_arquivo')], 'conversa') == {'raciocinio': 'alto'}
    assert m._raciocinio_para_codigo([e('programacao_editar')], 'conversa') == {'raciocinio': 'alto'}
    monkeypatch.setattr(llm, 'rota', lambda nome: N(raciocinio='maximo'))
    assert m._raciocinio_para_codigo([e('editar_arquivo')], 'conversa') == {}  # nunca desce


def test_raciocinio_medio_depois_de_so_explorar(monkeypatch):
    import modelo as m, llm
    from types import SimpleNamespace as N
    from ferramentas import ResultadoFerramenta as R
    def e(nome, texto='ok', ok=True, escalonou=False):
        return N(nome=nome, escalonou=escalonou, resultado=R(texto=texto, ok=ok, mudou=False))
    leu = [e('ler_arquivo')]
    terminal_ok = e('executar_terminal', 'Código de saída: 0\nTempo: 1 s')
    terminal_falhou = e('executar_terminal', 'Código de saída: 1\nTraceback')
    editou = e('editar_arquivo')

    monkeypatch.setattr(llm, 'rota', lambda nome: N(raciocinio='alto'))
    assert m._raciocinio_para_codigo(leu, 'conversa') == {}  # primeira volta
    assert m._raciocinio_para_codigo(leu, 'conversa', rodada=leu) == {'raciocinio': 'medio'}
    assert m._raciocinio_para_codigo(leu, 'conversa', rodada=[terminal_ok]) == {'raciocinio': 'medio'}
    # Falha pede diagnóstico; edição e mistura com edição voltam ao alto.
    assert m._raciocinio_para_codigo(leu, 'conversa', rodada=[terminal_falhou]) == {}
    assert m._raciocinio_para_codigo(leu, 'conversa', rodada=[editou]) == {}
    assert m._raciocinio_para_codigo(leu, 'conversa', rodada=[terminal_ok, editou]) == {}
    assert m._raciocinio_para_codigo(leu, 'conversa', rodada=[e('ler_arquivo', ok=False)]) == {}
    # Turno só de terminal também explora; abrir o catálogo não conta como passo.
    assert m._raciocinio_para_codigo([terminal_ok], 'conversa', rodada=[terminal_ok]) == {'raciocinio': 'medio'}
    assert m._raciocinio_para_codigo(leu, 'conversa', rodada=[e('buscar_ferramentas', escalonou=True)]) == {}

    monkeypatch.setattr(llm, 'rota', lambda nome: N(raciocinio='medio'))
    assert m._raciocinio_para_codigo(leu, 'conversa', rodada=leu) == {}  # fica no médio
    assert m._raciocinio_para_codigo(leu, 'conversa', rodada=[editou]) == {'raciocinio': 'alto'}

    for nivel in ('extra_alto', 'maximo'):  # escolha explícita acima de alto vale sempre
        monkeypatch.setattr(llm, 'rota', lambda nome, n=nivel: N(raciocinio=n))
        assert m._raciocinio_para_codigo(leu, 'conversa', rodada=leu) == {}
