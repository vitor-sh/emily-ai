"""Ponte HTTPS privada: pareamento revogável, APKs locais e gateway PC por SSH."""
from __future__ import annotations
from contextlib import contextmanager
import argparse
import hashlib
import hmac
import base64
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import threading
import time
from urllib.parse import urlsplit
import re
import requests
from flask import Flask, Response, g, jsonify, request, send_file, stream_with_context

CONFIG_FILE = Path(os.getenv('EMILY_RELAY_CONFIG', str(Path.home()/'.config/emily-relay/config.json')))
MODELS = ['kr/claude-sonnet-5.5','kr/claude-opus-5.5','kr/claude-opus-5','kr/claude-haiku-4.5']
EVENTOS_LIMITE = 2*1024*1024      # rotação do log de eventos por aparelho
EVENTOS_REQ_MAX = 512*1024        # tamanho máximo de um lote
EVENTOS_LINHAS_MAX = 2000
PUBLIC_KIMI_MODEL = 'moonshotai/kimi-k3.1-pro'
PUBLIC_KIMI_LOCK = threading.Lock()
PUBLIC_KIMI_ROTAS = {'/public/kimi/v1/models', '/public/kimi/v1/chat/completions'}
PUBLIC_KIMI_RACIOCINIO = {'low', 'high', 'max'}
PUBLIC_KIMI_CAMPOS = {'model', 'messages', 'stream', 'max_tokens', 'reasoning_effort', 'tools', 'tool_choice', 'response_format', 'stop', 'seed', 'user', 'metadata'}
PUBLIC_KIMI_MAX_CORPO = 8 * 1024 * 1024


def load_config():
    return json.loads(CONFIG_FILE.read_text())

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

@contextmanager
def database(cfg):
    folder = Path(cfg['data_dir'])
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(folder/'devices.sqlite', timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript('''CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY,label TEXT,token_hash TEXT UNIQUE,created REAL,revoked INTEGER DEFAULT 0);
      CREATE TABLE IF NOT EXISTS pairing(code_hash TEXT PRIMARY KEY,expires REAL,used INTEGER DEFAULT 0);
      CREATE TABLE IF NOT EXISTS attempts(ip TEXT,at REAL);
      CREATE TABLE IF NOT EXISTS tv_pair(id TEXT PRIMARY KEY,code TEXT,label TEXT,expires REAL,token TEXT,device_id TEXT);
      CREATE TABLE IF NOT EXISTS tv_cmd(id INTEGER PRIMARY KEY AUTOINCREMENT,device_id TEXT,tipo TEXT,dados TEXT,criado REAL,entregue REAL,concluido REAL,resultado TEXT);
      CREATE TABLE IF NOT EXISTS tv_estado(device_id TEXT PRIMARY KEY,estado TEXT,atualizado REAL,visto REAL);
      CREATE TABLE IF NOT EXISTS tv_evento(id INTEGER PRIMARY KEY AUTOINCREMENT,device_id TEXT,tipo TEXT,dados TEXT,criado REAL);
      CREATE TABLE IF NOT EXISTS public_kimi_uso(ip TEXT,dia TEXT,total INTEGER,minuto TEXT,PRIMARY KEY(ip,dia));''')
    try:
        with db: yield db
    finally: db.close()

def make_pair(cfg):
    code = ''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(8))
    with database(cfg) as db:
        db.execute('DELETE FROM pairing WHERE expires < ?', (time.time(),))
        db.execute('INSERT INTO pairing VALUES(?,?,0)', (digest(code),time.time()+600))
    return code

