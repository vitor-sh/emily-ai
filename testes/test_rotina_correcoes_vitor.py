"""Correções pedidas pelo Vitor: presença no PC, celular bloqueado, humor negado,
peças da Steam como jogo e lâmpada sem energia no interruptor."""
from datetime import datetime, timedelta

import pytest

import rotina

T = datetime(2026, 10, 21, 11, 20)


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_ROTINA_DIR", str(tmp_path))
    rotina._cache.update(ts=0, bloco="")
    return tmp_path


# ── 1. Falando comigo pelo PC não é "longe do PC" ──────────────────────

def test_conversa_no_pc_tira_longe_do_pc(pasta):
    rotina.registrar_estado({"online": False}, T)
    assert "longe do PC" in rotina.resumo(T + timedelta(minutes=1))
    rotina.registrar_conversa("web", "oi emily", T + timedelta(minutes=2))
    texto = rotina.resumo(T + timedelta(minutes=3))
    assert "longe do PC" not in texto
    assert "no PC (Linux)" in texto


def test_vigia_sem_alcancar_pc_logo_apos_conversa_nao_marca_fora(pasta):
    rotina.registrar_conversa("web", "oi", T)
    rotina.registrar_estado({"online": False}, T + timedelta(minutes=2))
    assert "longe do PC" not in rotina.resumo(T + timedelta(minutes=3))


def test_sem_conversa_recente_continua_fora(pasta):
    rotina.registrar_conversa("web", "oi", T)
    rotina.registrar_estado({"online": False}, T + timedelta(minutes=30))
    assert "longe do PC" in rotina.resumo(T + timedelta(minutes=31))


def test_conversa_pelo_celular_nao_inventa_pc(pasta):
    rotina.registrar_estado({"online": False}, T)
    rotina.registrar_conversa("android", "oi", T + timedelta(minutes=1))
    assert "longe do PC" in rotina.resumo(T + timedelta(minutes=2))


# ── 2. Tela acesa sozinha com o celular bloqueado não é acordar ───────

def test_tela_acesa_bloqueada_nao_marca_atividade(pasta):
    madrugada = datetime(2026, 10, 21, 6, 9)
    rotina.registrar_celular({"evento": "tela_on", "tela": True, "ocioso_s": 0}, madrugada)
    rotina.registrar_celular({"evento": "foto", "tela": True, "ocioso_s": 5}, madrugada + timedelta(seconds=30))
    dados = rotina._ler()
    assert not [a for a in dados["atividade"] if a[1] == "celular"]
    assert not rotina.celular_em_uso(madrugada + timedelta(minutes=1))


def test_desbloqueio_conta_e_tela_apagada_rebloqueia(pasta):
    t = datetime(2026, 10, 21, 9, 0)
    rotina.registrar_celular({"evento": "desbloqueou", "tela": True, "ocioso_s": 0}, t)
    assert rotina.celular_em_uso(t + timedelta(minutes=1))
    rotina.registrar_celular({"evento": "tela_off", "tela": False}, t + timedelta(minutes=5))
    # acendeu de novo sozinha (notificação), ainda bloqueado
    t2 = t + timedelta(hours=1)
    rotina.registrar_celular({"evento": "tela_on", "tela": True, "ocioso_s": 0}, t2)
    assert not rotina.celular_em_uso(t2 + timedelta(seconds=30))
    pontos = [a[0] for a in rotina._ler()["atividade"] if a[1] == "celular"]
    assert pontos == [round(t.timestamp())]


def test_sono_ignora_tela_que_acende_sozinha(pasta):
    noite = datetime(2026, 10, 20, 19, 0)
    t = noite
    while t <= datetime(2026, 10, 21, 1, 20):
        rotina.registrar_estado({"online": True, "presente": True}, t)
        t += timedelta(minutes=15)
    rotina.registrar_celular({"evento": "tela_on", "tela": True, "ocioso_s": 0}, datetime(2026, 10, 21, 6, 9))
    rotina.registrar_celular({"evento": "tela_off", "tela": False}, datetime(2026, 10, 21, 6, 10))
    rotina.registrar_celular({"evento": "desbloqueou", "tela": True, "ocioso_s": 0}, datetime(2026, 10, 21, 9, 30))
    sono = rotina._ler()["sono"][-1]
    assert datetime.fromtimestamp(sono["acordou"]).strftime("%H:%M") == "09:30"


# ── 3. Humor: negação e comentário sobre o rótulo não contam ───────────

@pytest.mark.parametrize("frase", [
    "Eu dormi direitinho po, nada de cabeça pesada nem dor de cabeça por hoje",
    "Esse estressado faz dias que tá considerando assim, eu não to nem um pouquinho",
    "Eu to mais ansioso pq eu vi um leak muito foda",
    "não to estressado",
    "sem dor de cabeça hoje",
])
def test_humor_nao_registra_negacao(frase):
    assert not [h for h in rotina.humor_de(frase) if h in rotina.HUMORES_RUINS]


@pytest.mark.parametrize("frase,rotulo", [
    ("to com dor de cabeça", "dor de cabeça"),
    ("meu ping tá oscilando, que raiva, to estressado", "estressado"),
    ("hoje to bem cansado", "cansado/com sono"),
])
def test_humor_real_continua_registrando(frase, rotulo):
    assert rotulo in rotina.humor_de(frase)


