"""Pesquisa e controle interno do mesmo bot Discord, sem sessão gráfica."""
import asyncio
import hmac
import json
import os
from pathlib import Path
import threading
from flask import Flask, jsonify, request

STATE = Path(os.environ.get('EMILY_DATA_DIR', '.'))/'discord-call-state.json'
_resume_attempted = False
_stopping = False

def salvar_call(channel_id):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps({'channel_id': int(channel_id or 0)}))
    tmp.chmod(0o600)
    os.replace(tmp, STATE)

async def retomar_call():
    global _resume_attempted
    if _resume_attempted: return
    _resume_attempted = True
    import discord_bot as bot
    try:
        channel = int(json.loads(STATE.read_text()).get('channel_id', 0))
    except (OSError, ValueError, TypeError): channel = 0
    if channel:
        if not await bot._conectar_voz(channel):
            print('[Oracle] Call anterior indisponível; chat continua ativo.', flush=True)

def registrar_estado_voz(channel):
    if not _stopping:
        salvar_call(channel.id if channel else 0)

async def acompanhar_call():
    import discord_bot as bot
    while True:
        if bot._pronto and _resume_attempted and not _stopping:
            vc = bot._voice_client
            if vc is None: salvar_call(0)
            elif vc.is_connected() and vc.channel: salvar_call(vc.channel.id)
            # Uma reconexão transitória não apaga o canal salvo.
        await asyncio.sleep(2)

PREFS_COMPARTILHADAS = ('nome', 'personalidade_extra')

def executar_casa(ferramenta, args):
    """Executa uma ação agendada da casa, com as mesmas travas do pedido feito na hora."""
    import casa_inteligente as casa
    from ferramentas import _pc_responde
    if ferramenta == 'controlar_luz':
        return casa.controlar_luz(args.get('acao', ''), alvo=str(args.get('alvo') or ''),
            cor=str(args.get('cor') or ''), brilho=args.get('brilho'), temperatura=args.get('temperatura'))
    if ferramenta == 'controlar_tomada':
        # 'aprovado' só existe quando o Vitor aprovou o corte do PC ao agendar.
        return casa.controlar_tomada(args.get('acao', ''), str(args.get('aparelho') or ''),
            pc_online=_pc_responde, aguardar_pc=args.get('aguardar_pc') is True,
            aprovado=args.get('aprovado') is True)
    raise ValueError(f'ferramenta não agendável: {ferramenta}')


def _com_agenda_resolvida(resultado, ferramenta, args):
    """Ação feita na hora tira da agenda o agendamento igual que ficou redundante."""
    if not resultado.get('ok'):
        return resultado
    try:
        import agenda_casa
        removidos = agenda_casa.resolver_conflitos(ferramenta, args)
    except Exception:  # noqa: BLE001 - agenda é extra; a ação já foi feita
        removidos = []
    if removidos:
        resultado = dict(resultado, mensagem=resultado.get('mensagem', '') +
                         ' Tirei da agenda: ' + '; '.join(removidos) + '.')
    return resultado


