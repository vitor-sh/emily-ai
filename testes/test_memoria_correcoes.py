"""Memória unificada: correções do Vitor substituem o antigo, datas reais e código resumido."""
import json
import math
from datetime import datetime, timedelta

import pytest

import iniciativas
import rotina
from memoria_unificada import (
    ArmazenamentoMemoria, ConfigMemoria, EventoMemoria, ExtratorMemoria,
    FatoMemoria, JournalMemoria, ProcessadorLote,
)

SEG = datetime(2026, 10, 19)


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_ROTINA_DIR", str(tmp_path))
    rotina._cache.update(ts=0, bloco="")
    return tmp_path


# ── Humor da rotina ──────────────────────────────────────────────────

@pytest.mark.parametrize("frase", [
    "Uai, mas eu nem to mais com dor de cabeça emily, eu tinha te dito que ja passou",
    "a dor de cabeça já passou",
    "não tô mais com dor de cabeça",
    "ontem eu tava com dor de cabeça",
])
def test_melhora_ou_passado_nao_registra_humor(frase):
    assert "dor de cabeça" not in rotina.humor_de(frase)


def test_humor_atual_continua_detectado():
    assert rotina.humor_de("tô com dor de cabeça") == ["dor de cabeça"]
    assert rotina.humor_de("acordei com dor de cabeça hoje, tô cansado")
    assert "estressado" in rotina.humor_de("não tô bem, tô estressado")
    assert rotina.humor_passou("não tô bem, tô estressado") == []


def test_ja_passou_encerra_e_resumo_mostra_dia_real(pasta):
    ontem = SEG.replace(hour=10)
    rotina.registrar_conversa("web", "tô com dor de cabeça", ontem)
    rotina.registrar_conversa("web", "tô estressado demais", ontem + timedelta(minutes=5))
    hoje = SEG + timedelta(days=1, hours=16)
    rotina.registrar_conversa("discord", "nem to mais com dor de cabeça, já passou", hoje)
    dados = rotina._ler()
    dor = [h for h in dados["humor"] if h["rotulo"] == "dor de cabeça"]
    assert len(dor) == 1 and dor[0].get("passou")
    assert not [h for h in dados["humor"] if h["rotulo"] == "estressado"][0].get("passou")
    texto = rotina.resumo(hoje + timedelta(minutes=1))
    assert "dor de cabeça (ontem 10:00), ele disse que já passou" in texto
    assert "há " not in texto.split("Como ele disse que tava")[1].split("\n")[0]
    # não puxa conversa de "melhorou?" sobre algo que já passou
    evento = iniciativas._evento_humor(dados, {"presente": True}, ontem + timedelta(hours=4),
                                       {"vistos": []})
    assert evento is None or "dor de cabeça" not in evento["dados"]


def test_melhorei_generico_encerra_os_ruins(pasta):
    t = SEG.replace(hour=10)
    rotina.registrar_conversa("web", "tô cansado e estressado", t)
    rotina.registrar_conversa("android", "já me sinto melhor", t + timedelta(hours=2))
    assert all(h.get("passou") for h in rotina._ler()["humor"])


def test_oracle_recebe_o_que_passou_vindo_do_pc(pasta):
    rotina.registrar_conversa("web", "tô com dor de cabeça", datetime.now() - timedelta(hours=3))
    rotina.atender({"acao": "conversa", "canal": "web", "categorias": [],
                    "humor": [], "humor_passou": ["dor de cabeça", "inventado"]})
    assert rotina._ler()["humor"][0].get("passou")


# ── Extração de fatos ────────────────────────────────────────────────

class EmbeddingsFake:
    identificador = "fake:correcoes"

    def gerar(self, textos):
        saida = []
        for texto in textos:
            base = [1.0, 0.3 if "cabe" in texto.lower() else 0.0, 0.1]
            n = math.sqrt(sum(v * v for v in base))
            saida.append([v / n for v in base])
        return saida


