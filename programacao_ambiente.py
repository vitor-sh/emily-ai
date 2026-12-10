"""Dependências de testes da Emily, compartilhadas sem alterar a cópia de fontes."""
from fnmatch import fnmatchcase
import hashlib
import http.client
from itertools import islice
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit


def pasta_local(caminho: str) -> Path:
    texto = os.path.expandvars(os.path.expanduser(str(caminho or "").strip()))
    alvo = Path(texto)
    if not texto or not alvo.is_absolute():
        raise ValueError("Informe o caminho completo da pasta de trabalho.")
    alvo = alvo.resolve()
    if not alvo.is_dir():
        raise ValueError(f"A pasta de trabalho não existe: {alvo}")
    return alvo


def inspecionar_projeto(caminho: str) -> dict:
    """Mapa curto do projeto explicitamente selecionado no computador."""
    from pontos_restauracao import raiz_git

    alvo = Path(os.path.expandvars(os.path.expanduser(str(caminho or "").strip())))
    pasta = pasta_local(str(alvo.parent if alvo.is_absolute() and alvo.is_file() else alvo))
    repo = raiz_git(pasta)
    raiz = repo.resolve() if repo else pasta
    # Em links/junções, só leia arquivos que realmente estão no projeto.
    def arquivo_local(candidato):
        try:
            return candidato.is_file() and candidato.resolve().is_relative_to(raiz)
        except (OSError, RuntimeError):
            return False

    guias = []
    escopos = [raiz, *reversed([pai for pai in pasta.parents if pai != raiz and pai.is_relative_to(raiz)])]
    if pasta != raiz:
        escopos.append(pasta)
    for escopo in escopos:
        nomes = ("AGENTS.override.md", "AGENTS.md")
        arquivo = next((escopo / nome for nome in nomes if arquivo_local(escopo / nome)), None)
        if arquivo is None:
            continue
        guia = {"arquivo": str(arquivo), "escopo": str(escopo)}
        guias.append(guia)
        # A raiz e o escopo do alvo entram no contexto. Guias intermediários e
        # arquivos maiores continuam acessíveis pela leitura paginada.
        if escopo in (raiz, pasta):
            try:
                with arquivo.open("rb") as fp:
                    bruto = fp.read(3001)
                guia["texto"] = bruto[:3000].decode("utf-8-sig", errors="replace")
                guia["truncado"] = len(bruto) > 3000
            except OSError:
                guia["aviso"] = "Use ler_arquivo para tentar a leitura diretamente."

    nomes_projeto = (
        "README.md", "CONTRIBUTING.md", "pyproject.toml", "pytest.ini", "tox.ini",
        "requirements.txt", "uv.lock", "package.json", "package-lock.json",
        "pnpm-lock.yaml", "yarn.lock", "bun.lock", "Cargo.toml", "go.mod",
        "Makefile", "CMakeLists.txt", "pom.xml", "build.gradle", "build.gradle.kts",
        "gradlew", "gradlew.bat", "global.json",
    )
    pastas = dict.fromkeys((raiz, pasta))
    arquivos = [str(d / nome) for d in pastas for nome in nomes_projeto if arquivo_local(d / nome)]
    ferramentas = ("git", "rg", "python", "py", "uv", "node", "npm", "pnpm", "yarn",
                   "bun", "cargo", "go", "dotnet", "java", "mvn", "cmake")
    dados = {
        "raiz": str(raiz), "pasta": str(pasta), "git": bool(repo),
        "shell": "PowerShell" if os.name == "nt" else "Bash",
        "comandos_disponiveis": [nome for nome in ferramentas if shutil.which(nome)],
        "guias": guias, "manifestos_e_documentos": arquivos,
    }
    try:
        with os.scandir(pasta) as entradas:
            visiveis = list(islice((entrada for entrada in entradas
                                     if not entrada.name.startswith(".")
                                     and entrada.name not in {"node_modules", "__pycache__"}), 41))
        dados["entradas"] = sorted(entrada.name + ("/" if entrada.is_dir(follow_symlinks=False) else "")
                                   for entrada in visiveis[:40])
        dados["entradas_truncadas"] = len(visiveis) > 40
    except OSError:
        pass
    if repo:
        try:
            estado = subprocess.run(
                ["git", "-c", "core.fsmonitor=false", "status", "--porcelain=v1",
                 "--branch", "--untracked-files=no"], cwd=raiz, capture_output=True,
                env=os.environ | {"GIT_OPTIONAL_LOCKS": "0"}, timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if estado.returncode == 0:
                linhas = estado.stdout.decode("utf-8", errors="replace").splitlines()
                dados["git_estado"] = {"ramo": linhas[0] if linhas else "",
                                       "alteracoes_rastreadas": linhas[1:16],
                                       "total_alteracoes_rastreadas": max(0, len(linhas) - 1)}
        except (OSError, subprocess.SubprocessError):
            pass
    return dados


def buscar_no_projeto(pasta: str, texto: str, padrao: str = "", distinguir_maiusculas=False,
                     inicio=0, limite=30) -> dict:
    """Busca literal paginada, sem depender de sintaxe do shell ou de rg."""
    raiz = pasta_local(pasta)
    if not isinstance(texto, str) or not texto.strip() or len(texto) > 500 or "\n" in texto:
        raise ValueError("Use um trecho de texto de uma linha, com até 500 caracteres.")
    inicio = max(0, int(inicio))
    limite = max(1, min(60, int(limite)))
    max_arquivos = 5000
    ignorados = {".git", "node_modules", "__pycache__", "dist", "build", "vendor", ".venv"}

    def permitido(relativo):
        return not any(parte.startswith(".") or parte in ignorados for parte in relativo.parts)

    def caminhos():
        if shutil.which("git"):
            try:
                git = subprocess.run(
                    ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "."],
                    cwd=raiz, capture_output=True, timeout=4,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if git.returncode == 0:
                    yield from map(Path, sorted(set(os.fsdecode(git.stdout).split("\0")) - {""}))
                    return
            except (OSError, subprocess.SubprocessError):
                pass
        for pasta_atual, pastas, arquivos in os.walk(raiz):
            pasta_atual = Path(pasta_atual)
            pastas[:] = sorted(nome for nome in pastas if permitido(Path(nome))
                               and not getattr(pasta_atual / nome, "is_junction", lambda: False)())
            for nome in sorted(arquivos):
                yield (pasta_atual / nome).relative_to(raiz)

    alvo = texto if distinguir_maiusculas else texto.casefold()
    prazo = time.monotonic() + 5
    achados = []
    vistos = 0
    parcial = False
    for numero_arquivo, relativo in enumerate(caminhos()):
        if numero_arquivo >= max_arquivos or time.monotonic() >= prazo:
            parcial = True
            break
        if not permitido(relativo):
            continue
        nome = relativo.as_posix()
        if padrao and not (fnmatchcase(nome, padrao) or fnmatchcase(relativo.name, padrao)):
            continue
        arquivo = raiz / relativo
        try:
            # Repositórios também podem versionar links. Nunca siga o alvo.
            real = arquivo.resolve()
            if (os.path.normcase(str(real)) != os.path.normcase(str(arquivo))
                    or not real.is_relative_to(raiz) or not real.is_file()):
                continue
            with real.open("rb") as fp:
                dados = fp.read(512 * 1024 + 1)
        except (OSError, RuntimeError):
            continue
        if len(dados) > 512 * 1024 or b"\0" in dados:
            continue
        for linha, conteudo in enumerate(dados.decode("utf-8-sig", errors="replace").splitlines(), 1):
            comparavel = conteudo if distinguir_maiusculas else conteudo.casefold()
            coluna = comparavel.find(alvo)
            if coluna < 0:
                continue
            vistos += 1
            if vistos <= inicio:
                continue
            if len(achados) == limite:
                return {"pasta": str(raiz), "resultados": achados, "proximo": inicio + limite}
            de = max(0, coluna - 65)
            achados.append({"arquivo": nome, "linha": linha, "trecho": conteudo[de:de + 240]})
    resultado = {"pasta": str(raiz), "resultados": achados, "proximo": None}
    if parcial:
        resultado["parcial"] = True
        resultado["orientacao"] = "Restrinja a busca a uma subpasta ou use o filtro de arquivo."
    return resultado


def preparar_node(job, job_path, env, out):
    if job.get('finalidade') not in {'teste','comando'} or not re.search(r'\bnode(?:\.exe)?(?:[\s\"\']|$)', job['comando']):
        return
    assets = Path(__file__).parent / 'assets/programacao-node'
    # Só o ambiente da Emily usa esse conjunto. Projetos externos mantêm o
    # próprio manifesto e as próprias dependências.
    if not (Path(job['pasta']) / 'testes/test_waiting_indicator.js').is_file():
        return
    lock = (assets / 'package-lock.json').read_bytes()
    runtime = job_path.parent.parent / '_runtime-node' / hashlib.sha256(lock).hexdigest()[:16]
    ready = runtime / '.ready'
    if ready.exists() and not (runtime/'node_modules/jsdom/package.json').is_file():ready.unlink()
    if not ready.is_file():
        npm = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
        if not npm:
            raise RuntimeError('Os testes JavaScript precisam de Node.js/npm. Instale o runtime; o código não foi aplicado.')
        runtime.parent.mkdir(parents=True, exist_ok=True)
        guard = runtime.with_suffix('.lock')
        deadline = time.monotonic() + 150
        owned = False
        while True:
            try:
                guard.mkdir()
                owned = True
                break
            except FileExistsError:
                if ready.is_file(): break
                if time.time()-guard.stat().st_mtime > 180:
                    try: guard.rmdir()
                    except OSError: pass
                if time.monotonic() > deadline:
                    raise RuntimeError('A preparação das dependências continua ocupada; consulte o trabalho antes de repetir o teste.')
                time.sleep(.2)
        if not ready.is_file():
            try:
                with tempfile.TemporaryDirectory(dir=runtime.parent, prefix='preparando-') as temporary:
                    staging = Path(temporary)
                    for name in ('package.json', 'package-lock.json'):
                        shutil.copy2(assets/name, staging/name)
                    out.write('Preparando dependências dos testes JavaScript…\n'.encode()); out.flush()
                    subprocess.run([npm, 'ci', '--ignore-scripts', '--no-audit', '--no-fund'],
                                   cwd=staging, env=env, stdout=out, stderr=subprocess.STDOUT,
                                   timeout=120, check=True)
                    (staging/'.ready').write_text('Dependências do lockfile instaladas.\n')
                    if runtime.exists(): shutil.rmtree(runtime)
                    shutil.copytree(staging, runtime)
            finally:
                if owned: guard.rmdir()
        elif owned:
            guard.rmdir()
    modules = str(runtime/'node_modules')
    env['NODE_PATH'] = modules + (os.pathsep+env['NODE_PATH'] if env.get('NODE_PATH') else '')


SCRIPTS_AUXILIARES = ('programacao_worker.py', 'programacao_preview.py',
                      'programacao_deploy.py', 'programacao_metadados.py', 'programacao_ambiente.py')


def saude(py, browser, pasta_scripts=None):
    """Checagem rápida do ambiente: diz o que está quebrado antes do primeiro teste.

    Em 17/10 o executor caiu sem aviso porque faltava um script no pacote;
    aqui isso aparece já na consulta do ambiente, com o que fazer.
    """
    pasta = Path(pasta_scripts) if pasta_scripts else Path(__file__).resolve().parent
    problemas = []
    faltando = [n for n in SCRIPTS_AUXILIARES if not (pasta / n).is_file()]
    if faltando:
        problemas.append({'item': 'scripts', 'faltando': faltando,
                          'como_resolver': 'Recompile a Emily (os builds incluem os scripts) ou copie-os do projeto para ' + str(pasta)})
    if not py.get('versao'):
        problemas.append({'item': 'python', 'como_resolver': 'Instale o Python 3 e deixe python3 no PATH.'})
    else:
        sem = [n for n in ('pytest', 'playwright') if not py.get('pacotes', {}).get(n)]
        if sem:
            problemas.append({'item': 'pacotes_python', 'faltando': sem,
                              'como_resolver': 'python3 -m pip install --user ' + ' '.join(sem)})
    if not browser:
        problemas.append({'item': 'navegador', 'como_resolver': 'python3 -m playwright install chromium'})
    return {'ok': not problemas, 'problemas': problemas}


def _cache_usuario():
    if os.name == 'nt' and os.environ.get('LOCALAPPDATA'):
        return Path(os.environ['LOCALAPPDATA']) / 'ms-playwright'
    return Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'ms-playwright'


def navegador_chromium(executavel_playwright=None):
    """Prefira a revisão do Playwright ativo, mesmo se o app exportou um cache antigo."""
    esperado = Path(executavel_playwright) if executavel_playwright else None
    configurado = os.getenv('PLAYWRIGHT_BROWSERS_PATH')
    local = os.getenv('LOCALAPPDATA')
    caches = [Path(configurado)] if configurado and configurado != '0' else []
    caches += [_cache_usuario(), Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / 'playwright-browsers']
    if local:
        caches.append(Path(local) / 'Emily/_internal/playwright-browsers')
    if esperado:
        alternativos = [esperado, *(cache.joinpath(*esperado.parts[-3:]) for cache in caches)]
        for candidato in alternativos:
            if candidato.is_file():
                return str(candidato)
    sistema = shutil.which('chromium') or shutil.which('google-chrome')
    if sistema:
        return sistema
    padroes = ('chromium-*/chrome-linux64/chrome', 'chromium-*/chrome-linux/chrome',
               'chromium-*/chrome-win*/chrome.exe', 'chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium')
    for cache in caches:
        candidatos = [p for padrao in padroes for p in cache.glob(padrao) if p.is_file()]
        if candidatos:
            def revisao(p):
                return int(p.relative_to(cache).parts[0].removeprefix('chromium-')) if p.relative_to(cache).parts[0].removeprefix('chromium-').isdigit() else 0
            return str(max(candidatos, key=revisao))
    return None


def origem_previa(url):
    parsed = urlsplit(url)
    if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port
            or parsed.username or parsed.password or parsed.path not in ('', '/')
            or parsed.query or parsed.fragment):
        raise ValueError('A operação só aceita o endereço local da prévia da sessão.')
    return parsed


