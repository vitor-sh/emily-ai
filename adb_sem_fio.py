"""Depuração sem fio (ADB pela rede) para a Emily testar no celular real.

Fluxo do QR (Android 11+): a Emily gera nome e senha de pareamento e abre o QR
WIFI:T:ADB;S:<nome>;P:<senha>;; NA TELA DO PC (o celular não escaneia a própria
tela). O Vitor escaneia em Opções do desenvolvedor > Depuração por Wi-Fi >
Parear dispositivo com QR code. O celular anuncia _adb-tls-pairing via mDNS com
esse nome; aqui achamos o endereço, pareamos e conectamos.
Fluxo do código: o Vitor informa IP:porta e o código de 6 dígitos da tela
"Parear com código de pareamento".
PC e celular precisam estar na mesma rede Wi-Fi.
"""
from __future__ import annotations
import re
import secrets
import shutil
import string
import subprocess
import time
from pathlib import Path

PAREAMENTO = '_adb-tls-pairing._tcp'
CONEXAO = '_adb-tls-connect._tcp'
_ENDERECO = re.compile(r'^(\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})$')
_CODIGO = re.compile(r'^\d{6}$')
_pendentes: dict[str, str] = {}


def _adb() -> str:
    caminho = shutil.which('adb')
    if not caminho:
        raise RuntimeError('O adb não está instalado no PC.')
    return caminho


def _rodar(*args, timeout=20):
    r = subprocess.run([_adb(), *args], capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def servicos(rodar=_rodar):
    """Serviços ADB anunciados na rede: [{nome, tipo, endereco}]."""
    _, saida = rodar('mdns', 'services')
    achados = []
    for linha in saida.splitlines():
        partes = linha.split()
        if len(partes) < 3:
            continue
        tipo = partes[1].rstrip('.')
        if tipo in (PAREAMENTO, CONEXAO) and _ENDERECO.match(partes[2]):
            achados.append(dict(nome=partes[0], tipo=tipo, endereco=partes[2]))
    return achados


def payload_qr(nome: str, senha: str) -> str:
    return f'WIFI:T:ADB;S:{nome};P:{senha};;'


def iniciar(destino: Path, *, gerar_png=None) -> dict:
    """Cria nome/senha de pareamento e grava o QR em PNG (se a biblioteca existir)."""
    alfabeto = string.ascii_lowercase + string.digits
    nome = 'emily-' + ''.join(secrets.choice(alfabeto) for _ in range(6))
    senha = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(10))
    _pendentes[nome] = senha
    arquivo = ''
    try:
        (gerar_png or _gerar_png)(payload_qr(nome, senha), Path(destino))
        arquivo = str(destino)
    except ImportError:
        pass
    return dict(ok=True, nome=nome, qr=arquivo,
                mensagem=('QR pronto para abrir na tela do PC.' if arquivo else
                          'Sem a biblioteca de QR no PC: use o pareamento por código.'))


def _gerar_png(conteudo: str, destino: Path) -> None:
    import qrcode  # opcional: python3-qrcode
    destino.parent.mkdir(parents=True, exist_ok=True)
    qrcode.make(conteudo, border=4, box_size=12).save(str(destino))


def _conectar(ip: str, rodar, dormir, relogio, limite: float) -> dict:
    while True:
        for s in servicos(rodar):
            if s['tipo'] == CONEXAO and s['endereco'].split(':')[0] == ip:
                codigo, saida = rodar('connect', s['endereco'], timeout=20)
                if codigo == 0 and 'connected to' in saida.lower():
                    return dict(ok=True, serial=s['endereco'],
                                mensagem='Celular conectado por Wi-Fi.')
        conectado = [d for d in dispositivos(rodar) if d.startswith(ip + ':')]
        if conectado:
            return dict(ok=True, serial=conectado[0], mensagem='Celular conectado por Wi-Fi.')
        if relogio() >= limite:
            return dict(ok=False, mensagem='Pareou, mas o celular não apareceu para conexão. '
                        'Confira se a Depuração por Wi-Fi continua ligada.')
        dormir(2)


def aguardar(nome: str, *, timeout: float = 180, rodar=_rodar, dormir=time.sleep,
             relogio=time.monotonic) -> dict:
    """Espera o celular escanear o QR, pareia e conecta."""
    senha = _pendentes.get(nome)
    if not senha:
        return dict(ok=False, mensagem='Pareamento desconhecido; gere um QR novo.')
    limite = relogio() + max(10, min(float(timeout), 600))
    while relogio() < limite:
        for s in servicos(rodar):
            if s['tipo'] == PAREAMENTO and s['nome'] == nome:
                codigo, saida = rodar('pair', s['endereco'], senha, timeout=30)
                if codigo != 0 or 'successfully paired' not in saida.lower():
                    return dict(ok=False, mensagem='O pareamento foi recusado: ' + saida[-200:])
                _pendentes.pop(nome, None)
                return _conectar(s['endereco'].split(':')[0], rodar, dormir, relogio,
                                 relogio() + 30)
        dormir(2)
    return dict(ok=False, mensagem='O QR não foi escaneado a tempo. Confira se o celular está '
                'no mesmo Wi-Fi que o PC e gere outro.')


def parear_codigo(endereco: str, codigo: str, *, rodar=_rodar, dormir=time.sleep,
                  relogio=time.monotonic) -> dict:
    endereco, codigo = str(endereco).strip(), str(codigo).strip()
    if not _ENDERECO.match(endereco):
        return dict(ok=False, mensagem='Endereço inválido; use IP:porta, como 192.168.0.10:37123.')
    if not _CODIGO.match(codigo):
        return dict(ok=False, mensagem='O código de pareamento tem 6 dígitos.')
    resultado, saida = rodar('pair', endereco, codigo, timeout=30)
    if resultado != 0 or 'successfully paired' not in saida.lower():
        return dict(ok=False, mensagem='O pareamento foi recusado: ' + saida[-200:])
    return _conectar(endereco.split(':')[0], rodar, dormir, relogio, relogio() + 30)


def dispositivos(rodar=_rodar) -> list[str]:
    """Seriais conectados por Wi-Fi (os de USB não têm ':')."""
    _, saida = rodar('devices')
    return [l.split()[0] for l in saida.splitlines()[1:]
            if len(l.split()) >= 2 and l.split()[1] == 'device' and ':' in l.split()[0]]
