import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import requests
from relay import create_app, make_pair, database, digest

class RelayTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.cfg=dict(data_dir=self.tmp.name,public_base='https://example.com/bridge',pc_url='http://127.0.0.1:15000',pc_token='pc-secret',omni_url='http://127.0.0.1:20128/v1',omni_key='model-secret')
        self.app=create_app(self.cfg);self.c=self.app.test_client()
        code=make_pair(self.cfg)
        result=self.c.post('/pair/claim',json=dict(code=code,label='Teste')).get_json()
        self.token=result['token'];self.id=result['device_id'];self.h={'Authorization':'Bearer '+self.token}
    def test_authentication_and_revocation(self):
        self.assertEqual(self.c.get('/gateway/endpoint').status_code,401)
        self.assertEqual(self.c.get('/gateway/endpoint',headers=self.h).status_code,200)
        with database(self.cfg) as db:db.execute('UPDATE devices SET revoked=1 WHERE id=?',(self.id,))
        self.assertEqual(self.c.get('/gateway/endpoint',headers=self.h).status_code,401)
    def test_code_is_one_use_expiring_and_rate_limited(self):
        code=make_pair(self.cfg)
        self.assertEqual(self.c.post('/pair/claim',json=dict(code=code)).status_code,200)
        self.assertEqual(self.c.post('/pair/claim',json=dict(code=code)).status_code,400)
        code=make_pair(self.cfg)
        with database(self.cfg) as db:db.execute('UPDATE pairing SET expires=0 WHERE code_hash=?',(digest(code),))
        self.assertEqual(self.c.post('/pair/claim',json=dict(code=code)).status_code,400)
        for _ in range(10):r=self.c.post('/pair/claim',json=dict(code='wrong'))
        self.assertEqual(r.status_code,429)
    def test_update_and_range_work_with_pc_offline(self):
        folder=Path(self.tmp.name)/'updates';folder.mkdir();(folder/'emily-48.apk').write_bytes(b'0123456789')
        (folder/'latest.json').write_text(json.dumps(dict(version_code=48,size=10,sha256='a'*64)))
        self.assertEqual(self.c.get('/android/update',headers=self.h).get_json()['version_code'],48)
        with patch('relay.requests.request',side_effect=requests.ConnectionError):
            r=self.c.get('/pc/status',headers=self.h);self.assertEqual(r.status_code,503)
            r=self.c.get('/android/update/apk?version=48',headers={**self.h,'Range':'bytes=2-4'})
            self.assertEqual(r.status_code,206);self.assertEqual(r.data,b'234');r.close()
        self.assertEqual(self.c.get('/android/update/apk?version=../../etc/passwd',headers=self.h).status_code,404)
    def test_stream_and_upstream_credentials_are_separate(self):
        class Upstream:
            status_code=200;headers={'Content-Type':'text/event-stream'};closed=False
            def iter_content(self,chunk_size):yield b'data: one\n\n';yield b'data: [DONE]\n\n'
            def iter_lines(self,chunk_size):yield b'data: one';yield b'';yield b'data: [DONE]';yield b''
            def close(self):self.closed=True
        for path,key in [('/pc/status','pc-secret'),('/v1/chat/completions','model-secret')]:
            u=Upstream()
            with patch('relay.requests.request',return_value=u) as call:
                r=self.c.post(path,headers=self.h,json={}) if 'v1/' in path else self.c.get(path,headers=self.h)
                self.assertIn(b'[DONE]',r.data);r.close();self.assertTrue(u.closed)
                self.assertEqual(call.call_args.kwargs['headers']['Authorization'],'Bearer '+key)
                self.assertFalse(call.call_args.kwargs['allow_redirects'])
        self.assertEqual(self.c.get('/v1/api/providers',headers=self.h).status_code,404)

    def test_acervo_aceita_token_do_dono_e_vai_pra_nuvem(self):
        self.cfg.update(runtime_url='http://127.0.0.1:15100',upload_key='up')
        class Up:
            status_code=200;content=b'{"ok": true, "conversas": []}';headers={'Content-Type':'application/json'}
            def close(self):pass
        dono={'Authorization':'Bearer pc-secret'}
        with patch('relay.requests.request',return_value=Up()) as cloud:
            r=self.c.get('/acervo/chats/delta?desde=0',headers=dono)
        self.assertEqual(r.status_code,200); self.assertTrue(r.get_json()['ok'])
        self.assertEqual(cloud.call_args.args[1],'http://127.0.0.1:15100/acervo/chats/delta')
        self.assertEqual(cloud.call_args.kwargs['headers']['Authorization'],'Bearer up')
        self.assertIn(('desde','0'),cloud.call_args.kwargs['params'])
        # O token do dono não abre o resto da ponte (controle do PC, admin).
        self.assertEqual(self.c.get('/pc/status',headers=dono).status_code,401)
        self.assertEqual(self.c.post('/admin/memoria',headers=dono,json={}).status_code,401)
        self.assertEqual(self.c.get('/acervo/chats/delta',headers={'Authorization':'Bearer errado'}).status_code,401)
        self.assertEqual(self.c.get('/acervo/chats/delta').status_code,401)
        with patch('relay.requests.post',return_value=Up()) as cloud:
            r=self.c.post('/programacao/nuvem',headers=dono,json={'operacao':'listar','argumentos':{}})
        self.assertEqual(r.status_code,200)
        self.assertEqual(cloud.call_args.args[0],'http://127.0.0.1:15100/programacao')
        self.assertEqual(self.c.post('/programacao/nuvem',json={}).status_code,401)

    def _prog(self, sessao=None):
        args={'operacao':'ler','argumentos':{'sessao':sessao} if sessao else {}}
        return self.c.post('/pc/action',headers=self.h,json={'action':'programacao','args':args,'turn_id':'t'})

    def test_programming_goes_to_cloud_when_pc_offline(self):
        self.cfg.update(runtime_url='http://127.0.0.1:15100',upload_key='up',programming_store=self.tmp.name+'/prog')
        class Up:
            status_code=200;content=b'{"ok": true, "onde": "oracle"}';headers={'Content-Type':'application/json'}
            def close(self):pass
        with patch('relay.requests.get',side_effect=requests.ConnectTimeout), patch('relay.requests.post',return_value=Up()) as cloud, patch('relay.requests.request') as pc:
            r=self._prog()
        self.assertEqual(r.get_json()['onde'],'oracle'); pc.assert_not_called()
        self.assertTrue(cloud.call_args.args[0].endswith('/programacao'))
        self.assertEqual(cloud.call_args.kwargs['json'],{'operacao':'ler','argumentos':{}})

    def test_programming_stays_on_pc_when_online_and_cloud_session_stays_in_cloud(self):
        store=Path(self.tmp.name)/'prog';sid='a'*32;(store/sid).mkdir(parents=True);(store/sid/'session.json').write_text('{}')
        self.cfg.update(runtime_url='http://127.0.0.1:15100',upload_key='up',programming_store=str(store))
        class Health:
            status_code=200
            def __enter__(self):return self
            def __exit__(self,*a):pass
        with patch('relay.requests.get',return_value=Health()), patch('relay.requests.post') as cloud, patch('relay.requests.request',side_effect=requests.ConnectionError) as pc:
            self._prog(); self.assertEqual(pc.call_count,1); cloud.assert_not_called()
            cloud.return_value=type('U',(),{'status_code':200,'content':b'{}','headers':{},'close':lambda s:None})()
            self._prog(sid); cloud.assert_called_once(); self.assertEqual(pc.call_count,1)

    def test_pc_action_offline_is_bounded_and_never_sent(self):
        with patch('relay.requests.get',side_effect=requests.ReadTimeout) as health, patch('relay.requests.request') as action:
            response=self.c.post('/pc/action',headers=self.h,json={'action':'preparar_energia'})
            self.assertEqual(response.status_code,503)
            self.assertIn('Nenhuma ação',response.get_json()['erro'])
            self.assertEqual(health.call_args.kwargs['timeout'],(1,2))
            action.assert_not_called()

    def test_pc_action_is_forwarded_only_once_after_health(self):
        from unittest.mock import MagicMock
        health=MagicMock();health.__enter__.return_value.status_code=200
        action=MagicMock(status_code=200,headers={'Content-Type':'application/json'})
        action.iter_content.return_value=iter([b'{"ok":true}'])
        with patch('relay.requests.get',return_value=health),patch('relay.requests.request',return_value=action) as forwarded:
            response=self.c.post('/pc/action',headers=self.h,json={'action':'apps_listar'})
            self.assertTrue(response.get_json()['ok']);response.close()
            self.assertEqual(forwarded.call_count,1)

    def test_sse_delivers_first_event_before_upstream_finishes(self):
        # Servidor HTTP real sem chunked: regressão que mocks de iter_content
        # não detectam. O segundo evento só sai DEPOIS de recebermos o primeiro.
        import threading
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        release=threading.Event();finished=threading.Event()
        first=b'data: first\n\n';last=b'data: [DONE]\n\n'
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(200);self.send_header('Content-Type','text/event-stream')
                self.send_header('Content-Length',str(len(first)+len(last)));self.end_headers()
                self.wfile.write(first);self.wfile.flush()
                release.wait(3)
                finished.set();self.wfile.write(last);self.wfile.flush()
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            cfg={**self.cfg,'omni_url':f'http://127.0.0.1:{server.server_port}/v1'}
            response=create_app(cfg).test_client().post('/v1/chat/completions',headers=self.h,json={},buffered=False)
            stream=iter(response.response)
            self.assertEqual(next(stream),b'data: first\n')
            self.assertFalse(finished.is_set(),"SSE reteve o primeiro evento até o fim da resposta");release.set()
            self.assertIn(b'[DONE]',b''.join(stream));response.close()
        finally:
            release.set();server.shutdown();server.server_close();thread.join(3)

    def test_only_publisher_can_upload_and_signed_viewer_does_not_gain_owner_auth(self):
        self.cfg['upload_key']='publish-secret'
        app=create_app(self.cfg);client=app.test_client()
        path='/admin/uploads/'+'a'*64+'/0'
        self.assertEqual(client.post(path,headers=self.h,data=b'test').status_code,401)
        self.assertEqual(client.post(path,headers={'Authorization':'Bearer publish-secret'},data=b'test').status_code,200)
        self.assertEqual((Path(self.tmp.name)/'incoming'/('a'*64)/'0').read_bytes(),b'test')
        class Denied:
            status_code=401;headers={'Content-Type':'application/json'}
            def iter_content(self,chunk_size):yield b'{"erro":"token invalido"}'
            def close(self):pass
        with patch('relay.requests.request',return_value=Denied()) as forward:
            response=client.get('/cloud/content/item?sig='+'a'*64+'&exp=9999999999')
            self.assertEqual(response.status_code,401);response.close()
            self.assertNotIn('Authorization',forward.call_args.kwargs['headers'])
        self.assertEqual(client.get('/cloud/items?sig='+'a'*64+'&exp=9999999999').status_code,401)

    def test_two_simultaneous_claims_cannot_share_a_code(self):
        from concurrent.futures import ThreadPoolExecutor
        code=make_pair(self.cfg)
        def claim(_):
            with self.app.test_client() as client:return client.post('/pair/claim',json=dict(code=code)).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(claim,range(2)))
        self.assertEqual(sorted(results),[200,400])

