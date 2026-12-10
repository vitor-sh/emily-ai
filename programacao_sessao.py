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
import re
import shutil
import time
import uuid
from functools import wraps
from pathlib import Path

import programacao as p
import programacao_metadados as metadados
import programacao_recuperacao as recuperacao
import programacao_foco as foco

# O núcleo protegido continua intacto. A camada de recuperação normaliza
# trabalhos antigos e limita os índices antes de qualquer operação de sessão.
p.load = recuperacao.carregar_seguro
p.save = recuperacao.salvar_json
_script_original = p.script


@wraps(_script_original)
def _script_seguro(nome):
    original = recuperacao.script_da_fonte(nome, _script_original)
    if nome != 'programacao_worker.py':
        return original
    # job_start também é chamado diretamente pelos testes e por integrações,
    # sem passar pelo contexto de compatibilidade. A sessão é recuperada pelo
    # caminho do recibo no wrapper, que não depende de dados privados.
    return recuperacao.executor_universal(original)


p.script = _script_seguro
# O status do módulo protegido lê pequenos arquivos de trabalho. Uma
# substituição global de json.loads afetaria recursos alheios; por isso a
# compatibilidade fica limitada ao carregamento das sessões e aos resumos.

RODANDO = {'iniciando', 'executando'}
# Até quanto tempo depois do último uso a sessão é reaproveitada no 'iniciar'.
JANELA_REUSO_S = 6 * 3600
# Operações que mudam a cópia: numa sessão aplicada/desfeita abrem ciclo novo.
MUDAM_COPIA = {'editar', 'criar', 'atualizar', 'resolver'}
# Operações que validam/aplicam: abrem ciclo novo se a cópia divergiu do aplicado.
VALIDAM = {'executar', 'aplicar', 'android', 'testar_mudanca', 'finalizar_emily'}
ESPERA_PUBLICACAO_S = 25


def _job(folder: Path, jid: str | None) -> dict | None:
    if not jid:
        return None
    return recuperacao._ler_job(folder, jid)


def _recibo_foco(folder, data, resultado):
    jid = resultado.get('trabalho')
    if jid not in data['jobs'] or not re.fullmatch(r'[a-f0-9]{32}', str(jid)):
        return resultado
    caminho = folder / f'foco-{jid}.json'
    if not caminho.is_file():
        return resultado
    meta = metadados.ler_json(caminho)
    job = _job(folder, jid) or {}
    resumo = dict(meta, trabalho=jid, estado=resultado.get('estado'),
                  revisao_atual=meta['revisao'] == p.revision(folder, data))
    if resultado.get('estado') == 'falhou':
        resumo['primeira_falha'] = (foco.primeira_falha(resultado.get('saida'))
                                   or resultado.get('erro') or job.get('erro') or 'Leia a saída do trabalho.')
    return dict(resultado, sessao=data['id'], teste_focado=resumo)


def _testar_mudanca(folder, data, args):
    work = folder / 'workspace'
    alterados = p.changed(folder, data)
    alvos, sem_cobertura = foco.selecionar(work, p.files(work), alterados, args.get('arquivos'))
    revisao = p.revision(folder, data)
    with recuperacao.compatibilidade_nucleo(folder, data):
        resultado = p.execute('executar', dict(sessao=data['id'], comando=foco.comando(alvos),
                                              finalidade='teste', reexecutar=args.get('reexecutar') is True))
    if not resultado.get('trabalho'):
        return resultado
    jid = resultado['trabalho']
    caminho = folder / f'foco-{jid}.json'
    p.save(caminho, dict(revisao=revisao, arquivos=alvos, sem_cobertura=sem_cobertura,
                         selecao='manual' if args.get('arquivos') else 'automatica'))
    return _recibo_foco(folder, p.load(data['id'])[1], resultado)


