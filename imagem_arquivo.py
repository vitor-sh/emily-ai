"""Leitura de arquivos de imagem para a visão da Emily, sem passar pela tela.

Abre PNG/JPG/WebP/... e também .ora/.kra (imagem mesclada guardada no zip) e
.psd (via psd-tools, se instalado). Permite recorte em pixels do arquivo,
ampliação sem borrar, transparência visível como xadrez e grade com rótulos em
coordenadas reais do arquivo.
"""
from __future__ import annotations

import base64
import io
import zipfile
from pathlib import Path

EXTENSOES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff",
             ".ora", ".psd", ".kra"}
LADO_MAX = 1600
AMPLIACAO_MAX = 8.0


class ErroImagem(ValueError):
    """Motivo real e legível de não conseguir preparar a imagem."""


def abrir(caminho: Path):
    from PIL import Image

    ext = caminho.suffix.lower()
    if ext in {".ora", ".kra"}:
        try:
            with zipfile.ZipFile(caminho) as z:
                nomes = set(z.namelist())
                for nome in ("mergedimage.png", "preview.png", "Thumbnails/thumbnail.png"):
                    if nome in nomes:
                        return Image.open(io.BytesIO(z.read(nome))).convert("RGBA")
        except zipfile.BadZipFile as e:
            raise ErroImagem(f"{caminho.name} está corrompido ou não é {ext}") from e
        raise ErroImagem(f"{caminho.name} não tem imagem mesclada dentro")
    if ext == ".psd":
        try:
            from psd_tools import PSDImage
        except ImportError as e:
            raise ErroImagem("psd-tools não está instalado, então não abro PSD") from e
        return PSDImage.open(caminho).composite().convert("RGBA")
    return Image.open(caminho).convert("RGBA")


def _fundo_xadrez(img):
    from PIL import Image

    lado = 16
    fundo = Image.new("RGBA", img.size, (200, 200, 200, 255))
    claro = Image.new("RGBA", (lado, lado), (240, 240, 240, 255))
    for y in range(0, img.size[1], lado):
        for x in range(((y // lado) % 2) * lado, img.size[0], lado * 2):
            fundo.paste(claro, (x, y))
    return Image.alpha_composite(fundo, img).convert("RGB")


def passo_grade(lado_original: float) -> int:
    """Passo 'redondo' em pixels do arquivo, ~10 linhas no lado maior."""
    bruto = max(1.0, lado_original / 10.0)
    for p in (5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000):
        if p >= bruto:
            return p
    return 5000


def _desenhar_grade(img, ox: int, oy: int, escala: float):
    from PIL import ImageDraw

    d = ImageDraw.Draw(img)
    w, h = img.size
    passo = passo_grade(max(w, h) / escala)
    x = (ox // passo + 1) * passo
    while (x - ox) * escala < w:
        px = int((x - ox) * escala)
        d.line([(px, 0), (px, h)], fill=(255, 0, 255), width=1)
        d.text((px + 2, 2), str(x), fill=(255, 0, 255))
        x += passo
    y = (oy // passo + 1) * passo
    while (y - oy) * escala < h:
        py = int((y - oy) * escala)
        d.line([(0, py), (w, py)], fill=(255, 0, 255), width=1)
        d.text((2, py + 2), str(y), fill=(255, 0, 255))
        y += passo
    return img


def interpretar_recorte(recorte: str, larg: int, alt: int) -> tuple[int, int, int, int]:
    try:
        x0, y0, x1, y1 = [int(float(v)) for v in recorte.replace(";", ",").split(",")]
    except ValueError as e:
        raise ErroImagem("recorte deve ser 'x0,y0,x1,y1' em pixels do arquivo") from e
    x0, x1 = sorted((min(max(0, x0), larg), min(max(0, x1), larg)))
    y0, y1 = sorted((min(max(0, y0), alt), min(max(0, y1), alt)))
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise ErroImagem(f"recorte fora da imagem (ela tem {larg}x{alt})")
    return x0, y0, x1, y1


def preparar(caminho_txt: str, recorte: str = "", grade: bool = False):
    """Devolve (imagem PIL RGB pronta, descrição). Levanta ErroImagem."""
    from PIL import Image

    caminho = Path(str(caminho_txt or "").strip()).expanduser()
    if not str(caminho_txt or "").strip():
        raise ErroImagem("faltou o caminho do arquivo")
    if not caminho.is_file():
        raise ErroImagem(f"arquivo não encontrado: {caminho}")
    if caminho.suffix.lower() not in EXTENSOES:
        raise ErroImagem(f"a extensão {caminho.suffix or '(nenhuma)'} não é imagem suportada")
    try:
        img = abrir(caminho)
    except ErroImagem:
        raise
    except Exception as e:
        raise ErroImagem(f"não consegui decodificar {caminho.name} ({type(e).__name__})") from e

    larg, alt = img.size
    ox, oy, recortou = 0, 0, False
    if recorte and recorte.strip():
        x0, y0, x1, y1 = interpretar_recorte(recorte, larg, alt)
        img = img.crop((x0, y0, x1, y1))
        ox, oy, recortou = x0, y0, True
    w, h = img.size
    escala = min(LADO_MAX / max(w, h), AMPLIACAO_MAX)
    if abs(escala - 1.0) > 0.01:
        filtro = Image.NEAREST if escala > 1 else Image.LANCZOS
        img = img.resize((max(1, round(w * escala)), max(1, round(h * escala))), filtro)
    rgb = _fundo_xadrez(img)
    if grade:
        rgb = _desenhar_grade(rgb, ox, oy, escala)

    partes = [f"{caminho.name}, {larg}x{alt} px."]
    if recortou:
        partes.append(f"Recorte x {ox}-{ox + w}, y {oy}-{oy + h}.")
    if escala > 1.01:
        partes.append(f"Ampliado {escala:.1f}x sem suavizar.")
    elif escala < 0.99:
        partes.append(f"Reduzido para {escala:.2f}x.")
    partes.append("Transparência aparece como xadrez cinza.")
    if grade:
        partes.append("A grade magenta tem rótulos em pixels do arquivo original.")
    return rgb, " ".join(partes)


def para_base64(img) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()
