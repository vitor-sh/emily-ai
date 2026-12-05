"""
patch_arquivos.py — mudar vários arquivos de uma vez, tudo ou nada.

Por que esse arquivo existe
───────────────────────────
Uma refatoração toca vários arquivos. Com editar_arquivo, cada troca era
gravada sozinha: se a quinta falhasse, as quatro primeiras já estavam no
disco e o projeto ficava pela metade.

Este módulo é o apply_patch do Codex (apply-patch/src/, gramática em
core/assets/tools/apply_patch.lark), no mesmo formato que o modelo já conhece:

    *** Begin Patch
    *** Add File: caminho/novo.py
    +linha
    *** Update File: caminho/existente.py
    *** Move to: caminho/renomeado.py        (opcional)
    @@ def funcao():                          (contexto opcional)
     linha que fica
    -linha que sai
    +linha que entra
    *** Delete File: caminho/velho.py
    *** End Patch

Como no Codex:
  - os trechos são achados pelo CONTEXTO, sem número de linha, com rigor
    decrescente (seek_sequence: exato → sem espaço no fim → sem espaço nas
    pontas → pontuação normalizada);
  - tudo é calculado em memória primeiro; se UM trecho não for achado, nada
    é gravado e o erro diz qual arquivo e qual trecho;
  - a gravação é atômica por arquivo, e se uma falhar no meio as anteriores
    são desfeitas.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import edicao_arquivos as ed


class ErroPatch(ValueError):
    pass


@dataclass
class Bloco:
    contexto: List[str] = field(default_factory=list)   # linhas do "@@ ..." (âncoras)
    antes: List[str] = field(default_factory=list)       # o que existe hoje (" " e "-")
    depois: List[str] = field(default_factory=list)      # como deve ficar (" " e "+")
    fim_do_arquivo: bool = False


@dataclass
class Operacao:
    tipo: str                    # add | delete | update
    caminho: str
    destino: str = ""            # Move to
    linhas_novas: List[str] = field(default_factory=list)
    blocos: List[Bloco] = field(default_factory=list)


# ═════════════════════════════════════════════════════════════════
# PARSER
# ═════════════════════════════════════════════════════════════════

def interpretar(patch: str) -> List[Operacao]:
    linhas = (patch or "").replace("\r\n", "\n").split("\n")
    # Tolera texto em volta (o modelo às vezes põe ``` ou uma frase antes).
    try:
        inicio = next(i for i, l in enumerate(linhas) if l.strip() == "*** Begin Patch")
    except StopIteration:
        raise ErroPatch("O patch precisa começar com '*** Begin Patch'.")
    fim = next((i for i in range(len(linhas) - 1, inicio, -1) if linhas[i].strip() == "*** End Patch"), None)
    if fim is None:
        raise ErroPatch("O patch precisa terminar com '*** End Patch'.")
    corpo = linhas[inicio + 1:fim]
    ops: List[Operacao] = []
    i = 0
    while i < len(corpo):
        l = corpo[i]
        if not l.strip():
            i += 1
            continue
        if l.startswith("*** Add File: "):
            op = Operacao("add", l[len("*** Add File: "):].strip())
            i += 1
            while i < len(corpo) and not corpo[i].startswith("*** "):
                if not corpo[i].startswith("+"):
                    raise ErroPatch(f"Em '*** Add File: {op.caminho}', toda linha começa com '+' "
                                    f"(linha: {corpo[i][:80]!r}).")
                op.linhas_novas.append(corpo[i][1:])
                i += 1
            ops.append(op)
        elif l.startswith("*** Delete File: "):
            ops.append(Operacao("delete", l[len("*** Delete File: "):].strip()))
            i += 1
        elif l.startswith("*** Update File: "):
            op = Operacao("update", l[len("*** Update File: "):].strip())
            i += 1
            if i < len(corpo) and corpo[i].startswith("*** Move to: "):
                op.destino = corpo[i][len("*** Move to: "):].strip()
                i += 1
            bloco: Optional[Bloco] = None
            while i < len(corpo) and not (corpo[i].startswith("*** ") and not corpo[i].startswith("*** End of File")):
                l = corpo[i]
                if l.startswith("@@"):
                    if bloco and (bloco.antes or bloco.depois):
                        op.blocos.append(bloco)
                        bloco = None
                    bloco = bloco or Bloco()
                    ancora = l[2:].strip()
                    if ancora:
                        bloco.contexto.append(ancora)
                elif l.startswith("*** End of File"):
                    (bloco or Bloco()).fim_do_arquivo = True
                    if bloco:
                        bloco.fim_do_arquivo = True
                else:
                    bloco = bloco or Bloco()
                    marca, texto = (l[:1], l[1:]) if l else (" ", "")
                    if marca == " ":
                        bloco.antes.append(texto)
                        bloco.depois.append(texto)
                    elif marca == "-":
                        bloco.antes.append(texto)
                    elif marca == "+":
                        bloco.depois.append(texto)
                    else:
                        raise ErroPatch(f"Em '{op.caminho}', linha sem marca (' ', '-' ou '+'): {l[:80]!r}. "
                                        "Toda linha de um trecho começa com espaço, - ou +.")
                i += 1
            if bloco and (bloco.antes or bloco.depois):
                op.blocos.append(bloco)
            if not op.blocos and not op.destino:
                raise ErroPatch(f"'*** Update File: {op.caminho}' não tem nenhuma mudança.")
            ops.append(op)
        else:
            raise ErroPatch(f"Linha inesperada no patch: {l[:100]!r}. Use '*** Add File:', "
                            "'*** Update File:' ou '*** Delete File:'.")
    if not ops:
        raise ErroPatch("O patch está vazio.")
    return ops


# ═════════════════════════════════════════════════════════════════
# CÁLCULO (em memória)
# ═════════════════════════════════════════════════════════════════

def _caminho(base: Optional[Path], nome: str) -> Path:
    p = Path(os.path.expanduser(nome))
    if not p.is_absolute():
        if base is None:
            raise ErroPatch(f"'{nome}' é relativo: informe 'pasta' (a raiz do projeto) ou use caminho completo.")
        p = base / p
    return p.resolve()


def _aplicar_blocos(texto: str, blocos: List[Bloco], nome: str) -> str:
    final_nl = texto.endswith("\n")
    linhas = texto.split("\n")
    if final_nl:
        linhas = linhas[:-1]
    cursor = 0
    for n, bloco in enumerate(blocos, 1):
        # Âncoras "@@ def foo():" levam o cursor até a linha delas, em ordem.
        for ancora in bloco.contexto:
            achou, _ = ed._achar(linhas[cursor:], [ancora])
            if not achou:
                raise ErroPatch(f"{nome}, trecho {n}: não achei a linha de contexto '@@ {ancora}'."
                                + ed._parecido(linhas, [ancora]))
            cursor += achou[0] + 1
        if not bloco.antes:
            # Só inserção: no ponto da âncora, ou no fim do arquivo.
            pos = len(linhas) if (bloco.fim_do_arquivo or not bloco.contexto) else cursor
            linhas[pos:pos] = bloco.depois
            cursor = pos + len(bloco.depois)
            continue
        achou, nivel = ed._achar(linhas[cursor:], bloco.antes)
        if bloco.fim_do_arquivo and achou:
            achou = [a for a in achou if cursor + a + len(bloco.antes) == len(linhas)] or achou
        if not achou:
            raise ErroPatch(f"{nome}, trecho {n}: não achei estas linhas no arquivo (comparei também sem "
                            "espaços nas pontas e com aspas normalizadas):\n"
                            + "\n".join("  " + l for l in bloco.antes[:8])
                            + ed._parecido(linhas, bloco.antes)
                            + " Leia o arquivo e copie o trecho exato, ou adicione um '@@ linha' de contexto.")
        pos = cursor + achou[0]
        novas = bloco.depois
        if nivel != "exato" and novas:
            # Mantém a indentação real do arquivo quando o modelo errou só nela.
            real = linhas[pos][: len(linhas[pos]) - len(linhas[pos].lstrip())]
            alvo = bloco.antes[0][: len(bloco.antes[0]) - len(bloco.antes[0].lstrip())]
            if real != alvo:
                novas = [(real + l[len(alvo):]) if l.startswith(alvo) else l for l in novas]
        linhas[pos:pos + len(bloco.antes)] = novas
        cursor = pos + len(novas)
    return "\n".join(linhas) + ("\n" if final_nl or not linhas else "")


def calcular(patch: str, base: Optional[Path] = None) -> Tuple[Dict[Path, Optional[str]], Dict[Path, str], List[str]]:
    """({caminho: texto_novo ou None p/ apagar}, {caminho: texto_antigo}, resumo). Não grava nada."""
    novos: Dict[Path, Optional[str]] = {}
    antigos: Dict[Path, str] = {}
    resumo: List[str] = []

    def atual(p: Path) -> Optional[str]:
        if p in novos:
            return novos[p]
        if p.is_file():
            texto = ed._ler_texto(p)
            antigos.setdefault(p, texto)
            return texto
        return None

    for op in interpretar(patch):
        p = _caminho(base, op.caminho)
        if op.tipo == "add":
            if atual(p) is not None:
                raise ErroPatch(f"'{op.caminho}' já existe. Use '*** Update File:' para mudar um arquivo existente.")
            novos[p] = "\n".join(op.linhas_novas) + "\n"
            resumo.append(f"criar {op.caminho}")
        elif op.tipo == "delete":
            if atual(p) is None:
                raise ErroPatch(f"'{op.caminho}' não existe para apagar.")
            novos[p] = None
            resumo.append(f"apagar {op.caminho}")
        else:
            texto = atual(p)
            if texto is None:
                raise ErroPatch(f"'{op.caminho}' não existe. Use '*** Add File:' para criar.")
            texto_novo = _aplicar_blocos(texto, op.blocos, op.caminho) if op.blocos else texto
            if "\r\n" in texto:
                texto_novo = texto_novo.replace("\r\n", "\n").replace("\n", "\r\n")
            if op.destino:
                d = _caminho(base, op.destino)
                if atual(d) is not None:
                    raise ErroPatch(f"'{op.destino}' já existe; não sobrescrevo num 'Move to'.")
                novos[p] = None
                novos[d] = texto_novo
                resumo.append(f"mover {op.caminho} → {op.destino}" + (f" ({len(op.blocos)} trecho(s))" if op.blocos else ""))
            else:
                novos[p] = texto_novo
                resumo.append(f"mudar {op.caminho} ({len(op.blocos)} trecho(s))")
    return novos, antigos, resumo


# ═════════════════════════════════════════════════════════════════
# GRAVAÇÃO (tudo ou nada)
# ═════════════════════════════════════════════════════════════════

def gravar(novos: Dict[Path, Optional[str]], antigos: Dict[Path, str]) -> None:
    feitos: List[Path] = []
    try:
        for p, texto in novos.items():
            if texto is None:
                if p.is_file():
                    p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_name(f".{p.name}.emily-tmp")
                tmp.write_text(texto, encoding="utf-8", newline="")
                if p.exists():
                    try:
                        os.chmod(tmp, p.stat().st_mode & 0o7777)
                    except OSError:
                        pass
                os.replace(tmp, p)
            feitos.append(p)
    except OSError as e:
        # Desfaz o que já foi gravado: o patch é tudo ou nada.
        for p in feitos:
            try:
                if p in antigos:
                    p.write_text(antigos[p], encoding="utf-8", newline="")
                elif p.exists():
                    p.unlink()
            except OSError:
                pass
        raise ErroPatch(f"Falhou gravando {p}: {e}. Nada foi alterado.")


def aplicar(patch: str, pasta: str = "", verificar=None) -> str:
    """
    Calcula, confere e grava. `verificar(lista_de_caminhos)` roda antes de
    gravar (permissões, ponto de restauração) e pode levantar para impedir.
    """
    base = Path(os.path.expanduser(pasta)).resolve() if pasta else None
    if base is not None and not base.is_dir():
        raise ErroPatch(f"A pasta '{pasta}' não existe.")
    novos, antigos, resumo = calcular(patch, base)
    novos = {p: texto for p, texto in novos.items() if texto != antigos.get(p)}
    if not novos:
        return "O patch não alterou o conteúdo dos arquivos."
    antigos = {p: texto for p, texto in antigos.items() if p in novos}
    if callable(verificar):
        verificar(list(novos))
    gravar(novos, antigos)
    try:
        import desfazer
        for p, texto in antigos.items():
            desfazer._registrar_undo({"tipo": "editar", "caminho": str(p), "conteudo": texto})
    except Exception:  # noqa: BLE001 - desfazer é extra; o ponto de restauração é a garantia
        pass
    diffs = []
    for p, texto in novos.items():
        antes = antigos.get(p, "")
        diffs.append(ed.diff_curto(antes, texto or "", p.name, limite=40))
    import saida_ferramentas
    return saida_ferramentas.truncar_meio(
        f"Patch aplicado em {len(novos)} arquivo(s): " + "; ".join(resumo)
        + ". Não precisa reler para conferir.\n" + "\n".join(diffs), 6000)
