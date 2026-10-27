"""Sinais extras da rotina: celular, Wi-Fi de casa, luz, sono deduzido, LoL, GitHub, humor, diário, bom dia."""
from datetime import datetime, timedelta

import pytest

import novidades
import rotina


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_ROTINA_DIR", str(tmp_path))
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    rotina._cache.update(ts=0, bloco="")
    return tmp_path


SEG = datetime(2026, 10, 19)


def _noite(dia, dorme_h=1, acorda_h=10, carregador=True, luz=True):
    """Linux ativo das 19h até dorme_h; celular no carregador e luz apagada na hora de dormir."""
    inicio = dia.replace(hour=19)
    fim = (dia + timedelta(days=1)).replace(hour=dorme_h)
    t = inicio
    while t <= fim:
        rotina.registrar_estado({"online": True, "presente": True}, t)
        t += timedelta(minutes=15)
    if carregador:
        rotina.registrar_celular({"evento": "carregador_on", "tela": False, "carregando": True}, fim)
    if luz:
        rotina.registrar_luz(True, fim - timedelta(minutes=30))
        rotina.registrar_luz(False, fim + timedelta(minutes=2))
    acordou = (dia + timedelta(days=1)).replace(hour=acorda_h)
    rotina.registrar_celular({"evento": "desbloqueou", "tela": True, "ocioso_s": 0}, acordou)


def test_sono_deduzido_de_todos_os_sinais(pasta):
    for d in range(3):
        _noite(SEG + timedelta(days=d))
    p = rotina.padroes()["util"]
    assert p["dormir"] == "01:00" or p["dormir"].startswith("01:")
    assert p["acordar"] == "10:00"
    assert p["sono_horas"].startswith("8h") or p["sono_horas"].startswith("9h")
    texto = rotina.resumo(SEG + timedelta(days=3, hours=11))
    assert "Última noite" in texto and "pôs o celular pra carregar" in texto and "apagou a luz" in texto


def test_cochilo_a_tarde_nao_vira_noite(pasta):
    t = SEG.replace(hour=13)
    rotina.registrar_estado({"online": True, "presente": True}, t)
    rotina.registrar_estado({"online": True, "presente": True}, t + timedelta(hours=4))
    with rotina._lock:
        dados = rotina._ler()
        rotina.inferir_sono(dados)
    assert dados["sono"] == []


def test_buraco_de_coleta_nao_vira_sono(pasta):
    # Ativo até 00:01, coleta parada até 20:58 (~21h): falta de dado, não sono.
    rotina.registrar_estado({"online": True, "presente": True}, SEG.replace(hour=23, minute=50))
    rotina.registrar_estado({"online": True, "presente": True}, SEG + timedelta(days=1, minutes=1))
    rotina.registrar_estado({"online": True, "presente": True}, SEG + timedelta(days=1, hours=20, minutes=58))
    with rotina._lock:
        dados = rotina._ler()
        rotina.inferir_sono(dados)
    assert dados["sono"] == []


def test_noites_antigas_absurdas_saem_da_media(pasta):
    with rotina._lock:
        dados = rotina._ler()
        base = SEG + timedelta(days=4)  # sexta
        dados["sono"] = [
            {"noite": "2026-10-23", "dormiu": base.replace(hour=23).timestamp(),
             "acordou": (base + timedelta(days=2)).replace(hour=18).timestamp(), "horas": 43.18},
            {"noite": "2026-10-24", "dormiu": (base + timedelta(days=1)).replace(hour=23).timestamp(),
             "acordou": (base + timedelta(days=2, hours=22)).timestamp(), "horas": 47.0},
        ]
        rotina.inferir_sono(dados)
        assert dados["sono"] == []
    fds = rotina.sono_aprendido(dados, "fds")
    assert "horas" not in fds and fds["noites"] == 0


def test_noite_normal_de_9h_continua_valendo(pasta):
    _noite(SEG, dorme_h=1, acorda_h=10)
    with rotina._lock:
        dados = rotina._ler()
        rotina.inferir_sono(dados)
    assert len(dados["sono"]) == 1 and 8.5 <= dados["sono"][0]["horas"] <= 9.5


def test_correcao_dele_ainda_vence_o_sono_medido(pasta):
    for d in range(3):
        _noite(SEG + timedelta(days=d))
    rotina.corrigir("acordar", "7:30")
    assert rotina.padroes()["util"]["acordar"] == "07:30"


