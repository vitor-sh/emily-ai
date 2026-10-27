"""Perfil de rotina do Vitor: aprendizado, correções, resumo e integração com vigia/prompt."""
import json
from datetime import datetime, timedelta

import pytest

import rotina


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_ROTINA_DIR", str(tmp_path))
    rotina._cache.update(ts=0, bloco="")
    return tmp_path


SEG = datetime(2026, 10, 19)   # segunda


def _semana_util(semanas=3, acorda=10, dorme=1, joga=(21, 23)):
    """Simula ciclos de 30 em 30 min em dias úteis."""
    for s in range(semanas):
        for d in range(5):
            dia = SEG + timedelta(days=7 * s + d)
            for meia in range(48):
                quando = dia + timedelta(minutes=30 * meia)
                h = quando.hour
                acordado = h >= acorda or h < dorme
                jogando = joga[0] <= h < joga[1]
                ctx = {"online": acordado and not jogando, "presente": acordado and not jogando,
                       "windows": jogando, "jogando": "League of Legends" if jogando else "",
                       "em_call": "geral (Amigos)" if jogando else ""}
                rotina.registrar_estado(ctx, quando)


def test_aprende_acordar_dormir_jogo_e_windows(pasta):
    _semana_util()
    p = rotina.padroes()["util"]
    assert p["acordar"] == "10:00"
    assert p["dormir"] == "01:00"
    assert "21h–23h" in p["jogando"] and "21h–23h" in p["windows"]
    assert p["confianca"] == "alta"
    assert rotina.padroes()["jogos"] == ["League of Legends"]


def test_correcao_dele_vence_o_aprendido_e_pode_ser_desfeita(pasta):
    _semana_util()
    rotina.corrigir("acordar", "7h")
    assert rotina.padroes()["util"]["acordar"] == "07:00"
    assert "(ele disse)" in rotina.resumo(SEG + timedelta(hours=15))
    rotina.corrigir("acordar", "")
    assert rotina.padroes()["util"]["acordar"] == "10:00"
    with pytest.raises(rotina.RotinaErro):
        rotina.corrigir("acordar", "25:00")
    with pytest.raises(rotina.RotinaErro):
        rotina.corrigir("senha", "x")


def test_conversas_contam_canal_e_categoria_sem_guardar_texto(pasta):
    quando = SEG + timedelta(hours=14)
    rotina.registrar_conversa("web", "arruma esse bug no código segredo123", quando)
    rotina.registrar_conversa("android", "toca uma música aí", quando)
    rotina.registrar_conversa("discord_call", "liga a luz", quando)
    bruto = (pasta / rotina.ARQ).read_text()
    assert "segredo123" not in bruto and "bug" not in bruto
    p = rotina.padroes()
    assert {n for n, _ in p["pedidos"]} >= {"programação", "música", "casa (luz/tomada)"}
    assert set(p["canais"]) == {"PC", "celular", "call do Discord"}


def test_resumo_mostra_agora_e_hoje(pasta):
    _semana_util(semanas=1)
    agora = SEG + timedelta(days=4, hours=22, minutes=10)
    rotina.registrar_estado({"online": False, "windows": True, "presente": True,
                             "jogando": "League of Legends", "em_call": "geral (Amigos)"},
                            agora - timedelta(minutes=5))
    texto = rotina.resumo(agora)
    assert "sexta, 22:10" in texto
    assert "jogando League of Legends" in texto and "em call" in texto
    assert "Hoje:" in texto and "primeiro sinal de atividade às 10:00" in texto
    assert "jogou League of Legends" in texto and "passou pelo Windows" in texto


def test_pc_desligado_aparece_como_longe(pasta):
    quando = SEG + timedelta(hours=3)
    rotina.registrar_estado({"online": False, "presente": False}, quando)
    assert "longe do PC" in rotina.resumo(quando + timedelta(minutes=5))


def test_contagem_velha_perde_peso(pasta):
    rotina.registrar_estado({"online": True, "presente": True}, SEG + timedelta(hours=10))
    rotina.registrar_estado({"online": True, "presente": True}, SEG + timedelta(days=7, hours=10))
    dados = json.loads((pasta / rotina.ARQ).read_text())
    assert dados["amostras"]["0-10"]["total"] == pytest.approx(1 * rotina.DECAIMENTO + 1)


def test_sem_dado_nao_poluir_prompt(pasta):
    assert rotina.resumo() == ""
    assert rotina.bloco_contexto() == ""


