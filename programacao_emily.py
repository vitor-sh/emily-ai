"""Finalização e publicação no Windows de mudanças testadas na própria Emily."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import programacao as p

_REPO = "vitor-sh/emily-ai"
_REF = "/repos/" + _REPO + "/git"
_BRANCH = "refs/heads/port-windows"


def preparar_fonte():
    try:
        raiz = p.root_source()
    except ValueError:
        if os.name != "nt":
            raise
        from codigo_windows import fonte_github
        raiz = fonte_github()
        raiz.parent.mkdir(parents=True, exist_ok=True)
        if raiz.exists():
            raise ValueError("A pasta fonte-github já existe, mas não contém o projeto da Emily.")
        subprocess.run(
            ["git", "clone", "--depth", "1", "--branch", "port-windows",
             "https://github.com/" + _REPO + ".git", str(raiz)],
            capture_output=True, text=True, timeout=180, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    return _validar_projeto({"projeto": str(raiz)})


def _validar_projeto(data):
    raiz = Path(data["projeto"]).resolve()
    if raiz != p.root_source() or os.getenv("EMILY_PROGRAMACAO_PREVIA") == "1":
        raise ValueError("Esse fluxo exige a sessão do projeto-fonte da própria Emily.")
    git = subprocess.run(
        ["git", "-C", str(raiz), "remote", "get-url", "origin"],
        capture_output=True, text=True, timeout=10,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    remoto = git.stdout.strip().lower().removesuffix(".git")
    if git.returncode or remoto not in {
        "https://github.com/" + _REPO, "git@github.com:" + _REPO,
        "ssh://git@github.com/" + _REPO,
    }:
        raise ValueError("Use uma cópia do repositório oficial da Emily com o remoto origin configurado.")
    return raiz


def _relevante(nome):
    caminho = Path(nome)
    if len(caminho.parts) == 1:
        return caminho.suffix == ".py" and not caminho.name.startswith(("test", "diagnostico_", "build_", "publicar_"))
    return caminho.parts[0] in {"web", "static", "assets", "img", "memoria_unificada",
                                "emily_cloud", "emily-gateway-service", "extensao_emily"}


def _publicar(folder, data, arquivos):
    import github_api

    api = github_api._api
    head = api("GET", f"{_REF}/ref/{_BRANCH.removeprefix('refs/')}")["object"]["sha"]
    arvore = api("GET", f"{_REF}/commits/{head}")["tree"]["sha"]
    atual = api("GET", f"{_REF}/trees/{arvore}?recursive=1")
    if atual.get("truncated"):
        raise ValueError("O GitHub retornou uma lista incompleta de arquivos.")
    entradas = {item["path"]: item for item in atual["tree"]}
    anteriores = json.loads((folder / "apply-journal.json").read_text(encoding="utf-8"))
    itens = []
    for nome, anterior in zip(arquivos, anteriores[:len(arquivos)], strict=True):
        caminho = p.safe(folder / "workspace", nome)
        novo = caminho.read_bytes() if caminho.is_file() else None
        backup = anterior["before"]
        base = (folder / "applied-backup" / str(backup)).read_bytes() if backup is not None else None
        entrada = entradas.get(nome)
        remoto = None
        if entrada:
            if entrada["type"] != "blob" or entrada["mode"] not in {"100644", "100755"}:
                raise ValueError(f"O destino no GitHub deixou de ser um arquivo comum: {nome}")
            blob = api("GET", f"{_REF}/blobs/{entrada['sha']}")
            remoto = base64.b64decode(blob["content"])
        def normalizar(conteudo):
            if conteudo is None or caminho.suffix in p.BINARY:
                return conteudo
            return conteudo.replace(b"\r\n", b"\n")
        if normalizar(remoto) == normalizar(novo):
            continue
        if normalizar(remoto) != normalizar(base):
            raise ValueError(f"O GitHub divergiu da base testada em {nome}. Sincronize e teste de novo.")
        sha = None
        if novo is not None:
            sha = api("POST", f"{_REF}/blobs", {
                "content": base64.b64encode(normalizar(novo)).decode(), "encoding": "base64"})["sha"]
        itens.append({"path": nome, "mode": entrada["mode"] if entrada else "100644",
                      "type": "blob", "sha": sha})
    if not itens:
        return head
    nova = api("POST", f"{_REF}/trees", {"base_tree": arvore, "tree": itens})["sha"]
    commit = api("POST", f"{_REF}/commits", {
        "message": "Emily: " + str(data.get("objetivo") or "Atualização")[:180],
        "tree": nova, "parents": [head]})["sha"]
    api("PATCH", f"{_REF}/{_BRANCH}", {"sha": commit, "force": False})
    return commit


def preparar_python_local(folder, arquivos):
    """Ensaiar os módulos antes de tornar o código visível no próximo boot."""
    import windows_code_update
    import windows_update

    if not windows_update._windows_empacotado():
        return False
    if not all(Path(nome).parts == (nome,) and nome.endswith(".py")
               and not nome.startswith("_") and (folder / "workspace" / nome).is_file()
               for nome in arquivos):
        return False
    versao = windows_update._metadados_pacote().get("version")
    if not isinstance(versao, str) or not versao.replace(".", "").isdigit():
        return False
    internal = windows_code_update._internal()
    destino = internal / ".emily-python-local" / versao
    with tempfile.TemporaryDirectory(prefix="emily-ensaio-") as pasta:
        novos = Path(pasta) / "novos"
        novos.mkdir()
        if destino.is_dir():
            shutil.copytree(destino, novos, dirs_exist_ok=True)
        for nome in arquivos:
            shutil.copyfile(folder / "workspace" / nome, novos / nome)
        windows_code_update._preflight(novos)
    return destino


def finalizar(folder, data, argumentos, aplicar):
    raiz = _validar_projeto(data)
    publicar = argumentos.get("publicar") is True
    sessao = data.get("aplicacao") or {}
    arquivos = sessao.get("arquivos") or list(p.changed(folder, data))
    if not arquivos or not any(_relevante(nome) and data.get("base", {}).get(nome)
                               for nome in arquivos):
        raise ValueError("A sessão precisa conter uma mudança funcional da Emily.")
    for nome in arquivos:
        caminho = Path(nome)
        if not (_relevante(nome) or caminho.parts[0] in {"tests", "testes"}):
            raise ValueError(f"Arquivo fora da atualização da Emily: {nome}")
    if not sessao:
        data["publicar_automaticamente"] = False
        data["finalizar_emily"] = True
    resultado = aplicar(folder, data)
    if not resultado.get("ok"):
        return resultado
    atual = data["aplicacao"]
    diario = json.loads((folder / "apply-journal.json").read_text(encoding="utf-8"))
    if len(diario) < len(arquivos):
        raise ValueError("O recibo da sessão não contém todos os arquivos aplicados.")
    for nome, item in zip(arquivos, diario[:len(arquivos)], strict=True):
        for caminho in (p.safe(folder / "workspace", nome), p.safe(raiz, nome)):
            recebido = p.digest(caminho.read_bytes()) if caminho.is_file() else None
            if recebido != item["after"]:
                raise ValueError(f"{nome} mudou depois de aplicar. Abra um novo ciclo e teste de novo.")

    reiniciar = atual.get("reiniciar_pc")
    if publicar and not atual.get("commit_github"):
        try:
            commit = _publicar(folder, data, arquivos)
            atual["commit_github"] = commit
            atual["build_github"] = f"https://github.com/{_REPO}/actions/workflows/windows.yml"
            atual.pop("erro_github", None)
        except Exception as exc:
            atual["erro_github"] = str(exc)[:400]
    p.save(folder / "session.json", data)
    mensagem = "Mudança testada e aplicada ao projeto."
    if reiniciar:
        mensagem += " Use o botão do chat para reiniciar e ativar a alteração."
    elif os.name == "nt" and getattr(sys, "frozen", False):
        mensagem += " Esta instalação recebe a mudança quando o GitHub publicar a versão."
    if atual.get("commit_github"):
        mensagem += " Commit enviado ao GitHub. Confira o workflow antes de anunciar a release."
    if atual.get("erro_github"):
        mensagem += " A publicação falhou. Corrija o problema e repita esta ferramenta para a mesma sessão."
    return resultado | atual | {"mensagem": mensagem}
