"""Recuperação tolerante de sessões e integração com o portão de engenharia.

O núcleo de programacao.py é protegido. Esta camada lê recibos persistentes,
trata incompatibilidades de versões e mantém a aplicação no fluxo normal do núcleo.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import programacao as p
import programacao_metadados as metadados

MAX_TRABALHOS = 500
MAX_CICLOS = 40
MAX_CONFERENCIAS = 30
RODANDO = {"iniciando", "executando"}
SCRIPTS_DA_FONTE = {'programacao_worker.py', 'programacao_deploy.py', 'programacao_preview.py'}


def script_da_fonte(nome, fallback):
    """Auxiliares rodam no Python externo: prefira a fonte oficial atualizada."""
    if nome in SCRIPTS_DA_FONTE:
        try:
            candidato = Path(p.root_source()) / nome
            if candidato.is_file():
                return candidato.resolve()
        except (ValueError, OSError):
            pass
    return fallback(nome)


class _CaminhoRecibo(type(Path())):
    def read_text(self, *args, **kwargs):
        # O worker troca o recibo atomicamente enquanto o núcleo consulta o
        # PID. No Windows uma abertura concorrente pode falhar por instantes.
        if os.name != 'nt' or not re.fullmatch(r'[a-f0-9]{32}\.json', self.name):
            return super().read_text(*args, **kwargs)
        for tentativa in range(10):
            try:
                return super().read_text(*args, **kwargs)
            except PermissionError as exc:
                if tentativa == 9 or getattr(exc, 'winerror', None) not in {None, 5, 32, 33}:
                    raise
                time.sleep(.05 * (tentativa + 1))


def _ler_job(folder: Path, jid, revisao="") -> dict | None:
    if not isinstance(jid, str) or not re.fullmatch(r"[a-f0-9]{8,64}", jid):
        return None
    caminho = folder / f"{jid}.json"
    try:
        if not caminho.is_file() or caminho.stat().st_size > 1024 * 1024:
            return None
        job = metadados.ler_json(caminho)
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(job, dict):
        return None
    # Recuperação de uma versão antiga que gravou apenas o estado interrompido.
    # Isso não transforma um trabalho antigo em ativo nem em teste válido.
    job.setdefault("id", jid)
    job.setdefault("estado", "interrompido")
    job.setdefault("finalidade", "")
    job.setdefault("revisao", "")
    job.setdefault("comando", "")
    if revisao and job.get("revisao") != revisao:
        return None
    return job


def jobs(folder: Path, data: dict) -> list[dict]:
    resultado = []
    for jid in data.get("jobs") or []:
        job = _ler_job(folder, jid)
        if job is not None:
            resultado.append(job)
    return resultado


def _validar_javascript(nome: str, bruto: bytes) -> None:
    """Não dependa de stdin no Windows, inclusive com o núcleo antigo embutido."""
    node = shutil.which('node')
    if not node:
        raise p.BloqueioProgramacao('Node.js é necessário para validar ' + nome + '.',
                                   'node_ausente', arquivo=nome, precisa_confirmacao=False,
                                   proxima_ferramenta='programacao_ambiente')
    with tempfile.TemporaryDirectory(prefix='emily-js-check-') as pasta:
        arquivo = Path(pasta) / ('validar' + Path(nome).suffix.lower())
        arquivo.write_text(bruto.decode('utf-8-sig'), encoding='utf-8', newline='')
        try:
            resultado = subprocess.run([node, '--check', str(arquivo)], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       encoding='utf-8', errors='replace', timeout=20,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise p.BloqueioProgramacao(
                'Não consegui concluir a checagem do Node em ' + nome + '. O original não foi alterado.',
                'node_validacao_indisponivel', arquivo=nome, causa=type(exc).__name__,
                precisa_confirmacao=False, proxima_ferramenta='programacao_ambiente') from exc
        if resultado.returncode:
            detalhe = resultado.stderr.replace(str(arquivo), nome).strip()[-1800:]
            raise p.BloqueioProgramacao('JavaScript inválido em ' + nome + ': ' + detalhe,
                                       'javascript_invalido', arquivo=nome, precisa_confirmacao=False)


def executor_universal(worker) -> Path:
    """Entrega o wrapper sem precisar conhecer a sessão antecipadamente.

    O núcleo protegido chama script(nome), sem receber a pasta da sessão. O
    wrapper usa o pai do recibo, que já é o diretório privado daquela sessão.
    """
    return _executor_compat(None, worker)


def _executor_compat(folder: Path | None, worker) -> Path:
    """Inicializa o worker antigo sem executar seu bloco __main__ duas vezes.

    O pacote já instalado pode ter um worker com gravação frágil. Importamos o
    arquivo confiável como módulo, trocamos somente a função de gravar recibo e
    chamamos run(). Assim a correção vale inclusive antes de o pacote reiniciar.
    """
    worker = Path(worker).resolve()
    modulo = Path(__file__).resolve().parent
    conteudo = f'''# Gerado pela Emily; fora do workspace e nunca aplicado ao projeto.
import importlib.util
from pathlib import Path
import sys

MODULO = Path({str(modulo)!r})
WORKER = Path({str(worker)!r})
for pasta in (str(WORKER.parent), str(MODULO)):
    if pasta not in sys.path:
        sys.path.insert(0, pasta)
import programacao_metadados as metadados
import json
import threading
import time
spec = importlib.util.spec_from_file_location("_emily_worker_compat", WORKER)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
worker.save = metadados.salvar_json
caminho = Path(sys.argv[1])
pedido = json.loads(caminho.read_text(encoding="utf-8"))
if pedido.get("cancelar"):
    pedido.update(estado="cancelado", fase="encerrado", finalizado=time.time(),
                  motivo_interrupcao="cancelamento_solicitado")
    worker.save(caminho, pedido)
else:
    # A preparação de Node do worker antigo pode demorar. O monitor só altera
    # o recibo deste trabalho; o processo filho ainda é encerrado pelo worker.
    import programacao_ambiente as ambiente
    preparar = ambiente.preparar_node
    def preparar_com_cancelamento(job, path, env, out):
        parar = threading.Event()
        def observar():
            while not parar.wait(.2):
                try:
                    if json.loads(path.read_text(encoding="utf-8")).get("cancelar"):
                        job.update(estado="cancelado", fase="encerrado",
                                   finalizado=time.time(),
                                   motivo_interrupcao="cancelamento_solicitado")
                        worker.save(path, job)
                        return
                except (OSError, ValueError):
                    return
        monitor = threading.Thread(target=observar, daemon=True)
        monitor.start()
        try:
            return preparar(job, path, env, out)
        finally:
            parar.set()
            monitor.join(timeout=1)
    ambiente.preparar_node = preparar_com_cancelamento
    popen_original = worker.subprocess.Popen
    def popen_se_nao_cancelado(*args, **kwargs):
        atual = json.loads(caminho.read_text(encoding="utf-8"))
        if atual.get("cancelar") or atual.get("estado") == "cancelado":
            class ProcessoCancelado:
                pid = 0
                returncode = -15
                def poll(self): return self.returncode
                def wait(self, timeout=None): return self.returncode
            return ProcessoCancelado()
        return popen_original(*args, **kwargs)
    worker.subprocess.Popen = popen_se_nao_cancelado
    worker.run(caminho)
'''
    if folder is None:
        import tempfile
        folder = Path(tempfile.gettempdir()) / "emily-programacao-compat"
    folder.mkdir(parents=True, exist_ok=True)
    destino = folder / f".executor-{p.digest(conteudo.encode('utf-8'))[:16]}.py"
    if not destino.is_file() or destino.read_text(encoding="utf-8") != conteudo:
        destino.write_text(conteudo, encoding="utf-8", newline="\n")
    return destino


@contextmanager
def compatibilidade_nucleo(folder: Path, data: dict, preservar_jobs=()):
    """Limita a compatibilidade ao núcleo de programação, sem trocar JSON global.

    Versões antigas deixaram recibos mínimos/corrompidos. O núcleo protegido
    assume todos os campos presentes e sobrescreve o recibo ao consultar um
    processo morto; aqui ele recebe uma cópia normalizada e grava somente se
    esse recibo específico ainda não mudou no disco.
    """
    import programacao as nucleo
    loads_original = nucleo.json.loads
    save_original = nucleo.save
    jobs_original = nucleo.job_start
    status_original = nucleo.status
    worker_original = nucleo.script
    validate_original = nucleo.validate

    def validate(nome, bruto):
        if Path(nome).suffix.lower() in {'.js', '.cjs', '.mjs'}:
            return _validar_javascript(nome, bruto)
        return validate_original(nome, bruto)

    def loads(texto, *args, **kwargs):
        try:
            valor = loads_original(texto, *args, **kwargs)
        except json.JSONDecodeError:
            # Um recibo antigo truncado não pode impedir novos trabalhos nem
            # virar aprovação. O arquivo original continua preservado.
            valor = {"id": "", "estado": "interrompido", "finalidade": "",
                     "revisao": "", "comando": "", "criado": time.time(),
                     "erro": "Recibo antigo ilegível; arquivo preservado."}
        if isinstance(valor, dict) and "estado" in valor and (
                "finalidade" in valor or "comando" in valor or "revisao" in valor
                or set(valor).issubset({"id", "estado", "worker_pid", "criado", "erro"})):
            valor.setdefault("id", "")
            valor.setdefault("finalidade", "")
            valor.setdefault("revisao", "")
            valor.setdefault("comando", "")
            valor.setdefault("criado", time.time())
        return valor

    def save(caminho, dados):
        caminho = Path(caminho)
        if caminho.parent == folder and caminho.suffix == ".json" and caminho.stem != "session":
            # Preserve o que já estava no disco antes de o núcleo montar seu
            # diagnóstico; outra consulta não pode descartar esse marcador.
            atual = _ler_job(folder, caminho.stem)
            # A checagem de PID e o replace não são uma transação única. Se o
            # worker estava no último save, tente reler antes de desistir; só
            # grave interrupção sobre o recibo que foi efetivamente observado.
            if isinstance(dados, dict) and dados.get("estado") == "interrompido":
                for _ in range(5):
                    if atual and (atual.get("fase") == "encerrado"
                                  or atual.get("estado") not in RODANDO):
                        return
                    if atual != dados:
                        return
                    time.sleep(.1)
                    atual = _ler_job(folder, caminho.stem)
        if caminho == folder / "session.json" and preservar_jobs and isinstance(dados, dict):
            # p.apply recebe somente recibos legíveis. Os IDs de arquivos antigos
            # continuam no índice mesmo se houver interrupção no meio da gravação.
            dados = dict(dados)
            dados["jobs"] = list(dict.fromkeys([*dados.get("jobs", []), *preservar_jobs]))
        return metadados.salvar_json(caminho, dados)

    def worker(nome):
        if nome == "programacao_worker.py":
            # O resolver global já pode devolver um adaptador universal.
            # Resolva o script original para iniciar apenas um adaptador,
            # com as dependências do worker encontradas ao lado do script.
            resolver = getattr(worker_original, "__wrapped__", worker_original)
            return _executor_compat(folder, script_da_fonte(nome, resolver))
        return worker_original(nome)

    def job_start(pasta, dados, comando, finalidade, **kwargs):
        # Resolve o inicializador antes de job_start, inclusive para o script
        # de publicação, sem alterar a assinatura usada pelos testes existentes.
        worker("programacao_worker.py")
        return jobs_original(_CaminhoRecibo(pasta), dados, comando, finalidade, **kwargs)

    def status_job(pasta, dados, *args, **kwargs):
        return status_original(_CaminhoRecibo(pasta), dados, *args, **kwargs)

    nucleo.json.loads = loads
    nucleo.save = save
    nucleo.job_start = job_start
    nucleo.status = status_job
    nucleo.script = worker
    nucleo.validate = validate
    try:
        yield
    finally:
        nucleo.json.loads = loads_original
        nucleo.save = save_original
        nucleo.job_start = jobs_original
        nucleo.status = status_original
        nucleo.script = worker_original
        nucleo.validate = validate_original


def status(folder: Path, data: dict, jid: str):
    if not jid:
        if data.get("publicacao"):
            publicacao = p.status(folder, data, data["publicacao"])
            if publicacao["estado"] not in RODANDO:
                data["estado"] = "publicado" if publicacao["estado"] == "concluido" else "falha_publicacao"
                p.save(folder / "session.json", data)
        rev = p.revision(folder, data)
        validacoes = []
        trabalhos_ativos = []
        for job in jobs(folder, data):
            if job.get("estado") in RODANDO:
                # O recibo em disco pode continuar como executando após
                # a morte do worker; confirme com a mesma checagem individual.
                atual = p.status(folder, data, job["id"])
                if atual.get("estado") in RODANDO:
                    trabalhos_ativos.append({"id": job["id"], "estado": atual["estado"]})
            if (job.get("finalidade") == "teste" and job.get("estado") == "concluido"
                    and job.get("revisao") == rev):
                validacoes.append(dict(
                    trabalho=job["id"], comando=str(job.get("comando") or "")[:1000],
                    codigo_saida=job.get("codigo_saida"), finalizado=job.get("finalizado"),
                    android_compilacao=bool(job.get("android_compilacao")),
                ))
        return dict(
            ok=True, previa=data.get("previa"), revisao_atual=rev,
            testes_aprovados=validacoes,
            conferencias_visuais=[
                dict(v, analise=str(v.get("analise") or "")[:1200],
                     analise_resumida=len(str(v.get("analise") or "")) > 1200)
                for v in data.get("conferencias_visuais") or []
                if isinstance(v, dict) and v.get("revisao") == rev
            ],
            publicacao=(p.status(folder, data, data["publicacao"])
                        if data.get("publicacao") else None),
            sessao=data["id"], objetivo=data.get("objetivo"), projeto=data.get("projeto"),
            estado=data.get("estado"), pasta=str(folder / "workspace"),
            alterados=list(p.changed(folder, data)), trabalhos=list(data.get("jobs") or []),
            trabalhos_ativos=trabalhos_ativos,
            eventos=list(data.get("eventos") or [])[-20:], aplicacao=data.get("aplicacao"),
            ciclos=[dict(numero=c.get("numero"), objetivo=str(c.get("objetivo") or "")[:200],
                         arquivos=(c.get("aplicacao") or {}).get("arquivos", []),
                         estado_final=c.get("estado_final"))
                    for c in (data.get("ciclos") or [])[-5:] if isinstance(c, dict)],
        )
    if jid not in (data.get("jobs") or []):
        raise ValueError("Trabalho não pertence a esta sessão.")
    with compatibilidade_nucleo(folder, data):
        resultado = p.status(folder, data, jid)
        # O processo pode ter concluído depois da checagem de PID e ainda estar
        # gravando seu JSON final. Aguarde esse instante em vez de relatar um
        # falso crash; recibos terminais nunca são reclassificados como aprovados.
        fim = time.monotonic() + 3
        while (resultado.get("estado") == "interrompido" and time.monotonic() < fim):
            # Lê os bytes sem acionar novamente um interceptador de json.loads
            # usado para simular a escrita do worker no meio da consulta.
            try:
                atual = json.loads(metadados.decodificar_texto(folder / f"{jid}.json"))
            except (OSError, ValueError, TypeError):
                atual = _ler_job(folder, jid)
            # Um recibo mínimo de uma versão antiga pode não ter "fase". O
            # estado terminal é suficiente para reler, sem transformar o recibo.
            if atual and (atual.get("fase") == "encerrado"
                          or atual.get("estado") not in RODANDO | {"interrompido"}):
                resultado = p.status(folder, data, jid)
                # O núcleo antigo constrói a resposta com o objeto lido antes
                # da corrida. O recibo terminal atual é a evidência mais nova.
                try:
                    atualizado = json.loads(metadados.decodificar_texto(folder / f"{jid}.json"))
                except (OSError, ValueError, TypeError):
                    atualizado = _ler_job(folder, jid)
                if atualizado and atualizado.get("estado") not in RODANDO | {"interrompido"}:
                    estado = atualizado["estado"]
                    resultado.update(ok=estado not in {"falhou", "cancelado", "interrompido"},
                                     estado=estado, fase=atualizado.get("fase"),
                                     ambiente=atualizado.get("ambiente"),
                                     codigo_saida=atualizado.get("codigo_saida"),
                                     erro=atualizado.get("erro"),
                                     diagnostico=atualizado.get("diagnostico"),
                                     mensagem="Confira a saída e o comportamento antes de anunciar sucesso.")
                    break
            time.sleep(.1)
        # A decisão da conversa precisa distinguir um teste aprovado de um
    # comando comum encerrado. Esses dados vêm do mesmo recibo do worker.
    recibo = _ler_job(folder, jid) or {}
    resultado.update({campo: recibo[campo] for campo in ("finalidade", "comando", "revisao")
                      if campo in recibo})
    return resultado


def aguardar_status(folder: Path, data: dict, args: dict, interromper_espera=None) -> dict:
    jid = str(args.get("trabalho") or "")
    espera = min(30, max(0, float(args.get("aguardar_segundos", 15 if jid else 0))))
    fim = time.monotonic() + espera
    resultado = status(folder, data, jid)
    # Quando cancelar já gravou o pedido, dê ao worker a chance de encerrar
    # e confirmar o estado terminal dentro da espera solicitada.
    cancelamento = bool(jid and (
        (folder / f"{jid}.cancel").is_file() or (_ler_job(folder, jid) or {}).get("cancelar")))
    if cancelamento:
        espera = max(espera, 3)
        fim = time.monotonic() + espera
    while jid and resultado["estado"] in RODANDO and time.monotonic() < fim:
        if interromper_espera and interromper_espera():
            break
        time.sleep(.2)
        resultado = status(folder, data, jid)
    return resultado


def aplicar(folder: Path, data: dict) -> dict:
    if data.get("estado") == "desfeito":
        raise ValueError("Sessão desfeita; inicie outra para novas mudanças.")
    if data.get("aplicacao"):
        return dict(ok=True,
                    publicacao=(p.status(folder, data, data["publicacao"])
                                if data.get("publicacao") else None), **data["aplicacao"])
    # O núcleo protegido continua fazendo a aplicação completa, incluindo
    # publicação automática, backups e checagem de conflitos.
    changes = p.changed(folder, data)
    if not changes:
        raise ValueError("Nenhuma mudança preparada.")
    rev = p.revision(folder, data)
    testado = False
    for job in jobs(folder, data):
        if job.get("estado") in RODANDO:
            raise ValueError("Encerre os processos de prévia e aguarde os testes antes de aplicar.")
        testado |= (job.get("finalidade") == "teste" and job.get("estado") == "concluido"
                    and job.get("revisao") == rev)
    if not testado:
        raise p.BloqueioProgramacao(
            "Execute teste funcional com finalidade=teste na revisão atual antes de aplicar.",
            "teste_da_revisao_pendente", precisa_confirmacao=False,
            proxima_ferramenta="programacao_executar")
    legiveis = jobs(folder, data)
    ids_legiveis = {job["id"] for job in legiveis}
    preservar = [jid for jid in data.get("jobs", []) if jid not in ids_legiveis]
    # O núcleo protegido lê os recibos diretamente. Dê a ele apenas os que
    # foram decodificados; um JSON antigo quebrado não conta como teste nem
    # impede aplicar um teste novo válido. O índice e os arquivos são mantidos.
    dados_nucleo = dict(data, jobs=[job["id"] for job in legiveis])
    with compatibilidade_nucleo(folder, dados_nucleo, preservar_jobs=preservar):
        resultado = p.apply(folder, dados_nucleo)
    data.update({chave: valor for chave, valor in dados_nucleo.items() if chave != "jobs"})
    data["jobs"] = list(dict.fromkeys([*data.get("jobs", []), *dados_nucleo.get("jobs", [])]))
    p.save(folder / "session.json", data)
    return resultado


def _compactar_ciclos(ciclos) -> list:
    if not isinstance(ciclos, list):
        return []
    resultado = []
    for ciclo in ciclos[-MAX_CICLOS:]:
        if not isinstance(ciclo, dict):
            continue
        item = dict(ciclo)
        # Hashes e metadados de rebase continuam. Aplicações antigas não precisam
        # carregar mensagens, listas de trabalhos ou logs duplicados no session.json.
        for chave in ("aplicacao", "publicacao"):
            valor = item.get(chave)
            if isinstance(valor, dict):
                item[chave] = {k: v for k, v in valor.items()
                               if k in {"arquivos", "sessao", "commit", "estado", "trabalho"}}
        for chave in ("objetivo", "motivo", "estado_final"):
            if isinstance(item.get(chave), str):
                item[chave] = item[chave][:2000]
        resultado.append(item)
    return resultado


def limitar_sessao(dados: dict, folder: Path | None = None) -> dict:
    """Limita índices, sem perder trabalho vivo nem recibos no disco."""
    if not isinstance(dados, dict):
        return dados
    if isinstance(dados.get("jobs"), list):
        ids = list(dict.fromkeys(j for j in dados["jobs"] if isinstance(j, str)))
        if len(ids) > MAX_TRABALHOS:
            vivos = set()
            if folder is not None:
                vivos = {j["id"] for j in jobs(folder, dados) if j.get("estado") in RODANDO}
            recentes = [j for j in ids if j not in vivos][-MAX_TRABALHOS:]
            # Sempre preserva trabalho vivo, mesmo se ele for o mais antigo.
            dados["jobs"] = ([j for j in ids if j in vivos and j not in recentes]
                             + recentes)
    if isinstance(dados.get("ciclos"), list):
        dados["ciclos"] = _compactar_ciclos(dados["ciclos"])
    if isinstance(dados.get("conferencias_visuais"), list):
        dados["conferencias_visuais"] = dados["conferencias_visuais"][-MAX_CONFERENCIAS:]
    if isinstance(dados.get("objetivos_anteriores"), list):
        dados["objetivos_anteriores"] = [str(x)[:2000] for x in dados["objetivos_anteriores"][-20:]]
    if isinstance(dados.get("previa"), dict):
        dados["previa"] = {k: v for k, v in dados["previa"].items() if k in {"url", "trabalho"}}
    return dados


def salvar_json(caminho, dados):
    caminho = Path(caminho)
    if caminho.name == "session.json":
        dados = limitar_sessao(dados, caminho.parent)
    return metadados.salvar_json(caminho, dados)


def carregar_seguro(sid):
    if not isinstance(sid, str) or not re.fullmatch(r"[a-f0-9]{32}", sid):
        raise ValueError("Sessão inválida.")
    folder = p.STORE / sid
    caminho = folder / "session.json"
    if not caminho.is_file():
        raise ValueError("Sessão não encontrada; use listar para recuperar.")
    if caminho.stat().st_size > metadados.LIMITE_JSON:
        raise metadados.MetadadosExcedemLimite(caminho, caminho.stat().st_size)
    dados = metadados.ler_json(caminho)
    if not isinstance(dados, dict):
        raise ValueError("Metadados da sessão não são um objeto JSON.")
    for chave, padrao in (("jobs", []), ("eventos", []), ("ciclos", []),
                          ("conferencias_visuais", []), ("base", {})):
        valor = dados.setdefault(chave, padrao)
        if not isinstance(valor, type(padrao)):
            raise ValueError(f"Metadados inválidos no campo {chave}.")
    return folder, dados


def existe_localmente(sid: str) -> bool:
    return (isinstance(sid, str) and bool(re.fullmatch(r"[a-f0-9]{32}", sid))
            and (p.STORE / sid / "session.json").is_file())


def arquivos_em_sessoes(caminhos):
    """Vincula edições confirmadas por caminho à cópia de programação real."""
    store = p.STORE
    if not caminhos or not store.is_dir():
        return {}
    raiz = store.resolve()
    sessoes = {}
    for caminho in caminhos:
        if not isinstance(caminho, str):
            continue
        try:
            partes = Path(caminho).resolve().relative_to(raiz).parts
            if len(partes) < 3 or partes[1] != "workspace":
                continue
            sid = partes[0]
            if not existe_localmente(sid):
                continue
            relativo = Path(*partes[2:]).as_posix()
            p.safe(raiz / sid / "workspace", relativo)
        except (OSError, ValueError, RuntimeError):
            continue
        sessoes[caminho] = sid
    return sessoes


def ponto_de_retomada(sid):
    """Snapshot local da revisão e dos trabalhos, sem executar ações na cópia."""
    folder, data = carregar_seguro(sid)
    if not (folder / "workspace").is_dir():
        return None
    alterados = p.changed(folder, data)
    revisao = p.digest(json.dumps({"base": data["base"], "changes": alterados},
                                  sort_keys=True).encode())
    testes = [j for j in jobs(folder, data)
              if j.get("finalidade") == "teste" and j.get("revisao") == revisao]
    ativo = next((j["id"] for j in reversed(testes) if j.get("estado") in RODANDO), "")
    ultimo = testes[-1] if testes else {}
    aprovado = any(j.get("estado") == "concluido" and j.get("codigo_saida") == 0 for j in testes)
    falha = (ultimo.get("diagnostico") or ultimo.get("erro") or ultimo.get("estado")
             if ultimo.get("estado") in {"falhou", "interrompido", "cancelado"} else "")
    return {"revisao": revisao, "alterados": tuple(alterados)[:12], "trabalho": ativo,
            "validado": aprovado, "falha": str(falha or "")[:240],
            "aplicado": bool(data.get("aplicacao"))}


def tem_teste_aprovado(sid: str) -> bool:
    try:
        folder, data = carregar_seguro(sid)
        rev = p.revision(folder, data)
        return any(job.get("finalidade") == "teste" and job.get("estado") == "concluido"
                   and job.get("revisao") == rev and job.get("codigo_saida", 0) == 0
                   for job in jobs(folder, data))
    except (OSError, ValueError):
        return False


def sincronizar_turno(turno_id: str, op: str, data: dict, *, remoto: bool = False) -> None:
    """Vincula as evidências do executor à sessão que o turno realmente mudou."""
    sid = data.get("sessao") or data.get("id")
    if (not turno_id or not data.get("ok") or not isinstance(sid, str)
            or not re.fullmatch(r"[a-f0-9]{32}", sid)):
        return
    import trabalho_codigo
    t = trabalho_codigo.turno(turno_id)
    t.sessoes_programacao = list(dict.fromkeys([*t.sessoes_programacao, sid]))[-3:]
    t.sessao_programacao = sid
    if op in {"editar", "criar", "resolver"} or (op == "atualizar" and data.get("atualizados")):
        t.sessoes_com_edicao[sid] = remoto
        t.sessoes_remotas_testadas.discard(sid)
    elif op == "desfazer":
        t.sessoes_com_edicao.pop(sid, None)
        t.sessoes_remotas_testadas.discard(sid)
    elif remoto and op == "status" and "testes_aprovados" in data:
        if data["testes_aprovados"]:
            t.sessoes_remotas_testadas.add(sid)
        else:
            t.sessoes_remotas_testadas.discard(sid)


def restaurar_turno(turno_id: str, meta: dict) -> None:
    """Restaura o plano no processo novo; evidências aprovadas vêm da sessão."""
    if not turno_id or not isinstance(meta, dict):
        return
    try:
        import trabalho_codigo
        t = trabalho_codigo.turno(turno_id)
        sessoes = [s for s in meta.get("sessoes_programacao") or []
                   if isinstance(s, str) and re.fullmatch(r"[a-f0-9]{32}", s)]
        t.sessoes_programacao = sessoes[-3:]
        t.sessao_programacao = sessoes[-1] if sessoes else ""
        editadas = meta.get("sessoes_editadas")
        if isinstance(editadas, dict):
            t.sessoes_com_edicao.update({sid: remoto for sid, remoto in editadas.items()
                                        if re.fullmatch(r"[a-f0-9]{32}", sid)
                                        and isinstance(remoto, bool)})
        trabalho_codigo.restaurar_evidencia_local(turno_id, meta.get("evidencia_local"))
        if not t.plano:
            plano = [p for p in meta.get("plano") or [] if isinstance(p, dict)]
            t.plano = [dict(passo=str(p.get("passo") or "")[:200],
                            estado=p.get("estado") if p.get("estado") in
                            {"pendente", "em_andamento", "concluido"} else "pendente")
                       for p in plano if str(p.get("passo") or "").strip()][:20]
    except Exception:
        return


# O arquivo termina aqui: nenhuma instalação global fora de programacao_sessao.