def test_celular_tela_midia_e_wifi_de_casa(pasta):
    agora = SEG.replace(hour=20)
    for i in range(3):  # celular na rede 'abc' enquanto o Linux tá em uso: aprende que é a de casa
        t = agora + timedelta(minutes=10 * i)
        rotina.registrar_estado({"online": True, "presente": True}, t)
        rotina.registrar_celular({"tela": True, "wifi": True, "rede": "abc123", "ocioso_s": 0}, t)
    assert rotina.rede_de_casa(rotina._ler()) == "abc123"
    t = agora + timedelta(minutes=40)
    rotina.registrar_celular({"evento": "midia_on", "tela": True, "midia": True, "wifi": True,
                              "rede": "abc123", "bateria": 64, "ocioso_s": 0}, t)
    texto = rotina.resumo(t)
    assert "tocando vídeo/música" in texto and "no Wi-Fi de casa" in texto and "bateria 64%" in texto
    t2 = t + timedelta(minutes=5)
    rotina.registrar_celular({"tela": False, "wifi": False, "rede": "", "evento": "tela_off"}, t2)
    texto = rotina.resumo(t2)
    assert "tela apagada desde" in texto and "fora do Wi-Fi de casa" in texto
    with pytest.raises(rotina.RotinaErro):
        rotina.registrar_celular({"evento": "gps"}, t2)


def test_celular_em_uso_libera_o_silencio_da_madrugada(pasta, monkeypatch):
    madrugada = SEG.replace(hour=2)
    monkeypatch.setattr(rotina, "datetime", type("D", (datetime,), {"now": classmethod(lambda c: madrugada)}))
    rotina.registrar_celular({"evento": "desbloqueou", "tela": True, "ocioso_s": 0}, madrugada)
    assert rotina.celular_em_uso(madrugada)
    cfg = {"silencio": {"inicio": "23:30", "fim": "08:00"}, "max_por_dia": 3, "intervalo_min": 60}
    est = {"chamadas": []}
    assert novidades.decidir({"presente": False}, cfg, est, madrugada, urgente=True)[0] == "esperar"
    assert novidades.decidir({"presente": False, "celular_em_uso": True}, cfg, est, madrugada,
                             urgente=True)[0] == "agora"


def test_humor_so_rotulo_e_sem_repetir(pasta):
    t = SEG.replace(hour=10, minute=30)
    rotina.registrar_conversa("web", "acordei com dor de cabeça hoje, tô cansado", t)
    rotina.registrar_conversa("web", "ainda com dor de cabeça", t + timedelta(minutes=20))
    dados = rotina._ler()
    assert [h["rotulo"] for h in dados["humor"]] == ["cansado/com sono", "dor de cabeça"]
    assert "acordei" not in str(dados)
    assert "Como ele disse que tava" in rotina.resumo(t + timedelta(hours=1))
    # vindo do PC, só os rótulos chegam e lixo é ignorado
    rotina.atender({"acao": "conversa", "canal": "android", "categorias": ["jogos", "x"],
                    "humor": ["triste", "inventado"]})
    rotulos = [h["rotulo"] for h in rotina._ler()["humor"]]
    assert "triste" in rotulos and "inventado" not in rotulos


class _Resp:
    def __init__(self, status, dados):
        self.status_code, self._d = status, dados

    def json(self):
        return self._d


class _HttpRiot:
    def __init__(self, partidas):
        self.partidas, self.chamadas = partidas, []

    def get(self, url, headers=None, params=None, timeout=None):
        self.chamadas.append(url)
        assert headers["X-Riot-Token"] == "RGAPI-" + "a" * 36
        if "by-riot-id/hiucksam/lamna" in url:
            return _Resp(200, {"puuid": "P1"})
        if url.endswith("/ids"):
            return _Resp(200, list(self.partidas))
        ident = url.rsplit("/", 1)[-1]
        fim, campeao, ganhou = self.partidas[ident]
        return _Resp(200, {"info": {"gameEndTimestamp": fim * 1000, "gameDuration": 1800, "queueId": 420,
                                    "participants": [{"puuid": "OUTRO"}, {"puuid": "P1", "championName": campeao,
                                                     "win": ganhou, "kills": 7, "deaths": 2, "assists": 9}]}})


