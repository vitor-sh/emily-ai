"""Reaproveitamento da mesma sessão de programação ao longo do chat.

Fica em volta do programacao.py (protegido) e entra no lugar de
programacao.execute nas ferramentas do PC e da Oracle. Resolve três coisas que
obrigavam a abrir sessão nova:

- Depois de aplicar (ou desfazer), editar/criar/atualizar/resolver eram
  recusados com "Sessão já aplicada; inicie outra". Agora a sessão abre um novo
  ciclo: o que foi aplicado vira a base, o ciclo anterior é arquivado em
  ciclos/N (diário de aplicação e backup, para o desfazer) e o trabalho segue
  na mesma cópia, com testes valendo só para a revisão nova.
- 'iniciar' sempre copiava o projeto inteiro de novo. Agora, se a sessão mais
  recente do mesmo projeto é recente e não tem trabalho pela metade, ela é
  reaproveitada (atualizada com o original) e ganha o objetivo novo.
- Sessões ficavam marcadas 'publicando' para sempre: o estado só era corrigido
  quando alguém consultava o status geral daquela sessão. 'listar' e o próprio
  reaproveitamento corrigem pelo resultado real da publicação.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

import programacao as p

RODANDO = {'iniciando', 'executando'}
# Até quanto tempo depois do último uso a sessão é reaproveitada no 'iniciar'.
JANELA_REUSO_S = 6 * 3600
# Operações que mudam a cópia: numa sessão aplicada/desfeita abrem ciclo novo.
MUDAM_COPIA = {'editar', 'criar', 'atualizar', 'resolver'}
# Operações que validam/aplicam: abrem ciclo novo se a cópia divergiu do aplicado.
VALIDAM = {'executar', 'aplicar', 'android'}
ESPERA_PUBLICACAO_S = 25


def _job(folder: Path, jid: str | None) -> dict | None:
    if not jid:
        return None
    try:
        return json.loads((folder / f'{jid}.json').read_text())
    except (OSError, ValueError):
        return None


def corrigir_estado(folder: Path, data: dict) -> bool:
    """Tira 'publicando' de sessões cuja publicação já acabou. Devolve se mudou."""
    if data.get('estado') != 'publicando':
        return False
    job = _job(folder, data.get('publicacao'))
    if not job or job.get('estado') in RODANDO:
        return False
    data['estado'] = 'publicado' if job['estado'] == 'concluido' else 'falha_publicacao'
    p.save(folder / 'session.json', data)
    return True


def _ciclo_aberto(data: dict) -> bool:
    """A sessão ainda está no ciclo que foi aplicado (ou desfeito)?"""
    return bool(data.get('aplicacao')) or data.get('estado') == 'desfeito'


def _divergiu(folder: Path, data: dict) -> bool:
    """A cópia tem algo diferente do que está aplicado no projeto agora?"""
    if data.get('estado') == 'desfeito':
        return True
    source, work = Path(data['projeto']), folder / 'workspace'
    for name, h in p.changed(folder, data).items():
        try:
            remote = p.safe(source, name)
        except ValueError:
            continue
        if (p.digest(remote.read_bytes()) if remote.is_file() else None) != h:
            return True
    return False


def _publicacao_anterior_rodando(folder: Path, data: dict) -> dict | None:
    for ciclo in reversed(data.get('ciclos', [])):
        job = _job(folder, ciclo.get('publicacao'))
        if job and job.get('estado') in RODANDO:
            return job
    return None


def reabrir(folder: Path, data: dict, motivo: str) -> dict:
    """Arquiva o ciclo aplicado/desfeito e deixa a mesma cópia editável de novo."""
    if data.get('limpo') or not (folder / 'workspace').is_dir():
        raise ValueError('A cópia desta sessão já foi limpa do disco; use iniciar para outra.')
    if not _ciclo_aberto(data):
        return dict(reaberta=False)
    for jid in data['jobs']:
        job = _job(folder, jid)
        if job and job.get('finalidade') != 'publicacao' and job.get('estado') in RODANDO:
            raise ValueError('Aguarde os testes ou cancele a prévia antes de mexer na cópia.')
    numero = len(data.get('ciclos', [])) + 1
    destino = folder / 'ciclos' / str(numero)
    destino.mkdir(parents=True, exist_ok=True, mode=0o700)
    for nome in ('apply-journal.json', 'applied-backup'):
        if (folder / nome).exists():
            shutil.move(str(folder / nome), str(destino / nome))
    desfeito = data.get('estado') == 'desfeito'
    aplicados = list((data.get('aplicacao') or {}).get('arquivos', []))
    base_antes = {n: data['base'].get(n) for n in aplicados}
    rebaseados = []
    if not desfeito:
        try:
            journal = {i['path']: i['after'] for i in json.loads((destino / 'apply-journal.json').read_text())}
        except (OSError, ValueError):
            journal = {}
        source, work = Path(data['projeto']), folder / 'workspace'
        for name in aplicados:
            try:
                remote, local, original = p.safe(source, name), p.safe(work, name), p.safe(folder / 'originals', name)
            except ValueError:
                continue
            after = journal.get(str(remote))
            raw_remote = remote.read_bytes() if remote.is_file() else None
            raw_local = local.read_bytes() if local.is_file() else None
            # A base nova é exatamente o que foi aplicado. Se nem o projeto nem a
            # cópia têm mais esse conteúdo, mantém a base antiga: a aplicação
            # seguinte acusa conflito em vez de desfazer mudança de outro.
            if (p.digest(raw_remote) if raw_remote is not None else None) == after:
                novo = raw_remote
            elif (p.digest(raw_local) if raw_local is not None else None) == after:
                novo = raw_local
            else:
                continue
            if original.is_file():
                guardado = p.safe(destino / 'originals', name)
                guardado.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(original, guardado)
            if novo is None:
                original.unlink(missing_ok=True); data['base'].pop(name, None)
            else:
                original.parent.mkdir(parents=True, exist_ok=True)
                original.write_bytes(novo); data['base'][name] = p.digest(novo)
            rebaseados.append(name)
    data.setdefault('ciclos', []).append(dict(
        numero=numero, aplicacao=data.get('aplicacao'), publicacao=data.get('publicacao'),
        estado_final=data.get('estado'), objetivo=data.get('objetivo'), desfeito=desfeito,
        base_antes=base_antes, rebaseados=rebaseados, quando=time.time(), motivo=motivo))
    for chave in ('aplicacao', 'publicacao'):
        data.pop(chave, None)
    data['estado'] = 'preparando'
    p.event(folder, data, f'Ciclo {numero} arquivado ({motivo}); a mesma sessão segue para novas mudanças.', 'codigo')
    return dict(reaberta=True, ciclo_arquivado=numero, arquivos_rebaseados=rebaseados)


def _desfazer_ciclo_anterior(folder: Path, data: dict) -> None:
    """Prepara o desfazer do último ciclo aplicado quando um ciclo novo já começou."""
    ciclo = data['ciclos'][-1]
    destino = folder / 'ciclos' / str(ciclo['numero'])
    for nome in ('apply-journal.json', 'applied-backup'):
        if (destino / nome).exists():
            if (folder / nome).exists():
                shutil.rmtree(folder / nome) if (folder / nome).is_dir() else (folder / nome).unlink()
            shutil.move(str(destino / nome), str(folder / nome))
    for name in ciclo.get('rebaseados', []):
        original = p.safe(folder / 'originals', name)
        if ciclo['base_antes'].get(name) is None:
            original.unlink(missing_ok=True); data['base'].pop(name, None)
        else:
            shutil.copy2(p.safe(destino / 'originals', name), original)
            data['base'][name] = ciclo['base_antes'][name]
    data['aplicacao'], data['publicacao'] = ciclo['aplicacao'], ciclo['publicacao']
    data['estado'] = 'aplicado'
    data['ciclos'].pop()
    shutil.rmtree(destino, ignore_errors=True)
    p.save(folder / 'session.json', data)


def _resposta_iniciar(folder: Path, data: dict, extra: dict) -> dict:
    try:
        proprio = Path(data['projeto']) == p.root_source()
    except ValueError:
        proprio = False
    return dict(ok=True, sessao=data['id'], projeto=data['projeto'], projeto_emily=proprio,
                publicacao_automatica=proprio and os.getenv('EMILY_PROGRAMACAO_PREVIA') != '1',
                pasta=str(folder / 'workspace'), arquivos=len(data['base']), reaproveitada=True,
                ciclos_anteriores=len(data.get('ciclos', [])), **extra)


def _iniciar(args: dict) -> dict:
    if args.get('nova') is True:
        return p.execute('iniciar', args)
    objetivo = args.get('objetivo')
    if not isinstance(objetivo, str) or not objetivo.strip() or len(objetivo) > 6000:
        return p.execute('iniciar', args)
    try:
        if not args.get('projeto') and os.getenv('EMILY_RUNTIME_CLOUD') == '1':
            import codigo_oracle
            codigo_oracle.atualizar()
        projeto = Path(args['projeto']).expanduser().resolve() if args.get('projeto') else p.root_source()
    except (ValueError, OSError, KeyError):
        return p.execute('iniciar', args)
    agora = time.time()
    em_andamento = None
    sessoes = sorted(p.STORE.glob('*/session.json'), key=lambda f: f.stat().st_mtime, reverse=True) if p.STORE.is_dir() else []
    for arquivo in sessoes:
        if agora - arquivo.stat().st_mtime > JANELA_REUSO_S:
            break
        try:
            folder, data = p.load(arquivo.parent.name)
        except (ValueError, OSError):
            continue
        if data.get('projeto') != str(projeto):
            continue
        if data.get('limpo') or not (folder / 'workspace').is_dir():
            break
        corrigir_estado(folder, data)
        if any((j := _job(folder, jid)) and j.get('finalidade') != 'publicacao' and j.get('estado') in RODANDO for jid in data['jobs']):
            em_andamento = data['id']
            break
        if _ciclo_aberto(data):
            if data.get('estado') != 'desfeito' and _divergiu(folder, data):
                em_andamento = data['id']
                break
            info = reabrir(folder, data, 'novo pedido no mesmo chat')
        elif p.changed(folder, data):
            # Trabalho preparado e não aplicado: não mistura com outro objetivo.
            em_andamento = data['id']
            break
        else:
            info = {}
        import programacao_workspace as ws
        try:
            atualizacao = ws.refresh(folder, data, p)
        except ValueError as exc:
            atualizacao = dict(atualizados=[], conflitos=[], aviso=str(exc))
        if data.get('objetivo') != objetivo:
            data.setdefault('objetivos_anteriores', []).append(data.get('objetivo'))
            data['objetivos_anteriores'] = data['objetivos_anteriores'][-20:]
            data['objetivo'] = objetivo
        p.event(folder, data, 'Sessão reaproveitada: ' + objetivo[:300], 'codigo')
        return _resposta_iniciar(folder, data, dict(
            info, atualizados=len(atualizacao.get('atualizados', [])), conflitos=atualizacao.get('conflitos', []),
            mensagem=('Reaproveitei a sessão recente deste projeto, atualizada com o original; '
                      'nada foi copiado de novo. Testes antigos não valem para a revisão nova. '
                      + ('Resolva os conflitos listados antes de testar. ' if atualizacao.get('conflitos') else '')
                      + 'Use nova=true só para trabalho paralelo independente.')))
    result = p.execute('iniciar', args)
    if em_andamento and result.get('ok'):
        result['sessao_com_trabalho_pendente'] = em_andamento
        result['mensagem'] = (str(result.get('mensagem') or '') + f' A sessão {em_andamento} deste projeto tem '
                              'trabalho em andamento; se o pedido é continuação dela, use aquela sessão.')
    return result


def execute(operation, args=None, progress=None):
    args = dict(args or {})
    with p.LOCK:
        try:
            if operation == 'iniciar':
                return _iniciar(args)
            if operation == 'listar':
                result = p.execute('listar', args)
                for item in result.get('sessoes', []):
                    try:
                        folder, data = p.load(item['id'])
                        corrigir_estado(folder, data)
                        item['estado'] = data['estado']
                        item['ciclos'] = len(data.get('ciclos', []))
                    except (ValueError, OSError):
                        pass
                return result
            extra = {}
            if operation in MUDAM_COPIA | VALIDAM or operation == 'desfazer':
                folder, data = p.load(args.get('sessao'))
                corrigir_estado(folder, data)
                if operation == 'desfazer':
                    # Ciclo novo sem aplicar, ou ciclo atual já desfeito: o desfazer
                    # seguinte vale para o último ciclo aplicado antes dele.
                    anterior_pendente = data.get('ciclos') and not data['ciclos'][-1].get('desfeito')
                    if anterior_pendente and (not _ciclo_aberto(data) or data.get('estado') == 'desfeito'):
                        _desfazer_ciclo_anterior(folder, data)
                        extra['ciclo_restaurado'] = True
                elif _ciclo_aberto(data) and (operation in MUDAM_COPIA or _divergiu(folder, data)):
                    extra = reabrir(folder, data, 'mudança depois de aplicar')
                if operation == 'aplicar':
                    folder, data = p.load(args.get('sessao'))
                    if not data.get('aplicacao'):
                        fim = time.monotonic() + ESPERA_PUBLICACAO_S
                        while _publicacao_anterior_rodando(folder, data) and time.monotonic() < fim:
                            time.sleep(1)
                        if _publicacao_anterior_rodando(folder, data):
                            return dict(ok=False, operacao='aplicar', sessao=data['id'],
                                        mensagem='A publicação do ciclo anterior ainda está rodando. '
                                                 'Consulte status em instantes e aplique de novo; a cópia e os testes ficam como estão.')
            result = p.execute(operation, args, progress=progress)
            if operation == 'status' and result.get('ok'):
                folder, data = p.load(args.get('sessao'))
                result['ciclos'] = [dict(numero=c['numero'], objetivo=str(c.get('objetivo') or '')[:200],
                                         arquivos=(c.get('aplicacao') or {}).get('arquivos', []),
                                         estado_final=c.get('estado_final')) for c in data.get('ciclos', [])][-5:]
            if extra and isinstance(result, dict):
                result.update({k: v for k, v in extra.items() if k not in result})
                if extra.get('reaberta'):
                    result['mensagem'] = ('Sessão continuou num ciclo novo sobre o código já aplicado. '
                                          + str(result.get('mensagem') or ''))
            return result
        except Exception as exc:
            return dict(ok=False, mensagem=str(exc), erro=type(exc).__name__, operacao=operation,
                        arquivo=args.get('arquivo'), sessao=args.get('sessao'), diagnostico={}, original_alterado=False)


def _definicoes():
    extras = {
        'iniciar': (' Reaproveita a sessão recente do mesmo projeto (aplicada ou sem mudanças pendentes), '
                    'atualizada com o original, em vez de copiar tudo de novo; nova=true força outra sessão '
                    'só para trabalho paralelo independente.'),
        'aplicar': (' Depois de aplicar, a mesma sessão continua: editar/criar abre um ciclo novo sobre o '
                    'código aplicado, sem iniciar outra sessão.'),
        'desfazer': ' Se um ciclo novo já começou e não foi aplicado, desfaz o último ciclo aplicado.',
    }
    result = []
    for op, desc, props, required in p.DEFINITIONS:
        props = dict(props)
        if op == 'iniciar':
            props['nova'] = {'type': 'boolean', 'description': 'Força sessão nova em vez de reaproveitar.'}
        result.append((op, desc + extras.get(op, ''), props, required))
    return result


DEFINITIONS = _definicoes()