def _replay(folder, data, args):
    from programacao_ambiente import verificar_previa
    from programacao_preview import capture
    previa = data.get('previa')
    if verificar_previa(previa)['estado'] != 'respondendo':
        raise ValueError('Abra a prévia desta sessão antes de reproduzir a falha.')
    tela, seletor = args.get('tela') or '', args.get('seletor') or ''
    if not isinstance(tela, str) or len(tela) > 80 or not isinstance(seletor, str) or len(seletor) > 250:
        raise ValueError('Tela ou seletor inválido.')
    pasta = folder / 'replays'
    pasta.mkdir(exist_ok=True, mode=0o700)
    trace = pasta / f'{uuid.uuid4().hex}.zip'
    resultado = capture(previa['url'], None, screen=tela, trace=trace, seletor=seletor)
    resultado.update(sessao=data['id'], revisao=p.revision(folder, data), demo=True,
                     mensagem='Prévia conferida.' if resultado.get('ok') else 'Falha na prévia com dados de exemplo.')
    if resultado.get('trace'):
        resultado['abrir_com'] = f'python -m playwright show-trace "{trace}"'
    return resultado


def corrigir_estado(folder: Path, data: dict) -> bool:
    """Tira 'publicando' de sessões cuja publicação já acabou. Devolve se mudou."""
    if data.get('estado') != 'publicando':
        return False
    # Não invente uma falha de publicação para sessões antigas sem esse ID.
    if not data.get('publicacao'):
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
            journal = {i['path']: i['after'] for i in json.loads((destino / 'apply-journal.json').read_text(encoding='utf-8'))}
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
                publicacao_automatica=False,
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
        if Path(data.get('projeto') or '').resolve() != projeto.resolve():
            continue
        if data.get('limpo') or not (folder / 'workspace').is_dir():
            continue
        corrigir_estado(folder, data)
        if any((j := recuperacao._ler_job(folder, jid)) and j.get('finalidade') != 'publicacao' and j.get('estado') in RODANDO for jid in data['jobs']):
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
    if em_andamento:
        # Não abre uma terceira cópia do mesmo objetivo. A sessão existente
        # continua sendo a fonte de verdade, mesmo depois de uma interrupção.
        folder, data = p.load(em_andamento)
        return _resposta_iniciar(folder, data, dict(
            retomada=True,
            mensagem=('Existe trabalho preparado ou em execução nesta sessão. '
                      'Consulte status e diário e continue nela; não criei outra cópia.')))
    return p.execute('iniciar', args)


def _edicao_com_quebras_da_copia(folder, args):
    """A leitura envia LF, mas a troca literal do núcleo usa os bytes da cópia."""
    buscar, substituir = args.get("buscar"), args.get("substituir", "")
    if not isinstance(buscar, str) or not isinstance(substituir, str):
        return args
    if "\n" not in buscar and "\n" not in substituir:
        return args
    try:
        arquivo = p.safe(folder / "workspace", args.get("arquivo"))
        bruto = arquivo.read_bytes()
    except (OSError, TypeError, ValueError):
        return args  # O núcleo mantém a validação e o diagnóstico habituais.
    sem_crlf = bruto.replace(b"\r\n", b"")
    if b"\r" in sem_crlf or b"\n" in sem_crlf and b"\r\n" in bruto:
        return args  # Em arquivos mistos, preserve a âncora literal do usuário.
    quebra = "\r\n" if b"\r\n" in bruto else "\n"
    return dict(args, buscar=buscar.replace("\r\n", "\n").replace("\n", quebra),
                substituir=substituir.replace("\r\n", "\n").replace("\n", quebra))


