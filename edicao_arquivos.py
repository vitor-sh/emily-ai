"""
edicao_arquivos.py — ler e editar arquivos de texto pelo chat.

Por que esse arquivo existe
───────────────────────────
Para mexer num arquivo que já existia, a Emily só tinha o terminal (sed,
heredoc), que erra por um espaço e não diz onde errou, ou o fluxo de
programação, que é pesado para "troca essa linha do meu config".

O Codex resolve isso com o apply_patch (apply-patch/src/): o trecho a trocar
é localizado pelo CONTEXTO, sem número de linha, com rigor decrescente
(seek_sequence.rs): exato → sem espaço no fim → sem espaço nas pontas →
pontuação Unicode normalizada (aspas e travessões tipográficos). A mudança é
calculada e conferida antes de gravar, e o erro diz exatamente o que não foi
achado. Aqui é o mesmo, no formato que funciona com chat completions:
editar_arquivo(caminho, buscar, substituir).

Gravar continua sujeito às permissões (permissoes.py): fora das pastas
liberadas, pergunta antes.
"""

from __future__ import annotations

import difflib
import os
import tempfile
import unicodedata
from pathlib import Path
from typing import List, Optional, Tuple

LIMITE_LEITURA = 2000          # linhas por leitura
LIMITE_ARQUIVO = 5 * 1024 * 1024
_TROCAS_UNICODE = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "―": "-",
    " ": " ", " ": " ", " ": " ", " ": " ", " ": " ",
    "…": "...",
}


class ErroEdicao(ValueError):
    pass


def resolver(caminho: str) -> Path:
    texto = str(caminho or "").strip().strip('"').strip("'")
    if not texto:
        raise ErroEdicao("Informe o caminho do arquivo.")
    p = Path(os.path.expandvars(os.path.expanduser(texto)))
    if not p.is_absolute():
        raise ErroEdicao("Use o caminho completo (começando por / ou ~). Se não souber, "
                         "ache o arquivo antes com procurar_no_pc ou o terminal (rg --files).")
    return p


def _ler_texto(p: Path) -> str:
    if not p.is_file():
        raise ErroEdicao(f"Não existe o arquivo {p}.")
    if p.stat().st_size > LIMITE_ARQUIVO:
        raise ErroEdicao(f"{p.name} tem mais de 5 MB; edite pelo terminal ou em partes.")
    dados = p.read_bytes()
    if b"\0" in dados[:8192]:
        raise ErroEdicao(f"{p.name} parece binário; não dá para editar como texto.")
    try:
        return dados.decode("utf-8")
    except UnicodeDecodeError:
        return dados.decode("latin-1")


def ler(caminho: str, inicio: int = 1, linhas: int = LIMITE_LEITURA) -> str:
    """Trecho numerado do arquivo, para o modelo citar e editar com precisão."""
    p = resolver(caminho)
    texto = _ler_texto(p)
    todas = texto.splitlines()
    inicio = max(1, int(inicio or 1))
    linhas = max(1, min(LIMITE_LEITURA, int(linhas or LIMITE_LEITURA)))
    trecho = todas[inicio - 1: inicio - 1 + linhas]
    largura = len(str(inicio + len(trecho)))
    corpo = "\n".join(f"{n:>{largura}}  {l}" for n, l in enumerate(trecho, inicio))
    fim = inicio + len(trecho) - 1
    cabecalho = f"{p} — linhas {inicio}-{fim} de {len(todas)}"
    if fim < len(todas):
        cabecalho += f" (continue com inicio={fim + 1})"
    return cabecalho + "\n" + (corpo or "(arquivo vazio)")


# ═════════════════════════════════════════════════════════════════
# LOCALIZAÇÃO TOLERANTE (seek_sequence do Codex)
# ═════════════════════════════════════════════════════════════════

def _norm_unicode(s: str) -> str:
    s = unicodedata.normalize("NFC", s)
    return "".join(_TROCAS_UNICODE.get(c, c) for c in s)


_NIVEIS = (
    ("exato", lambda s: s),
    ("sem espaço no fim", lambda s: s.rstrip()),
    ("sem espaço nas pontas", lambda s: s.strip()),
    ("pontuação normalizada", lambda s: _norm_unicode(s).strip()),
)


def _achar(linhas: List[str], alvo: List[str]) -> Tuple[List[int], str]:
    """Posições onde o bloco `alvo` aparece, no primeiro nível de rigor que acha."""
    if not alvo:
        return [], ""
    n = len(alvo)
    for nome, f in _NIVEIS:
        alvo_n = [f(x) for x in alvo]
        achados = [i for i in range(len(linhas) - n + 1)
                   if all(f(linhas[i + k]) == alvo_n[k] for k in range(n))]
        if achados:
            return achados, nome
    return [], ""


def _parecido(linhas: List[str], alvo: List[str]) -> str:
    """O trecho mais parecido, para o erro dizer onde olhar."""
    primeira = next((x.strip() for x in alvo if x.strip()), "")
    if not primeira:
        return ""
    candidatos = difflib.get_close_matches(primeira, [l.strip() for l in linhas], n=1, cutoff=0.6)
    if not candidatos:
        return ""
    i = next(k for k, l in enumerate(linhas) if l.strip() == candidatos[0])
    return f" O mais parecido está na linha {i + 1}: {linhas[i].strip()[:160]!r}."


