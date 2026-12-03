"""
trabalho_codigo.py — o que a Emily precisa para programar como o Codex.

Por que esse arquivo existe
───────────────────────────
Ferramentas boas não bastam para uma refatoração grande dar certo. O Codex
acerta porque o laço dele cobra três coisas que a Emily não cobrava:

  1. PLANO VISÍVEL     update_plan: passos com estado (pendente, em andamento,
                       concluído). Tarefa longa não se perde no meio, e o
                       Vitor vê onde ela está.
  2. VERIFICAÇÃO       depois de editar código, só termina depois de RODAR
                       algo que testa a mudança (teste, build, o próprio
                       programa). "Li de novo e parece certo" não conta.
  3. REVISÃO DO DIFF   antes de concluir, o modelo lê o diff do que mudou
                       desde o ponto de restauração.

Este módulo guarda o estado por turno (plano, arquivos de código editados,
comandos de verificação que passaram) e diz ao laço se pode terminar.
Também monta o bloco de instruções de programação, que só entra no prompt
quando o turno de fato mexe com código.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

_EXT_CODIGO = {".py", ".js", ".ts", ".tsx", ".jsx", ".kt", ".kts", ".java", ".go", ".rs", ".c",
               ".cc", ".cpp", ".h", ".hpp", ".cs", ".rb", ".php", ".swift", ".sh", ".lua", ".css",
               ".html", ".vue", ".svelte", ".sql", ".gradle"}

# Comando que testa de verdade. Ler arquivo, listar e grep NÃO contam.
_VERIFICA = re.compile(
    r"\b(pytest|unittest|tox|nox|npm (?:run )?(?:test|build|lint)|pnpm (?:test|build)|yarn (?:test|build)"
    r"|node --test|jest|vitest|mocha|cargo (?:test|build|check|clippy)|go (?:test|build|vet)"
    r"|gradlew? \S*(?:test|assemble|build|check|lint)|mvn (?:test|verify|package)|make(?: \w+)?"
    r"|ctest|dotnet (?:test|build)|tsc\b|eslint|ruff|mypy|flake8|pylint|shellcheck"
    r"|python3? -m (?:py_compile|compileall|pytest|unittest)|python3? -c|node -e"
    r"|python3? (?!-m pip)\S+\.py|node \S+\.js|bash \S+\.sh|sh \S+\.sh|\./\S+)",
    re.IGNORECASE)
_SO_LEITURA = re.compile(r"^\s*(cat|head|tail|ls|grep|rg|find|wc|less|more|sed -n|git (?:status|diff|log|show))\b")


@dataclass
class Turno:
    plano: List[dict] = field(default_factory=list)
    codigo_editado: List[str] = field(default_factory=list)
    verificado_depois_da_edicao: bool = False
    falhas_de_verificacao: int = 0
    pontos: Dict[str, str] = field(default_factory=dict)   # raiz -> id do ponto
    diff_revisado: bool = False
    cobrancas: int = 0
    sessao_programacao: str = ""
    sessoes_programacao: List[str] = field(default_factory=list)


_turnos: Dict[str, Turno] = {}
_lock = threading.Lock()


def turno(ident: str) -> Turno:
    with _lock:
        t = _turnos.get(ident)
        if t is None:
            if len(_turnos) > 200:
                _turnos.clear()
            t = _turnos[ident] = Turno()
        return t


def e_codigo(caminho: str) -> bool:
    return Path(str(caminho)).suffix.lower() in _EXT_CODIGO


def registrar_edicao(ident: str, caminhos, ponto: Optional[str] = None, raiz: str = "") -> None:
    t = turno(ident)
    for c in caminhos:
        if e_codigo(str(c)) and str(c) not in t.codigo_editado:
            t.codigo_editado.append(str(c))
        if e_codigo(str(c)):
            t.verificado_depois_da_edicao = False
            t.diff_revisado = False
    if ponto and raiz:
        t.pontos.setdefault(raiz, ponto)


def e_verificacao(comando: str) -> bool:
    comando = comando or ""
    if _SO_LEITURA.match(comando) and not _VERIFICA.search(comando.split("|", 1)[-1]):
        return False
    return bool(_VERIFICA.search(comando))


def registrar_comando(ident: str, comando: str, ok: bool, terminou: bool) -> None:
    """Um comando de verificação que passou, depois da última edição, libera o fim."""
    t = turno(ident)
    if not t.codigo_editado or not terminou or not e_verificacao(comando):
        return
    if ok:
        t.verificado_depois_da_edicao = True
    else:
        t.falhas_de_verificacao += 1


def registrar_revisao(ident: str) -> None:
    turno(ident).diff_revisado = True


def atualizar_plano(ident: str, passos: List[dict], explicacao: str = "") -> str:
    validos = []
    for p in passos or []:
        if not isinstance(p, dict) or not str(p.get("passo") or "").strip():
            continue
        estado = str(p.get("estado") or "pendente")
        if estado not in ("pendente", "em_andamento", "concluido"):
            estado = "pendente"
        validos.append({"passo": str(p["passo"]).strip()[:200], "estado": estado})
    if not validos:
        return "Plano vazio: mande a lista de passos com estado."
    andamento = sum(1 for p in validos if p["estado"] == "em_andamento")
    t = turno(ident)
    t.plano = validos
    feitos = sum(1 for p in validos if p["estado"] == "concluido")
    aviso = " Atenção: só um passo deve estar em_andamento por vez." if andamento > 1 else ""
    return (f"Plano atualizado: {feitos}/{len(validos)} concluídos.{aviso} "
            "Não repita o plano na resposta; a interface já mostra.")


def pendencias(ident: str) -> List[str]:
    """O que ainda impede este turno de terminar. Vazio = pode terminar."""
    t = _turnos.get(ident)
    if t is None:
        return []
    # Depois de uma interrupção, o plano restaurado não pode invalidar o
    # recibo persistente da sessão. Só consulta quando há uma sessão indicada.
    sid = getattr(t, "sessao_programacao", "")
    if sid:
        try:
            import programacao as p
            import programacao_recuperacao as recuperacao
            # Não depende de a interface já ter trocado o load global: após uma
            # retomada, a leitura limitada/tolerante precisa valer desde o início.
            folder, data = recuperacao.carregar_seguro(sid)
            rev = p.revision(folder, data)
            aprovado = any(j.get("finalidade") == "teste" and j.get("estado") == "concluido"
                           and j.get("revisao") == rev for j in recuperacao.jobs(folder, data))
            if aprovado:
                t.verificado_depois_da_edicao = True
            if data.get("aplicacao") or data.get("estado") == "publicado":
                t.plano = [dict(passo=p["passo"], estado="concluido")
                           for p in t.plano if p.get("passo")]
        except Exception:
            pass
    faltas = []
    abertos = [p["passo"] for p in t.plano if p["estado"] != "concluido"]
    if abertos:
        faltas.append("passos do plano ainda abertos: " + "; ".join(abertos[:4])
                      + " (conclua, ou atualize o plano dizendo por que mudou)")
    if t.codigo_editado and not t.verificado_depois_da_edicao:
        faltas.append("você editou código (" + ", ".join(Path(c).name for c in t.codigo_editado[:4])
                      + ") e ainda não rodou nada que teste a mudança DEPOIS da última edição: rode "
                      "os testes do projeto, um build, ou o próprio programa/trecho com executar_terminal")
    if t.codigo_editado and t.pontos and not t.diff_revisado:
        faltas.append("revise o diff do que mudou com revisar_mudancas antes de concluir")
    return faltas


def mensagem_de_cobranca(ident: str) -> Optional[str]:
    """Texto que volta pro modelo quando ele tenta encerrar com pendência. None = pode encerrar."""
    t = _turnos.get(ident)
    faltas = pendencias(ident)
    if not faltas or t is None:
        return None
    t.cobrancas += 1
    if t.cobrancas > 3:
        # Depois de 3 cobranças ela pode encerrar, mas tem que dizer o que falta.
        return None
    return ("Ainda não dá para encerrar este trabalho de programação: " + " · ".join(faltas)
            + ". Se for impossível verificar (falta dependência, precisa do Vitor), diga isso "
            "claramente na resposta em vez de dizer que terminou.")


def ressalva_final(ident: str) -> str:
    """Se encerrou com pendência (depois das cobranças), o texto que vai junto da resposta.

    É texto PARA O VITOR: sem as instruções de cobrança que só servem ao modelo.
    """
    t = _turnos.get(ident)
    if t is None or not pendencias(ident):
        return ""
    faltas = []
    abertos = [p["passo"] for p in t.plano if p["estado"] != "concluido"]
    if abertos:
        faltas.append("passos ainda abertos: " + "; ".join(abertos[:4]))
    if t.codigo_editado and not t.verificado_depois_da_edicao:
        faltas.append("mudanças em " + ", ".join(Path(c).name for c in t.codigo_editado[:4])
                      + " ainda sem teste")
    if t.codigo_editado and t.pontos and not t.diff_revisado:
        faltas.append("diff ainda não revisado")
    return "\n\nAinda não verificado: " + "; ".join(faltas) + "."


def plano_atual(ident: str) -> List[dict]:
    t = _turnos.get(ident)
    return list(t.plano) if t else []


def resumo_pontos(ident: str) -> str:
    t = _turnos.get(ident)
    if not t or not t.pontos:
        return ""
    return " · ".join(f"{Path(r).name}: {i}" for r, i in t.pontos.items())


INSTRUCOES = """<programacao>
Programar é trabalho de engenharia, como no Codex:
- Antes de editar, leia o código envolvido e as instruções do projeto (AGENTS.md,
  README, testes). Procure com executar_terminal: rg 'texto', rg --files.
