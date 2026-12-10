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

# A verificação precisa ser o comando executado, com seu próprio código de saída.
# Uma busca por "pytest" ou uma pipeline cujo último comando passa não serve.
_OPERADOR_SHELL = re.compile(r"""'(?:[^']|'')*'|"(?:[^"\\]|\\.)*"|([;&|<>\r\n])""")
_PRIMEIRO_ARGUMENTO = re.compile(r"""^(?:'([^']+)'|"([^"]+)"|([^\s'"]+))(?=\s|$)""")
_PYTHON = r"(?:python(?:3(?:\.\d+)?)?|py(?:\s+-3(?:\.\d+)?)?)\s+(?:(?:-[BEIPsSuq]|-[WX]\s+\S+)\s+)*"
_PYTHON_STDIN = re.compile(_PYTHON + r"-$", re.IGNORECASE)
_ENTRADA_POWERSHELL = re.compile(r"@'\r?\n(?P<codigo>.+?)\r?\n'@[ \t]*\|[ \t]*(?P<comando>[^\r\n]+)",
                               re.DOTALL)
_VERIFICA = re.compile(
    r"^(?:(?:pytest|tox|nox|tsc|eslint|ruff|mypy|flake8|pylint|shellcheck|ctest|"
    r"jest|vitest|mocha|make)(?:\s|$)"
    r"|(?:npm|pnpm|yarn)\s+(?:run\s+)?(?:test|build|lint)\b"
    r"|node\s+(?:--test\b|-e\s|(?:\"[^\"]+\.js\"|'[^']+\.js'|[^\s'\"-][^\s'\"]*\.js)(?:\s|$))"
    r"|(?:cargo|go|dotnet|mvn)\s+(?:test|build|check|clippy|vet|verify|package)\b"
    r"|gradlew?\s+.*(?:test|assemble|build|check|lint)"
    r"|" + _PYTHON +
    r"(?:-m\s+(?:py_compile|compileall|pytest|unittest)\b|-c\s|"
    r"(?:\"[^\"]+\.py\"|'[^']+\.py'|[^\s'\"-][^\s'\"]*\.py)(?:\s|$))"
    r"|(?:bash|sh)\s+\S+\.sh(?:\s|$))",
    re.IGNORECASE,
)
_APENAS_LISTAGEM = re.compile(r"(?:^|\s)(?:--help|-h|--version|--collect-only|--listTests|--dry-run)(?:\s|$)")

@dataclass
class Turno:
    plano: List[dict] = field(default_factory=list)
    arquivos_editados: List[str] = field(default_factory=list)
    codigo_editado: List[str] = field(default_factory=list)
    verificado_depois_da_edicao: bool = False
    falhas_de_verificacao: int = 0
    revisao_local: int = 0
    raizes_editadas: set[str] = field(default_factory=set)
    raizes_verificadas: set[str] = field(default_factory=set)
    pontos_revisados: set[str] = field(default_factory=set)
    pontos: Dict[str, str] = field(default_factory=dict)   # raiz -> id do ponto
    diff_revisado: bool = False
    cobrancas: int = 0
    sessao_programacao: str = ""
    sessoes_programacao: List[str] = field(default_factory=list)
    sessoes_com_edicao: dict[str, bool] = field(default_factory=dict)  # id -> na Oracle
    sessoes_remotas_testadas: set[str] = field(default_factory=set)


_turnos: Dict[str, Turno] = {}
_lock = threading.Lock()


def turno(ident: str) -> Turno:
    with _lock:
        t = _turnos.get(ident)
        if t is None:
            if len(_turnos) >= 200:
                _turnos.pop(next(iter(_turnos)))
            t = _turnos[ident] = Turno()
        return t


def e_codigo(caminho: str) -> bool:
    return Path(str(caminho)).suffix.lower() in _EXT_CODIGO


def registrar_edicao(ident: str, caminhos, ponto: Optional[str] = None, raiz: str = "") -> None:
    t = turno(ident)
    editados = [str(c) for c in caminhos]
    if editados:
        t.arquivos_editados = list(dict.fromkeys([*t.arquivos_editados, *editados]))
        codigo = [c for c in editados if e_codigo(c)]
        t.codigo_editado = list(dict.fromkeys([*t.codigo_editado, *codigo]))
        t.revisao_local += 1
        t.verificado_depois_da_edicao = False
        t.diff_revisado = False
        t.raizes_verificadas.clear()
        if raiz:
            t.raizes_editadas.add(raiz)
        t.pontos_revisados.discard(raiz)
        vincular_edicoes_a_sessoes(t)
    if ponto and raiz:
        t.pontos.setdefault(raiz, ponto)