def calcular(original: str, buscar: str, substituir: str, todas: bool = False) -> Tuple[str, int, str]:
    """(texto novo, quantas trocas, nível usado). Não grava nada."""
    if buscar == "":
        raise ErroEdicao("'buscar' veio vazio. Para criar um arquivo novo use criar_arquivo_txt; "
                         "para acrescentar no fim, busque a última linha.")
    final_nl = original.endswith("\n")
    linhas = original.splitlines()
    alvo = buscar.splitlines() or [buscar]
    # Trecho no meio de uma linha (sem quebra): troca direta, se for exato.
    if len(alvo) == 1 and buscar in original and not any(l == buscar for l in linhas):
        vezes = original.count(buscar)
        if vezes > 1 and not todas:
            raise ErroEdicao(f"O trecho aparece {vezes} vezes. Inclua mais contexto em 'buscar' "
                             "para ficar único, ou use todas=true.")
        return original.replace(buscar, substituir, -1 if todas else 1), (vezes if todas else 1), "exato"
    posicoes, nivel = _achar(linhas, alvo)
    if not posicoes:
        raise ErroEdicao("Não achei o trecho de 'buscar' no arquivo (comparei também sem espaços "
                         "nas pontas e com aspas/travessões normalizados)." + _parecido(linhas, alvo)
                         + " Leia o arquivo com ler_arquivo e copie o trecho exato.")
    if len(posicoes) > 1 and not todas:
        linhas_txt = ", ".join(str(p + 1) for p in posicoes[:6])
        raise ErroEdicao(f"O trecho aparece {len(posicoes)} vezes (linhas {linhas_txt}). Inclua "
                         "mais contexto em 'buscar' para ficar único, ou use todas=true.")
    novas = substituir.splitlines() if substituir else []
    # Aplicar de trás pra frente mantém as posições válidas.
    usadas, ultimo = [], None
    for pos in sorted(posicoes, reverse=True):
        if ultimo is not None and pos + len(alvo) > ultimo:
            continue  # sobreposição
        # Mantém a indentação do arquivo quando o modelo errou só nela.
        if nivel != "exato" and novas:
            recuo_real = linhas[pos][: len(linhas[pos]) - len(linhas[pos].lstrip())]
            recuo_alvo = alvo[0][: len(alvo[0]) - len(alvo[0].lstrip())]
            if recuo_real != recuo_alvo:
                novas_ajustadas = [(recuo_real + l[len(recuo_alvo):]) if l.startswith(recuo_alvo) else l
                                   for l in novas]
            else:
                novas_ajustadas = novas
        else:
            novas_ajustadas = novas
        linhas[pos: pos + len(alvo)] = novas_ajustadas
        usadas.append(pos)
        ultimo = pos
    texto = "\n".join(linhas) + ("\n" if final_nl or not linhas else "")
    return texto, len(usadas), nivel


def diff_curto(antes: str, depois: str, nome: str, limite: int = 60) -> str:
    linhas = list(difflib.unified_diff(antes.splitlines(), depois.splitlines(),
                                       fromfile=nome, tofile=nome, lineterm="", n=2))
    if len(linhas) > limite:
        linhas = linhas[:limite] + [f"… (+{len(linhas) - limite} linhas de diff)"]
    return "\n".join(linhas)


def editar(caminho: str, buscar: str, substituir: str, todas: bool = False, *,
           antes_de_gravar=None) -> str:
    """Calcula, confere e grava. Devolve o resumo com o diff; erros sobem como ErroEdicao."""
    p = resolver(caminho)
    antes = _ler_texto(p)
    depois, trocas, nivel = calcular(antes, buscar, substituir, bool(todas))
    if "\r\n" in antes:
        depois = depois.replace("\r\n", "\n").replace("\n", "\r\n")
    if depois == antes:
        return f"Nada mudou em {p}: o trecho novo é igual ao antigo."
    if antes_de_gravar is not None:
        antes_de_gravar(p.resolve())
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=p.parent, prefix=".emily-",
                                         suffix=".tmp", encoding="utf-8", newline="",
                                         delete=False) as fp:
            tmp = Path(fp.name)
            fp.write(depois)
        try:
            os.chmod(tmp, p.stat().st_mode & 0o7777)
        except OSError:
            pass
        os.replace(tmp, p)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    try:
        import desfazer
        desfazer._registrar_undo({"tipo": "editar", "caminho": str(p), "conteudo": antes})
    except Exception:  # noqa: BLE001 - desfazer é extra; o ponto de restauração é a garantia
        pass
    aviso = "" if nivel == "exato" else f" (achei o trecho comparando {nivel})"
    return (f"Editei {p}: {trocas} troca(s){aviso}. Não precisa reler o arquivo para conferir.\n"
            + diff_curto(antes, depois, p.name))
