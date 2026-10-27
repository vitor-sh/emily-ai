"""Sincronização PC <-> Oracle da memória unificada (dois bancos reais, embeddings falsos)."""
from __future__ import annotations

import pytest

from memoria_unificada import ArmazenamentoMemoria, ConfigMemoria, EventoMemoria, FatoMemoria, JournalMemoria
from memoria_unificada import sincronia as sync

DONO = "vitor"


class EmbeddingsFalsos:
    identificador = "fake:sync"

    def gerar(self, textos):
        return [[1.0, 0.0, 0.0] for _ in textos]


def _lado(tmp_path, nome):
    cfg = ConfigMemoria(habilitada=True, pasta_dados=tmp_path / nome, nome_colecao=f"c_{nome}",
                        provedor_embeddings="ollama", modelo_embeddings="fake")
    return JournalMemoria(cfg), ArmazenamentoMemoria(cfg, EmbeddingsFalsos())


@pytest.fixture
def mundo(tmp_path):
    pc = _lado(tmp_path, "pc")
    oracle = _lado(tmp_path, "oracle")
    estado = sync.EstadoSincronia(tmp_path / "estado.json")

    def enviar(corpo):
        assert corpo["operation"] == "trocar"
        return sync.responder_troca(oracle[0], oracle[1], DONO, corpo["args"])

    def trocar():
        total = None
        for _ in range(10):
            total = sync.trocar_uma_vez(pc[0], pc[1], DONO, estado, enviar)
            if not total["mais"]:
                break
        return total

    return pc, oracle, estado, trocar


def _evento(texto, canal="web", papel="user", **kw):
    return EventoMemoria(owner_user_id=DONO, papel=papel, texto=texto, canal=canal, **kw)


def _textos(journal):
    return sorted(e.texto for e in journal.listar_recentes(DONO, limite=100))


def test_eventos_atravessam_nos_dois_sentidos_sem_duplicar(mundo):
    pc, oracle, _, trocar = mundo
    pc[0].adicionar(_evento("fala do pc"))
    oracle[0].adicionar(_evento("fala do celular", canal="android"))
    trocar()
    assert _textos(pc[0]) == _textos(oracle[0]) == ["fala do celular", "fala do pc"]
    trocar()
    trocar()
    assert len(_textos(pc[0])) == len(_textos(oracle[0])) == 2


def test_evento_recebido_nao_volta_como_eco(mundo):
    pc, oracle, estado, trocar = mundo
    oracle[0].adicionar(_evento("so da oracle", canal="android"))
    trocar()
    envio = sync.exportar(pc[0], pc[1], DONO, estado.local_eventos, estado.local_fatos)
    assert [e["texto"] for e in envio["eventos"]] == ["so da oracle"] or envio["eventos"] == []
    trocar()
    assert len(_textos(oracle[0])) == 1


def test_evento_importado_nao_gera_lote_de_extracao(mundo):
    pc, oracle, _, trocar = mundo
    for i in range(8):
        oracle[0].adicionar(_evento(f"mensagem {i}", canal="android"))
    trocar()
    assert pc[0].contar_nao_processados(DONO, "owner_private", "general") == 0


def test_fatos_atravessam_e_esquecer_tambem(mundo):
    pc, oracle, _, trocar = mundo
    fato = FatoMemoria(owner_user_id=DONO, texto="gosta de cafe", importancia=5, canal_origem="android")
    oracle[1].salvar(fato)
    trocar()
    assert [f.texto for f in pc[1].listar(DONO)] == ["gosta de cafe"]
    pc[1].esquecer(DONO, fato.id)
    trocar()
    assert oracle[1].listar(DONO) == []
    assert oracle[1].obter(DONO, fato.id).status == "forgotten"


def test_fato_mais_recente_vence_nos_dois_lados(mundo):
    pc, oracle, _, trocar = mundo
    antigo = FatoMemoria(owner_user_id=DONO, texto="mora em BH", importancia=5, canal_origem="web",
                         atualizado_em=100.0)
    oracle[1].salvar(antigo)
    trocar()
    novo = FatoMemoria(owner_user_id=DONO, texto="mora em BH", importancia=5, canal_origem="web",
                       id=antigo.id, atualizado_em=900.0, status="superseded")
    pc[1].salvar(novo)
    trocar()
    assert oracle[1].obter(DONO, antigo.id).status == "superseded"
    envelhecido = FatoMemoria(owner_user_id=DONO, texto="mora em BH", importancia=5, canal_origem="web",
                              id=antigo.id, atualizado_em=500.0, status="active")
    assert oracle[1].mesclar_fatos(DONO, [envelhecido]) == 0
    assert oracle[1].obter(DONO, antigo.id).status == "superseded"


