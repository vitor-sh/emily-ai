"""Emily puxando conversa sozinha: gatilhos, freios e entrega."""
from datetime import datetime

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


def _dados(**extra):
    d = rotina._vazio()
    d.update(extra)
    return d


def _est():
    return ini._estado()


TARDE = datetime(2026, 10, 20, 16, 0)
NOITE = datetime(2026, 10, 21, 1, 30)
LINUX = {"online": True, "presente": True, "jogando": ""}
FALA = lambda dados, tipo: f"fala de {tipo}"  # noqa: E731


def _partida(fim, vitoria=True, ident="BR1_1", camp="Irelia"):
    return {"id": ident, "fim": fim, "duracao_min": 28, "campeao": camp, "vitoria": vitoria,
            "kda": "10/2/5", "fila": "ranqueada solo", "remake": False}


# ── Gatilhos ─────────────────────────────────────────────────────────

def test_partida_de_lol_que_acabou_vira_comentario():
    d = _dados(lol={"partidas": [_partida(TARDE.timestamp() - 600)]})
    ev = ini.detectar(LINUX, d, _est(), TARDE)
    assert ev[0]["tipo"] == "lol" and "Irelia" in ev[0]["dados"] and "vitória" in ev[0]["dados"]


def test_partida_velha_ou_remake_nao_comenta():
    velha = _partida(TARDE.timestamp() - 5 * 3600)
    remake = dict(_partida(TARDE.timestamp() - 300, ident="BR1_2"), remake=True)
    d = _dados(lol={"partidas": [velha, remake]})
    assert not [e for e in ini.detectar(LINUX, d, _est(), TARDE) if e["tipo"] == "lol"]


def test_passou_da_hora_e_acordado_manda_dormir():
    ev = ini.detectar(LINUX, _dados(), _est(), NOITE)
    assert ev[0]["tipo"] == "dormir"


def test_dormindo_de_madrugada_nao_gera_nada():
    longe = {"online": False, "presente": False, "celular_em_uso": False}
    assert ini.detectar(longe, _dados(), _est(), NOITE) == []


def test_bateria_baixa_de_noite():
    agora = datetime(2026, 10, 20, 23, 0)
    d = _dados(celular={"bateria": 18, "carregando": False, "ts": agora.timestamp() - 60})
    tipos = [e["tipo"] for e in ini.detectar(LINUX, d, _est(), agora)]
    assert "bateria" in tipos
    d["celular"]["carregando"] = True
    assert "bateria" not in [e["tipo"] for e in ini.detectar(LINUX, d, _est(), agora)]


def test_dor_de_cabeca_de_umas_horas_atras_pergunta_se_melhorou():
    d = _dados(humor=[{"rotulo": "dor de cabeça", "ts": TARDE.timestamp() - 3 * 3600}])
    assert "humor" in [e["tipo"] for e in ini.detectar(LINUX, d, _est(), TARDE)]


def test_jogo_novo_comenta_mas_lol_nao():
    ctx = dict(LINUX, jogando="PEAK", em_call="geral")
    assert ini.detectar(ctx, _dados(), _est(), TARDE)[0]["tipo"] == "jogo"
    ctx = dict(LINUX, jogando="League of Legends")
    assert "jogo" not in [e["tipo"] for e in ini.detectar(ctx, _dados(), _est(), TARDE)]


def test_muito_tempo_no_pc_sem_pausa():
    eventos = [{"ts": TARDE.timestamp() - 3 * 3600, "estado": "linux", "jogo": "", "call": False}]
    assert "pausa" in [e["tipo"] for e in ini.detectar(LINUX, _dados(eventos=eventos), _est(), TARDE)]


def test_voltou_depois_de_sumir_a_tarde():
    agora = datetime(2026, 10, 20, 19, 0)
    atividade = [[datetime(2026, 10, 20, 11, 0).timestamp(), "pc"], [agora.timestamp() - 120, "pc"]]
    assert "voltou" in [e["tipo"] for e in ini.detectar(LINUX, _dados(atividade=atividade), _est(), agora)]


def test_buraco_da_noite_nao_conta_como_sumico():
    agora = datetime(2026, 10, 20, 13, 0)
    atividade = [[datetime(2026, 10, 20, 1, 0).timestamp(), "pc"], [agora.timestamp() - 120, "pc"]]
    assert "voltou" not in [e["tipo"] for e in ini.detectar(LINUX, _dados(atividade=atividade), _est(), agora)]


def test_hora_de_dormir_usa_o_combinado_ou_o_aprendido_mais_cedo(monkeypatch):
    monkeypatch.setattr(rotina, "dormir_aprendido", lambda *a: "03:00")
    assert ini.hora_de_dormir(_dados(), NOITE) == "01:00"
    monkeypatch.setattr(rotina, "dormir_aprendido", lambda *a: "00:00")
    assert ini.hora_de_dormir(_dados(), NOITE) == "00:00"


# ── Freios ───────────────────────────────────────────────────────────

def _feita(tipo, ts, agora):
    return {"id": "x", "tipo": tipo, "ts": ts, "dia": agora.strftime("%Y-%m-%d"), "noite": ini._noite(agora)}


def test_nunca_no_meio_da_partida():
    ev = {"tipo": "pausa", "chave": "p"}
    ctx = dict(LINUX, jogando="League of Legends", jogo_estado="In Game")
    assert not ini.permitido(ev, ctx, _est(), TARDE, "01:00")[0]
    # no lobby pode
    ctx["jogo_estado"] = "In Lobby"
    assert ini.permitido(ev, ctx, _est(), TARDE, "01:00")[0]


def test_nao_puxa_conversa_com_pergunta_esperando():
    assert not ini.permitido({"tipo": "lol", "chave": "l"}, dict(LINUX, pendente=True), _est(), TARDE, "01:00")[0]