def test_lol_partidas_viram_resumo_e_zoeira(pasta):
    agora = SEG.replace(hour=23)
    base = agora.timestamp()
    http = _HttpRiot({"BR1_3": (base - 600, "Ahri", False), "BR1_2": (base - 3000, "Ahri", False),
                      "BR1_1": (base - 6000, "Jinx", True)})
    assert rotina.atualizar_lol(agora, http)["ok"] is False  # sem chave não chama a Riot
    assert http.chamadas == []
    rotina.guardar_riot_chave("RGAPI-" + "a" * 36)
    r = rotina.atualizar_lol(agora, http)
    assert r["ok"] and len(r["novas"]) == 3
    texto = rotina.resumo(agora)
    assert "LoL nas últimas 24h: 3 partida(s), 1V 2D" in texto
    assert "2 derrotas seguidas" in texto and "Ahri D 7/2/9" in texto
    antes = len(http.chamadas)
    rotina.atualizar_lol(agora + timedelta(minutes=5), http)  # cedo demais: não gasta pedido
    assert len(http.chamadas) == antes
    with pytest.raises(rotina.RotinaErro):
        rotina.guardar_riot_chave("senha123")


def test_lol_riot_fora_nao_quebra(pasta):
    rotina.guardar_riot_chave("RGAPI-" + "a" * 36)

    class Ruim:
        def get(self, *a, **k):
            return _Resp(403, {})
    r = rotina.atualizar_lol(SEG, Ruim())
    assert r["ok"] is False and "403" in r["mensagem"]
    assert rotina._ler()["lol"]["proxima"] >= SEG.timestamp() + 3000


def test_github_pushes_viram_projetos(pasta):
    agora = SEG.replace(hour=20)

    class Http:
        def get(self, url, headers=None, params=None, timeout=None):
            if url.endswith("/user"):
                return _Resp(200, {"login": "vitor-sh"})
            return _Resp(200, [
                {"type": "PushEvent", "created_at": "2026-10-19T18:00:00Z", "repo": {"name": "vitor-sh/emily"},
                 "payload": {"size": 2, "commits": [{"message": "a"}, {"message": "rotina universal\ncorpo"}]}},
                {"type": "WatchEvent", "created_at": "2026-10-19T18:00:00Z", "repo": {"name": "x/y"}},
            ])
    assert rotina.atualizar_github(agora, Http())["ok"]
    texto = rotina.resumo(agora)
    assert "vitor-sh/emily (2 commit(s)" in texto and '"rotina universal"' in texto
    assert "x/y" not in texto


def test_diario_uma_vez_por_dia_sem_texto_de_conversa(pasta):
    _noite(SEG - timedelta(days=1))
    rotina.registrar_conversa("web", "me ajuda com esse bug no código, tô cansado", SEG.replace(hour=15))
    prompts = []

    def llm(p):
        prompts.append(p)
        return "Hoje o Vitor programou comigo e reclamou de cansaço."
    manha = (SEG + timedelta(days=1)).replace(hour=9)
    entrada = rotina.escrever_diario(manha, llm)
    assert entrada["dia"] == "2026-10-19" and "programou" in entrada["texto"]
    assert "bug no código" not in prompts[0] and "programação" in prompts[0]
    assert rotina.escrever_diario(manha + timedelta(hours=1), llm) is None
    assert "Meu diário de 2026-10-19" in rotina.resumo(manha)


def test_bom_dia_uma_vez_quando_ele_acorda(pasta, monkeypatch):
    noite = SEG
    _noite(noite)
    acordou = (noite + timedelta(days=1)).replace(hour=10)
    monkeypatch.setattr(rotina, "celular_em_uso", lambda agora=None: True)
    falas, entregas = [], []
    canal = novidades._bom_dia({"presente": False}, acordou + timedelta(minutes=5),
                               lambda itens, texto, resumo, ident: entregas.append(ident) or "celular",
                               lambda d: falas.append(d) or "Bom dia, dorminhoco.",
                               {"fila": [{"tema_nome": "Genshin", "titulo": "Versão nova", "nota": 7}]})
    assert canal == "celular" and entregas == ["bomdia-20261020"]
    assert "acabou de acordar" in falas[0] and "Versão nova" in falas[0]
    assert novidades._bom_dia({"presente": True}, acordou + timedelta(minutes=20), None, None, {}) == ""


def test_ciclo_do_vigia_roda_os_sinais_sem_derrubar(pasta, monkeypatch):
    chamados = []
    monkeypatch.setattr(rotina, "ler_luz_da_casa", lambda: True)
    monkeypatch.setattr(rotina, "atualizar_lol", lambda *a, **k: chamados.append("lol") or {"ok": True})
    monkeypatch.setattr(rotina, "atualizar_github", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("fora")))
    monkeypatch.setattr(rotina, "escrever_diario", lambda *a, **k: chamados.append("diario"))
    rotina.no_ciclo({"online": True}, SEG.replace(hour=20))
    assert chamados == ["lol", "diario"]
    assert rotina._ler()["luz"]["ligada"] is True
