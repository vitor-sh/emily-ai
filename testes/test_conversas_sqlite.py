"""SQLite no lugar do JSON, fixar/arquivar e busca no conteúdo dos chats."""
import json
import sqlite3

import pytest

import conversas


@pytest.fixture
def isolado(monkeypatch, tmp_path):
    monkeypatch.setattr(conversas, "ARQUIVO", tmp_path / "conversas.json")
    conversas.recarregar()
    yield tmp_path
    conversas.recarregar()


def _json_antigo(caminho, n=3):
    dados = {"versao": 1, "conversas": [
        {"id": f"c{i}", "titulo": f"Conversa {i}", "criada": i, "mexida": 100 + i,
         "ramo": 0, "mensagens": [{"papel": "user", "texto": f"oi {i}", "quando": i}]}
        for i in range(n)], "apagadas": {"velha": 50.0}}
    caminho.write_text(json.dumps(dados), encoding="utf-8")
    return dados


def test_migra_json_antigo_sem_perder_nada_e_guarda_backup(isolado):
    _json_antigo(isolado / "conversas.json")
    lista = conversas.listar()
    assert [c["id"] for c in lista] == ["c2", "c1", "c0"]
    assert conversas.abrir("c1")[0]["texto"] == "oi 1"
    assert {a["id"] for a in conversas.listar_apagadas()} == {"velha"}
    assert (isolado / "conversas.db").exists()
    assert not (isolado / "conversas.json").exists()
    backup = json.loads((isolado / "conversas.antes-do-sqlite.json").read_text())
    assert len(backup["conversas"]) == 3


def test_migracao_roda_uma_vez_so(isolado):
    _json_antigo(isolado / "conversas.json")
    conversas.listar()
    # Um JSON que reapareça depois não sobrescreve o banco.
    (isolado / "conversas.json").write_text(json.dumps({"versao": 1, "conversas": []}))
    conversas.recarregar()
    conversas._con = None
    assert len(conversas.listar()) == 3


def test_json_corrompido_vira_quebrado_e_comeca_limpo(isolado):
    (isolado / "conversas.json").write_text("{nao é json", encoding="utf-8")
    assert conversas.listar() == []
    assert (isolado / "conversas.quebrado.json").exists()


def test_grava_so_a_conversa_mexida(isolado):
    a = conversas.criar("primeira")
    b = conversas.criar("segunda")
    conversas.acrescentar(a, "user", "oi a")
    conversas.acrescentar(b, "user", "oi b")
    con = sqlite3.connect(isolado / "conversas.db")
    antes = dict(con.execute("SELECT id, dados FROM conversas").fetchall())
    conversas.acrescentar(a, "emily", "resposta a")
    depois = dict(con.execute("SELECT id, dados FROM conversas").fetchall())
    con.close()
    assert depois[b] == antes[b]
    assert depois[a] != antes[a]


def test_outro_processo_ve_a_mudanca(isolado):
    cid = conversas.criar("x")
    conversas.acrescentar(cid, "user", "oi")
    # Simula outro processo gravando direto no banco.
    con = sqlite3.connect(isolado / "conversas.db")
    dados = json.loads(con.execute("SELECT dados FROM conversas WHERE id=?", (cid,)).fetchone()[0])
    dados["titulo"] = "mudado lá fora"
    con.execute("UPDATE conversas SET dados=? WHERE id=?", (json.dumps(dados), cid))
    con.execute("UPDATE meta SET valor = CAST(valor AS INTEGER) + 1 WHERE chave='geracao'")
    con.commit()
    con.close()
    assert next(c for c in conversas.listar() if c["id"] == cid)["titulo"] == "mudado lá fora"


def test_nao_apaga_conversa_calada_ao_passar_do_teto(isolado, monkeypatch):
    monkeypatch.setattr(conversas, "MAX_CONVERSAS", 3)
    ids = [conversas.criar(f"c{i}") for i in range(6)]
    assert {c["id"] for c in conversas.listar()} == set(ids)


def test_fixar_e_arquivar(isolado):
    a, b = conversas.criar("a"), conversas.criar("b")
    mexida = next(c for c in conversas.listar() if c["id"] == a)["mexida"]
    assert conversas.fixar(a)
    meta = {c["id"]: c for c in conversas.listar()}
    assert meta[a]["fixada"] and not meta[b]["fixada"]
    assert meta[a]["mexida"] == mexida  # organizar não conta como edição
    assert conversas.arquivar(a)
    meta = {c["id"]: c for c in conversas.listar()}
    assert meta[a]["arquivada"] and not meta[a]["fixada"]
    assert conversas.arquivar(a, False)
    assert not {c["id"]: c for c in conversas.listar()}[a]["arquivada"]
    assert not conversas.fixar("nao-existe")


def test_sync_do_celular_preserva_fixar_e_arquivar(isolado):
    cid = conversas.criar("x")
    conversas.acrescentar(cid, "user", "oi")
    conversas.fixar(cid)
    ok = conversas.gravar_externa(cid, "x", 1, 10**10,
                                  [{"papel": "user", "texto": "oi", "quando": 1}])
    assert ok
    assert next(c for c in conversas.listar() if c["id"] == cid)["fixada"]


def test_busca_no_conteudo_sem_acento_e_com_todas_as_palavras(isolado):
    a = conversas.criar("receita")
    conversas.acrescentar(a, "user", "como faço pão de queijo")
    conversas.acrescentar(a, "emily", "Usa polvilho azedo e muito queijo, Vitor.")
    b = conversas.criar("outra")
    conversas.acrescentar(b, "user", "configuração do Discord")
    conversas.arquivar(b)

    achou = conversas.buscar("POLVILHO queijo")
    assert [r["id"] for r in achou] == [a]
    assert achou[0]["onde"] == "mensagem" and "polvilho" in achou[0]["trecho"].lower()
    # Sem acento acha com acento, e arquivada também entra.
    arq = conversas.buscar("configuracao")
    assert [r["id"] for r in arq] == [b] and arq[0]["arquivada"]
    assert conversas.buscar("queijo discord") == []
    assert conversas.buscar("   ") == []


def test_regenerar_continua_funcionando_no_banco(isolado):
    cid = conversas.criar("x")
    conversas.acrescentar(cid, "user", "pergunta")
    conversas.acrescentar(cid, "emily", "resposta velha")
    originais = conversas.abrir(cid)
    corte = conversas.truncar_para_regenerar(cid, 1)
    assert corte and len(conversas.abrir(cid)) == 1
    conversas.recarregar()
    assert len(conversas.abrir(cid)) == 1
    assert conversas.restaurar_regeneracao_falha(cid, corte["indice_usuario"],
                                                 corte["ramo"], originais)
    assert conversas.abrir(cid)[-1]["texto"] == "resposta velha"


def test_migracao_da_memoria_le_o_banco(isolado, monkeypatch):
    from memoria_unificada import migracao
    cid = conversas.criar("x")
    conversas.acrescentar(cid, "user", "lembra disso")
    monkeypatch.setattr(migracao, "CAMINHO_CONVERSAS", isolado / "conversas.json")
    dados = migracao._ler_conversas_web(isolado / "conversas.json")
    assert dados["conversas"][0]["mensagens"][0]["texto"] == "lembra disso"