def verificar_previa(preview):
    if not isinstance(preview, dict) or not preview.get('url'):
        return {'estado': 'nao_aberta'}
    conn = None
    try:
        parsed = origem_previa(preview['url'])
        conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=1.5)
        conn.request('HEAD', '/')
        response = conn.getresponse()
        return {'estado': 'respondendo' if response.status == 200 else 'erro_http',
                'codigo_http': response.status}
    except (OSError, ValueError, http.client.HTTPException) as exc:
        return {'estado': 'indisponivel', 'motivo': type(exc).__name__}
    finally:
        if conn is not None:
            conn.close()


def _versao_node(node):
    if node:
        try:
            r = subprocess.run([node, '--version'], capture_output=True, text=True, timeout=3)
            if r.returncode == 0:
                return r.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


def inspecionar(workspace, python_bin, preview=None):
    """Diagnóstico somente leitura; não importa o app nem lê suas credenciais."""
    import json
    script = """import importlib.util, json, sys
pacotes = {n: importlib.util.find_spec(n) is not None for n in ('pytest', 'playwright', 'PIL', 'tiktoken')}
info = dict(executavel=sys.executable, versao=sys.version.split()[0], pacotes=pacotes)
if pacotes['playwright']:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            info['chromium_esperado'] = pw.chromium.executable_path
    except Exception as exc:
        info['playwright_erro'] = type(exc).__name__
print(json.dumps(info))
"""
    try:
        result=subprocess.run([python_bin,'-c',script],capture_output=True,text=True,timeout=10)
        py=json.loads(result.stdout) if result.returncode==0 else {'executavel':python_bin,'disponivel':False}
    except (OSError,ValueError,subprocess.TimeoutExpired):py={'executavel':python_bin,'disponivel':False}
    browser = navegador_chromium(py.get('chromium_esperado'))
    verificacao = verificar_previa(preview)
    node = shutil.which('node')
    npm = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
    node_versao = _versao_node(node)
    health = saude(py, browser)
    if (Path(workspace, 'package.json').is_file() or Path(workspace, 'assets/programacao-node/package.json').is_file()) and not (npm and node_versao):
        health['problemas'].append({'item': 'node', 'como_resolver': 'Instale Node.js e npm no PATH para os testes JavaScript.'})
    if verificacao['estado'] in {'indisponivel', 'erro_http'}:
        health['problemas'].append({'item': 'previa', 'como_resolver': 'Reabra a prévia da sessão e confira novamente.'})
    health['ok'] = not health['problemas']
    return {'pasta':str(workspace),'python':py,
            'saude':health,
            'node':node,'node_versao':node_versao,'npm':npm,
            'navegador':browser,
            'previa':preview,'previa_verificacao':verificacao,
            'variaveis':['EMILY_PREVIEW_URL'] if verificacao['estado'] == 'respondendo' else [],
            'orientacao':'A pasta é a raiz da cópia. Use python -m pytest com arquivos relativos. Node recebe jsdom automaticamente em testes/comandos da Emily. Teste visual precisa de previa/abrir; sem prévia não existe EMILY_PREVIEW_URL. Se a falha for no mock/selector do teste, corrija o teste pelo comportamento real, sem mascarar defeitos da aplicação.'}


