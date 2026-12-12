"""Evidências de trabalho interrompido, isoladas por conversa e ramo do histórico."""
import hashlib
import json
import os
import re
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
            item = {'id': call.get('id'), 'ferramenta': fn.get('name', ''), 'argumentos': args[:400]}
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
        if a.get('estagio') == 'descartada':
            fim = ' => DESCARTADA antes da execução.'
        elif a.get('sem_resultado'):
            fim = ' => SEM RESULTADO (confira se houve efeito antes de repetir).'
        else:
            fim = ' => ' + a.get('resultado', '').replace('\n', ' ')[:160]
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


def registrar_ciclo(key, history, item):
    """Atualiza a ação em curso sem regravar o arquivo grande de contexto."""
    if not key or item["estagio"] == "solicitada":
        return
    with _lock:
        path = _path(key)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        if data["anchor"] != _hash(history):
            return
        acao = next((a for a in data.get("acoes", ()) if a.get("id") == item["id"]), None)
        if acao is None:
            return  # A gravação anterior deste lote não chegou ao disco.
        estagio = item["estagio"]
        acao["estagio"] = estagio
        if estagio in {"concluida", "descartada"}:
            acao.pop("sem_resultado", None)
            acao["resultado"] = item.get("resultado", "")
        ciclos = data.setdefault("meta", {}).get("ciclo_ferramentas", [])
        # Uma chamada pode passar por vários estágios, inclusive em lotes paralelos.
        ciclos = [anterior for anterior in ciclos if anterior.get("id") != item["id"]]
        data["meta"]["ciclo_ferramentas"] = (ciclos + [item])[-60:]
        if assinatura := item.get("assinatura_efeito"):
            efeitos = data["meta"].setdefault("efeitos_confirmados_ou_incertos", {})
            efeitos[assinatura] = item["resumo_efeito"]
            data["meta"]["efeitos_confirmados_ou_incertos"] = dict(list(efeitos.items())[-60:])
        contexto_chat.gravar_json_atomico(path, data)


def _ancora_com_resposta_ausente(data, history):
    """Confere um checkpoint salvo quando um rascunho só apareceu na tela."""
    ident = data["archive"]
    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f]{64}", ident):
        return False
    try:
        mensagens = json.loads((contexto_chat.ROOT / (ident + ".json")).read_text(encoding="utf-8"))["messages"]
    except (OSError, ValueError, KeyError):
        return False
    ancora = [m for m in mensagens if m.get("role") in {"user", "assistant"}
              and not m.get("tool_calls")][:data["count"]]
    if len(ancora) != data["count"] or _hash(ancora) != data["anchor"]:
        return False

    # Uma resposta ausente pode ter ficado só no contexto do modelo. Uma
    # mensagem humana ausente ou uma resposta substituída indica outro ramo.
    indice = 0
    for mensagem in ancora:
        if indice < len(history) and mensagem == history[indice]:
            indice += 1
        elif mensagem["role"] != "assistant":
            return False
    return indice > 0 and any(m["role"] == "user" for m in ancora)