def test_limite_de_8_por_dia_sem_contar_bronca():
    est = _est()
    est["feitas"] = [_feita("jogo", TARDE.timestamp() - 3600 * (i + 1), TARDE) for i in range(8)]
    assert not ini.permitido({"tipo": "humor", "chave": "h"}, LINUX, est, TARDE, "01:00")[0]
    noite = datetime(2026, 10, 20, 23, 30)
    assert ini.permitido({"tipo": "bateria", "chave": "b"}, LINUX, est, noite, "01:00")[0]


def test_intervalo_minimo_mas_lol_pode_vir_mais_perto():
    est = _est()
    est["feitas"] = [_feita("jogo", TARDE.timestamp() - 20 * 60, TARDE)]
    assert not ini.permitido({"tipo": "humor", "chave": "h"}, LINUX, est, TARDE, "01:00")[0]
    assert ini.permitido({"tipo": "lol", "chave": "l"}, LINUX, est, TARDE, "01:00")[0]


def test_madrugada_so_bronca_de_sono():
    assert not ini.permitido({"tipo": "lol", "chave": "l"}, LINUX, _est(), NOITE, "01:00")[0]
    assert ini.permitido({"tipo": "dormir", "chave": "d"}, LINUX, _est(), NOITE, "01:00")[0]


def test_no_maximo_duas_broncas_de_sono_por_noite():
    est = _est()
    est["feitas"] = [_feita("dormir", NOITE.timestamp() - 3 * 3600, NOITE),
                     _feita("dormir", NOITE.timestamp() - 2 * 3600, NOITE)]
    assert not ini.permitido({"tipo": "dormir", "chave": "d"}, LINUX, est, NOITE, "01:00")[0]


def test_ignorar_tres_vezes_esfria_o_tipo():
    with nov._lock:
        est = _est()
        est["feitas"] = [{"id": f"ini-{i}", "tipo": "pausa", "ts": 0, "dia": "", "noite": ""} for i in range(3)]
        ini._gravar(est)
    for i in range(3):
        ini.retorno(f"ini-{i}", False, TARDE)
    assert not ini.permitido({"tipo": "pausa", "chave": "p"}, LINUX, _est(), TARDE, "01:00")[0]


# ── Ciclo completo ───────────────────────────────────────────────────

def _gravar_rotina(d):
    with rotina._lock:
        rotina._gravar(d)


def test_ciclo_entrega_e_nao_repete_o_mesmo_evento():
    _gravar_rotina(_dados(lol={"partidas": [_partida(TARDE.timestamp() - 600)]}))
    entregas = []
    entregar = lambda itens, texto, ev, ident: entregas.append((ev["tipo"], texto, ident)) or "pc"  # noqa: E731
    r = ini.ciclo(LINUX, TARDE, falar=FALA, entregar=entregar)
    assert r["entregue"] == "pc" and entregas[0][:2] == ("lol", "fala de lol")
    assert entregas[0][2].startswith("ini-")
    r = ini.ciclo(LINUX, datetime(2026, 10, 20, 17, 0), falar=FALA, entregar=entregar)
    assert len(entregas) == 1


def test_modelo_pode_decidir_ficar_quieta():
    _gravar_rotina(_dados(lol={"partidas": [_partida(TARDE.timestamp() - 600)]}))
    entregas = []
    r = ini.ciclo(LINUX, TARDE, falar=lambda d, t: "PULAR",
                  entregar=lambda *a: entregas.append(a) or "pc")
    assert not entregas and "não valia" in r["motivo"]


def test_sem_modelo_nao_manda_dados_crus():
    ev = {"tipo": "lol", "chave": "x", "dados": "Partida: Irelia 10/2/5"}
    assert ini.escrever(ev, "", lambda d, t: d) == ""


def test_entrega_padrao_usa_os_canais_das_novidades(monkeypatch):
    _gravar_rotina(_dados(lol={"partidas": [_partida(TARDE.timestamp() - 600)]}))
    chamados = []
    monkeypatch.setattr(nov, "_avisar_pc", lambda *a: (False, "PC desligado"))
    monkeypatch.setattr(nov, "_chamar_celular", lambda ident, chamada, texto: chamados.append((ident, chamada)))
    longe = {"online": False, "presente": False, "celular_em_uso": True}
    r = ini.ciclo(longe, TARDE, falar=FALA)
    assert r["entregue"] == "celular" and chamados[0][1] == ini._CHAMADAS["lol"]


def test_no_windows_vai_por_dm(monkeypatch):
    _gravar_rotina(_dados(lol={"partidas": [_partida(TARDE.timestamp() - 600)]}))
    dms = []
    monkeypatch.setattr(nov, "_dm_discord", lambda texto, itens: dms.append(texto) or True)
    monkeypatch.setattr(nov, "_chamar_celular", lambda *a: pytest.fail("celular não pode tocar"))
    ctx = {"online": False, "presente": True, "windows": True, "jogando": "League of Legends",
           "jogo_estado": "In Lobby"}
    assert ini.ciclo(ctx, TARDE, falar=FALA)["entregue"] == "discord" and dms == ["fala de lol"]


def test_retorno_do_celular_de_iniciativa_vai_pro_modulo_certo():
    with nov._lock:
        est = _est()
        est["feitas"] = [{"id": "ini-abc", "tipo": "jogo", "ts": 0, "dia": "", "noite": ""}]
        ini._gravar(est)
    assert nov.retorno("ini-abc", False, TARDE)["ok"]
    assert _est()["ignorados"]["jogo"] == 1


def test_desligar_iniciativas_pela_config():
    assert ini.ciclo(LINUX, TARDE, cfg={"iniciativas": False})["motivo"] == "iniciativas desligadas"
