"""Caixa de areia: isolamento do .env, do disco e das ferramentas externas."""
import os

import pytest

import emily_sandbox as sbx


ENV_REAL = """# >>> provedor: omniroute
EMILY_PROVEDOR_OMNIROUTE_BASE=https://exemplo/v1
EMILY_PROVEDOR_OMNIROUTE_CHAVE=MINHA_CHAVE_LLM
# <<< provedor: omniroute
MINHA_CHAVE_LLM=sk-llm
EMILY_PROVEDOR_LLM=omniroute
FIREWORKS_API_KEY=fw
GITHUB_TOKEN=ghp_segredo
AWS_SECRET_ACCESS_KEY=aws
EMILY_PONTE_TOKEN=ponte
EMILY_CLOUD_RPC_KEY=oracle
EMILY_FIREBASE_SERVICE_ACCOUNT=fb
"""


def test_env_filtrado_leva_so_modelos_e_chave_referenciada():
    saida = sbx.filtrar_env(ENV_REAL)
    assert "# >>> provedor: omniroute" in saida and "# <<< provedor: omniroute" in saida
    assert "EMILY_PROVEDOR_OMNIROUTE_CHAVE=MINHA_CHAVE_LLM" in saida
    assert "MINHA_CHAVE_LLM=sk-llm" in saida
    assert "FIREWORKS_API_KEY=fw" in saida
    for nome in ("GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "EMILY_PONTE_TOKEN",
                 "EMILY_CLOUD_RPC_KEY", "EMILY_FIREBASE_SERVICE_ACCOUNT"):
        assert nome not in saida


@pytest.mark.parametrize("nome", ["padrao", "teste-1", "a_b"])
def test_nome_valido(nome):
    assert sbx.nome_valido(nome) == nome


@pytest.mark.parametrize("nome", ["../x", "a b", "", "A" * 40, "/tmp"])
def test_nome_invalido(nome):
    if nome == "":
        assert sbx.nome_valido(nome) == "padrao"
        return
    with pytest.raises(sbx.ErroSandbox):
        sbx.nome_valido(nome)


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="bwrap só existe no Linux")
def test_bwrap_deixa_disco_somente_leitura_e_home_vazio(tmp_path):
    argv = sbx.argv_bwrap(tmp_path, tmp_path / "app", ["python3", "x.py"])
    texto = " ".join(argv)
    assert argv[:4] == ["bwrap", "--ro-bind", "/", "/"]
    assert f"--tmpfs {os.path.expanduser('~')}" in texto
    assert f"--tmpfs /run/user/{os.getuid()}" in texto
    assert "--unshare-pid" in argv and "--new-session" in argv
    for var in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"):
        assert f"--unsetenv {var}" in texto
    # A única pasta gravável é a da caixa.
    graváveis = [argv[i + 1] for i, a in enumerate(argv) if a == "--bind"]
    assert graváveis == [str(tmp_path)]
    assert argv[-2:] == ["python3", "x.py"]


def test_resposta_concluida_ignora_preambulo_com_turno_ocupado():
    base = {"mensagens": [{"autor": "voce", "texto": "oi"},
                          {"autor": "emily", "texto": "Vou abrir a sessão.", "escrevendo": False}]}
    assert not sbx.resposta_concluida(dict(base, ocupada=True), 0)
    assert not sbx.resposta_concluida(dict(base, trabalhando=1), 0)
    assert not sbx.resposta_concluida(dict(base, digitando=True), 0)
    assert not sbx.resposta_concluida(base, 1)
    assert sbx.resposta_concluida(base, 0)


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="caixa de areia só existe no Linux")
def test_dentro_da_caixa_nao_abre_outra(monkeypatch):
    monkeypatch.setenv("EMILY_SANDBOX", "1")
    assert "dentro" in (sbx.disponivel() or "")


def test_ferramentas_externas_bloqueadas_na_caixa(monkeypatch):
    import ferramentas
    for nome in ("controlar_luz", "controlar_tomada", "agendar_casa", "mandar_dm_discord",
                 "github_criar_pr", "oracle_reiniciar", "comando_tv", "programacao_aplicar"):
        assert ferramentas.bloqueada_na_sandbox(nome), nome
    for nome in ("hora_atual", "pesquisar_internet", "programacao_executar", "player_tocar"):
        assert not ferramentas.bloqueada_na_sandbox(nome), nome
    monkeypatch.setenv("EMILY_SANDBOX", "1")
    r = ferramentas.executar_estruturado("controlar_luz", {"acao": "ligar"})
    assert not r.ok and r.erro == "bloqueada_sandbox"


def test_fora_da_caixa_nada_e_bloqueado_por_ela(monkeypatch):
    import ferramentas
    monkeypatch.delenv("EMILY_SANDBOX", raising=False)
    r = ferramentas.executar_estruturado("hora_atual", {})
    assert r.erro != "bloqueada_sandbox"
