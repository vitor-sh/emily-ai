"""Discord: resposta inteira, links com prévia, aviso no histórico do direct, imagem no direct,
e modelo de IA velho fora das novidades."""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import discord_bot as bot  # noqa: E402
import modelo  # noqa: E402
import novidades as nov  # noqa: E402


# ── resposta cortada ────────────────────────────────────────────────

def test_resposta_com_muitas_linhas_nao_perde_nada():
    linhas = ["a pesquisa n trouxe nada confiável de queda geral hj",
              "mas navegador funcionar n prova que a internet tá ok pro lol",
              "pra se defender:",
              "1. grava o ping enquanto joga",
              "2. abre ticket no suporte da riot com o print"]
    partes = modelo.quebrar_resposta_discord("\n".join(linhas))
    junto = "\n".join(partes)
    for linha in linhas:
        assert linha in junto
    assert len(partes) <= 3


def test_nenhuma_parte_passa_do_limite_do_discord():
    texto = ("frase comprida de teste " * 200).strip()
    partes = modelo.quebrar_resposta_discord(texto)
    assert all(len(p) <= 2000 for p in partes)
    assert " ".join(partes).split() == texto.split()


def test_bloco_grande_em_linhas_tambem_cabe():
    texto = "linha um\nlinha dois\n" + "\n".join(f"item {i} " + "x" * 80 for i in range(60))
    partes = modelo.quebrar_resposta_discord(texto)
    assert all(len(p) <= 2000 for p in partes)
    assert "item 59" in partes[-1]


# ── links do aviso ──────────────────────────────────────────────────

class _Resp:
    def __init__(self, url, text=""):
        self.url, self.text = url, text


class _HttpRedir:
    def get(self, url, **_):
        return _Resp("https://tecstudio.com.br/gpt-6-astra")


class _HttpPreso:
    def get(self, url, **_):
        return _Resp(url, "<html>sem destino</html>")


def test_link_do_google_vira_link_do_site_com_previa():
    itens = [{"titulo": "OpenAI lança GPT-6 Astra", "fonte": "TecStudio",
              "link": "https://news.google.com/rss/articles/CBMi123?oc=5"}]
    msgs = nov.links_para_discord(itens, _HttpRedir())
    assert len(msgs) == 1
    assert "https://tecstudio.com.br/gpt-6-astra" in msgs[0]
    assert "<https://tecstudio" not in msgs[0]          # sem <> a prévia aparece
    assert "**TecStudio**" in msgs[0]


def test_link_que_nao_resolve_fica_limpo_e_nao_cru():
    itens = [{"titulo": "x", "fonte": "Site", "link": "https://news.google.com/rss/articles/AAA?oc=5"}]
    msgs = nov.links_para_discord(itens, _HttpPreso())
    assert "[abrir a notícia](<https://news.google.com/rss/articles/AAA?oc=5>)" in msgs[0]


def test_um_link_por_mensagem_e_sem_corte():
    itens = [{"titulo": f"t{i}", "fonte": "F", "link": f"https://site{i}.com/" + "a" * 300}
             for i in range(4)]
    msgs = nov.links_para_discord(itens, _HttpPreso())
    assert len(msgs) == 4
    assert all(m.endswith("a" * 300) for m in msgs)


# ── contexto: aviso entra no histórico do direct ───────────────────

def test_aviso_no_direct_entra_no_historico(monkeypatch, tmp_path):
    import historico_dm
    monkeypatch.setattr(historico_dm, "ARQUIVO", tmp_path / "dm.json")
    monkeypatch.setattr(historico_dm, "_cache", {})
    monkeypatch.setattr(historico_dm, "_carregado", False)

    enviados = []

    class _User:
        async def send(self, t):
            enviados.append(t)

    loop = asyncio.new_event_loop()
    import threading
    threading.Thread(target=loop.run_forever, daemon=True).start()
    try:
        monkeypatch.setattr(bot, "_loop", loop)
        monkeypatch.setattr(bot, "_config", {"usuario_id": 999})
        monkeypatch.setattr(bot, "_pronto_discord", lambda: "")
        monkeypatch.setattr(bot, "_client", SimpleNamespace(get_user=lambda uid: _User()))
        _sleep_original = asyncio.sleep
        monkeypatch.setattr(bot.asyncio, "sleep", lambda *_: _sleep_original(0))
        ok = bot.mandar_dm_dono("Vitor, saiu o GPT-6 Astra", extras=["**F**: t\nhttps://a.com"],
                                contexto="[IA] OpenAI lança GPT-6 Astra (fonte: TecStudio)")
    finally:
        loop.call_soon_threadsafe(loop.stop)
    assert ok
    assert enviados == ["Vitor, saiu o GPT-6 Astra", "**F**: t\nhttps://a.com"]
    hist = historico_dm.formatar(999)
    assert "GPT-6 Astra" in hist and "TecStudio" in hist


