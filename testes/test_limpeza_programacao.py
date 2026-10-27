import json
import os
import time
import unittest
import tempfile
from pathlib import Path

import limpeza_programacao as lp


def criar(store, nome, idade_h, aplicada=False, job_estado=None, agora=None):
    pasta = Path(store) / nome
    (pasta / 'workspace').mkdir(parents=True)
    (pasta / 'originals').mkdir()
    (pasta / 'workspace' / 'x.py').write_text('x')
    sessao = {'id': nome, 'jobs': [], 'estado': 'preparando'}
    if aplicada:
        sessao['aplicacao'] = {'ok': True}
        sessao['estado'] = 'publicado'
        (pasta / 'applied-backup').mkdir()
        (pasta / 'apply-journal.json').write_text('[]')
    if job_estado:
        sessao['jobs'] = ['j1']
        (pasta / 'j1.json').write_text(json.dumps({'estado': job_estado}))
    (pasta / 'session.json').write_text(json.dumps(sessao))
    t = agora - idade_h * 3600
    os.utime(pasta, (t, t))
    return pasta


class TestLimpeza(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        self.agora = time.time()
        # 5 recentes que sempre ficam
        for i in range(5):
            criar(self.store, f'recente{i}', 0.1 * (i + 1), aplicada=True, agora=self.agora)

    def tearDown(self):
        self.tmp.cleanup()

    def rodar(self, **kw):
        return lp.limpar(self.store, agora=self.agora, **kw)

    def test_aplicada_velha_e_podada_mas_desfazer_fica(self):
        p = criar(self.store, 'velha', 48, aplicada=True, agora=self.agora)
        r = self.rodar()
        self.assertEqual(r['podadas'], 1)
        self.assertFalse((p / 'workspace').exists())
        self.assertFalse((p / 'originals').exists())
        self.assertTrue((p / 'applied-backup').is_dir())
        self.assertTrue((p / 'apply-journal.json').is_file())
        self.assertIn('limpo', json.loads((p / 'session.json').read_text()))

    def test_aplicada_recente_fica(self):
        p = criar(self.store, 'nova', 5, aplicada=True, agora=self.agora)
        self.rodar()
        self.assertTrue((p / 'workspace').exists())

    def test_abandonada_velha_apaga_inteira(self):
        p = criar(self.store, 'abandonada', 100, agora=self.agora)
        r = self.rodar()
        self.assertEqual(r['apagadas'], 1)
        self.assertFalse(p.exists())

    def test_nao_aplicada_recente_fica(self):
        p = criar(self.store, 'em_andamento', 30, agora=self.agora)
        self.rodar()
        self.assertTrue(p.exists())

    def test_sessao_com_job_rodando_nunca_e_tocada(self):
        p = criar(self.store, 'rodando', 200, job_estado='executando', agora=self.agora)
        self.rodar()
        self.assertTrue((p / 'workspace').exists())

    def test_cinco_mais_recentes_sempre_ficam(self):
        self.rodar()
        for i in range(5):
            self.assertTrue((self.store / f'recente{i}' / 'workspace').exists())

    def test_simular_nao_apaga(self):
        p = criar(self.store, 'abandonada', 100, agora=self.agora)
        r = self.rodar(simular=True)
        self.assertEqual(r['apagadas'], 1)
        self.assertTrue(p.exists())

    def test_pasta_sem_store_nao_quebra(self):
        r = lp.limpar(self.store / 'nao_existe', agora=self.agora)
        self.assertEqual(r['total'], 0)


if __name__ == '__main__':
    unittest.main()
