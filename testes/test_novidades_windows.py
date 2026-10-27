"""Vitor no Windows (dual boot): o Linux some, mas o Discord mostra que ele está no PC."""
import json
from datetime import datetime

import novidades as nov

PC_OFF = lambda: {"online": False, "presente": False}  # noqa: E731
CFG = json.loads(json.dumps(nov.PADRAO))
MADRUGADA = datetime(2026, 10, 19, 2, 30)
TARDE = datetime(2026, 10, 19, 16, 0)


def _est():
    return {"vistos": {}, "fila": [], "entregues": [], "chamadas": [], "amostras": {},
            "resumo_dia": "", "ultimo_ciclo": 0}


def test_jogando_lol_pelo_computador_conta_como_windows():
    ctx = nov.contexto(PC_OFF, lambda: {"status": "dnd", "desktop": True,
                                        "jogando": "League of Legends", "em_call": ""})
    assert ctx["windows"] and ctx["presente"] and ctx["jogando"] == "League of Legends"


def test_em_call_pelo_computador_conta_como_windows():
    ctx = nov.contexto(PC_OFF, lambda: {"status": "online", "desktop": True,
                                        "jogando": "", "em_call": "geral (Amigos)"})
    assert ctx["windows"] and ctx["em_call"] == "geral (Amigos)"


def test_ausente_pelo_computador_conta_como_windows():
    # Vitor deixa o Discord em "ausente" só pelo ícone; não quer dizer que saiu.
    ctx = nov.contexto(PC_OFF, lambda: {"status": "idle", "desktop": True,
                                        "jogando": "", "em_call": ""})
    assert ctx["windows"] and ctx["presente"]


def test_ausente_so_no_celular_continua_pc_desligado():
    ctx = nov.contexto(PC_OFF, lambda: {"status": "idle", "desktop": False,
                                        "jogando": "", "em_call": ""})
    assert not ctx.get("windows") and not ctx["presente"]


def test_online_so_no_celular_continua_pc_desligado():
    ctx = nov.contexto(PC_OFF, lambda: {"status": "online", "desktop": False,
                                        "jogando": "", "em_call": ""})
    assert not ctx.get("windows") and not ctx["presente"]


def test_offline_no_discord_continua_pc_desligado():
    ctx = nov.contexto(PC_OFF, lambda: {"status": "offline", "desktop": False,
                                        "jogando": "", "em_call": ""})
    assert not ctx.get("windows")


def test_linux_ligado_ganha_do_discord():
    pc = lambda: {"online": True, "presente": False, "parado_s": 40, "jogando": ""}  # noqa: E731
    ctx = nov.contexto(pc, lambda: {"status": "online", "desktop": True, "jogando": "", "em_call": "x"})
    assert not ctx.get("windows") and not ctx["presente"]


def test_fonte_antiga_que_devolve_so_o_jogo_ainda_funciona():
    ctx = nov.contexto(PC_OFF, lambda: "Genshin Impact")
    assert ctx["jogando"] == "Genshin Impact" and not ctx.get("windows")


def test_no_windows_de_madrugada_pode_avisar():
    ctx = nov.contexto(PC_OFF, lambda: {"status": "online", "desktop": True,
                                        "jogando": "", "em_call": "geral"})
    assert nov.decidir(ctx, CFG, _est(), MADRUGADA, urgente=False)[0] == "agora"


def test_na_partida_so_urgente_passa():
    ctx = nov.contexto(PC_OFF, lambda: {"status": "dnd", "desktop": True,
                                        "jogando": "League of Legends", "em_call": ""})
    assert nov.decidir(ctx, CFG, _est(), TARDE, urgente=False)[0] == "esperar"
    assert nov.decidir(ctx, CFG, _est(), TARDE, urgente=True)[0] == "agora"


ITENS = [{"id": "a", "titulo": "Claude 6", "link": "https://anthropic.com/x", "tema_nome": "IA",
          "fonte": "Anthropic oficial"}]


def test_no_windows_entrega_por_dm_e_nao_toca_pc_nem_celular(monkeypatch):
    chamados = []
    monkeypatch.setattr(nov, "_avisar_pc", lambda *a: chamados.append("pc") or (True, ""))
    monkeypatch.setattr(nov, "_chamar_celular", lambda *a: chamados.append("celular"))
    enviadas = []
    canal = nov.entregar_padrao(ITENS, "Saiu modelo novo", False, "nov-1", ctx={"windows": True},
                                dm=lambda t, i: enviadas.append(t) or True)
    assert canal == "discord" and enviadas == ["Saiu modelo novo"] and chamados == []


def test_dm_falhou_cai_pro_celular(monkeypatch):
    chamados = []
    monkeypatch.setattr(nov, "_avisar_pc", lambda *a: chamados.append("pc") or (True, ""))
    monkeypatch.setattr(nov, "_chamar_celular", lambda *a: chamados.append("celular"))
    canal = nov.entregar_padrao(ITENS, "texto", False, "nov-2", ctx={"windows": True},
                                dm=lambda t, i: False)
    assert canal == "celular" and chamados == ["celular"]


def test_no_linux_continua_indo_pro_pc(monkeypatch):
    monkeypatch.setattr(nov, "_avisar_pc", lambda *a: (True, ""))
    monkeypatch.setattr(nov, "_chamar_celular", lambda *a: (_ for _ in ()).throw(AssertionError))
    assert nov.entregar_padrao(ITENS, "texto", False, "nov-3", ctx={"online": True},
                               dm=lambda t, i: (_ for _ in ()).throw(AssertionError)) == "pc"


def test_ciclo_passa_o_contexto_do_windows_pra_entrega(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_NOVIDADES_DIR", str(tmp_path))
    monkeypatch.setattr(nov, "ARQ_ESTADO", tmp_path / "estado.json", raising=False)
    monkeypatch.setattr(nov, "_avisar_pc", lambda *a: (_ for _ in ()).throw(AssertionError("PC")))
    monkeypatch.setattr(nov, "_chamar_celular", lambda *a: (_ for _ in ()).throw(AssertionError("cel")))
    monkeypatch.setattr(nov, "_dm_discord", lambda t, i: True)
    est = _est()
    est["fila"] = [dict(ITENS[0], nota=9, urgente=True, resumo="Claude 6 saiu", achado=TARDE.timestamp(),
                        tema="ia")]
    monkeypatch.setattr(nov, "_estado", lambda: est)
    monkeypatch.setattr(nov, "_gravar_json", lambda *a: None)
    res = nov.ciclo(TARDE, pc=PC_OFF,
                    discord=lambda: {"status": "online", "desktop": True, "jogando": "", "em_call": "geral"},
                    falar=lambda d: "Vitor, saiu o Claude 6", coletar_agora=False)
    assert res["entregue"] == "discord"
