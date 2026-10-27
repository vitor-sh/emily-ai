"""Evita sessões de programação duplicadas quando o mesmo pedido chega duas vezes.

O celular (ou o relay) pode reenviar o mesmo 'iniciar' depois de um timeout de
rede. Sem isto, cada reenvio abria uma sessão nova com o mesmo objetivo. A chave
é o pedido_id quando o cliente manda um; senão, o objetivo+projeto normalizados
dentro de uma janela curta. Vale entre processos (arquivo com trava).
"""
from __future__ import annotations
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import time

ARQUIVO = Path(os.getenv('EMILY_PROGRAMACAO_DEDUPE',
                         str(Path.home() / '.local/share/emily/programacao-dedupe.json')))
JANELA = 600  # segundos


def _chave(args: dict) -> str:
    pedido = str(args.get('pedido_id') or '').strip()
    if pedido:
        return 'id:' + pedido[:120]
    objetivo = ' '.join(str(args.get('objetivo') or '').split()).lower()
    projeto = str(args.get('projeto') or '').strip()
    return 'obj:' + hashlib.sha256(f'{projeto}\n{objetivo}'.encode()).hexdigest()


@contextmanager
def _travado():
    ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    with open(str(ARQUIVO) + '.lock', 'w') as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(trava, fcntl.LOCK_UN)


def _ler(agora: float) -> dict:
    try:
        dados = json.loads(ARQUIVO.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(dados, dict):
        return {}
    return {k: v for k, v in dados.items()
            if isinstance(v, dict) and agora - float(v.get('quando', 0)) < JANELA}


def executar(operacao, argumentos, executar_real, *, clock=time.time):
    """Chama executar_real(operacao, argumentos_sem_pedido_id) sem duplicar 'iniciar'."""
    args = dict(argumentos or {})
    pedido_id = args.pop('pedido_id', None)
    if operacao != 'iniciar':
        return executar_real(operacao, args)
    chave = _chave(dict(args, pedido_id=pedido_id))
    with _travado():
        agora = clock()
        dados = _ler(agora)
        anterior = dados.get(chave)
        if anterior and anterior.get('resultado', {}).get('ok') is True:
            resultado = dict(anterior['resultado'])
            resultado['reaproveitada'] = True
            resultado['mensagem'] = ('Este pedido já tinha aberto esta sessão; continuei nela '
                                     'em vez de criar outra. ' + str(resultado.get('mensagem') or ''))
            return resultado
        # A trava fica até o 'iniciar' terminar: um reenvio simultâneo espera
        # e reaproveita, em vez de correr em paralelo e duplicar.
        resultado = executar_real(operacao, args)
        if isinstance(resultado, dict) and resultado.get('ok') is True and resultado.get('sessao'):
            dados[chave] = dict(quando=agora, resultado=resultado)
            tmp = ARQUIVO.with_suffix('.tmp')
            tmp.write_text(json.dumps(dados, ensure_ascii=False))
            os.replace(tmp, ARQUIVO)
        return resultado
