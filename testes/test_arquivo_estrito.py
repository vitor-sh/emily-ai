from pathlib import Path

import pytest


@pytest.fixture
def casa(monkeypatch, tmp_path):
    import automacao

    dl = tmp_path / "Downloads"
    img = tmp_path / "Imagens"
    dl.mkdir()
    img.mkdir()
    monkeypatch.setattr(automacao, "HOME", tmp_path)
    monkeypatch.setattr(automacao, "_resolver_pastas_do_hint",
                        lambda h: {"downloads": [dl], "imagens": [img]}.get(h, []))
    return automacao, dl, img


def test_nome_exato_unico(casa):
    auto, dl, _ = casa
    (dl / "seethrough.psd").write_bytes(b"x")
    caminho, msg = auto._resolver_arquivo_estrito("seethrough.psd", "downloads", "mover")
    assert caminho == dl / "seethrough.psd" and msg == ""


def test_parecido_nao_e_escolhido(casa):
    """O caso da pasta Mods: nome vago nunca vira alvo sozinho."""
    auto, dl, _ = casa
    (dl / "Mods").mkdir()
    (dl / "Mods" / "jei.jar").write_bytes(b"x")
    (dl / "see_through_output_psd.psd").write_bytes(b"x")
    caminho, msg = auto._resolver_arquivo_estrito("output.psd", "downloads", "mover")
    assert caminho is None
    assert "see_through_output_psd.psd" in msg and "Mods" not in msg


def test_varios_exatos_pergunta(casa):
    auto, dl, _ = casa
    (dl / "a").mkdir()
    (dl / "b").mkdir()
    (dl / "a" / "foto.png").write_bytes(b"x")
    (dl / "b" / "foto.png").write_bytes(b"x")
    caminho, msg = auto._resolver_arquivo_estrito("foto.png", "downloads", "apagar")
    assert caminho is None and "2 itens" in msg


def test_nada_parecido(casa):
    auto, dl, _ = casa
    (dl / "Mods").mkdir()
    caminho, msg = auto._resolver_arquivo_estrito("relatorio.pdf", "downloads", "copiar")
    assert caminho is None and "Não achei" in msg and "Mods" not in msg


def test_caminho_completo(casa, tmp_path):
    auto, _, _ = casa
    alvo = tmp_path / "qualquer.txt"
    alvo.write_text("x")
    caminho, msg = auto._resolver_arquivo_estrito(str(alvo), "", "mover")
    assert caminho == alvo


def test_mover_nao_mexe_quando_ha_duvida(casa, tmp_path):
    auto, dl, img = casa
    (dl / "Mods").mkdir()
    (dl / "Mods" / "jei.jar").write_bytes(b"x")
    texto = auto._deletar_arquivo("Mod", "downloads")
    assert (dl / "Mods" / "jei.jar").exists()
    assert "Mods" in texto
