"""Kimi gratuito: cliente sem segredo e ponte restrita no relay."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import emily_primeiro_inicio as inicio
import interface_web


@pytest.fixture(autouse=True)
def ambiente_isolado():
    """O perfil aplicado altera variáveis globais do processo de testes."""
    antes = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(antes)


def cfg_kimi():
    return {"nome": "Ana", "provedor": "kimi", "base": "", "modelo": "", "chave": ""}


def test_padrao_kimi_nao_pede_nem_armazena_chave(tmp_path):
    chamadas = []
    def request(cfg, metodo, rota, corpo=None):
        chamadas.append((cfg, metodo, rota, corpo))
        if metodo == "GET":
            return {"data": [{"id": inicio.KIMI_MODELO, "context_window": 1048576}]}
        return {"choices": [{"message": {"role": "assistant", "content": "oi"}}]}
    api = inicio.ApiPrimeiroInicio(tmp_path, request=request)
    estado = api.estado()
    assert estado["provedor"] == "kimi" and estado["modelo"] == inicio.KIMI_MODELO
    assert not estado["tem_chave"] and not estado["configurado"]
    cfg = api._config(cfg_kimi())
    assert cfg["base"] == inicio.KIMI_BASE and cfg["chave"] == ""
    assert cfg["modelo"] == inicio.KIMI_MODELO and cfg["modelos"] == [inicio.KIMI_MODELO]
    assert api.modelos(cfg_kimi())["modelos"] == [inicio.KIMI_MODELO]
    recibo = api.testar(cfg_kimi())["recibo"]
    assert api.concluir(cfg_kimi(), recibo, True)["ok"]
    salvo = inicio.carregar(tmp_path)
    assert salvo["provedor"] == "kimi" and not salvo["chave"]
    texto = (tmp_path / "configuracao.json").read_text(encoding="utf-8")
    assert "NVIDIA_API_KEY" not in texto and "Bearer " not in texto
    assert chamadas[-1][-1]["reasoning_effort"] == "low"


def test_kimi_ignora_destino_modelo_e_chave_injetados():
    cfg = inicio.normalizar({**cfg_kimi(), "base": "https://ativo.example/v1",
                             "modelo": "outro-modelo", "chave": "segredo-que-nao-deve-ficar"})
    assert cfg["base"] == inicio.KIMI_BASE
    assert cfg["modelo"] == inicio.KIMI_MODELO and cfg["chave"] == ""


def test_aplicar_kimi_cria_rotas_e_niveis_sem_chave(tmp_path):
    cfg = inicio.normalizar(cfg_kimi())
    inicio.preparar_dados(tmp_path, cfg["nome"], cfg["experiencia"])
    inicio.aplicar(tmp_path, cfg)
    env = (tmp_path / "provedor.env").read_text(encoding="utf-8")
    assert inicio.KIMI_BASE in env and "SEM_CHAVE=1" in env
    assert "NVIDIA_API_KEY" not in env and "EMILY_PUBLIC_LLM_KEY=" not in env
    assert os.environ["EMILY_PUBLIC_KIMI_KEY"] == "ponte-sem-chave"
    import llm
    assert llm.TABELA_ATIVA == "kimi"
    assert set(llm.PROVEDORES) == {"kimi"}
    assert llm.rota("conversa").modelo == inicio.KIMI_MODELO
    assert llm.rota("visao").provedor == "kimi"
    assert [n["id"] for n in llm.niveis_raciocinio(inicio.KIMI_MODELO)] == ["baixo", "alto", "maximo"]
    assert llm._params_validos("kimi", inicio.KIMI_MODELO, "maximo") == {"reasoning_effort": "max"}
    from limites_modelos import resolve
    assert resolve(inicio.KIMI_MODELO)[0] == 1048576


def _relay():
    spec = importlib.util.spec_from_file_location("relay_publico_teste", Path(__file__).parents[1] / "emily-relay" / "relay.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _app_relay(tmp_path, monkeypatch):
    relay = _relay()
    assert hasattr(relay, "PUBLIC_KIMI_LOCK")
    class Resposta:
        status_code = 200
        headers = {"Content-Type": "text/event-stream"}
        def iter_lines(self, chunk_size=1):
            yield b'data: {"choices":[{"delta":{"content":"oi"}}]}'
            yield b""
            yield b"data: [DONE]"
        def close(self):
            chamadas.append(("fechado",))
    chamadas = []
    def post(url, **kwargs):
        chamadas.append((url, kwargs))
        return Resposta()
    monkeypatch.setattr(relay.requests, "post", post)
    cfg = {"data_dir": str(tmp_path), "public_kimi_key": "segredo-somente-do-servidor",
           "public_kimi_url": "https://integrate.api.nvidia.com/v1",
           "public_kimi_rpm": 5, "public_kimi_daily": 20, "public_kimi_global_daily": 100}
    return relay, relay.create_app(cfg).test_client(), chamadas


def test_relay_kimi_publico_forca_modelo_e_esconde_chave(tmp_path, monkeypatch):
    relay, client, chamadas = _app_relay(tmp_path, monkeypatch)
    models = client.get("/public/kimi/v1/models")
    assert models.status_code == 200 and not models.headers.get("Access-Control-Allow-Origin")
    item = models.get_json()["data"][0]
    assert item["id"] == inicio.KIMI_MODELO and item["context_window"] == 1048576
    resposta = client.post("/public/kimi/v1/chat/completions", json={
        "model": inicio.KIMI_MODELO, "messages": [{"role": "user", "content": "oi"}],
        "stream": True, "max_tokens": 999999, "reasoning_effort": "max",
        "temperature": 0.1})
    assert resposta.status_code == 200 and b"data: [DONE]" in resposta.data
    url, kwargs = chamadas[0]
    assert url.endswith("/chat/completions")
    assert kwargs["headers"]["Authorization"] == "Bearer segredo-somente-do-servidor"
    corpo = kwargs["json"]
    assert corpo["max_tokens"] == 16384 and corpo["reasoning_effort"] == "max"
    assert "temperature" not in corpo and "authorization" not in corpo
    assert not kwargs["allow_redirects"] and kwargs["stream"]


def test_relay_kimi_recusa_outros_modelos_rotas_e_pedidos_invalidos(tmp_path, monkeypatch):
    _, client, chamadas = _app_relay(tmp_path, monkeypatch)
    assert client.post("/public/kimi/v1/chat/completions", json={"model": "outro", "messages": []}).status_code == 400
    assert client.post("/public/kimi/v1/chat/completions", data="não-json").status_code in (400, 415)
    assert client.get("/public/kimi/v1/admin").status_code == 401
    assert not chamadas


def test_relay_kimi_limita_uso_sem_vazar_credencial(tmp_path, monkeypatch):
    _, client, chamadas = _app_relay(tmp_path, monkeypatch)
    for _ in range(5):
        r = client.post("/public/kimi/v1/chat/completions", json={"messages": [{"role": "user", "content": "oi"}]})
        assert r.status_code == 200
        assert r.data.endswith(b"data: [DONE]\n")
    negado = client.post("/public/kimi/v1/chat/completions", json={"messages": [{"role": "user", "content": "oi"}]})
    assert negado.status_code == 429 and "segredo-somente-do-servidor" not in negado.get_data(as_text=True)
    assert len([c for c in chamadas if isinstance(c[0], str) and c[0].startswith('http')]) == 5
    assert client.get("/public/kimi/v1/chat/completions", headers={"Authorization": "Bearer segredo-somente-do-servidor"}).status_code == 404


def test_recibo_do_omniroute_sobrevive_as_chamadas_js(tmp_path, monkeypatch):
    """A WebView pode serializar cada chamada numa API diferente da outra."""
    monkeypatch.setenv("EMILY_PUBLIC_MODE", "1")
    monkeypatch.setenv("EMILY_PUBLIC_HOME", str(tmp_path))
    chamadas = []
    def request(cfg, metodo, rota, corpo=None):
        chamadas.append(corpo)
        return {"choices": [{"message": {"content": "oi"}}]}
    original = inicio.ApiPrimeiroInicio
    monkeypatch.setattr(inicio, "ApiPrimeiroInicio", lambda perfil: original(perfil, request=request))
    api = interface_web.Api(object())
    dados = {"nome": "Rafa", "provedor": "omniroute", "base": "http://127.0.0.1:20128",
             "modelo": "kr/claude-sonnet-5", "chave": "chave-falsa"}
    recibo = api.provedor_publico_testar(dados)["recibo"]
    assert api.provedor_publico_salvar(dados, recibo)["ok"]
    assert len(chamadas) == 1
    salvo = inicio.carregar(tmp_path)
    assert salvo["provedor"] == "omniroute" and salvo["chave"] == "chave-falsa"
    inicio.aplicar(tmp_path, salvo)
    # Recarregar em outro processo simula a reabertura do aplicativo. Um teste
    # anterior que já importou llm não pode fingir essa etapa.
    codigo = """
import llm
assert set(llm.PROVEDORES) == {'publico', 'kimi'}
assert llm.definir_provedor_e_modelo('kimi', 'modelo-antigo-invalido')
assert llm.rota('conversa').modelo == 'moonshotai/kimi-k3.1-pro'
assert llm.definir_provedor_e_modelo('publico', 'kr/claude-sonnet-5')
assert llm.rota('conversa').modelo == 'kr/claude-sonnet-5'
"""
    resultado = subprocess.run([sys.executable, "-c", codigo], cwd=Path(__file__).parents[1],
                               env=dict(os.environ), capture_output=True, text=True, timeout=30)
    assert resultado.returncode == 0, resultado.stderr[-2000:]
