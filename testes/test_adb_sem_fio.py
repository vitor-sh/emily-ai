import adb_sem_fio as a


class Adb:
    """adb falso: o celular aparece no mDNS depois de algumas consultas."""
    def __init__(self, nome='', aparece_em=2, pair_ok=True):
        self.nome, self.aparece_em, self.pair_ok = nome, aparece_em, pair_ok
        self.consultas, self.chamadas, self.pareado = 0, [], False

    def __call__(self, *args, timeout=20):
        self.chamadas.append(args)
        if args == ('mdns', 'services'):
            self.consultas += 1
            linhas = ['List of discovered mdns services']
            if self.consultas >= self.aparece_em and not self.pareado:
                linhas.append(f'{self.nome}\t_adb-tls-pairing._tcp.\t192.168.0.10:41234')
            if self.pareado:
                linhas.append('adb-R5CX-abc\t_adb-tls-connect._tcp.\t192.168.0.10:37123')
            return 0, '\n'.join(linhas)
        if args[0] == 'pair':
            self.pareado = self.pair_ok
            return (0, 'Successfully paired to 192.168.0.10:41234') if self.pair_ok else (1, 'Failed: wrong password')
        if args[0] == 'connect':
            return 0, 'connected to ' + args[1]
        if args == ('devices',):
            return 0, 'List of devices attached\nR5CX123\tdevice\n192.168.0.10:37123\tdevice'
        return 1, ''


def _relogio():
    t = [0.0]
    return (lambda: t[0]), (lambda s: t.__setitem__(0, t[0] + s))


def test_qr_payload_e_pareamento_completo(tmp_path):
    gerado = {}
    r = a.iniciar(tmp_path / 'qr.png', gerar_png=lambda c, d: gerado.update(c=c, d=d))
    assert r['ok'] and r['qr'] == str(tmp_path / 'qr.png')
    assert gerado['c'].startswith('WIFI:T:ADB;S:' + r['nome'] + ';P:') and gerado['c'].endswith(';;')
    adb = Adb(nome=r['nome'])
    relogio, dormir = _relogio()
    fim = a.aguardar(r['nome'], rodar=adb, dormir=dormir, relogio=relogio)
    assert fim == dict(ok=True, serial='192.168.0.10:37123', mensagem='Celular conectado por Wi-Fi.')
    senha = gerado['c'].split(';P:')[1].rstrip(';')
    assert ('pair', '192.168.0.10:41234', senha) in adb.chamadas
    # Senha é de uso único: depois de parear, o mesmo nome não serve mais.
    assert not a.aguardar(r['nome'], rodar=adb, dormir=dormir, relogio=relogio)['ok']


def test_sem_biblioteca_de_qr_cai_no_codigo(tmp_path):
    def sem_lib(c, d): raise ImportError
    r = a.iniciar(tmp_path / 'qr.png', gerar_png=sem_lib)
    assert r['ok'] and r['qr'] == '' and 'código' in r['mensagem']


def test_qr_nao_escaneado_expira(tmp_path):
    r = a.iniciar(tmp_path / 'qr.png', gerar_png=lambda c, d: None)
    relogio, dormir = _relogio()
    fim = a.aguardar(r['nome'], timeout=20, rodar=Adb(nome='outro'), dormir=dormir, relogio=relogio)
    assert not fim['ok'] and 'mesmo Wi-Fi' in fim['mensagem']


def test_pareamento_recusado(tmp_path):
    r = a.iniciar(tmp_path / 'qr.png', gerar_png=lambda c, d: None)
    relogio, dormir = _relogio()
    fim = a.aguardar(r['nome'], rodar=Adb(nome=r['nome'], pair_ok=False), dormir=dormir, relogio=relogio)
    assert not fim['ok'] and 'recusado' in fim['mensagem']


def test_codigo_valida_entrada_antes_de_chamar_adb():
    adb = Adb()
    assert not a.parear_codigo('192.168.0.10:37123; rm -rf ~', '123456', rodar=adb)['ok']
    assert not a.parear_codigo('192.168.0.10:41234', '12ab56', rodar=adb)['ok']
    assert adb.chamadas == []
    relogio, dormir = _relogio()
    fim = a.parear_codigo('192.168.0.10:41234', '123456', rodar=adb, dormir=dormir, relogio=relogio)
    assert fim['ok'] and fim['serial'] == '192.168.0.10:37123'


def test_dispositivos_lista_so_wifi():
    assert a.dispositivos(Adb()) == ['192.168.0.10:37123']
