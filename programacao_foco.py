"""Seleção conservadora de testes e recibos do atalho de programação."""
import os
import re
from pathlib import Path, PurePosixPath


# Relações que não aparecem como import (principalmente o frontend).
RELACOES = {
    'web/app.js': ('test_progress_ui.js', 'test_programacao_botao.js'),
    'web/estilo.css': ('test_progress_ui.js',),
    'interface_web.py': ('test_programacao_chat.py',),
    'navegador_interno.py': ('test_navegador_interno_controle.py', 'test_navegador_interno_fluxo.py'),
    'programacao_sessao.py': ('test_programacao_sessao.py', 'test_programacao_foco.py'),
    'programacao_preview.py': ('test_programacao_foco.py', 'test_gateway_janela_previa_ociosa.py'),
    'agenda_casa.py': ('test_agenda_casa.py', 'test_programacao_simulacao.py'),
}
PASTAS_TESTE = {'test', 'tests', 'testes', '__tests__'}
NOME_SEGURO = re.compile(r'[a-zA-Z0-9_./-]{1,240}')


def _eh_teste(rel):
    p = PurePosixPath(rel)
    return (p.suffix in {'.py', '.js', '.cjs'}
            and (p.name.startswith('test_') or '.test.' in p.name or p.name.endswith('_test.py'))
            and (p.suffix == '.py' or bool(PASTAS_TESTE.intersection(p.parts[:-1]))
                 or '.test.' in p.name))


def selecionar(workspace, arquivos, alterados, explicitos=None):
    raiz = Path(workspace).resolve()

    def elegivel(rel):
        x = PurePosixPath(rel)
        path = raiz / rel
        return (bool(NOME_SEGURO.fullmatch(rel)) and not x.is_absolute()
                and not any(p.startswith('.') for p in x.parts) and _eh_teste(rel)
                and path.resolve().is_relative_to(raiz) and path.is_file())

    testes = sorted(rel for rel in arquivos if elegivel(rel))
    if explicitos is not None:
        if not isinstance(explicitos, list) or not explicitos or any(not isinstance(t, str) or t not in testes for t in explicitos):
            raise ValueError('Indique arquivos de teste existentes na cópia, com caminhos relativos.')
        if len(explicitos) > 20:
            raise ValueError('Escolha no máximo 20 arquivos de teste por execução focada.')
        return sorted(set(explicitos)), []
    alvos, sem_cobertura = set(), []
    for rel in sorted(alterados):
        p = PurePosixPath(rel)
        relacionados = {t for t in testes if t == rel or PurePosixPath(t).name in RELACOES.get(rel, ())}
        if p.suffix in {'.py', '.js', '.cjs'} and not _eh_teste(rel):
            nomes = {f'test_{p.stem}', f'{p.stem}_test', f'{p.stem}.test'}
            relacionados.update(t for t in testes if PurePosixPath(t).stem in nomes)
        alvos.update(relacionados)
        if not relacionados:
            sem_cobertura.append(rel)
    if not alvos:
        raise ValueError('Não encontrei testes relacionados. Indique os arquivos de teste explicitamente; não rodei a suíte inteira.')
    if len(alvos) > 20:
        raise ValueError('A seleção passou de 20 arquivos. Escolha explicitamente os testes prioritários.')
    return sorted(alvos), sem_cobertura


def comando(alvos):
    python = [p for p in alvos if p.endswith('.py')]
    javascript = [p for p in alvos if not p.endswith('.py')]
    # Scripts JS não precisam de node:test. O plugin do pytest rejeita uma
    # coleta sem nenhum teste executado, sem depender do texto do terminal.
    runtime = 'python' if os.name == 'nt' else 'python3'
    code = 'import sys, subprocess; '
    if python:
        argv = ['-m', 'pytest', '-q', '-x', '-rs', '-p', 'no:cacheprovider', '--tb=short', '--', *python]
        code += ("import pytest; passed = []; "
                 "hook = type('Foco', (), {'pytest_runtest_logreport': lambda self, report: passed.append(True) if report.when == 'call' and report.passed else None})(); "
                 f'r = pytest.main({argv[2:]!r}, plugins=[hook]); '
                 "sys.exit(r) if r else None; print('ERROR nenhum teste Python passou') if not passed else None; sys.exit(5) if not passed else None; ")
    comandos_js = [['node', './' + p] for p in javascript]
    code += f'sys.exit(next((r for cmd in {comandos_js!r} if (r:=subprocess.call(cmd))),0))'
    return f'{runtime} -X utf8 -c "{code}"'


def primeira_falha(saida):
    linhas = [line.strip() for line in str(saida or '').splitlines() if line.strip()]
    for padrao in (r'^(FAILED|ERROR)\s+\S', r'^E\s+\S', r'^(?:AssertionError|Error|TypeError|ReferenceError|SyntaxError|ModuleNotFoundError|OSError)\b'):
        for i, linha in enumerate(linhas):
            if re.search(padrao, linha):
                if linha.startswith('E ') and i and re.search(r'\.py:\d+:', linhas[i - 1]):
                    return f'{linhas[i - 1]} — {linha[1:].strip()}'[:360]
                return linha[:360]
    return linhas[-1][:360] if linhas else ''