def vincular_edicoes_a_sessoes(t: Turno) -> dict:
    """O editor local e o editor da cópia alimentam a mesma verificação."""
    if not t.arquivos_editados:
        return {}
    from programacao_recuperacao import arquivos_em_sessoes

    associados = arquivos_em_sessoes(t.arquivos_editados)
    for sid in dict.fromkeys(associados.values()):
        if sid not in t.sessoes_programacao:
            t.sessoes_programacao = [*t.sessoes_programacao[-2:], sid]
        t.sessao_programacao = sid
        t.sessoes_com_edicao.setdefault(sid, False)
    return associados


def e_verificacao(comando: str) -> bool:
    comando = (comando or "").strip()
    entrada = _ENTRADA_POWERSHELL.fullmatch(comando)
    if entrada:
        # Um texto literal alimenta um único processo. Outra linha de
        # fechamento no corpo pode indicar comandos depois da primeira entrada.
        if re.search(r"^'@", entrada["codigo"], re.MULTILINE):
            return False
        comando = entrada["comando"].strip()
    if comando.startswith("& "):  # Operador de chamada do PowerShell, sem pipeline.
        comando = comando[2:].lstrip()
    if any(m.group(1) for m in _OPERADOR_SHELL.finditer(comando)):
        return False
    executavel = _PRIMEIRO_ARGUMENTO.match(comando)
    if executavel is None or _APENAS_LISTAGEM.search(comando):
        return False
    nome = next(parte for parte in executavel.groups() if parte is not None)
    nome = nome.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for sufixo in (".exe", ".cmd", ".bat"):
        nome = nome.removesuffix(sufixo)
    normalizado = nome + comando[executavel.end():]
    return bool(_PYTHON_STDIN.fullmatch(normalizado) if entrada else _VERIFICA.match(normalizado))


def orientacao_verificacao_composta(ident: str, comando: str) -> str:
    """Quando falta verificação, indique como obter o código de saída dela."""
    t = _turnos.get(ident)
    if not t or not t.codigo_editado or t.verificado_depois_da_edicao:
        return ""
    separadores = [m for m in _OPERADOR_SHELL.finditer(comando) if m.group(1)]
    if not separadores:
        return ""
    limites = [0, *(m.end() for m in separadores)]
    fins = [*(m.start() for m in separadores), len(comando)]
    if any(e_verificacao(comando[a:b]) for a, b in zip(limites, fins)):
        return ("\n\nA saída é do comando combinado. Para confirmar o teste na revisão atual, "
                "rode a verificação em uma chamada própria, com o diretório do projeto no campo pasta.")
    return ""


def registrar_comando(ident: str, comando: str, ok: bool, terminou: bool, *,
                       revisao: int | None = None, pasta: Path | None = None) -> None:
    """Só aceita a saída do processo que iniciou na revisão ainda em trabalho."""
    t = turno(ident)
    if (not t.arquivos_editados or not terminou or not e_verificacao(comando)
            or (revisao is not None and t.revisao_local != revisao)):
        return
    if t.raizes_editadas and pasta is not None:
        raizes = {r for r in t.raizes_editadas if pasta.is_relative_to(Path(r))}
        if not raizes:
            return
    else:
        raizes = t.raizes_editadas
    if ok:
        t.raizes_verificadas.update(raizes)
        t.verificado_depois_da_edicao = t.raizes_editadas <= t.raizes_verificadas
    else:
        t.falhas_de_verificacao += 1
        t.raizes_verificadas.difference_update(raizes)
        t.verificado_depois_da_edicao = False


def observar_verificacao(ident: str, comando: str, pasta: str):
    if not e_verificacao(comando):
        return None
    t = turno(ident)
    revisao = t.revisao_local
    diretorio = Path(pasta or Path.cwd()).resolve()

    def registrar(codigo: int) -> None:
        registrar_comando(ident, comando, codigo == 0, True, revisao=revisao, pasta=diretorio)

    return registrar


def registrar_revisao(ident: str, raizes=None) -> None:
    t = turno(ident)
    t.pontos_revisados.update(t.pontos if raizes is None else raizes)
    t.diff_revisado = t.pontos.keys() <= t.pontos_revisados


def evidencia_local(ident: str) -> dict:
    t = _turnos.get(ident)
    if t is None or not t.revisao_local:
        return {}
    return {
        "arquivos_editados": t.arquivos_editados,
        "codigo_editado": t.codigo_editado, "revisao": t.revisao_local,
        "raizes": sorted(t.raizes_editadas), "pontos": t.pontos,
    }


