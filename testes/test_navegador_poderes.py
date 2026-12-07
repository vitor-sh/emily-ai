"""Poderes novos da extensão: ponte pelo gateway, segurança, transcrição, massa."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "emily-gateway-service"))

import navegador  # noqa: E402
import navegador_poderes as np_  # noqa: E402


# ─── Ponte: navegador.py manda pelo gateway quando não tem extensão direta ───

class _Resp:
    def __init__(self, dados, ok=True):
        self._d, self.ok = dados, ok

    def json(self):
        return self._d


def test_sem_cliente_direto_usa_gateway(monkeypatch, tmp_path):
    segredo = tmp_path / "s.secret"
    segredo.write_text("abc123")
    monkeypatch.setattr(navegador, "_CAMINHO_SEGREDO_GATEWAY", segredo)
    monkeypatch.setattr(navegador, "_clientes", set())
    monkeypatch.setattr(navegador, "_modo_bastidor", True)
    navegador._cache_status_gateway.update(quando=0.0, conectado=False)
    pedidos = []
    import requests

    def get(url, headers=None, timeout=None):
        pedidos.append(("GET", url, headers))
        return _Resp({"conectado": True})

    def post(url, headers=None, json=None, timeout=None):
        pedidos.append(("POST", url, headers, json))
        return _Resp({"tipo": "ok", "url": "https://x.com"})

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requests, "post", post)
    assert navegador.esta_conectado() is True
    r = navegador.enviar_comando_com_id("obter_url_atual", timeout=5)
    assert r == {"tipo": "ok", "url": "https://x.com"}
    _, url, headers, corpo = pedidos[-1]
    assert url.startswith("http://127.0.0.1:") and url.endswith("/local/navegador/executar")
    assert headers == {"X-Emily-Local": "abc123"}
    assert corpo["acao"] == "obter_url_atual" and corpo["parametros"]["bastidor"] is True


def test_sem_segredo_nao_conecta(monkeypatch, tmp_path):
    monkeypatch.setattr(navegador, "_CAMINHO_SEGREDO_GATEWAY", tmp_path / "nao_existe")
    monkeypatch.setattr(navegador, "_clientes", set())
    navegador._cache_status_gateway.update(quando=0.0, conectado=False)
    assert navegador.esta_conectado() is False
    assert navegador.enviar_comando_com_id("ping", timeout=1) is None


# ─── Ponte: rota local do gateway ─────────────────────────────────────────────

@pytest.fixture
def gateway(monkeypatch, tmp_path):
    monkeypatch.setenv("EMILY_HK_PERMANENTE", "0")
    monkeypatch.setenv("EMILY_BROWSER_PERMANENTE", "0")
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    sys.modules.pop("emily_gateway", None)
    import emily_gateway
    return emily_gateway


class _BridgeFalsa:
    def __init__(self):
        self.chamadas = []

    def status(self):
        return {"ok": True, "conectado": True}

    def executar(self, acao, timeout=12.0, **p):
        self.chamadas.append((acao, timeout, p))
        return {"ok": True, "browser": {"tipo": "ok", "acao": acao, "request_id": "gw-x"}}


def test_rota_local_exige_segredo_e_recusa_proxy(gateway):
    arquivo = gateway.CAMINHO_SEGREDO_NAVEGADOR
    assert arquivo.is_file() and (sys.platform == "win32" or (arquivo.stat().st_mode & 0o777) == 0o600)
    segredo = arquivo.read_text()
    ponte = _BridgeFalsa()
    gateway._browser_bridge = ponte
    cliente = gateway.APP.test_client()
    base = {"REMOTE_ADDR": "127.0.0.1"}
    assert cliente.get("/local/navegador/status", environ_base=base).status_code == 403
    assert cliente.get("/local/navegador/status", headers={"X-Emily-Local": "errado"},
                       environ_base=base).status_code == 403
    # Mesmo com o segredo certo, tráfego que veio por túnel/proxy é recusado.
    assert cliente.get("/local/navegador/status",
                       headers={"X-Emily-Local": segredo, "X-Forwarded-For": "8.8.8.8"},
                       environ_base=base).status_code == 403
    assert cliente.get("/local/navegador/status", headers={"X-Emily-Local": segredo},
                       environ_base={"REMOTE_ADDR": "10.0.0.5"}).status_code == 403
    ok = cliente.get("/local/navegador/status", headers={"X-Emily-Local": segredo}, environ_base=base)
    assert ok.status_code == 200 and ok.get_json()["conectado"] is True
    r = cliente.post("/local/navegador/executar", headers={"X-Emily-Local": segredo}, environ_base=base,
                     json={"acao": "cdp_tecla", "parametros": {"tecla": "Enter", "request_id": "x"}, "timeout": 7})
    assert r.get_json() == {"tipo": "ok", "acao": "cdp_tecla"}
    assert ponte.chamadas == [("cdp_tecla", 7.0, {"tecla": "Enter"})]
    gateway._browser_bridge = None


# ─── Segurança de site ───────────────────────────────────────────────────────

_CERT_OK = lambda h: {"valido": True, "emissor": "Let's Encrypt", "expira_em_dias": 60}
_VELHO = lambda d: {"encontrado": True, "idade_dias": 4000}


def test_site_normal_confiavel():
    r = np_.avaliar_site("https://github.com/x", {"formularios": [], "frases_isca": []},
                         certificado=_CERT_OK, idade=_VELHO)
    assert r["veredito"] == "confiável" and r["alertas"] == []
    assert any("anos" in p for p in r["positivos"])


def test_golpe_de_banco_suspeito():
    pagina = {"formularios": [{"senha": True, "outro_dominio": True, "inseguro": False}],
              "campos_senha": 1, "frases_isca": ["verifique sua conta"], "iframes_ocultos": 3}
    r = np_.avaliar_site("https://nubank-seguranca-conta-verificar.com/login", pagina,
                         certificado=_CERT_OK, idade=lambda d: {"encontrado": True, "idade_dias": 4})
    assert r["veredito"] == "suspeito"
    texto = " ".join(r["alertas"])
    assert "nubank" in texto and "4 dias" in texto and "senha" in texto


def test_dominio_oficial_nao_acusa_marca():
    r = np_.avaliar_site("https://www.nubank.com.br", None, certificado=_CERT_OK, idade=_VELHO)
    assert not any("cita" in a for a in r["alertas"])
    assert r["detalhes"]["dominio"] == "nubank.com.br"


def test_http_e_ip_e_certificado_ruim():
    r = np_.avaliar_site("http://192.168.0.10/painel", {"campos_senha": 1}, idade=lambda d: {})
    assert r["veredito"] != "confiável"
    r2 = np_.avaliar_site("https://expirado.example", None,
                          certificado=lambda h: {"valido": False, "erro": "certificate has expired"},
                          idade=_VELHO)
    assert any("certificado inválido" in a for a in r2["alertas"])


# ─── Transcrição ─────────────────────────────────────────────────────────────

def test_transcricao_junta_pedacos_com_tempo():
    falas = [
        {"texto": "oi", "idioma": "portuguese", "segmentos": [{"start": 1.0, "text": "oi"}]},
        {"texto": "tchau", "segmentos": [{"start": 5.0, "text": "tchau"}]},
    ]
    vistos = []

    def whisper(p, idioma):
        vistos.append((p, idioma))
        return falas[len(vistos) - 1]

    r = np_.transcrever_pedacos([Path("a"), Path("b")], "pt", whisper=whisper, segundos=1200)
    assert r["com_tempo"] == "[00:00:01] oi\n[00:20:05] tchau"
    assert r["texto"] == "oi\ntchau" and r["pedacos"] == 2 and vistos[0][1] == "pt"


def test_ffmpeg_divide_audio_real(tmp_path):
    import shutil
    import subprocess
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg ausente")
    origem = tmp_path / "tom.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440:d=7",
                    str(origem)], check=True)
    pedacos = np_.preparar_pedacos(origem, tmp_path, segundos=3)
    assert len(pedacos) == 3 and all(p.stat().st_size > 0 for p in pedacos)


# ─── Formulários em massa ────────────────────────────────────────────────────

def test_planilha_ponto_e_virgula_e_acento(tmp_path):
    p = tmp_path / "dados.csv"
    p.write_bytes("Nome;E-mail\nJoão;j@x.com\n;\nAna;a@x.com\n".encode("cp1252"))
    linhas = np_.ler_planilha(str(p))
    assert linhas == [{"Nome": "João", "E-mail": "j@x.com"}, {"Nome": "Ana", "E-mail": "a@x.com"}]


class _NavFalso:
    def __init__(self, falhar_na=None):
        self.preenchidos, self.enviados, self.falhar_na = [], 0, falhar_na

    def enviar_comando_com_id(self, acao, timeout=10, **kw):
        if acao == "cdp_clicar":
            self.enviados += 1
        return {"tipo": "ok", "url": "https://f.com/obrigado"}

    def preencher_formulario(self, campos):
        self.preenchidos.append(campos)
        ok = len(self.preenchidos) != self.falhar_na
        return {"tipo": "ok", "resultados": [{"seletor": c["seletor"], "ok": ok} for c in campos]}

    def submeter_formulario(self, indice=None):
        self.enviados += 1
        return {"tipo": "ok"}


_RECEITA = {"url": "https://f.com/form", "mapeamento": {"Nome": "#n", "E-mail": {"seletor": "#e", "frame_id": 2}},
            "botao_enviar": "#ok"}
_LINHAS = [{"Nome": f"P{i}", "E-mail": f"p{i}@x"} for i in range(1, 5)]


def test_ensaio_preenche_uma_linha_sem_enviar():
    nav = _NavFalso()
    r = np_.executar_em_massa(_LINHAS, _RECEITA, nav, enviar=False, dormir=lambda s: None)
    assert r["processadas"] == 1 and r["enviadas"] == 0 and nav.enviados == 0
    assert nav.preenchidos[0] == [{"seletor": "#n", "valor": "P1"}, {"seletor": "#e", "valor": "p1@x", "frame_id": 2}]


def test_execucao_para_na_falha_e_permite_retomar():
    nav = _NavFalso(falhar_na=3)
    r = np_.executar_em_massa(_LINHAS, _RECEITA, nav, enviar=True, dormir=lambda s: None)
    assert r["enviadas"] == 2 and "linha 3" in r["parou"]
    nav2 = _NavFalso()
    r2 = np_.executar_em_massa(_LINHAS, _RECEITA, nav2, enviar=True, inicio=2, dormir=lambda s: None)
    assert r2["enviadas"] == 2 and nav2.preenchidos[0][0]["valor"] == "P3"


def test_coluna_ausente_para_antes_de_preencher():
    nav = _NavFalso()
    r = np_.executar_em_massa([{"Nome": "x"}], _RECEITA, nav, enviar=True, dormir=lambda s: None)
    assert "E-mail" in r["parou"] and nav.preenchidos == []


def test_receita_salva_e_carrega(tmp_path, monkeypatch):
    monkeypatch.setattr(np_, "PASTA_RECEITAS", tmp_path)
    np_.salvar_receita("f.com", _RECEITA)
    assert np_.carregar_receita("f.com") == _RECEITA
    assert np_.carregar_receita("outro.com") is None


# ─── Ferramentas ─────────────────────────────────────────────────────────────

def test_ferramentas_registradas_e_envio_em_massa_exige_confirmacao(monkeypatch, tmp_path):
    import ferramentas
    nomes = set(ferramentas.CATALOGO)
    for n in ("elementos_da_pagina", "agir_na_pagina", "rede_da_pagina", "verificar_seguranca_site",
              "baixar_varios_navegador", "transcrever_midia", "formularios_em_massa"):
        assert n in nomes, n
    monkeypatch.setattr(navegador, "esta_conectado", lambda: True)
    monkeypatch.setattr(navegador, "enviar_comando_com_id", lambda *a, **k: {"url": "https://f.com/form"})
    monkeypatch.setattr(np_, "PASTA_RECEITAS", tmp_path)
    np_.salvar_receita("f.com", _RECEITA)
    csv_ = tmp_path / "d.csv"
    csv_.write_text("Nome,E-mail\nA,a@x\n")
    r = ferramentas._formularios_em_massa("executar", planilha=str(csv_))
    assert "confirmar" in str(r).lower() or "confirm" in str(r).lower()


def test_extensao_antiga_vira_aviso_de_recarregar():
    import ferramentas
    r = ferramentas._resposta_extensao({"tipo": "erro", "mensagem": "Ação desconhecida: cdp_tecla"}, "x")
    assert "recarregar" in str(r)



def test_whisper_de_arquivos_usa_v3_completo_e_detecta_idioma(monkeypatch, tmp_path):
    audio = tmp_path / "amostra.ogg"
    audio.write_bytes(b"audio")
    pedidos = []

    def transcrever(**kwargs):
        pedidos.append(kwargs)
        return SimpleNamespace(text="Cê tá ouvindo?", segments=[], language="portuguese")

    monkeypatch.setenv("GROQ_API_KEY", "teste")
    monkeypatch.setattr("groq.Groq", lambda **_: SimpleNamespace(
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=transcrever))))
    assert np_._whisper_groq(audio, "")["idioma"] == "portuguese"
    assert pedidos[0]["model"] == "whisper-large-v3"
    assert "language" not in pedidos[0]
    assert pedidos[0]["response_format"] == "verbose_json"
