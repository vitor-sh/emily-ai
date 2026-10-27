"""Discord: quem fala com quem, convocação por @everyone/@here/cargo e risada que nunca repete."""
from __future__ import annotations

import random
import sys
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import discord_bot as bot  # noqa: E402
import modelo  # noqa: E402


class Msg:
    def __init__(self, autor, content="", mentions=(), role_mentions=(), reply_de=None,
                 everyone=False, guild=None):
        self.author = autor
        self.content = content
        self.clean_content = content
        self.mentions = list(mentions)
        self.role_mentions = list(role_mentions)
        self.mention_everyone = everyone
        self.guild = guild
        self.reference = SimpleNamespace(resolved=reply_de) if reply_de is not None else None


class Cargo:
    def __init__(self, id, name, padrao=False):
        self.id, self.name, self._padrao = id, name, padrao

    def is_default(self):
        return self._padrao


def _pessoa(id, nome):
    return SimpleNamespace(id=id, display_name=nome, name=nome.lower(), bot=False)


EMILY = SimpleNamespace(id=900, display_name="Emily", name="emily", bot=True)
ANA = _pessoa(910001, "Ana")
BIA = _pessoa(910002, "Bia")
CARGO_BOTS = Cargo(50, "Bots")
CARGO_MODS = Cargo(51, "Mods")
GUILD = SimpleNamespace(me=SimpleNamespace(roles=[Cargo(1, "@everyone", True), CARGO_BOTS]))


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    monkeypatch.setattr(bot, "_client", SimpleNamespace(user=EMILY))
    monkeypatch.setattr(bot.discord, "Message", Msg)
    monkeypatch.setattr(bot, "_config", {"usuario_id": 1})
    import perfil_discord
    monkeypatch.setattr(perfil_discord, "nome_de", lambda _id: "")


def _m(autor=ANA, **kw):
    kw.setdefault("guild", GUILD)
    return Msg(autor, **kw)


@pytest.mark.parametrize("mensagem,motivo", [
    (lambda: _m(content="oi", mentions=[EMILY]), "marcaram você"),
    (lambda: _m(content="kkk", reply_de=Msg(EMILY, "piada")), "responderam"),
    (lambda: _m(content="@everyone reunião agora", everyone=True), "@everyone/@here"),
    (lambda: _m(content="@here alguém on?"), "@everyone/@here"),
    (lambda: _m(content="bots, conferem isso", role_mentions=[CARGO_BOTS]), "@Bots"),
])
def test_convocacoes(mensagem, motivo):
    assert motivo in bot._motivo_convocacao(mensagem())


def test_cargo_que_ela_nao_tem_nao_convoca():
    assert bot._motivo_convocacao(_m(content="mods vem cá", role_mentions=[CARGO_MODS])) == ""


@pytest.mark.parametrize("mensagem,esperado", [
    (lambda: _m(content="tu viu o jogo?", reply_de=Msg(BIA, "e ai")), "reply para Bia"),
    (lambda: _m(content="e aí, bora?", mentions=[BIA]), "marcou Bia"),
    (lambda: _m(content="mods aqui", role_mentions=[CARGO_MODS]), "marcou cargo @Mods"),
])
def test_conversa_entre_outros_fica_de_fora(mensagem, esperado):
    assert bot._conversa_alheia(mensagem(), mensagem().content) == esperado


@pytest.mark.parametrize("mensagem", [
    lambda: _m(content="alguém sabe arrumar o pc?"),                                   # aberta
    lambda: _m(content="emily o que tu acha?", reply_de=Msg(BIA, "x")),                # citou o nome
    lambda: _m(content="Emíly vê isso", mentions=[BIA]),                                # com acento
    lambda: _m(content="@everyone olha isso", mentions=[BIA], everyone=True),
])
def test_quando_ela_pode_entrar(mensagem):
    m = mensagem()
    assert bot._conversa_alheia(m, m.content) == ""


def test_nome_parecido_nao_conta_como_citar():
    assert not bot._citou_nome_emily("a emilia chegou")
    assert not bot._citou_nome_emily("premium")
    assert bot._citou_nome_emily("EMILY vem cá") and bot._citou_nome_emily("emi tu viu")


def test_transcricao_mostra_quem_marcou_quem(monkeypatch):
    monkeypatch.setattr(bot, "_historico_janela", {})
    bot._registrar_na_janela(1, nome="Ana", texto="bora jogar?", marcou=["Bia"])
    bot._registrar_na_janela(1, nome="Bia", texto="bora", respondendo_a="Ana")
    bot._registrar_na_janela(1, nome="Ana", texto="@everyone jogo 20h",
                             convocou="chamaram todo mundo do servidor")
    bot._registrar_na_janela(1, nome="Ana", texto="kkk", respondendo_a="Emily")
    linhas = bot._formatar_janela(1).splitlines()
    assert "Ana [marcou Bia, NÃO era com você]" in linhas[0]
    assert "Bia [respondendo a Ana, NÃO era com você]" in linhas[1]
    assert "chamou você: chamaram todo mundo" in linhas[2] and "NÃO era" not in linhas[2]
    assert "respondendo a você" in linhas[3] and "NÃO era" not in linhas[3]


def test_risada_nunca_repete_o_mesmo_jeito():
    recentes = deque(maxlen=40)
    aleatorio = random.Random(7)
    saidas = [modelo.variar_risadas("kkk mano", recentes, aleatorio) for _ in range(25)]
    risadas = [s.split()[0] for s in saidas]
    assert len(set(risadas)) == len(risadas)
    assert all(r.lower().count("k") >= 2 for r in risadas)
    assert all(s.endswith(" mano") for s in saidas)


def test_risada_gigante_e_maiuscula_se_mantem_parecidas():
    recentes = deque(["kkkkkkkkkkkkkkkkkkkkkkkk"], maxlen=40)
    nova = modelo.variar_risadas("kkkkkkkkkkkkkkkkkkkkkkkk", recentes, random.Random(1))
    assert nova != "kkkkkkkkkkkkkkkkkkkkkkkk" and len(nova) >= 20
    recentes = deque(["KKKKKK"], maxlen=40)
    assert modelo.variar_risadas("KKKKKK", recentes, random.Random(2)).isupper()


def test_texto_sem_risada_fica_igual():
    for texto in ("ok", "bora jogar", "o kd é dele", "skate", "KD/A"):
        assert modelo.variar_risadas(texto, deque(), random.Random(0)) == texto


def test_prompt_de_entrar_na_conversa(monkeypatch):
    capturado = {}

    def falso(msgs, **_kw):
        capturado["p"] = msgs[1]["content"]
        return '{"responder": false}'

    monkeypatch.setattr(modelo, "_chamar_llm", falso)
    modelo.avaliar_contexto_canal("", "alguém on?", "Ana")
    assert "Ninguém te chamou" in capturado["p"] and "Na dúvida se era com você, NÃO entre" in capturado["p"]
    modelo.avaliar_contexto_canal("", "@here reunião", "Ana", convocacao="chamaram todo mundo")
    assert "VOCÊ FOI CHAMADA: chamaram todo mundo" in capturado["p"]
