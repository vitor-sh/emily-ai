"""Fixtures de integração: sem despachar ferramentas ou usar credenciais."""
from datetime import datetime

PERMITIDAS = ('agendar_casa', 'mandar_mensagem_discord', 'mandar_dm_discord', 'programacao_publicar')


def _texto(args, nome, maximo=2000, obrigatorio=False):
    valor = args.get(nome, '')
    if not isinstance(valor, str) or len(valor) > maximo or (obrigatorio and not valor.strip()):
        raise ValueError(f'Argumento inválido na simulação: {nome}.')
    return valor.strip()


def simular(nome, args, agora=None):
    if nome not in PERMITIDAS or not isinstance(args, dict):
        raise ValueError('Essa ferramenta não tem simulação cadastrada. Nada foi executado.')
    if nome == 'agendar_casa':
        import agenda_casa
        from ferramentas import _pedido_agenda

        if args.get('acao') != 'agendar' or args.get('ferramenta') != 'controlar_luz':
            raise ValueError('Só a criação de um agendamento de luz está disponível neste simulador.')
        permitidos = {'acao', 'ferramenta', 'acao_aparelho', 'quando', 'cor', 'brilho', 'temperatura'}
        if set(args) - permitidos:
            raise ValueError('Parâmetro fora da simulação de luz.')
        _texto(args, 'acao_aparelho', 30, obrigatorio=True)
        _texto(args, 'quando', 80, obrigatorio=True)
        _texto(args, 'cor', 40)
        for chave, minimo in (('brilho', 1), ('temperatura', 0)):
            if chave in args and (type(args[chave]) is not int or not minimo <= args[chave] <= 100):
                raise ValueError(f'Valor inválido na simulação: {chave}.')
        relogio = datetime.fromisoformat(agora) if agora else datetime.now()
        if relogio.tzinfo is not None:
            raise ValueError('Use data e hora locais sem fuso para o relógio de teste.')
        pedido = _pedido_agenda(**args)
        dados = agenda_casa.preparar_agendamento(pedido['ferramenta'], pedido['args'], pedido['quando'], agora=relogio)
        dados['horario_local'] = datetime.fromtimestamp(dados['quando']).isoformat(timespec='seconds')
        etapa = 'validação do agendamento'
    elif nome.startswith('mandar_'):
        alvo = 'canal' if nome == 'mandar_mensagem_discord' else 'pessoa'
        destino = _texto(args, alvo, 200, obrigatorio=alvo == 'pessoa')
        if alvo == 'pessoa':
            destino = _texto(args, 'nome_exato', 200) or destino
        dados = {'destino_fixture': destino or 'canal fictício',
                 'mensagem': _texto(args, 'mensagem', obrigatorio=True)}
        if alvo == 'canal':
            dados['servidor_fixture'] = _texto(args, 'servidor', 200) or 'servidor fictício'
        etapa = 'prévia da mensagem (sem resolver destinatários)'
    else:
        dados = {'destino_fixture': 'publicador de teste', 'etapas': ['verificar revisão', 'preparar pacote', 'enviar pacote'],
                 'prontidao_verificada': False}
        etapa = 'prévia do plano (sem compilar, publicar ou consultar a Oracle)'
    return {'ok': True, 'simulado': True, 'efeitos_reais': False, 'ferramenta': nome, 'etapa': etapa,
            'recibo': dados, 'mensagem': 'Simulação: nenhuma ação real foi executada.'}
