"""Permissões "neste chat": liberadas uma vez, valem só na conversa de origem."""
from types import SimpleNamespace

import pytest

import ferramentas
import permissoes as p
import terminal


@pytest.fixture
def prefs(monkeypatch, tmp_path):
    dados = {}
    import preferencias
    monkeypatch.setattr(preferencias, "obter", lambda k, padrao=None: dados.get(k, preferencias._PADROES.get(k, padrao)))
    monkeypatch.setattr(preferencias, "definir", lambda **kw: dados.update(kw) or True)
    monkeypatch.setattr(p, "_arquivo_regras", lambda: tmp_path / "regras.json")
    monkeypatch.setattr(p, "_arquivo_chat", lambda: tmp_path / "chat.json")
    monkeypatch.setattr(p, "sandbox_disponivel", lambda: True)
    # /tmp já é liberada por padrão; sem isso a pasta do teste passaria sozinha.
    monkeypatch.setattr(p, "pastas_padrao", lambda: [])
    p._pendentes_ferramenta.clear()
    return dados


def _ferr(nome, **kw):
    return SimpleNamespace(nome=nome, somente_leitura=False, destrutiva=False, grupo="geral", **kw)


def test_pasta_liberada_vale_so_no_chat(prefs, tmp_path):
    plugins = tmp_path / "Jogo" / "BepInEx" / "plugins"
    plugins.mkdir(parents=True)
    with p.no_chat("web:A"):
        assert not p.dentro_das_liberadas(plugins / "Mod.dll")
        ok, _ = p.conceder_no_chat("pasta", str(plugins))
        assert ok
        assert p.dentro_das_liberadas(plugins / "Mod.dll")
    with p.no_chat("web:B"):
        assert not p.dentro_das_liberadas(plugins / "Mod.dll")
    assert not p.dentro_das_liberadas(plugins / "Mod.dll")


def test_sem_chat_nao_libera(prefs, tmp_path):
    ok, msg = p.conceder_no_chat("pasta", str(tmp_path))
    assert not ok and "chat" in msg


def test_raiz_e_home_nunca(prefs):
    from pathlib import Path
    with p.no_chat("web:A"):
        assert not p.conceder_no_chat("pasta", "/")[0]
        assert not p.conceder_no_chat("pasta", str(Path.home()))[0]


def test_comando_liberado_no_chat_pula_pergunta(prefs):
    cmd = "pkill -f TheFarmerWasReplaced"
    assert p.decidir_comando(cmd).acao == p.PERGUNTAR
    with p.no_chat("web:A"):
        assert p.conceder_no_chat("comando", p.prefixo_para_chat(cmd))[0]
        d = p.decidir_comando(cmd)
        assert d.acao == p.PERMITIR and d.motivo == "liberado neste chat"
        # pkill vale só com os mesmos argumentos: não vira "mata qualquer coisa"
        assert p.decidir_comando("pkill -f firefox").acao == p.PERGUNTAR
    with p.no_chat("web:B"):
        assert p.decidir_comando(cmd).acao == p.PERGUNTAR


def test_bloqueado_continua_bloqueado_mesmo_liberado(prefs, monkeypatch):
    monkeypatch.setattr(terminal, "classificar", lambda c: terminal.BLOQUEADO)
    with p.no_chat("web:A"):
        p.conceder_no_chat("comando", ["dotnet", "build"])
        assert p.decidir_comando("dotnet build").acao == p.PROIBIDO


@pytest.mark.parametrize("prefixo", [["rm"], ["rm", "-rf"], ["sudo", "dnf"], ["pkexec", "cp"],
                                     ["python3"], ["bash"], ["dd", "if=/dev/zero"]])
def test_prefixos_que_nunca_viram_chat(prefs, prefixo):
    with p.no_chat("web:A"):
        assert not p.conceder_no_chat("comando", prefixo)[0]


def test_rm_nao_passa_nem_se_encadeado(prefs):
    with p.no_chat("web:A"):
        p.conceder_no_chat("comando", ["dotnet", "build"])
        assert p.decidir_comando("dotnet build && rm -rf ~/x").acao != p.PERMITIR


