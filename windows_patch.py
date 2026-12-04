"""Índice e preparação de atualizações por arquivo da distribuição Windows."""

import gzip
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path, PureWindowsPath
from urllib.request import Request


def _hash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _caminho(nome):
    partes = nome.split("/")
    if (nome != "Emily.exe" and (len(partes) < 2 or partes[0] != "_internal")
            or any(not p or p.rstrip(" .") != p or re.search(r'[<>:"\\|?*\x00-\x1f]', p)
                   or PureWindowsPath(p).is_reserved() or p.lower() == ".env" for p in partes)):
        raise ValueError("Caminho inválido no índice da atualização.")
    return Path(*partes)


def publicar(raiz, saida, versao):
    arquivos = {}
    with (saida / f"Emily-Arquivos-{versao}.bin").open("wb") as pacote:
        for arquivo in sorted(raiz.rglob("*")):
            if not arquivo.is_file():
                continue
            nome = arquivo.relative_to(raiz).as_posix()
            _caminho(nome)
            inicio = pacote.tell()
            with arquivo.open("rb") as fonte, gzip.GzipFile(fileobj=pacote, mode="wb", filename="", mtime=0) as bloco:
                shutil.copyfileobj(fonte, bloco)
            arquivos[nome] = [inicio, pacote.tell() - inicio, arquivo.stat().st_size, _hash(arquivo)]
    (saida / f"Emily-Indice-{versao}.json").write_text(
        json.dumps({"versao": versao, "arquivos": arquivos}, ensure_ascii=False), encoding="utf-8")


def preparar(raiz, versao, indice, pacote, abrir, emitir):
    emitir(etapa="comparando")
    with abrir(indice["url"], timeout=30) as resposta:
        dados = resposta.read(indice["tamanho"] + 1)
    if len(dados) != indice["tamanho"] or hashlib.sha256(dados).hexdigest() != indice["sha256"]:
        raise ValueError("O índice da atualização não passou na verificação de integridade.")
    manifesto = json.loads(dados)
    if manifesto["versao"] != versao:
        raise ValueError("Versão divergente no índice da atualização.")
    arquivos = manifesto["arquivos"]
    if not {"Emily.exe", "_internal/windows-release.json"} <= arquivos.keys():
        raise ValueError("Índice da atualização incompleto.")

    alterados = []
    vistos = set()
    fim = 0
    for nome, (inicio, tamanho, original, sha) in arquivos.items():
        caminho = _caminho(nome)
        chave = nome.casefold()
        if (chave in vistos or any(type(v) is not int for v in (inicio, tamanho, original))
                or inicio != fim or tamanho <= 0 or original < 0 or not re.fullmatch(r"[0-9a-f]{64}", sha)):
            raise ValueError("Entrada inválida no índice da atualização.")
        vistos.add(chave)
        fim += tamanho
        destino = raiz
        for parte in caminho.parts:
            destino /= parte
            try:
                info = destino.lstat()
                if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or destino.is_symlink():
                    raise ValueError("A atualização encontrou um link na instalação.")
            except FileNotFoundError:
                break
        if not destino.is_file() or destino.stat().st_size != original or _hash(destino) != sha:
            alterados.append((nome, caminho, inicio, tamanho, original, sha))
    if fim != pacote["tamanho"]:
        raise ValueError("Tamanho divergente no índice da atualização.")

    total = sum(item[3] for item in alterados)
    pasta = Path(tempfile.mkdtemp(prefix=".emily-update-", dir=raiz))
    baixado = 0
    try:
        emitir(etapa="baixando", baixado=0, total=total)
        for nome, caminho, inicio, tamanho, original, sha in alterados:
            fim = inicio + tamanho - 1
            pedido = Request(pacote["url"], headers={"Range": f"bytes={inicio}-{fim}"})
            destino = pasta / "novos" / caminho
            destino.parent.mkdir(parents=True, exist_ok=True)
            with abrir(pedido, timeout=60) as resposta:
                if resposta.status != 206 or resposta.headers.get("Content-Range") != f"bytes {inicio}-{fim}/{pacote['tamanho']}":
                    raise ValueError("O servidor não disponibilizou o trecho da atualização.")
                with gzip.GzipFile(fileobj=resposta) as bloco, destino.open("wb") as f:
                    restante = original
                    while parte := bloco.read(min(1024 * 1024, restante + 1)):
                        restante -= len(parte)
                        if restante < 0:
                            raise ValueError("Arquivo descompactado excedeu o tamanho previsto.")
                        f.write(parte)
            if destino.stat().st_size != original or _hash(destino) != sha:
                raise ValueError(f"Arquivo da atualização corrompido: {nome}")
            baixado += tamanho
            emitir(etapa="baixando", baixado=baixado, total=total)
        (pasta / "arquivos.txt").write_text(
            "".join(item[0] + "\n" for item in alterados), encoding="utf-8")
        return pasta
    except BaseException:
        shutil.rmtree(pasta, ignore_errors=True)
        raise


if __name__ == "__main__":
    import sys

    publicar(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