def restaurar_evidencia_local(ident: str, evidencia) -> None:
    if not isinstance(evidencia, dict) or not evidencia.get("revisao"):
        return
    t = turno(ident)
    t.codigo_editado = [c for c in evidencia.get("codigo_editado", []) if isinstance(c, str)]
    t.arquivos_editados = [c for c in evidencia.get("arquivos_editados", t.codigo_editado)
                          if isinstance(c, str)]
    t.raizes_editadas = {r for r in evidencia.get("raizes", []) if isinstance(r, str)}
    t.pontos = {r: i for r, i in evidencia.get("pontos", {}).items()
                if isinstance(r, str) and isinstance(i, str)}
    t.revisao_local = 1
    # Arquivos externos podem ter mudado enquanto a Emily estava fechada.
    t.verificado_depois_da_edicao = t.diff_revisado = False
    vincular_edicoes_a_sessoes(t)


def sessoes_editadas(ident: str) -> dict[str, bool]:
    t = _turnos.get(ident)
    return dict(t.sessoes_com_edicao) if t else {}


def restaurar_ponto_local(ident: str, ponto: str) -> None:
    t = turno(ident)
    raizes = {raiz for raiz, antigo in t.pontos.items() if antigo == ponto}
    if not raizes:
        return
    t.codigo_editado = [c for c in t.codigo_editado
                        if not any(Path(c).is_relative_to(raiz) for raiz in raizes)]
    t.arquivos_editados = [c for c in t.arquivos_editados
                           if not any(Path(c).is_relative_to(raiz) for raiz in raizes)]
    t.raizes_editadas.difference_update(raizes)
    t.raizes_verificadas.difference_update(raizes)
    for raiz in raizes:
        t.pontos.pop(raiz)
    t.pontos_revisados.difference_update(raizes)
    t.revisao_local += 1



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
    em_sessao = vincular_edicoes_a_sessoes(t)
    faltas = []
    if t.sessoes_com_edicao:
        import programacao_recuperacao as recuperacao
        for sid, remoto in t.sessoes_com_edicao.items():
            if remoto:
                aprovado = sid in t.sessoes_remotas_testadas
            else:
                aprovado = recuperacao.tem_teste_aprovado(sid)
            if not aprovado:
                faltas.append(f"a sessão {sid} tem alterações sem teste aprovado na revisão atual. "
                              "Use programacao_executar com finalidade=teste e acompanhe com programacao_status")
    abertos = [p["passo"] for p in t.plano if p["estado"] != "concluido"]
    if abertos:
        faltas.append("passos do plano ainda abertos: " + "; ".join(abertos[:4])
                      + " (conclua, ou atualize o plano dizendo por que mudou)")
    codigo_local = [c for c in t.codigo_editado if c not in em_sessao]
    raizes_fora_da_sessao = {r for r in t.raizes_editadas
                            if any(Path(c).is_relative_to(Path(r)) for c in codigo_local)}
    verificacao_local = ((raizes_fora_da_sessao <= t.raizes_verificadas)
                         if raizes_fora_da_sessao else t.verificado_depois_da_edicao)
    if codigo_local and not verificacao_local:
        faltas.append("você editou código (" + ", ".join(Path(c).name for c in codigo_local[:4])
                      + ") e ainda não rodou nada que teste a mudança DEPOIS da última edição: rode "
                      "um teste, build ou programa em uma chamada própria de executar_terminal, "
                      "com a pasta explícita. Faça o diff e outras verificações em chamadas separadas")
    if codigo_local and t.pontos and (
            not raizes_fora_da_sessao <= t.pontos_revisados
            if raizes_fora_da_sessao else not t.diff_revisado):
        faltas.append("revise o diff do que mudou com revisar_mudancas antes de concluir")
    return faltas


def pendencias_da_entrega(ident: str, *, implementacao: bool) -> List[str]:
    faltas = pendencias(ident)
    t = _turnos.get(ident)
    if implementacao and not (t and (t.arquivos_editados or t.sessoes_com_edicao)):
        return faltas + [
            "o usuário pediu implementação e nenhuma alteração foi confirmada. "
            "Faça a menor mudança útil na cópia do projeto e verifique o resultado"
        ]
    return faltas