def create_app():
    app = Flask(__name__)
    app.config['MAX_CONTENT_LENGTH'] = 12*1024*1024

    @app.before_request
    def auth():
        cfg = json.loads(Path(os.environ['EMILY_RELAY_CONFIG']).read_text())
        expected = 'Bearer '+cfg['upload_key']
        if not hmac.compare_digest(request.headers.get('Authorization', ''), expected):
            return jsonify(erro='Não autorizado'), 401

    @app.get('/health')
    def health():
        import discord_bot as bot
        return jsonify(ok=True, discord_online=bot._client.is_ready(),
                       release=Path(__file__).resolve().parent.name,
                       voice_connected=bool(bot._voice_client and bot._voice_client.is_connected()))

    @app.post('/usage')
    def usage():
        import uso_codex
        return jsonify(uso_codex.cloud_usage())

    @app.post('/context')
    def context():
        import contexto_chat
        data=request.get_json(silent=True) or {}
        try:
            operation=data.get('operation','prepare')
            if operation=='recover':return jsonify(contexto_chat.recover(**data['args']))
            if operation=='read':return jsonify(contexto_chat.read_message(**data['args']))
            if operation=='profile':return jsonify(contexto_chat.profile(data.get('model')))
            if operation!='prepare' or not isinstance(data.get('messages'),list):raise ValueError('Pedido inválido')
            model=data.get('model','')
            if not isinstance(model,str) or len(model)>120:raise ValueError('Modelo inválido')
            messages,state=contexto_chat.prepare(data['messages'],data.get('tools',[]),model,data.get('output',10000))
            return jsonify(ok=True,messages=messages,context=state)
        except Exception as exc:
            return jsonify(ok=False,error=str(exc) if isinstance(exc,(ValueError,contexto_chat.ContextoCheio)) else 'Contexto indisponível; original preservado.'),422

    @app.post('/search')
    def search():
        data = request.get_json(silent=True)
        if not isinstance(data, dict): return jsonify(erro='Pedido inválido'), 400
        query = data.get('query', '')
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 1500:
            return jsonify(erro='Consulta vazia ou grande demais'), 400
        try: count = max(1, min(10, int(data.get('max', 5))))
        except (ValueError, TypeError): count = 5
        import pesquisa
        if not pesquisa.BRAVE_API_KEY: return jsonify(erro='Pesquisa não configurada'), 503
        try:
            response = pesquisa._brave_get(pesquisa._BRAVE_WEB_URL,
                params={'q': query.strip(), 'count': count, 'country': 'BR'}, timeout=(5, 20))
            try:
                if not response.ok: return jsonify(erro=f'Busca respondeu {response.status_code}'), 502
                results = (response.json().get('web') or {}).get('results') or []
                return jsonify(ok=True, resultados=[{'titulo': r.get('title') or r.get('url', ''),
                    'url': r.get('url', ''), 'resumo': r.get('description', '')} for r in results])
            finally: response.close()
        except Exception:
            return jsonify(erro='Pesquisa indisponível no momento'), 502

    @app.post('/programacao')
    def programacao_nuvem():
        """Ferramentas de código do celular quando o PC está desligado: mesmo contrato do PC."""
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get('operacao'), str) or not isinstance(data.get('argumentos', {}), dict):
            return jsonify(ok=False, mensagem='Pedido inválido'), 400
        try:
            import programacao_sessao as programacao
        except ImportError:  # módulo ainda não sincronizado: contrato antigo
            import programacao
        import programacao_diario
        try:
            try:
                import programacao_dedupe
                result = programacao_dedupe.executar(data['operacao'], data.get('argumentos', {}), programacao.execute)
            except ImportError:  # módulo ainda não sincronizado: segue sem deduplicar
                args = dict(data.get('argumentos', {})); args.pop('pedido_id', None)
                result = programacao.execute(data['operacao'], args)
            try: programacao_diario.registrar(data['operacao'], data.get('argumentos', {}), result)
            except Exception: pass
            return jsonify(result)
        except Exception as exc:  # nunca vaza traceback ao celular
            return jsonify(ok=False, mensagem='falha interna: ' + type(exc).__name__)

    @app.post('/casa')
    def casa():
        """Lâmpada e tomada pela nuvem da Tuya, para o Android funcionar com o PC desligado."""
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get('args', {}), dict):
            return jsonify(ok=False, mensagem='Pedido inválido'), 400
        import casa_inteligente as casa
        from ferramentas import _pc_responde
        operation, args = data.get('operation'), data.get('args', {})
        try:
            if not casa.configurada():
                return jsonify(ok=False, mensagem='A casa ainda não está configurada na Oracle.'), 503
            if operation == 'estado':
                result = casa.estado()
                for item in result.get('dispositivos', []): item.pop('hsv', None)
                return jsonify({**result, 'ok': True, 'mensagem': casa.descrever_estado(result)})
            if operation == 'luz':
                allowed = {'acao', 'cor', 'brilho', 'temperatura', 'alvo'}
                if not set(args) <= allowed or not isinstance(args.get('acao'), str):
                    return jsonify(ok=False, mensagem='Argumentos inválidos'), 400
                r = casa.controlar_luz(args['acao'], alvo=str(args.get('alvo') or ''),
                    cor=str(args.get('cor') or ''), brilho=args.get('brilho'), temperatura=args.get('temperatura'))
                return jsonify(_com_agenda_resolvida(r, 'controlar_luz', args))
            if operation == 'novidades':
                import novidades
                try:
                    return jsonify(novidades.configurar(args))
                except (novidades.NovidadesErro, ValueError, TypeError) as erro:
                    return jsonify(ok=False, mensagem=str(erro) or 'Pedido inválido')
            if operation == 'rotina':
                import rotina
                try:
                    return jsonify(rotina.atender(args))
                except (rotina.RotinaErro, ValueError, TypeError) as erro:
                    return jsonify(ok=False, mensagem=str(erro) or 'Pedido inválido')
            if operation == 'lore':
                import lore_genshin
                try:
                    return jsonify(lore_genshin.atender(args))
                except (lore_genshin.LoreErro, ValueError, TypeError) as erro:
                    return jsonify(ok=False, mensagem=str(erro) or 'Pedido inválido')
            if operation == 'novidade_retorno':
                import novidades
                return jsonify(novidades.retorno(str(args.get('id') or '')[:40], args.get('atendeu') is True))
            if operation == 'push_token':
                # O celular registra (e renova) o token de aviso na Oracle, para ela
                # avisar com o PC desligado.
                import aviso_casa
                aviso_casa.salvar_token(str(args.get('token') or ''))
                return jsonify(ok=True)
            if operation == 'agenda':
                import agenda_casa
                acao = args.get('acao')
                if acao == 'listar':
                    return jsonify(agenda_casa.listar())
                if acao == 'agendar':
                    return jsonify(agenda_casa.agendar(str(args.get('ferramenta') or ''),
                        args.get('args') if isinstance(args.get('args'), dict) else {}, str(args.get('quando') or '')))
                if acao == 'cancelar':
                    return jsonify(agenda_casa.cancelar(str(args.get('referencia') or ''), todos=args.get('todos') is True))
                if acao == 'remarcar':
                    return jsonify(agenda_casa.remarcar(str(args.get('referencia') or ''), str(args.get('quando') or '')))
                if acao == 'agora':
                    return jsonify(agenda_casa.executar_agora(str(args.get('referencia') or ''), executar_casa))
                if acao == 'resolver':
                    # A Emily do PC fez a ação na hora (rede local) e avisa a agenda.
                    removidos = agenda_casa.resolver_conflitos(str(args.get('ferramenta') or ''),
                        args.get('args') if isinstance(args.get('args'), dict) else {})
                    return jsonify(ok=True, removidos=removidos)
                return jsonify(ok=False, mensagem='Ação da agenda inválida'), 400
            if operation == 'tomada':
                allowed = {'acao', 'aparelho', 'aguardar_pc'}
                if not set(args) <= allowed or not isinstance(args.get('acao'), str):
                    return jsonify(ok=False, mensagem='Argumentos inválidos'), 400
                r = casa.controlar_tomada(args['acao'], str(args.get('aparelho') or ''),
                    pc_online=_pc_responde, aguardar_pc=args.get('aguardar_pc') is True)
                return jsonify(_com_agenda_resolvida(r, 'controlar_tomada', args))
            if operation == 'energia_pc':
                acao = args.get('acao')
                if acao not in {'estado', 'ligar', 'desligar', 'confirmar_desligar', 'cancelar'}:
                    return jsonify(ok=False, mensagem='Ação de energia inválida'), 400
                return jsonify(casa.energia_pc(acao, pc_online=_pc_responde,
                    aguardar_pc=args.get('aguardar_pc') is True,
                    confirmation_id=str(args.get('confirmation_id') or '')))
            return jsonify(ok=False, mensagem='Operação desconhecida'), 400
        except casa.CasaErro as exc:
            return jsonify(ok=False, mensagem=str(exc)), 502
        except Exception:
            return jsonify(ok=False, mensagem='A casa não respondeu agora. Tente de novo.'), 502

    @app.post('/memoria')
    def memoria():
        """Memória unificada e personalidade na Oracle: o celular consulta, o PC sincroniza."""
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get('args', {}), dict):
            return jsonify(ok=False, mensagem='Pedido inválido'), 400
        operation, args = data.get('operation'), data.get('args', {})
        import memoria_unificada as mu
        import modelo, preferencias
        try:
            if operation == 'persona':
                import hashlib
                from personalidade_emily import EMILY_PERSONALIDADE, aplicar_preferencias
                extra = args.get('extra')
                if isinstance(extra, dict):
                    preferencias.mesclar_sync({'personalidade_extra': extra})
                atual = preferencias.exportar_sync_explicito(('personalidade_extra',)).get(
                    'personalidade_extra') or {'valor': '', 'quando': 0}
                # O extra segue separado: cada app o encaixa do seu jeito. O nome já vai aplicado.
                persona = aplicar_preferencias(EMILY_PERSONALIDADE, preferencias.obter('nome') or '', '')
                digest = hashlib.sha256(persona.encode()).hexdigest()[:16]
                return jsonify(ok=True, hash=digest, extra=atual,
                               persona=None if args.get('hash') == digest else persona)
            if operation == 'contexto':
                consulta = str(args.get('consulta') or '')[:2000]
                return jsonify(ok=True, bloco=modelo._bloco_memoria_unificada(consulta))
            if operation == 'registrar':
                # O id vem do celular: repetir o envio depois de um timeout não duplica a troca.
                if mu.ponte_ativa():
                    mu.ponte().registrar_troca(mu.dono_id(), 'android',
                        str(args.get('usuario') or '')[:20000], str(args.get('resposta') or '')[:20000],
                        external_id=str(args.get('id') or '')[:80])
                try:
                    import rotina
                    rotina.registrar_conversa('android', str(args.get('usuario') or '')[:2000])
                except Exception as erro:  # noqa: BLE001 - rotina é melhoria
                    print(f'[ROTINA] celular não anotado: {erro}')
                return jsonify(ok=True)
            if operation == 'trocar':
                from memoria_unificada import sincronia
                componentes = mu.ponte().componentes_sincronia()
                if componentes is None:
                    return jsonify(ok=False, mensagem='Memória indisponível na Oracle'), 503
                resultado = sincronia.responder_troca(*componentes, mu.dono_id(), args)
                recebidas = args.get('prefs')
                if isinstance(recebidas, dict):
                    preferencias.mesclar_sync({k: v for k, v in recebidas.items() if k in PREFS_COMPARTILHADAS})
                resultado['prefs'] = preferencias.exportar_sync_explicito(PREFS_COMPARTILHADAS)
                return jsonify(resultado)
            return jsonify(ok=False, mensagem='Operação desconhecida'), 400
        except Exception as exc:  # noqa: BLE001
            print(f'[MEMORIA-ORACLE] {operation}: {type(exc).__name__}: {exc}', flush=True)
            return jsonify(ok=False, mensagem='A memória não respondeu agora.'), 502

    @app.route('/acervo/<path:caminho>', methods=['GET', 'POST', 'DELETE'])
    def acervo(caminho):
        """Chats, fatos e preferências dos desktops: a Oracle é o centro sempre ligado."""
        import sync_acervo
        prefs = sync_acervo.preparar_nuvem(Path(os.environ.get('EMILY_DATA_DIR', '.')))
        corpo = request.get_json(silent=True)
        try:
            if caminho == 'preferencias/sync':
                dados, status = sync_acervo.preferencias(
                    request.method, corpo, prefs.exportar, prefs.mesclar, request.content_length)
            else:
                dados, status = sync_acervo.atender(request.method, caminho, request.args, corpo)
        except Exception as exc:  # noqa: BLE001 - nunca vaza traceback ao cliente
            print(f'[ACERVO] {caminho}: {type(exc).__name__}: {exc}', flush=True)
            return jsonify(ok=False, erro='O acervo da nuvem falhou agora. Tente de novo.'), 502
        return jsonify(dados), status

    @app.post('/discord/rpc')
    def rpc():
        import discord_bot as bot
        from cloud_runtime_client import REMOTE_METHODS
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get('args', {}), dict):
            return jsonify(erro='Pedido inválido'), 400
        method, args = data.get('method'), data.get('args', {})
        if method == 'status':
            return jsonify(ok=True, result={'online': bot._client.is_ready(),
                'monitor': bot._escuta_discord_ativa.is_set(),
                'seguir_call': bot._seguir_call_ligado(),
                'call': int(bot._voice_client.channel.id) if bot._voice_client and bot._voice_client.is_connected() else 0})
        if method == 'seguir_call':
            if set(args) != {'ligado'} or not isinstance(args['ligado'], bool):
                return jsonify(erro='Estado inválido'), 400
            import preferencias
            ok = preferencias.definir(discord_seguir_call=args['ligado'])
            return jsonify(ok=True, result=bool(ok) and bot._seguir_call_ligado() == args['ligado'])
        if method == 'monitor':
            if set(args) != {'ligado'} or not isinstance(args['ligado'], bool):
                return jsonify(erro='Estado inválido'), 400
            import preferencias, discord_monitor
            preferencias.definir(discord_cloud_escuta=args['ligado'])
            return jsonify(ok=True, result=discord_monitor.aplicar() == args['ligado'])
        if method == 'voice_probe':
            # Diagnóstico privado: adota a call atual ou entra em um canal vazio.
            # Não envia texto nem áudio para pessoas durante o teste.
            async def probe():
                vc = bot._voice_client
                started = False
                if vc is None or not vc.is_connected():
                    channels = [c for g in bot._client.guilds for c in g.voice_channels
                        if not c.members and c.permissions_for(g.me).connect and c.permissions_for(g.me).speak]
                    if not channels:
                        return {'connected':False, 'reason':'nenhum_canal_vazio'}
                    if not await bot._conectar_voz(channels[0].id):
                        return {'connected':False, 'reason':'conexao_falhou'}
                    vc = bot._voice_client
                    started = True
                import escuta_call, patch_dave
                salvar_call(vc.channel.id)
                return {'connected':vc.is_connected(), 'listening':escuta_call.pretendo_ouvir(),
                    'dave_patch':patch_dave.aplicado(), 'channel':vc.channel.id, 'started':started}
            try:
                result = asyncio.run_coroutine_threadsafe(probe(),bot._loop).result(timeout=50)
                return jsonify(ok=True,result=result)
            except Exception:
                return jsonify(ok=False,erro='Diagnóstico de voz indisponível'),502
        if method == 'tool':
            from ferramentas import CATALOGO, executar_estruturado
            from cloud_runtime_client import ferramenta_local_na_nuvem
            from dataclasses import asdict
            name, arguments = args.get('nome'), args.get('argumentos', {})
            f = CATALOGO.get(name) if isinstance(name, str) else None
            if f is None or not ferramenta_local_na_nuvem(f) or not isinstance(arguments, dict):
                return jsonify(erro='Ferramenta não permitida'),400
            import discord_admin
            discord_admin.definir_sessao(nivel='dono', autor_id=int(bot._config.get('usuario_id',0)), origem='local')
            try:
                result = executar_estruturado(name, arguments, args.get('contexto') or {})
                return jsonify(ok=True, result=asdict(result))
            finally: discord_admin.limpar_sessao()
        if method not in REMOTE_METHODS: return jsonify(erro='Método não permitido'), 400
        if not bot._client.is_ready(): return jsonify(ok=False, erro='Bot reconectando'), 503
        try:
            return jsonify(ok=True, result=getattr(bot, method)(**args))
        except TypeError: return jsonify(erro='Argumentos inválidos'), 400
        except Exception: return jsonify(ok=False, erro='Operação do Discord indisponível'), 502

    return app