def execute(operation, args=None, progress=None, interromper_espera=None):
    args = dict(args or {})
    with p.LOCK:
        try:
            if operation == 'iniciar':
                if args.get('propria_emily') is True:
                    from programacao_emily import preparar_fonte
                    args['projeto'] = str(preparar_fonte())
                return _iniciar(args)
            if operation == 'listar':
                # Não carrega dezenas de metadados antigos inteiros. Um arquivo
                # inválido ou gigante vira um item resumido, nunca derruba os demais.
                p.STORE.mkdir(parents=True, exist_ok=True)
                sessoes = metadados.listar_sessoes(p.STORE)
                for item in sessoes:
                    if item.get('metadados_excedem_limite') or item['estado'] == 'metadados_ilegiveis':
                        continue
                    try:
                        folder, data = p.load(item['id'])
                        corrigir_estado(folder, data)
                        item['estado'] = data['estado']
                        item['ciclos'] = len(data.get('ciclos', []))
                    except (ValueError, OSError):
                        item['estado'] = 'metadados_ilegiveis'
                        item['aviso'] = 'Metadados ilegíveis; arquivo preservado.'
                return dict(ok=True, sessoes=sessoes)
            extra = {}
            folder = data = None
            if operation == 'status' and not args.get('trabalho'):
                sid = args.get('sessao')
                if not isinstance(sid, str) or not re.fullmatch(r"[a-f0-9]{32}", sid):
                    raise ValueError("Sessão inválida.")
                caminho = p.STORE / sid / 'session.json'
                if caminho.is_file() and caminho.stat().st_size > metadados.LIMITE_JSON:
                    resumo = metadados.resumo_sessao(caminho)
                    return dict(ok=True, sessao=resumo['id'], objetivo=resumo['objetivo'],
                                projeto=resumo.get('projeto'), estado=resumo['estado'],
                                revisao_atual=None, testes_aprovados=[], conferencias_visuais=[],
                                publicacao=None, alterados=[], trabalhos=[], eventos=[],
                                aplicacao=None, ciclos=[], previa=None,
                                metadados_excedem_limite=True,
                                aviso_metadados=resumo['aviso_metadados'])
            if operation in MUDAM_COPIA | VALIDAM or operation in {'desfazer', 'status', 'publicar', 'replay', 'previa', 'cancelar'}:
                folder, data = p.load(args.get('sessao'))
                corrigir_estado(folder, data)
                if operation == 'desfazer':
                    # Ciclo novo sem aplicar, ou ciclo atual já desfeito: o desfazer
                    # seguinte vale para o último ciclo aplicado antes dele.
                    anterior_pendente = data.get('ciclos') and not data['ciclos'][-1].get('desfeito')
                    if anterior_pendente and (not _ciclo_aberto(data) or data.get('estado') == 'desfeito'):
                        _desfazer_ciclo_anterior(folder, data)
                        extra['ciclo_restaurado'] = True
                elif _ciclo_aberto(data) and (operation in MUDAM_COPIA or
                                                operation in VALIDAM | {'status', 'publicar'} and _divergiu(folder, data)):
                    extra = reabrir(folder, data, 'mudança depois de aplicar')
                if operation in {'aplicar', 'finalizar_emily'}:
                    folder, data = p.load(args.get('sessao'))
                    if not data.get('aplicacao'):
                        fim = time.monotonic() + ESPERA_PUBLICACAO_S
                        while _publicacao_anterior_rodando(folder, data) and time.monotonic() < fim:
                            time.sleep(1)
                        if _publicacao_anterior_rodando(folder, data):
                            return dict(ok=False, operacao='aplicar', sessao=data['id'],
                                        mensagem='A publicação do ciclo anterior ainda está rodando. '
                                                 'Consulte status em instantes e aplique de novo; a cópia e os testes ficam como estão.')
            if operation == 'status':
                # Jobs com ID também precisam da leitura tolerante: o núcleo
                # antigo exige campos ausentes em recibos de versões anteriores.
                result = recuperacao.aguardar_status(folder, data, args, interromper_espera)
                if args.get('trabalho'):
                    result = _recibo_foco(folder, data, result)
            elif operation == 'editar':
                result = p.execute(operation, _edicao_com_quebras_da_copia(folder, args), progress=progress)
            elif operation == 'testar_mudanca':
                result = _testar_mudanca(folder, data, args)
            elif operation == 'replay':
                result = _replay(folder, data, args)
            elif operation == 'simular':
                from programacao_simulacao import simular
                result = simular(args.get('ferramenta'), args.get('argumentos'), args.get('agora_teste'))
            elif operation == 'finalizar_emily':
                from programacao_emily import finalizar
                result = finalizar(folder, data, args, recuperacao.aplicar)
                # Deixa a mudança instalada nesta Emily para o Vitor testar.
                # Publicar no GitHub continua opcional (publicar=true).
                from instalacao_local import apos_finalizar
                result = apos_finalizar(folder, data, result,
                                        lambda: p.save(folder / 'session.json', data))
            elif operation == 'aplicar':
                result = recuperacao.aplicar(folder, data)
            elif operation in {'executar', 'android', 'previa', 'publicar', 'desfazer', 'cancelar'}:
                with recuperacao.compatibilidade_nucleo(folder, data):
                    result = p.execute(operation, args, progress=progress)
                if operation == 'cancelar' and result.get('ok'):
                    result['mensagem'] = ('Cancelamento solicitado; aguarde o estado cancelado '
                                          'antes de aplicar ou iniciar outra prévia.')
            else:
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
                        arquivo=args.get('arquivo'), sessao=args.get('sessao'),
                        diagnostico=getattr(exc, 'diagnostic', {}), original_alterado=False,
                        **({'simulado': True, 'efeitos_reais': False} if operation == 'simular' else {}))