# Um teste local não comprova efeitos externos ou a entrega de outro artefato.
_EFEITO_ADICIONAL = re.compile(
    r"\b(publi(?:c|qu)\w*|deploy|release\w*|push|pull request|merge|commit\w*|"
    r"compartilh\w*|instal\w*|desinstal\w*|reinici\w*|envia\w*|envie\w*|"
    r"suba\w*|apli(?:c|qu)\w*|compil\w*|captur\w*|export\w*|baix\w*|"
    r"atualiz\w+\s+(?:a\s+|o\s+)?(?:instalação|emily|programa))\b",
    re.IGNORECASE,
)
_PROIBICAO = re.compile(
    r"\bsem\s+(?:instalar|usar\s+rede|rede|(?:criar\s+)?commit|publicar|push)\b(?:\s+dependências?)?"
    r"(?:\s*(?:,|\bou\b|\be\b)\s*(?:instalar|rede|commit|publicar|push)\b)*",
    re.IGNORECASE,
)


def revisao_local_confirmada(ident: str) -> bool:
    t = _turnos.get(ident)
    return bool(t and t.arquivos_editados and t.verificado_depois_da_edicao
                and t.pontos and t.diff_revisado and not t.sessoes_com_edicao
                and all(p["estado"] == "concluido" for p in t.plano))


def verificacao_local_concluida(ident: str, pedido: str) -> bool:
    return (revisao_local_confirmada(ident)
            and not _EFEITO_ADICIONAL.search(_PROIBICAO.sub("", pedido or "")))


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
- Antes da primeira edição em um projeto local, chame inspecionar_projeto com a
  pasta ou o arquivo envolvido. Leia as instruções retornadas e confira os scripts
  de teste no manifesto; em subpastas, confira também as instruções locais.
  Use os caminhos da inspeção. Para vários comandos use executar_terminal com
  pasta explícita, sem depender de cd de uma chamada anterior. Use buscar_no_projeto para localizar texto e ler_arquivo para abrir os trechos encontrados.
- Quando estiver na cópia de uma sessão, use programacao_ler/buscar/editar dessa
  sessão e programacao_executar com finalidade=teste. Acompanhe o ID do trabalho
  até ele terminar e use o resultado da revisão atual.
- Use atualizar_plano quando houver etapas demoradas, decisões ou entregas distintas.
  Uma correção local curta, com arquivos e verificação já definidos, pode seguir
  direto pelas ferramentas. Após confirmar um marco, agrupe a atualização do plano
  e a próxima ação independente no mesmo lote.
- Mudança em mais de um arquivo (refatoração, renomear, mover): use aplicar_patch
  com todas as mudanças numa chamada, que aplica tudo ou nada. Para um trecho só,
  editar_arquivo serve.
- Antes da primeira edição eu tiro um ponto de restauração da pasta. Se algo der
  muito errado, restaurar_ponto volta tudo como estava.
- Depois de editar código, RODE algo que prove a mudança: os testes do projeto, um
  build, ou o programa/trecho afetado. Se falhar, leia a saída inteira, ache a causa
  e corrija; não tente às cegas. Rode a verificação como comando próprio para
  preservar seu código de saída. Se receber sessao_id, use processo_ler com o
  mesmo ID até receber o código de saída. Só diga que passou se houver recibo.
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
- Um pedido de implementação fica em execução até entregar as alterações e
  confirmar o resultado. Se uma consulta falhar, use outra ferramenta disponível.
  Para localizar trechos sem depender de rg, use buscar_no_projeto. Se faltar
  uma decisão indispensável, abra perguntar_usuario_tarefa e continue após a resposta.
- Só apresente o resumo final após entregar o pedido inteiro. Se a execução
  realmente ficar bloqueada, diga em poucas palavras o impedimento observado.
