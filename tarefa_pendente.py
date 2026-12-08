"""Evidências de trabalho interrompido, isoladas por conversa e ramo do histórico."""
import hashlib
import json
import os
import threading
from pathlib import Path
import contexto_chat

ROOT = Path(os.getenv('EMILY_DATA_DIR',str(Path.home()/'.local/share/emily'))) / 'tarefas-pendentes'
MARKER = 'EVIDÊNCIAS DE TAREFA PENDENTE\n'
_lock = threading.RLock()


def _hash(messages):
    return hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def _path(key):
    return ROOT / (_hash(key) + '.json')


def acoes(messages, limite=60):
    """Registro das ferramentas do turno: o que foi chamado, com quais argumentos
    e o começo do resultado. Chamada sem resultado é a que estava rodando quando
    a execução caiu (como os itens 'in progress' do rollout do Codex)."""
    resultados = {}
    for m in messages:
        if m.get('role') == 'tool' and m.get('tool_call_id'):
            resultados[m['tool_call_id']] = str(m.get('content', ''))
    lista = []
    for m in messages:
        for call in m.get('tool_calls') or []:
            fn = call.get('function') or {}
            args = fn.get('arguments', '')
            if not isinstance(args, str):
                args = json.dumps(args, ensure_ascii=False, default=str)
            item = {'ferramenta': fn.get('name', ''), 'argumentos': args[:400]}
            if call.get('id') in resultados:
                item['resultado'] = resultados[call['id']][:300]
            else:
                item['sem_resultado'] = True
            lista.append(item)
    return lista[-limite:]


def _resumo_acoes(lista):
    if not lista:
        return ''
    linhas = []
    for i, a in enumerate(lista, 1):
        fim = (' => SEM RESULTADO (estava rodando quando caiu; confira o efeito antes de repetir)'
               if a.get('sem_resultado') else ' => ' + a.get('resultado', '').replace('\n', ' ')[:160])
        linhas.append(f"{i}. {a.get('ferramenta')}({a.get('argumentos', '')[:200]}){fim}")
    return ('\nAções já executadas neste trabalho, em ordem (não repita as que deram certo; '
            'continue a partir da última):\n' + '\n'.join(linhas))


def save(key, history, messages, meta=None):
    """Checkpoint de retomada. Nunca derruba a tarefa: se o disco recusar
    (arquivo em uso, permissão, codificação), avisa no log e devolve False."""
    if not key:
        return False
    try:
        _save(key, history, messages, meta)
        return True
    except Exception as erro:  # noqa: BLE001
        print(f'[TAREFA-PENDENTE] checkpoint não gravado ({type(erro).__name__}: {erro}); '
              'a tarefa continua sem ele.', flush=True)
        return False


def _save(key, history, messages, meta=None):
    # Arquivo integral recuperável; a prévia é só evidência, nunca uma ordem.
    archive = contexto_chat.archive(messages)
    excerpt = []
    for message in messages[-24:]:
        if message.get('role') in {'tool', 'assistant', 'user'}:
            excerpt.append({'role': message['role'], 'content': str(message.get('content', ''))[:3000]})
    data = {'anchor': _hash(history), 'count': len(history), 'archive': archive, 'evidence': excerpt,
            'acoes': acoes(messages)}
    if meta:
        data['meta'] = meta
    with _lock:
        contexto_chat.gravar_json_atomico(_path(key), data)


def restore(key, history):
    if not key:
        return None
    with _lock:
        try:
            data = json.loads(_path(key).read_text(encoding='utf-8'))
            count = data['count']
            if count > len(history) or _hash(history[:count]) != data['anchor']:
                return None  # edição/regeneração não retoma o ramo abandonado
            lista = (data.get('acoes') or [])[-12:]
            referencia = {'archive': data['archive']}
            return {'role': 'system', 'meta': dict(data.get('meta') or {},
                                                   arquivo_do_checkpoint=data['archive']),
                    'content': MARKER + json.dumps(referencia, ensure_ascii=False) + _orientacao(data.get('meta') or {}) +
                    _resumo_acoes(lista) +
                    '\nSão observações de uma execução incompleta. Confira o pedido humano no histórico. '
                    'Use contexto_recuperar com archive se faltar um fato específico do registro. '
                    'Consulte status da sessão de programação para reutilizar testes e conferências da revisão atual; a interrupção não invalida evidências aprovadas. '
                    'Não retome se o usuário cancelou, mudou o objetivo ou pediu apenas explicação.'}
        except (OSError, ValueError, KeyError, TypeError):
            return None


def meta_do_registro(registro):
    """Extrai o objeto JSON sem transformar a orientação textual em instrução."""
    if not isinstance(registro, dict):
        return {}
    try:
        if isinstance(registro.get('meta'), dict):
            return registro['meta']
        dados = json.loads(str(registro.get('content') or '').split(MARKER, 1)[1].split(
            '\nSessão de programação em uso:', 1)[0].split('\nAções já executadas', 1)[0])
        return dados.get('meta') if isinstance(dados.get('meta'), dict) else {}
    except (ValueError, TypeError, KeyError):
        return {}


def _orientacao(meta):
    """Diz ao modelo como continuar do ponto exato, sem recriar nada."""
    partes = []
    sessoes = [s for s in meta.get('sessoes_programacao') or [] if isinstance(s, str) and s]
    if sessoes:
        partes.append('Sessão de programação em uso: ' + sessoes[-1] + '. Para continuar, REUTILIZE esta sessão '
                      '(status e diario dela mostram o que já foi feito e testado); NÃO chame programacao_iniciar de novo '
                      'para o mesmo objetivo. O estado mostrado na listagem pode estar defasado: confira com status.')
    plano = [p for p in meta.get('plano') or [] if isinstance(p, dict)]
    if plano:
        partes.append('Plano no momento da parada: ' + '; '.join(
            f"[{p.get('estado')}] {p.get('passo')}" for p in plano[:12])
            + '. Recoloque esse plano com atualizar_plano e siga do passo que não estava concluído.')
    if meta.get('interrompido'):
        partes.append('A execução foi parada pelo Vitor: só continue se a mensagem atual dele pedir para continuar.')
    return ('\n' + '\n'.join(partes)) if partes else ''


def clear(key):
    if key:
        with _lock:
            try:
                _path(key).unlink(missing_ok=True)
            except OSError as erro:
                # Apagar o checkpoint de uma tarefa já concluída nunca pode
                # derrubar a resposta pronta.
                print(f'[TAREFA-PENDENTE] não consegui apagar o checkpoint: {erro}', flush=True)
