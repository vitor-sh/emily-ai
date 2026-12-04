"""Atualização do pacote Windows por instalador completo publicado no gateway."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import requests

from emily_paths import arquivo_dados

_REPOSITORIO = "vitor-sh/emily-ai"
_RELEASES = f"https://api.github.com/repos/{_REPOSITORIO}/releases"
_TAG_WINDOWS = re.compile(r"windows-v(\d+\.\d+\.\d+)")
_TAMANHO_MAXIMO = 2 * 1024 ** 3


def _metadados_pacote() -> dict:
    raiz = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    try:
        dados = json.loads((raiz / "windows-release.json").read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def _token_releases() -> str:
    base = os.getenv("LOCALAPPDATA")
    if not base:
        return ""
    caminho = Path(base) / "Emily" / "github-releases.token"
    try:
        token = caminho.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9_]{1,255}", token):
        raise ValueError("O arquivo do token de leitura do GitHub está vazio ou inválido.")
    return token


def _release_windows(abrir) -> tuple[str, dict] | None:
    url = _RELEASES + "?" + urlencode({"per_page": 30})
    pedido = Request(url, headers={"Accept": "application/vnd.github+json"})
    token = _token_releases()
    if token:
        # A credencial só pode sair na consulta inicial à API oficial.
        # urllib não encaminha cabeçalhos unredirected a outros endereços.
        pedido.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with abrir(pedido, timeout=18) as resposta:
            releases = json.load(resposta)
    except HTTPError as erro:
        if erro.code in (403, 429) and erro.headers.get("X-RateLimit-Remaining") == "0":
            raise ValueError("O GitHub atingiu o limite de consultas. Aguarde a renovação da cota.") from None
        if token and erro.code in (401, 403):
            raise ValueError("O GitHub recusou o token de leitura das atualizações.") from None
        raise
    if not isinstance(releases, list):
        raise ValueError("lista de versões inválida")
    candidatas = []
    for release in releases:
        if release.get("draft") or release.get("prerelease"):
            continue
        tag = str(release.get("tag_name") or "")
        if not (achado := _TAG_WINDOWS.fullmatch(tag)):
            continue
        versao = achado.group(1)
        nome = f"Emily-Setup-{versao}.exe"
        url = f"https://github.com/{_REPOSITORIO}/releases/download/{tag}/{nome}"
        for asset in release.get("assets", []):
            if asset.get("name") != nome or asset.get("state") != "uploaded":
                continue
            if asset.get("browser_download_url") != url:
                raise ValueError("endereço inesperado do instalador")
            digest = str(asset.get("digest") or "")
            tamanho = asset.get("size")
            if (not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                    or type(tamanho) is not int or not 0 < tamanho <= _TAMANHO_MAXIMO):
                continue
            info = {"nome": nome, "url": url, "tamanho": tamanho, "sha256": digest[7:]}
            for chave, prefixo, extensao, limite in (
                ("indice", "Indice", "json", 16 * 1024 ** 2),
                ("pacote", "Arquivos", "bin", _TAMANHO_MAXIMO),
            ):
                nome_extra = f"Emily-{prefixo}-{versao}.{extensao}"
                url_extra = f"https://github.com/{_REPOSITORIO}/releases/download/{tag}/{nome_extra}"
                for extra in release.get("assets", []):
                    tamanho_extra = extra.get("size")
                    hash_extra = str(extra.get("digest", ""))
                    if (extra.get("name") == nome_extra and extra.get("state") == "uploaded"
                            and extra.get("browser_download_url") == url_extra
                            and type(tamanho_extra) is int and 0 < tamanho_extra <= limite
                            and re.fullmatch(r"sha256:[0-9a-f]{64}", hash_extra)):
                        info[chave] = {"url": url_extra, "tamanho": tamanho_extra, "sha256": hash_extra[7:]}
                        break
            candidatas.append((versao, info))
    return max(candidatas, key=lambda item: _versao(item[0]), default=None)


def consultar_github(abrir=urlopen) -> dict:
    atual = str(_metadados_pacote().get("version") or "")
    estado = {"em_pacote": True, "modo_windows": True, "origem_ok": False,
              "versao": atual, "versao_publicada": "", "quantos": 0}
    try:
        release = _release_windows(abrir)
        if release is None:
            raise ValueError("nenhum instalador Windows verificável")
        publicada, _ = release
        estado.update(origem_ok=True, versao_publicada=publicada,
                      quantos=int(_versao(publicada) > _versao(atual)))
    except ValueError as exc:
        estado["erro"] = str(exc)
    except (OSError, TypeError, AttributeError) as exc:
        estado["erro"] = f"Não consegui consultar as versões do GitHub ({type(exc).__name__})."
    return estado


def baixar_github(abrir=urlopen, progresso=None, incremental=False) -> Path | None:
    """Prepara um instalador verificável sem iniciar nem fechar a Emily."""
    release = _release_windows(abrir)
    atual = str(_metadados_pacote().get("version") or "")
    if release is None or _versao(release[0]) <= _versao(atual):
        return None
    versao, asset = release
    if incremental:
        if not {"indice", "pacote"} <= asset.keys():
            raise ValueError("Esta versão só oferece o instalador completo no GitHub.")
        import windows_patch
        return windows_patch.preparar(Path(sys.executable).resolve().parent, versao,
                                      asset["indice"], asset["pacote"], abrir,
                                      progresso or (lambda **estado: None))
    destino = arquivo_dados("updates") / asset["nome"]
    destino.parent.mkdir(parents=True, exist_ok=True)
    emitir = progresso or (lambda **estado: None)
    total = asset["tamanho"]
    try:
        if destino.stat().st_size == total:
            emitir(etapa="verificando_cache", baixado=total, total=total)
            with destino.open("rb") as cache:
                if hashlib.file_digest(cache, "sha256").hexdigest() == asset["sha256"]:
                    return destino
    except OSError:
        pass
    temporario = None
    try:
        digest = hashlib.sha256()
        baixado = 0
        emitir(etapa="baixando", baixado=0, total=total)
        pct_anterior = 0
        with abrir(asset["url"], timeout=60) as remoto:
            with tempfile.NamedTemporaryFile(dir=destino.parent, suffix=".download", delete=False) as saida:
                temporario = Path(saida.name)
                for bloco in iter(lambda: remoto.read(1024 * 1024), b""):
                    baixado += len(bloco)
                    if baixado > asset["tamanho"]:
                        raise ValueError("O download excedeu o tamanho publicado.")
                    digest.update(bloco)
                    saida.write(bloco)
                    pct = baixado * 100 // total
                    if pct != pct_anterior:
                        emitir(etapa="baixando", baixado=baixado, total=total)
                        pct_anterior = pct
        emitir(etapa="verificando", baixado=baixado, total=total)
        if baixado != asset["tamanho"] or digest.hexdigest() != asset["sha256"]:
            raise ValueError("O instalador baixado não passou na verificação de integridade.")
        os.replace(temporario, destino)
        return destino
    finally:
        if temporario is not None:
            temporario.unlink(missing_ok=True)


def _ambiente_windows_limpo() -> dict:
    nomes = {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "TEMP", "TMP",
             "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "SYSTEMDRIVE",
             "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
             "USERNAME", "USERDOMAIN", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS"}
    return {k: v for k, v in os.environ.items() if k.upper() in nomes}


def _lancador_ao_fechar(executavel: Path, log: Path, *, instalador: Path | None = None,
                       argumentos_setup=(), log_setup=None, termino_pid=None,
                       argumentos=(), mostrar_erros=True, helper: Path | None = None, patch: Path | None = None):
    log.parent.mkdir(parents=True, exist_ok=True)
    if helper is None:
        raiz = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent / "windows-build"))
        origem = raiz / "EmilyUpdateHelper.exe"
        if not origem.is_file():
            raise FileNotFoundError("O lançador de atualização não entrou na instalação.")
        # O instalador substitui _internal. O lançador precisa rodar fora dela.
        pasta = Path(tempfile.mkdtemp(prefix="emily-update-"))
        helper = pasta / origem.name
        shutil.copyfile(origem, helper)
    ambiente = _ambiente_windows_limpo()
    ambiente["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    ambiente["EMILY_INICIAR_OCULTA"] = "0"
    comando = [
        str(helper), str(os.getpid() if termino_pid is None else termino_pid),
        str(executavel), subprocess.list2cmdline(argumentos), str(log),
        str(instalador) if instalador else "", subprocess.list2cmdline(argumentos_setup),
        str(log_setup) if log_setup else "", "1" if mostrar_erros else "0",
    ]
    if patch is not None:
        comando.append(str(patch))
    return subprocess.Popen(comando, env=ambiente, cwd=helper.parent, close_fds=True)


def reiniciar_ao_fechar() -> None:
    _lancador_ao_fechar(Path(sys.executable).resolve(), arquivo_dados("updates") / "reinicio.log")


def aplicar_patch_ao_fechar(pasta: Path) -> None:
    _lancador_ao_fechar(Path(sys.executable).resolve(), arquivo_dados("updates") / "atualizacao.log",
                       patch=pasta)


def instalar_ao_fechar(instalador: Path) -> None:
    """Mostra a instalação, confere o código de saída e reabre a Emily."""
    executavel = Path(sys.executable).resolve()
    log_setup = instalador.with_suffix(".log")
    argumentos = [
        "/SP-", "/SILENT", "/NORESTART", "/CLOSEAPPLICATIONS", "/EMILYUPDATE=1",
        f"/DIR={executavel.parent}", f"/LOG={log_setup}",
    ]
    _lancador_ao_fechar(executavel, instalador.with_suffix(".atualizacao.log"),
                        instalador=instalador, argumentos_setup=argumentos, log_setup=log_setup)


def _config() -> dict:
    dados = _metadados_pacote()
    try:
        if dados and os.name == "nt":
            # A Oracle fica sempre ligada e guarda instalador e código do
            # Windows; o gateway do Fedora só serve de reserva quando a Oracle
            # não está configurada (com o Fedora desligado ele nem responde).
            from emily_remote import gateway_fedora, oracle_url
            origem = oracle_url() or gateway_fedora()
            if origem:
                dados["sync_url"] = origem
                dados["update_url"] = origem + "/windows/update"
        return dados
    except (OSError, ValueError):
        return {}


def _versao(valor: str) -> tuple[int, ...]:
    partes = str(valor).split(".")
    if not 2 <= len(partes) <= 4 or any(not p.isdigit() for p in partes):
        raise ValueError("versão inválida")
    return tuple(int(p) for p in partes)


def _token() -> str:
    if os.getenv("EMILY_PONTE_TOKEN"):
        return os.environ["EMILY_PONTE_TOKEN"]
    # Mesmo lugar que a sincronização usa: o .env fica do lado do Emily.exe
    # (onde o Vitor copia) ou dentro de _internal (build privado).
    try:
        from emily_remote import _token_gateway
        token = _token_gateway()
        if token:
            return token
    except Exception:  # noqa: BLE001
        pass
    from dotenv import dotenv_values
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return str(dotenv_values(base / ".env").get("EMILY_PONTE_TOKEN") or "")


def _windows_empacotado() -> bool:
    return os.name == "nt" and bool(getattr(sys, "frozen", False))


def consultar(sessao: requests.Session | None = None) -> dict:
    cfg = _config()
    atual = str(cfg.get("version") or "")
    base = str(cfg.get("update_url") or "").rstrip("/")
    estado = {"em_pacote": True, "modo_windows": True, "origem_ok": bool(base),
              "versao": atual, "versao_publicada": "", "quantos": 0,
              "resumo": "", "pode_desfazer": False}
    if not base:
        estado["erro"] = "endereço de atualização não configurado"
        return estado
    try:
        resposta = (sessao or requests.Session()).get(
            base, headers={"Authorization": f"Bearer {_token()}"}, timeout=(3, 5))
        resposta.raise_for_status()
        dados = resposta.json()
        if dados.get("ok"):
            publicada = str(dados["version"])
            estado["versao_publicada"] = publicada
            estado["quantos"] = int(_versao(publicada) > _versao(atual))
            estado["resumo"] = f"versão {publicada}"
        else:
            estado["erro"] = str(dados.get("erro") or "feed indisponível")
    except (requests.RequestException, OSError, ValueError, KeyError) as exc:
        estado["erro"] = f"não consegui consultar o gateway: {type(exc).__name__}"
    if not estado["quantos"]:
        try:
            import windows_code_update
            codigo = windows_code_update.consultar(sessao)
            if codigo.get("quantos"):
                estado.update(codigo)
                estado.pop("erro", None)
        except Exception as exc:
            print(f"[WINDOWS-UPDATE] consulta de código adiada: {exc}")
    return estado


def _verificar_codigo(sessao: requests.Session) -> bool:
    try:
        import windows_code_update
        return windows_code_update.verificar_e_aplicar(sessao)
    except Exception as exc:
        print(f"[WINDOWS-UPDATE] código adiado: {type(exc).__name__}: {exc}")
        return False


def verificar_e_instalar(sessao: requests.Session | None = None) -> bool:
    """Retorna True só quando o instalador foi validado e iniciado."""
    if not _windows_empacotado():
        return False
    cfg = _config()
    base = str(cfg.get("update_url") or "").rstrip("/")
    if not base or not base.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        return False
    token = _token()
    if not token:
        return False
    sessao = sessao or requests.Session()
    headers = {"Authorization": f"Bearer {token}"}
    temporario = None
    try:
        resposta = sessao.get(base, headers=headers, timeout=(3, 5))
        resposta.raise_for_status()
        dados = resposta.json()
        if not dados.get("ok") or _versao(dados["version"]) <= _versao(cfg["version"]):
            return _verificar_codigo(sessao)
        tamanho = int(dados["size"])
        esperado = str(dados["sha256"]).lower()
        if not 0 < tamanho <= 2 * 1024 ** 3 or len(esperado) != 64:
            raise ValueError("metadados do instalador inválidos")
        int(esperado, 16)
        destino = arquivo_dados("updates") / f"Emily-Setup-{dados['version']}.exe"
        destino.parent.mkdir(parents=True, exist_ok=True)
        temporario = destino.with_suffix(".download")
        baixado = 0
        digest = hashlib.sha256()
        with sessao.get(base + "/installer", headers=headers, stream=True,
                        timeout=(3, 120)) as remoto:
            remoto.raise_for_status()
            with temporario.open("wb") as saida:
                for bloco in remoto.iter_content(1024 * 1024):
                    if not bloco:
                        continue
                    baixado += len(bloco)
                    if baixado > tamanho:
                        raise ValueError("download maior que o manifesto")
                    digest.update(bloco)
                    saida.write(bloco)
        if baixado != tamanho or digest.hexdigest() != esperado:
            raise ValueError("integridade do instalador não confere")
        os.replace(temporario, destino)
        # O instalador deve substituir a instalação que o chamou. Sem /DIR,
        # o Inno Setup pode reaproveitar o diretório de um ensaio registrado.
        instalada = Path(sys.executable).resolve().parent
        subprocess.Popen([str(destino), "/VERYSILENT", "/SUPPRESSMSGBOXES",
                          "/NORESTART", "/CLOSEAPPLICATIONS", f"/DIR={instalada}"],
                         close_fds=True)
        print(f"[WINDOWS-UPDATE] instalando versão {dados['version']}")
        return True
    except (requests.RequestException, OSError, ValueError, KeyError, TypeError) as exc:
        print(f"[WINDOWS-UPDATE] atualização adiada: {type(exc).__name__}: {exc}")
        return False
    finally:
        if temporario is not None:
            try:
                temporario.unlink(missing_ok=True)
            except OSError:
                pass