</programacao>"""


GUIA_SESSAO = """Para editar um repositório local já escolhido, use inspecionar_projeto,
ler_arquivos, aplicar_patch, executar_terminal e revisar_mudancas. Depois de localizar
o código, leia trechos independentes juntos com ler_arquivos. Use caminhos já conhecidos.
Se uma etapa permite avançar, faça a ação; atualize o plano junto de um marco real, sem
gastar uma rodada só com o próximo item. Use contexto_recuperar para saídas arquivadas. Use sessão de programação quando precisar de uma cópia isolada,
prévia ou atualização da própria Emily (programacao_iniciar com propria_emily=true).
Na sessão, mantenha o mesmo ID, use programacao_ambiente, teste na revisão atual e espere
programacao_status. Para teste local via terminal, execute o teste em uma chamada própria
com o diretório do projeto no campo pasta. Encerre prévias antes de aplicar. Confira conflitos e preserve alterações
concorrentes. Para a própria Emily, finalize com programacao_finalizar_emily sem publicar: a mudança fica
instalada aqui para o Vitor reiniciar e testar. Publique no GitHub (publicar=true) só quando
ele pedir depois de testar. Só anuncie a release após o workflow publicar. Se precisar reiniciar, use
o fluxo oficial e respeite a decisão do usuário. Em ajustes visuais, valide o comportamento
na prévia ou janela autorizada. Dados de amostra não confirmam integrações reais."""

_PARECE_CODIGO = re.compile(
    r"\b(c[oó]digo|program\w*|refator\w*|fun[cç][aã]o|classe|m[eé]todo|bug|erro|exce[cç][aã]o|stack ?trace|"
    r"teste|testes|pytest|commit|git|github|release|script|arquivo \S+\.\w+|"
    r"\w+(?:\.| ponto )(?:py|js|ts|kt|css|html|json|rs|go)\b|"
    r"api|endpoint|compil\w*|build|deploy|implement\w*|feature|m[oó]dulo|importa\w*)\b",
    re.IGNORECASE)


_ORDEM_IMPLEMENTAR = re.compile(
    r"(?:^|[,.!:;\n]\s*|\b(?:e|depois|agora|ent[aã]o)\s+)"
    r"(?:implemente|implementa|refaça|refaz|refatore|refatora|reescreva|reescreve|refactor|implement)\b"
    r"|\b(?:pode|quero que (?:você|tu)|vamos|prossiga (?:e|com))\s+"
    r"(?:já\s+)?(?:implementar|implemente|implementa|refazer|refaz|refatorar|reescrever)\b"
    r"|\b(?:faça|faz|aplique|aplica)\s+(?:agora\s+)?(?:a|as)\s+"
    r"(?:mudança|mudanças|alteração|alterações|correção|correções|implementação)\b",
    re.IGNORECASE,
)
_SO_ORIENTACAO = re.compile(
    r"\b(?:s[oó]|somente|apenas)\s+(?:pesquise|analise|explique|planeje|me diga|me mostre)\b"
    r"|\b(?:sem|n[aã]o)\s+(?:implementar|implemente|implementa|refazer|refaça|refaz|"
    r"refatorar|refatore|refatora|reescrever|reescreva|reescreve|aplicar|aplique)\b",
    re.IGNORECASE,
)


_APROVA_PROPOSTA = re.compile(
    r"\b(?:faz|fa[cç]a) (?:isso|assim)(?: mesmo)?(?: agora| ent[aã]o)?\b"
    r"|\b(?:pode|vamos) (?:ir )?m[aã]os (?:[àa] |na )obra\b"
    r"|\b(?:pode|vamos) (?:seguir|prosseguir) (?:com (?:isso|esse plano)|pel[oa] (?:plano|op[cç][aã]o))\b",
    re.IGNORECASE,
)
_MUDANCA_PROPOSTA = re.compile(
    r"\b(?:refaz\w*|refat\w*|implement\w*|reescrev\w*|alterar|edita\w*|"
    r"ajustar|corrigir|substituir|adicionar)\b", re.IGNORECASE,
)
_ADIA_MUDANCA = re.compile(
    r"\b(?:por enquanto|neste momento)\b.{0,36}\b(?:s[oó]|apenas)\b"
    r"|\b(?:sem|n[aã]o)\s+(?:mexer|mex[ae]|alterar|alter[ae]|editar|edit[ae]|executar|execute)\b"
    r"|\b(?:quero|preciso) (?:s[oó]|apenas) (?:entender|ver|comparar)\b"
    r"|\b(?:pode|vamos) (?:s[oó] )?(?:pesquisar|analisar|comparar|planejar)\b",
    re.IGNORECASE,
)


def pede_implementacao(texto: str, *, proposta: str = "") -> bool:
    """Uma aprovação humana pode fazer referência a uma proposta de código."""
    texto = texto or ""
    if _SO_ORIENTACAO.search(texto):
        return False
    if _ORDEM_IMPLEMENTAR.search(texto):
        return True
    if not proposta or _ADIA_MUDANCA.search(texto):
        return False
    return bool(_APROVA_PROPOSTA.search(texto) and _PARECE_CODIGO.search(proposta)
                and _MUDANCA_PROPOSTA.search(proposta))


def parece_tarefa_de_codigo(texto: str) -> bool:
    return bool(_PARECE_CODIGO.search(texto or "")) or pede_implementacao(texto)