def test_ferramenta_liberada_no_chat(prefs):
    f = _ferr("fechar_app")
    prefs["permissoes_modo"] = "sempre_perguntar"
    with p.no_chat("web:A"):
        assert p.decidir_ferramenta(f, {}, modo_atual="sempre_perguntar").acao == p.PERGUNTAR
        p.conceder_no_chat("ferramenta", "fechar_app")
        assert p.decidir_ferramenta(f, {}, modo_atual="sempre_perguntar").acao == p.PERMITIR
    with p.no_chat("web:B"):
        assert p.decidir_ferramenta(f, {}, modo_atual="sempre_perguntar").acao == p.PERGUNTAR


def test_terminal_botao_chat_libera_o_resto_do_chat(prefs, monkeypatch):
    rodados = []
    monkeypatch.setattr(terminal, "_rodar_shell", lambda cmd, *a, **kw: rodados.append((cmd, kw.get("sandbox", False))) or ("ok", True))
    perguntas = []

    def aprovar(pedido):
        perguntas.append(pedido)
        return "chat"

    cmd = "pkill -f TheFarmerWasReplaced"
    with p.no_chat("web:A"):
        terminal.executar(cmd, aprovar=aprovar)
        assert perguntas and "Neste chat" in perguntas[0]["chat"]
        terminal.executar(cmd, aprovar=lambda _: pytest.fail("perguntou de novo"))
    assert len(rodados) == 2 and all(s is False for _, s in rodados)


def test_cartao_sem_chat_nao_mostra_botao(prefs, monkeypatch):
    monkeypatch.setattr(terminal, "_rodar_shell", lambda cmd, *a, **kw: ("ok", True))
    vistos = []
    terminal.executar("pkill -f Jogo", aprovar=lambda d: vistos.append(d) or "sim")
    assert vistos[0]["chat"] == ""


def test_pedir_permissoes_em_lote(prefs, tmp_path):
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    cartoes = []
    with p.no_chat("code:X"):
        texto = ferramentas._pedir_permissoes_chat(
            itens=[{"tipo": "pasta", "valor": str(plugins)},
                   {"tipo": "comando", "valor": "pkill -f TheFarmerWasReplaced"},
                   {"tipo": "ferramenta", "valor": "fechar_app"},
                   {"tipo": "comando", "valor": "rm -rf /tmp/x"}],
            motivo="sessão do mod",
            aprovar=lambda d: cartoes.append(d) or "chat")
        assert "Liberado" in texto and "rm -rf" in texto  # rm fica de fora e é dito
        assert "rm -rf" not in cartoes[0]["detalhe"]
        assert p.dentro_das_liberadas(plugins / "Mod.dll")
        assert p.ferramenta_liberada_no_chat("fechar_app")
        assert p.decidir_comando("pkill -f TheFarmerWasReplaced").acao == p.PERMITIR


def test_pedir_permissoes_negado_nao_libera(prefs, tmp_path):
    with p.no_chat("code:X"):
        texto = ferramentas._pedir_permissoes_chat(
            itens=[{"tipo": "pasta", "valor": str(tmp_path)}], aprovar=lambda d: "nao")
        assert "NEGOU" in texto
        assert not p.permissoes_do_chat()["pastas"]


def test_executar_estruturado_vincula_o_chat(prefs, monkeypatch):
    visto = {}
    monkeypatch.setattr(ferramentas, "_executar_estruturado",
                        lambda n, a, c=None: visto.setdefault("chat", p.chat_atual()))
    ferramentas.executar_estruturado("hora_atual", {}, {"chat_id": "web:Z"})
    assert visto["chat"] == "web:Z"
    assert p.chat_atual() == ""


def test_permissoes_persistem_no_arquivo(prefs, tmp_path):
    with p.no_chat("web:A"):
        p.conceder_no_chat("ferramenta", "fechar_app")
    # outra leitura (ex.: retomada depois de reiniciar) ainda vê
    assert p.permissoes_do_chat("web:A")["ferramentas"] == ["fechar_app"]
    assert p.revogar_chat("web:A")
    assert p.permissoes_do_chat("web:A")["ferramentas"] == []
