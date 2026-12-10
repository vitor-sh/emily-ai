"""Instala nesta Emily a mudança finalizada numa sessão, para o Vitor testar.

Publicar no GitHub é outro passo, feito só quando ele pedir. Aqui a sessão
já foi aplicada ao projeto (fonte-github); este módulo leva os mesmos arquivos
para o código que a Emily instalada realmente executa:

- .py de topo: vão para a pasta de override (_internal/.emily-python-local/<versão>)
  ou para o .py solto que já vence o embutido. Se o arquivo já existe ali, as
  mudanças da sessão são mescladas (git merge-file) sobre ele. Se o módulo só
  existe embutido no Emily.exe, ele só é copiado quando o original da sessão
  bate com o embutido; senão a cópia apagaria funções que só existem no exe.
- web/*: mesclados sobre _internal/web.
- testes e outros caminhos não são instalados.

Tudo ou nada: se um arquivo não puder ser instalado com segurança, nada é
gravado. Antes de gravar, os .py passam pelo ensaio de importação do exe
(EMILY_PREFLIGHT) e os arquivos atuais vão para uma pasta de backup.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

PASTAS_TESTE = frozenset({"testes", "tests"})


def _sha(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def _normalizar(dados: bytes) -> bytes:
    return dados.replace(b"\r\n", b"\n")


def _mesclar(atual: bytes, base: bytes, novo: bytes) -> bytes | None:
    """Aplica a diferença base->novo sobre atual. None se houver conflito."""
    if atual == base or _normalizar(atual) == _normalizar(base):
        saida = _normalizar(novo)
    elif _normalizar(novo) == _normalizar(base):
        return atual
    else:
        git = shutil.which("git")
        if not git:
            return None
        with tempfile.TemporaryDirectory(prefix="emily-mescla-") as pasta:
            caminhos = []
            for nome, conteudo in (("atual", atual), ("base", base), ("novo", novo)):
                arquivo = Path(pasta) / nome
                arquivo.write_bytes(_normalizar(conteudo))
                caminhos.append(str(arquivo))
            execucao = subprocess.run(
                [git, "merge-file", "-p", "-q", *caminhos], capture_output=True, timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if execucao.returncode != 0:
                return None
            saida = execucao.stdout
    if b"\r\n" in atual:
        saida = saida.replace(b"\n", b"\r\n")
    return saida


def _mesmo_codigo(a, b) -> bool:
    for campo in ("co_code", "co_names", "co_varnames", "co_name", "co_firstlineno"):
        if getattr(a, campo) != getattr(b, campo):
            return False
    consts_a = [c for c in a.co_consts if not isinstance(c, types.CodeType)]
    consts_b = [c for c in b.co_consts if not isinstance(c, types.CodeType)]
    if consts_a != consts_b:
        return False
    filhos_a = [c for c in a.co_consts if isinstance(c, types.CodeType)]
    filhos_b = [c for c in b.co_consts if isinstance(c, types.CodeType)]
    return len(filhos_a) == len(filhos_b) and all(map(_mesmo_codigo, filhos_a, filhos_b))


def codigo_embutido(modulo: str):
    """Código do módulo embutido no exe, ou None se o módulo não existe."""
    import importlib.util
    carregado = sys.modules.get(modulo)
    loader = getattr(carregado, "__loader__", None)
    if loader is None:
        spec = importlib.util.find_spec(modulo)
        if spec is None:
            return None
        loader = spec.loader
    return loader.get_code(modulo)


def _ensaiar(arquivos_py: dict[str, bytes], override: Path) -> None:
    """Roda o ensaio de importação do exe com os módulos novos. Levanta se falhar."""
    import windows_code_update
    with tempfile.TemporaryDirectory(prefix="emily-ensaio-") as pasta:
        novos = Path(pasta) / "novos"
        novos.mkdir()
        if override.is_dir():
            for item in override.glob("*.py"):
                shutil.copy2(item, novos / item.name)
        for nome, conteudo in arquivos_py.items():
            (novos / nome).write_bytes(conteudo)
        windows_code_update._preflight(novos)


def _plano(folder: Path, arquivos, internal: Path, override: Path, embutido):
    plano, ignorados, bloqueios = [], [], []
    for nome in arquivos:
        rel = Path(nome)
        novo_arq = folder / "workspace" / rel
        base_arq = folder / "originals" / rel
        if rel.parts[0] in PASTAS_TESTE:
            continue
        if not novo_arq.is_file():
            ignorados.append(f"{nome} (removido na sessão)")
            continue
        if rel.parts[0] == "web" and len(rel.parts) > 1:
            destino = internal.joinpath(*rel.parts)
        elif len(rel.parts) == 1 and rel.suffix == ".py" and not rel.name.startswith("_"):
            destino = override / rel.name
            if not destino.is_file() and (internal / rel.name).is_file():
                destino = internal / rel.name
        else:
            ignorados.append(nome)
            continue
        novo = novo_arq.read_bytes()
        base = base_arq.read_bytes() if base_arq.is_file() else None
        if destino.is_file():
            atual = destino.read_bytes()
            if base is None:
                bloqueios.append(f"{nome}: já existe na instalação e é novo na sessão")
                continue
            conteudo = _mesclar(atual, base, novo)
            if conteudo is None:
                bloqueios.append(f"{nome}: conflito ao mesclar com a versão instalada")
                continue
            plano.append((nome, destino, conteudo))
            continue
        if rel.suffix == ".py":
            try:
                codigo = embutido(rel.stem)
            except Exception as exc:
                bloqueios.append(f"{nome}: não consegui ler a versão embutida ({exc})")
                continue
            if codigo is not None:
                if base is None:
                    bloqueios.append(f"{nome}: já existe embutido e é novo na sessão")
                    continue
                try:
                    original = compile(base, codigo.co_filename, "exec", dont_inherit=True)
                except SyntaxError as exc:
                    bloqueios.append(f"{nome}: original ilegível ({exc})")
                    continue
                if not _mesmo_codigo(original, codigo):
                    bloqueios.append(f"{nome}: a versão embutida no Emily.exe difere do original "
                                     "da sessão; copiar apagaria código que só existe no exe")
                    continue
        plano.append((nome, destino, novo))
    return plano, ignorados, bloqueios


def instalar(folder: Path, data: dict, internal: Path, override: Path, *,
             embutido=codigo_embutido, ensaiar=_ensaiar) -> dict:
    arquivos = list((data.get("aplicacao") or {}).get("arquivos") or [])
    workspace = folder / "workspace"
    hashes = {n: _sha((workspace / n).read_bytes()) for n in arquivos if (workspace / n).is_file()}
    anterior = data.get("instalacao_local") or {}
    if anterior.get("ok") and anterior.get("hashes") == hashes:
        return anterior

    plano, ignorados, bloqueios = _plano(folder, arquivos, internal, override, embutido)
    if bloqueios:
        return dict(ok=False, instalados=[], ignorados=ignorados, bloqueios=bloqueios)
    if not plano:
        return dict(ok=False, instalados=[], ignorados=ignorados,
                    bloqueios=["Nenhum arquivo da sessão é carregado pela Emily instalada."])
    py = {destino.name: conteudo for _, destino, conteudo in plano if destino.suffix == ".py"}
    if py:
        try:
            ensaiar(py, override)
        except Exception as exc:
            return dict(ok=False, instalados=[], ignorados=ignorados,
                        bloqueios=[f"ensaio de importação falhou: {str(exc)[:500]}"])

    backup = override.parent / f"backup-instalacao-{folder.name[:8]}-{time.strftime('%Y%m%d-%H%M%S')}"
    backup.mkdir(parents=True)
    manifesto = []
    for i, (nome, destino, _) in enumerate(plano):
        copia = None
        if destino.is_file():
            copia = backup / f"{i:02d}-{destino.name}"
            shutil.copy2(destino, copia)
        manifesto.append(dict(arquivo=nome, destino=str(destino), backup=copia and str(copia)))
    (backup / "instalacao.json").write_text(
        json.dumps(dict(sessao=data.get("id"), arquivos=manifesto), ensure_ascii=False, indent=2),
        encoding="utf-8")
    for _, destino, conteudo in plano:
        destino.parent.mkdir(parents=True, exist_ok=True)
        temporario = destino.with_name(destino.name + ".instalando")
        temporario.write_bytes(conteudo)
        os.replace(temporario, destino)
    return dict(ok=True, instalados=[n for n, _, _ in plano], ignorados=ignorados,
                backup=str(backup), reiniciar=bool(py), hashes=hashes,
                quando=time.strftime("%Y-%m-%d %H:%M:%S"))


def desfazer(backup: str | Path) -> list[str]:
    """Volta os arquivos de uma instalação ao estado salvo no backup."""
    manifesto = json.loads((Path(backup) / "instalacao.json").read_text(encoding="utf-8"))
    feitos = []
    for item in manifesto["arquivos"]:
        destino = Path(item["destino"])
        if item["backup"]:
            shutil.copy2(item["backup"], destino)
        elif destino.is_file():
            destino.unlink()
        feitos.append(str(destino))
    return feitos


def pastas_desta_emily() -> tuple[Path, Path] | None:
    """(_internal, pasta de override) da Emily empacotada em execução."""
    if os.name != "nt" or not getattr(sys, "frozen", False) or os.getenv("EMILY_PREFLIGHT"):
        return None
    internal = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent / "_internal"))
    try:
        versao = json.loads((internal / "windows-release.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return None
    if not isinstance(versao, str) or not versao.replace(".", "").isdigit():
        return None
    return internal, internal / ".emily-python-local" / versao


def apos_finalizar(folder: Path, data: dict, resultado: dict, salvar) -> dict:
    """Chamado depois de programacao_emily.finalizar: instala e ajusta a mensagem."""
    if not isinstance(resultado, dict) or not resultado.get("ok"):
        return resultado
    pastas = pastas_desta_emily()
    if pastas is None:
        return resultado
    try:
        inst = instalar(folder, data, *pastas)
    except Exception as exc:
        inst = dict(ok=False, instalados=[], bloqueios=[f"{type(exc).__name__}: {exc}"[:500]])
    data["instalacao_local"] = inst
    mensagem = str(resultado.get("mensagem") or "").replace(
        " Esta instalação recebe a mudança quando o GitHub publicar a versão.", "")
    if inst.get("ok"):
        if inst.get("reiniciar") and isinstance(data.get("aplicacao"), dict):
            data["aplicacao"]["reiniciar_pc"] = True
            resultado["reiniciar_pc"] = True
        ativar = ("Use o botão do chat para reiniciar" if inst.get("reiniciar")
                  else "Recarregue a tela")
        if "reiniciar e ativar" in mensagem:
            mensagem = mensagem.replace(" Use o botão do chat para reiniciar e ativar a alteração.", "")
        mensagem += (f" Instalada nesta Emily ({len(inst['instalados'])} arquivo(s); backup em "
                     f"{inst['backup']}).")
        if not resultado.get("commit_github"):
            mensagem += (f" {ativar} e peça ao Vitor para testar. "
                         "Publique no GitHub só quando ele pedir.")
    else:
        mensagem += (" Não instalei nesta Emily: " + "; ".join(inst.get("bloqueios") or [])
                     + ". Nada da instalação foi alterado. Conte isso ao Vitor.")
    salvar()
    resultado.update(sessao=data.get("id"), instalacao_local=inst, mensagem=mensagem.strip())
    return resultado