if __name__=='__main__':unittest.main()

class TurnCredentialTests(unittest.TestCase):
    def test_credentials_require_paired_device_and_expire_without_secret(self):
        import base64,hmac,hashlib,time
        with tempfile.TemporaryDirectory() as folder:
            cfg=dict(data_dir=folder,pc_url='http://127.0.0.1:1',pc_token='pc',public_base='https://test',
                     turn={'host':'163.176.97.174','secret':'private-test-secret'})
            client=create_app(cfg).test_client()
            assert client.get('/tela/rtc/config').status_code==401
            code=make_pair(cfg);key=client.post('/pair/claim',json={'code':code}).get_json()['token']
            response=client.get('/tela/rtc/config',headers={'Authorization':'Bearer '+key})
            data=response.get_json();server=data['ice_servers'][1]
            assert 3500<int(server['username'].split(':')[0])-time.time()<3700
            expected=base64.b64encode(hmac.new(b'private-test-secret',server['username'].encode(),hashlib.sha1).digest()).decode()
            assert server['credential']==expected
            assert b'private-test-secret' not in response.data

class AndroidEventsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.cfg=dict(data_dir=self.tmp.name,public_base='https://t',pc_url='http://127.0.0.1:1',pc_token='pc')
        self.c=create_app(self.cfg).test_client()
        r=self.c.post('/pair/claim',json={'code':make_pair(self.cfg)}).get_json()
        self.h={'Authorization':'Bearer '+r['token']};self.dev=r['device_id']
    def arquivo(self): return Path(self.tmp.name)/'diagnostics'/self.dev/'eventos.jsonl'
    def test_requires_device(self):
        assert self.c.post('/android/eventos',json={'lote_id':'abcdefgh','linhas':[]}).status_code==401
    def test_stores_valid_lines_and_dedups_batch(self):
        linhas=[json.dumps({'t':1,'tipo':'bolha','visivel':True}),'nao json','{"sem":"tipo"}']
        r=self.c.post('/android/eventos',json={'lote_id':'lote-0001','linhas':linhas},headers=self.h).get_json()
        assert r['ok'] and r['aceitas']==1 and r['descartadas']==2
        r=self.c.post('/android/eventos',json={'lote_id':'lote-0001','linhas':linhas},headers=self.h).get_json()
        assert r['repetido'] and r['aceitas']==0
        rows=[json.loads(l) for l in self.arquivo().read_text().splitlines()]
        assert len(rows)==1 and rows[0]['tipo']=='bolha' and 'recebido' in rows[0]
    def test_rejects_bad_batch(self):
        assert self.c.post('/android/eventos',json={'lote_id':'../x','linhas':[]},headers=self.h).status_code==400
        assert self.c.post('/android/eventos',json={'lote_id':'abcdefgh','linhas':'x'},headers=self.h).status_code==400
    def test_rotates(self):
        import relay
        with patch.object(relay,'EVENTOS_LIMITE',10):
            for i in range(3):
                self.c.post('/android/eventos',json={'lote_id':f'lote-000{i}','linhas':[json.dumps({'tipo':'x','i':i})]},headers=self.h)
        assert (self.arquivo().parent/'eventos.1.jsonl').exists()
        assert len(self.arquivo().read_text().splitlines())==1


