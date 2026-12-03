"""Memória de trabalho da programação: diário por sessão, histórico de aplicações
e rascunho (área de transferência) persistente.

Fica fora do programacao.py (protegido) e é alimentado pela camada de
ferramentas: cada operação relevante vira uma linha no diário da sessão, e cada
aplicação bem-sucedida vira uma entrada no histórico global. Assim a Emily
retoma um trabalho dias depois sem depender do que a conversa ainda lembra.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import threading
import time

import programacao_metadados as metadados

_LOCK = threading.RLock()
LIMITE_TEXTO = 2000
LIMITE_RASCUNHO = 20000
MAX_RASCUNHOS = 200
# Operações que valem registro. Leituras/buscas ficam de fora para o diário
# continuar legível.
REGISTRAVEIS = {'iniciar', 'editar', 'criar', 'executar', 'aplicar', 'desfazer',
                'atualizar', 'resolver', 'publicar', 'comentar', 'cancelar', 'testar_mudanca'}


def _store():
    import programacao
    return Path(programacao.STORE)


def _pasta_sessao(sid):
    if not isinstance(sid, str) or not re.fullmatch('[a-f0-9]{32}', sid):
        raise ValueError('Sessão inválida.')
    pasta = _store() / sid
    if not (pasta / 'session.json').is_file():
        raise ValueError('Sessão não encontrada; use listar para recuperar.')
    return pasta


def _anexar(caminho, entrada):
    caminho.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _LOCK:
        novo = not caminho.exists()
        with open(caminho, 'a', encoding='utf-8') as f:
            f.write(json.dumps(entrada, ensure_ascii=False) + '\n')
        if novo:
            os.chmod(caminho, 0o600)


def _ler_jsonl(caminho):
    return metadados.ler_jsonl(caminho)


def _quando(ts):
    return time.strftime('%d/%m %H:%M', time.localtime(ts))


def _corta(texto, n=LIMITE_TEXTO):
    texto = str(texto or '')
    return texto if len(texto) <= n else texto[:n] + '…'


# ── diário por sessão ──────────────────────────────────────────────────────

def _resumo(op, args, resultado):
    ok = bool(resultado.get('ok'))
    if op == 'iniciar':
        return f"Sessão aberta: {_corta(args.get('objetivo'), 300)}"
    if op in {'editar', 'criar'}:
        return f"{'Editado' if op == 'editar' else 'Criado'} {args.get('arquivo')}" + ('' if ok else f" (falhou: {_corta(resultado.get('mensagem'), 200)})")
    if op == 'executar':
        return f"[{args.get('finalidade')}] {_corta(args.get('comando'), 300)} -> trabalho {resultado.get('trabalho')} {resultado.get('estado', '')}".strip()
    if op == 'testar_mudanca' and resultado.get('teste_focado'):
        t = resultado['teste_focado']
        return f"[teste focado] {_corta(', '.join(t['arquivos']), 300)} -> trabalho {t['trabalho']} {t['estado']}"
    if op == 'aplicar':
        return ('Aplicado: ' + ', '.join(resultado.get('arquivos') or [])) if ok else f"Aplicação recusada: {_corta(resultado.get('mensagem'), 300)}"
    if op == 'comentar':
        return f"Nota: {_corta(args.get('texto'), 600)}"
    return f"{op}: {'ok' if ok else _corta(resultado.get('mensagem'), 200)}"


def registrar(op, args, resultado):
    """Chamado depois de cada operação de programação. Nunca levanta erro."""
    try:
        if op not in REGISTRAVEIS or not isinstance(resultado, dict):
            return
        sid = resultado.get('sessao') if op == 'iniciar' else (args or {}).get('sessao')
        if not sid:
            return
        pasta = _pasta_sessao(sid)
        agora = time.time()
        _anexar(pasta / 'diario.jsonl', {'instante': agora, 'operacao': op,
                                         'ok': bool(resultado.get('ok')),
                                         'resumo': _resumo(op, args or {}, resultado)})
        if op == 'aplicar' and resultado.get('ok') and resultado.get('arquivos'):
            _registrar_aplicacao(pasta, sid, resultado, agora)
    except Exception:
        pass


def anotar(sid, texto, tipo='nota'):
    if not isinstance(texto, str) or not texto.strip():
        raise ValueError('Escreva o que anotar.')
    tipo = tipo if tipo in {'nota', 'pendencia', 'decisao', 'resolvido'} else 'nota'
    pasta = _pasta_sessao(sid)
    _anexar(pasta / 'diario.jsonl', {'instante': time.time(), 'operacao': tipo, 'ok': True,
                                     'resumo': _corta(texto.strip())})
    return {'ok': True, 'mensagem': 'Anotado no diário da sessão.'}


def diario(sid, ultimas=60):
    pasta = _pasta_sessao(sid)
    sessao = metadados.resumo_sessao(pasta / 'session.json')
    entradas = _ler_jsonl(pasta / 'diario.jsonl')
    pendentes = []
    for e in entradas:
        if e.get('operacao') == 'pendencia':
            pendentes.append(e['resumo'])
        elif e.get('operacao') == 'resolvido':
            pendentes = [p for p in pendentes if p.lower() not in e['resumo'].lower()
                         and e['resumo'].lower() not in p.lower()]
    testes = [e['resumo'] for e in entradas if e.get('operacao') in {'executar', 'testar_mudanca'}]
    ultimas = max(1, min(int(ultimas or 60), 300))
    return {'ok': True, 'sessao': sid, 'objetivo': sessao.get('objetivo'),
            'estado': sessao.get('estado'),
            'metadados_excedem_limite': bool(sessao.get('metadados_excedem_limite')),
            'aviso_metadados': sessao.get('aviso_metadados', ''),
            'aplicada': bool(sessao.get('aplicacao')),
            'pendencias': pendentes,
            'ultimos_testes': testes[-5:],
            'entradas': [f"{_quando(e['instante'])} {e['resumo']}" for e in entradas[-ultimas:]],
            'total_entradas': len(entradas)}


# ── histórico global de aplicações ─────────────────────────────────────────

def _registrar_aplicacao(pasta, sid, resultado, agora):
    sessao = metadados.resumo_sessao(pasta / 'session.json')
    testes = [e['resumo'] for e in _ler_jsonl(pasta / 'diario.jsonl')
              if e.get('operacao') in {'executar', 'testar_mudanca'} and e.get('ok')]
    _anexar(_store() / 'historico.jsonl', {
        'instante': agora, 'sessao': sid, 'projeto': sessao.get('projeto'),
        'objetivo': _corta(sessao.get('objetivo'), 600),
        'arquivos': resultado.get('arquivos') or [],
        'testes': [_corta(t, 300) for t in testes[-3:]],
        'backup': resultado.get('backup')})


def historico(arquivo='', limite=20):
    itens = _ler_jsonl(_store() / 'historico.jsonl')
    if arquivo:
        itens = [i for i in itens if any(arquivo in a for a in i.get('arquivos', []))]
    limite = max(1, min(int(limite or 20), 200))
    return {'ok': True, 'total': len(itens), 'aplicacoes': [
        {'quando': _quando(i['instante']), 'sessao': i['sessao'], 'objetivo': i['objetivo'],
         'arquivos': i['arquivos'], 'testes': i.get('testes', []), 'backup': i.get('backup')}
        for i in reversed(itens[-limite:])]}


# ── rascunho / área de transferência ───────────────────────────────────────

def _arquivo_rascunho():
    return _store() / 'rascunho.json'


def _ler_rascunhos():
    caminho = _arquivo_rascunho()
    if not caminho.is_file():
        return {}
    try:
        dados = metadados.ler_json(caminho, limite=4 * 1024 * 1024)
        return dados if isinstance(dados, dict) else {}
    except (ValueError, OSError):
        return {}


def _salvar_rascunhos(dados):
    caminho = _arquivo_rascunho()
    caminho.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = caminho.with_suffix('.tmp')
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding='utf-8')
    os.chmod(tmp, 0o600)
    os.replace(tmp, caminho)


def _chave(nome):
    nome = (nome or '').strip()
    if not nome or len(nome) > 80:
        raise ValueError('Dê um nome curto (até 80 caracteres) para o trecho.')
    return nome


def rascunho(acao, nome='', conteudo='', sessao=''):
    with _LOCK:
        dados = _ler_rascunhos()
        if acao == 'guardar':
            chave = _chave(nome)
            if not isinstance(conteudo, str) or not conteudo:
                raise ValueError('Informe o conteúdo a guardar.')
            if chave not in dados and len(dados) >= MAX_RASCUNHOS:
                raise ValueError('Rascunho cheio; apague trechos antigos antes.')
            dados[chave] = {'conteudo': conteudo[:LIMITE_RASCUNHO], 'sessao': sessao or '',
                            'instante': time.time(), 'cortado': len(conteudo) > LIMITE_RASCUNHO}
            _salvar_rascunhos(dados)
            return {'ok': True, 'mensagem': f'Guardado como "{chave}".', 'cortado': dados[chave]['cortado']}
        if acao == 'ler':
            chave = _chave(nome)
            if chave not in dados:
                raise ValueError(f'Nada guardado como "{chave}". Use listar.')
            item = dados[chave]
            return {'ok': True, 'nome': chave, 'conteudo': item['conteudo'],
                    'guardado': _quando(item['instante']), 'sessao': item.get('sessao', '')}
        if acao == 'apagar':
            chave = _chave(nome)
            existia = dados.pop(chave, None) is not None
            _salvar_rascunhos(dados)
            return {'ok': True, 'mensagem': 'Apagado.' if existia else 'Não existia.'}
        if acao == 'listar':
            itens = sorted(dados.items(), key=lambda kv: kv[1]['instante'], reverse=True)
            if sessao:
                itens = [kv for kv in itens if kv[1].get('sessao') == sessao]
            return {'ok': True, 'itens': [
                {'nome': k, 'guardado': _quando(v['instante']), 'sessao': v.get('sessao', ''),
                 'previa': _corta(v['conteudo'].replace('\n', ' '), 120)} for k, v in itens]}
        raise ValueError('Ação inválida: use guardar, ler, listar ou apagar.')


# ── ferramentas ────────────────────────────────────────────────────────────

S = {'type': 'string'}
DEFINITIONS = [
    ('diario', 'Diário da sessão de programação: o que foi feito, testes, pendências e notas, gravado sozinho a cada edição/teste/aplicação. Leia ao retomar um trabalho ou depois de compactar a conversa. Com texto, anota (tipo nota, pendencia, decisao ou resolvido).',
     {'sessao': S, 'texto': S, 'tipo': {'type': 'string', 'enum': ['nota', 'pendencia', 'decisao', 'resolvido']}, 'ultimas': {'type': 'integer'}}, ['sessao']),
    ('historico', 'Histórico legível das mudanças aplicadas (data, objetivo, arquivos, testes, backup) de todas as sessões. Use antes de mexer num arquivo para ver o que já foi corrigido nele e não quebrar uma correção antiga.',
     {'arquivo': S, 'limite': {'type': 'integer'}}, []),
    ('rascunho', 'Área de transferência persistente: guarda trechos de código, erros, caminhos ou comandos por nome para usar depois, sem depender da conversa lembrar. Ações: guardar, ler, listar, apagar.',
     {'acao': {'type': 'string', 'enum': ['guardar', 'ler', 'listar', 'apagar']}, 'nome': S, 'conteudo': S, 'sessao': S}, ['acao']),
]
SOMENTE_LEITURA = {'historico'}


def execute(op, args):
    args = dict(args or {})
    try:
        if op == 'diario':
            if args.get('texto'):
                return anotar(args.get('sessao'), args['texto'], args.get('tipo', 'nota'))
            return diario(args.get('sessao'), args.get('ultimas', 60))
        if op == 'historico':
            return historico(args.get('arquivo', ''), args.get('limite', 20))
        if op == 'rascunho':
            return rascunho(args.get('acao'), args.get('nome', ''), args.get('conteudo', ''), args.get('sessao', ''))
        raise ValueError('Operação desconhecida.')
    except (ValueError, OSError) as exc:
        return {'ok': False, 'mensagem': str(exc), 'operacao': op}
