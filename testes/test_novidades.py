"""Vigia de novidades: quando chamar, filtro, coleta, entrega e configuração."""
import json
from datetime import datetime, timedelta

import pytest

import novidades as nov


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_NOVIDADES_DIR", str(tmp_path))
    return tmp_path


def _est(**k):
    base = {"vistos": {}, "fila": [], "entregues": [], "chamadas": [], "amostras": {},
            "resumo_dia": "", "ultimo_ciclo": 0}
    base.update(k)
    return base


CFG = json.loads(json.dumps(nov.PADRAO))
SEG_TARDE = datetime(2026, 10, 19, 16, 0)     # segunda
SEG_MADRUGADA = datetime(2026, 10, 19, 2, 30)
SEG_CEDO = datetime(2026, 10, 19, 8, 30)       # depois do silêncio, antes de acordar 09:30


# ── Decisão ──────────────────────────────────────────────────────────

def test_tarde_da_noite_longe_do_pc_espera_a_manha():
    acao, motivo = nov.decidir({"presente": False}, CFG, _est(), SEG_MADRUGADA, urgente=False)
    assert acao == "esperar" and "manhã" in motivo


def test_urgente_tambem_nao_acorda_de_madrugada():
    acao, _ = nov.decidir({"presente": False}, CFG, _est(), SEG_MADRUGADA, urgente=True)
    assert acao == "esperar"


def test_acordado_no_pc_de_madrugada_pode_chamar():
    acao, _ = nov.decidir({"presente": True}, CFG, _est(), SEG_MADRUGADA, urgente=False)
    assert acao == "agora"


def test_espera_a_hora_que_ele_costuma_acordar():
    acao, motivo = nov.decidir({"presente": False}, CFG, _est(), SEG_CEDO, urgente=False)
    assert acao == "esperar" and "09:30" in motivo


def test_rotina_aprendida_antecipa_o_acordar():
    amostras = {"util-08": [4, 4]}
    assert nov.acordar_aprendido(_est(amostras=amostras), SEG_CEDO) == "08:00"
    acao, _ = nov.decidir({"presente": False}, CFG, _est(amostras=amostras), SEG_CEDO, urgente=False)
    assert acao == "agora"


def test_jogando_so_urgente_passa():
    ctx = {"presente": True, "jogando": "Genshin Impact"}
    assert nov.decidir(ctx, CFG, _est(), SEG_TARDE, urgente=False)[0] == "esperar"
    assert nov.decidir(ctx, CFG, _est(), SEG_TARDE, urgente=True)[0] == "agora"


def test_horario_ocupado_configurado():
    cfg = dict(CFG, ocupado=[{"dias": [0], "inicio": "14:00", "fim": "18:00", "motivo": "aula"}])
    acao, motivo = nov.decidir({"presente": False}, cfg, _est(), SEG_TARDE, urgente=False)
    assert acao == "esperar" and "aula" in motivo


def test_limite_do_dia_vira_resumo_mas_urgente_fura():
    hoje = [SEG_TARDE.replace(hour=h).timestamp() for h in (10, 12, 14)]
    est = _est(chamadas=hoje)
    assert nov.decidir({"presente": True}, CFG, est, SEG_TARDE, urgente=False)[0] == "resumo"
    assert nov.decidir({"presente": True}, CFG, est, SEG_TARDE, urgente=True)[0] == "agora"


def test_intervalo_minimo_entre_chamadas():
    est = _est(chamadas=[(SEG_TARDE - timedelta(minutes=20)).timestamp()])
    assert nov.decidir({"presente": True}, CFG, est, SEG_TARDE, urgente=False)[0] == "esperar"