def test_hoje_to_bem_cansado_nao_vira_feliz():
    assert "animado/feliz" not in rotina.humor_de("hoje to bem cansado")


def test_negar_encerra_humor_registrado(pasta):
    rotina.registrar_conversa("web", "to estressado", T)
    rotina.registrar_conversa("web", "não to estressado", T + timedelta(hours=1))
    humor = rotina._ler()["humor"]
    assert humor and humor[0].get("passou")


def test_correcao_apaga_humor_errado(pasta):
    rotina.registrar_conversa("web", "to estressado", T)
    rotina.registrar_conversa("web", "to com dor de cabeça", T + timedelta(hours=4))
    r = rotina.corrigir("humor_errado", "estressado", T + timedelta(hours=5))
    assert r["ok"]
    rotulos = [h["rotulo"] for h in rotina._ler()["humor"]]
    assert rotulos == ["dor de cabeça"]


# ── 4. Peças da Steam não são jogo ─────────────────────────────────────

@pytest.mark.parametrize("nome", ["SteamLinuxRuntime_4", "SteamLinuxRuntime_sniper", "Proton 9.0",
                                  "Proton - Experimental", "Steamworks Common Redistributables"])
def test_runtime_nao_e_jogo(nome):
    assert not rotina.e_jogo(nome)


def test_jogo_de_verdade_continua(pasta):
    assert rotina.e_jogo("League of Legends") and rotina.e_jogo("Hollow Knight")
    rotina.registrar_estado({"online": True, "presente": True, "jogando": "SteamLinuxRuntime_4"}, T)
    rotina.registrar_estado({"online": True, "presente": True, "jogando": "Hollow Knight"}, T + timedelta(minutes=15))
    assert rotina.padroes()["jogos"] == ["Hollow Knight"]


def test_dado_antigo_de_runtime_some_do_resumo(pasta):
    dados = rotina._ler()
    dados["jogos"]["SteamLinuxRuntime_4"] = {"qua-11": 5}
    dados["jogos"]["League of Legends"] = {"qua-21": 3}
    rotina._gravar(dados)
    assert rotina.padroes()["jogos"] == ["League of Legends"]


def test_servidor_pega_o_jogo_e_nao_o_runtime():
    import servidor

    class R:
        stdout = ("/home/v/.steam/steam/steamapps/common/SteamLinuxRuntime_4/_v2-entry-point --verb=waitforexitandrun "
                  "-- /home/v/.steam/steam/steamapps/common/Proton 9.0/proton waitforexitandrun "
                  "/home/v/.steam/steam/steamapps/common/Hollow Knight/hollow_knight.x86_64 SteamLaunch AppId=367520\n")
    assert servidor.jogo_rodando(lambda *a, **k: R()) == "Hollow Knight"

    class S:
        stdout = ("/home/v/.steam/steam/steamapps/common/SteamLinuxRuntime_4/_v2-entry-point "
                  "SteamLaunch AppId=1628350\n")
    assert servidor.jogo_rodando(lambda *a, **k: S()) == ""


# ── 5. Lâmpada sem energia (interruptor desligado) = apagada ──────────

def test_lampada_offline_na_nuvem_le_como_apagada(monkeypatch):
    import casa_inteligente as casa

    class Cliente:
        def getconnectstatus(self, _id):
            return False

        def getstatus(self, _id):  # a nuvem ainda guarda "ligada"
            return {"success": True, "result": [{"code": "switch_led", "value": True}]}

    monkeypatch.setattr(casa, "_cliente_nuvem", lambda: Cliente())
    valores = casa._ler_nuvem({"id": "x", "nome": "Luz", "tipo": "luz"})
    assert valores["switch_led"] is False and valores["_sem_energia"]


def test_lampada_online_continua_lendo_estado(monkeypatch):
    import casa_inteligente as casa

    class Cliente:
        def getconnectstatus(self, _id):
            return True

        def getstatus(self, _id):
            return {"success": True, "result": [{"code": "switch_led", "value": True}]}

    monkeypatch.setattr(casa, "_cliente_nuvem", lambda: Cliente())
    assert casa._ler_nuvem({"id": "x", "nome": "Luz", "tipo": "luz"})["switch_led"] is True


def test_estado_marca_sem_energia_e_rotina_registra_apagada(monkeypatch, pasta):
    import casa_inteligente as casa
    luz = {"id": "x", "nome": "Luz do quarto", "tipo": "luz"}
    monkeypatch.setattr(casa, "dispositivos", lambda: [luz])
    monkeypatch.setattr(casa, "tomada", lambda: None)
    monkeypatch.setattr(casa, "ultimo_aparelho", lambda: None)
    monkeypatch.setattr(casa, "configurada", lambda: True)
    monkeypatch.setattr(casa, "ler", lambda d, t="": {"switch_led": False, "_sem_energia": True})
    estado = casa.estado()
    item = estado["dispositivos"][0]
    assert item["ligada"] is False and item["sem_energia"]
    assert "sem energia" in casa.descrever_estado(estado)
    assert rotina.ler_luz_da_casa() is False
    rotina.registrar_luz(True, T - timedelta(hours=11))
    rotina.registrar_luz(rotina.ler_luz_da_casa(), T)
    assert "Luz do quarto: apagada" in rotina.resumo(T + timedelta(minutes=1))
