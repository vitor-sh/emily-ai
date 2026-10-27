"""Discord: continuar a conversa com quem ela acabou de responder, sem reply nem marcação."""
from __future__ import annotations

import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import discord_bot as bot  # noqa: E402
import modelo  # noqa: E402

EMILY = SimpleNamespace(id=900, display_name="Emily", name="emily", bot=True)
ANA = SimpleNamespace(id=1, display_name="Ana", name="ana", bot=False)
BIA = SimpleNamespace(id=2, display_name="Bia", name="bia", bot=False)
GUILD = SimpleNamespace(me=SimpleNamespace(roles=[]))
GERAL = SimpleNamespace(id=10, name="geral")
MEMES = SimpleNamespace(id=11, name="memes")
_ids = iter(range(5000, 99999))


class Msg:
    def __init__(self, autor, content="", canal=GERAL, guild=GUILD, reply_de=None, mentions=()):
        self.id = next(_ids)
        self.author, self.content, self.clean_content = autor, content, content
        self.channel, self.guild = canal, guild
        self.mentions, self.role_mentions, self.mention_everyone = list(mentions), [], False
        self.attachments = []
        self.reference = (SimpleNamespace(resolved=reply_de, message_id=reply_de.id)
                          if reply_de is not None else None)
        self.created_at = SimpleNamespace(timestamp=lambda: time.time())


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    monkeypatch.setattr(bot, "_client", SimpleNamespace(user=EMILY))
    monkeypatch.setattr(bot.discord, "Message", Msg)
    monkeypatch.setattr(bot, "_config", {"usuario_id": 999})
    monkeypatch.setattr(bot, "_historico_janela", {})
    monkeypatch.setattr(bot, "_conversas_ativas", {})
    monkeypatch.setattr(bot, "_conversas_rajada", {})
    monkeypatch.setattr(bot, "_CONVERSA_RAJADA_S", 0.05)
    import perfil_discord
    monkeypatch.setattr(perfil_discord, "nome_de", lambda _id: "")


def _emily_responde(a: Msg, texto="sim, eu acho", canal=GERAL):
    resposta = Msg(EMILY, texto, canal=canal, reply_de=a)
    bot._registrar_na_janela(canal.id, nome="Emily", texto=texto, message=resposta, eh_emily=True,
                             respondendo_a=bot._alvo_do_reply(resposta))
    bot._registrar_conversa(resposta)
    return resposta


def _chega(msg: Msg):
    bot._registrar_na_janela(msg.channel.id, nome=bot._nome_de(msg.author), texto=msg.content,
                             message=msg, user_id=msg.author.id,
                             respondendo_a=bot._alvo_do_reply(msg), marcou=bot._outros_marcados(msg))
    return msg


def test_resposta_dela_abre_conversa_so_com_essa_pessoa_nesse_canal():
    _emily_responde(_chega(Msg(ANA, "emily tu gosta de pizza?")))
    assert bot._conversa_ativa(GERAL.id, ANA.id) is not None
    assert bot._conversa_ativa(GERAL.id, BIA.id) is None          # outra pessoa não herda
    assert bot._conversa_ativa(MEMES.id, ANA.id) is None          # outro canal não herda


def test_dm_nao_abre_conversa_de_servidor():
    pergunta = Msg(ANA, "oi", guild=None)
    bot._registrar_conversa(Msg(EMILY, "oi", guild=None, reply_de=pergunta))
    assert bot._conversas_ativas == {}


def test_conversa_expira(monkeypatch):
    _emily_responde(_chega(Msg(ANA, "emily oi")))
    monkeypatch.setattr(bot, "_CONVERSA_TTL_S", -1)
    assert bot._conversa_ativa(GERAL.id, ANA.id) is None


def test_duas_recusas_encerram_e_resposta_reabre():
    original = _chega(Msg(ANA, "emily oi"))
    _emily_responde(original)
    bot._resultado_conversa(GERAL.id, ANA.id, False)
    assert bot._conversa_ativa(GERAL.id, ANA.id) is not None
    bot._resultado_conversa(GERAL.id, ANA.id, False)
    assert bot._conversa_ativa(GERAL.id, ANA.id) is None
    _emily_responde(original)
    assert bot._conversa_ativa(GERAL.id, ANA.id)["recusas"] == 0


