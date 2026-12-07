"""Seleção de velocidade e compatibilidade do gateway Codex da Emily."""
from types import SimpleNamespace

import pytest

import llm
import omniroute_windows


@pytest.fixture
def configuracao_codex(monkeypatch):
    monkeypatch.setitem(llm.PROVEDORES_CONFIG, "openai", SimpleNamespace(tipo="omniroute_codex"))
    monkeypatch.setattr(llm, "_modo_rapido_codex", False)


def test_velocidade_vai_so_para_os_gpt_compativeis_do_gateway(configuracao_codex, monkeypatch):
    pedidos = []
    def criar(**pedido):
        pedidos.append(pedido)
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content="ok"), finish_reason="stop")])
    cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=criar)))
    gateway = llm.ProvedorOpenAI("openai", "http://127.0.0.1:20128/v1", "TESTE")
    outro = llm.ProvedorOpenAI("outro", "https://outro.invalid/v1", "TESTE")
    for p in (gateway, outro):
        monkeypatch.setattr(p, "_obter_cliente", lambda: cliente)
    mensagens = [llm.Mensagem(papel="user", texto="tarefa")]
    gateway.chamar(mensagens, "cx/gpt-6.2-sol", 512, None, "baixo", False)
    assert pedidos[-1]["extra_body"]["service_tier"] == "default"
    llm.definir_modo_rapido_codex(True)
    for modelo in ("cx/gpt-6.2-sol", "codex/gpt-6.2-astra", "cx/gpt-6.1-sol"):
        gateway.chamar(mensagens, modelo, 512, None, "baixo", False)
        assert pedidos[-1]["extra_body"]["service_tier"] == "priority"
    outro.chamar(mensagens, "cx/gpt-6.2-sol", 512, None, "baixo", False)
    assert "service_tier" not in pedidos[-1].get("extra_body", {})
    gateway.chamar(mensagens, "cx/gpt-7-sol", 512, None, "baixo", False)
    assert "service_tier" not in pedidos[-1].get("extra_body", {})
    llm.definir_modo_rapido_codex(False)
    gateway.chamar(mensagens, "cx/gpt-6.2-sol", 512, None, "baixo", False)
    assert pedidos[-1]["extra_body"]["service_tier"] == "default"


@pytest.mark.parametrize(("motivo", "erro"), [
    ("model_not_in_accessible_catalog", llm.ErroModeloCodexIndisponivel),
    ("unsupported parameter service_tier", llm.ErroModoRapidoCodex),
])
def test_recusa_explicita_e_deterministica(configuracao_codex, motivo, erro):
    gateway = llm.ProvedorOpenAI("openai", "http://127.0.0.1:20128/v1", "TESTE")
    class Falha(RuntimeError):
        status_code = 400
    with pytest.raises(erro) as recebida:
        gateway._tratar_erro(Falha(motivo), "cx/gpt-6.2-astra", ["service_tier"])
    assert "OmniRoute" in llm.descrever_erro(recebida.value)


def test_alternancia_global_persiste_so_em_rota_compativel(configuracao_codex, monkeypatch):
    import interface_web
    import preferencias
    chamadas = []
    rota = SimpleNamespace(provedor="openai", modelo="cx/gpt-6.2-sol")
    monkeypatch.setattr(llm, "ROTAS", {"conversa": rota})
    monkeypatch.setattr(preferencias, "definir", lambda **args: chamadas.append(args) or True)
    api = object.__new__(interface_web.Api)
    assert api.definir_modo_rapido_codex(True)
    assert llm._modo_rapido_codex and chamadas == [{"modo_rapido_codex": True}]
    rota.provedor = "outro"
    assert not api.definir_modo_rapido_codex(True)
    assert not api.definir_modo_rapido_codex("false")
    assert len(chamadas) == 1


def test_partida_atualiza_so_o_padrao_antigo_e_preserva_configuracao(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.delenv("CODEX_CLIENT_VERSION", raising=False)
    monkeypatch.setattr(omniroute_windows.Path, "home", lambda: tmp_path)
    cli = tmp_path / "pacote/bin/omniroute.mjs"
    fonte = cli.parent.parent / "src/shared/constants/codexClient.ts"
    fonte.parent.mkdir(parents=True)
    fonte.write_text('export const DEFAULT_CODEX_CLIENT_VERSION = "0.165.0";', encoding="utf-8")
    assert omniroute_windows._versao_codex_omniroute(cli) == "0.166.0"
    legado = tmp_path / ".omniroute"
    legado.mkdir()
    env = legado / ".env"
    env.write_text("CODEX_CLIENT_VERSION=0.170.0\n", encoding="utf-8")
    assert omniroute_windows._versao_codex_omniroute(cli) is None
    monkeypatch.setenv("CODEX_CLIENT_VERSION", "0.174.0")
    assert omniroute_windows._versao_codex_omniroute(cli) == "0.174.0"
    monkeypatch.delenv("CODEX_CLIENT_VERSION")
    env.unlink()
    fonte.write_text('export const DEFAULT_CODEX_CLIENT_VERSION = "0.175.0";', encoding="utf-8")
    assert omniroute_windows._versao_codex_omniroute(cli) is None
