"""Noite deduzida e luz do interruptor: casos reais de 20-22/10/2026."""
from datetime import datetime, timedelta

import pytest

import rotina


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_ROTINA_DIR", str(tmp_path))
    rotina._cache.update(ts=0, bloco="")
    return tmp_path


def _ativ(dados, quando, fonte):
    dados["atividade"].append([round(quando.timestamp()), fonte])


def test_tocada_solta_de_madrugada_nao_vira_acordar(pasta):
    d = datetime(2026, 10, 20)
    with rotina._lock:
        dados = rotina._ler()
        for h, m in ((23, 0), (23, 40)):
            _ativ(dados, d.replace(hour=h, minute=m), "pc")
        _ativ(dados, d + timedelta(days=1, hours=1, minutes=21), "conversa")
        _ativ(dados, d + timedelta(days=1, hours=1, minutes=23), "celular")
        for h, m in ((6, 9), (7, 57)):  # tela acendendo sozinha / olhou a hora
            _ativ(dados, d + timedelta(days=1, hours=h, minutes=m), "celular")
        _ativ(dados, d + timedelta(days=1, hours=9, minutes=3), "celular")
        _ativ(dados, d + timedelta(days=1, hours=9, minutes=35), "celular")
        rotina.inferir_sono(dados)
    r = dados["sono"][-1]
    assert datetime.fromtimestamp(r["dormiu"]).strftime("%H:%M") == "01:23"
    assert datetime.fromtimestamp(r["acordou"]).strftime("%H:%M") == "09:03"


def test_uso_de_verdade_de_madrugada_ainda_corta_a_noite(pasta):
    d = datetime(2026, 10, 20)
    with rotina._lock:
        dados = rotina._ler()
        _ativ(dados, d.replace(hour=23), "pc")
        _ativ(dados, d + timedelta(days=1, hours=6), "celular")
        _ativ(dados, d + timedelta(days=1, hours=6, minutes=10), "celular")  # continuou mexendo
        _ativ(dados, d + timedelta(days=1, hours=11), "pc")
        rotina.inferir_sono(dados)
    r = dados["sono"][-1]
    assert datetime.fromtimestamp(r["acordou"]).strftime("%H:%M") == "06:00"


def test_noite_recalculada_substitui_a_gravada_errada(pasta):
    d = datetime(2026, 10, 20)
    with rotina._lock:
        dados = rotina._ler()
        dados["sono"] = [{"noite": "2026-10-20", "dormiu": (d + timedelta(hours=25, minutes=23)).timestamp(),
                          "acordou": (d + timedelta(hours=30, minutes=9)).timestamp(), "horas": 4.77}]
        _ativ(dados, d + timedelta(hours=25, minutes=23), "celular")
        _ativ(dados, d + timedelta(hours=30, minutes=9), "celular")
        _ativ(dados, d + timedelta(hours=33, minutes=3), "celular")
        rotina.inferir_sono(dados)
    assert dados["sono"][-1]["horas"] > 7


def test_interruptor_entre_leituras_vem_do_historico(pasta):
    base = datetime(2026, 10, 22)
    rotina.registrar_luz(False, base.replace(hour=2, minute=45))
    # 02:56 acendeu no interruptor, 03:00 apagou; o vigia só lê de novo às 03:00:30
    hist = [((base.replace(hour=2, minute=56)).timestamp(), True),
            ((base.replace(hour=3)).timestamp(), False)]
    rotina.registrar_luz(False, base.replace(hour=3, second=30), historico=hist)
    dados = rotina._ler()
    assert datetime.fromtimestamp(dados["luz"]["desde"]).strftime("%H:%M") == "03:00"
    assert any(datetime.fromtimestamp(t).strftime("%H:%M") == "03:00" for t in dados["luz"]["apagou_em"])
    marcas = [datetime.fromtimestamp(t).strftime("%H:%M") for t, f in dados["atividade"] if f == "luz"]
    assert "02:56" in marcas and "03:00" in marcas
    # o mesmo histórico de novo não duplica nada
    antes = len(rotina._ler()["luz"]["apagou_em"])
    rotina.registrar_luz(False, base.replace(hour=3, minute=15), historico=hist)
    assert len(rotina._ler()["luz"]["apagou_em"]) == antes


def test_historico_entra_na_noite(pasta):
    base = datetime(2026, 10, 21)
    for m in range(0, 160, 15):
        rotina.registrar_estado({"online": True, "presente": True}, base.replace(hour=23) + timedelta(minutes=m))
    rotina.registrar_luz(False, base.replace(hour=23))
    noite = base + timedelta(days=1)
    rotina.registrar_luz(False, noite.replace(hour=3, minute=5),
                         historico=[(noite.replace(hour=2, minute=56).timestamp(), True),
                                    (noite.replace(hour=3).timestamp(), False)])
    rotina.registrar_estado({"online": True, "presente": True}, noite.replace(hour=12))
    # o vigia recalcula a noite no mesmo ciclo (no_ciclo); aqui sem rede, só a luz atual
    rotina.registrar_luz(False, noite.replace(hour=12, minute=1))
    r = rotina._ler()["sono"][-1]
    assert datetime.fromtimestamp(r["dormiu"]).strftime("%H:%M") == "03:00"
    assert datetime.fromtimestamp(r.get("luz_apagou", 0)).strftime("%H:%M") == "03:00"


def test_historico_luz_le_energia_do_interruptor(monkeypatch):
    import casa_inteligente as casa
    t0 = 1_792_620_000

    class Cliente:
        def getdevicelog(self, *a, **kw):
            return {"result": {"logs": [
                {"event_id": 2, "event_time": (t0 + 300) * 1000},
                {"event_id": 1, "event_time": (t0 + 60) * 1000},
                {"event_id": 7, "code": "switch_led", "value": "true", "event_time": (t0 + 61) * 1000},
                {"event_id": 7, "code": "bright_value_v2", "value": 10, "event_time": (t0 + 62) * 1000},
            ]}}

    monkeypatch.setattr(casa, "dispositivos", lambda: [{"id": "x", "tipo": "luz", "nome": "Luz"}])
    monkeypatch.setattr(casa, "_cliente_nuvem", lambda: Cliente())
    assert casa.historico_luz(t0, t0 + 400) == [(t0 + 60, True), (t0 + 61, True), (t0 + 300, False)]