def test_rajada_avalia_so_a_ultima_mensagem(monkeypatch):
    chamadas = []
    monkeypatch.setattr(bot, "_avaliar_e_responder_contexto",
                        lambda canal, texto, nome, msg, ign, hist, continuacao="": chamadas.append(
                            (texto, continuacao, hist)) or True)
    _emily_responde(_chega(Msg(ANA, "emily qual teu jogo favorito?")), "minecraft")
    estado = bot._conversa_ativa(GERAL.id, ANA.id)
    for texto in ("serio?", "eu achava q era", "valorant"):
        bot._agendar_continuacao(GERAL.id, _chega(Msg(ANA, texto)), "Ana", estado)
    time.sleep(0.3)
    assert len(chamadas) == 1
    texto, continuacao, hist = chamadas[0]
    assert texto == "valorant" and "conversando com Ana" in continuacao
    assert "serio?" in hist and "eu achava q era" in hist and "valorant" not in hist


def test_convocacao_cancela_a_continuacao_pendente(monkeypatch):
    chamadas = []
    monkeypatch.setattr(bot, "_avaliar_e_responder_contexto", lambda *a, **k: chamadas.append(a) or True)
    _emily_responde(_chega(Msg(ANA, "emily oi")))
    bot._agendar_continuacao(GERAL.id, _chega(Msg(ANA, "e ai")), "Ana", bot._conversa_ativa(GERAL.id, ANA.id))
    bot._cancelar_rajada(GERAL.id, ANA.id)                         # chegou uma menção logo depois
    time.sleep(0.2)
    assert chamadas == []


def test_avisa_quando_outra_pessoa_entrou_no_papo():
    _emily_responde(_chega(Msg(ANA, "emily oi")))
    estado = bot._conversa_ativa(GERAL.id, ANA.id)
    _chega(Msg(BIA, "ana tu vem hj?", mentions=[ANA]))
    msg = _chega(Msg(ANA, "vou sim"))
    texto = bot._descrever_continuacao(GERAL.id, msg, "Ana", estado)
    assert "Bia falou com Ana" in texto and "não você" in texto


def test_sem_terceiros_nao_ha_aviso():
    _emily_responde(_chega(Msg(ANA, "emily oi")))
    estado = bot._conversa_ativa(GERAL.id, ANA.id)
    _chega(Msg(BIA, "alguém viu o jogo?"))                        # aberta, não pra Ana
    texto = bot._descrever_continuacao(GERAL.id, _chega(Msg(ANA, "kkk verdade")), "Ana", estado)
    assert "ATENÇÃO" not in texto


def test_reply_para_outra_pessoa_nao_e_continuacao():
    _emily_responde(_chega(Msg(ANA, "emily oi")))
    bia = _chega(Msg(BIA, "ana bora jogar"))
    resposta = Msg(ANA, "bora", reply_de=bia)
    assert bot._conversa_alheia(resposta, resposta.content) == "reply para Bia"


def test_autor_respondido_pela_janela_quando_o_discord_nao_resolve():
    pergunta = _chega(Msg(ANA, "emily oi"))
    resposta = Msg(EMILY, "oi", reply_de=pergunta)
    resposta.reference = SimpleNamespace(resolved=None, message_id=pergunta.id)
    assert bot._autor_respondido(resposta) is ANA


def test_transcricao_da_continuacao_tira_so_a_mensagem_atual():
    a = _chega(Msg(ANA, "um"))
    b = _chega(Msg(ANA, "dois"))
    c = _chega(Msg(BIA, "tres"))
    hist = bot._formatar_janela(GERAL.id, excluir_msg=b)
    assert "um" in hist and "tres" in hist and "dois" not in hist


