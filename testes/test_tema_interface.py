"""Tema visual da interface do PC: preferência local, validada e fora da sincronização."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import interface_web  # noqa: E402
import preferencias  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "web"


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(preferencias, "ARQUIVO", tmp_path / "preferencias.json")
    return interface_web.Api.__new__(interface_web.Api)


def test_padrao_e_o_tema_inicial(api):
    assert api.tema_estado() == "padrao"


def test_troca_persiste_e_volta(api):
    assert api.tema_definir("ronova") is True and api.tema_estado() == "ronova"
    assert api.tema_definir("padrao") is True and api.tema_estado() == "padrao"


def test_tema_desconhecido_e_recusado_e_valor_ruim_no_arquivo_cai_no_padrao(api):
    assert api.tema_definir("neon") is False and api.tema_estado() == "padrao"
    preferencias.definir(tema="qualquer-coisa")
    assert api.tema_estado() == "padrao"


def test_tema_nao_sincroniza_com_outros_dispositivos():
    assert "tema" not in preferencias.SINCRONIZAVEIS


def test_musica_do_tema_comeca_no_padrao(api):
    assert api.tema_musica_estado() == {"volume": 0.35, "mudo": False}


def test_musica_do_tema_persiste_volume_e_mudo_entre_aberturas(api):
    assert api.tema_musica_definir(0.72, True) is True
    # Simula fechar e abrir: descarta o cache em memória e relê do arquivo.
    preferencias._cache = None
    nova = interface_web.Api.__new__(interface_web.Api)
    assert nova.tema_musica_estado() == {"volume": 0.72, "mudo": True}
    assert nova.tema_musica_definir(0.1, False) is True
    preferencias._cache = None
    assert nova.tema_musica_estado() == {"volume": 0.1, "mudo": False}


def test_musica_do_tema_recusa_valores_invalidos(api):
    assert api.tema_musica_definir(1.5, False) is False
    assert api.tema_musica_definir(-0.1, False) is False
    assert api.tema_musica_definir("0.5", False) is False
    assert api.tema_musica_definir(True, False) is False
    assert api.tema_musica_definir(0.5, "sim") is False
    assert api.tema_musica_estado() == {"volume": 0.35, "mudo": False}
    preferencias.definir(tema_musica_volume=9, tema_musica_mudo="x")
    assert api.tema_musica_estado() == {"volume": 0.35, "mudo": False}


def test_musica_do_tema_nao_sincroniza():
    assert "tema_musica_volume" not in preferencias.SINCRONIZAVEIS
    assert "tema_musica_mudo" not in preferencias.SINCRONIZAVEIS


def test_js_do_tema_usa_a_preferencia_do_pc_e_nao_so_o_localstorage():
    js = (WEB / "tema-ronova.js").read_text(encoding="utf-8")
    assert "tema_musica_estado" in js and "tema_musica_definir" in js
    assert js.index("await carregarMusicaSalva()") < js.index("new Audio(url)")


def test_arquivos_do_tema_estao_ligados_no_html():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    for arquivo in ("tema-ronova.css", "tema-ronova-olhos.css", "tema-ronova.js"):
        assert arquivo in html and (WEB / arquivo).is_file()
    assert html.index("emily_tema") < html.index("estilo.css")      # tema aplicado antes da 1ª pintura


def test_tema_padrao_continua_com_as_cores_de_sempre():
    """Cada cor trocável chega ao tema por var(--t-x, <cor original>): sem o tema, vale a original."""
    import re
    css = (WEB / "estilo.css").read_text(encoding="utf-8")
    assert "--acento:    #c96442;" in css
    usos = re.findall(r"var\(--t-([0-9a-f]+), #([0-9a-fA-F]+)\)", css)
    assert usos and all(a.lower() == b.lower() for a, b in usos)
    tema = (WEB / "tema-ronova.css").read_text(encoding="utf-8")
    assert tema.count('html[data-tema="ronova"]') >= 10
    assert all(not linha.lstrip().startswith("--t-") or linha.startswith("  --t-") for linha in tema.splitlines())


def test_musica_do_tema_e_a_faixa_certa_e_o_controle_existe():
    js = (WEB / "tema-ronova.js").read_text(encoding="utf-8")
    assert "Q-88qnPNWPI" in js and "O Mors" in js           # a faixa da playlist "Genshin OSTs"
    assert "a.loop = true" in js and "music_offline_baixar" in js
    assert "emily_tema_vol" in js and "emily_tema_mudo" in js
    css = (WEB / "tema-ronova-olhos.css").read_text(encoding="utf-8")
    assert ".tema-som" in css and "top: 12px" in css and "right: 16px" in css


def test_fenda_nao_ocupa_espaco_na_tela_inicial():
    """A tela inicial precisa ter a altura do tema padrão (sem rolagem): a fenda fica por cima do avatar."""
    css = (WEB / "tema-ronova-olhos.css").read_text(encoding="utf-8")
    assert "visibility: hidden" in css and "position: absolute; left: 50%; top: 48px" in css


def test_faixa_da_ronova_esta_baixada_e_registrada():
    import music_offline
    arquivo = music_offline.arquivo("Q-88qnPNWPI")
    if arquivo is None:
        pytest.skip("Falta a faixa O Mors (Q-88qnPNWPI) no Emily Music offline. "
                    "Como resolver: baixe a música do tema Ronova pela biblioteca offline do Emily Music.")
    assert music_offline._dados()["Q-88qnPNWPI"]["tamanho"] == arquivo.stat().st_size
