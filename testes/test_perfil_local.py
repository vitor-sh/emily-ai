"""Isolamento, preferências e consentimentos do espaço local."""
from __future__ import annotations

import importlib
import json
import os
from pathlib import Path

import pytest

import perfil_local


@pytest.fixture(autouse=True)
def ambiente(monkeypatch):
    monkeypatch.setenv("EMILY_PUBLIC_MODE", "1")
    monkeypatch.setenv("EMILY_USUARIO", "Ana")


def ligar_perfil(monkeypatch, tmp_path, escolhas=None):
    monkeypatch.setenv("EMILY_PUBLIC_HOME", str(tmp_path))
    escolhas = {**(escolhas or {})}
    perfil_local.preparar_dados(tmp_path, "Ana", escolhas)
    perfil_local.aplicar_ambiente(tmp_path, {"experiencia": escolhas})
    return escolhas


def test_perfis_tem_memorias_e_identidades_separadas(monkeypatch, tmp_path):
    import memoria
    caminho_original = memoria.ARQUIVO
    primeiro = tmp_path / "ana"
    segundo = tmp_path / "rafa"
    ligar_perfil(monkeypatch, primeiro)
    importlib.reload(memoria)
    memoria.ARQUIVO = str(primeiro / "dados" / "memoria.json")
    memoria.adicionar_fato("Ana gosta de música synthwave.", usar_llm=False)
    assert memoria.carregar_memoria()["nome_usuario"] == "Ana"
    caminho_ana = Path(memoria.ARQUIVO)
    assert caminho_ana.parent == primeiro / "dados"
    assert memoria.formatar_para_prompt().find("Ana gosta de música synthwave.") >= 0
    from memoria_unificada.config import carregar_config
    from memoria_unificada.integracao import dono_id
    id_ana = dono_id()
    assert carregar_config().habilitada
    assert carregar_config().pasta_dados == primeiro / "dados" / "memoria_unificada"
    assert id_ana.startswith("local-") and id_ana != "vitor"

    monkeypatch.setenv("EMILY_PUBLIC_HOME", str(segundo))
    perfil_local.preparar_dados(segundo, "Rafa", {})
    perfil_local.aplicar_ambiente(segundo, {})
    importlib.reload(memoria)
    memoria.ARQUIVO = str(segundo / "dados" / "memoria.json")
    assert memoria.ARQUIVO != str(caminho_ana)
    assert memoria.carregar_memoria()["nome_usuario"] == "Rafa"
    assert memoria.listar_fatos() == []
    assert dono_id() != id_ana
    assert "Ana gosta de música synthwave" not in memoria.formatar_para_prompt()
    memoria.ARQUIVO = caminho_original


def test_memoria_desligada_nao_le_nem_grava_nem_injeta(monkeypatch, tmp_path):
    ligar_perfil(monkeypatch, tmp_path, {"memoria_ativa": False})
    import memoria
    importlib.reload(memoria)
    arquivo = tmp_path / "dados" / "memoria.json"
    original = json.loads(arquivo.read_text(encoding="utf-8"))
    assert not memoria.adicionar_fato("Não guardar isso", usar_llm=False)
    memoria.salvar_memoria({"nome_usuario": "Outro", "fatos": ["não gravar"]})
    assert memoria.listar_fatos() == []
    assert memoria.formatar_para_prompt() == ""
    memoria.processar_conversa_async("gosto de chá", "entendi")
    memoria.registrar_pedido("teste")
    assert json.loads(arquivo.read_text(encoding="utf-8")) == original
    from memoria_unificada.config import carregar_config
    assert not carregar_config().habilitada
    assert not perfil_local.memoria_ativa()


def test_consentimentos_bloqueiam_catalogo_e_executor(monkeypatch, tmp_path):
    ligar_perfil(monkeypatch, tmp_path)
    assert perfil_local.recurso_bloqueado("ver_tela")
    assert perfil_local.recurso_bloqueado("abrir_app")
    assert perfil_local.recurso_bloqueado("ler_arquivo")
    assert perfil_local.recurso_bloqueado("definir_modo", {"modo": "monitoramento_jogo"})
    assert not perfil_local.recurso_bloqueado("pesquisar_internet")
    assert {"ver_tela", "abrir_app", "ler_arquivo"} <= perfil_local.ferramentas_bloqueadas()

    import mesa_ferramentas
    assert not ({"ver_tela", "abrir_app", "ler_arquivo"} & set(mesa_ferramentas.mesa_geral(extras_base=["ver_tela", "abrir_app", "ler_arquivo"]).base))

    import ferramentas
    class Fake:
        grupo = "geral"
    chamadas = []
    monkeypatch.setitem(ferramentas.CATALOGO, "ver_tela", Fake())
    resultado = ferramentas._executar_estruturado("ver_tela", {}, "modelo")
    assert not resultado.ok and resultado.erro == "consentimento_local_necessario"
    assert not chamadas


def test_salvar_runtime_preserva_dados_e_aplica_sem_reiniciar(monkeypatch, tmp_path):
    ligar_perfil(monkeypatch, tmp_path)
    dados = tmp_path / "dados"
    (dados / "conversas.json").write_text('{"minha":"conversa"}', encoding="utf-8")
    memoria = dados / "memoria.json"
    antes = json.loads(memoria.read_text(encoding="utf-8"))
    antes["fatos"] = ["Já me conhece"]
    memoria.write_text(json.dumps(antes), encoding="utf-8")
    escolhas = perfil_local.salvar_runtime({"estilo": "direta", "tamanho_respostas": "curtas",
        "instrucoes": "Sem enrolação", "memoria_ativa": False,
        "autonomia_experimental": True, "permitir_tela": True})
    assert escolhas["permitir_programas"] is False
    assert os.environ["EMILY_MEMORIA_UNIFICADA"] == "0"
    assert json.loads((dados / "conversas.json").read_text(encoding="utf-8")) == {"minha": "conversa"}
    assert json.loads(memoria.read_text(encoding="utf-8"))["fatos"] == ["Já me conhece"]
    salvo = json.loads((dados / "preferencias.json").read_text(encoding="utf-8"))
    assert salvo["personalidade_extra"] == "Sem enrolação"
    import preferencias
    assert preferencias.obter("personalidade_extra") == "Sem enrolação"
    assert preferencias.obter("autonomia_experimental") is True
    assert salvo["estilo"] == "direta" and salvo["permitir_tela"] is True
    assert "objetiva e prática" in perfil_local.bloco_personalidade()
    assert "A memória está desligada" in perfil_local.bloco_personalidade()
    assert not perfil_local.recurso_bloqueado("ver_tela")
    assert perfil_local.recurso_bloqueado("abrir_app")


def test_perfil_privado_nao_e_afetado(monkeypatch):
    monkeypatch.delenv("EMILY_PUBLIC_MODE", raising=False)
    assert perfil_local.memoria_ativa()
    assert perfil_local.recurso_bloqueado("ver_tela") == ""
    assert perfil_local.ferramentas_bloqueadas() == set()
    assert perfil_local.bloco_personalidade() == ""
    with pytest.raises(ValueError):
        perfil_local.salvar_runtime({})