def create_app(cfg=None):
    cfg = cfg or load_config()
    app = Flask(__name__)
    app.config['MAX_CONTENT_LENGTH'] = 24*1024*1024
    with database(cfg): pass

    def public_viewer():
        return request.method == 'GET' and re.fullmatch(r'/cloud/content/[^/]+',request.path) and bool(re.fullmatch('[0-9a-f]{64}',request.args.get('sig',''))) and request.args.get('exp','').isdigit() and not request.headers.get('Authorization')

    @app.before_request
    def authenticate():
        if request.path.startswith('/admin/'):
            expected = cfg.get('upload_key', '')
            supplied = request.headers.get('Authorization', '')
            if expected and secrets.compare_digest(supplied, 'Bearer '+expected): return
            return jsonify(erro='Publicação não autorizada'),401
        if request.path == '/pair/claim' and request.method == 'POST': return
        # Esta ponte só aceita o modelo abaixo e nunca devolve sua credencial.
        if request.path in PUBLIC_KIMI_ROTAS:
            if request.method not in {'GET', 'POST'}:
                return jsonify(ok=False, error={'message': 'Método não aceito.'}), 405
            return
        # Desktops (Fedora e Windows) usam o token do dono para o acervo e os modelos.
        if (request.path.startswith(('/acervo/','/v1/','/windows/')) or request.path=='/programacao/nuvem') and cfg.get('pc_token') and \
                secrets.compare_digest(request.headers.get('Authorization',''), 'Bearer '+cfg['pc_token']):
            g.device_id = 'desktop'; return
        # Pareamento da TV: o código aparece na tela dela e o PC aprova.
        if request.path in ('/tv/pair/start','/tv/pair/status'): return
        # Links de visualização existentes: a assinatura é validada pelo PC,
        # sem acrescentar a credencial do proprietário a pedidos públicos.
        if public_viewer(): return
        auth = request.headers.get('Authorization','')
        if not auth.startswith('Bearer ') or len(auth) > 512:
            return jsonify(ok=False, erro='Dispositivo não autorizado. Conecte novamente.'),401
        with database(cfg) as db:
            row = db.execute('SELECT id FROM devices WHERE token_hash=? AND revoked=0', (digest(auth[7:]),)).fetchone()
        if row is None: return jsonify(ok=False, erro='Dispositivo não autorizado. Conecte novamente.'),401
        g.device_id = row['id']

    @app.after_request
    def private_cache(response):
        response.headers['Cache-Control'] = 'no-store'
        return response

    def public_kimi_limite(ip):
        agora = time.time()
        with PUBLIC_KIMI_LOCK:
            dia = time.strftime('%Y-%m-%d', time.gmtime(agora))
            with database(cfg) as db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('DELETE FROM public_kimi_uso WHERE dia<>?', (dia,))
                total = db.execute('SELECT COALESCE(SUM(total),0) FROM public_kimi_uso WHERE dia=?', (dia,)).fetchone()[0]
                if total >= int(cfg.get('public_kimi_global_daily', 500)):
                    return 'O acesso gratuito atingiu o limite diário compartilhado. Tente amanhã ou configure outro provedor.'
                row = db.execute('SELECT total,minuto FROM public_kimi_uso WHERE ip=? AND dia=?', (ip, dia)).fetchone()
                total_ip = int(row['total']) if row else 0
                minuto = json.loads(row['minuto']) if row else []
                minuto = [v for v in minuto if isinstance(v, (int, float)) and agora-v < 60][-100:]
                if len(minuto) >= int(cfg.get('public_kimi_rpm', 10)):
                    return 'Muitas solicitações seguidas. Aguarde um minuto antes de tentar novamente.'
                if total_ip >= int(cfg.get('public_kimi_daily', 100)):
                    return 'O limite diário deste acesso foi atingido. Configure outro provedor ou tente amanhã.'
                minuto.append(agora)
                db.execute('INSERT INTO public_kimi_uso(ip,dia,total,minuto) VALUES(?,?,?,?) ON CONFLICT(ip,dia) DO UPDATE SET total=excluded.total,minuto=excluded.minuto', (ip, dia, total_ip+1, json.dumps(minuto)))
        return None

    @app.get('/public/kimi/v1/models')
    def public_kimi_models():
        if not cfg.get('public_kimi_key'):
            return jsonify(ok=False, error={'message': 'O acesso gratuito ainda não está disponível. Escolha outro provedor.', 'type': 'configuration_error'}), 503
        return jsonify(object='list', data=[{
            'id': PUBLIC_KIMI_MODEL, 'object': 'model', 'created': 0,
            'owned_by': 'moonshotai', 'context_window': 1048576,
            'max_output_tokens': 16384, 'reasoning_efforts': ['low', 'high', 'max'],
        }])

    @app.post('/public/kimi/v1/chat/completions')
    def public_kimi_chat():
        if not cfg.get('public_kimi_key'):
            return jsonify(ok=False, error={'message': 'O acesso gratuito ainda não está disponível. Escolha outro provedor.', 'type': 'configuration_error'}), 503
        if request.content_length is None or request.content_length > PUBLIC_KIMI_MAX_CORPO:
            return jsonify(error={'message': 'Pedido grande demais para esta ponte.', 'type': 'invalid_request_error'}), 413
        body = request.get_json(silent=True)
        if isinstance(body, dict) and 'temperature' in body:
            body.pop('temperature')  # Kimi K3.1 Pro não aceita esse parâmetro.
        if not isinstance(body, dict) or not isinstance(body.get('messages'), list) or not body['messages'] or len(body['messages']) > 400:
            return jsonify(error={'message': 'Envie uma lista válida de mensagens.', 'type': 'invalid_request_error'}), 400
        if any(k not in PUBLIC_KIMI_CAMPOS for k in body):
            return jsonify(error={'message': 'Um parâmetro não é aceito por esta ponte.', 'type': 'invalid_request_error'}), 400
        if body.get('model', PUBLIC_KIMI_MODEL) != PUBLIC_KIMI_MODEL:
            return jsonify(error={'message': 'Esta ponte oferece somente o Kimi K3.1 Pro.', 'type': 'invalid_request_error'}), 400
        if body.get('reasoning_effort', 'low') not in PUBLIC_KIMI_RACIOCINIO:
            return jsonify(error={'message': 'Nível de raciocínio não aceito.', 'type': 'invalid_request_error'}), 400
        if body.get('tools') is not None and (not isinstance(body['tools'], list) or len(body['tools']) > 128):
            return jsonify(error={'message': 'Catálogo de ferramentas inválido.', 'type': 'invalid_request_error'}), 400
        # Bloqueia buscas arbitrárias pelo servidor: imagens remotas precisam
        # ser data URLs. O provedor não recebe cabeçalhos do dispositivo.
        serializado = json.dumps(body, ensure_ascii=False)
        if 'image_url' in serializado and not re.search(r'"url"\s*:\s*"data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+"', serializado):
            return jsonify(error={'message': 'Use imagens incorporadas, sem URLs remotas.', 'type': 'invalid_request_error'}), 400
        limite = public_kimi_limite(request.remote_addr or 'desconhecido')
        if limite:
            return jsonify(error={'message': limite, 'type': 'rate_limit_error'}), 429
        corpo = {k: v for k, v in body.items() if k in PUBLIC_KIMI_CAMPOS}
        corpo.update(model=PUBLIC_KIMI_MODEL,
                     max_tokens=min(max(int(corpo.get('max_tokens', 4096)), 1), 16384),
                     stream=corpo.get('stream', False) is True,
                     reasoning_effort=corpo.get('reasoning_effort', 'low'))
        # O modelo não aceita temperatura; o esforço é traduzido pela Emily.
        corpo.pop('temperature', None)
        try:
            upstream = requests.post(cfg.get('public_kimi_url', 'https://integrate.api.nvidia.com/v1').rstrip('/') + '/chat/completions',
                headers={'Authorization': 'Bearer ' + cfg['public_kimi_key'], 'Content-Type': 'application/json', 'Accept': 'text/event-stream' if corpo['stream'] else 'application/json'},
                json=corpo, stream=True, timeout=(5, 300), allow_redirects=False)
        except requests.RequestException:
            return jsonify(error={'message': 'O modelo gratuito está temporariamente indisponível.', 'type': 'service_unavailable'}), 503
        def partes():
            try:
                if upstream.headers.get('Content-Type', '').lower().startswith('text/event-stream'):
                    for linha in upstream.iter_lines(chunk_size=1):
                        yield linha + b'\n'
                else:
                    yield from upstream.iter_content(16384)
            finally:
                upstream.close()
        headers = {'Content-Type': upstream.headers.get('Content-Type', 'application/json'),
                   'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'}
        return Response(stream_with_context(partes()), status=upstream.status_code, headers=headers)

    @app.get('/tela/rtc/config')
    def turn_credentials():
        turn = cfg.get('turn', {})
        if not turn.get('secret'):
            return jsonify(ok=True, ice_servers=[])
        username = f"{int(time.time())+3600}:{secrets.token_hex(8)}"
        credential = base64.b64encode(hmac.new(turn['secret'].encode(),username.encode(),hashlib.sha1).digest()).decode()
        host = turn['host']
        return jsonify(ok=True, ice_servers=[{'urls':[f'stun:{host}:3478']},
            {'urls':[f'turn:{host}:3478?transport=udp',f'turn:{host}:3478?transport=tcp'],
             'username':username,'credential':credential}])

    @app.post('/pair/claim')
    def claim():
        if request.content_length and request.content_length > 2048: return jsonify(erro='Pedido grande demais'),413
        data = request.get_json(silent=True) or {}
        if not isinstance(data,dict): return jsonify(erro='Pedido inválido'),400
        code = str(data.get('code','')).upper().replace('-','').replace(' ','')
        label = str(data.get('label','Celular'))[:80]
        token = secrets.token_urlsafe(32)
        device_id = secrets.token_hex(8)
        with database(cfg) as db:
            db.execute('BEGIN IMMEDIATE')
            now = time.time()
            ip = request.remote_addr or 'unknown'  # Caddy é a única origem do socket.
            db.execute('DELETE FROM attempts WHERE at < ?', (now-60,))
            if db.execute('SELECT COUNT(*) FROM attempts WHERE ip=?',(ip,)).fetchone()[0] >= 10:
                return jsonify(erro='Aguarde um minuto antes de tentar novamente.'),429
            db.execute('INSERT INTO attempts VALUES(?,?)',(ip,now))
            row = db.execute('SELECT * FROM pairing WHERE code_hash=? AND used=0 AND expires>?',(digest(code),now)).fetchone()
            if row is None: return jsonify(erro='Código inválido, expirado ou já utilizado.'),400
            db.execute('UPDATE pairing SET used=1 WHERE code_hash=?',(digest(code),))
            db.execute('INSERT INTO devices VALUES(?,?,?,?,0)',(device_id,label,digest(token),now))
        return jsonify(ok=True,device_id=device_id,token=token,base=cfg['public_base'],inference_base=cfg['public_base']+'/v1')

    @app.post('/admin/uploads/<sha>/<int:part>')
    def upload_part(sha,part):
        if not re.fullmatch('[0-9a-f]{64}',sha) or not 0 <= part < 64:
            return jsonify(erro='Upload inválido'),400
        if request.content_length is None or not 0 < request.content_length <= 8*1024*1024:
            return jsonify(erro='Parte grande demais ou vazia'),413
        folder=Path(cfg['data_dir'])/'incoming'/sha
        folder.mkdir(parents=True,exist_ok=True,mode=0o700)
        temporary=folder/('.part-'+secrets.token_hex(8))
        try:
            with temporary.open('wb') as output:
                output.write(request.get_data())
            temporary.chmod(0o600)
            os.replace(temporary,folder/str(part))
        finally: temporary.unlink(missing_ok=True)
        return jsonify(ok=True)

    @app.get('/connection/status')
    def connection():
        try:
            result=requests.get(cfg['pc_url'].rstrip('/')+'/pc/status',headers={'Authorization':'Bearer '+cfg['pc_token']},timeout=(2,3))
            online=result.ok
            result.close()
        except requests.RequestException: online=False
        return jsonify(ok=True,cloud_online=True,pc_online=online)

    @app.get('/gateway/endpoint')
    def endpoint():
        return jsonify(ok=True,url=cfg['public_base'],atualizado_em=cfg.get('created_at',0),tipo='oracle')

    @app.post('/android/eventos')
    def android_events():
        """Recebe um lote do AppEventLog do celular (só rótulos e estados, sem texto).

        Idempotente pelo lote_id: o app reenvia o mesmo lote se a resposta se perder,
        e um lote já aceito não é gravado de novo. Cada aparelho tem sua pasta, com
        rotação em EVENTOS_LIMITE (fica o atual e um .1).
        """
        if request.content_length is None or request.content_length > EVENTOS_REQ_MAX:
            return jsonify(ok=False,erro='Lote grande demais'),413
        data = request.get_json(silent=True)
        if not isinstance(data,dict): return jsonify(ok=False,erro='Lote inválido'),400
        lote = str(data.get('lote_id',''))
        linhas = data.get('linhas')
        if not re.fullmatch('[A-Za-z0-9_-]{8,64}',lote) or not isinstance(linhas,list) or len(linhas) > EVENTOS_LINHAS_MAX:
            return jsonify(ok=False,erro='Lote inválido'),400
        validas = []
        for item in linhas:
            if not isinstance(item,str) or len(item) > 2048: continue
            try: row = json.loads(item)
            except ValueError: continue
            if not isinstance(row,dict) or 'tipo' not in row: continue
            validas.append(row)
        dev = getattr(g,'device_id','')
        if not re.fullmatch('[0-9a-f]{1,32}',dev): return jsonify(ok=False,erro='Dispositivo não autorizado.'),401
        folder = Path(cfg['data_dir'])/'diagnostics'/dev
        folder.mkdir(parents=True,exist_ok=True,mode=0o700)
        vistos_file = folder/'lotes.txt'
        vistos = vistos_file.read_text().split() if vistos_file.exists() else []
        if lote in vistos: return jsonify(ok=True,aceitas=0,repetido=True)
        file = folder/'eventos.jsonl'
        if file.exists() and file.stat().st_size > EVENTOS_LIMITE:
            file.replace(folder/'eventos.1.jsonl')
        recebido = round(time.time(),3)
        with open(file,'a',encoding='utf-8') as out:
            for row in validas:
                row['recebido'] = recebido
                out.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
        vistos_file.write_text('\n'.join((vistos+[lote])[-200:])+'\n')
        return jsonify(ok=True,aceitas=len(validas),descartadas=len(linhas)-len(validas))

    @app.get('/android/update')
    def update():
        try:
            meta=json.loads((Path(cfg['data_dir'])/'updates/latest.json').read_text())
            path=Path(cfg['data_dir'])/'updates'/f"emily-{int(meta['version_code'])}.apk"
            if not path.is_file() or path.stat().st_size != int(meta['size']): raise ValueError()
            return jsonify(ok=True,**meta)
        except (OSError,ValueError,KeyError,TypeError): return jsonify(ok=False,erro='Nenhuma atualização publicada.'),404

    @app.get('/android/update/apk')
    def apk():
        try:
            version=request.args.get('version')
            if version is None: version=json.loads((Path(cfg['data_dir'])/'updates/latest.json').read_text())['version_code']
            version=int(version)
            if version <= 0: raise ValueError()
            path=Path(cfg['data_dir'])/'updates'/f'emily-{version}.apk'
            if not path.is_file() or path.is_symlink(): raise ValueError()
            return send_file(path,mimetype='application/vnd.android.package-archive',conditional=True,download_name='emily-update.apk')
        except (OSError,ValueError,KeyError,TypeError): return jsonify(ok=False,erro='Versão não disponível.'),404

    # Atualizações do Windows guardadas na própria Oracle: o PC no Windows se
    # atualiza mesmo com o Fedora desligado (antes isso caía no proxy pro PC).
    def windows_desktop_only():
        if getattr(g,'device_id',None)!='desktop':
            return jsonify(ok=False,erro='Rota exclusiva do PC.'),403

    def windows_manifest(folder,name):
        meta=json.loads((folder/'latest.json').read_text(encoding='utf-8'))
        path=folder/name(meta)
        if not path.is_file() or path.is_symlink() or path.stat().st_size!=int(meta['size']):
            raise ValueError('arquivo publicado ausente ou incompleto')
        return meta,path

    def windows_installer_name(meta):
        version=str(meta['version'])
        if not re.fullmatch(r'\d+(\.\d+){1,3}',version): raise ValueError('versão inválida')
        return f'Emily-Setup-{version}.exe'

    def windows_code_name(meta):
        return f"Emily-Code-{int(meta['version'])}.zip"

    def windows_no_store(response):
        response.headers['Cache-Control']='no-store'
        return response

    @app.get('/windows/update')
    def windows_update():
        negado=windows_desktop_only()
        if negado: return negado
        try:
            meta,_=windows_manifest(Path(cfg['data_dir'])/'windows-updates',windows_installer_name)
            return windows_no_store(jsonify(ok=True,version=meta['version'],size=meta['size'],sha256=meta['sha256']))
        except (OSError,ValueError,KeyError,TypeError):
            return windows_no_store(jsonify(ok=False,erro='nenhuma atualização Windows publicada'))

    @app.get('/windows/update/installer')
    def windows_update_installer():
        negado=windows_desktop_only()
        if negado: return negado
        try:
            _,path=windows_manifest(Path(cfg['data_dir'])/'windows-updates',windows_installer_name)
            return windows_no_store(send_file(path,as_attachment=True,download_name=path.name,conditional=True))
        except (OSError,ValueError,KeyError,TypeError):
            return jsonify(ok=False,erro='instalador indisponível'),404

    @app.get('/windows/code-update')
    def windows_code_update():
        negado=windows_desktop_only()
        if negado: return negado
        try:
            meta,_=windows_manifest(Path(cfg['data_dir'])/'windows-code-updates',windows_code_name)
            return windows_no_store(jsonify(ok=True,**meta))
        except (OSError,ValueError,KeyError,TypeError):
            return windows_no_store(jsonify(ok=False,erro='nenhuma atualização de código Windows publicada'))

    @app.get('/windows/code-update/archive')
    def windows_code_update_archive():
        negado=windows_desktop_only()
        if negado: return negado
        try:
            _,path=windows_manifest(Path(cfg['data_dir'])/'windows-code-updates',windows_code_name)
            return windows_no_store(send_file(path,as_attachment=True,download_name=path.name))
        except (OSError,ValueError,KeyError,TypeError):
            return jsonify(ok=False,erro='atualização de código indisponível'),404

    def runtime_proxy(route):
        if not cfg.get('runtime_url'):
            return jsonify(erro='Serviço da nuvem não configurado'),503
        try:
            upstream=requests.post(cfg['runtime_url'].rstrip('/')+'/'+route,
                headers={'Authorization':'Bearer '+cfg['upload_key'], 'Content-Type':'application/json'},
                data=request.get_data(), timeout=(3,600 if route=='context' else 90), allow_redirects=False)
            try:
                return Response(upstream.content,status=upstream.status_code,
                    content_type=upstream.headers.get('Content-Type','application/json'))
            finally: upstream.close()
        except requests.RequestException:
            return jsonify(erro='Serviço da nuvem reconectando. Tente novamente.'),503

    def pc_online():
        try:
            with requests.get(cfg['pc_url'].rstrip('/')+'/pc/status',
                    headers={'Authorization':'Bearer '+cfg['pc_token']},
                    timeout=(1,2), allow_redirects=False) as health:
                return health.status_code == 200
        except requests.RequestException: return False

    def programming_target(body):
        """Ferramentas de código: sessão criada na Oracle fica nela; sem PC, tudo vai pra Oracle."""
        if not isinstance(body, dict) or body.get('action') != 'programacao' or not cfg.get('runtime_url'): return 'pc'
        args = body.get('args') if isinstance(body.get('args'), dict) else {}
        inner = args.get('argumentos') if isinstance(args.get('argumentos'), dict) else {}
        sid = inner.get('sessao')
        store = Path(cfg.get('programming_store', str(Path.home()/'.local/share/emily/programacao')))
        if isinstance(sid, str) and re.fullmatch('[a-f0-9]{32}', sid) and (store/sid/'session.json').is_file():
            return 'oracle'
        return 'pc' if pc_online() else 'oracle'

    def programming_in_cloud():
        body = request.get_json(silent=True) or {}
        args = body.get('args') if isinstance(body.get('args'), dict) else {}
        try:
            upstream = requests.post(cfg['runtime_url'].rstrip('/')+'/programacao',
                headers={'Authorization':'Bearer '+cfg['upload_key']},
                json={'operacao': args.get('operacao'), 'argumentos': args.get('argumentos', {})},
                timeout=(3,240), allow_redirects=False)
            try: return Response(upstream.content, status=upstream.status_code,
                                 content_type=upstream.headers.get('Content-Type','application/json'))
            finally: upstream.close()
        except requests.RequestException:
            return jsonify(ok=False, mensagem='Serviço de código na nuvem reconectando. Tente novamente.'), 503

    @app.get('/llm/usage')
    @app.post('/admin/llm/usage')
    def model_usage():
        return runtime_proxy('usage')

    @app.post('/llm/context')
    @app.post('/admin/llm/context')
    def model_context():
        if request.content_length and request.content_length>12*1024*1024:
            return jsonify(ok=False,error='Contexto grande demais; original preservado.'),413
        return runtime_proxy('context')

    @app.post('/llm/busca')
    def cloud_search():
        if request.content_length and request.content_length > 4096:
            return jsonify(erro='Consulta grande demais'),413
        return runtime_proxy('search')

    @app.post('/casa')
    def smart_home():
        # Lâmpada e energia do PC pela nuvem da Tuya: não depende do PC ligado.
        if request.content_length and request.content_length > 4096:
            return jsonify(ok=False,mensagem='Pedido grande demais'),413
        return runtime_proxy('casa')

    @app.post('/admin/casa')
    def smart_home_admin():
        # Emily do PC (chave de administração): agenda da casa, que vive na Oracle.
        if request.content_length and request.content_length > 4096:
            return jsonify(ok=False,mensagem='Pedido grande demais'),413
        return runtime_proxy('casa')

    def memory_proxy(allowed,limit):
        if request.content_length and request.content_length > limit:
            return jsonify(ok=False,mensagem='Pedido grande demais'),413
        body=request.get_json(silent=True)
        if not isinstance(body,dict) or body.get('operation') not in allowed:
            return jsonify(ok=False,mensagem='Operação não permitida'),400
        return runtime_proxy('memoria')

    @app.post('/memoria')
    def memory_device():
        # Celular: personalidade, contexto e registro. A troca de journals é só do PC.
        return memory_proxy({'persona','contexto','registrar'},64*1024)

    @app.post('/admin/memoria')
    def memory_admin():
        # Emily do PC (chave de administração): sincroniza journal, fatos e personalidade.
        return memory_proxy({'persona','contexto','registrar','trocar'},8*1024*1024)

    @app.post('/admin/discord/rpc')
    def discord_rpc():
        if request.content_length and request.content_length > 256*1024:
            return jsonify(erro='Pedido grande demais'),413
        return runtime_proxy('discord/rpc')

    # ---- Emily TV: pareamento pela tela, fila de comandos, estado e eventos ----
    TV_TIPOS = {'falar','aviso','abrir','tecla','midia','app','ui_clicar','ui_ler','ui_roteiro','ultimos','mostrar','sonho','config','ping','ouvir','chamado','chamado_fim'}

    def tv_json(limit):
        if request.content_length and request.content_length > limit: return None
        data = request.get_json(silent=True)
        return data if isinstance(data,dict) else None

    def tv_device():
        dev = getattr(g,'device_id','')
        with database(cfg) as db:
            row = db.execute("SELECT id FROM devices WHERE id=? AND revoked=0 AND label LIKE 'tv:%'",(dev,)).fetchone()
        return row['id'] if row else None

    def tv_enfileirar(db,device_id,tipo,dados):
        db.execute('DELETE FROM tv_cmd WHERE criado < ?',(time.time()-86400,))
        cur = db.execute('INSERT INTO tv_cmd(device_id,tipo,dados,criado) VALUES(?,?,?,?)',
            (device_id,tipo,json.dumps(dados,ensure_ascii=False)[:16384],time.time()))
        return cur.lastrowid

    def tv_alvo(db,device_id):
        if device_id:
            row = db.execute("SELECT id FROM devices WHERE id=? AND revoked=0 AND label LIKE 'tv:%'",(device_id,)).fetchone()
        else:
            row = db.execute("SELECT d.id FROM devices d LEFT JOIN tv_estado e ON e.device_id=d.id WHERE d.revoked=0 AND d.label LIKE 'tv:%' ORDER BY COALESCE(e.visto,0) DESC, d.created DESC LIMIT 1").fetchone()
        return row['id'] if row else None

    @app.post('/tv/pair/start')
    def tv_pair_start():
        data = tv_json(2048)
        if data is None: return jsonify(ok=False,erro='Pedido inválido'),400
        label = re.sub(r'[^\w .-]','',str(data.get('label','TV')))[:60] or 'TV'
        now = time.time(); ip = request.remote_addr or 'unknown'
        with database(cfg) as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM attempts WHERE at < ?',(now-60,))
            if db.execute('SELECT COUNT(*) FROM attempts WHERE ip=?',(ip,)).fetchone()[0] >= 10:
                return jsonify(ok=False,erro='Aguarde um minuto antes de tentar novamente.'),429
            db.execute('INSERT INTO attempts VALUES(?,?)',(ip,now))
            db.execute('DELETE FROM tv_pair WHERE expires < ?',(now-60,))
            pid = secrets.token_hex(16)
            code = ''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(6))
            db.execute('INSERT INTO tv_pair VALUES(?,?,?,?,NULL,NULL)',(pid,code,label,now+600))
        return jsonify(ok=True,id=pid,code=code,expires_in=600)

    @app.get('/tv/pair/status')
    def tv_pair_status():
        pid = request.args.get('id','')
        if not re.fullmatch('[0-9a-f]{32}',pid): return jsonify(ok=False,erro='Pedido inválido'),400
        with database(cfg) as db:
            row = db.execute('SELECT * FROM tv_pair WHERE id=?',(pid,)).fetchone()
            if row is None or (row['expires'] < time.time() and not row['token']):
                return jsonify(ok=False,estado='expirado'),404
            if not row['token']: return jsonify(ok=True,estado='aguardando')
            # O token sai uma vez só; depois o registro some.
            db.execute('DELETE FROM tv_pair WHERE id=?',(pid,))
        return jsonify(ok=True,estado='aprovado',token=row['token'],device_id=row['device_id'],base=cfg['public_base'])

    @app.post('/admin/tv/pair/approve')
    def tv_pair_approve():
        data = tv_json(2048) or {}
        code = str(data.get('code','')).upper().replace('-','').replace(' ','')
        with database(cfg) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM tv_pair WHERE code=? AND token IS NULL AND expires>?',(code,time.time())).fetchone()
            if row is None: return jsonify(ok=False,erro='Código inválido ou expirado.'),400
            token = secrets.token_urlsafe(32); device_id = secrets.token_hex(8)
            db.execute('INSERT INTO devices VALUES(?,?,?,?,0)',(device_id,'tv:'+row['label'],digest(token),time.time()))
            db.execute('UPDATE tv_pair SET token=?,device_id=?,expires=? WHERE id=?',(token,device_id,time.time()+300,row['id']))
        return jsonify(ok=True,device_id=device_id,label=row['label'])

    @app.get('/tv/poll')
    def tv_poll():
        dev = tv_device()
        if not dev: return jsonify(ok=False,erro='Só a TV usa esta rota.'),403
        try: wait = max(0,min(25,int(request.args.get('wait','20'))))
        except ValueError: wait = 20
        fim = time.time()+wait
        while True:
            with database(cfg) as db:
                db.execute('INSERT INTO tv_estado(device_id,estado,atualizado,visto) VALUES(?,?,0,?) ON CONFLICT(device_id) DO UPDATE SET visto=excluded.visto',(dev,'{}',time.time()))
                rows = db.execute('SELECT id,tipo,dados,criado FROM tv_cmd WHERE device_id=? AND entregue IS NULL AND criado>? ORDER BY id LIMIT 20',(dev,time.time()-600)).fetchall()
                if rows:
                    db.executemany('UPDATE tv_cmd SET entregue=? WHERE id=?',[(time.time(),r['id']) for r in rows])
            if rows or time.time() >= fim:
                return jsonify(ok=True,comandos=[dict(id=r['id'],tipo=r['tipo'],dados=json.loads(r['dados'] or '{}'),criado=r['criado']) for r in rows])
            time.sleep(1)

    @app.post('/tv/resultado')
    def tv_result():
        dev = tv_device(); data = tv_json(64*1024)
        if not dev or data is None: return jsonify(ok=False,erro='Pedido inválido'),400
        try: cid = int(data.get('id'))
        except (TypeError,ValueError): return jsonify(ok=False,erro='Pedido inválido'),400
        with database(cfg) as db:
            db.execute('UPDATE tv_cmd SET concluido=?,resultado=? WHERE id=? AND device_id=?',
                (time.time(),json.dumps({'ok':bool(data.get('ok')),'resultado':data.get('resultado')},ensure_ascii=False)[:60000],cid,dev))
        return jsonify(ok=True)

    @app.post('/tv/estado')
    def tv_state():
        dev = tv_device(); data = tv_json(32*1024)
        if not dev or data is None: return jsonify(ok=False,erro='Pedido inválido'),400
        now = time.time()
        with database(cfg) as db:
            db.execute('INSERT INTO tv_estado VALUES(?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET estado=excluded.estado,atualizado=excluded.atualizado,visto=excluded.visto',
                (dev,json.dumps(data,ensure_ascii=False),now,now))
        return jsonify(ok=True)

    @app.post('/tv/evento')
    def tv_event():
        dev = tv_device(); data = tv_json(16*1024)
        if not dev or data is None or not str(data.get('tipo','')).strip(): return jsonify(ok=False,erro='Pedido inválido'),400
        with database(cfg) as db:
            db.execute('DELETE FROM tv_evento WHERE criado < ?',(time.time()-7*86400,))
            db.execute('INSERT INTO tv_evento(device_id,tipo,dados,criado) VALUES(?,?,?,?)',
                (dev,str(data['tipo'])[:40],json.dumps(data.get('dados',{}),ensure_ascii=False)[:12000],time.time()))
        return jsonify(ok=True)

    # Voz da Emily na TV: a Oracle sobe o MP3 da resposta e a TV baixa com o token dela.
    # Os arquivos vivem 1 hora; ninguém mais lista nem lê esta pasta.
    def tv_audio_dir():
        pasta = Path(cfg['data_dir'])/'tv_audio'
        pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
        return pasta

    @app.post('/admin/tv/audio')
    def tv_audio_up():
        bruto = request.get_data(cache=False)
        if not bruto or len(bruto) > 4*1024*1024: return jsonify(ok=False,erro='Áudio inválido'),400
        pasta = tv_audio_dir(); agora = time.time()
        for velho in pasta.glob('*.mp3'):
            try:
                if velho.stat().st_mtime < agora-3600: velho.unlink()
            except OSError: pass
        aid = secrets.token_hex(16)
        (pasta/(aid+'.mp3')).write_bytes(bruto)
        return jsonify(ok=True,id=aid)

    @app.get('/tv/audio/<aid>')
    def tv_audio_get(aid):
        if not tv_device(): return jsonify(ok=False,erro='Só a TV usa esta rota.'),403
        if not re.fullmatch('[0-9a-f]{32}',aid): return jsonify(ok=False,erro='Áudio inválido'),404
        arq = tv_audio_dir()/(aid+'.mp3')
        if not arq.is_file(): return jsonify(ok=False,erro='Áudio expirou'),404
        return send_file(arq,mimetype='audio/mpeg')

    def tv_comando_criar():
        data = tv_json(32*1024)
        if data is None or data.get('tipo') not in TV_TIPOS: return jsonify(ok=False,erro='Comando inválido'),400
        dados = data.get('dados') if isinstance(data.get('dados'),dict) else {}
        with database(cfg) as db:
            alvo = tv_alvo(db,str(data.get('device_id','')))
            if not alvo: return jsonify(ok=False,erro='Nenhuma TV pareada.'),404
            cid = tv_enfileirar(db,alvo,data['tipo'],dados)
        return jsonify(ok=True,id=cid,device_id=alvo)

    def tv_comando_ler(cid):
        with database(cfg) as db:
            row = db.execute('SELECT * FROM tv_cmd WHERE id=?',(cid,)).fetchone()
        if row is None: return jsonify(ok=False,erro='Comando não encontrado'),404
        res = json.loads(row['resultado']) if row['resultado'] else None
        estado = 'concluido' if row['concluido'] else 'entregue' if row['entregue'] else 'na_fila'
        return jsonify(ok=True,id=cid,estado=estado,resultado=res)

    def tv_estados():
        now = time.time()
        with database(cfg) as db:
            rows = db.execute("SELECT d.id,d.label,e.estado,e.atualizado,e.visto FROM devices d LEFT JOIN tv_estado e ON e.device_id=d.id WHERE d.revoked=0 AND d.label LIKE 'tv:%' ORDER BY COALESCE(e.visto,0) DESC").fetchall()
        return jsonify(ok=True,tvs=[dict(device_id=r['id'],nome=r['label'][3:],online=bool(r['visto'] and now-r['visto']<60),
            visto=r['visto'],atualizado=r['atualizado'],estado=json.loads(r['estado'] or '{}')) for r in rows])

    @app.post('/admin/tv/comando')
    def tv_cmd_admin(): return tv_comando_criar()
    @app.get('/admin/tv/comando/<int:cid>')
    def tv_cmd_admin_read(cid): return tv_comando_ler(cid)
    @app.get('/admin/tv/estado')
    def tv_state_admin(): return tv_estados()

    @app.get('/admin/tv/eventos')
    def tv_events_admin():
        try: desde = int(request.args.get('desde','0'))
        except ValueError: desde = 0
        with database(cfg) as db:
            rows = db.execute('SELECT * FROM tv_evento WHERE id>? ORDER BY id DESC LIMIT 200',(desde,)).fetchall()
        return jsonify(ok=True,eventos=[dict(id=r['id'],device_id=r['device_id'],tipo=r['tipo'],dados=json.loads(r['dados'] or '{}'),criado=r['criado']) for r in reversed(rows)])

    # O celular (outro aparelho do Vitor) também manda na TV, sem precisar do PC.
    @app.post('/tv/comando')
    def tv_cmd_device():
        if tv_device(): return jsonify(ok=False,erro='A TV não manda comandos para si mesma.'),403
        return tv_comando_criar()
    @app.get('/tv/comando/<int:cid>')
    def tv_cmd_device_read(cid): return tv_comando_ler(cid)
    @app.get('/tv/lista')
    def tv_list_device(): return tv_estados()

    @app.post('/programacao/nuvem')
    def programacao_desktop():
        """Desktop sem o código-fonte (Windows) programa na cópia da Oracle."""
        if not cfg.get('runtime_url'): return jsonify(ok=False,mensagem='Serviço de código na nuvem não configurado'),503
        try:
            upstream=requests.post(cfg['runtime_url'].rstrip('/')+'/programacao',
                headers={'Authorization':'Bearer '+cfg['upload_key'],'Content-Type':'application/json'},
                data=request.get_data(),timeout=(3,240),allow_redirects=False)
            try: return Response(upstream.content,status=upstream.status_code,
                                 content_type=upstream.headers.get('Content-Type','application/json'))
            finally: upstream.close()
        except requests.RequestException:
            return jsonify(ok=False,mensagem='Serviço de código na nuvem reconectando. Tente novamente.'),503

    @app.route('/acervo/<path:path>', methods=['GET','POST','DELETE'])
    def acervo(path):
        """Chats, fatos e preferências guardados na Oracle, com o PC ligado ou não."""
        if '..' in path.split('/') or not cfg.get('runtime_url'):
            return jsonify(ok=False,erro='Acervo da nuvem não configurado'),503
        try:
            upstream=requests.request(request.method,cfg['runtime_url'].rstrip('/')+'/acervo/'+path,
                params=list(request.args.items(multi=True)),data=request.get_data(),
                headers={'Authorization':'Bearer '+cfg['upload_key'],'Content-Type':'application/json'},
                timeout=(3,60),allow_redirects=False)
            try: return Response(upstream.content,status=upstream.status_code,
                                 content_type=upstream.headers.get('Content-Type','application/json'))
            finally: upstream.close()
        except requests.RequestException:
            return jsonify(ok=False,erro='Acervo da nuvem reconectando. Tente novamente.'),503

    @app.route('/<path:path>', methods=['GET','POST','PUT','PATCH','DELETE','OPTIONS'])
    def proxy(path):
        if '..' in path.split('/') or path.startswith('/') or path.startswith(('pair/','admin/','public/')):
            return jsonify(erro='Rota não permitida'),404
        if path.startswith('v1/'):
            allowed=(path=='v1/models' and request.method=='GET') or (path=='v1/chat/completions' and request.method=='POST')
            if not allowed: return jsonify(erro='Rota não permitida'),404
            url=cfg['omni_url'].rstrip('/')+'/'+path[3:]
            key=cfg['omni_key']
        else:
            url=cfg['pc_url'].rstrip('/')+'/'+path
            key=cfg['pc_token']
        # Não envie uma ação mutável para um túnel que só aceita TCP mas já
        # perdeu o PC. A consulta é autenticada e nunca repete o comando.
        if path == 'pc/action' and request.method == 'POST':
            destino = programming_target(request.get_json(silent=True))
            if destino == 'oracle': return programming_in_cloud()
        if path == 'pc/action':
            try:
                with requests.get(cfg['pc_url'].rstrip('/')+'/pc/status',
                        headers={'Authorization':'Bearer '+cfg['pc_token']},
                        timeout=(1,2), allow_redirects=False) as health:
                    if health.status_code != 200:
                        return jsonify(ok=False,erro='Conexão com o PC indisponível. Nenhuma ação foi enviada.'),503
            except requests.RequestException:
                return jsonify(ok=False,erro='Conexão com o PC indisponível. Nenhuma ação foi enviada.'),503
        headers={k:v for k,v in request.headers if k.lower() in {'content-type','range','if-none-match','if-modified-since'}}
        if not public_viewer(): headers['Authorization']='Bearer '+key
        try:
            upstream=requests.request(request.method,url,params=list(request.args.items(multi=True)),
                data=request.get_data(),headers=headers,stream=True,timeout=(2,5 if path.endswith("/status") else 240),allow_redirects=False)
        except requests.RequestException:
            return jsonify(ok=False,erro='PC desconectado. Ligue o PC e aguarde a conexão automática.' if not path.startswith('v1/') else 'Modelo na nuvem indisponível.'),503
        response_headers={k:v for k,v in upstream.headers.items() if k.lower() in {'content-type','content-range','accept-ranges','etag','last-modified'} or k.lower().startswith('x-emily-')}
        def chunks():
            try:
                if upstream.headers.get('Content-Type','').lower().startswith('text/event-stream'):
                    # requests preenche chunks de 8 KiB antes de entregá-los se o
                    # upstream não usa Transfer-Encoding: chunked. SSE precisa
                    # liberar cada linha, inclusive a vazia que fecha o evento.
                    for line in upstream.iter_lines(chunk_size=1):
                        yield line + b'\n'
                else:
                    yield from upstream.iter_content(chunk_size=8192)
            finally: upstream.close()
        return Response(stream_with_context(chunks()),status=upstream.status_code,headers=response_headers)
    @app.post('/music/identify')
    def identify_music():
        import sys
        recognition_root = Path(__file__).resolve().parent.parent
        if not (recognition_root/'music_identify.py').is_file():
            recognition_root = Path.home()/'emily-runtime-cloud/current'
        if str(recognition_root) not in sys.path:
            sys.path.insert(0, str(recognition_root))
        import music_identify
        import wave
        if request.content_length is None or not 0 < request.content_length <= music_identify.MAX_BYTES:
            return jsonify(ok=False, mensagem='Gravação deve ter até 3 MiB'), 413
        try:
            return jsonify(music_identify.recognize(request.get_data(), request.args.get('audd') == '1'))
        except (ValueError, wave.Error, EOFError):
            return jsonify(ok=False, mensagem='Gravação WAV inválida'), 400

    return app

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('command',choices=['pair','list','revoke'])
    parser.add_argument('--id')
    args=parser.parse_args();cfg=load_config()
    if args.command=='pair': print(make_pair(cfg))
    elif args.command=='list':
        with database(cfg) as db:
            print(json.dumps([dict(r) for r in db.execute('SELECT id,label,created,revoked FROM devices')],ensure_ascii=False))
    elif args.command=='revoke':
        if not args.id: parser.error('--id é obrigatório')
        with database(cfg) as db: db.execute('UPDATE devices SET revoked=1 WHERE id=?',(args.id,))
        print('Dispositivo revogado.')