def diagnosticar(text,job):
    code=job.get('codigo_saida')
    category=job.get('motivo_interrupcao') or ('teste_falhou' if job.get('finalidade')=='teste' else 'comando_falhou')
    advice='Leia a saída real; não atribua falha de execução à autorização humana.'
    if any(x in text for x in ('Cannot find module','ModuleNotFoundError','Executable doesn\'t exist','No module named')):
        category='dependencia_ausente';advice='Confira ambiente e a dependência informada antes de editar código. O executor prepara jsdom da Emily automaticamente; outros projetos usam seu manifesto.'
    elif 'EMILY_PREVIEW_URL' in text and 'KeyError' in text:
        category='previa_ausente';advice='Abra previa/abrir nesta sessão e consulte ambiente. O endereço ativo é injetado tanto em comando quanto em teste; não invente a porta.'
    elif 'Timeout' in text and any(x in text for x in ('wait_for_selector','locator','Locator','wait_for_function')):
        category='espera_da_interface';advice='Confira se a ponte iniciou, qual tela está aberta, o seletor real e o estado visível/oculto. Não aumente o timeout sem investigar a condição que não foi satisfeita.'
    elif 'ReferenceError' in text:
        category='referencia_javascript';advice='Confira a pilha. Se o teste executa só recortes de app.js, verifique funções/globais omitidas pelo harness antes de alterar a aplicação. Se a referência falha na prévia real, trate como defeito da aplicação.'
    elif code==1 and re.match(r'^\s*rg\s',job.get('comando','')) and not text.strip():
        category='busca_sem_correspondencias';advice='rg retornou 1 porque não encontrou resultados. Isso não prova falha do aplicativo nem equivale a teste funcional aprovado.'
    return {'categoria':category,'precisa_confirmacao':False,'codigo_saida':code,'orientacao':advice}