# ── Coleta e filtro ──────────────────────────────────────────────────

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Genshin Impact 7.2 ganha data de lançamento - Site A</title><link>https://a/1</link>
<pubDate>{data}</pubDate><source>Site A</source></item>
<item><title>Genshin Impact 7.2 ganha data de lançamento - Site B</title><link>https://b/1</link>
<pubDate>{data}</pubDate></item>
<item><title>Notícia velha</title><link>https://a/2</link><pubDate>Mon, 01 Jan 2024 10:00:00 GMT</pubDate></item>
</channel></rss>"""


class _Resp:
    def __init__(self, corpo):
        self.content = corpo.encode()

    def raise_for_status(self):
        pass


class _Http:
    def __init__(self, corpo):
        self.corpo, self.urls = corpo, []

    def get(self, url, **k):
        self.urls.append(url)
        return _Resp(self.corpo)


def test_coleta_junta_repetidas_e_corta_velhas():
    agora = SEG_TARDE.timestamp()
    data = SEG_TARDE.strftime("%a, %d %b %Y %H:%M:%S -0300")
    http = _Http(RSS.format(data=data))
    # O simulado devolve o mesmo RSS pra qualquer URL: aqui só o Google interessa.
    itens = nov.coletar(dict(nov.TEMA_GENSHIN, feeds=[], youtube=[]), agora, http)
    assert len(itens) == 1
    assert itens[0]["titulo"] == "Genshin Impact 7.2 ganha data de lançamento"
    assert any("hl=pt-BR" in u for u in http.urls) and any("hl=en-US" in u for u in http.urls)


def test_feed_atom():
    atom = ('<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Leak: nova personagem</title>'
            '<link href="https://r/1"/><updated>2026-10-19T10:00:00+00:00</updated></entry></feed>')
    itens = nov.ler_feed(atom.encode(), "reddit")
    assert itens[0]["titulo"] == "Leak: nova personagem" and itens[0]["link"] == "https://r/1"


def test_avaliar_le_json_do_modelo_e_sem_modelo_nao_chama():
    itens = [{"id": "a", "titulo": "x", "fonte": "f", "tema_nome": "Genshin"},
             {"id": "b", "titulo": "y", "fonte": "f", "tema_nome": "Genshin"}]
    r = nov.avaliar(itens, [nov.TEMA_GENSHIN],
                    lambda p: 'ok [{"i":1,"nota":9,"urgente":true,"resumo":"Versão 6.2 dia 5"}]')
    assert r[0]["nota"] == 9 and r[0]["urgente"] and r[0]["resumo"] == "Versão 6.2 dia 5"
    assert r[1]["nota"] == 5 and r[1].get("sem_modelo")
    falhou = nov.avaliar(itens, [nov.TEMA_GENSHIN], lambda p: (_ for _ in ()).throw(RuntimeError()))
    assert all(i["nota"] < CFG["nota_chamar"] for i in falhou)


# ── Ciclo completo ───────────────────────────────────────────────────

def _ciclo(agora, http, ctx, notas, entregas, **k):
    return nov.ciclo(agora, http=http, pc=lambda: dict(ctx), discord=lambda: "",
                     llm=lambda p: json.dumps(notas),
                     entregar=lambda itens, texto, resumo, ident: entregas.append(
                         (itens, texto, resumo, ident)) or "celular",
                     falar=lambda d: "fala: " + d, **k)


def test_ciclo_chama_novidade_boa_e_nao_repete(pasta):
    data = SEG_TARDE.strftime("%a, %d %b %Y %H:%M:%S -0300")
    http, entregas = _Http(RSS.format(data=data)), []
    r = _ciclo(SEG_TARDE, http, {"presente": False}, [{"i": 1, "nota": 9}], entregas)
    assert r["entregue"] == "celular" and len(entregas) == 1
    assert not entregas[0][2]                 # não é resumo
    r2 = _ciclo(SEG_TARDE + timedelta(hours=2), http, {"presente": False}, [{"i": 1, "nota": 9}], entregas)
    assert r2["novos"] == 0 and len(entregas) == 1


def test_ciclo_de_madrugada_guarda_e_entrega_de_manha(pasta):
    data = SEG_MADRUGADA.strftime("%a, %d %b %Y %H:%M:%S -0300")
    http, entregas = _Http(RSS.format(data=data)), []
    r = _ciclo(SEG_MADRUGADA, http, {"presente": False}, [{"i": 1, "nota": 9}], entregas)
    assert r["entregue"] == "" and "manhã" in r["motivo"] and not entregas
    manha = SEG_MADRUGADA.replace(hour=10)
    r = _ciclo(manha, http, {"presente": False}, [], entregas)
    assert r["entregue"] == "celular" and len(entregas) == 1


def test_nota_media_vai_pro_resumo_da_noite(pasta):
    data = SEG_TARDE.strftime("%a, %d %b %Y %H:%M:%S -0300")
    http, entregas = _Http(RSS.format(data=data)), []
    _ciclo(SEG_TARDE, http, {"presente": True}, [{"i": 1, "nota": 6}], entregas)
    assert not entregas
    noite = SEG_TARDE.replace(hour=21, minute=10)
    r = _ciclo(noite, http, {"presente": True}, [], entregas)
    assert r["entregue"] and entregas[0][2] is True     # resumo
    r = _ciclo(noite + timedelta(minutes=30), http, {"presente": True}, [], entregas)
    assert len(entregas) == 1                            # um resumo por dia


def test_ignorou_o_chamado_volta_pro_resumo(pasta):
    data = SEG_TARDE.strftime("%a, %d %b %Y %H:%M:%S -0300")
    http, entregas = _Http(RSS.format(data=data)), []
    _ciclo(SEG_TARDE, http, {"presente": False}, [{"i": 1, "nota": 9}], entregas)
    nov.retorno(entregas[0][3], atendeu=False, agora=SEG_TARDE)
    est = json.loads((pasta / nov.ARQ_ESTADO).read_text())
    assert est["fila"] and est["fila"][0]["so_resumo"]


# ── Configuração ─────────────────────────────────────────────────────

def test_configurar_temas_horarios_e_ocupado(pasta):
    assert "Genshin" in nov.configurar({"acao": "status"})["mensagem"]
    r = nov.configurar({"acao": "adicionar_tema", "nome": "Python", "consultas": ["Python release"]})
    # Padrão: Genshin + modelos de IA; o Python entra como terceiro.
    assert r["ok"] and len(nov.carregar_config()["temas"]) == 3
    nov.configurar({"acao": "pausar_tema", "nome": "genshin"})
    assert not nov.carregar_config()["temas"][0]["ativo"]
    nov.configurar({"acao": "ajustar", "max_por_dia": 5, "acordar": "10:00", "silencio_inicio": "00:30"})
    cfg = nov.carregar_config()
    assert cfg["max_por_dia"] == 5 and cfg["acordar"] == "10:00" and cfg["silencio"]["inicio"] == "00:30"
    nov.configurar({"acao": "ocupado_adicionar", "dias": "seg-sex", "inicio": "08:00",
                    "fim": "12:00", "motivo": "aula"})
    assert nov.carregar_config()["ocupado"][0]["dias"] == [0, 1, 2, 3, 4]
    with pytest.raises(nov.NovidadesErro):
        nov.configurar({"acao": "ajustar", "acordar": "25:99"})
    nov.configurar({"acao": "ocupado_remover", "motivo": "aula"})
    assert nov.carregar_config()["ocupado"] == []


def test_push_de_novidade_usa_o_chamado_sem_bronca(monkeypatch):
    import aviso_casa
    enviados = []
    monkeypatch.setattr(aviso_casa, "enviar_push_dados", lambda d, **k: enviados.append(d))
    monkeypatch.setattr(nov, "_avisar_pc", lambda *a: (False, "PC desligado"))
    itens = [{"id": "a", "titulo": "t", "link": "l", "tema_nome": "Genshin Impact"}]
    assert nov.entregar_padrao(itens, "Saiu a 6.2!", False, "nov-1") == "celular"
    assert enviados[0]["type"] == "chamado" and enviados[0]["tipo"] == "novidade"
    assert enviados[0]["bronca"] == "" and enviados[0]["assunto"] == "Saiu a 6.2!"


def test_push_casa_continua_igual(monkeypatch):
    import aviso_casa
    enviados = []
    monkeypatch.setattr(aviso_casa, "enviar_push_dados", lambda d, sessao=None: enviados.append(d) or {})
    aviso_casa.enviar_push("Emily", "Liguei a luz")
    assert enviados == [{"type": "casa_aviso", "titulo": "Emily", "texto": "Liguei a luz"}]