def test_prompt_da_continuacao_e_da_personalidade(monkeypatch):
    capturado = {}

    def falso(msgs, **_kw):
        capturado["p"], capturado["s"] = msgs[1]["content"], msgs[0]["content"]
        return '{"responder": true, "resposta": "pq?"}'

    monkeypatch.setattr(modelo, "_chamar_llm", falso)
    r = modelo.avaliar_contexto_canal("Ana: emily oi\nEmily (você): oi", "e ai", "Ana",
                                      continuacao="Você estava conversando com Ana neste canal")
    assert r["responder"] and "CONVERSA EM ANDAMENTO: Você estava conversando com Ana" in capturado["p"]
    assert "Ninguém te chamou" not in capturado["p"]
    assert "NÃO pega leve" in capturado["s"] and "sla" in capturado["s"] and "plmds" in capturado["s"]
    assert "na maioria das respostas não precisa xingar" in capturado["s"].lower()


@pytest.fixture
def on_message(monkeypatch):
    """on_message de verdade, com moderação, suporte, perfil e monitor desligados."""
    import asyncio
    import discord_monitor
    import moderacao
    import perfil_discord
    import suporte
    eventos = {"continuacao": [], "espontanea": [], "mencao": []}
    monkeypatch.setattr(bot, "_escuta_discord_ativa", SimpleNamespace(is_set=lambda: True))
    monkeypatch.setattr(discord_monitor, "pode_responder", lambda: True)
    monkeypatch.setattr(moderacao, "ATIVO", False)
    monkeypatch.setattr(suporte, "ATIVO", False)
    monkeypatch.setattr(suporte, "talvez_oferecer_ajuda", lambda *a: False)
    monkeypatch.setattr(perfil_discord, "observar", lambda *a, **k: None)
    monkeypatch.setattr(perfil_discord, "deve_extrair", lambda *_: False)
    monkeypatch.setattr(bot, "_contexto_preenchido", {GERAL.id, MEMES.id})
    monkeypatch.setattr(bot, "_tratar_resposta_de_confirmacao", lambda *a: False)
    monkeypatch.setattr(bot, "_deve_rotear_admin_sem_mencao", lambda *a: False)
    monkeypatch.setattr(bot, "_agendar_continuacao", lambda c, m, n, e: eventos["continuacao"].append(m.content))
    monkeypatch.setattr(bot, "_enfileirar_mencao", lambda c, t, n, m, h: eventos["mencao"].append(t))

    class Thread:
        def __init__(self, target=None, args=(), **_k):
            self.args = args

        def start(self):
            eventos["espontanea"].append(self.args[1])

    # Só o módulo do bot vê a Thread falsa: trocar threading.Thread global trava o asyncio.to_thread.
    import threading as _threading
    falso = {n: getattr(_threading, n) for n in dir(_threading) if not n.startswith("__")}
    falso["Thread"] = Thread
    monkeypatch.setattr(bot, "threading", SimpleNamespace(**falso))
    return lambda msg: asyncio.run(bot.on_message(msg)), eventos


def test_fluxo_completo_da_continuacao(on_message):
    enviar, eventos = on_message
    pergunta = Msg(ANA, "emily tu curte anime?", mentions=[EMILY])
    enviar(pergunta)
    assert eventos["mencao"] == ["emily tu curte anime?"]
    enviar(Msg(EMILY, "curto sim, e tu?", reply_de=pergunta))     # ela responde com reply
    enviar(Msg(ANA, "eu tb mano"))                                 # sem reply nem marcação
    assert eventos["continuacao"] == ["eu tb mano"]
    enviar(Msg(BIA, "eu tb mano"))                                 # outra pessoa: espontânea
    assert eventos["espontanea"] == ["eu tb mano"]
    enviar(Msg(ANA, "oi", canal=MEMES))                            # outro canal: espontânea
    assert eventos["espontanea"] == ["eu tb mano", "oi"]
    assert eventos["continuacao"] == ["eu tb mano"]


def test_fluxo_reply_pra_outro_encerra_aos_poucos(on_message):
    enviar, eventos = on_message
    pergunta = Msg(ANA, "emily oi", mentions=[EMILY])
    enviar(pergunta)
    enviar(Msg(EMILY, "oi", reply_de=pergunta))
    bia = Msg(BIA, "ana vem jogar")
    enviar(bia)
    enviar(Msg(ANA, "bora", reply_de=bia))                         # falando com a Bia
    enviar(Msg(ANA, "to indo", reply_de=bia))
    assert eventos["continuacao"] == []
    assert bot._conversa_ativa(GERAL.id, ANA.id) is None           # duas recusas: conversa fechada