- Tarefa com várias etapas: use atualizar_plano com passos curtos e mantenha UM em
  andamento. Marque concluído ao terminar cada um. Mudou o caminho: atualize o plano
  com a explicação.
- Mudança em mais de um arquivo (refatoração, renomear, mover): use aplicar_patch
  com todas as mudanças numa chamada, que aplica tudo ou nada. Para um trecho só,
  editar_arquivo serve.
- Antes da primeira edição eu tiro um ponto de restauração da pasta. Se algo der
  muito errado, restaurar_ponto volta tudo como estava.
- Depois de editar código, RODE algo que prove a mudança: os testes do projeto, um
  build, ou o programa/trecho afetado. Se falhar, leia a saída inteira, ache a causa
  e corrija; não tente às cegas. Sem verificação o turno não encerra.
- Antes de concluir, revise o que mudou com revisar_mudancas.
- Para validar visualmente uma interface autorizada, use a prévia da sessão ou
  indique a janela ou aba em ver_tela. Se a janela/aba estiver incerta, peça o
  título ou filtre as abas pelo nome antes de capturar. Não examine a tela geral
  para adivinhar qual janela é, nem mude o foco sem autorização.
- Cache de build/teste (__pycache__, .pytest_cache, node_modules) não é sujeira do
  seu trabalho e não entra no diff: não tente apagar nem comente sobre ele.
- Faça a mudança mínima e completa: sem refatorar o que não foi pedido, sem
  comentários óbvios, seguindo o estilo do código em volta.
- Mexer no código da própria Emily é permitido. Ao terminar, diga se precisa
  reiniciar a Emily para valer; não reinicie sozinha.
- Na resposta final: o que mudou (arquivos), como você verificou (comando e
  resultado) e o que ficou de fora ou não deu para testar.
</programacao>"""


_PARECE_CODIGO = re.compile(
    r"\b(c[oó]digo|program\w*|refator\w*|fun[cç][aã]o|classe|m[eé]todo|bug|erro|exce[cç][aã]o|stack ?trace|"
    r"teste|testes|pytest|commit|git|script|arquivo \S+\.\w+|\w+\.(?:py|js|ts|kt|css|html|json|rs|go)\b|"
    r"api|endpoint|compil\w*|build|deploy|implement\w*|feature|m[oó]dulo|importa\w*)\b",
    re.IGNORECASE)


def parece_tarefa_de_codigo(texto: str) -> bool:
    return bool(_PARECE_CODIGO.search(texto or ""))