def _definicoes():
    extras = {
        'iniciar': (' Reaproveita a sessão recente do mesmo projeto (aplicada ou sem mudanças pendentes), '
                    'atualizada com o original, em vez de copiar tudo de novo; nova=true força outra sessão '
                    'só para trabalho paralelo independente.'),
        'aplicar': (' Depois de aplicar, a mesma sessão continua: editar/criar abre um ciclo novo sobre o '
                    'código aplicado, sem iniciar outra sessão.'),
        'desfazer': ' Se um ciclo novo já começou e não foi aplicado, desfaz o último ciclo aplicado.',
        'ambiente': ' Mostra a versão do Node, o Chromium encontrado e se a prévia local responde, sem instalar nada.',
    }
    result = []
    for op, desc, props, required in p.DEFINITIONS:
        props = dict(props)
        if op == 'iniciar':
            props['propria_emily'] = {'type': 'boolean', 'description': 'Use para editar a própria Emily. No Windows, busca o port-windows oficial se a fonte local ainda não existir.'}
            props['nova'] = {'type': 'boolean', 'description': 'Força sessão nova em vez de reaproveitar.'}
        result.append((op, desc + extras.get(op, ''), props, required))
    sid = {'type': 'string', 'description': 'ID da sessão de programação.'}
    result.extend([
        ('finalizar_emily', 'Somente para correções ou melhorias funcionais na própria Emily: '
         'reaproveita o teste aprovado da revisão atual, aplica a sessão, instala a mudança nesta '
         'Emily (com backup) e oferece reinício para o Vitor testar. Por padrão não publica. '
         'Use publicar=true só quando o Vitor pedir para publicar depois de testar; envia os '
         'arquivos da sessão ao port-windows. Commit enviado ainda não é release. '
         'Para experimentos, dados, outros projetos ou tarefas normais, use o fluxo comum.',
         {'sessao': sid, 'publicar': {'type': 'boolean', 'description': 'Enviar ao GitHub. Só quando o Vitor pedir depois de testar.'}}, ['sessao']),
        ('testar_mudanca', 'Testar esta mudança: seleciona testes Python e JavaScript relacionados; registra na revisão e mostra a primeira falha no status do trabalho. Não roda a suíte inteira. Se a relação não for clara, informe arquivos.',
         {'sessao': sid, 'arquivos': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Caminhos relativos de testes existentes, para substituir a seleção automática.'},
          'reexecutar': {'type': 'boolean', 'description': 'Força novo teste na mesma revisão se necessário.'}}, ['sessao']),
        ('simular', 'Simula uma integração sem chamar a ferramenta real. Agendamento de luz valida ação e horário; Discord e publicação são prévias com dados fictícios, não verificam entrega.',
         {'ferramenta': {'type': 'string', 'enum': ['agendar_casa', 'mandar_mensagem_discord', 'mandar_dm_discord', 'programacao_publicar']},
          'argumentos': {'type': 'object', 'additionalProperties': True, 'description': 'Argumentos da ferramenta, com dados de teste.'},
          'agora_teste': {'type': 'string', 'description': 'Relógio local fictício ISO, ex.: 2026-12-02T20:00:00 (opcional).'}}, ['ferramenta', 'argumentos']),
        ('replay', 'Reproduz uma verificação na prévia local com Playwright e grava trace.zip apenas na falha. Abra a prévia primeiro. Não usa dados ou navegador reais.',
         {'sessao': sid, 'tela': {'type': 'string', 'description': 'Tela da Emily, ex.: chat ou config.'},
          'seletor': {'type': 'string', 'description': 'Seletor que deve estar visível (opcional).'}}, ['sessao']),
    ])
    return result


DEFINITIONS = _definicoes()