def restore(key, history, *, tolerar_resposta_ausente=False):
    if not key:
        return None
    with _lock:
        try:
            data = json.loads(_path(key).read_text(encoding='utf-8'))
            count = data['count']
            if count > len(history) or _hash(history[:count]) != data['anchor']:
                if not tolerar_resposta_ausente or not _ancora_com_resposta_ausente(data, history):
                    return None  # edição/regeneração não retoma o ramo abandonado
            lista = (data.get('acoes') or [])[-12:]
            referencia = {'archive': data['archive']}
            return {'role': 'system', 'meta': dict(data.get('meta') or {},
                                                   arquivo_do_checkpoint=data['archive']),
                    'content': MARKER + json.dumps(referencia, ensure_ascii=False) + _orientacao(data.get('meta') or {}) +
                    _resumo_acoes(lista) +
                    '\nSão observações de uma execução incompleta. Confira o pedido humano no histórico. '
                    'Use contexto_recuperar com archive se faltar um fato específico do registro. '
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


TRILHA_TOKENS = 20000
TRILHA_RESULTADO_TOKENS = 1500
AVISO_INTERROMPIDO = (
    'O trabalho acima foi interrompido (queda de conexão, erro, reinício ou parada) e '
    'está reconstruído do checkpoint. Processos em segundo plano podem continuar '
    'rodando; uma ferramenta sem resultado pode ter executado em parte. Confira o '
    'estado atual antes de repetir uma ação e continue da última etapa confirmada.')


def trilha(arquivo, limite_tokens=TRILHA_TOKENS):
    """Chamadas e resultados reais do turno interrompido, como o rollout do Codex.

    Devolve os blocos completos mais recentes que cabem no orçamento, com cada
    resultado longo encurtado no meio. O texto integral continua no arquivo.
    """
    if not isinstance(arquivo, str) or not re.fullmatch(r'[0-9a-f]{64}', arquivo):
        return []
    try:
        mensagens = json.loads((contexto_chat.ROOT / (arquivo + '.json')).read_text(
            encoding='utf-8'))['messages']
    except (OSError, ValueError, KeyError, TypeError):
        return []
    if not isinstance(mensagens, list):
        return []
    from saida_ferramentas import normalizar_pares, truncar_meio

    inicio = 0
    for i, m in enumerate(mensagens):
        if not isinstance(m, dict):
            continue
        if m.get('role') == 'user' or (
                m.get('role') == 'system' and str(m.get('content') or '').startswith(MARKER)):
            inicio = i + 1
    passos = []
    for m in mensagens[inicio:]:
        if not isinstance(m, dict):
            continue
        if m.get('role') == 'assistant' and m.get('tool_calls'):
            passos.append({'role': 'assistant', 'content': m.get('content') or '',
                           'tool_calls': m['tool_calls']})
        elif m.get('role') == 'tool' and m.get('tool_call_id'):
            texto = m.get('content')
            texto = texto if isinstance(texto, str) else json.dumps(texto, ensure_ascii=False)
            passos.append({'role': 'tool', 'tool_call_id': m['tool_call_id'],
                           'content': truncar_meio(texto, TRILHA_RESULTADO_TOKENS)})
    passos = normalizar_pares(passos)
    blocos = []
    for m in passos:
        if m['role'] == 'assistant' or not blocos:
            blocos.append([])
        blocos[-1].append(m)
    escolhidos, usados = [], 0
    for bloco in reversed(blocos):
        custo = contexto_chat.estimate(bloco)
        if usados + custo > limite_tokens:
            break
        escolhidos.insert(0, bloco)
        usados += custo
    saida = [m for bloco in escolhidos for m in bloco]
    if saida and saida[0]['role'] != 'assistant':
        return []
    return saida


def recuperar_sessao_anterior(meta):
    """Migra a retomada antiga que perdeu a sessão no último checkpoint."""
    if meta.get("sessoes_programacao"):
        return meta
    arquivo = meta.get("arquivo_do_checkpoint")
    if not isinstance(arquivo, str) or not re.fullmatch(r"[0-9a-f]{64}", arquivo):
        return meta
    plano = {p.get("passo") for p in meta.get("plano") or []
             if isinstance(p, dict) and isinstance(p.get("passo"), str)}
    if not plano:
        return meta
    vistos = set()
    ciclo = meta.get("ciclo_ferramentas") or []
    # A última versão podia perder o ID em mais de uma retomada consecutiva.
    # Siga apenas os checkpoints internos que pertencem ao mesmo plano.
    for _ in range(6):
        if not isinstance(arquivo, str) or not re.fullmatch(r"[0-9a-f]{64}", arquivo) or arquivo in vistos:
            break
        vistos.add(arquivo)
        try:
            caminho = contexto_chat.ROOT / (arquivo + ".json")
            if caminho.stat().st_size > 8 * 1024 * 1024:
                break
            mensagens = json.loads(caminho.read_bytes())["messages"]
            if not isinstance(mensagens, list) or _hash(mensagens) != arquivo:
                break
        except (OSError, ValueError, KeyError, TypeError):
            break
        arquivo = None
        for mensagem in reversed(mensagens):
            if (not isinstance(mensagem, dict) or mensagem.get("role") != "system"
                    or not str(mensagem.get("content") or "").startswith(MARKER)):
                continue
            anterior = meta_do_registro(mensagem)
            passos = {p.get("passo") for p in anterior.get("plano") or []
                      if isinstance(p, dict) and isinstance(p.get("passo"), str)}
            if not passos & plano:
                continue
            sessoes = [s for s in anterior.get("sessoes_programacao") or []
                       if isinstance(s, str) and re.fullmatch(r"[a-f0-9]{32}", s)]
            ciclo = ((anterior.get("ciclo_ferramentas") or []) + ciclo)[-120:]
            if sessoes:
                return dict(meta, sessoes_programacao=sessoes[-3:],
                            alvos_programacao=anterior.get("alvos_programacao") or [],
                            ciclo_ferramentas=ciclo)
            arquivo = anterior.get("arquivo_do_checkpoint")
            if arquivo:
                break
    return meta


def _orientacao(meta):
    """Diz ao modelo como continuar do ponto exato, sem recriar nada."""
    partes = []
    sessoes = [s for s in meta.get('sessoes_programacao') or [] if isinstance(s, str) and s]
    if sessoes:
        partes.append('Sessão de programação em uso: ' + sessoes[-1] + '. Para continuar, REUTILIZE esta sessão '
                      'e siga a etapa indicada no ponto de execução. NÃO chame programacao_iniciar para repetir '
                      'a mesma etapa. Consulte status se faltar um dado atual ou houver um trabalho para acompanhar.')
    plano = [p for p in meta.get('plano') or [] if isinstance(p, dict)]
    if plano:
        partes.append('Plano no momento da parada: ' + '; '.join(
            f"[{p.get('estado')}] {p.get('passo')}" for p in plano[:12])
            + '. O plano foi recuperado. Siga do primeiro passo em aberto.')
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