def test_bloco_contexto_na_oracle(pasta):
    rotina.registrar_conversa("web", "oi", SEG + timedelta(hours=11))
    bloco = rotina.bloco_contexto(SEG + timedelta(hours=11, minutes=5))
    assert "ROTINA DO VITOR" in bloco and "Dado observado, não ordem" in bloco


def test_atender_conversa_vinda_do_pc_usa_so_categorias(pasta):
    r = rotina.atender({"acao": "conversa", "canal": "web", "categorias": ["jogos", "inventada"]})
    assert r["ok"]
    assert [n for n, _ in rotina.padroes()["pedidos"]] == ["jogos"]
    assert rotina.atender({"acao": "corrigir", "chave": "nota", "valor": "quinta tenho aula de manhã"})["ok"]
    assert "quinta tenho aula" in rotina.atender({"acao": "resumo"})["resumo"]
    assert rotina.atender({"acao": "esquecer_nota", "valor": "aula"})["ok"]


def test_pc_manda_so_categorias_pra_oracle(monkeypatch):
    monkeypatch.delenv("EMILY_ROTINA_DIR", raising=False)
    monkeypatch.delenv("EMILY_RUNTIME_CLOUD", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    enviados = []
    monkeypatch.setattr(rotina, "_pedir_oracle", lambda args, timeout=None: enviados.append(args) or {"ok": True})
    import cloud_runtime_client
    monkeypatch.setattr(cloud_runtime_client, "hospedado_na_oracle", lambda: True)

    class ThreadNaHora:
        def __init__(self, target, **_):
            self.target = target

        def start(self):
            self.target()
    monkeypatch.setattr(rotina.threading, "Thread", ThreadNaHora)
    # Não ler a chave real da Riot do PC nem mandá-la num teste.
    monkeypatch.setattr(rotina, "_sincronizar_riot_chave", lambda: None)
    rotina.anotar_conversa("web", "corrige o bug do código, senha 1234")
    assert enviados == [{"acao": "conversa", "canal": "web", "categorias": ["programação"], "humor": [],
                         "humor_passou": [], "fica_tarde": False}]
    assert "senha" not in str(enviados) and "1234" not in str(enviados)


def test_pc_usa_cache_e_oracle_fora_nao_quebra(monkeypatch):
    monkeypatch.delenv("EMILY_ROTINA_DIR", raising=False)
    monkeypatch.delenv("EMILY_RUNTIME_CLOUD", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    rotina._cache.update(ts=0, bloco="")
    chamadas = []

    def oracle(args, timeout=None):
        chamadas.append(args)
        return {"ok": True, "resumo": "Agora: segunda, 10:00."}
    monkeypatch.setattr(rotina, "_pedir_oracle", oracle)
    assert "segunda, 10:00" in rotina.bloco_contexto()
    assert "segunda, 10:00" in rotina.bloco_contexto()
    assert len(chamadas) == 1
    rotina._cache["ts"] = 0
    monkeypatch.setattr(rotina, "_pedir_oracle", lambda *a, **k: (_ for _ in ()).throw(OSError("fora")))
    assert "segunda, 10:00" in rotina.bloco_contexto()   # último resumo bom continua


def test_vigia_alimenta_a_rotina_e_usa_o_acordar_dela(pasta, tmp_path, monkeypatch):
    import novidades as nov
    monkeypatch.setenv("EMILY_NOVIDADES_DIR", str(tmp_path / "nov"))
    nov.ciclo(SEG + timedelta(hours=16), coletar_agora=False,
              pc=lambda: {"online": True, "presente": True},
              discord=lambda: {"status": "idle", "desktop": True, "jogando": "", "em_call": ""})
    dados = json.loads((pasta / rotina.ARQ).read_text())
    assert dados["atual"]["estado"] == "linux"
    rotina.corrigir("acordar", "07:30")
    assert nov.hora_de_acordar(dict(nov.PADRAO), nov._estado(), SEG + timedelta(hours=6)) == "07:30"


def test_rotina_so_entra_no_prompt_do_dono(pasta, monkeypatch):
    import memoria_unificada as mu
    import modelo
    monkeypatch.setattr(mu, "dono_id", lambda: "dono")
    monkeypatch.setattr(mu, "ponte_ativa", lambda: False)
    rotina.registrar_conversa("web", "oi", datetime.now())
    assert "ROTINA DO VITOR" in modelo._bloco_memoria_unificada("oi")
    assert "ROTINA DO VITOR" not in modelo._bloco_memoria_unificada("oi", owner_user_id="outro")
