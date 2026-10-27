"""Publicar um APK novo na Oracle apaga os antigos, mantendo só os 3 mais novos."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]



def carregar():
    spec = importlib.util.spec_from_file_location('publicar_oracle_teste', ROOT/'EmilyAPP2/publicar_oracle.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless((ROOT / 'EmilyAPP2' / 'publicar_oracle.py').is_file(), 'EmilyAPP2 fora do checkout')
class RetencaoApk(unittest.TestCase):
    def publicar(self, base, version, content):
        module = carregar()
        updates = base/'updates'
        build = base/f'build{version}'
        build.mkdir()
        apk = build/'app.apk'
        apk.write_bytes(content)
        (build/'output-metadata.json').write_text(json.dumps({'elements': [{'versionCode': version}]}))
        module.DEST = str(updates)
        sha = hashlib.sha256(content).hexdigest()

        def run(cmd, input=None, **kw):
            code = input.decode()
            if '.assembling-' not in code:
                return mock.Mock(stdout=b'{}', returncode=0)
            # Simula as partes que o relay recebeu e roda o script remoto de verdade.
            parts = base/'incoming'/sha
            parts.mkdir(parents=True, exist_ok=True)
            for n in range((len(content)+module.CHUNK-1)//module.CHUNK):
                (parts/str(n)).write_bytes(content[n*module.CHUNK:(n+1)*module.CHUNK])
            exec(compile(code, 'remoto', 'exec'), {})
            return mock.Mock(returncode=0)

        ok = mock.Mock()
        ok.raise_for_status = lambda: None
        with mock.patch.object(module.subprocess, 'run', run), \
             mock.patch.object(module.requests, 'post', return_value=ok):
            module.publicar_apk(apk)
        return updates

    def test_mantem_tres_mais_novos(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            key = base/'.config/emily-cloud-oracle/relay-upload-key.json'
            key.parent.mkdir(parents=True)
            key.write_text(json.dumps({'key': 'teste'}))
            updates = base/'updates'
            updates.mkdir()
            for n in (9, 10, 11, 12, 13):
                (updates/f'emily-{n}.apk').write_bytes(b'antigo')
            (updates/'emily-beta.apk').write_bytes(b'x')
            (updates/'notas.txt').write_text('x')
            with mock.patch.object(Path, 'home', return_value=base):
                self.publicar(base, 14, b'novo'*1000)
            nomes = sorted(p.name for p in updates.iterdir())
            self.assertEqual(nomes, ['emily-12.apk', 'emily-13.apk', 'emily-14.apk',
                                     'emily-beta.apk', 'latest.json', 'notas.txt'])
            self.assertEqual(json.loads((updates/'latest.json').read_text())['version_code'], 14)
            self.assertEqual((updates/'emily-14.apk').read_bytes(), b'novo'*1000)


if __name__ == '__main__':
    unittest.main()