def _infra(tmp_path, chamar):
    config = ConfigMemoria(pasta_dados=tmp_path / "dados", nome_colecao="emily_corr",
                           provedor_embeddings="ollama", modelo_embeddings="fake",
                           eventos_por_extracao=4, max_eventos_por_lote=10,
                           max_chars_por_lote=5000, tentativas_extracao=3, fila_maxima=10)
    journal = JournalMemoria(config)
    storage = ArmazenamentoMemoria(config, EmbeddingsFake())
    proc = ProcessadorLote(journal, storage, ExtratorMemoria(chamar_llm=chamar), max_tentativas=3)
    return journal, storage, proc


def _fato(texto, ids, topico="health", supersedes=()):
    return {"text": texto, "importance": 6, "entities": ["Vitor"], "subject": "Vitor",
            "topic": topico, "confidence": 0.9, "source_event_ids": list(ids),
            "supersedes": list(supersedes)}


def test_correcao_substitui_fato_antigo(tmp_path):
    prompts = []
    antigo = FatoMemoria(owner_user_id="vitor", texto="Vitor está com dor de cabeça",
                         importancia=6, canal_origem="web", id="mem_antigo", topico="health")

    def chamar(**kw):
        prompts.append(kw["prompt"])
        return json.dumps({"facts": [_fato("Vitor teve dor de cabeça em 19/10/2026, já passou",
                                           ["u1"], supersedes=["mem_antigo", "mem_inexistente"])]})

    journal, storage, proc = _infra(tmp_path, chamar)
    storage.salvar(antigo)
    journal.adicionar(EventoMemoria(owner_user_id="vitor", papel="user", canal="discord",
                                    texto="nem to mais com dor de cabeça, já passou", id="u1",
                                    timestamp=datetime(2026, 10, 20, 16).timestamp()))
    lote = journal.criar_lote("vitor", "owner_private", "general", 10, 5000)
    assert proc.processar(lote.id)
    assert "[mem_antigo]" in prompts[0] and "20/10/2026 16:00" in prompts[0]
    velho = storage.obter("vitor", "mem_antigo")
    assert velho.status == "superseded" and velho.superseded_by


def test_emily_sozinha_nao_substitui_nada(tmp_path):
    def chamar(**kw):
        return json.dumps({"facts": [dict(_fato("Emily vai lembrar de perguntar", ["a1"],
                                                topico="commitment", supersedes=["mem_x"]),
                                          subject="Emily")]})
    journal, storage, proc = _infra(tmp_path, chamar)
    storage.salvar(FatoMemoria(owner_user_id="vitor", texto="Vitor está com dor de cabeça",
                               importancia=6, canal_origem="web", id="mem_x", topico="health"))
    journal.adicionar(EventoMemoria(owner_user_id="vitor", papel="assistant", canal="web",
                                    texto="vou lembrar de perguntar da dor de cabeça", id="a1"))
    assert proc.processar(journal.criar_lote("vitor", "owner_private", "general", 10, 5000).id)
    assert storage.obter("vitor", "mem_x").status == "active"


def test_tarefa_de_codigo_vira_frase_curta(tmp_path):
    longo = "Emily alterou " + ", ".join(f"arquivo{i}.py" for i in range(40))
    resposta = json.dumps({"facts": [
        _fato("Emily corrigiu a memória unificada", ["u1"], topico="completed_work"),
        _fato(longo, ["u1"], topico="completed_work"),
        _fato("Vitor prefere testes em pytest", ["u1"], topico="technical_preference"),
        _fato("Vitor decidiu usar SQLite", ["u1"], topico="architecture_decision"),
    ]})
    journal, _, _ = _infra(tmp_path, lambda **_: resposta)
    journal.adicionar(EventoMemoria(owner_user_id="vitor", papel="user", canal="web",
                                    texto="corrige a memória", id="u1", memory_pool="code"))
    lote = journal.criar_lote("vitor", "owner_private", "code", 10, 5000)
    fatos = ExtratorMemoria(chamar_llm=lambda **_: resposta).extrair(lote)
    assert [f.texto for f in fatos] == ["Emily corrigiu a memória unificada",
                                        "Vitor prefere testes em pytest"]