# ── imagem no direct ───────────────────────────────────────────────

def test_direct_manda_imagem_pro_modelo(monkeypatch):
    vistos = []

    def falso(turno, **_):
        vistos.append(turno[1]["content"])
        return "vi o print"

    monkeypatch.setattr(modelo.llm, "chamar_com_ferramentas", falso)
    img = {"media_type": "image/png", "data": "aGVsbG8="}
    modelo.responder_dm_discord(["olha isso"], nome="Ana", user_id=5, imagens=[img])
    conteudo = vistos[0]
    assert isinstance(conteudo, list)
    assert any(c.get("type") == "image" and c["source"]["data"] == "aGVsbG8=" for c in conteudo)


def test_direct_so_com_imagem_nao_e_ignorado(monkeypatch):
    agendados = []

    class _Timer:
        def __init__(self, *_a, **_k):
            self.daemon = True

        def start(self):
            agendados.append(True)

        def cancel(self):
            pass

    monkeypatch.setattr(bot.threading, "Timer", _Timer)
    monkeypatch.setattr(bot, "_config", {"usuario_id": 7})
    monkeypatch.setattr(bot, "_dm_pendentes", {})
    autor = SimpleNamespace(id=7, bot=False, name="vitor")
    msg = SimpleNamespace(author=autor, content="")
    bot._dm_receber(msg, [{"media_type": "image/png", "data": "x"}])
    assert agendados
    assert bot._dm_pendentes[7]["imagens"]


# ── modelo de IA velho ─────────────────────────────────────────────

def test_reconhece_nome_de_modelo():
    assert "gpt-6 astra" in nov.modelos_citados("OpenAI lança GPT-6 Astra com recorde")
    assert "claude opus 5.5" in nov.modelos_citados("Claude Opus 5.5 vs GPT-6 Astra")
    assert nov.modelos_citados("OpenAI new model") == set()
    assert nov.modelos_citados("GPT-6 model is here") == {"gpt-6"}


def test_modelo_ja_avisado_nao_volta():
    agora = datetime(2026, 10, 21, 12).timestamp()
    est = {"entregues": [{"ts": agora - 86400, "itens": [{"titulo": "OpenAI lança GPT-6 Astra"}]}]}
    itens = [{"titulo": "GPT-6 Astra manda bem em COBOL"},
             {"titulo": "OpenAI anuncia GPT-6.5"},
             {"titulo": "OpenAI muda política de uso"}]
    saida = nov.filtrar_modelos_velhos(est, itens, agora)
    titulos = [i["titulo"] for i in saida]
    assert "GPT-6 Astra manda bem em COBOL" not in titulos
    assert "OpenAI anuncia GPT-6.5" in titulos
    assert "OpenAI muda política de uso" in titulos


def test_modelo_visto_faz_tempo_vira_velho_e_novo_passa_na_primeira():
    agora = datetime(2026, 10, 21, 12).timestamp()
    est = {}
    primeira = nov.filtrar_modelos_velhos(est, [{"titulo": "Claude Opus 6 chega", "ts": agora}], agora)
    assert primeira
    depois = nov.filtrar_modelos_velhos(est, [{"titulo": "Review do Claude Opus 6"}],
                                        agora + nov.MODELO_VELHO_S + 60)
    assert depois == []


def test_comparacao_com_modelo_novo_ainda_passa():
    agora = datetime(2026, 10, 21, 12).timestamp()
    est = {"modelos": {"gpt-6 astra": {"visto": agora - 10 * 86400, "avisado": True}},
           "modelos_semeados": True}
    saida = nov.filtrar_modelos_velhos(est, [{"titulo": "Claude Opus 7 bate GPT-6 Astra"}], agora)
    assert saida
