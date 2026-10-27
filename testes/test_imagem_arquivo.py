import io
import zipfile

import pytest
from PIL import Image


def _png(caminho, tamanho=(100, 60), cor=(255, 0, 0, 255)):
    Image.new("RGBA", tamanho, cor).save(caminho)
    return caminho


def test_png_simples_e_descricao(tmp_path):
    import imagem_arquivo

    img, desc = imagem_arquivo.preparar(str(_png(tmp_path / "a.png")))
    assert img.mode == "RGB"
    assert "100x60" in desc and "Ampliado" in desc


def test_recorte_em_pixels_do_arquivo(tmp_path):
    import imagem_arquivo

    base = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    base.paste((0, 255, 0, 255), (50, 50, 60, 60))
    base.save(tmp_path / "b.png")
    img, desc = imagem_arquivo.preparar(str(tmp_path / "b.png"), "50,50,60,60")
    assert "x 50-60, y 50-60" in desc
    # ampliado 8x sem suavizar: tudo verde puro
    assert img.size == (80, 80)
    assert img.getpixel((40, 40)) == (0, 255, 0)


def test_transparencia_vira_xadrez(tmp_path):
    import imagem_arquivo

    Image.new("RGBA", (64, 64), (0, 0, 0, 0)).save(tmp_path / "t.png")
    img, _ = imagem_arquivo.preparar(str(tmp_path / "t.png"))
    cores = {img.getpixel((x, 5)) for x in range(0, img.size[0], 7)}
    assert {(200, 200, 200), (240, 240, 240)} <= cores


def test_ora_usa_imagem_mesclada(tmp_path):
    import imagem_arquivo

    buf = io.BytesIO()
    Image.new("RGBA", (30, 20), (0, 0, 255, 255)).save(buf, format="PNG")
    with zipfile.ZipFile(tmp_path / "c.ora", "w") as z:
        z.writestr("mimetype", "image/openraster")
        z.writestr("mergedimage.png", buf.getvalue())
    _, desc = imagem_arquivo.preparar(str(tmp_path / "c.ora"))
    assert "30x20" in desc


@pytest.mark.parametrize("caminho,trecho", [
    ("", "faltou"),
    ("/nao/existe.png", "não encontrado"),
])
def test_erros_com_motivo(caminho, trecho):
    import imagem_arquivo

    with pytest.raises(imagem_arquivo.ErroImagem, match=trecho):
        imagem_arquivo.preparar(caminho)


def test_extensao_e_recorte_invalidos(tmp_path):
    import imagem_arquivo

    (tmp_path / "x.txt").write_text("oi")
    with pytest.raises(imagem_arquivo.ErroImagem, match="extensão"):
        imagem_arquivo.preparar(str(tmp_path / "x.txt"))
    _png(tmp_path / "d.png")
    with pytest.raises(imagem_arquivo.ErroImagem, match="fora da imagem"):
        imagem_arquivo.preparar(str(tmp_path / "d.png"), "500,500,600,600")


def test_grade_rotulada(tmp_path):
    import imagem_arquivo

    assert imagem_arquivo.passo_grade(768) == 100
    assert imagem_arquivo.passo_grade(40) == 5
    img, desc = imagem_arquivo.preparar(str(_png(tmp_path / "g.png", (300, 300))), grade=True)
    assert "grade magenta" in desc
    assert (255, 0, 255) in {img.getpixel((x, 300)) for x in range(img.size[0])}


def test_ferramenta_manda_imagens_e_nao_usa_tela(monkeypatch, tmp_path):
    import ferramentas
    import modelo
    import visao

    _png(tmp_path / "1.png")
    _png(tmp_path / "2.png", cor=(0, 0, 255, 255))
    recebido = {}

    def falso(imagens, pergunta, contexto=""):
        recebido.update(n=len(imagens), pergunta=pergunta, contexto=contexto)
        return "duas imagens vermelha e azul"

    monkeypatch.setattr(modelo, "analisar_imagem_arquivo", falso)
    monkeypatch.setattr(visao, "capturar_tela", lambda: pytest.fail("não pode usar a tela"))
    r = ferramentas._ver_imagem_arquivo(str(tmp_path / "1.png"), "compare",
                                        comparar_com=str(tmp_path / "2.png"))
    assert r.ok and not r.mudou
    assert recebido["n"] == 2 and "Imagem 2" in recebido["contexto"]
    assert "vermelha" in r.texto


def test_ver_tela_volta_como_dado_e_nao_vira_fala(monkeypatch):
    import ferramentas
    import modelo
    import visao

    monkeypatch.setattr(visao, "capturar_tela", lambda: "b64")
    monkeypatch.setattr(modelo, "analisar_imagem_arquivo",
                        lambda imgs, p, c="": "Krita aberto com camadas")
    monkeypatch.setattr(modelo, "_registrar_resposta_tela",
                        lambda r: pytest.fail("não pode entrar no histórico como fala"))
    r = ferramentas._ver_tela("o que tem aí")
    assert r.ok and not r.mudou and "Krita" in r.texto and "dado pra você" in r.texto


def test_ver_tela_sem_captura_e_recusa(monkeypatch):
    import ferramentas
    import visao

    monkeypatch.setattr(visao, "capturar_tela", lambda: None)
    assert not ferramentas._ver_tela().ok


def test_ferramenta_recusa_com_motivo(tmp_path):
    import ferramentas

    r = ferramentas._ver_imagem_arquivo(str(tmp_path / "sumiu.png"))
    assert not r.ok and "não encontrado" in r.texto