class WindowsUpdateOracleTest(unittest.TestCase):
    """O Windows se atualiza pela Oracle, sem depender do Fedora ligado."""
    def setUp(self):
        import hashlib as _h
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.cfg=dict(data_dir=self.tmp.name,public_base='https://example.com/bridge',pc_url='http://127.0.0.1:9',pc_token='pc-secret',omni_url='http://127.0.0.1:9/v1',omni_key='k')
        self.c=create_app(self.cfg).test_client()
        self.pc={'Authorization':'Bearer pc-secret'}
        pasta=Path(self.tmp.name)/'windows-updates';pasta.mkdir()
        self.exe=b'MZ'+b'x'*100
        (pasta/'Emily-Setup-0.0.99.exe').write_bytes(self.exe)
        (pasta/'latest.json').write_text(json.dumps({'version':'0.0.99','size':len(self.exe),'sha256':_h.sha256(self.exe).hexdigest()}))
        cod=Path(self.tmp.name)/'windows-code-updates';cod.mkdir()
        (cod/'Emily-Code-7.zip').write_bytes(b'PK'+b'z'*10)
        (cod/'latest.json').write_text(json.dumps({'version':7,'installer':'0.0.99','size':12,'sha256':'0'*64,'files':{}}))
    def test_manifesto_e_instalador_sem_o_fedora(self):
        with patch('relay.requests.get',side_effect=AssertionError('não pode chamar o PC')),\
             patch('relay.requests.request',side_effect=AssertionError('não pode chamar o PC')):
            r=self.c.get('/windows/update',headers=self.pc)
            self.assertEqual(r.status_code,200);self.assertTrue(r.get_json()['ok'])
            self.assertEqual(r.get_json()['version'],'0.0.99')
            self.assertEqual(r.headers['Cache-Control'],'no-store')
            r=self.c.get('/windows/update/installer',headers=self.pc)
            self.assertEqual(r.status_code,200);self.assertEqual(r.data,self.exe);r.close()
            r=self.c.get('/windows/code-update',headers=self.pc)
            self.assertEqual(r.get_json()['version'],7)
            r=self.c.get('/windows/code-update/archive',headers=self.pc)
            self.assertEqual(r.status_code,200);self.assertEqual(r.data[:2],b'PK');r.close()
    def test_exige_token_do_pc(self):
        self.assertEqual(self.c.get('/windows/update').status_code,401)
        self.assertEqual(self.c.get('/windows/update',headers={'Authorization':'Bearer errado'}).status_code,401)
        code=make_pair(self.cfg)
        tok=self.c.post('/pair/claim',json=dict(code=code,label='Cel')).get_json()['token']
        self.assertEqual(self.c.get('/windows/update/installer',headers={'Authorization':'Bearer '+tok}).status_code,403)
    def test_arquivo_incompleto_nao_e_oferecido(self):
        (Path(self.tmp.name)/'windows-updates'/'Emily-Setup-0.0.99.exe').write_bytes(b'MZ')
        self.assertFalse(self.c.get('/windows/update',headers=self.pc).get_json()['ok'])
        self.assertEqual(self.c.get('/windows/update/installer',headers=self.pc).status_code,404)
