import tempfile
import unittest
from relay import create_app, make_pair

ADMIN = {'Authorization': 'Bearer up'}


class RelayTvTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.cfg = dict(data_dir=self.tmp.name, public_base='https://example.com/bridge',
                        pc_url='http://127.0.0.1:15000', pc_token='pc', omni_url='http://127.0.0.1:20128/v1',
                        upload_key='up')
        self.app = create_app(self.cfg); self.c = self.app.test_client()

    def parear_tv(self, label='TV Sala'):
        r = self.c.post('/tv/pair/start', json={'label': label}).get_json()
        self.assertTrue(r['ok']); self.assertEqual(len(r['code']), 6)
        self.assertEqual(self.c.get('/tv/pair/status?id=' + r['id']).get_json()['estado'], 'aguardando')
        a = self.c.post('/admin/tv/pair/approve', json={'code': r['code'].lower()}, headers=ADMIN)
        self.assertEqual(a.status_code, 200)
        s = self.c.get('/tv/pair/status?id=' + r['id']).get_json()
        self.assertEqual(s['estado'], 'aprovado')
        # o token sai uma vez só
        self.assertEqual(self.c.get('/tv/pair/status?id=' + r['id']).status_code, 404)
        return {'Authorization': 'Bearer ' + s['token']}, s['device_id']

    def test_pareamento_exige_admin_e_codigo_valido(self):
        r = self.c.post('/tv/pair/start', json={'label': 'TV'}).get_json()
        self.assertEqual(self.c.post('/admin/tv/pair/approve', json={'code': r['code']}).status_code, 401)
        self.assertEqual(self.c.post('/admin/tv/pair/approve', json={'code': 'ZZZZZZ'}, headers=ADMIN).status_code, 400)
        self.assertEqual(self.c.get('/tv/pair/status?id=xyz').status_code, 400)

    def test_fila_comando_resultado(self):
        h, dev = self.parear_tv()
        self.assertEqual(self.c.post('/admin/tv/comando', json={'tipo': 'rm -rf'}, headers=ADMIN).status_code, 400)
        cid = self.c.post('/admin/tv/comando', json={'tipo': 'falar', 'dados': {'texto': 'oi'}}, headers=ADMIN).get_json()['id']
        self.assertEqual(self.c.get(f'/admin/tv/comando/{cid}', headers=ADMIN).get_json()['estado'], 'na_fila')
        cmds = self.c.get('/tv/poll?wait=0', headers=h).get_json()['comandos']
        self.assertEqual([(x['id'], x['tipo'], x['dados']['texto']) for x in cmds], [(cid, 'falar', 'oi')])
        self.assertEqual(self.c.get('/tv/poll?wait=0', headers=h).get_json()['comandos'], [])
        self.c.post('/tv/resultado', json={'id': cid, 'ok': True, 'resultado': 'mostrado'}, headers=h)
        r = self.c.get(f'/admin/tv/comando/{cid}', headers=ADMIN).get_json()
        self.assertEqual((r['estado'], r['resultado']['resultado']), ('concluido', 'mostrado'))

    def test_estado_e_eventos(self):
        h, dev = self.parear_tv()
        self.c.post('/tv/estado', json={'app': 'com.netflix', 'tocando': True, 'titulo': 'Ep 7'}, headers=h)
        tvs = self.c.get('/admin/tv/estado', headers=ADMIN).get_json()['tvs']
        self.assertEqual((tvs[0]['nome'], tvs[0]['online'], tvs[0]['estado']['titulo']), ('TV Sala', True, 'Ep 7'))
        self.c.post('/tv/evento', json={'tipo': 'midia', 'dados': {'acao': 'pausou'}}, headers=h)
        ev = self.c.get('/admin/tv/eventos', headers=ADMIN).get_json()['eventos']
        self.assertEqual((ev[-1]['tipo'], ev[-1]['dados']['acao']), ('midia', 'pausou'))

    def test_celular_manda_na_tv_mas_tv_nao_manda_em_si(self):
        h, dev = self.parear_tv()
        code = make_pair(self.cfg)
        cel = self.c.post('/pair/claim', json={'code': code, 'label': 'Celular'}).get_json()
        hc = {'Authorization': 'Bearer ' + cel['token']}
        self.assertEqual(self.c.get('/tv/poll?wait=0', headers=hc).status_code, 403)
        r = self.c.post('/tv/comando', json={'tipo': 'midia', 'dados': {'acao': 'pausar'}}, headers=hc)
        self.assertEqual(r.get_json()['device_id'], dev)
        self.assertEqual(self.c.post('/tv/comando', json={'tipo': 'ping'}, headers=h).status_code, 403)
        self.assertEqual(self.c.get('/tv/lista', headers=hc).get_json()['tvs'][0]['device_id'], dev)


if __name__ == '__main__':
    unittest.main()
