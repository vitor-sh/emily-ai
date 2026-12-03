"""Limpeza das cópias de programação da Emily.

Cada tarefa de programação cria uma cópia inteira do projeto (às vezes mais de
1 GB por causa do build do APK). Sem limpeza elas encheram o disco (19/10).

Regras:
- As MANTER sessões mais recentes ficam intactas.
- Sessão aplicada há mais de APLICADA_H horas: apaga workspace/originals/dados-teste,
  mas guarda session.json, applied-backup e apply-journal.json, então o desfazer
  continua funcionando.
- Sessão nunca aplicada, parada há mais de ABANDONADA_H horas: apaga inteira.
- Sessão com teste, prévia ou publicação rodando nunca é tocada.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path

import programacao_metadados as metadados

MANTER = 5
APLICADA_H = 24
ABANDONADA_H = 72
_SUBPASTAS_PESADAS = ('workspace', 'originals', 'dados-teste')


def _store() -> Path:
    if os.getenv('EMILY_PROGRAMACAO_PREVIA') == '1' and os.getenv('EMILY_DATA_DIR'):
        return Path(os.environ['EMILY_DATA_DIR']) / 'programacao'
    return Path.home() / '.local/share/emily/programacao'


def _ativa(pasta: Path, sessao: dict) -> bool:
    ids = list(sessao.get('jobs', []))
    if sessao.get('publicacao'):
        ids.append(sessao['publicacao'])
    for jid in ids:
        try:
            estado = json.loads((pasta / f'{jid}.json').read_text()).get('estado')
        except (OSError, ValueError):
            continue
        if estado in ('iniciando', 'executando'):
            return True
    return False


def limpar(store: Path | None = None, agora: float | None = None, simular: bool = False) -> dict:
    """Roda a limpeza e devolve quantas sessões foram podadas e apagadas."""
    store = Path(store) if store else _store()
    agora = time.time() if agora is None else agora
    if not store.is_dir():
        return dict(podadas=0, apagadas=0, total=0)
    pastas = [p for p in store.iterdir() if p.is_dir() and (p / 'session.json').is_file()]
    pastas.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    podadas = apagadas = 0
    for pasta in pastas[MANTER:]:
        try:
            # Arquivos exagerados não entram na limpeza automática: preservar é
            # preferível a apagar uma sessão sem conhecer seus trabalhos ativos.
            sessao = metadados.ler_json(pasta / 'session.json')
        except (OSError, ValueError):
            continue
        if _ativa(pasta, sessao):
            continue
        idade_h = (agora - pasta.stat().st_mtime) / 3600
        # Sessão reaproveitada (programacao_sessao) guarda os ciclos aplicados em
        # 'ciclos': conta como aplicada, para o desfazer não sumir junto.
        if sessao.get('aplicacao') or sessao.get('ciclos'):
            if idade_h < APLICADA_H or not any((pasta / s).exists() for s in _SUBPASTAS_PESADAS):
                continue
            if not simular:
                for sub in _SUBPASTAS_PESADAS:
                    shutil.rmtree(pasta / sub, ignore_errors=True)
                sessao['limpo'] = agora
                tmp = pasta / 'session.json.tmp'
                tmp.write_text(json.dumps(sessao, ensure_ascii=False))
                os.replace(tmp, pasta / 'session.json')
            podadas += 1
        elif idade_h >= ABANDONADA_H:
            if not simular:
                shutil.rmtree(pasta, ignore_errors=True)
            apagadas += 1
    return dict(podadas=podadas, apagadas=apagadas, total=len(pastas))


def iniciar_em_segundo_plano(atraso_s: float = 120.0) -> None:
    """Agenda a limpeza pouco depois da inicialização, sem atrasar a Emily."""
    def _rodar():
        time.sleep(atraso_s)
        try:
            limpar()
        except Exception:
            pass
    threading.Thread(target=_rodar, name='limpeza-programacao', daemon=True).start()
