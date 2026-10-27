"""Falha de disco (arquivo em uso, permissão, codificação) nunca derruba a tarefa.

No Windows isso cortava a resposta com "A tarefa foi interrompida por um erro
interno" e deixava .tmp vazio na pasta contexto-chat.
"""
import importlib
import json
import os

import pytest


@pytest.fixture
def mods(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_DATA_DIR", str(tmp_path))
    import contexto_chat, tarefa_pendente
    cc = importlib.reload(contexto_chat)
    tp = importlib.reload(tarefa_pendente)
    yield cc, tp, tmp_path
    monkeypatch.delenv("EMILY_DATA_DIR")
    importlib.reload(contexto_chat)
    importlib.reload(tarefa_pendente)


def test_gravacao_atomica_utf8_e_sem_tmp_sobrando(mods):
    cc, _, tmp = mods
    alvo = tmp / "x" / "a.json"
    cc.gravar_json_atomico(alvo, {"t": "café \U0001F600 \ufffd"})
    assert json.loads(alvo.read_text(encoding="utf-8"))["t"] == "café \U0001F600 \ufffd"
    assert list(alvo.parent.glob("*.tmp")) == []


def test_falha_no_replace_nao_deixa_tmp(mods, monkeypatch):
    cc, _, tmp = mods
    alvo = tmp / "b.json"
    def falha(*a, **k):
        raise PermissionError("em uso")
    monkeypatch.setattr(cc.os, "replace", falha)
    with pytest.raises(PermissionError):
        cc.gravar_json_atomico(alvo, {"a": 1})
    assert list(tmp.glob("*.tmp")) == [] and not alvo.exists()


def test_windows_tenta_de_novo_quando_destino_esta_em_uso(mods, monkeypatch):
    cc, _, tmp = mods
    alvo = tmp / "c.json"
    real = os.replace
    chamadas = []
    def replace(a, b):
        chamadas.append(1)
        if len(chamadas) < 3:
            raise PermissionError("em uso")
        return real(a, b)
    monkeypatch.setattr(cc.os, "replace", replace)
    monkeypatch.setattr(cc, "_eh_windows", lambda: True)
    monkeypatch.setattr(cc.time, "sleep", lambda s: None)
    cc.gravar_json_atomico(alvo, {"ok": True})
    assert json.loads(alvo.read_text(encoding="utf-8")) == {"ok": True}
    assert len(chamadas) == 3


def test_checkpoint_que_falha_nao_levanta(mods, monkeypatch):
    cc, tp, _ = mods
    def falha(*a, **k):
        raise PermissionError("Acesso negado")
    monkeypatch.setattr(cc, "gravar_json_atomico", falha)
    msgs = [{"role": "user", "content": "oi \U0001F600"}]
    assert tp.save("chave", msgs, msgs) is False
    tp.clear("chave")  # sem arquivo e sem erro


def test_checkpoint_grava_e_restaura(mods):
    _, tp, _ = mods
    hist = [{"role": "user", "content": "faz o TFT \U0001F600"}]
    assert tp.save("k", hist, hist + [{"role": "assistant", "content": "ok"}]) is True
    assert tp.restore("k", hist)["role"] == "system"


def test_clear_com_erro_de_disco_nao_levanta(mods, monkeypatch):
    _, tp, _ = mods
    import pathlib
    def falha(self, missing_ok=False):
        raise PermissionError("em uso")
    monkeypatch.setattr(pathlib.Path, "unlink", falha)
    tp.clear("k")


def test_compactacao_que_falha_segue_com_original_se_ainda_cabe(mods, monkeypatch):
    cc, _, _ = mods
    limite = {"effective_limit": 100000, "threshold": 10, "model": "m"}
    monkeypatch.setattr(cc, "profile", lambda model: dict(limite))
    msgs = [{"role": "user", "content": f"msg {i}"} for i in range(40)]
    def resumo_quebrado(chunk, model):
        raise PermissionError("Acesso negado")  # disco, como no Windows
    saida, estado = cc.prepare(msgs, [], "m", key="t", summarize=resumo_quebrado)
    assert saida == msgs and estado["compactacao_adiada"] is True


def test_compactacao_que_falha_sem_espaco_continua_avisando(mods, monkeypatch):
    cc, _, _ = mods
    monkeypatch.setattr(cc, "profile", lambda model: {"effective_limit": 50, "threshold": 10, "model": "m"})
    msgs = [{"role": "user", "content": f"msg {i}"} for i in range(40)]
    with pytest.raises(cc.ContextoCheio):
        cc.prepare(msgs, [], "m", key="t", summarize=lambda c, m: (_ for _ in ()).throw(RuntimeError("x")))


def test_resposta_sem_avanco_nao_ganha_aviso_fixo():
    from pathlib import Path
    raiz = Path(__file__).resolve().parent.parent
    assert "falta de avanço confirmado. A tarefa continua pendente" not in (raiz / "modelo.py").read_text(encoding="utf-8")
    kt = raiz / "EmilyAPP2/app/src/main/java/com/example/emilyapp/OpenRouterClient.kt"
    if kt.exists():
        assert "ficou interrompida por tentativas consecutivas" not in kt.read_text(encoding="utf-8")


def test_token_da_atualizacao_vem_do_env_ao_lado_do_exe(monkeypatch):
    import windows_update, emily_remote
    monkeypatch.delenv("EMILY_PONTE_TOKEN", raising=False)
    monkeypatch.setattr(emily_remote, "_token_gateway", lambda: "tok-do-lado-do-exe")
    assert windows_update._token() == "tok-do-lado-do-exe"


def test_windows_busca_atualizacao_na_oracle(monkeypatch, tmp_path):
    import windows_update, emily_remote
    (tmp_path / "windows-release.json").write_text(json.dumps({"version": "0.0.1", "update_url": "https://x.invalid/windows/update"}))
    import types
    monkeypatch.setattr(windows_update.sys, "_MEIPASS", str(tmp_path), raising=False)
    # Finge Windows só dentro do windows_update, sem trocar o os global
    # (o pathlib do Linux quebra se os.name virar "nt").
    monkeypatch.setattr(windows_update, "os", types.SimpleNamespace(
        name="nt", getenv=os.getenv, environ=os.environ))
    monkeypatch.setattr(emily_remote, "oracle_url", lambda: "https://oracle.exemplo/bridge")
    monkeypatch.setattr(emily_remote, "gateway_fedora", lambda: "https://fedora-desligado.ngrok")
    assert windows_update._config()["update_url"] == "https://oracle.exemplo/bridge/windows/update"
    monkeypatch.setattr(emily_remote, "oracle_url", lambda: "")
    assert windows_update._config()["update_url"] == "https://fedora-desligado.ngrok/windows/update"