async def run_bot():
    import discord_bot as bot
    bot._config = bot._carregar_config()
    bot._loop = asyncio.get_running_loop()
    token = bot._config.get('token', '')
    if not token or token == 'COLE_SEU_TOKEN_AQUI': raise RuntimeError('Bot não configurado')
    import signal
    async def stop():
        global _stopping
        _stopping = True
        vc = bot._voice_client
        if vc and vc.channel: salvar_call(vc.channel.id)
        await bot._client.close()
    for sig in (signal.SIGTERM, signal.SIGINT):
        bot._loop.add_signal_handler(sig, lambda: asyncio.create_task(stop()))
    state_task = asyncio.create_task(acompanhar_call())
    try: await bot._client.start(token)
    finally: state_task.cancel()

def main(preflight=False):
    global STATE
    import dotenv
    config_path = os.environ['EMILY_CONFIG_FILE']
    dotenv.load_dotenv(config_path, override=True)
    os.environ['EMILY_CONFIG_FILE'] = config_path
    STATE = Path(os.environ['EMILY_DATA_DIR'])/'discord-call-state.json'
    import time
    time.tzset()
    os.environ['PYNPUT_BACKEND'] = 'dummy'
    import modelo, voz, discord_bot, escuta_call, resto_call, audio_preprocessing
    import discord.opus
    if not discord.opus.is_loaded(): discord.opus.load_opus('libopus.so.0')
    modelo.atualizar_memoria(__import__('memoria').carregar_memoria())
    import llm, preferencias
    prefs = preferencias.carregar()
    if prefs.get('provedor'):
        llm.definir_provedor_e_modelo(prefs['provedor'], prefs.get('modelo', ''))
    else:
        llm.definir_modelo_conversa(prefs.get('modelo', ''))
    llm.definir_raciocinio_conversa(prefs.get('raciocinio', ''))
    if preflight:
        print('Preflight da pesquisa, texto e voz aprovado.', flush=True)
        return
    from werkzeug.serving import make_server
    server = make_server('127.0.0.1', 15100, create_app(), threaded=True)
    try:
        import agenda_casa, casa_inteligente
        if casa_inteligente.configurada():
            import aviso_casa

            def avisar_natural(texto):
                # A frase base ("Pronto, liguei a luz.") vira fala dela antes de sair.
                return aviso_casa.avisar(modelo.aviso_natural(
                    texto, tipo="agendamento da casa (luz/tomada)") or texto)

            agenda_casa.iniciar(executar_casa, avisar_natural)
    except Exception as erro:  # a agenda nunca impede o Discord e a pesquisa de subirem
        print(f'[AGENDA-CASA] não iniciou: {erro}', flush=True)
    try:
        import novidades
        if os.getenv('EMILY_NOVIDADES', '1') != '0':
            novidades.iniciar()
    except Exception as erro:  # o vigia de novidades também nunca derruba o resto
        print(f'[NOVIDADES] não iniciou: {erro}', flush=True)
    try:
        import tv_eventos
        if os.getenv('EMILY_TV_EVENTOS', '1') != '0':
            tv_eventos.iniciar()
    except Exception as erro:  # a TV nunca derruba o resto
        print(f'[TV-EVENTOS] não iniciou: {erro}', flush=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    asyncio.run(run_bot())

if __name__ == '__main__':
    import sys
    sys.modules.setdefault('cloud_runtime_server', sys.modules[__name__])
    main('--preflight' in sys.argv)
