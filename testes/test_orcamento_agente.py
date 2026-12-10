import json
from orcamento_agente import OrcamentoAgente, trabalho_ativo


def test_progresso_nao_tem_teto_total_de_etapas_ou_tempo():
    now = [0]
    budget = OrcamentoAgente(clock=lambda: now[0])
    for step in range(250):
        now[0] += 60
        budget.registrar([str(step)])
        assert not budget.interromper()


def test_espera_confirmada_nao_vira_estagnacao():
    now = [0]
    budget = OrcamentoAgente(clock=lambda: now[0])
    for _ in range(200):
        now[0] += 10
        budget.registrar(['mesmo status'], aguardando=True)
        assert not budget.interromper()
    for _ in range(8):
        budget.registrar(['mesmo status'])
    assert budget.interromper()


def test_janela_de_inatividade_recomeca_apos_atividade():
    now = [0]
    budget = OrcamentoAgente(clock=lambda: now[0])
    now[0] = 590
    budget.registrar(['resultado novo'])
    now[0] = 610
    assert not budget.interromper()
    now[0] = 1190
    assert budget.interromper()


def test_apenas_status_estruturado_confirma_espera():
    data = dict(ok=True, trabalho='job', estado='executando')
    assert trabalho_ativo('programacao_status', json.dumps(data))
    assert trabalho_ativo('programacao_status', json.dumps(dict(ok=True, publicacao=data)))
    assert not trabalho_ativo('programacao_previa', json.dumps(data))
    assert not trabalho_ativo('programacao_status', 'O teste está executando')
    assert not trabalho_ativo('programacao_status', json.dumps(dict(data, estado='falhou')))
    assert not trabalho_ativo('programacao_status', json.dumps(dict(data, ok=False)))


def test_status_da_sessao_com_trabalho_ativo_conta_como_espera():
    sessao = dict(ok=True, estado='preparando', trabalhos=[
        dict(id='a', estado='concluido'), dict(id='b', estado='executando')])
    assert trabalho_ativo('programacao_status', json.dumps(sessao))
    parado = dict(sessao, trabalhos=[dict(id='a', estado='concluido')])
    assert not trabalho_ativo('programacao_status', json.dumps(parado))
    publicando = dict(ok=True, publicacao=dict(estado='publicando'))
    assert trabalho_ativo('programacao_status', json.dumps(publicando))
    assert not trabalho_ativo('programacao_status', json.dumps(dict(ok=True, trabalhos='x')))



def test_reescrever_plano_reler_arquivo_e_repetir_busca_nao_simulam_progresso():
    from types import SimpleNamespace
    from orcamento_agente import evidencias_do_lote

    def execucao(nome, texto, **args):
        return SimpleNamespace(nome=nome, argumentos=args, repetida=False,
                               resultado=SimpleNamespace(ok=True, texto=texto))

    for codigo in (False, True):
        orcamento = OrcamentoAgente()
        for volta in range(9):
            terminal = execucao("executar_terminal",
                               f"Código de saída: 0\nTempo: {volta} s\nSaída:\nNenhum resultado",
                               comando=f"busca {volta}")
            plano = execucao("atualizar_plano", f"Plano {volta}", plano=[{"passo": str(volta)}])
            arquivo = execucao("contexto_recuperar", json.dumps(
                {"trechos": [{"indice": 0, "mensagem": "mesmo histórico"}]}),
                arquivo="a" * 64, inicio=0, limite=volta + 4)
            evidencias, aguardando = evidencias_do_lote([terminal, plano, arquivo], codigo=codigo)
            assert orcamento.registrar(evidencias, aguardando=aguardando) is (volta == 0)
        assert orcamento.interromper()
        nova = execucao("contexto_recuperar", '{"trechos":[{"indice":1}]}', arquivo="a" * 64, inicio=1)
        evidencias, aguardando = evidencias_do_lote([nova], codigo=codigo)
        assert orcamento.registrar(evidencias, aguardando=aguardando)
        assert not orcamento.interromper()


def test_releitura_do_proprio_turno_nao_pausa_a_tarefa():
    # Critério do Fedora (09/12): voltar aos registros do turno é investigação,
    # não estagnação. Antes, cinco releituras pausavam a tarefa no meio.
    from types import SimpleNamespace as NS

    orcamento = OrcamentoAgente()
    plano = [{"passo": "Corrigir a rotina", "estado": "em_andamento"}]
    arquivos = {str(i) for i in range(5)}
    recuperacao = NS(nome="contexto_recuperar", argumentos={})
    for i in range(10):
        recuperacao.argumentos = {"arquivo": f"arquivo-anterior-{i}", "consulta": "alarme", "inicio": 0}
        orcamento.observar_plano([recuperacao], plano, arquivos, ja_tinha_plano=True)
    for arquivo in arquivos:
        recuperacao.argumentos = {"arquivo": arquivo, "consulta": "alarme", "inicio": 3}
        orcamento.observar_plano([recuperacao], [], arquivos, ja_tinha_plano=False)
        orcamento.registrar([arquivo])
    assert not orcamento.interromper()
    # O contador continua no checkpoint, para diagnóstico.
    assert orcamento.checkpoint()["apoio_sem_marco"] > 0

    patch = NS(nome="aplicar_patch", argumentos={}, repetida=False, resultado=NS(ok=True, mudou=True))
    orcamento.observar_plano([patch], plano, arquivos, ja_tinha_plano=True)
    assert not orcamento.interromper() and orcamento.checkpoint()["apoio_sem_marco"] == 0


def test_mesmo_resultado_repetido_ainda_para_a_tarefa():
    # O que o Fedora para: o MESMO resultado, sem nada novo, várias vezes.
    orcamento = OrcamentoAgente()
    assert orcamento.registrar(["leitura-1"])
    for _ in range(orcamento.repeticoes):
        orcamento.registrar(["leitura-1"])
    assert orcamento.interromper()


def test_buscas_de_terminal_com_os_mesmos_trechos_em_outra_ordem_nao_contam():
    from types import SimpleNamespace as NS
    from orcamento_agente import evidencias_do_lote

    orcamento = OrcamentoAgente()
    for i in range(10):
        texto = f"Código de saída: 0\nTempo: {i}s\nSaída:\nrotina.py:{i}:def rotina():\n{i} | return agenda"
        if i % 2:
            antes, linhas = texto.split("\nSaída:\n")
            texto = antes + "\nSaída:\n" + "\n".join(reversed(linhas.splitlines()))
        consulta = NS(nome="executar_terminal", repetida=False,
                      argumentos={"comando": f"git grep rotina -- x{i}"},
                      resultado=NS(ok=True, texto=texto))
        evidencias, espera = evidencias_do_lote([consulta], codigo=True)
        assert orcamento.registrar(evidencias, aguardando=espera) is (i == 0)
    assert orcamento.interromper()
    consulta.resultado.texto += "\nrotina.py:34:async def enviar_aviso():"
    assert orcamento.registrar(evidencias_do_lote([consulta], codigo=True)[0])
    assert not orcamento.interromper()
