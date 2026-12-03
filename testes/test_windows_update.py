"""Publicação privada: versão nova só executa após SHA-256 e tamanho conferirem."""

from __future__ import annotations

import hashlib
import base64
import io
import json
from pathlib import Path

import pytest
import windows_update


class Resposta:
    def __init__(self, dados=None, blocos=()):
        self._dados = dados
        self._blocos = blocos

    def raise_for_status(self):
        pass

    def json(self):
        return self._dados

    def iter_content(self, _tamanho):
        yield from self._blocos

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        pass


class Sessao:
    def __init__(self, dados, conteudo):
        self.dados = dados
        self.conteudo = conteudo

    def get(self, url, **_kw):
        return Resposta(blocos=[self.conteudo]) if url.endswith("/installer") else Resposta(self.dados)


def test_instalador_so_inicia_apos_integridade(monkeypatch, tmp_path):
    pacote = b"MZ" + b"instalador privado" * 5
    metadados = {"ok": True, "version": "1.1.0", "size": len(pacote),
                 "sha256": hashlib.sha256(pacote).hexdigest()}
    monkeypatch.setattr(windows_update, "_windows_empacotado", lambda: True)
    monkeypatch.setattr(windows_update, "_config", lambda: {"version": "1.0.0",
                                                             "update_url": "https://gateway.exemplo/windows/update"})
    monkeypatch.setattr(windows_update, "_token", lambda: "segredo")
    monkeypatch.setattr(windows_update, "arquivo_dados", lambda _nome: tmp_path / "updates")
    comandos = []
    monkeypatch.setattr(windows_update.subprocess, "Popen", lambda cmd, **_kw: comandos.append(cmd))
    assert windows_update.verificar_e_instalar(Sessao(metadados, pacote)) is True
    assert (tmp_path / "updates" / "Emily-Setup-1.1.0.exe").read_bytes() == pacote
    assert comandos[0][0].endswith("Emily-Setup-1.1.0.exe")
    assert f"/DIR={Path(windows_update.sys.executable).resolve().parent}" in comandos[0]

    metadados["sha256"] = "0" * 64
    comandos.clear()
    assert windows_update.verificar_e_instalar(Sessao(metadados, pacote)) is False
    assert comandos == []
    assert not (tmp_path / "updates" / "Emily-Setup-1.1.0.download").exists()


def test_sem_instalador_novo_consulta_codigo(monkeypatch):
    monkeypatch.setattr(windows_update, "_windows_empacotado", lambda: True)
    monkeypatch.setattr(windows_update, "_config", lambda: {
        "version": "1.0.2", "update_url": "https://gateway.exemplo/windows/update"})
    monkeypatch.setattr(windows_update, "_token", lambda: "segredo")
    chamado = []
    monkeypatch.setattr(windows_update, "_verificar_codigo", lambda sessao: chamado.append(sessao) or True)
    sessao = Sessao({"ok": False}, b"")
    assert windows_update.verificar_e_instalar(sessao) is True
    assert chamado == [sessao]


def release_github(versao, pacote, **kw):
    tag = f"windows-v{versao}"
    nome = f"Emily-Setup-{versao}.exe"
    return {"tag_name": tag, "assets": [{"name": nome, "state": "uploaded",
        "size": len(pacote), "digest": "sha256:" + hashlib.sha256(pacote).hexdigest(),
        "browser_download_url": f"https://github.com/vitor-sh/emily-ai/releases/download/{tag}/{nome}"}], **kw}


def test_github_publico_sem_token_e_sem_instalar_ao_consultar(monkeypatch, tmp_path):
    pacote = b"MZinstalador"
    dados = [release_github("2.10.0", pacote, prerelease=True),
             release_github("1.1.9", pacote), release_github("1.1.10", pacote)]
    monkeypatch.setattr(windows_update, "_metadados_pacote", lambda: {"version": "1.1.9"})
    monkeypatch.setattr(windows_update, "arquivo_dados", lambda _: tmp_path)
    monkeypatch.setattr(windows_update, "_token", lambda: pytest.fail("usou o gateway privado"))
    monkeypatch.setattr(windows_update.subprocess, "Popen", lambda *a, **k: pytest.fail("iniciou instalador"))
    chamadas = []

    def abrir(pedido, **_kw):
        chamadas.append(pedido)
        if isinstance(pedido, str):
            return io.BytesIO(pacote)
        assert not pedido.has_header("Authorization")
        assert pedido.full_url.startswith(windows_update._RELEASES + "?")
        return io.BytesIO(json.dumps(dados).encode())

    estado = windows_update.consultar_github(abrir)
    assert estado["quantos"] == 1 and estado["versao_publicada"] == "1.1.10"
    assert len(chamadas) == 1 and list(tmp_path.iterdir()) == []
    destino = windows_update.baixar_github(abrir)
    assert destino.read_bytes() == pacote
    dados[-1]["assets"][0]["digest"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="integridade"):
        windows_update.baixar_github(abrir)
    assert list(tmp_path.iterdir()) == [destino]


def test_github_recusa_endereco_estranho(monkeypatch):
    release = release_github("1.2.0", b"MZ")
    release["assets"][0]["browser_download_url"] = "https://example.org/Emily-Setup-1.2.0.exe"
    monkeypatch.setattr(windows_update, "_metadados_pacote", lambda: {"version": "1.1.0"})
    estado = windows_update.consultar_github(lambda *a, **kw: io.BytesIO(json.dumps([release]).encode()))
    assert estado["quantos"] == 0 and estado["erro"]


def test_instalacao_espera_saida_e_nao_herda_chaves(monkeypatch, tmp_path):
    execucoes = []
    monkeypatch.setenv("EMILY_PONTE_TOKEN", "segredo")
    monkeypatch.setenv("BRAVE_API_KEY", "segredo")
    monkeypatch.setattr(windows_update.subprocess, "Popen", lambda cmd, **kw: execucoes.append((cmd, kw)))
    windows_update.instalar_ao_fechar(tmp_path / "Emily-Setup-1.2.0.exe")
    cmd, kw = execucoes[0]
    script = base64.b64decode(cmd[-1]).decode("utf-16le")
    assert script.index("Wait-Process") < script.index("Start-Process")
    assert "/VERYSILENT" in script and "/DIR=" in script
    assert "EMILY_PONTE_TOKEN" not in kw["env"] and "BRAVE_API_KEY" not in kw["env"]