def test_memoria_de_outra_pessoa_e_pool_de_codigo_nao_atravessam(mundo):
    pc, oracle, _, trocar = mundo
    pc[0].adicionar(EventoMemoria(owner_user_id="discord:42", papel="user", texto="segredo alheio",
                                  canal="discord"))
    pc[0].adicionar(_evento("codigo", memory_pool="code"))
    pc[1].salvar(FatoMemoria(owner_user_id="discord:42", texto="fato alheio", importancia=3, canal_origem="discord"))
    trocar()
    assert oracle[0].contar_eventos("discord:42") == 0
    assert oracle[0].listar_recentes(DONO, limite=10, pools=("code",)) == []
    assert oracle[1].contar("discord:42") == 0


def test_evento_invalido_e_ignorado_sem_derrubar_o_lote(mundo):
    pc, oracle, _, _ = mundo
    ruim = {"id": "x", "papel": "alien", "texto": "oi", "canal": "web", "timestamp": 1}
    bom = sync._evento_dict(_evento("bom"))
    r = sync.aplicar(oracle[0], oracle[1], DONO, [ruim, bom, "lixo"], [], 0.0)
    assert r["eventos_ok"] and r["eventos_novos"] == 1


def test_mais_de_um_lote_e_repetido_ate_acabar(mundo, monkeypatch):
    pc, oracle, _, trocar = mundo
    monkeypatch.setattr(sync, "LIMITE_EVENTOS", 5)
    for i in range(12):
        pc[0].adicionar(_evento(f"m{i}"))
    trocar()
    assert oracle[0].contar_eventos(DONO) == 12


def test_cursor_so_avanca_se_a_oracle_aceitou(mundo):
    pc, oracle, estado, _ = mundo
    pc[0].adicionar(_evento("nao pode perder"))

    def falha(_corpo):
        raise ConnectionError("Oracle fora do ar")

    with pytest.raises(ConnectionError):
        sync.trocar_uma_vez(pc[0], pc[1], DONO, estado, falha)
    assert estado.local_eventos == 0.0
    sync.trocar_uma_vez(pc[0], pc[1], DONO, estado, lambda c: sync.responder_troca(oracle[0], oracle[1], DONO, c["args"]))
    assert oracle[0].contar_eventos(DONO) == 1 and estado.local_eventos > 0


def test_estado_dos_cursores_sobrevive_a_reinicio(tmp_path):
    e = sync.EstadoSincronia(tmp_path / "e.json")
    e.local_eventos, e.remoto_fatos = 12.5, 7.0
    e.salvar()
    outro = sync.EstadoSincronia(tmp_path / "e.json")
    assert (outro.local_eventos, outro.remoto_fatos) == (12.5, 7.0)


def test_empate_de_instante_nao_perde_itens_no_corte_do_lote(mundo, monkeypatch):
    pc, oracle, _, trocar = mundo
    monkeypatch.setattr(sync, "LIMITE_EVENTOS", 2)
    monkeypatch.setattr(sync, "LIMITE_FATOS", 2)
    for i in range(5):
        pc[0].adicionar(_evento(f"empate {i}"))
        pc[1].salvar(FatoMemoria(owner_user_id=DONO, texto=f"fato {i}", importancia=3,
                                 canal_origem="web", atualizado_em=500.0))
    with pc[0]._conectar() as conexao:
        conexao.execute("UPDATE eventos SET inserido_em = 100.0")
    trocar()
    assert oracle[0].contar_eventos(DONO) == 5
    assert len(oracle[1].listar(DONO)) == 5


def test_aplicar_preferencias_e_a_mesma_regra_do_pc():
    from personalidade_emily import aplicar_preferencias
    assert aplicar_preferencias("Oi Vitor", "", "") == "Oi Vitor"
    assert aplicar_preferencias("Oi Vitor", "Ana", "") == "Oi Ana"
    com_extra = aplicar_preferencias("Oi Vitor", "Vitor", "fale curto")
    assert com_extra.startswith("Oi Vitor") and "fale curto" in com_extra and "<instrucoes_do_usuario>" in com_extra
