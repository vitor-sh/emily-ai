"""Bugs achados testando na caixa de areia: caminho explícito inexistente não
pode cair numa pasta de app parecida, e a home da caixa tem as pastas pessoais."""

from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))


def test_caminho_inexistente_nao_vira_pasta_de_app(monkeypatch, tmp_path):
    import automacao

    chamado = []
    monkeypatch.setattr(automacao, "_buscar_pasta_de_app",
                        lambda nome: chamado.append(nome) or tmp_path)
    destino = automacao._resolver_destino_criar(str(tmp_path / "nao_existe" / "Desktop"))
    assert destino is None
    assert chamado == []


def test_nome_solto_ainda_procura_pasta_de_app(monkeypatch, tmp_path):
    import automacao

    monkeypatch.setattr(automacao, "_resolver_pastas_do_hint", lambda hint: [])
    monkeypatch.setattr(automacao, "_buscar_pasta_de_app", lambda nome: tmp_path)
    assert automacao._resolver_destino_criar("minecraft") == tmp_path


def test_caminho_existente_continua_valendo(tmp_path):
    import automacao

    assert automacao._resolver_destino_criar(str(tmp_path)) == tmp_path


def test_parece_caminho():
    import automacao

    assert automacao._parece_caminho("/home/x/Desktop")
    assert automacao._parece_caminho("~/Desktop")
    assert automacao._parece_caminho("C:\\Users")
    assert not automacao._parece_caminho("area de trabalho")
    assert not automacao._parece_caminho("minecraft")


def test_caixa_de_areia_pode_reiniciar_com_mesmos_argumentos(monkeypatch):
    import ferramentas
    import laco_ferramentas
    import llm

    monkeypatch.setattr(ferramentas, "executar_estruturado", lambda *_a, **_kw:
                        ferramentas.ResultadoFerramenta("ok", ok=True, mudou=True))
    motor = laco_ferramentas.Motor(catalogo=[])
    args = '{"operacao":"iniciar","sessao":"s1"}'
    for n in (1, 2):
        c = llm.ChamadaFerramenta(str(n), "programacao_caixa_de_areia", args)
        assert not motor.executar([c])[0].repetida
    outra = '{"site":"https://example.com"}'
    assert not motor.executar([llm.ChamadaFerramenta("3", "abrir_site", outra)])[0].repetida
    assert motor.executar([llm.ChamadaFerramenta("4", "abrir_site", outra)])[0].repetida


def test_caixa_cria_pastas_pessoais():
    import emily_sandbox

    assert "Desktop" in emily_sandbox.PASTAS_PESSOAIS
    assert "Downloads" in emily_sandbox.PASTAS_PESSOAIS
