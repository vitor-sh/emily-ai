"""Publicação privada: versão nova só executa após SHA-256 e tamanho conferirem."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import time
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
    chamadas.clear()
    etapas = []
    assert windows_update.baixar_github(abrir, progresso=lambda **e: etapas.append(e)) == destino
    assert len(chamadas) == 1 and etapas[0]["etapa"] == "verificando_cache"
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
    monkeypatch.setattr(windows_update, "_lancador_ao_fechar", lambda *a, **kw: execucoes.append((a, kw)))
    windows_update.instalar_ao_fechar(tmp_path / "Emily-Setup-1.2.0.exe")
    args, kw = execucoes[0]
    setup = kw["argumentos_setup"]
    assert "/SILENT" in setup and "/EMILYUPDATE=1" in setup
    assert f"/DIR={args[0].parent}" in setup
    assert kw["instalador"] == tmp_path / "Emily-Setup-1.2.0.exe"
    ambiente = windows_update._ambiente_windows_limpo()
    assert "EMILY_PONTE_TOKEN" not in ambiente and "BRAVE_API_KEY" not in ambiente


@pytest.mark.skipif(os.name != "nt", reason="Executa o lançador nativo do Windows")
def test_lancador_reabre_apos_a_saida_em_caminho_com_espacos(tmp_path, monkeypatch):
    if perfil_real := os.getenv("EMILY_HOME_REAL"):
        monkeypatch.setenv("USERPROFILE", perfil_real)
        monkeypatch.setenv("APPDATA", str(Path(perfil_real) / "AppData" / "Roaming"))
        monkeypatch.setenv("LOCALAPPDATA", str(Path(perfil_real) / "AppData" / "Local"))
    pasta = tmp_path / "Emily com espaços e apóstrofo '"
    pasta.mkdir()
    helper_exe = pasta / "EmilyUpdateHelper.exe"
    csc = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    fonte = Path(__file__).resolve().parents[1] / "installer" / "EmilyUpdateHelper.cs"
    subprocess.run([str(csc), "/nologo", "/codepage:65001", "/target:winexe", "/reference:System.Windows.Forms.dll",
                    f"/out:{helper_exe}", str(fonte)], check=True, timeout=20)
    concluido = pasta / "reiniciou.txt"
    script = pasta / "abrir jane la.py"
    script.write_text("from pathlib import Path\nimport sys\nPath(sys.argv[1]).write_text('ok')\n",
                      encoding="utf-8")
    log = pasta / "reinicio.log"
    pai = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    helper = None
    try:
        helper = windows_update._lancador_ao_fechar(
            Path(sys.executable), log, termino_pid=pai.pid, helper=helper_exe,
            argumentos=[str(script), str(concluido)], mostrar_erros=False)
        time.sleep(0.6)
        assert not concluido.exists()
        pai.terminate()
        pai.wait(timeout=5)
        assert helper.wait(timeout=20) == 0, (
            log.read_text(encoding="utf-8") if log.exists() else "O lançador nem chegou a gravar o log.")
        limite = time.monotonic() + 5
        while not concluido.is_file() and time.monotonic() < limite:
            time.sleep(0.05)
        assert concluido.read_text() == "ok"
    finally:
        if pai.poll() is None:
            pai.kill()
            pai.wait()
        if helper is not None and helper.poll() is None:
            helper.kill()
            helper.wait()

@pytest.mark.skipif(os.name != "nt", reason="Executa o lançador nativo do Windows")
def test_lancador_aplica_patch_sem_instalador(tmp_path):
    from shutil import copyfile

    csc = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    fonte = Path(__file__).resolve().parents[1] / "installer" / "EmilyUpdateHelper.cs"
    helper = tmp_path / "helper.exe"
    subprocess.run([str(csc), "/nologo", "/codepage:65001", "/target:winexe",
                    "/reference:System.Windows.Forms.dll", f"/out:{helper}", str(fonte)],
                   check=True, timeout=20)
    raiz = tmp_path / "Emily instalada"
    (raiz / "_internal").mkdir(parents=True)
    aplicacao = raiz / "Emily.exe"
    copyfile(helper, aplicacao)
    patch = raiz / ".emily-update-teste"
    (patch / "novos/_internal").mkdir(parents=True)
    (patch / "arquivos.txt").write_text("_internal/windows-release.json\n", encoding="utf-8")
    (patch / "novos/_internal/windows-release.json").write_text("nova")
    metadados = raiz / "_internal/windows-release.json"
    metadados.write_text("antiga")
    pai = subprocess.Popen([sys.executable, "-c", "pass"])
    pai.wait(timeout=10)
    processo = windows_update._lancador_ao_fechar(
        aplicacao, tmp_path / "atualizacao.log", termino_pid=pai.pid, helper=helper,
        mostrar_erros=False, patch=patch)
    assert processo.wait(timeout=20) == 0
    assert metadados.read_text() == "nova"
    assert not patch.exists()


def test_incremental_baixa_apenas_arquivos_alterados(tmp_path):
    import windows_patch

    publicado, instalado, saida = (tmp_path / nome for nome in ("publicado", "instalado", "saida"))
    for pasta in (publicado, instalado):
        (pasta / "_internal").mkdir(parents=True)
        (pasta / "_internal/igual.dll").write_bytes(b"igual")
        (pasta / "Emily.exe").write_bytes(b"MZ")
    (publicado / "_internal/windows-release.json").write_text('{"version":"1.2.0"}')
    (publicado / "_internal/novo.txt").write_bytes(b"novo")
    saida.mkdir()
    windows_patch.publicar(publicado, saida, "1.2.0")
    indice = (saida / "Emily-Indice-1.2.0.json").read_bytes()
    pacote = (saida / "Emily-Arquivos-1.2.0.bin").read_bytes()
    faixas = []

    def abrir(pedido, **kwargs):
        if pedido == "indice":
            return io.BytesIO(indice)
        inicio, fim = map(int, pedido.get_header("Range")[6:].split("-"))
        faixas.append((inicio, fim))
        resposta = io.BytesIO(pacote[inicio:fim + 1])
        resposta.status = 206
        resposta.headers = {"Content-Range": f"bytes {inicio}-{fim}/{len(pacote)}"}
        return resposta

    pasta = windows_patch.preparar(
        instalado, "1.2.0", {"url": "indice", "tamanho": len(indice),
                              "sha256": hashlib.sha256(indice).hexdigest()},
        {"url": "https://example.org/pacote", "tamanho": len(pacote)}, abrir, lambda **_: None)
    assert len(faixas) == 2
    assert (pasta / "arquivos.txt").read_text().splitlines() == [
        "_internal/novo.txt", "_internal/windows-release.json"]
    assert (pasta / "novos/_internal/novo.txt").read_bytes() == b"novo"
    assert not (instalado / "_internal/novo.txt").exists()

def test_finalizar_emily_publica_so_a_revisao_aplicada(tmp_path, monkeypatch):
    import programacao as p
    import programacao_emily as emily

    fonte = tmp_path / "fonte"
    fonte.mkdir()
    folder = tmp_path / "sessao"
    work = folder / "workspace"
    work.mkdir(parents=True)
    (work / "interface_web.py").write_bytes(b"valor = 2\n")
    data = {"projeto": str(fonte), "id": "sessao", "base": {"interface_web.py": "hash"}}
    monkeypatch.setattr(emily, "_validar_projeto", lambda _: fonte)
    monkeypatch.setattr(p, "changed", lambda *_: {"interface_web.py": "hash"})
    chamadas = []
    monkeypatch.setattr(emily, "_publicar", lambda _, __, arquivos: chamadas.append(arquivos) or "commit")

    def aplicar(_folder, sessao):
        assert sessao["publicar_automaticamente"] is False
        (fonte / "interface_web.py").write_bytes(b"valor = 2\n")
        recibo = [{"after": p.digest(b"valor = 2\n")}]
        (folder / "apply-journal.json").write_text(json.dumps(recibo), encoding="utf-8")
        sessao["aplicacao"] = {"arquivos": ["interface_web.py"], "reiniciar_pc": True}
        return {"ok": True, "sessao": sessao["id"]}

    assert emily.finalizar(folder, data, {}, aplicar)["reiniciar_pc"]
    assert chamadas == []
    assert emily.finalizar(folder, data, {"publicar": True}, aplicar)["commit_github"] == "commit"
    assert chamadas == [["interface_web.py"]]
    (work / "interface_web.py").write_bytes(b"mudou depois")
    with pytest.raises(ValueError, match="mudou depois de aplicar"):
        emily.finalizar(folder, data, {"publicar": True}, lambda *_: {"ok": True})
    assert chamadas == [["interface_web.py"]]


def test_finalizar_emily_recusa_sessao_sem_mudanca_funcional(tmp_path, monkeypatch):
    import programacao as p
    import programacao_emily as emily

    monkeypatch.setattr(emily, "_validar_projeto", lambda _: tmp_path)
    monkeypatch.setattr(p, "changed", lambda *_: {"testes/test_local.py": "hash"})
    with pytest.raises(ValueError, match="mudança funcional"):
        emily.finalizar(tmp_path, {}, {"publicar": True}, lambda *_: pytest.fail("aplicou"))


def test_github_token_de_leitura_so_na_api(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    pasta = tmp_path / "Emily"
    pasta.mkdir()
    (pasta / "github-releases.token").write_text("token_de_teste", encoding="utf-8")
    monkeypatch.setattr(windows_update, "_metadados_pacote", lambda: {"version": "1.1.9"})
    monkeypatch.setattr(windows_update, "arquivo_dados", lambda _: tmp_path / "dados")
    vistos = []

    def abrir(pedido, **_):
        vistos.append(pedido)
        if isinstance(pedido, str):
            assert pedido.startswith("https://github.com/")
            return io.BytesIO(b"MZ")
        assert pedido.full_url.startswith(windows_update._RELEASES + "?")
        assert pedido.unredirected_hdrs["Authorization"] == "Bearer token_de_teste"
        assert "Authorization" not in pedido.headers
        return io.BytesIO(json.dumps([release_github("1.1.10", b"MZ")]).encode())

    assert windows_update.baixar_github(abrir).read_bytes() == b"MZ"
    assert len(vistos) == 2
