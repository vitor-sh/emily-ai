"""Genshin: no máximo um aviso por marco da versão. Iniciativas e bom dia respeitam a conversa."""
from datetime import datetime, timedelta

import pytest

import iniciativas as ini
import novidades as nov
import rotina


@pytest.fixture(autouse=True)
def isolado(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_ROTINA_DIR", str(tmp_path / "rotina"))
    monkeypatch.setattr(nov, "pasta", lambda: tmp_path)
    monkeypatch.setattr(rotina, "resumo", lambda *a, **k: "")
    yield


def _g(titulo, fonte="Google Notícias", fase=""):
    return {"id": nov.chave(titulo), "titulo": titulo, "tema": "genshin", "tema_nome": "Genshin Impact",
            "fonte": fonte, "nota": 9, "fase": fase}


# ── Genshin: marcos ──────────────────────────────────────────────────

def test_manchetes_repetidas_da_72_nao_voltam_depois_do_marco():
    est = {"fila": [], "entregues": []}
    live = _g("Live especial da versão 7.2 de Genshin é dia 23")
    nov.marcar_marcos(est, [live])
    revelou = _g("Genshin 7.2 revela Mitya e Valeriy, sai dia 4 de novembro")
    assert nov.filtrar_marcos(est, [revelou]) == [revelou]  # marco seguinte passa
    nov.marcar_marcos(est, [revelou])
    repetidas = [
        _g("Versão 7.2 de Genshin chega em novembro com personagens novos - Xbox Achievements"),
        _g("Genshin Impact 7.2 sai dia 4 de novembro"),
        _g("Inven Global: Genshin 7.2 Hour of Ruin release date"),
        _g("Códigos da live 7.2 do Genshin dão 300 Primogems"),
        _g("Live da 7.2 de Genshin vai ser hoje às 9h"),
    ]
    assert nov.filtrar_marcos(est, repetidas) == []
    lancou = _g("Genshin Impact 7.2 já está disponível")
    assert nov.filtrar_marcos(est, [lancou]) == [lancou]
    nov.marcar_marcos(est, [lancou])
    assert nov.filtrar_marcos(est, [_g("Genshin 7.2 out now: patch notes")]) == []


def test_fase_do_modelo_vale_mais_que_as_palavras():
    est = {"marcos_versao": {"7.2": ["live_marcada", "live_revelou"]}}
    assert nov.filtrar_marcos(est, [_g("Genshin 7.2 é destaque", fase="lancou")])
    assert not nov.filtrar_marcos(est, [_g("Genshin 7.2 é destaque", fase="live_revelou")])


def test_um_item_por_marco_no_mesmo_lote_e_leak_segue_normal():
    est = {"marcos_versao": {}}
    a = _g("Live da 7.2 de Genshin marcada pra quinta")
    b = _g("Genshin anuncia live especial da 7.2")
    leak = _g("[GI - 7.3] Novo personagem vazado", fonte="Reddit")
    assert nov.filtrar_marcos(est, [a, b, leak]) == [a, leak]


def test_versao_nova_comeca_do_zero():
    est = {"marcos_versao": {"7.2": ["live_marcada", "live_revelou", "lancou"]}}
    nova = _g("Live especial da versão 7.3 de Genshin")
    assert nov.filtrar_marcos(est, [nova]) == [nova]


def test_estado_antigo_herda_marcos_do_que_ja_foi_entregue(tmp_path):
    nov._gravar_json(nov.ARQ_ESTADO, {"entregues": [
        {"id": "x", "ts": 1, "itens": [_g("Genshin 7.2 revela personagens e sai dia 4")]}]})
    est = nov._estado()
    assert "live_revelou" in est["marcos_versao"]["7.2"]
    assert not nov.filtrar_marcos(est, [_g("Versão 7.2 do Genshin sai dia 4 de novembro")])


def test_entregar_marca_o_marco_e_limpa_a_fila():
    agora = datetime(2026, 10, 25, 16, 0)
    a = _g("Genshin 7.2 revela personagens e sai dia 4")
    b = _g("Versão 7.2 chega dia 4 com banners novos")
    est = nov._estado()
    est["fila"] = [dict(a), dict(b)]
    nov._entregar(est, [a], False, agora, lambda *x: "pc", lambda *x: "texto")
    assert est["fila"] == []
    assert est["marcos_versao"]["7.2"] == ["live_revelou"]


# ── Conversa aberta ──────────────────────────────────────────────────

def _evento(tipo="pausa"):
    return {"tipo": tipo, "chave": f"{tipo}:x", "dados": "x"}


def test_iniciativa_espera_quando_ele_acabou_de_falar_comigo():
    agora = datetime(2026, 10, 26, 1, 30)
    est = ini._estado()
    ok, motivo = ini.permitido(_evento("dormir"), {"presente": True, "conversa_ha_s": 120},
                               est, agora, "01:00")
    assert not ok and "conversando" in motivo
    ok, _ = ini.permitido(_evento("dormir"), {"presente": True, "conversa_ha_s": 40 * 60},
                          est, agora, "01:00")
    assert ok


def test_iniciativa_espera_com_tarefa_em_andamento():
    agora = datetime(2026, 10, 26, 15, 0)
    ok, motivo = ini.permitido(_evento(), {"presente": True, "ocupada": True}, ini._estado(), agora, "01:00")
    assert not ok and "tarefa" in motivo


def test_novidade_espera_conversa_mas_urgente_passa():
    agora = datetime(2026, 10, 26, 15, 0)
    est = nov._estado()
    ctx = {"presente": True, "conversa_ha_s": 60}
    assert nov.decidir(ctx, {}, est, agora, urgente=False)[0] == "esperar"
    assert nov.decidir(dict(ctx, ocupada=True), {}, est, agora, urgente=True)[0] == "esperar"
    assert nov.decidir(ctx, {}, est, agora, urgente=True)[0] == "agora"


def test_ciclo_le_a_ultima_conversa_e_fica_quieta():
    agora = datetime(2026, 10, 26, 1, 40)
    rotina.registrar_conversa("PC", "bora resolver esse bug", agora - timedelta(minutes=3))
    falas = []
    r = ini.ciclo({"presente": True, "online": True}, agora,
                  falar=lambda d, t: falas.append(t) or "Vai dormir", entregar=lambda *a: "pc")
    assert not r["entregue"] and not falas


# ── "Vou ficar até mais tarde" ───────────────────────────────────────

@pytest.mark.parametrize("texto", [
    "eu sei que tá meio tarde ja, mas eu dei uma descansada mais cedo e amanhã vou ficar dboa, "
    "ent queria q ficar até um pouco mais tarde contigo",
    "vou ficar acordado até mais tarde hoje",
    "não vou dormir agora não",
    "bora virar a noite",
])
def test_reconhece_que_ele_vai_ficar_tarde(texto):
    assert rotina.fica_tarde(texto)


@pytest.mark.parametrize("texto", ["vou dormir", "tá tarde, boa noite", "fiquei até tarde ontem jogando"])
def test_nao_confunde_com_ir_dormir(texto):
    assert not rotina.fica_tarde(texto)


def test_bronca_de_sono_respeita_o_combinado():
    agora = datetime(2026, 10, 26, 1, 35)
    rotina.registrar_conversa("PC", "amanhã vou ficar dboa, quero ficar até mais tarde",
                              agora - timedelta(hours=1))
    with rotina._lock:
        dados = rotina._ler()
    ctx = {"presente": True}
    assert ini._evento_dormir(dados, ctx, agora, {}) is None
    assert ini._evento_dormir(dados, ctx, agora + timedelta(hours=2), {}) is not None


def test_bom_dia_nao_sai_se_ele_ja_esta_falando_comigo(monkeypatch):
    agora = datetime(2026, 10, 26, 10, 0)
    with rotina._lock:
        dados = rotina._ler()
        dados["sono"] = [{"dormiu": (agora - timedelta(hours=9)).timestamp(),
                          "acordou": (agora - timedelta(hours=1)).timestamp(), "horas": 8.0}]
        rotina._gravar(dados)
    assert rotina.bom_dia_pendente({"presente": True}, agora)
    rotina.registrar_conversa("celular", "bom dia emily", agora - timedelta(minutes=20))
    assert rotina.bom_dia_pendente({"presente": True}, agora) is None
