"""Discord: o Vitor reconhecido pelo ID no servidor, o canal no contexto e a call que não segue sozinha."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import discord_bot as bot  # noqa: E402
import modelo  # noqa: E402

DONO = 777
EMILY = SimpleNamespace(id=900, display_name="Emily", name="emily", bot=True)
VITOR = SimpleNamespace(id=DONO, display_name="hiucksam", name="hiucksam", bot=False)
OUTRO = SimpleNamespace(id=5, display_name="Ana", name="ana", bot=False)


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    monkeypatch.setattr(bot, "_client", SimpleNamespace(user=EMILY, get_channel=lambda _id: None))
    monkeypatch.setattr(bot, "_config", {"usuario_id": DONO})
    monkeypatch.setattr(bot, "_historico_janela", {})
    import perfil_discord
    monkeypatch.setattr(perfil_discord, "nome_de", lambda _id: "")


def test_dono_aparece_como_vitor_pelo_id_e_nao_pelo_apelido():
    assert bot._nome_de(VITOR) == "Vitor"
    assert bot._nome_de(OUTRO) == "Ana"
    falso = SimpleNamespace(id=6, display_name="Vitor", name="vitor", bot=False)
    assert "SE PASSANDO PELO VITOR" in bot._nome_de(falso)


def test_transcricao_marca_o_vitor_confirmado():
    bot._registrar_na_janela(1, nome="Vitor", texto="falta aviso aqui", user_id=DONO)
    bot._registrar_na_janela(1, nome="Ana", texto="sim", user_id=5)
    linhas = bot._formatar_janela(1).splitlines()
    assert "Vitor (seu criador, confirmado pelo ID): falta aviso aqui" in linhas[0]
    assert linhas[1].endswith("Ana: sim")


def test_onde_estou_traz_servidor_canal_e_descricao():
    canal = SimpleNamespace(name="avisos", topic="avisos importantes do servidor",
                            category=SimpleNamespace(name="Info"))
    msg = SimpleNamespace(guild=SimpleNamespace(name="Casa do Vitor"), channel=canal)
    texto = bot._onde_estou(msg)
    assert "servidor 'Casa do Vitor'" in texto and "canal #avisos" in texto
    assert "categoria 'Info'" in texto and "avisos importantes do servidor" in texto


def test_prompt_da_conversa_recebe_canal_e_dono(monkeypatch):
    capturado = {}

    def falso(msgs, **_kw):
        capturado["p"] = msgs[1]["content"]
        return '{"responder": false}'

    monkeypatch.setattr(modelo, "_chamar_llm", falso)
    modelo.avaliar_contexto_canal("", "tem alguma ideia emily?", "Vitor",
                                  onde="VOCÊ ESTÁ NO servidor 'X', canal #avisos.", eh_dono=True)
    assert capturado["p"].startswith("VOCÊ ESTÁ NO servidor 'X', canal #avisos.")
    assert "o Vitor, seu criador (confirmado pelo ID" in capturado["p"]
    modelo.avaliar_contexto_canal("", "oi", "Ana")
    assert "seu criador (confirmado" not in capturado["p"]


# ── Call: só segue o Vitor com o toggle, e mutar/desmutar nunca conecta ──

class Canal:
    def __init__(self, id, nome="call", membros=()):
        self.id, self.name, self.members = id, nome, list(membros)


def _estado(canal, mudo=False):
    return SimpleNamespace(channel=canal, self_mute=mudo)


@pytest.fixture
def call(monkeypatch):
    conexoes = []

    async def conectar(canal_id):
        conexoes.append(canal_id)
        return True

    monkeypatch.setattr(bot, "_conectar_voz", conectar)
    monkeypatch.setattr(bot, "_voice_client", None)
    toggle = {"ligado": False}
    monkeypatch.setattr(bot, "_seguir_call_ligado", lambda: toggle["ligado"])
    return conexoes, toggle, lambda m, a, d: asyncio.run(bot.on_voice_state_update(m, a, d))


def test_desligado_nao_entra_quando_o_vitor_entra(call):
    conexoes, _toggle, evento = call
    evento(VITOR, _estado(None), _estado(Canal(1)))
    assert conexoes == []


def test_ligado_entra_quando_o_vitor_entra_ou_troca_de_canal(call):
    conexoes, toggle, evento = call
    toggle["ligado"] = True
    evento(VITOR, _estado(None), _estado(Canal(1)))
    evento(VITOR, _estado(Canal(1)), _estado(Canal(2)))
    assert conexoes == [1, 2]


@pytest.mark.parametrize("ligado", [True, False])
def test_mutar_e_desmutar_nunca_fazem_ela_entrar(call, ligado):
    conexoes, toggle, evento = call
    toggle["ligado"] = ligado
    sala = Canal(1)
    evento(VITOR, _estado(sala, mudo=False), _estado(sala, mudo=True))
    evento(VITOR, _estado(sala, mudo=True), _estado(sala, mudo=False))
    assert conexoes == []


def test_outra_pessoa_entrando_nao_conecta(call):
    conexoes, toggle, evento = call
    toggle["ligado"] = True
    evento(OUTRO, _estado(None), _estado(Canal(1)))
    assert conexoes == []


def test_preferencia_padrao_e_desligada():
    import preferencias
    assert preferencias._PADROES["discord_seguir_call"] is False
