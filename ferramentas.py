"""
ferramentas.py — Catálogo de ferramentas que a Emily pode invocar sozinha.

Por que esse arquivo existe
───────────────────────────
Antes, para a Emily fazer algo era preciso uma cascata: palavra-chave em
intencoes.py, depois um filtro de keywords em automacao.py, depois um prompt
estático de 8.178 tokens interpretando a frase, e por fim um classificador de
"confiança" que só executava se o resultado fosse 'alta'. Cada camada era
mais uma chance de a Emily não entender um pedido óbvio.

Com tool calling, o próprio modelo lê a conversa, decide que ferramenta usar
e já extrai os argumentos. Este módulo é a ponte: descreve as ferramentas em
JSON Schema para o modelo e liga cada uma ao código que já funciona.

O que ele NÃO faz
─────────────────
Não reimplementa nada. Toda ação de automação cai em
automacao._executar_acao_por_dict, que é o executor de 723 linhas que já
resolve busca fuzzy de app, catálogo da Steam, resolução de drive e pasta,
undo, etc. A ferramenta só monta o dicionário que ele espera.

Modos da Emily (modo escrito, controle de tela, monitoramento de jogo, escuta
do Discord) mexem em estado global do main.py — thread, evento, status da
janela. Esses não são chamados direto: o main.py registra um handler com
registrar_handler() e a ferramenta chama o que foi registrado.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

# Ferramentas destrutivas só rodam sozinhas se isso estiver ligado.
# automacao.py tem sistema de desfazer para operações de arquivo, mas
# deletar por decisão autônoma de um modelo merece uma tranca.
PERMITIR_DESTRUTIVAS = os.getenv("EMILY_FERRAMENTAS_DESTRUTIVAS", "1").strip() == "1"


def _log(msg: str) -> None:
    print(f"[FERRAMENTAS] {msg}")


# ═════════════════════════════════════════════════════════════════
# ESTRUTURA
# ═════════════════════════════════════════════════════════════════

@dataclass
class Ferramenta:
    nome: str
    descricao: str
    executar: Callable[..., str]
    propriedades: dict = field(default_factory=dict)
    obrigatorios: List[str] = field(default_factory=list)
    # Frase que a Emily fala antes de executar, pra não ficar muda enquanto
    # a ferramenta roda. Vazio = não fala nada.
    aviso: str = ""
    # Quando o aviso depende dos ARGUMENTOS. Existe por causa do definir_modo:
    # ligar o modo escrito e desligar são a mesma ferramenta agora, e a frase
    # que ela fala tem que ser diferente. Recebe os argumentos, devolve a
    # categoria de aviso (ou "" pra ficar calada).
    aviso_dinamico: Optional[Callable[[dict], str]] = None
    # Ferramenta que apaga ou move coisas do Vitor.
    destrutiva: bool = False
    # Domínio da ferramenta. Existe pra poder mandar ao modelo um SUBCONJUNTO
    # do catálogo: um pedido que chegou pelo chat do Discord não precisa das
    # 33 ferramentas de automação do Windows na mesa, e o catálogo inteiro é
    # prompt pago em toda chamada. Ver esquemas(grupos=...).
    grupo: str = "geral"
    # Pode rodar ao mesmo tempo que outra paralelizável, quando o modelo pede
    # várias na mesma resposta. Só marque como True se a ferramenta:
    #   1. só LÊ — não mexe em arquivo, janela, mouse, teclado nem estado global
    #   2. gasta tempo esperando rede ou modelo, senão não há ganho
    # O default é False de propósito: duas ferramentas de automação em paralelo
    # disputam o mouse do Vitor e desrespeitam a ordem em que ele pediu.
    paralelizavel: bool = False
    # Só LÊ: não muda nada no mundo. Alimenta o 'mudou' do ResultadoFerramenta,
    # que alimenta o 'agiu' do motor, que alimenta a máquina de promessa.
    #
    # O default é False (= "muda o mundo") de propósito, e é o lado seguro:
    # errar pra "mudou" faz a Emily não repetir uma ação que já aconteceu.
    # Errar pra "não mudou" faria ela executar de novo.
    somente_leitura: bool = False

    def esquema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.nome,
                "description": self.descricao,
                "parameters": {
                    "type": "object",
                    "properties": self.propriedades,
                    "required": self.obrigatorios,
                },
            },
        }


CATALOGO: Dict[str, Ferramenta] = {}


# ═════════════════════════════════════════════════════════════════
# RESULTADO ESTRUTURADO
#
# O PROBLEMA, MEDIDO
# ──────────────────
# executar() devolvia só uma string, e quem chamava tinha que ADIVINHAR pelo
# português se a ferramenta fez, recusou ou explodiu. O modelo.py adivinhava com
# uma lista de 24 frases (_MARCAS_RECUSA). Medido contra os quatro casos que
# importam, a lista errava TODOS os mecânicos:
#
#   ferramenta que explodiu com RuntimeError  -> contava como FEITO
#   argumento obrigatório faltando            -> contava como FEITO
#   ferramenta que não existe no catálogo     -> contava como FEITO
#
# Isso não é detalhe de log. Esse booleano alimenta a máquina de promessa: com
# "feito", o pedido do Vitor é marcado como cumprido, a cobrança do turno
# seguinte não acontece, e o pedido morre calado — ou pior, ela diz "pronto,
# feito" sobre uma ferramenta que levantou exceção.
#
# A SOLUÇÃO
# ─────────
# Quem sabe se deu certo é quem executou, não quem lê o texto depois. As falhas
# MECÂNICAS (exceção, argumento faltando, ferramenta inexistente, destrutiva
# bloqueada) agora são fato, não palpite.
#
# Para a recusa de DOMÍNIO ("não montei o pack porque falta dependência") quem
# sabe é a própria ferramenta. Ela declara devolvendo ResultadoFerramenta em vez
# de str — ver recusa() e consulta() logo abaixo. As 148 que devolvem str
# continuam funcionando: caem na heurística de texto, que fica aqui, isolada e
# marcada como legado, em vez de espalhada pelo modelo.py.
# ═════════════════════════════════════════════════════════════════

@dataclass
class ResultadoFerramenta:
    """O que aconteceu quando a ferramenta rodou."""
    texto: str                      # o que volta pro modelo (e às vezes pro chat)
    ok: bool = True                 # fez o que foi pedido?
    mudou: bool = True              # mudou algo no mundo, ou só consultou/recusou?
    erro: Optional[str] = None      # tipo da exceção, quando houve

    def __str__(self) -> str:       # pra quem ainda trata como string
        return self.texto


def recusa(motivo: str) -> ResultadoFerramenta:
    """
    Para a ferramenta dizer 'rodei e NÃO fiz', com o motivo.

    Use isto em vez de devolver a frase seca: com str, quem chama volta a
    depender de reconhecer o português da recusa.
    """
    return ResultadoFerramenta(texto=motivo, ok=False, mudou=False)


def consulta(texto: str) -> ResultadoFerramenta:
    """Para ferramenta que só LÊ: deu certo, e não mudou nada no mundo."""
    return ResultadoFerramenta(texto=texto, ok=True, mudou=False)


# Sem pedido explícito, só estas ferramentas podem mudar alguma coisa. O prompt
# pode sugerir qualquer ação; esta lista é a garantia mecânica de que uma leitura
# emocional errada nunca vira terminal, arquivo, mensagem externa ou moderação.
INICIATIVAS_BAIXO_IMPACTO = frozenset({
    "abrir_app", "abrir_jogo", "abrir_site", "tocar_musica", "player_tocar",
})


def iniciativa_espontanea_permitida(nome: str) -> bool:
    return nome in INICIATIVAS_BAIXO_IMPACTO


_historico_iniciativas: List[dict] = []
_lock_iniciativas = threading.Lock()
_MAX_INICIATIVAS_DESFAZER = 20


def _registrar_iniciativa_desfazivel(nome: str, argumentos: dict) -> bool:
    """Guarda ação simples com inversa local e confiável. True se registrou."""
    args = dict(argumentos or {})
    entrada = None
    if nome in ("abrir_app", "abrir_jogo") and args.get("nome"):
        alvo = str(args["nome"])
        entrada = {
            "descricao": f"abertura de '{alvo}'",
            "desfazer": lambda alvo=alvo: _automacao("fechar_app", alvo=alvo),
        }
    elif nome in ("abrir_site", "tocar_musica"):
        entrada = {
            "descricao": "aba aberta pela Emily",
            "desfazer": lambda: _automacao("fechar_aba"),
        }
    elif nome == "player_tocar":
        entrada = {
            "descricao": "música iniciada pela Emily",
            "desfazer": lambda: _comando_player("pausar"),
        }
    if entrada is None:
        return False
    with _lock_iniciativas:
        _historico_iniciativas.append(entrada)
        del _historico_iniciativas[:-_MAX_INICIATIVAS_DESFAZER]
    return True


def _desfazer_iniciativa_recente() -> Optional[str]:
    with _lock_iniciativas:
        if not _historico_iniciativas:
            return None
        entrada = _historico_iniciativas.pop()
    try:
        resultado = entrada["desfazer"]()
    except Exception:
        with _lock_iniciativas:
            _historico_iniciativas.append(entrada)
        raise
    return f"Desfiz a {entrada['descricao']}. {resultado or ''}".strip()


def _invalidar_iniciativas_anteriores() -> None:
    """Uma mutação explícita posterior passa a ser a verdadeira 'última ação'."""
    with _lock_iniciativas:
        _historico_iniciativas.clear()


# Handlers que dependem do estado do main.py.
_handlers: Dict[str, Callable[..., str]] = {}
_lock_handlers = threading.Lock()


def registrar_handler(nome: str, funcao: Callable[..., str]) -> None:
    """
    O main.py usa isso pra ligar as ferramentas de modo, que precisam mexer
    em threads, eventos e status da janela.
    """
    with _lock_handlers:
        _handlers[nome] = funcao


def _chamar_handler(nome: str, **kwargs) -> str:
    with _lock_handlers:
        fn = _handlers.get(nome)
    if fn is None:
        return (f"A ferramenta '{nome}' não está ligada nesta sessão. "
                f"Avise que esse recurso não está disponível agora.")
    return fn(**kwargs) or "Feito."


def registrar(f: Ferramenta) -> Ferramenta:
    # Blindagem: descricao como tupla (vírgula sobrando no parêntese)
    # serializaria como array JSON e derrubaria gateways que chamam
    # .trim no campo — já derrubou uma vez. Junta tudo numa string.
    if isinstance(f.descricao, (tuple, list)):
        f.descricao = "".join(str(parte) for parte in f.descricao)
    CATALOGO[f.nome] = f
    return f


_cloud_carregada = False
_lock_cloud = threading.Lock()


def _carregar_cloud_se_preciso(grupos=None, nomes=None) -> None:
    """Registra o domínio nuvem somente quando ele for realmente solicitado."""
    global _cloud_carregada
    solicitado = "nuvem" in (grupos or ()) or any(
        str(nome).startswith("nuvem_") for nome in (nomes or ()))
    if not solicitado or _cloud_carregada:
        return
    with _lock_cloud:
        if _cloud_carregada:
            return
        import ferramentas_cloud
        ferramentas_cloud.registrar_catalogo(
            registrar, Ferramenta, consulta, ResultadoFerramenta, recusa)
        _cloud_carregada = True


def esquemas(grupos: Optional[List[str]] = None) -> List[dict]:
    """
    Catálogo no formato que o endpoint espera em 'tools'.

    grupos — se informado, só as ferramentas desses domínios entram. Sem
    argumento devolve tudo, que é o que o caminho de voz do Vitor usa.
    """
    try:
        import modo_demo
        em_demo = modo_demo.ativo()
    except Exception:
        em_demo = False
    # Durante a demo não carregamos sequer o catálogo Cloud real por efeito
    # colateral. A allowlist usa apenas ferramentas já registradas e seguras.
    if not em_demo:
        _carregar_cloud_se_preciso(grupos=grupos)
    if grupos is None:
        ferramentas = list(CATALOGO.values())
        if em_demo:
            ferramentas = [f for f in ferramentas if modo_demo.ferramenta_permitida(f.nome)]
        return [f.esquema() for f in ferramentas]
    permitidos = set(grupos)
    return [f.esquema() for f in CATALOGO.values()
            if f.grupo in permitidos and (not em_demo or modo_demo.ferramenta_permitida(f.nome))]


def nomes_do_grupo(grupo: str) -> List[str]:
    try:
        import modo_demo
        em_demo = modo_demo.ativo()
    except Exception:
        em_demo = False
    if not em_demo:
        _carregar_cloud_se_preciso(grupos=[grupo])
    return [nome for nome, f in CATALOGO.items()
            if f.grupo == grupo and (not em_demo or modo_demo.ferramenta_permitida(nome))]


def esquemas_por_nome(nomes: List[str]) -> List[dict]:
    """
    Catálogo com ferramentas escolhidas a dedo, na ordem pedida.

    Existe porque grupo é uma divisão grossa demais para o chat do Minecraft. Lá
    ela precisa de UMA ferramenta (mexer no próprio corpo) e não das 34 do
    servidor: o chat do jogo é movimentado, cada mensagem pagaria o catálogo
    inteiro, e ela não administra nada por ali de propósito — o servidor é
    offline-mode, então nome de jogador não prova identidade.

    Nome que não existe é ignorado em silêncio? Não: vai pro log. Errar o nome
    aqui faria a ferramenta desaparecer da mesa sem nenhum sinal, e "ela não faz
    o que eu pedi" é o sintoma mais difícil de rastrear que já tivemos.
    """
    try:
        import modo_demo
        em_demo = modo_demo.ativo()
    except Exception:
        em_demo = False
    nomes = [str(nome) for nome in (nomes or [])
             if not em_demo or modo_demo.ferramenta_permitida(nome)]
    if not em_demo:
        _carregar_cloud_se_preciso(nomes=nomes)
    saida = []
    for nome in nomes:
        f = CATALOGO.get(nome)
        if f is None:
            _log(f"esquemas_por_nome: '{nome}' não existe no catálogo")
            continue
        saida.append(f.esquema())
    return saida


def existe(nome: str) -> bool:
    _carregar_cloud_se_preciso(nomes=[nome])
    return nome in CATALOGO


def aviso_de(nome: str, argumentos: Optional[dict] = None) -> str:
    """
    Categoria de aviso falado antes de rodar a ferramenta.

    Aceita os argumentos porque uma ferramenta pode precisar de aviso diferente
    conforme o que foi pedido — ligar e desligar um modo são a mesma ferramenta
    e não são a mesma frase.
    """
    _carregar_cloud_se_preciso(nomes=[nome])
    f = CATALOGO.get(nome)
    if f is None:
        return ""
    if f.aviso_dinamico is not None:
        try:
            return f.aviso_dinamico(argumentos or {}) or ""
        except Exception as e:  # noqa: BLE001
            _log(f"aviso_dinamico de '{nome}' falhou: {e}")
            return f.aviso
    return f.aviso


def executar(nome: str, argumentos: dict) -> str:
    """
    Compatibilidade: roda a ferramenta e devolve só o texto.

    Quem precisa saber se DEU CERTO tem que usar executar_estruturado(). Esta
    função existe porque há call sites antigos que só querem a string.
    """
    return executar_estruturado(nome, argumentos).texto


# ─────────────────────────────────────────────
# LEGADO: como as ferramentas deste projeto recusam EM TEXTO
#
# Levantado lendo os returns reais das ferramentas deste arquivo — não é lista
# adivinhada. Morava no modelo.py e foi
# trazida pra cá porque o lugar certo de interpretar o retorno de uma ferramenta
# é ao lado de quem a executa, uma vez, e não em cada laço que a consome.
#
# Só se aplica a ferramenta que devolve str. Ferramenta que devolve
# ResultadoFerramenta não passa por aqui — ela DIZ o que aconteceu, e é pra lá
# que as ferramentas importantes devem migrar.
#
# Na dúvida o padrão é CONTAR COMO FEITO, de propósito. Errar pra "não fez" faz
# a máquina de promessa cobrar de novo uma ação que já aconteceu, e ela poderia
# executar duas vezes.
# ─────────────────────────────────────────────

_MARCAS_RECUSA = (
    "não montei", "não acrescentei", "não consegui", "não mudei nada",
    "não veio nada", "não sobrou nenhuma mudança", "nada foi alterado",
    "não foi alterado", "nada casou com isso", "não fui capaz", "bloqueado.",
    "recuse a ação", "e meu limite é", "e meu limite por vez é",
    "meu teto por vez é", "meu teto é", "já existe pack com id",
    "não tenho análise", "não analisei", "não achei nenhum",
    "não achei nenhuma", "preciso do nome", "me diz o que", "me diz qual",
    "me diz o nome", "todos esses",
)

# Só o COMEÇO do resultado é examinado. As recusas deste projeto abrem com o
# motivo; mensagem de sucesso pode mencionar "não achei 2 dependências" mais
# adiante e não é recusa nenhuma.
_JANELA_RECUSA = 220


def parece_recusa_em_texto(resultado: str) -> bool:
    """A ferramenta devolveu str e essa str tem cara de recusa?"""
    if not resultado or not resultado.strip():
        return True
    baixo = " ".join(resultado.lower().split())[:_JANELA_RECUSA]
    return any(m in baixo for m in _MARCAS_RECUSA)


from diagnostico_execucao import measured as _medir_execucao


def _aprovador_de_caminhos(contexto: dict):
    """Para aplicar_patch: arquivos fora das pastas liberadas pedem aprovação, uma vez só."""
    def aprovar(caminhos):
        import permissoes
        if permissoes.modo() == "irrestrito":
            return
        # No modo "sempre perguntar" a pergunta geral já foi feita antes de
        # executar; aqui só entram os arquivos fora das pastas liberadas.
        fora = [c for c in caminhos if not permissoes.dentro_das_liberadas(c)]
        if not fora:
            return
        pasta = Path(fora[0]).parent
        decisao = permissoes.DecisaoFerramenta(
            permissoes.PERGUNTAR,
            "mexe fora das pastas liberadas: " + ", ".join(str(c) for c in fora[:5]),
            sempre=f"Sempre em {pasta}", sempre_pasta=str(pasta),
            chat=(f"Neste chat em {pasta}" if permissoes.chat_atual() else ""))
        bloqueio = _pedir_aprovacao_ferramenta(CATALOGO["aplicar_patch"],
                                               {"arquivos": [str(c) for c in caminhos]}, decisao, contexto)
        if bloqueio is not None:
            raise PermissionError(bloqueio.texto)
    return aprovar


def _pedir_aprovacao_ferramenta(f, argumentos: dict, decisao, contexto: dict):
    """
    Pergunta ao Vitor se a ação pode rodar. None = pode; ResultadoFerramenta = não.

    Com cartão (chat do PC, voz, agente visual): Permitir / Sempre / Negar na
    hora. Sem cartão (Discord, Oracle): a primeira chamada volta pedindo
    confirmação, e a MESMA chamada só passa num turno seguinte, depois de uma
    resposta nova dele — o mesmo esquema do terminal remoto.
    """
    import permissoes
    resposta = ""
    aprovar = contexto.get("aprovar")
    if not callable(aprovar) and contexto.get("cartao_aprovacao"):
        try:
            import interface_web
            aprovar = interface_web.pedir_aprovacao
        except Exception:  # noqa: BLE001 - sem interface, cai na confirmação pelo chat
            aprovar = None
    if callable(aprovar):
        detalhe = ", ".join(f"{k}={v}" for k, v in (argumentos or {}).items()
                            if k != "comentario_progresso" and v not in (None, ""))
        try:
            resposta = aprovar({"tipo": "ferramenta", "titulo": "Permitir esta ação?",
                                "detalhe": f"{f.nome}({detalhe})"[:600],
                                "motivo": decisao.motivo, "sempre": decisao.sempre,
                                "chat": getattr(decisao, "chat", "")}) or ""
        except Exception as e:  # noqa: BLE001
            _log(f"não consegui abrir a aprovação: {e}")
            resposta = ""
    instrucao_nova = contexto.get("instrucao_nova")
    if resposta == "reavaliar" or (resposta != "nao" and callable(instrucao_nova) and instrucao_nova()):
        return ResultadoFerramenta(texto="Chegou uma nova instrução. A aprovação ficou sem efeito.",
                                   ok=False, mudou=False, erro="instrucao_nova")
    if resposta == "nao":
        return ResultadoFerramenta(
            texto=("O Vitor NEGOU esta ação. Não tente de novo nem por outro caminho; "
                   "diga que não fez e pergunte como ele prefere seguir."),
            ok=False, mudou=False, erro="negado_pelo_usuario")
    if resposta in ("sim", "sempre", "chat"):
        if resposta == "sempre":
            if decisao.sempre_pasta:
                permissoes.adicionar_pasta(decisao.sempre_pasta)
            elif decisao.sempre_ferramenta:
                permissoes.lembrar_ferramenta(decisao.sempre_ferramenta)
        elif resposta == "chat":
            if decisao.sempre_pasta:
                permissoes.conceder_no_chat("pasta", decisao.sempre_pasta)
            else:
                permissoes.conceder_no_chat("ferramenta", f.nome)
        _autorizar_efeito(f.nome, argumentos)
        return None
    turno = str(contexto.get("turno_id") or "")
    if turno and permissoes.confirmacao_pendente(f.nome, argumentos, turno):
        _autorizar_efeito(f.nome, argumentos)
        return None
    permissoes.guardar_confirmacao(f.nome, argumentos, turno)
    return ResultadoFerramenta(
        texto=(f"Esta ação precisa da aprovação do Vitor ({decisao.motivo}). Não foi "
               "executada. Explique o que ela faz e pergunte se pode; quando ele "
               "confirmar numa nova mensagem, chame de novo com os MESMOS argumentos."),
        ok=False, mudou=False, erro="requer_aprovacao")


def _autorizar_efeito(nome: str, argumentos: dict) -> None:
    """A tomada do PC confere a aprovação de novo lá dentro (vale pro Android também)."""
    try:
        import permissoes
        if permissoes.corta_energia_do_pc(nome, argumentos):
            import casa_inteligente
            casa_inteligente.autorizar_corte_pc()
    except Exception as e:  # noqa: BLE001
        _log(f"autorizar corte do PC: {e}")


_PREFIXOS_FORA_DA_SANDBOX = ("controlar_", "agendar_casa", "casa_", "pc_energia", "github_",
                             "oracle_", "cloud_", "mandar_", "responder_mensagem", "ler_chat_discord",
                             "ver_canais_discord", "discord_", "conectar_tv", "comando_tv", "status_da_tv",
                             "ver_tvs", "salvar_tv", "configurar_emily_tv", "buscar_na_tv", "abrir_app_tv",
                             "abrir_app_instalado_tv", "apps_instalados_tv", "tocar_video_cloud_tv",
                             "compartilhar_tela_pc_tv", "parar_compartilhamento_tv", "programacao_aplicar",
                             "programacao_publicar", "programacao_desfazer", "trocar_monitor")


def bloqueada_na_sandbox(nome: str) -> bool:
    """Ferramentas que, mesmo de dentro da caixa, alcançariam o mundo real."""
    return str(nome or "").startswith(_PREFIXOS_FORA_DA_SANDBOX)


@_medir_execucao("tool", "nome")
def executar_estruturado(nome: str, argumentos: dict,
                         contexto: Optional[dict] = None) -> ResultadoFerramenta:
    """Liga as ações ao chat de origem (permissões "neste chat") e executa."""
    cid = str((contexto or {}).get("chat_id") or "")
    if cid:
        import permissoes
        if permissoes.chat_atual() != cid:
            with permissoes.no_chat(cid):
                return _executar_estruturado(nome, argumentos, contexto)
    return _executar_estruturado(nome, argumentos, contexto)


FERRAMENTAS_NAVEGADOR_PESSOAL = frozenset({
    "abrir_site", "abrir_site_em_nova_aba", "fechar_aba", "modo_bastidor",
    "listar_abas_navegador", "ver_pagina_navegador", "ler_pagina_navegador",
    "ver_formularios_navegador", "preencher_formularios_navegador",
    "submeter_formulario_navegador", "extrair_links_da_pagina", "elementos_da_pagina",
    "agir_na_pagina", "rede_da_pagina", "executar_javascript_na_pagina",
    "verificar_seguranca_site",
    "baixar_arquivo_navegador", "baixar_varios_navegador", "listar_midias_da_aba",
    "baixar_midia_da_aba",
})
_APP_NAVEGADOR = re.compile(r"\b(?:brave|chrome|chromium|firefox|msedge|edge|opera|vivaldi|navegador)\b", re.I)
_ABRIR_NAVEGADOR_POR_COMANDO = re.compile(
    r"\bwebbrowser\s*\.\s*open(?:_new(?:_tab)?)?\s*\(|\b(?:start(?:-process)?|invoke-item|xdg-open|open|explorer(?:\.exe)?)"
    r"[ \t]+(?:-filepath[ \t]+)?[\"']?(?:https?://|microsoft-edge:)|"
    r"(?:^|[;&|\n]|\bstart-process\s+)[ \t&\"']*(?:[^\r\n\"']*[/\\])?"
    r"(?:brave|chrome|chromium|firefox|msedge|opera|vivaldi)(?:\.exe)?(?=[\s\"']|$)", re.I)


def _abre_navegador_pessoal(nome, argumentos):
    if nome in FERRAMENTAS_NAVEGADOR_PESSOAL:
        return True
    if nome in {"abrir_app", "maximizar_app", "minimizar_app", "fechar_app"}:
        return bool(_APP_NAVEGADOR.search(str(argumentos.get("nome") or "")))
    if nome == "executar_na_tela":
        objetivo = str(argumentos.get("objetivo") or "")
        return bool(_APP_NAVEGADOR.search(objetivo) or re.search(r"https?://", objetivo, re.I))
    if nome in {"executar_terminal", "programacao_executar", "code_executar_comando_fundo", "pc_programacao_executar", "processo_ler"}:
        return bool(_ABRIR_NAVEGADOR_POR_COMANDO.search(str(argumentos.get("comando") or argumentos.get("enviar") or "")))
    return False


def bloqueio_navegador_pessoal(nome, argumentos, contexto):
    if not contexto.get("so_navegador_interno") or not _abre_navegador_pessoal(nome, argumentos):
        return None
    if nome == "executar_na_tela" and contexto.get("agente_visual_pedido"):
        # O Vitor pediu o agente visual com todas as letras (ou pelo painel dele).
        return None
    return ResultadoFerramenta(
        texto=("Nesta tarefa, use navegador_interno_abrir, navegador_interno_ler ou "
               "navegador_interno_interagir. Se precisar de login, permissão ou escolha de conta, "
               "abra perguntar_usuario_tarefa com tipo login e peça para o Vitor agir no painel interno."),
        ok=False, mudou=False, erro="navegador_pessoal_na_programacao")


def _executar_estruturado(nome: str, argumentos: dict,
                          contexto: Optional[dict] = None) -> ResultadoFerramenta:
    """
    Roda uma ferramenta e devolve o que aconteceu, com ok/mudou já decididos.

    Erro nunca sobe daqui: se subisse, derrubaria o laço de conversa e a Emily
    emudeceria. O modelo recebe a explicação e decide o que dizer.
    """
    try:
        import modo_demo
        if modo_demo.ativo() and not modo_demo.ferramenta_permitida(nome):
            _log(f"modo demo bloqueou ferramenta real: {nome}")
            return ResultadoFerramenta(
                texto=("Essa ação está bloqueada no Modo Demo porque poderia "
                       "acessar ou alterar o ambiente real. Use apenas recursos "
                       "demonstrativos ou consultas seguras."),
                ok=False, mudou=False, erro="bloqueada_modo_demo")
    except Exception:
        pass
    if os.getenv("EMILY_SANDBOX") == "1" and bloqueada_na_sandbox(nome):
        _log(f"caixa de areia bloqueou ferramenta com efeito externo: {nome}")
        return ResultadoFerramenta(
            texto=("Essa ação está bloqueada na caixa de areia porque mexeria em algo "
                   "fora dela (casa, TV, Discord, GitHub, Oracle, energia do PC). "
                   "Diga que foi bloqueada e siga o teste com o resto."),
            ok=False, mudou=False, erro="bloqueada_sandbox")
    _carregar_cloud_se_preciso(nomes=[nome])
    f = CATALOGO.get(nome)
    if f is None:
        _log(f"modelo pediu ferramenta inexistente: {nome!r}")
        return ResultadoFerramenta(
            texto=f"A ferramenta '{nome}' não existe. Não invente ferramentas.",
            ok=False, mudou=False, erro="ferramenta_inexistente")

    # A quem a Emily deve perguntar quando falta informação.
    #
    # Isso era "o Vitor" fixo no texto, e passou a estar errado quando as
    # ferramentas de Discord entraram: um membro do servidor pede algo vago no
    # chat, a ferramenta reclama do argumento faltando, e a instrução mandava a
    # Emily perguntar ao Vitor — que não está na conversa.
    _GRUPOS_DE_CHAT = ("discord",)
    interlocutor = "quem pediu" if f.grupo in _GRUPOS_DE_CHAT else "o Vitor"

    from perfil_local import recurso_bloqueado
    bloqueio_consentimento = recurso_bloqueado(nome, argumentos)
    if bloqueio_consentimento:
        return ResultadoFerramenta(texto=bloqueio_consentimento, ok=False, mudou=False,
                                   erro="consentimento_local_necessario")
    contexto = dict(contexto or {})
    if bloqueio_navegador := bloqueio_navegador_pessoal(nome, argumentos or {}, contexto):
        return bloqueio_navegador
    if (nome in {"perguntar_usuario_tarefa", "code_perguntar"}
            and contexto.get("permitir_pergunta_interativa") is False):
        return ResultadoFerramenta(
            texto="Responda no chat; este turno não é uma tarefa interativa.",
            ok=False, mudou=False, erro="pergunta_interativa_nao_autorizada")
    tem_politica_de_turno = bool(contexto)
    pedido_explicito = bool(contexto.get("pedido_explicito")) or (
        nome == "executar_na_tela" and bool(contexto.get("agente_visual_pedido")))
    dono_confirmado = bool(contexto.get("dono_confirmado"))
    autonomia_ligada = bool(contexto.get("autonomia_experimental"))

    # Preparar código numa sessão existente não altera a instalação nem executa
    # comandos. A aplicação, publicação, USB e terminal continuam avaliados.
    preparacao_reversivel = False
    if nome in {'programacao_editar', 'programacao_criar', 'programacao_atualizar', 'programacao_resolver'}:
        try:
            import programacao
            programacao.load((argumentos or {}).get('sessao'))
            preparacao_reversivel = True
        except (ValueError, OSError, KeyError, TypeError): pass
    # Diário e rascunho só escrevem nos arquivos de trabalho da Emily
    # (~/.local/share/emily/programacao), nunca no projeto nem no sistema.
    # pedir_permissoes_chat não faz nada sozinho: o próprio cartão é a pergunta.
    if nome in {'programacao_diario', 'programacao_rascunho', 'pedir_permissoes_chat',
                'sessao_longa_iniciar', 'sessao_longa_registrar', 'sessao_longa_encerrar',
                'sessao_longa_retomar'}:
        preparacao_reversivel = True

    # Permissões do dono (permissoes.py, desenho do Codex): regras decidem na
    # hora, sem a chamada de LLM que custava ~4 s por ação. A revisão semântica
    # abaixo fica só para alto risco (mensagem pra fora, Discord, GitHub,
    # nuvem, destrutivas fora de arquivo) e para quem não é o dono.
    liberado = False
    if (tem_politica_de_turno and dono_confirmado and not f.somente_leitura
            and not preparacao_reversivel and not contexto.get("ja_aprovado")):
        import permissoes
        decisao = permissoes.decidir_ferramenta(f, argumentos or {})
        if decisao.acao == permissoes.PERGUNTAR:
            bloqueio = _pedir_aprovacao_ferramenta(f, argumentos or {}, decisao, contexto)
            if bloqueio is not None:
                return bloqueio
            liberado = True
        elif not decisao.revisar and callable(contexto.get("autorizar_pedido")):
            # Só num turno de PEDIDO (o laço passou o autorizador): as regras
            # trocam a revisão por LLM. Iniciativa espontânea, sem autorizador,
            # continua presa à lista de baixo impacto lá embaixo.
            liberado = True

    # Pedidos conversados não precisam caber numa lista de verbos. A avaliação
    # semântica recebe apenas o pedido humano e não substitui os portões abaixo.
    if tem_politica_de_turno and not pedido_explicito and not liberado and not f.somente_leitura and not preparacao_reversivel:
        autorizar = contexto.get("autorizar_pedido")
        if callable(autorizar):
            try:
                pedido_explicito = autorizar(nome, argumentos or {}) is True
            except Exception:
                pedido_explicito = False
            if not pedido_explicito:
                if getattr(autorizar, 'ultima_falha', ''):
                    return ResultadoFerramenta(texto="A consulta de autorização não pôde ser validada pelo serviço de IA. Isso não é uma recusa do usuário nem uma limitação da ferramenta. Confira a conexão e tente validar novamente; nenhuma ação foi executada.", ok=False, mudou=False, erro="validacao_autorizacao_indisponivel")
                diagnostico = dict(getattr(autorizar, 'ultimo_diagnostico', {}) or {})
                diagnostico.update(acao=nome, arquivo=(argumentos or {}).get('arquivo'), sessao=(argumentos or {}).get('sessao'), executada=False)
                return ResultadoFerramenta(texto="A ação proposta não foi autorizada pelo sentido do pedido humano. Diagnóstico: " + json.dumps(diagnostico,ensure_ascii=False), ok=False, mudou=False, erro="pedido_nao_autorizado")
            contexto["pedido_explicito"] = True

    if tem_politica_de_turno and not pedido_explicito and not liberado and not f.somente_leitura and not preparacao_reversivel:
        pode_iniciar = (
            autonomia_ligada
            and dono_confirmado
            and not f.destrutiva
            and iniciativa_espontanea_permitida(nome)
        )
        if not pode_iniciar:
            _log(f"iniciativa bloqueada sem pedido explícito: {nome}")
            return ResultadoFerramenta(
                texto=("Essa ação não pode ser iniciada só por inferência da "
                       "conversa. Responda sem executá-la; se for séria, espere "
                       "um pedido explícito do Vitor."),
                ok=False, mudou=False, erro="iniciativa_nao_autorizada")

    if f.destrutiva and not PERMITIR_DESTRUTIVAS:
        _log(f"bloqueada por ser destrutiva: {nome}")
        return ResultadoFerramenta(
            texto=(f"Essa operação apaga coisas e está desativada nesta sessão. "
                   f"Avise {interlocutor} que isso precisa ser feito à mão."),
            ok=False, mudou=False, erro="destrutiva_bloqueada")

    if os.getenv("EMILY_RUNTIME_CLOUD") == "1":
        from cloud_runtime_client import ferramenta_local_na_nuvem, executar_no_pc
        if not ferramenta_local_na_nuvem(f):
            return executar_no_pc(nome, argumentos, contexto)

    argumentos = argumentos if isinstance(argumentos, dict) else {}
    if (nome == "executar_terminal" and pedido_explicito and dono_confirmado
            and autonomia_ligada):
        # Argumento interno: não aparece no schema que o modelo recebe.
        argumentos = dict(argumentos)
        argumentos["autorizacao_direta"] = True

    # "Faltou" é AUSÊNCIA, não valor falsy.
    #
    # Antes o teste era `not argumentos.get(p)`, e isso tornava impossível passar
    # False ou 0 num argumento obrigatório: `not False` é True, então a camada
    # dizia que o argumento faltava e a ferramenta nunca rodava. Apareceu no
    # definir_modo, em que `ligar=False` é o caso de DESLIGAR o modo — ou seja, a
    # metade "desativar" de todos os modos ficaria morta, com a Emily pedindo ao
    # Vitor um valor que o modelo já tinha mandado certo.
    #
    # String vazia e só-espaço continuam contando como faltando: ali o modelo
    # realmente não preencheu nada.
    def _faltou(valor) -> bool:
        if valor is None:
            return True
        if isinstance(valor, str):
            return not valor.strip()
        return False

    faltando = [p for p in f.obrigatorios
                if p not in argumentos or _faltou(argumentos[p])]
    if faltando:
        return ResultadoFerramenta(
            texto=(f"Faltou o argumento obrigatório {', '.join(faltando)} para "
                   f"'{nome}'. NÃO chute o valor: pergunte a {interlocutor} o que "
                   f"falta, com uma pergunta curta."),
            ok=False, mudou=False, erro="argumento_faltando")

    if os.getenv("EMILY_RUNTIME_CLOUD") != "1":
        from cloud_runtime_client import hospedado_na_oracle, executar_na_oracle
        if hospedado_na_oracle() and f.grupo == "discord":
            return executar_na_oracle(nome, argumentos, contexto)

    instrucao_nova = contexto.get("instrucao_nova")
    if callable(instrucao_nova) and instrucao_nova():
        return ResultadoFerramenta(texto="Esta chamada não iniciou. Reavalie com a nova mensagem.",
                                   ok=False, mudou=False, erro="instrucao_nova")
    argumentos_log = dict(argumentos)
    if nome == "criar_arquivo_txt" and "conteudo" in argumentos_log:
        argumentos_log["conteudo"] = f"<{len(str(argumentos_log['conteudo']))} caracteres>"
    _log(f"executando {nome}({json.dumps(argumentos_log, ensure_ascii=False)})")
    on_reconexao = contexto.get("on_reconexao")
    reconectou = False
    for tentativa in range(3):
        try:
            exec_args = dict(argumentos)
            if nome == "executar_terminal" and contexto.get("cancelar_terminal_evento") is not None:
                exec_args["cancelar_evento"] = contexto["cancelar_terminal_evento"]
            if nome == "executar_terminal":
                exec_args["turno"] = str(contexto.get("turno_id") or "")
                if callable(instrucao_nova):
                    exec_args["interromper_espera"] = instrucao_nova
                aprovar = contexto.get("aprovar")
                if not callable(aprovar) and contexto.get("cartao_aprovacao"):
                    try:
                        import interface_web
                        aprovar = interface_web.pedir_aprovacao
                    except Exception:  # noqa: BLE001
                        aprovar = None
                if callable(aprovar):
                    exec_args["aprovar"] = aprovar
            if nome == "pedir_permissoes_chat":
                aprovar = contexto.get("aprovar")
                if not callable(aprovar) and contexto.get("cartao_aprovacao"):
                    try:
                        import interface_web
                        aprovar = interface_web.pedir_aprovacao
                    except Exception:  # noqa: BLE001
                        aprovar = None
                exec_args["aprovar"] = aprovar
            if nome == "perguntar_usuario_tarefa":
                exec_args["_turno_id"] = str(contexto.get("turno_id") or "")
            if nome == "processo_ler" and callable(instrucao_nova):
                exec_args["interromper_espera"] = instrucao_nova
            if nome in _ACOES_SESSAO_PROGRAMACAO:
                exec_args["_turno_id"] = str(contexto.get("turno_id") or "")
                if nome == "programacao_status":
                    cancelar = contexto.get("cancelar_terminal_evento")
                    if cancelar is not None or callable(instrucao_nova):
                        exec_args["_interromper_espera"] = lambda: (
                            (cancelar is not None and cancelar.is_set())
                            or (callable(instrucao_nova) and instrucao_nova()))
            if nome == "programacao_comentar":
                exec_args["progress"] = contexto.get("on_progresso")
            if nome in ("editar_arquivo", "aplicar_patch", "atualizar_plano",
                        "revisar_mudancas", "restaurar_ponto"):
                exec_args["turno"] = str(contexto.get("turno_id") or "")
            if nome == "atualizar_plano" and callable(contexto.get("on_progresso")):
                exec_args["progresso"] = contexto.get("on_progresso")
            if nome == "aplicar_patch" and dono_confirmado and tem_politica_de_turno:
                exec_args["aprovar_caminhos"] = _aprovador_de_caminhos(contexto)
            if nome == "executar_na_tela" and contexto.get("acompanhar_agente_visual"):
                exec_args["progresso"] = contexto.get("on_progresso")
                exec_args["_acompanhar"] = True
            if nome == "pesquisar_internet":
                # Etapas da pesquisa a fundo aparecem no painel de atividade.
                if callable(contexto.get("on_progresso")):
                    exec_args["progresso"] = contexto.get("on_progresso")
                exec_args["dono"] = bool(contexto.get("dono_confirmado")) or not tem_politica_de_turno
                if contexto.get("turno_id"):
                    exec_args["turno"] = str(contexto["turno_id"])
                if contexto.get("pedido_usuario"):
                    exec_args["pedido"] = str(contexto["pedido_usuario"])
            bruto = f.executar(**exec_args)
            if reconectou and callable(on_reconexao):
                try:
                    on_reconexao(0, 3)
                except Exception:
                    pass
            break
        except TypeError as e:
            # Modelo mandou argumento que a função não aceita.
            _log(f"argumentos incompativeis em {nome}: {e}")
            return ResultadoFerramenta(
                texto=f"Argumentos inválidos para '{nome}': {e}",
                ok=False, mudou=False, erro="TypeError")
        except Exception as e:
            tipo = type(e).__name__.lower()
            transiente = isinstance(e, (TimeoutError, ConnectionError)) or any(
                parte in tipo for parte in ("timeout", "connection", "transport",
                                            "readerror", "remoteprotocol"))
            if f.somente_leitura and transiente and tentativa < 2:
                reconectou = True
                _log(f"consulta {nome} falhou por rede; reconectando "
                     f"({tentativa + 1}/3): {type(e).__name__}")
                if callable(on_reconexao):
                    try:
                        on_reconexao(tentativa + 1, 3)
                    except Exception:
                        pass
                time.sleep(min(2.0, 0.5 * (2 ** tentativa)))
                continue
            _log(f"erro em {nome}: {type(e).__name__}: {e}")
            _log(traceback.format_exc(limit=3))
            if f.somente_leitura and reconectou and callable(on_reconexao):
                try:
                    on_reconexao(-1, 3)
                except Exception:
                    pass
            if not f.somente_leitura:
                # O erro pode ter ocorrido depois do efeito externo (timeout ao
                # receber o ACK, por exemplo). Não repetir automaticamente.
                return ResultadoFerramenta(
                    texto=(f"Resultado incerto de '{nome}': a chamada falhou com "
                           f"{type(e).__name__}. A ação pode ter acontecido. "
                           "Confira o estado com uma ferramenta de leitura antes "
                           "de repetir; se não for possível conferir, pergunte ao usuário."),
                    ok=False, mudou=False, erro="resultado_incerto")
            return ResultadoFerramenta(
                texto=f"A ferramenta '{nome}' falhou: {type(e).__name__}: {e}",
                ok=False, mudou=False, erro=type(e).__name__)

    # A ferramenta já disse o que aconteceu: respeita.
    if isinstance(bruto, ResultadoFerramenta):
        if bruto.ok and bruto.mudou and nome != "desfazer_ultima_acao":
            registravel = iniciativa_espontanea_permitida(nome)
            if registravel:
                _registrar_iniciativa_desfazivel(nome, argumentos)
            elif pedido_explicito:
                _invalidar_iniciativas_anteriores()
        _log(f"{nome} -> ok={bruto.ok} mudou={bruto.mudou} {bruto.texto[:90]}")
        return bruto

    texto = str(bruto) if bruto is not None else "Feito."
    # Devolveu str: o 'mudou' sai da declaração da ferramenta, e a heurística de
    # texto só é consultada pra ferramenta destrutiva — que é onde um "rodei e
    # não fiz" custa caro.
    mudou = not f.somente_leitura
    if mudou and f.destrutiva and parece_recusa_em_texto(texto):
        mudou = False
    if mudou and nome != "desfazer_ultima_acao":
        registravel = iniciativa_espontanea_permitida(nome)
        if registravel:
            _registrar_iniciativa_desfazivel(nome, argumentos)
        elif pedido_explicito:
            _invalidar_iniciativas_anteriores()
    _log(f"{nome} -> {texto[:120]}")
    return ResultadoFerramenta(texto=texto, ok=True, mudou=mudou)


# ═════════════════════════════════════════════════════════════════
# PONTE COM A AUTOMAÇÃO
# ═════════════════════════════════════════════════════════════════

def _automacao(acao: str, **campos) -> str:
    """
    Chama o executor de automação com o dicionário já montado.

    Isso pula de propósito duas coisas: o filtro de palavra-chave e o
    _interpretar_com_llm, que é o prompt estático de 8.178 tokens. O modelo
    já decidiu a ação e extraiu os argumentos no tool call, então reinterpretar
    a frase seria pagar aquele prompt de novo sem ganho nenhum.
    """
    import automacao

    dados = {"acao": acao, "resposta": "Feito."}
    dados.update({k: v for k, v in campos.items() if v not in (None, "")})

    resultado = automacao._executar_acao_por_dict(dados, callback_falar=None)
    if resultado is None:
        return f"A ação '{acao}' não retornou resultado. Pode não ter funcionado."
    return resultado or "Feito."


def _criar_arquivo_local(acao: str, **campos):
    texto = _automacao(acao, **campos)
    if texto.startswith(("Não achei", "Não consegui", "Já existe", "Me diz", "Use só")):
        return recusa(texto)
    return texto


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — APLICATIVOS, JOGOS E JANELAS
# ═════════════════════════════════════════════════════════════════

registrar(Ferramenta(
    nome="abrir_app",
    descricao=(
        "Abre um aplicativo instalado no PC (funciona no Windows E no Linux). "
        "Use para programas comuns como "
        "Discord, Spotify, VS Code, navegador, calculadora. NÃO use se o Vitor "
        "quiser abrir o programa E fazer algo dentro dele: nesse caso use "
        "executar_na_tela. NÃO use se o pedido for sobre SITE/internet "
        "(entrar em site, baixar da web, mod, vídeo online): nesse caso use "
        "abrir_site e as ferramentas *_navegador."
    ),
    propriedades={"nome": {"type": "string", "description": "Nome do aplicativo"}},
    obrigatorios=["nome"],
    aviso="abrir_app",
    executar=lambda nome: _automacao("abrir_app", alvo=nome),
))

registrar(Ferramenta(
    nome="abrir_jogo",
    descricao=(
        "Abre um jogo. Procura na Steam, Epic, GOG e Program Files. Use quando "
        "o Vitor pedir para abrir ou jogar algo que é um jogo."
    ),
    propriedades={"nome": {"type": "string", "description": "Nome do jogo"}},
    obrigatorios=["nome"],
    aviso="abrir_app",
    executar=lambda nome: _automacao("abrir_jogo", alvo=nome),
))

registrar(Ferramenta(
    nome="fechar_app",
    descricao=(
        "Fecha um programa INTEIRO, pelo nome. Use quando o Vitor falar fecha o "
        "Discord, sai do Spotify, mata o Chrome. Pra fechar só a aba do navegador "
        "e deixar ele aberto, é fechar_aba."
    ),
    propriedades={"nome": {
        "type": "string",
        "description": ("Nome do programa como o Vitor falou. Ela resolve nome "
                        "parecido, não precisa ser exato."),
    }},
    obrigatorios=["nome"],
    executar=lambda nome: _automacao("fechar_app", alvo=nome),
))

registrar(Ferramenta(
    nome="minimizar_app",
    descricao=(
        "Manda a janela de um programa pra barra de tarefas, sem fechar nada. Use "
        "quando o Vitor falar minimiza, esconde ou tira da frente."
    ),
    propriedades={"nome": {
        "type": "string",
        "description": "Nome do programa como o Vitor falou",
    }},
    obrigatorios=["nome"],
    executar=lambda nome: _automacao("minimizar_app", alvo=nome),
))

registrar(Ferramenta(
    nome="maximizar_app",
    descricao=(
        "Põe a janela de um programa em tela cheia e traz pra frente. Use quando "
        "o Vitor falar maximiza, aumenta, traz pra frente ou 'deixa em tela "
        "cheia'. Se o programa não estiver aberto, é abrir_app."
    ),
    propriedades={"nome": {
        "type": "string",
        "description": "Nome do programa como o Vitor falou",
    }},
    obrigatorios=["nome"],
    executar=lambda nome: _automacao("maximizar_app", alvo=nome),
))

registrar(Ferramenta(
    nome="fechar_aba",
    descricao=(
        "Fecha SÓ a aba que está na frente no navegador, deixando o navegador "
        "aberto. Use quando o Vitor falar fecha essa aba, fecha isso aí, fecha "
        "essa página. Pra fechar o navegador todo, é fechar_app."
    ),
    propriedades={},
    executar=lambda: _automacao("fechar_aba"),
))

# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — SITES, PASTAS E ARQUIVOS
# ═════════════════════════════════════════════════════════════════

_SITES_CONHECIDOS = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "nexus mods": "https://www.nexusmods.com",
    "nexusmods": "https://www.nexusmods.com",
    "github": "https://github.com",
    "twitch": "https://www.twitch.tv",
    "netflix": "https://www.netflix.com",
    "steam": "https://store.steampowered.com",
    "reddit": "https://www.reddit.com",
    "wikipedia": "https://pt.wikipedia.org",
    "gmail": "https://mail.google.com",
    "whatsapp": "https://web.whatsapp.com",
}


def _abrir_site(site: str):
    """
    No modo bastidor, abre pela extensão na janela escondida (sem tomar a aba
    do Vitor). No modo normal — ou se a extensão não estiver conectada — cai
    no caminho de sempre (automacao, que abre no navegador padrão dele).
    """
    site = (site or "").strip()
    if not site:
        return recusa("Me diz qual site você quer abrir!")
    try:
        import navegador
        if navegador.esta_conectado() and navegador.modo_bastidor_ativo():
            alvo = site.lower().removeprefix("https://").removeprefix("http://").rstrip("/")
            url = _SITES_CONHECIDOS.get(alvo)
            if not url:
                url = next((v for k, v in _SITES_CONHECIDOS.items() if k in alvo), None)
            if not url and "." in site and " " not in site:
                url = site if site.startswith("http") else "https://" + site
            if url:
                r = navegador.enviar_comando_com_id(
                    "abrir_url", timeout=10.0, url=url, bastidor=True)
                if r and r.get("tipo") != "erro":
                    return (f"Abri {url} na janela de bastidor (escondida) do "
                            "navegador — sem tomar a aba dele.")
    except Exception as e:  # noqa: BLE001
        print(f"[FERRAMENTAS] abrir_site via extensão falhou ({e}); "
              "caindo pro caminho normal.")
    return _automacao("abrir_site", alvo=site)


registrar(Ferramenta(
    nome="abrir_site",
    descricao=(
        "Abre um site NOVO no navegador. Se o Vitor disser que a aba já está "
        "aberta, ou pedir pra mexer na página que ele está vendo, NÃO use: "
        "aja nela com elementos_da_pagina e agir_na_pagina. Fora isso, é o "
        "primeiro passo de uma tarefa de web nova "
        "(ex.: 'entra no Nexus Mods e baixa um mod de Elden Ring'): "
        "abra a página aqui e depois encadeie as ferramentas do navegador "
        "(ler_pagina_navegador, extrair_links_da_pagina, "
        "executar_javascript_na_pagina, baixar_arquivo_navegador) até "
        "terminar o que ele pediu. Passe a URL completa quando souber "
        "(ex.: https://www.nexusmods.com/games/eldenring/mods); se o modo "
        "bastidor estiver ligado, a página abre na janela escondida, sem "
        "tomar a aba dele. NÃO use para pesquisar informação: para isso use "
        "pesquisar_internet. Nunca use abrir_pasta/abrir_arquivo/terminal "
        "pra coisa de site."
    ),
    propriedades={"site": {"type": "string", "description": "URL do site (ex.: https://www.nexusmods.com) ou nome conhecido (ex.: 'nexus mods')"}},
    obrigatorios=["site"],
    aviso="abrir_app",
    executar=lambda site: _abrir_site(site),
))

registrar(Ferramenta(
    nome="abrir_pasta",
    descricao=(
        "Abre uma pasta no gerenciador de arquivos (funciona no Windows E no "
        "Linux). Aceita pastas conhecidas "
        "(downloads, documentos, imagens, area de trabalho) ou nome de pasta. "
        "Ela mesma localiza a pasta nos drives, então não precisa saber o "
        "caminho antes. Se o Vitor só quer SABER onde algo está, sem abrir, "
        "use procurar_no_pc. NÃO use se o pedido for sobre SITE/internet "
        "(entrar em site, baixar da web, mod, vídeo online): nesse caso use "
        "abrir_site e as ferramentas *_navegador."
    ),
    propriedades={
        "nome": {"type": "string", "description": "Nome da pasta"},
        "dentro_de": {"type": "string", "description": "Pasta-pai onde procurar, se o Vitor disser"},
        "drive": {"type": "string", "description": "Letra do drive, se o Vitor disser"},
    },
    obrigatorios=["nome"],
    executar=lambda nome, dentro_de=None, drive=None: _automacao(
        "abrir_pasta", alvo=nome, pasta=dentro_de, drive=drive),
))

registrar(Ferramenta(
    nome="abrir_arquivo",
    descricao=(
        "Abre UM arquivo no programa padrão dele (funciona no Windows E no "
        "Linux): documento, PDF, imagem, vídeo, "
        "planilha. Use quando o Vitor nomear um arquivo LOCAL do PC dele pra "
        "abrir. Se ele pedir a "
        "PASTA e não o arquivo, é abrir_pasta; se for um programa, abrir_app; se "
        "ele quiser saber ONDE está sem abrir, é procurar_no_pc. NUNCA use pra "
        "coisa de SITE/internet (baixar da web, mod, vídeo online): use "
        "abrir_site e as ferramentas *_navegador."
    ),
    propriedades={
        "nome": {"type": "string",
                 "description": "Nome do arquivo, com extensão se ele disser"},
        "dentro_de": {
            "type": "string",
            "description": ("Pasta onde procurar. Aceita pasta conhecida "
                            "(downloads, documentos, imagens, area de trabalho) "
                            "ou caminho. Vazio = ela procura."),
        },
    },
    obrigatorios=["nome"],
    executar=lambda nome, dentro_de=None: _automacao(
        "abrir_arquivo", alvo=nome, pasta=dentro_de),
))

from busca_pc import (  # noqa: E402,F401 - movido para busca_pc.py
    _MAX_CANDIDATOS,
    _PROFUNDIDADE_VARREDURA,
    _NOTA_EXATA,
    _SEGUNDOS_MAX_VARREDURA,
    _PASTAS_IGNORADAS,
    _tokens_significativos,
    _pontuar_candidata,
    _todos_os_drives,
    _drives_para_procurar,
    _candidatas_nos_launchers,
    _candidatas_no_drive,
    _procurar_no_pc,
)


registrar(Ferramenta(
    nome="procurar_no_pc",
    descricao=(
        "Descobre ONDE está a pasta de um jogo, programa ou pasta qualquer, e "
        "devolve o caminho completo. Procura na Steam, Epic, GOG, registro do "
        "Windows, Program Files e, se preciso, varre os drives. "
        "Use SEMPRE que o Vitor perguntar onde algo está, disser que não acha "
        "uma pasta, ou pedir pra você achar/localizar/procurar algo no PC. "
        "Esta ferramenta só encontra e informa: não abre nada. Se ele quiser "
        "abrir, chame abrir_pasta depois. "
        "NUNCA use executar_na_tela nem comando_do_pc pra procurar arquivo ou "
        "pasta: eles ficam clicando na tela às cegas e não funcionam pra isso."
    ),
    propriedades={
        "nome": {
            "type": "string",
            "description": "Nome da pasta, jogo ou programa a procurar",
        },
        "drive": {
            "type": "string",
            "description": (
                "Só preencha se o Vitor disser explicitamente ONDE está "
                "(ex: 'h', 'nvme'). É apenas uma dica de onde começar; a busca "
                "continua nos outros drives se não achar. Não chute o drive a "
                "partir de onde ele disse que NÃO está — deixe vazio."
            ),
        },
    },
    obrigatorios=["nome"],
    aviso="abrir_app",
    executar=_procurar_no_pc,
))

registrar(Ferramenta(
    nome="criar_pasta",
    descricao=(
        "Cria uma pasta nova e vazia. Use quando o Vitor pedir pra criar, fazer "
        "ou abrir espaço pra uma pasta. O resultado traz o caminho completo "
        "da pasta criada; use esse caminho nas próximas ferramentas. "
        "NÃO use pra ABRIR pasta que já existe "
        "(abrir_pasta) nem pra descobrir onde uma pasta está (procurar_no_pc)."
    ),
    propriedades={
        "nome": {"type": "string", "description": "Nome da pasta nova, só o nome"},
        "dentro_de": {
            "type": "string",
            "description": ("Onde criar. Aceita pasta conhecida (downloads, "
                            "documentos, imagens, area de trabalho) ou caminho "
                            "completo. Vazio = área de trabalho, ou pasta pessoal se indisponível."),
        },
    },
    obrigatorios=["nome"],
    executar=lambda nome, dentro_de=None: _criar_arquivo_local(
        "criar_pasta", nome=nome, pasta=dentro_de),
))

registrar(Ferramenta(
    nome="criar_arquivo_txt",
    descricao=(
        "Cria um arquivo de texto (.txt) novo no PC do Vitor. Use "
        "quando ele pedir pra criar um txt, um arquivo de texto, um bloco de "
        "notas. Pode criar o arquivo já com o conteúdo pedido. Informe onde "
        "criar (área de trabalho, downloads, documentos, uma pasta existente) "
        "e o nome. Se também pediu uma pasta nova, use criar_pasta primeiro "
        "e passe o caminho completo devolvido em dentro_de. "
        "Não use o terminal para esta tarefa."
    ),
    propriedades={
        "nome": {"type": "string", "description": "Nome do arquivo, com ou sem .txt"},
        "dentro_de": {
            "type": "string",
            "description": ("Onde criar. Aceita pasta conhecida (downloads, "
                            "documentos, imagens, area de trabalho) ou caminho "
                            "completo. Vazio = área de trabalho, ou pasta pessoal se indisponível."),
        },
        "conteudo": {
            "type": "string",
            "description": "Texto completo a colocar no arquivo. Vazio cria um TXT vazio.",
        },
    },
    obrigatorios=["nome"],
    executar=lambda nome, dentro_de=None, conteudo="": _criar_arquivo_local(
        "criar_arquivo_txt", nome=nome, pasta=dentro_de, conteudo=conteudo),
))

registrar(Ferramenta(
    nome="mover_arquivo",
    descricao=(
        "Move um arquivo de uma pasta pra outra: ele SAI do lugar antigo. Use "
        "quando o Vitor falar mover, jogar pra, tirar daqui e pôr lá, ou "
        "organizar. Se ele quiser manter o original onde está, é copiar_arquivo."
    ),
    propriedades={
        "arquivo": {"type": "string",
                    "description": "Nome do arquivo, com extensão se souber"},
        "origem": {
            "type": "string",
            "description": ("Pasta de onde tirar. Deixe vazio se não souber: ela "
                            "procura o arquivo."),
        },
        "destino": {
            "type": "string",
            "description": ("Pasta pra onde levar. Aceita pasta conhecida "
                            "(downloads, documentos, imagens, area de trabalho) "
                            "ou caminho completo."),
        },
    },
    obrigatorios=["arquivo", "destino"],
    destrutiva=True,
    executar=lambda arquivo, destino, origem=None: _automacao(
        "mover_arquivo", alvo=arquivo, destino=destino, origem=origem),
))

registrar(Ferramenta(
    nome="copiar_arquivo",
    descricao=(
        "Copia um arquivo pra outra pasta, deixando o original onde está. Use "
        "quando o Vitor falar copiar, duplicar ou 'faz uma cópia'. Se ele falar "
        "mover, tirar de um lugar e pôr no outro, é mover_arquivo — o original "
        "deixa de existir no lugar antigo, e a diferença importa pra ele."
    ),
    propriedades={
        "arquivo": {"type": "string",
                    "description": "Nome do arquivo, com extensão se souber"},
        "origem": {
            "type": "string",
            "description": ("Pasta de onde copiar. Deixe vazio se não souber: "
                            "ela procura o arquivo."),
        },
        "destino": {
            "type": "string",
            "description": ("Pasta pra onde copiar. Aceita pasta conhecida "
                            "(downloads, documentos, imagens, area de trabalho) "
                            "ou caminho completo."),
        },
    },
    obrigatorios=["arquivo", "destino"],
    executar=lambda arquivo, destino, origem=None: _automacao(
        "copiar_arquivo", alvo=arquivo, destino=destino, origem=origem),
))

registrar(Ferramenta(
    nome="renomear_arquivo",
    descricao=(
        "Troca o nome de um arquivo, deixando ele na mesma pasta. Use quando o "
        "Vitor pedir pra renomear ou trocar o nome. NÃO use pra mover de pasta "
        "(mover_arquivo)."
    ),
    propriedades={
        "arquivo": {"type": "string",
                    "description": "Nome atual do arquivo, com extensão se souber"},
        "novo_nome": {"type": "string",
                      "description": "Nome novo. Mantenha a extensão original"},
        "dentro_de": {
            "type": "string",
            "description": ("Pasta onde o arquivo está. Aceita pasta conhecida "
                            "(downloads, documentos, area de trabalho) ou caminho. "
                            "Deixe vazio se não souber: ela procura."),
        },
    },
    obrigatorios=["arquivo", "novo_nome"],
    destrutiva=True,
    executar=lambda arquivo, novo_nome, dentro_de=None: _automacao(
        "renomear_arquivo", alvo=arquivo, novo_nome=novo_nome, pasta=dentro_de),
))

registrar(Ferramenta(
    nome="deletar_arquivo",
    descricao=(
        "Apaga um arquivo. Use somente quando o Vitor pedir claramente para "
        "deletar. Existe desfazer, mas não use por conta própria."
    ),
    propriedades={
        "arquivo": {"type": "string",
                    "description": ("Nome do arquivo a apagar, com extensão. "
                                    "Nunca chute: se ele não disse qual, "
                                    "pergunte.")},
        "dentro_de": {
            "type": "string",
            "description": ("Pasta onde o arquivo está. Aceita pasta conhecida "
                            "(downloads, documentos, area de trabalho) ou "
                            "caminho. Vazio = ela procura."),
        },
    },
    obrigatorios=["arquivo"],
    destrutiva=True,
    executar=lambda arquivo, dentro_de=None: _automacao(
        "deletar_arquivo", alvo=arquivo, pasta=dentro_de),
))

registrar(Ferramenta(
    nome="extrair_arquivo",
    descricao=(
        "Descompacta um zip, rar ou 7z, criando uma pasta com o conteúdo. Use "
        "quando o Vitor falar extrair, descompactar, abrir o zip ou 'tira isso "
        "de dentro do rar'."
    ),
    propriedades={
        "arquivo": {"type": "string",
                    "description": "Nome do compactado, ex: 'modpack.zip'"},
        "dentro_de": {
            "type": "string",
            "description": ("Pasta onde o compactado está. Vazio = ela procura, "
                            "começando pelos downloads."),
        },
    },
    obrigatorios=["arquivo"],
    executar=lambda arquivo, dentro_de=None: _automacao(
        "extrair_arquivo", alvo=arquivo, pasta=dentro_de),
))

def _desfazer() -> str:
    iniciativa = _desfazer_iniciativa_recente()
    if iniciativa:
        return iniciativa
    import automacao
    r = automacao.desfazer_ultima_acao()
    return r or "Não tinha nada pra desfazer."


registrar(Ferramenta(
    nome="desfazer_ultima_acao",
    descricao=(
        "Desfaz a última ação reversível registrada: uma ação simples sua "
        "(como abrir app/jogo ou iniciar música) ou uma operação de arquivo/pasta "
        "(mover, copiar, renomear, deletar, extrair). Use quando o Vitor disser "
        "que foi errado, pedir pra desfazer, ou reclamar do último resultado."
    ),
    propriedades={},
    executar=_desfazer,
))


def _comando_legado(pedido: str) -> str:
    """
    Escotilha de escape para tudo que a Emily já sabia fazer e que ainda não
    tem ferramenta própria.

    Isso existe por um motivo concreto: o main.py agora desvia pro tool calling
    ANTES de chegar no automacao.executar_comando. Sem esta ferramenta, tudo
    que só existia no caminho de palavra-chave — speedruns, modos
    configuráveis, operações em arquivos selecionados no explorador, instalar
    jogo da Steam, entrar em call do Discord — ficaria inacessível.

    Aqui vale pagar o _interpretar_com_llm (o prompt grande), porque é o preço
    de reusar 38 ações já testadas em vez de reescrever cada uma como
    ferramenta separada.
    """
    import automacao
    import voz

    # Freio: a escotilha NÃO pode virar porta de entrada do agente visual.
    #
    # O prompt de interpretação do automacao manda usar agente_ui quando ouve
    # "acha", "procura", "navega", "resolve isso". Então comando_do_pc("Procurar
    # a pasta do Elden Ring") escalava pro agente visual, que abria a busca do
    # Windows e ficava clicando às cegas por até 50 passos, enquanto esta
    # ferramenta devolvia "Vou lá resolver" — ou seja, o modelo recebia um
    # resultado que não dizia nada e a tarefa nunca terminava.
    #
    # Agora interpreta primeiro, e se o destino for o agente visual, recusa e
    # diz qual ferramenta usar. O agente visual continua acessível, mas só
    # quando o modelo pedir explicitamente por executar_na_tela.
    try:
        interpretado = automacao._interpretar_com_llm(pedido)
    except Exception as e:
        _log(f"interpretação do comando legado falhou: {e}")
        interpretado = None

    if interpretado and interpretado.get("acao") == "agente_ui":
        _log(f"recusando escalada pro agente visual: {pedido!r}")
        return (
            "Esse pedido caiu no controle visual da tela, que é lento e pouco "
            "confiável. Escolha uma ferramenta específica: para achar onde algo "
            "está no PC use procurar_no_pc; para abrir pasta, arquivo, app, jogo "
            "ou site use a ferramenta de abrir correspondente; para mexer em "
            "arquivo use mover/copiar/renomear/extrair. Só use executar_na_tela "
            "se realmente for preciso clicar e digitar numa interface."
        )

    if interpretado and interpretado.get("acao") not in (None, "nenhuma"):
        resultado = automacao._executar_acao_por_dict(
            interpretado, callback_falar=voz.falar)
        if resultado is None:
            return ("A ação não retornou resultado. Pode não ter funcionado; "
                    "não afirme ao Vitor que deu certo.")
        return resultado or "Feito."

    # Interpretação não reconheceu nada: tenta o caminho completo, que ainda
    # cobre o filtro de palavra-chave.
    resultado = automacao.executar_comando(pedido, callback_falar=voz.falar)
    if resultado is None:
        return ("Não reconheci esse comando no sistema de automação. "
                "Diga ao Vitor que não entendeu o que ele quis.")
    return resultado or "Feito."


registrar(Ferramenta(
    nome="comando_do_pc",
    descricao=(
        "Executa um comando no PC que não tem ferramenta específica na sua "
        "lista. Passe a frase do Vitor quase como ele falou. Use para: "
        "speedruns e macros gravadas (listar, iniciar, pausar, parar), modos "
        "configuráveis (criar, listar, ativar, deletar um modo como 'modo "
        "gameplay'), operações em arquivos SELECIONADOS no explorador (mover, "
        "copiar, deletar, renomear, extrair os selecionados), operações em "
        "pastas inteiras, criar arquivo de texto, instalar ou desinstalar jogo "
        "da Steam, entrar ou sair de call do Discord, controlar o navegador, "
        "extrair um download recém-baixado. "
        "Só use se nenhuma ferramenta específica servir."
    ),
    propriedades={
        "pedido": {
            "type": "string",
            "description": "A frase do Vitor descrevendo o que fazer, em português",
        }
    },
    obrigatorios=["pedido"],
    aviso="abrir_app",
    executar=_comando_legado,
))


registrar(Ferramenta(
    nome="organizar_downloads",
    descricao=(
        "Arruma a pasta de downloads movendo cada arquivo pra uma subpasta por "
        "tipo (imagens, documentos, instaladores, compactados). Use quando o "
        "Vitor pedir pra organizar ou arrumar os downloads. Mexe em VÁRIOS "
        "arquivos de uma vez: não chame por conta própria."
    ),
    propriedades={},
    destrutiva=True,
    executar=lambda: _automacao("organizar_downloads"),
))


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — ESPAÇO EM DISCO
#
# Varredura de disco e limpeza. A análise é só leitura e devolve o mapa do que
# está pesando, inclusive o espaço que o Windows esconde. A limpeza é
# destrutiva e, por padrão, só faz PRÉVIA (ver disco.py).
# ═════════════════════════════════════════════════════════════════

def _analisar_disco(drive: str = "C") -> str:
    import disco
    return disco.analisar(drive)


def _limpar_disco(confirmar: bool = False) -> str:
    import disco
    r = disco.limpar(confirmar=bool(confirmar))
    # Prévia é consulta (não mudou nada); limpeza de verdade mudou o mundo.
    return consulta(r) if not confirmar else r


registrar(Ferramenta(
    nome="analisar_disco",
    grupo="geral",
    somente_leitura=True,
    descricao=(
        "Varre um drive inteiro e diz PRECISAMENTE o que está enchendo o "
        "espaço: o panorama por pasta de cima, as pastas que concentram espaço "
        "(o ponto exato, fundo na árvore), os maiores arquivos, e os arquivos "
        "de sistema (hibernação, memória virtual). Não pula arquivo oculto e "
        "fecha a conta contra o espaço usado real, apontando o que o Windows "
        "reserva e esconde (pontos de restauração, cópias de sombra). "
        "Use quando o Vitor perguntar o que está ocupando o disco, disser que "
        "está cheio/sem espaço, ou pedir pra analisar o armazenamento. É só "
        "leitura: não apaga nada. Pode demorar em disco grande."
    ),
    propriedades={
        "drive": {
            "type": "string",
            "description": ("Letra do drive a analisar (C, D, ...). Vazio = C, "
                            "que é o disco do sistema."),
        },
    },
    obrigatorios=[],
    aviso="analisando_disco",
    executar=_analisar_disco,
))

registrar(Ferramenta(
    nome="limpar_disco",
    grupo="geral",
    destrutiva=True,
    descricao=(
        "Libera espaço apagando o que é SEGURO: os temporários (do usuário e do "
        "Windows) e a lixeira. Com confirmar=false (padrão) só faz a PRÉVIA — "
        "diz quanto dá pra liberar sem apagar nada. Com confirmar=true, apaga "
        "de verdade. Use depois do analisar_disco, e sempre faça a prévia "
        "primeiro pra o Vitor decidir. NÃO mexe em pontos de restauração, "
        "WinSxS nem arquivo de sistema — isso exige admin e ela não faz sozinha."
    ),
    propriedades={
        "confirmar": {
            "type": "boolean",
            "description": ("false (ou vazio) = só a prévia do quanto dá pra "
                            "liberar. true = apaga de verdade. Só mande true "
                            "depois que o Vitor confirmar que quer limpar."),
        },
    },
    obrigatorios=[],
    aviso_dinamico=lambda a: "limpando_disco" if a.get("confirmar") else "",
    executar=_limpar_disco,
))


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — TERMINAL
#
# A ferramenta universal: quando nenhum catálogo específico cobre o pedido,
# a Emily resolve por PowerShell. A segurança NÃO é julgamento do modelo — é
# classificação local por regex em terminal.py, com três destinos (livre /
# confirmar / bloqueado). Ver o cabeçalho de terminal.py.
# ═════════════════════════════════════════════════════════════════

def _executar_terminal(comando: str, confirmado: bool = False, entrada: str = "",
                       autorizacao_direta: bool = False, cancelar_evento=None, aprovar=None,
                       esperar_ms=None, interativo: bool = False, pasta: str = "",
                       turno: str = "", interromper_espera=None):
    import terminal
    ao_resultado = None
    if turno:
        import trabalho_codigo
        from programacao_ambiente import pasta_local
        try:
            pasta = str(pasta_local(pasta)) if pasta else ""
            ao_resultado = trabalho_codigo.observar_verificacao(turno, comando, pasta)
        except (ValueError, OSError) as exc:
            return recusa(str(exc))
    texto, ok = terminal.executar(
        comando, confirmado=confirmado, entrada=entrada,
        autorizacao_direta=autorizacao_direta,
        **({"pasta": pasta} if pasta else {}),
        **({"ao_resultado": ao_resultado} if ao_resultado is not None else {}),
        **({"interromper_espera": interromper_espera} if interromper_espera else {}),
        **({"esperar_ms": esperar_ms} if esperar_ms is not None else {}),
        **({"interativo": True} if interativo else {}),
        **({"cancelar_evento": cancelar_evento} if cancelar_evento is not None else {}),
        **({"aprovar": aprovar} if aprovar is not None else {}))
    # Recusa ou falha NÃO mudou o mundo e precisa voltar como não-feito —
    # se fosse consulta(), a máquina de promessa contaria bloqueio como
    # tarefa cumprida.
    if not ok:
        if texto == terminal.MSG_REAVALIAR:
            return ResultadoFerramenta(texto=texto, ok=False, mudou=False, erro="instrucao_nova")
        return recusa(texto)
    if turno and ao_resultado is None and texto.startswith("Código de saída: 0\n"):
        orientacao = trabalho_codigo.orientacao_verificacao_composta(turno, comando)
        if orientacao:
            return consulta(texto + orientacao)
    return consulta(texto) if ao_resultado is not None else texto


registrar(Ferramenta(
    nome="executar_terminal",
    # Literal e não GRUPO_PADRAO: a constante é definida no fim do arquivo,
    # depois deste ponto do módulo.
    grupo="geral",
    descricao=(
        "Executa um comando no terminal do PC do Vitor (Bash no Linux, "
        "PowerShell no Windows: veja <ambiente>) e devolve código de saída, "
        "tempo e saída (começo e fim, se for longa). Use quando o pedido puder ser "
        "concluído INTEIRO por comando e não houver ferramenta própria: instalar "
        "pacote sem assistente gráfico, serviços, informação do sistema, arquivos "
        "em lote, scripts, checagens técnicas. Para configurar algo dentro de um "
        "programa ou atravessar instalador gráfico, prefira executar_na_tela. "
        "Prefira flags que evitem perguntas (dnf -y); senão responda em 'entrada' "
        "(nunca senha). Comandos que instalam, desinstalam, matam processo, mexem "
        "em serviço ou apagam podem voltar barrados: explique ao Vitor e só repita "
        "o MESMO comando com confirmado=true depois do sim dele (com autonomia "
        "experimental ligada e pedido explícito, o executor já libera). "
        "Irreversíveis (formatar, boot, registro) são sempre bloqueados: não tente "
        "variações. Não invente comando, pacote ou flag; sem certeza, use "
        "descobrir_comando antes. Se o comando passar de esperar_ms (padrão 10 s), "
        "ele continua em segundo plano e volta um sessao_id: acompanhe com "
        "processo_ler. Travou e ele quer parar: cancelar_terminal."
    ),
    propriedades={
        "comando": {
            "type": "string",
            "description": ("O comando completo, pronto pra rodar, na sintaxe "
                            "do sistema (PowerShell no Windows, Bash no Linux). "
                            "Não use placeholder nem '...' — escreva tudo."),
        },
        "pasta": {
            "type": "string",
            "description": "Pasta de trabalho absoluta deste comando. Cada chamada inicia um shell novo.",
        },
        "confirmado": {
            "type": "boolean",
            "description": ("Só mande true depois que o Vitor confirmar "
                            "explicitamente a segunda chamada do MESMO comando "
                            "que foi barrado. Nunca na primeira tentativa."),
        },
        "entrada": {
            "type": "string",
            "description": ("Resposta pra um programa que pergunta via stdin "
                            "(ex.: 'S', 'N'). Nunca coloque senha aqui. Deixe vazio na maioria "
                            "das vezes."),
        },
        "esperar_ms": {
            "type": "integer",
            "description": ("Quanto esperar antes de devolver (250 a 30000; padrão 10000). "
                            "Build, download ou servidor: deixe o padrão e acompanhe com processo_ler."),
        },
        "interativo": {
            "type": "boolean",
            "description": ("Roda num terminal de verdade (PTY), para programa que exige um: "
                            "menu de instalador, ssh pedindo confirmação, REPL, top. Responda com "
                            "processo_ler (enviar texto ou teclas: enter, cima, baixo, tab, ctrl-c)."),
        },
    },
    obrigatorios=["comando"],
    aviso="executando_terminal",
    executar=_executar_terminal,
))


registrar(Ferramenta(
    nome="cancelar_terminal",
    grupo="geral",
    somente_leitura=False,
    descricao=(
        "Interrompe à força o comando que está travado no terminal agora. Use "
        "quando o Vitor disser que cansou de esperar, que quer parar, que tá "
        "travado, ou quando você souber que o comando não vai terminar. Não faz "
        "nada se não tem comando rodando."
    ),
    propriedades={},
    aviso="cancelando_terminal",
    executar=lambda: _terminal_cancelar(),
))


def _inspecionar_projeto(caminho: str):
    from programacao_ambiente import inspecionar_projeto
    try:
        dados = inspecionar_projeto(caminho)
    except (ValueError, OSError, RuntimeError) as exc:
        return recusa(str(exc))
    return consulta(json.dumps(dados, ensure_ascii=False))


registrar(Ferramenta(
    nome="inspecionar_projeto",
    grupo="geral",
    somente_leitura=True,
    descricao=("Mapeia uma pasta ou arquivo de código no PC antes de editar: raiz, shell, "
               "arquivos e subpastas, Git, ferramentas disponíveis e guias AGENTS.md. "
               "Use ler_arquivo para os manifestos ou guias longos. Não executa nem instala "
               "dependências do projeto."),
    propriedades={"caminho": {"type": "string", "description": "Caminho completo de uma pasta ou arquivo."}},
    obrigatorios=["caminho"],
    aviso="",
    executar=_inspecionar_projeto,
))


def _buscar_no_projeto(pasta: str, texto: str, padrao: str = "", distinguir_maiusculas=False,
                       inicio=0, limite=30):
    from programacao_ambiente import buscar_no_projeto
    try:
        dados = buscar_no_projeto(pasta, texto, padrao, distinguir_maiusculas, inicio, limite)
    except (ValueError, OSError, TypeError, RuntimeError) as exc:
        return recusa(str(exc))
    return consulta(json.dumps(dados, ensure_ascii=False))


registrar(Ferramenta(
    nome="buscar_no_projeto", grupo="geral", somente_leitura=True, paralelizavel=True,
    descricao=("Busca texto literal no projeto local e retorna arquivo, linha e trecho. "
               "Use ler_arquivo para o contexto. Respeita os ignorados do Git quando disponível. "
               "Para continuar, passe proximo em inicio."),
    propriedades={
        "pasta": {"type": "string", "description": "Caminho absoluto da pasta ou subpasta."},
        "texto": {"type": "string", "description": "Texto literal a encontrar."},
        "padrao": {"type": "string", "description": "Filtro opcional, como *.py ou src/*.js."},
        "distinguir_maiusculas": {"type": "boolean"},
        "inicio": {"type": "integer"},
        "limite": {"type": "integer"},
    },
    obrigatorios=["pasta", "texto"], aviso="", executar=_buscar_no_projeto,
))


def _ler_arquivo(caminho: str, inicio: int = 1, linhas: int = 2000):
    import edicao_arquivos
    try:
        return consulta(edicao_arquivos.ler(caminho, inicio, linhas))
    except (edicao_arquivos.ErroEdicao, OSError) as e:
        return recusa(str(e))


def _pontos_antes_de_editar(caminhos, turno: str) -> dict:
    import pontos_restauracao
    return {
        c: (pontos_restauracao.garantir(c, turno or "sem-turno"),
            str((pontos_restauracao.raiz_git(c) or Path(c).parent).resolve()))
        for c in caminhos
    }


def _registrar_edicao_feita(pontos: dict, turno: str) -> str:
    import pontos_restauracao
    import trabalho_codigo
    avisos = []
    for caminho, (ident, raiz) in pontos.items():
        trabalho_codigo.registrar_edicao(turno or "sem-turno", [caminho], ident, raiz)
        if ident is None and pontos_restauracao.ativo():
            avisos.append(str(caminho))
    return ("" if not avisos else
            " (não consegui criar ponto de restauração para: " + ", ".join(avisos) + ")")


def _editar_arquivo(caminho: str, buscar: str, substituir: str = "", todas: bool = False,
                    turno: str = ""):
    import edicao_arquivos
    try:
        def antes_de_gravar(alvo):
            pontos.update(_pontos_antes_de_editar([alvo], turno))

        pontos = {}
        texto = edicao_arquivos.editar(caminho, buscar, substituir, todas,
                                       antes_de_gravar=antes_de_gravar)
        if not pontos:
            return consulta(texto)
        return texto + _registrar_edicao_feita(pontos, turno)
    except (edicao_arquivos.ErroEdicao, OSError) as e:
        return recusa(str(e))


def _aplicar_patch(patch: str, pasta: str = "", turno: str = "", aprovar_caminhos=None):
    import patch_arquivos
    pontos = {}

    def verificar(caminhos):
        if callable(aprovar_caminhos):
            aprovar_caminhos(caminhos)   # levanta PermissionError se negado
        pontos.update(_pontos_antes_de_editar(caminhos, turno))

    try:
        texto = patch_arquivos.aplicar(patch, pasta, verificar=verificar)
        if not pontos:
            return consulta(texto)
        return texto + _registrar_edicao_feita(pontos, turno)
    except PermissionError as e:
        return recusa(str(e))
    except (patch_arquivos.ErroPatch, OSError) as e:
        return recusa(f"Nada foi alterado. {e}")


registrar(Ferramenta(
    nome="aplicar_patch",
    grupo="geral",
    descricao=(
        "Muda VÁRIOS arquivos de uma vez, tudo ou nada (refatoração, renomear, mover, "
        "criar e apagar juntos). Se um trecho não for achado, nada é gravado. Formato "
        "(o mesmo do Codex):\n*** Begin Patch\n*** Update File: caminho\n@@ linha de contexto "
        "(opcional)\n linha que fica\n-linha que sai\n+linha que entra\n*** Add File: novo.py\n"
        "+conteúdo\n*** Delete File: velho.py\n*** End Patch\nUse '*** Move to: novo' logo "
        "depois do Update File para renomear. Toda linha de trecho começa com espaço, - ou +; "
        "inclua 2-3 linhas de contexto em volta de cada mudança. Caminhos relativos à 'pasta'."
    ),
    propriedades={
        "patch": {"type": "string", "description": "O patch inteiro, de *** Begin Patch a *** End Patch."},
        "pasta": {"type": "string", "description": "Raiz do projeto para os caminhos relativos (caminho completo)."},
    },
    obrigatorios=["patch"],
    aviso="",
    executar=lambda patch, pasta="", turno="", aprovar_caminhos=None:
        _aplicar_patch(patch, pasta, turno, aprovar_caminhos),
))


def _atualizar_plano(plano, explicacao: str = "", turno: str = "", progresso=None):
    import trabalho_codigo
    texto = trabalho_codigo.atualizar_plano(turno or "sem-turno", plano, explicacao)
    if callable(progresso):
        try:
            progresso("plano", {"passos": trabalho_codigo.turno(turno or "sem-turno").plano,
                                "explicacao": explicacao[:300]})
        except Exception:  # noqa: BLE001
            pass
    return consulta(texto)


registrar(Ferramenta(
    nome="atualizar_plano",
    grupo="geral",
    somente_leitura=True,
    descricao=(
        "Mostra e acompanha o plano de uma tarefa com várias etapas (refatoração, feature, "
        "bug difícil). Mande a lista INTEIRA a cada atualização, com um passo em_andamento "
        "por vez. Não use em tarefa simples de um passo."
    ),
    propriedades={
        "plano": {"type": "array", "items": {"type": "object", "properties": {
            "passo": {"type": "string"},
            "estado": {"type": "string", "enum": ["pendente", "em_andamento", "concluido"]}},
            "required": ["passo", "estado"]}},
        "explicacao": {"type": "string", "description": "Por que o plano mudou (quando mudar)."},
    },
    obrigatorios=["plano"],
    aviso="",
    executar=lambda plano, explicacao="", turno="", progresso=None:
        _atualizar_plano(plano, explicacao, turno, progresso),
))


def _revisar_mudancas(pasta: str = "", turno: str = ""):
    import pontos_restauracao
    import trabalho_codigo
    t = trabalho_codigo.turno(turno or "sem-turno")
    pontos = dict(t.pontos)
    if pasta:
        raiz = str((pontos_restauracao.raiz_git(pasta) or Path(pasta).expanduser()).resolve())
        pontos = {r: i for r, i in pontos.items() if r == raiz}
    if not pontos:
        return recusa("Ainda não há ponto de restauração neste pedido: nada foi editado pelas "
                      "ferramentas de arquivo. Para ver mudanças do git, use executar_terminal com git diff.")
    partes = []
    for raiz, ident in pontos.items():
        texto = pontos_restauracao.diff(ident, raiz)
        if texto.startswith("Não achei o ponto"):
            return recusa(texto + " Use git diff na pasta para inspecionar as alterações.")
        partes.append(f"== {raiz} (desde o ponto {ident}) ==\n{texto}")
    trabalho_codigo.registrar_revisao(turno or "sem-turno", pontos)
    return consulta("\n\n".join(partes) + "\n\nConfira se o diff faz só o que foi pedido, "
                    "sem sobra de depuração, e se nada ficou pela metade.")


registrar(Ferramenta(
    nome="revisar_mudancas",
    grupo="geral",
    somente_leitura=True,
    descricao=("Mostra o diff de tudo que você mudou neste pedido, desde o ponto de restauração. "
               "Use antes de concluir um trabalho de programação."),
    propriedades={"pasta": {"type": "string", "description": "Opcional: só esta pasta/projeto."}},
    obrigatorios=[],
    executar=lambda pasta="", turno="": _revisar_mudancas(pasta, turno),
))


def _restaurar_ponto(ponto: str = "", pasta: str = "", listar: bool = False, turno: str = ""):
    import pontos_restauracao
    import trabalho_codigo
    if listar or not ponto:
        pontos = pontos_restauracao.listar(pasta or None)[:15]
        if not pontos:
            return consulta("Não há pontos de restauração guardados.")
        return consulta("Pontos (mais recente primeiro):\n" + "\n".join(
            f"- {p['id']} · {p['raiz']} · {p['motivo']}" for p in pontos))
    try:
        r = pontos_restauracao.restaurar(ponto, pasta or None)
    except (ValueError, OSError, RuntimeError) as e:
        return recusa(str(e))
    trabalho_codigo.restaurar_ponto_local(turno or "sem-turno", ponto)
    return (f"Voltei ao ponto {ponto}: {len(r['arquivos'])} arquivo(s) restaurado(s)."
            + (f" O estado de antes da restauração ficou guardado no ponto {r['ponto_do_estado_anterior']}."
               if r.get("ponto_do_estado_anterior") else ""))


registrar(Ferramenta(
    nome="restaurar_ponto",
    grupo="geral",
    destrutiva=True,
    descricao=("Volta uma pasta de projeto ao ponto de restauração tirado antes das edições "
               "(desfaz uma refatoração inteira). listar=true mostra os pontos. Restaurar também "
               "guarda o estado atual antes, então pode ser desfeito."),
    propriedades={"ponto": {"type": "string"}, "pasta": {"type": "string"},
                  "listar": {"type": "boolean"}},
    obrigatorios=[],
    executar=lambda ponto="", pasta="", listar=False, turno="": _restaurar_ponto(ponto, pasta, listar, turno),
))


registrar(Ferramenta(
    nome="ler_arquivo",
    grupo="geral",
    somente_leitura=True,
    paralelizavel=True,
    descricao=(
        "Lê um arquivo de texto do PC (código, config, log, txt) com as linhas "
        "numeradas, até 2000 por vez. Use antes de editar_arquivo. Para achar o "
        "arquivo, use procurar_no_pc ou o terminal (rg --files, rg 'texto')."
    ),
    propriedades={
        "caminho": {"type": "string", "description": "Caminho completo (/ ou ~)."},
        "inicio": {"type": "integer", "description": "Primeira linha (padrão 1)."},
        "linhas": {"type": "integer", "description": "Quantas linhas (máx. 2000)."},
    },
    obrigatorios=["caminho"],
    executar=lambda caminho, inicio=1, linhas=2000: _ler_arquivo(caminho, inicio, linhas),
))


def _ler_arquivos(trechos):
    import saida_ferramentas
    if not isinstance(trechos, list) or not 1 <= len(trechos) <= 6:
        return recusa("Informe de um a seis trechos de arquivos de texto.")
    resultados = []
    for trecho in trechos:
        if not isinstance(trecho, dict) or not isinstance(trecho.get("caminho"), str):
            resultados.append({"ok": False, "texto": "Trecho sem caminho de arquivo."})
            continue
        caminho = trecho["caminho"]
        try:
            inicio = max(1, int(trecho.get("inicio", 1)))
            linhas = max(1, min(200, int(trecho.get("linhas", 100))))
            leitura = _ler_arquivo(caminho, inicio, linhas)
        except (TypeError, ValueError, OverflowError):
            leitura = recusa("Informe o início e o número de linhas como inteiros.")
        texto = saida_ferramentas.truncar_meio(leitura.texto, 600)
        resultados.append({"caminho": caminho, "ok": leitura.ok, "texto": texto})
    return consulta(json.dumps({"trechos": resultados}, ensure_ascii=False)) if any(
        resultado["ok"] for resultado in resultados) else recusa(json.dumps({"trechos": resultados}, ensure_ascii=False))


registrar(Ferramenta(
    nome="ler_arquivos", grupo="geral", somente_leitura=True, paralelizavel=True,
    descricao=("Lê até 6 trechos independentes em uma chamada, na ordem pedida. "
               "Cada resultado inclui linhas numeradas ou o erro daquele arquivo. "
               "Se faltar contexto, peça um intervalo mais estreito com ler_arquivo."),
    propriedades={"trechos": {"type": "array", "minItems": 1, "maxItems": 6, "items": {
        "type": "object", "properties": {
            "caminho": {"type": "string"},
            "inicio": {"type": "integer"},
            "linhas": {"type": "integer", "description": "100 por padrão, até 200."},
        }, "required": ["caminho"],
    }}},
    obrigatorios=["trechos"], aviso="", executar=_ler_arquivos,
))


registrar(Ferramenta(
    nome="editar_arquivo",
    grupo="geral",
    descricao=(
        "Edita um arquivo de texto existente trocando um trecho por outro. Copie em "
        "'buscar' o trecho como está no arquivo (algumas linhas inteiras, o bastante "
        "pra ser único); 'substituir' é como ele deve ficar (vazio apaga o trecho). "
        "Tolera diferença de espaço nas pontas e de aspas/travessões. Se o trecho "
        "aparecer mais de uma vez, inclua mais contexto ou use todas=true. Devolve o "
        "diff; não precisa reler o arquivo depois. Para criar arquivo novo, use "
        "criar_arquivo_txt. Pode ser desfeito com desfazer_ultima_acao."
    ),
    propriedades={
        "caminho": {"type": "string", "description": "Caminho completo (/ ou ~)."},
        "buscar": {"type": "string", "description": "Trecho atual, copiado do arquivo."},
        "substituir": {"type": "string", "description": "Como o trecho deve ficar."},
        "todas": {"type": "boolean", "description": "Trocar todas as ocorrências."},
    },
    obrigatorios=["caminho", "buscar"],
    aviso="",
    executar=lambda caminho, buscar, substituir="", todas=False, turno="":
        _editar_arquivo(caminho, buscar, substituir, todas, turno),
))


def _processo_ler(sessao_id, enviar: str = "", esperar_ms=None, parar: bool = False,
                  interromper_espera=None):
    import processos
    texto, ok = processos.ler(sessao_id, enviar=enviar, esperar_ms=esperar_ms, parar=bool(parar),
                             **({"interromper_espera": interromper_espera} if interromper_espera else {}))
    if not ok:
        return recusa(texto)
    # Ler a saída não muda nada; mandar texto ou parar, sim.
    return texto if (enviar or parar) else consulta(texto)


registrar(Ferramenta(
    nome="processo_ler",
    grupo="geral",
    descricao=(
        "Acompanha um comando que o executar_terminal deixou em segundo plano (veio "
        "um sessao_id). Sem 'enviar', espera saída nova (5 s ou esperar_ms) e devolve "
        "só o que é novo; quando terminar, vem o código de saída. 'enviar' manda texto "
        "ao stdin do programa (ex.: 's', 'n') ou uma tecla: ctrl-c, ctrl-d, enter "
        "(no modo interativo também cima, baixo, esquerda, direita, tab, esc). "
        "parar=true encerra o processo. Não fique consultando sem motivo: entre "
        "consultas, responda o Vitor."
    ),
    propriedades={
        "sessao_id": {"type": "integer", "description": "O sessao_id devolvido pelo executar_terminal."},
        "enviar": {"type": "string", "description": "Texto para o stdin, ou ctrl-c / ctrl-d / enter. Nunca senha."},
        "esperar_ms": {"type": "integer", "description": "Quanto esperar por saída nova (leitura vazia: 5000 a 300000)."},
        "parar": {"type": "boolean", "description": "Encerra o processo."},
    },
    obrigatorios=["sessao_id"],
    aviso="",
    executar=_processo_ler,
))


registrar(Ferramenta(
    nome="processos_listar",
    grupo="geral",
    somente_leitura=True,
    descricao="Lista os comandos rodando em segundo plano, com sessao_id e estado.",
    propriedades={},
    executar=lambda: consulta(__import__("processos").listar()),
))


def _terminal_cancelar() -> str:
    import terminal
    return terminal.cancelar()


def _descobrir_comando(software: str):
    import pesquisa
    return pesquisa.pesquisar_comando(software)


registrar(Ferramenta(
    nome="descobrir_comando",
    grupo="geral",
    descricao=(
        "PESQUISA LEVE de comando de terminal. Use ANTES de executar qualquer "
        "comando de instalar, desinstalar, atualizar ou configurar um programa "
        "SEMPRE que você não tiver certeza ABSOLUTA do comando exato e do nome "
        "do pacote no sistema atual. NUNCA invente comando, nome de pacote ou "
        "flag: se tem qualquer dúvida, pesquise AQUI primeiro, leia o comando "
        "que a pesquisa trouxe, confira se serve pra distro atual, e SÓ DEPOIS "
        "execute via executar_terminal (explicando ao Vitor e pedindo "
        "confirmação, porque instalar/desinstalar pede confirmação). Exemplo: "
        "'instala o alacritty' → descobrir_comando(software='alacritty') → "
        "pesquisa retorna 'sudo dnf install alacritty' → explica e executa. "
        "Também serve pra descobrir como rodar/executar algo desconhecido. "
        "É leve: uma busca rápida, não abre navegador."
    ),
    propriedades={
        "software": {
            "type": "string",
            "description": ("Nome do programa/coisa que se quer instalar ou "
                            "executar. Ex.: 'alacritty', 'steam', 'whatsapp'."),
        },
    },
    obrigatorios=["software"],
    aviso="pesquisando_comando",
    executar=lambda software: _descobrir_comando(software),
))


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — NAVEGADOR: FORMULÁRIOS E INTERAÇÃO COM PÁGINA
#
# Requer a extensão Emily Browser Bridge ativada no navegador do Vitor.
# Fluxo de formulário: ver_formularios → coletar o que falta COM O VITOR
# → preencher_formularios → CONFIRMAR → submeter_formulario.
# ═════════════════════════════════════════════════════════════════

def _ver_formularios():
    import navegador
    if not navegador.esta_conectado():
        return recusa(navegador.mensagem_sem_extensao())
    dados = navegador.ler_formularios()
    if not dados or dados.get("tipo") == "erro":
        return recusa("Não consegui ler os formulários da página. Detalhe: "
                      + str((dados or {}).get("mensagem", "sem resposta da extensão")))
    partes = ["Página: " + str(dados.get("titulo", "")) + " — " + str(dados.get("url", ""))]
    for f in dados.get("formularios", []):
        nome_f = " (" + f["nome"] + ")" if f.get("nome") else ""
        partes.append("\nFORMULÁRIO " + str(f["indice"]) + nome_f + ":")
        for c in f.get("campos", []):
            linha = ("  - [" + c["tipo"] + "] rótulo: "
                     + (c.get("rotulo") or c.get("nome") or "(sem rótulo)")
                     + " | seletor: " + c["seletor"]
                     + " | obrigatório: " + str(c.get("obrigatorio", False)))
            if c.get("frame_id") not in (None, 0):
                linha += " | frame_id: " + str(c["frame_id"])
            if c.get("opcoes"):
                linha += " | opções: " + ", ".join(c["opcoes"])
            if c.get("valor_atual"):
                linha += " | já preenchido: " + str(c["valor_atual"])
            partes.append(linha)
        if f.get("botao_enviar"):
            partes.append("  - [botão de enviar] seletor: " + f["botao_enviar"])
    if dados.get("campos_soltos"):
        partes.append("\nCAMPOS FORA DE FORMULÁRIO:")
        for c in dados["campos_soltos"]:
            partes.append("  - [" + c["tipo"] + "] "
                          + (c.get("rotulo") or c.get("nome") or "(sem rótulo)")
                          + " | seletor: " + c["seletor"]
                          + ((" | frame_id: " + str(c["frame_id"]))
                             if c.get("frame_id") not in (None, 0) else ""))
    if len(partes) == 1 and not dados.get("campos_soltos"):
        partes.append("Nenhum formulário visível nesta página.")
    return "\n".join(partes)


registrar(Ferramenta(
    nome="ver_formularios_navegador",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily ativada no navegador. Lê TODOS os formulários "
        "e campos visíveis da aba atual do navegador do Vitor: rótulos, tipos, "
        "opções de select, o que já está preenchido e o que é obrigatório. "
        "Use quando o Vitor pedir pra preencher formulário, cadastro, login, "
        "pesquisa ou qualquer coisa na página dele. FLUXO OBRIGATÓRIO: (1) leia "
        "os campos; (2) identifique qual informação está faltando; (3) PERGUNTE "
        "ao Vitor no chat o que falta — NUNCA invente dados pessoais dele; (4) "
        "preencha com preencher_formularios_navegador; (5) confirme com ele "
        "ANTES de enviar com submeter_formulario_navegador. Campos tipo password "
        "só se ele pedir explicitamente."
    ),
    propriedades={},
    aviso="lendo_pagina",
    executar=lambda: _ver_formularios(),
))


def _preencher_formularios(campos_json: str):
    import navegador
    import json as _json
    if not navegador.esta_conectado():
        return recusa(navegador.mensagem_sem_extensao())
    try:
        campos = _json.loads(campos_json)
    except Exception as e:
        return recusa("campos_json não é um JSON válido: " + str(e))
    if not isinstance(campos, list) or not campos:
        return recusa('campos_json tem que ser uma lista de {"seletor": ..., '
                      '"valor": ...} — use os seletores de ver_formularios_navegador.')
    resultado = navegador.preencher_formulario(campos)
    if not resultado or resultado.get("tipo") == "erro":
        return recusa("Falhou preenchendo: "
                      + str((resultado or {}).get("mensagem", "sem resposta")))
    resultados = resultado.get("resultados", [])
    ok = [r for r in resultados if r.get("ok")]
    falha = [r for r in resultados if not r.get("ok")]
    texto = "Preenchi " + str(len(ok)) + "/" + str(len(resultados)) + " campos."
    if falha:
        texto += " Não consegui: " + "; ".join(
            r["seletor"] + " (" + str(r.get("motivo", "valor não aceito")) + ")"
            for r in falha)
        texto += " Confira com o Vitor o que fazer com os campos que falharam."
    else:
        texto += " Antes de ENVIAR, confirme com o Vitor e use "
        texto += "submeter_formulario_navegador."
    return texto


registrar(Ferramenta(
    nome="preencher_formularios_navegador",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily ativada. Preenche uma LISTA de campos da página "
        "atual de uma vez. Use DEPOIS de ver_formularios_navegador: cada item é "
        '{"seletor": <seletor exato>, "valor": <texto>, "frame_id": <se mostrado>}. '
        "Sempre preserve frame_id quando ver_formularios_navegador mostrar um. Para select, "
        "valor tem que casar com uma das opções; checkbox aceita true/false; "
        "radio recebe o valor da opção. NUNCA invente dados do Vitor: o que "
        "faltar, pergunte no chat antes. Antes de ENVIAR o formulário, sempre "
        "confirme com ele."
    ),
    propriedades={
        "campos_json": {
            "type": "string",
            "description": ('JSON em texto: lista de {"seletor": ..., "valor": '
                            '..., "frame_id": opcional}. Preserve frame_id da leitura.'),
        },
    },
    obrigatorios=["campos_json"],
    aviso="preenchendo_formulario",
    executar=lambda campos_json: _preencher_formularios(campos_json),
))


registrar(Ferramenta(
    nome="submeter_formulario_navegador",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily ativada. ENVIA (submit) um formulário da página "
        "atual. Use SOMENTE depois de preencher com preencher_formularios_"
        "navegador e depois de o Vitor CONFIRMAR explicitamente que quer enviar — "
        "enviar formulário é a ação que vale, não tem desfazer. indice = número "
        "do formulário na lista de ver_formularios_navegador; vazio = o primeiro "
        "com botão de enviar."
    ),
    propriedades={
        "indice": {"type": "integer",
                   "description": "Índice do formulário (de ver_formularios_navegador). Vazio = o primeiro com botão de enviar."},
    },
    aviso="enviando_formulario",
    executar=lambda indice=None: (
        (lambda r: (
            "Formulário enviado."
            if (r or {}).get("ok")
            else recusa("Não consegui enviar: "
                        + str((r or {}).get("motivo", "sem resposta da extensão")))
        ))((
            (lambda nav: (
                {"ok": False, "motivo": "extensão do navegador não conectada"}
                if not nav.esta_conectado()
                else nav.submeter_formulario(indice if isinstance(indice, int) else None)
            ))(__import__("navegador"))
        ))
    ),
))


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — NAVEGADOR: MODO BASTIDOR
#
# O modo bastidor faz TODAS as ferramentas de navegador trabalharem numa
# janela própria minimizada (mesmo perfil, mesmos logins) em vez da aba
# ativa do Vitor. A injeção do flag é centralizada no navegador.py — aqui
# só existe a ferramenta que liga/desliga e o abrir_site que respeita o modo.
# ═════════════════════════════════════════════════════════════════

def _modo_bastidor(modo: str = "ligar"):
    import navegador
    if not navegador.esta_conectado():
        return recusa(navegador.mensagem_sem_extensao())
    modo = (modo or "ligar").strip().lower()
    if modo in ("ligar", "ativar", "on", "1", "true"):
        ativo = navegador.definir_modo_bastidor(True)
    elif modo in ("desligar", "desativar", "off", "0", "false"):
        ativo = navegador.definir_modo_bastidor(False)
    else:
        ativo = navegador.modo_bastidor_ativo()
        return ("O modo bastidor está " + ("LIGADO" if ativo else "DESLIGADO") + ". "
                "Diga 'ligar' ou 'desligar' pra mudar.")
    if ativo:
        return ("Modo bastidor LIGADO: daqui pra frente eu trabalho numa janela "
                "escondida do seu navegador — você pode continuar usando ele "
                "tranquilo que eu não tomo a sua aba.")
    return "Modo bastidor DESLIGADO: volto a mexer na aba visível do navegador."


registrar(Ferramenta(
    nome="modo_bastidor",
    grupo="geral",
    descricao=(
        "Liga ou desliga o MODO BASTIDOR: você passa a mexer no navegador dele "
        "por baixo dos panos, numa janela escondida (mesmo perfil, mesmos "
        "logins), sem tomar a aba que ele está usando. LIGUE antes de tarefas "
        "de web que navegam por várias páginas (baixar arquivo, procurar coisa "
        "no site, cadastro) para não atrapalhar ele. NÃO ligue quando ele pedir "
        "pra mexer na página que ELE está olhando ('lê essa página', 'clica "
        "aí', 'preenche isso aqui') — nesse caso use o modo normal. Lembre de "
        "desligar no fim se ele quiser ver o que você fez na tela. Screenshot "
        "(ver_pagina_navegador) não funciona no bastidor: use ler_pagina_"
        "navegador."
    ),
    propriedades={
        "modo": {
            "type": "string",
            "enum": ["ligar", "desligar"],
            "description": "Ligar = janela escondida. Desligar = volta ao modo normal.",
        },
    },
    obrigatorios=[],
    aviso="abrir_app",
    executar=lambda modo="ligar": _modo_bastidor(modo),
))


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — NAVEGADOR: LIBERDADE GERAL (o "terminal" do navegador)
#
# A extensão Emily Browser Bridge precisa estar ativa. O executa de
# JavaScript é o escape hatch universal (como executar_terminal pro
# Linux); as outras ferramentas são os atalhos de alto nível.
# ═════════════════════════════════════════════════════════════════

def _exige_extensao():
    import navegador
    if not navegador.esta_conectado():
        return recusa(navegador.mensagem_sem_extensao())
    import navegador
    return navegador


def _ler_pagina_navegador():
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    r = nav.enviar_comando_com_id("ler_pagina", timeout=15)
    if not r or r.get("tipo") == "erro":
        return recusa("Não consegui ler a página: "
                      + str((r or {}).get("mensagem", "sem resposta da extensão")))
    texto = r.get("texto", "").strip()
    bloqueio = r.get("bloqueio") or {}
    if bloqueio:
        return consulta(
            "A página está bloqueada para automação neste momento: "
            + str(bloqueio.get("mensagem") or bloqueio.get("tipo") or "proteção do site")
            + " Não tente contornar CAPTCHA, Cloudflare ou acesso negado; peça ao Vitor "
              "para concluir a etapa manualmente e depois tente ler novamente."
        )
    if not texto:
        return recusa("A página não tem texto legível (deve ser algo dinâmico). "
                      "Tente ver_pagina_navegador pra VER a página.")
    nota_login = (
        "\n\n[LOGIN DETECTADO: use ver_formularios_navegador, nunca invente "
        "credenciais e peça ao Vitor para concluir CAPTCHA/OAuth manualmente.]"
        if r.get("parece_login") else ""
    )
    return ("Página: " + str(r.get("titulo", "")) + " — " + str(r.get("url", ""))
            + nota_login + "\n\n" + texto[:40000])


registrar(Ferramenta(
    nome="ler_pagina_navegador",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily ativada. Lê o TEXTO completo da aba ativa do "
        "navegador do Vitor. Use pra saber o que está escrito na página que ele "
        "está olhando: artigos, produtos, instruções, resultados. Para "
        "formulários use ver_formularios_navegador; pra VER o visual (imagens, "
        "layout) use ver_pagina_navegador; pra pegar LINKS use "
        "extrair_links_da_pagina."
    ),
    propriedades={},
    aviso="lendo_pagina",
    executar=lambda: _ler_pagina_navegador(),
))


def _extrair_links_da_pagina(filtro: str = ""):
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    r = nav.extrair_links(limite=100)
    if not r or r.get("tipo") == "erro":
        return recusa("Não consegui extrair os links: "
                      + str((r or {}).get("mensagem", "sem resposta")))
    links = r.get("links", [])
    if not links:
        return recusa("Nenhum link visível nesta página.")

    # Ruído de navegação que nunca é o que o Vitor quer: âncoras da própria
    # página, javascript:, e os "skip to content" de acessibilidade.
    _RUIDO_TEXTO = ("skip to content", "pular para", "ir para o conteúdo",
                    "voltar ao topo", "sign in / join", "log in / sign up")

    def _limpo(l: dict) -> bool:
        href = (l.get("href") or "").strip()
        if not href or href.startswith("#") or href.startswith("javascript:"):
            return False
        texto = (l.get("texto") or "").strip().lower()
        return not any(ruido in texto for ruido in _RUIDO_TEXTO)

    links = [l for l in links if _limpo(l)]

    # O filtro é o que evita a enxurrada: "baixa um mod de moveset" no Nexus
    # devolvia 81 links e a Emily se perdia dentro deles. Com filtro, só os
    # que casam com a palavra no texto ou na URL.
    termo = (filtro or "").strip().lower()
    if termo:
        termos = [t.strip() for t in termo.split() if t.strip()]
        def _casa(l: dict) -> bool:
            palhada = ((l.get("texto") or "") + " " + (l.get("href") or "")).lower()
            return any(t in palhada for t in termos)
        casados = [l for l in links if _casa(l)]
        if casados:
            links = casados
        else:
            # Nada casou: avisa em vez de devolver a página inteira de novo —
            # devolver tudo só ensina o modelo a ignorar o filtro.
            return (f"Nenhum dos {len(r.get('links', []))} links desta página "
                    f"casa com '{filtro}'. Dica: use ler_pagina_navegador pra "
                    "ver o texto da página e refinar o termo, ou ver_pagina_"
                    "navegador pra VER o que tem na tela.")

    downloads = [l for l in links if l.get("download")]
    comuns = [l for l in links if not l.get("download")]
    partes = [f"Links da página ({len(links)} relevantes"
              + (f" — filtro: '{filtro}'" if termo else "") + "):"]
    for l in downloads[:15]:
        partes.append("- " + (l.get("texto") or "(sem texto)") + " → "
                      + l["href"] + " [ARQUIVO PRA DOWNLOAD]")
    for l in comuns[:25]:
        partes.append("- " + (l.get("texto") or "(sem texto)") + " → " + l["href"])
    if downloads:
        partes.append("\nTem link(s) marcado(s) [ARQUIVO PRA DOWNLOAD]: pra "
                      "baixar, use baixar_arquivo_navegador com a URL.")
    total = len(downloads) + len(comuns)
    if total > 40:
        partes.append(f"(mostrando os 40 mais relevantes de {total})")
    return "\n".join(partes)


registrar(Ferramenta(
    nome="extrair_links_da_pagina",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily ativada. Extrai os links da aba ativa, "
        "marcando os que parecem ser download direto de arquivo (zip, pdf, "
        "exe, mp3...). SEMPRE passe 'filtro' com a palavra-chave do que você "
        "procura (ex.: 'moveset') — sem filtro ele devolve TODOS os links da "
        "página e você se perde. Use pra achar o link de download quando o "
        "Vitor quiser baixar algo, ou pra navegar pra uma seção específica."
    ),
    propriedades={
        "filtro": {
            "type": "string",
            "description": ("Palavra-chave pra filtrar os links (ex.: nome do "
                            "mod, tipo de arquivo). Vazio = todos os links."),
        },
    },
    aviso="lendo_pagina",
    executar=lambda filtro="": _extrair_links_da_pagina(filtro),
))


def _baixar_arquivo_navegador(url: str):
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    url = (url or "").strip()
    if not url.startswith("http"):
        return recusa("URL inválida pra download: " + str(url))
    r = nav.baixar_arquivo_confirmado(url)
    if not r or r.get("tipo") == "erro":
        return recusa("Download não iniciou: "
                      + str((r or {}).get("mensagem", "sem resposta da extensão")))
    return ("Download iniciado pelo navegador do Vitor — o arquivo vai pra "
            "pasta Downloads dele. Avisando que iniciei o download de: " + url)


registrar(Ferramenta(
    nome="baixar_arquivo_navegador",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily ativada. Baixa um arquivo pelo navegador do "
        "Vitor (o arquivo vai pra pasta Downloads dele). Use com a URL de "
        "download — na dúvida, extraia primeiro com extrair_links_da_pagina. "
        "Diga ao Vitor que o download começou. Para downloads que precisam de "
        "login, o navegador dele já está com as contas logadas."
    ),
    propriedades={
        "url": {"type": "string", "description": "URL direta do arquivo pra baixar"},
    },
    obrigatorios=["url"],
    aviso="baixando_arquivo",
    executar=lambda url: _baixar_arquivo_navegador(url),
))


def _abrir_site_em_nova_aba(url: str, ativa: bool = True):
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    r = nav.nova_aba(url=url, ativa=ativa)
    if not r or r.get("tipo") == "erro":
        return recusa("Não consegui abrir a nova aba: "
                      + str((r or {}).get("mensagem", "sem resposta")))
    return "Abri " + str(url) + " em uma nova aba do navegador."


registrar(Ferramenta(
    nome="abrir_site_em_nova_aba",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily ativada. Abre uma URL em uma NOVA aba do "
        "navegador, SEM mexer na aba que o Vitor está olhando. Use quando não "
        "quiser roubar o foco da aba atual (ex.: abrir um vídeo ou artigo "
        "enquanto ele faz outra coisa). Para substituir a página atual, use "
        "abrir_site normal."
    ),
    propriedades={
        "url": {"type": "string", "description": "URL completa pra abrir"},
        "ativa": {"type": "boolean", "description": "Se a nova aba ganha foco. Padrão: true."},
    },
    obrigatorios=["url"],
    aviso="abrir_app",
    executar=lambda url, ativa=True: _abrir_site_em_nova_aba(url, ativa),
))


def _listar_abas_navegador(filtro: str = ""):
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    r = (nav.enviar_comando_com_id("listar_abas", timeout=10, filtro=filtro)
         if filtro else nav.listar_abas())
    if not r or r.get("tipo") == "erro":
        return recusa("Não consegui listar as abas: "
                      + str((r or {}).get("mensagem", "sem resposta")))
    abas = r.get("abas", [])
    partes = ["Abas abertas do Vitor (" + str(len(abas)) + "):"]
    for t in abas:
        marca = " ← ATIVA" if t.get("ativa") else ""
        partes.append(f"- Aba {t.get('id', '?')}: " + str(t.get("titulo", "")) + " | "
                      + str(t.get("url", "")) + marca)
    return "\n".join(partes)


registrar(Ferramenta(
    nome="listar_abas_navegador",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily ativada. Lista as abas que o Vitor tem abertas "
        "(título e URL). PRIVACIDADE: só use quando o Vitor PEDIR explicitamente "
        "algo sobre as abas dele (\'que abas eu tenho aberto?\', \'acha aquela "
        "aba do curso\'). Nunca liste por conta própria por curiosidade. Ações "
        "de captura podem usar o ID retornado. Use filtro quando o pedido indicar uma aba. Para baixar "
        "o vídeo/áudio da aba aberta use listar_midias_da_aba, não esta."
    ),
    propriedades={"filtro": {"type": "string", "description": "Trecho do título ou URL da aba solicitada."}},
    aviso="lendo_pagina",
    executar=_listar_abas_navegador,
))


def _ver_pagina_navegador(pergunta: str = "", aba_id: int | None = None):
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    if aba_id is None:
        captura = nav.screenshot_aba(timeout=15)
    else:
        resultado = nav.enviar_comando_com_id("screenshot_aba", timeout=18, tab_id=aba_id)
        captura = (resultado or {}).get("imagem")
        if not captura:
            return recusa(str((resultado or {}).get("mensagem") or "Não consegui capturar a aba selecionada."))
    if not captura:
        return recusa("Não consegui capturar a aba (a aba pode ser uma página "
                      "interna do navegador, tipo chrome://settings).")
    import modelo
    pergunta = (pergunta or "").strip() or (
        "Descreva o que aparece nesta página do navegador do Vitor: layout "
        "principal, botões e links importantes, imagens, se tem formulário ou "
        "captcha, e qualquer elemento que pareça relevante pro que ele pediu.")
    if aba_id is not None:
        analise = modelo.analisar_imagem_arquivo(
            [captura], pergunta, f"Imagem 1: captura da aba {aba_id} escolhida pelo pedido.")
        return consulta(analise) if analise else recusa("Capturei a aba, mas o modelo de visão não respondeu.")
    return modelo.analisar_tela_com_pergunta(captura, pergunta)


registrar(Ferramenta(
    nome="ver_pagina_navegador",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily ativada. Informe aba_id para uma aba específica, sem trocar o foco. "
        "Sem ID, tira um PRINT da aba ativa do "
        "navegador. No modo bastidor indique o ID da aba ou use ler_pagina_navegador. Use "
        "quando o texto não basta: layout estranho, imagem, captcha visual, "
        "botão sem rótulo claro, canvas, ou quando o Vitor perguntar \'você tá "
        "vendo isso?\'. Você pode mandar uma pergunta específica sobre o que "
        "quer enxergar. Para textos e formulários, prefira ler_pagina_navegador "
        "e ver_formularios_navegador (mais leves)."
    ),
    propriedades={
        "pergunta": {"type": "string", "description": "O que você quer enxergar/verificar na página. Vazio = descrição geral."},
        "aba_id": {"type": "integer", "description": "ID mostrado por listar_abas_navegador, quando o pedido indica uma aba específica."},
    },
    aviso="analizando_pagina",
    executar=_ver_pagina_navegador,
))


# ═════════════════════════════════════════════════════════════════
# NAVEGADOR: PODERES AVANÇADOS (extensão 2.4 + navegador_poderes.py)
# Controle real pelo chrome.debugger (só sob demanda), elementos numerados,
# rede, segurança de site, downloads em lote, transcrição e formulários em massa.
# ═════════════════════════════════════════════════════════════════

def _resposta_extensao(r, oque: str):
    if not r:
        return recusa(f"A extensão não respondeu ao pedido de {oque}. Se ela acabou de ser "
                      "atualizada, o Vitor precisa recarregar a extensão no navegador.")
    if r.get("tipo") == "erro":
        msg = str(r.get("mensagem", ""))
        if "Ação desconhecida" in msg:
            return recusa("A extensão do navegador ainda é a versão antiga. Peça ao Vitor "
                          "pra recarregar a extensão Emily na página de extensões do Brave.")
        return recusa(f"Não consegui {oque}: {msg}")
    return None


def _elementos_da_pagina(desenhar=True, limite=120):
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    r = nav.enviar_comando_com_id("elementos_numerados", timeout=15,
                                  desenhar=bool(desenhar), limite=int(limite or 120))
    erro = _resposta_extensao(r, "listar os elementos da página")
    if erro:
        return erro
    itens = r.get("itens") or []
    linhas = [f"Página: {r.get('titulo', '')} — {r.get('url', '')}",
              f"{len(itens)} elementos clicáveis visíveis (use o número em agir_na_pagina):"]
    for it in itens:
        desc = it.get("texto") or it.get("rotulo") or it.get("href") or "(sem texto)"
        extra = f" [{it['tipo']}]" if it.get("tipo") else ""
        rot = f" | rótulo: {it['rotulo']}" if it.get("rotulo") and it.get("rotulo") != it.get("texto") else ""
        linhas.append(f"  {it['n']}. <{it['tag']}{extra}> {desc}{rot}")
    if not itens:
        linhas.append("  (nenhum; role a página ou espere carregar)")
    return "\n".join(linhas)


registrar(Ferramenta(
    nome="elementos_da_pagina",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily. Lista os elementos clicáveis VISÍVEIS da aba (botões, links, "
        "campos, menus), cada um com um NÚMERO, e desenha as marcas na página por 20 s. É o "
        "jeito mais preciso de agir: depois use agir_na_pagina com marca=<número>. Os números "
        "valem até a página mudar; se mudar, liste de novo."
    ),
    propriedades={
        "desenhar": {"type": "boolean", "description": "Desenhar as marcas na página (padrão true)."},
        "limite": {"type": "integer", "description": "Máximo de elementos (padrão 120, até 300)."},
    },
    aviso="lendo_pagina",
    executar=lambda desenhar=True, limite=120: _elementos_da_pagina(desenhar, limite),
))


def _agir_na_pagina(acao, marca=None, seletor="", texto="", tecla="", x=None, y=None,
                    botao="esquerdo", cliques=1, limpar=False, enviar=False, caminhos_json="", vezes=1):
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    alvo = {}
    if marca not in (None, ""):
        alvo["marca"] = int(marca)
    if seletor:
        alvo["seletor"] = seletor
    if x not in (None, "") and y not in (None, ""):
        alvo["x"], alvo["y"] = float(x), float(y)
    acao = (acao or "").strip().lower()
    if acao == "clicar":
        if not alvo:
            return recusa("Diga onde clicar: marca, seletor ou x/y.")
        r = nav.enviar_comando_com_id("cdp_clicar", timeout=20, botao=botao, cliques=int(cliques or 1), **alvo)
        erro = _resposta_extensao(r, "clicar")
        return erro or f"Cliquei de verdade em {r.get('alvo') or r.get('tag') or 'x=%s y=%s' % (r.get('x'), r.get('y'))}."
    if acao == "digitar":
        r = nav.enviar_comando_com_id("cdp_digitar", timeout=30, texto=str(texto or ""),
                                      limpar=bool(limpar), enviar=bool(enviar), **alvo)
        erro = _resposta_extensao(r, "digitar")
        return erro or f"Digitei {r.get('caracteres', 0)} caracteres" + (" e apertei Enter." if enviar else ".")
    if acao == "tecla":
        if not tecla:
            return recusa("Faltou a tecla, tipo Enter, Escape ou Ctrl+a.")
        r = nav.enviar_comando_com_id("cdp_tecla", timeout=15, tecla=tecla, vezes=int(vezes or 1))
        erro = _resposta_extensao(r, "apertar a tecla")
        return erro or f"Apertei {tecla}" + (f" {r.get('vezes')} vezes." if (r.get("vezes") or 1) > 1 else ".")
    if acao == "anexar":
        try:
            caminhos = json.loads(caminhos_json) if caminhos_json.strip().startswith("[") else [caminhos_json]
        except ValueError:
            return recusa("caminhos_json precisa ser uma lista JSON de caminhos.")
        caminhos = [os.path.abspath(os.path.expanduser(str(c))) for c in caminhos if str(c).strip()]
        faltam = [c for c in caminhos if not os.path.isfile(c)]
        if not caminhos or faltam:
            return recusa("Arquivo não encontrado: " + ", ".join(faltam or ["(nenhum)"]))
        r = nav.enviar_comando_com_id("cdp_anexar_arquivo", timeout=20, caminhos=caminhos, **alvo)
        erro = _resposta_extensao(r, "anexar o arquivo")
        return erro or f"Anexei {r.get('arquivos')} arquivo(s) no campo da página."
    if acao == "soltar":
        r = nav.enviar_comando_com_id("soltar_debugger", timeout=10)
        return _resposta_extensao(r, "soltar o controle") or "Soltei o controle da aba (a barra de depuração some)."
    return recusa("acao precisa ser clicar, digitar, tecla, anexar ou soltar.")


registrar(Ferramenta(
    nome="agir_na_pagina",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily. Age na aba com mouse e teclado DE VERDADE (chrome.debugger): "
        "funciona em site que ignora clique falso (React, Google, bancos de formulário). "
        "acao=clicar|digitar|tecla|anexar|soltar. Alvo: marca (número de elementos_da_pagina, "
        "preferido), seletor CSS ou x/y. digitar aceita limpar=true e enviar=true (Enter). "
        "tecla aceita 'Enter', 'Escape', 'Tab', 'Ctrl+a', 'Shift+Tab', setas. anexar coloca "
        "arquivos do PC num campo de upload (caminhos_json). Enquanto age, o navegador mostra "
        "uma barra de depuração que some sozinha ~15 s depois. Não envie formulário nem "
        "compre nada sem o Vitor confirmar."
    ),
    propriedades={
        "acao": {"type": "string", "enum": ["clicar", "digitar", "tecla", "anexar", "soltar"]},
        "marca": {"type": "integer", "description": "Número do elemento (elementos_da_pagina)."},
        "seletor": {"type": "string", "description": "Seletor CSS, se não tiver marca."},
        "x": {"type": "number"}, "y": {"type": "number"},
        "texto": {"type": "string", "description": "Texto para digitar."},
        "tecla": {"type": "string", "description": "Tecla ou combinação."},
        "vezes": {"type": "integer", "description": "Repetir a tecla (até 20)."},
        "botao": {"type": "string", "enum": ["esquerdo", "direito", "meio"]},
        "cliques": {"type": "integer", "description": "1 = clique, 2 = duplo."},
        "limpar": {"type": "boolean", "description": "Apagar o campo antes de digitar."},
        "enviar": {"type": "boolean", "description": "Apertar Enter depois de digitar."},
        "caminhos_json": {"type": "string", "description": 'Para anexar: ["/caminho/arquivo.pdf"].'},
    },
    obrigatorios=["acao"],
    aviso="lendo_pagina",
    executar=lambda acao, **kw: _agir_na_pagina(acao, **kw),
))


def _rede_da_pagina(operacao="ler", filtro="", recarregar=False, id_requisicao="", limite=60):
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    r = nav.enviar_comando_com_id("rede", timeout=20, operacao=operacao, filtro=filtro,
                                  recarregar=bool(recarregar), id_requisicao=id_requisicao,
                                  limite=int(limite or 60))
    erro = _resposta_extensao(r, "mexer na rede da página")
    if erro:
        return erro
    if operacao == "gravar":
        return ("Comecei a gravar a rede da aba" + (" e recarreguei a página." if recarregar else ".")
                + " A barra de depuração fica até eu parar (operacao=parar).")
    if operacao == "parar":
        return f"Parei de gravar. Ficaram {r.get('total', 0)} requisições guardadas pra consulta."
    if operacao == "corpo":
        return "Corpo da resposta" + (" (cortado em 20 mil caracteres)" if r.get("cortado") else "") + ":\n" + str(r.get("corpo", ""))
    linhas = [f"{r.get('filtrados', 0)} de {r.get('total', 0)} requisições"
              + ("" if r.get("gravando") else " (gravação parada)") + ":"]
    for it in r.get("itens") or []:
        linhas.append(f"  [{it.get('id')}] {it.get('metodo')} {it.get('status') or '—'} "
                      f"{it.get('tipo')} {it.get('mime')} {it.get('bytes') or 0}B {it.get('url')}"
                      + (f" ERRO {it['erro']}" if it.get("erro") else ""))
    if r.get("total", 0) == 0:
        linhas.append("  (nada gravado: use operacao=gravar antes)")
    return "\n".join(linhas)


registrar(Ferramenta(
    nome="rede_da_pagina",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily. Grava e consulta o tráfego de rede REAL da aba (chrome.debugger): "
        "achar a URL verdadeira de um vídeo/arquivo/API, ver o que falhou, ler a resposta JSON de "
        "uma requisição. operacao=gravar (recarregar=true pega tudo desde o início), ler (com "
        "filtro por texto da URL, tipo ou mime), corpo (id_requisicao da lista) e parar. Pare "
        "quando terminar, porque a barra de depuração fica enquanto grava."
    ),
    propriedades={
        "operacao": {"type": "string", "enum": ["gravar", "ler", "corpo", "parar"]},
        "filtro": {"type": "string"},
        "recarregar": {"type": "boolean"},
        "id_requisicao": {"type": "string"},
        "limite": {"type": "integer"},
    },
    aviso="lendo_pagina",
    executar=lambda **kw: _rede_da_pagina(**kw),
))


def _verificar_seguranca_site(url=""):
    import navegador_poderes as np_
    analise = None
    url = (url or "").strip()
    import navegador
    if navegador.esta_conectado():
        if not url:
            atual = navegador.enviar_comando_com_id("obter_url_atual", timeout=8) or {}
            url = str(atual.get("url") or "")
        r = navegador.enviar_comando_com_id("seguranca_pagina", timeout=15)
        if r and r.get("tipo") == "ok" and (not url or urlparse_host(r.get("url")) == urlparse_host(url)):
            analise = r
    if not url:
        return recusa("Diga qual site checar (a extensão não está conectada pra eu pegar a aba atual).")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    res = np_.avaliar_site(url, analise)
    linhas = [f"Veredito pra {res['detalhes'].get('host', url)}: {res['veredito'].upper()} "
              f"(risco {res['pontos']})."]
    if res["alertas"]:
        linhas.append("Alertas:")
        linhas += [f"  - {a}" for a in res["alertas"]]
    if res["positivos"]:
        linhas.append("A favor:")
        linhas += [f"  - {p}" for p in res["positivos"]]
    linhas.append("Analisei " + ("a página aberta, " if analise else "só o endereço (sem a página), ")
                  + "o certificado e a idade do domínio. Não é antivírus: site novo e limpo pode "
                  "ser golpe, e site velho pode estar invadido.")
    return "\n".join(linhas)


def urlparse_host(u) -> str:
    from urllib.parse import urlparse as _up
    try:
        return (_up(str(u or "")).hostname or "").lower()
    except ValueError:
        return ""


registrar(Ferramenta(
    nome="verificar_seguranca_site",
    grupo="geral",
    descricao=(
        "Checa se um site parece confiável: HTTPS e certificado, idade do domínio, domínio "
        "imitando marca, IP cru, punycode, hospedagem grátis e, com a extensão, a própria "
        "página (formulário de senha mandando pra outro domínio, iframes escondidos, frases "
        "de golpe, scripts de terceiros). Vazio = a aba aberta. Use antes de o Vitor digitar "
        "senha, pagar ou baixar algo de site desconhecido."
    ),
    propriedades={"url": {"type": "string", "description": "Site a checar. Vazio = aba atual."}},
    aviso="pesquisar",
    paralelizavel=True,
    executar=lambda url="": _verificar_seguranca_site(url),
))


def _baixar_varios_navegador(urls_json="", ids_json=""):
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    if ids_json.strip():
        try:
            ids = [int(i) for i in json.loads(ids_json)]
        except (ValueError, TypeError):
            return recusa("ids_json precisa ser uma lista de números.")
        r = nav.enviar_comando_com_id("status_downloads", timeout=15, ids=ids)
        erro = _resposta_extensao(r, "ver os downloads")
        if erro:
            return erro
        nomes = {"in_progress": "baixando", "complete": "pronto", "interrupted": "falhou", "sumiu": "sumiu da lista"}
        return "\n".join(
            f"  #{d['download_id']}: {nomes.get(d.get('estado'), d.get('estado'))}"
            + (f" {d['recebidos'] * 100 // d['total']}%" if d.get("estado") == "in_progress" and d.get("total") else "")
            + (f" → {d['arquivo']}" if d.get("arquivo") else "") + (f" ({d['erro']})" if d.get("erro") else "")
            for d in r.get("itens") or []) or "Nenhum download com esses números."
    try:
        urls = json.loads(urls_json)
    except ValueError:
        return recusa("urls_json precisa ser uma lista JSON de links.")
    urls = [str(u).strip() for u in urls if str(u).strip()]
    blobs = [u for u in urls if re.match(r"^(blob|data):", u, re.I)]
    normais = [u for u in urls if re.match(r"^https?://", u, re.I)]
    if not blobs and not normais:
        return recusa("Nenhum link http/https, blob: ou data: válido.")
    if len(normais) > 50:
        return recusa("São mais de 50 links; manda em lotes de até 50 pra não ser bloqueado.")
    linhas, ids = [], []
    if normais:
        r = nav.enviar_comando_com_id("baixar_lista", timeout=30 + len(normais) * 12, urls=normais)
        erro = _resposta_extensao(r, "baixar os arquivos")
        if erro:
            return erro
        for it in r.get("itens") or []:
            if it.get("ok"):
                ids.append(it["download_id"])
                linhas.append(f"  #{it['download_id']} {it['url']}")
            else:
                linhas.append(f"  falhou {it['url']}: {it.get('motivo')}")
    for b in blobs[:10]:
        r = nav.enviar_comando_com_id("baixar_blob", timeout=60, url=b)
        if r and r.get("tipo") == "ok":
            ids.append(r["download_id"])
            linhas.append(f"  #{r['download_id']} arquivo da página ({(r.get('tamanho') or 0) // 1024} KB)")
        else:
            linhas.append(f"  falhou blob: {(r or {}).get('mensagem', 'sem resposta')}")
    return (f"Coloquei {len(ids)} download(s) na fila do navegador, indo pra pasta Downloads:\n"
            + "\n".join(linhas) + (f"\nPra acompanhar: ids_json={json.dumps(ids)}" if ids else ""))


registrar(Ferramenta(
    nome="baixar_varios_navegador",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily. Baixa VÁRIOS arquivos de uma vez pelo navegador do Vitor "
        "(com a sessão dele), um após o outro com pausa curta, até 50 por vez. Aceita links "
        "http/https e também blob:/data: da aba atual (arquivo gerado pela página). Com ids_json "
        "mostra o andamento dos downloads já iniciados. Para vídeo/áudio de player use "
        "listar_midias_da_aba; para um arquivo só, baixar_arquivo_navegador."
    ),
    propriedades={
        "urls_json": {"type": "string", "description": 'Lista JSON de links: ["https://...", ...].'},
        "ids_json": {"type": "string", "description": "Lista JSON de ids pra ver o andamento."},
    },
    aviso="baixando_arquivo",
    executar=lambda urls_json="", ids_json="": _baixar_varios_navegador(urls_json, ids_json),
))


def _transcrever_midia(fonte="", idioma="", segundos=0):
    import navegador_poderes as np_
    fonte = (fonte or "").strip()
    try:
        if fonte.lower() in {"pc", "audio_do_pc", "sistema", "tocando"}:
            if not segundos:
                return recusa("Pra gravar o som do PC diga quantos segundos (até 1800).")
            r = np_.gravar_audio_sistema(int(segundos), idioma)
        else:
            if not fonte or fonte.lower() in {"aba", "aba_atual"}:
                import navegador
                if not navegador.esta_conectado():
                    return recusa("Sem a extensão conectada eu não sei qual é a aba. Me passa o link.")
                atual = navegador.enviar_comando_com_id("obter_url_atual", timeout=8) or {}
                fonte = str(atual.get("url") or "")
                if not fonte.startswith("http"):
                    return recusa("A aba atual não tem um link que eu consiga baixar.")
            r = np_.transcrever_midia(fonte, idioma)
    except Exception as exc:
        return recusa("A transcrição falhou: " + str(exc)[:300])
    texto = r.get("com_tempo") or r.get("texto") or ""
    if not texto.strip():
        return recusa("Não tinha fala reconhecível nesse áudio.")
    corte = texto if len(texto) <= 12000 else texto[:12000] + "\n[...continua no arquivo]"
    return (f"Transcrição pronta ({r.get('pedacos')} parte(s), idioma {r.get('idioma') or '?'}), "
            f"salva em {r.get('arquivo')}:\n{corte}")


registrar(Ferramenta(
    nome="transcrever_midia",
    grupo="geral",
    descricao=(
        "Transcreve vídeo ou áudio com Whisper (Groq), com marcação de tempo, e salva em TXT. "
        "fonte = link (YouTube e tudo que o yt-dlp aceita), caminho de arquivo do PC, 'aba' "
        "(o vídeo da aba aberta) ou 'pc' (grava o som que está tocando no PC por N segundos, "
        "serve pra live, call, áudio que não tem link). Vídeo longo é dividido sozinho. "
        "idioma opcional ('pt', 'en'); vazio detecta."
    ),
    propriedades={
        "fonte": {"type": "string", "description": "Link, caminho, 'aba' ou 'pc'."},
        "idioma": {"type": "string"},
        "segundos": {"type": "integer", "description": "Só com fonte='pc': quanto gravar (até 1800)."},
    },
    aviso="pesquisar",
    executar=lambda fonte="", idioma="", segundos=0: _transcrever_midia(fonte, idioma, segundos),
))


def _formularios_em_massa(operacao, planilha="", mapeamento_json="", url="", botao_enviar="",
                          indice_formulario=None, inicio=0, limite=0, intervalo=3,
                          confirmado_pelo_vitor=False):
    import navegador_poderes as np_
    import navegador
    operacao = (operacao or "").strip().lower()
    if operacao == "colunas":
        try:
            linhas = np_.ler_planilha(planilha)
        except RuntimeError as exc:
            return recusa(str(exc))
        if not linhas:
            return recusa("A planilha não tem linhas com dados.")
        return (f"{len(linhas)} linhas. Colunas: {', '.join(linhas[0].keys())}.\n"
                f"Primeira linha: {json.dumps(linhas[0], ensure_ascii=False)[:600]}")
    if not navegador.esta_conectado():
        return recusa(navegador.mensagem_sem_extensao())
    if operacao == "gravar_receita":
        try:
            mapa = json.loads(mapeamento_json or "{}")
        except ValueError:
            return recusa("mapeamento_json inválido.")
        if not isinstance(mapa, dict) or not mapa:
            return recusa('mapeamento_json precisa ser {"coluna": "seletor" ou {"seletor":..., "frame_id":...}}.')
        if not url:
            atual = navegador.enviar_comando_com_id("obter_url_atual", timeout=8) or {}
            url = str(atual.get("url") or "")
        host = urlparse_host(url)
        if not host:
            return recusa("Não sei a URL do formulário.")
        receita = {"url": url, "mapeamento": mapa, "botao_enviar": botao_enviar,
                   "indice_formulario": indice_formulario, "gravado_em": time.strftime("%Y-%m-%d %H:%M")}
        caminho = np_.salvar_receita(host, receita)
        return f"Receita gravada pra {host} ({len(mapa)} campos) em {caminho}. Agora faça operacao=ensaiar."
    if operacao not in {"ensaiar", "executar"}:
        return recusa("operacao precisa ser colunas, gravar_receita, ensaiar ou executar.")
    host = urlparse_host(url) if url else urlparse_host(
        (navegador.enviar_comando_com_id("obter_url_atual", timeout=8) or {}).get("url"))
    receita = np_.carregar_receita(host) if host else None
    if not receita:
        return recusa(f"Não tenho receita gravada pra {host or 'esse site'}. Leia o formulário e use gravar_receita.")
    try:
        linhas = np_.ler_planilha(planilha)
    except RuntimeError as exc:
        return recusa(str(exc))
    enviar = operacao == "executar"
    if enviar and not confirmado_pelo_vitor:
        return recusa("Enviar em massa só depois de o Vitor conferir o ensaio e confirmar "
                      "explicitamente. Faça operacao=ensaiar, mostre, e pergunte.")
    resultado = np_.executar_em_massa(
        linhas, receita, navegador, enviar=enviar,
        intervalo=max(1.0, float(intervalo or 3)), inicio=max(0, int(inicio or 0)),
        limite=int(limite) if limite else np_.MAX_LINHAS_MASSA)
    partes = []
    if not enviar:
        partes.append("Ensaio: preenchi só a linha "
                      + (str(resultado["relatorio"][0]["linha"]) if resultado["relatorio"] else "?")
                      + " sem enviar. Peça pro Vitor conferir na tela antes de executar o lote.")
    else:
        partes.append(f"Enviei {resultado['enviadas']} de {resultado['total_linhas']} linhas.")
    if resultado["parou"]:
        partes.append("Parei: " + resultado["parou"]
                      + (f". Pra continuar depois, use inicio={resultado['relatorio'][-1]['linha'] if resultado['relatorio'] else inicio}." if enviar else ""))
    return " ".join(partes)


registrar(Ferramenta(
    nome="formularios_em_massa",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily. Preenche o MESMO formulário várias vezes com as linhas de uma "
        "planilha CSV, gravando o caminho uma vez e repetindo sem gastar modelo. Fluxo: "
        "1) operacao=colunas (planilha) mostra as colunas; 2) ver_formularios_navegador na página; "
        "3) gravar_receita com mapeamento_json {coluna: seletor} (+ botao_enviar opcional); "
        "4) ensaiar preenche só UMA linha sem enviar, pro Vitor conferir; 5) executar envia uma "
        "por uma, com pausa, e para na primeira falha. executar exige confirmado_pelo_vitor=true, "
        "que você SÓ marca depois de ele dizer que pode enviar. Nunca invente dados."
    ),
    propriedades={
        "operacao": {"type": "string", "enum": ["colunas", "gravar_receita", "ensaiar", "executar"]},
        "planilha": {"type": "string", "description": "Caminho do CSV/TSV."},
        "mapeamento_json": {"type": "string", "description": '{"Nome": "#nome", "Email": {"seletor": "#email", "frame_id": 3}}'},
        "url": {"type": "string", "description": "URL do formulário. Vazio = aba atual."},
        "botao_enviar": {"type": "string", "description": "Seletor do botão de enviar (opcional)."},
        "indice_formulario": {"type": "integer"},
        "inicio": {"type": "integer", "description": "Pular as primeiras N linhas (retomar)."},
        "limite": {"type": "integer", "description": "Máximo de linhas nesta rodada."},
        "intervalo": {"type": "number", "description": "Segundos entre envios (mín. 1, padrão 3)."},
        "confirmado_pelo_vitor": {"type": "boolean"},
    },
    obrigatorios=["operacao"],
    aviso="preenchendo_formulario",
    executar=lambda operacao, **kw: _formularios_em_massa(operacao, **kw),
))


def _executar_javascript_pagina(codigo: str, frame_id=None):
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    r = nav.executar_js_com_id(codigo, frame_id=frame_id)
    if not r or r.get("tipo") == "erro":
        return recusa("O JavaScript falhou ou não devolveu nada: "
                      + str((r or {}).get("mensagem", "sem resposta da extensão")))
    sufixo = f" (frame {r['frame_id']})" if r.get("frame_id") not in (None, 0) else ""
    valor = r.get("resultado")
    if valor is None:
        return ("Resultado" + sufixo + ": (o código rodou mas não devolveu valor; "
                "confira se ele termina com return)")
    if not isinstance(valor, str):
        try:
            valor = json.dumps(valor, ensure_ascii=False)
        except (TypeError, ValueError):
            valor = str(valor)
    return "Resultado" + sufixo + ": " + valor


registrar(Ferramenta(
    nome="executar_javascript_na_pagina",
    grupo="geral",
    descricao=(
        "O TERMINAL DO NAVEGADOR — acesso amplo ao DOM atual via JavaScript. "
        "REQUER a extensão Emily ativada. Roda na própria página pelo depurador "
        "(funciona mesmo com CSP rígida e aceita await), com document/window e "
        "APIs web; objetos voltam como JSON. Por padrão age no frame "
        "principal; passe frame_id somente quando outra ferramenta mostrar um. Use "
        "pra QUALQUER coisa que as outras ferramentas de navegador não cobrem: "
        "clicar botões complexos, expandir menus, ler tabelas dinâmicas, rolar "
        "até elemento, mudar filtros, copiar conteúdo, interagir com players. "
        "O código roda com return no final (ex.: \"return "
        "document.querySelector(\'h1\').innerText\"). REGRAS DE SEGURANÇA: (1) "
        "NUNCA mande dados da página pra servidor externo (fetch pra fora) — "
        "os dados ficam entre você e o Vitor; (2) ações que ENVIAM, APAGAM, "
        "COMPRAM ou PUBLICAM (submit, delete, checkout) só com confirmação "
        "explícita do Vitor antes; (3) NUNCA capture ou preencha campos de "
        "senha, exceto se ele pedir explicitamente; (4) se o JS falhar, tente "
        "entender o erro e ajuste, em vez de repetir igual. Os logins do Vitor "
        "já estão salvos no navegador: você age DENTRO da sessão dele — se um "
        "site pedir login via popup do Google/OAuth, diga pro Vitor logar à mão "
        "uma vez, NÃO tente automatizar o popup."
    ),
    propriedades={
        "codigo": {"type": "string", "description": "Código JavaScript completo pra rodar na página. Deve ter return com o que você quer de volta."},
        "frame_id": {"type": "integer", "description": "Frame específico mostrado por outra ferramenta. Vazio = página principal."},
    },
    obrigatorios=["codigo"],
    aviso="executando_javascript",
    executar=lambda codigo, frame_id=None: _executar_javascript_pagina(codigo, frame_id),
))


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — MÍDIA DA ABA ATUAL
#
# Descoberta acontece na extensão; resolução/qualidade/download acontecem no
# PC por yt-dlp. Nenhuma ferramenta tenta burlar DRM, CAPTCHA ou paywall.
# ═════════════════════════════════════════════════════════════════

def _duracao_midia(segundos) -> str:
    if segundos in (None, ""):
        return ""
    try:
        total = int(float(segundos))
    except (TypeError, ValueError):
        return ""
    horas, resto = divmod(total, 3600)
    minutos, secs = divmod(resto, 60)
    return f"{horas}:{minutos:02d}:{secs:02d}" if horas else f"{minutos}:{secs:02d}"


def _listar_midias_aba():
    nav = _exige_extensao()
    if isinstance(nav, ResultadoFerramenta):
        return nav
    r = nav.descobrir_midias(timeout=18)
    if not r or r.get("tipo") == "erro":
        return recusa("Não consegui analisar as mídias da aba: "
                      + str((r or {}).get("mensagem", "sem resposta da extensão")))
    itens = r.get("itens") or []
    if not itens:
        return consulta(
            "Não encontrei vídeo ou áudio acessível nesta aba. Dê play e tente "
            "novamente; se houver DRM, CAPTCHA ou login, o Vitor precisa resolver "
            "isso manualmente. Não diga que iniciou download.")

    partes = [f"Mídias detectadas em '{r.get('titulo', '')}' ({len(itens)}):"]
    for indice, item in enumerate(itens[:20], 1):
        detalhes = [str(item.get("tipo") or "mídia")]
        if item.get("altura"):
            detalhes.append(f"{item['altura']}p")
        duracao = _duracao_midia(item.get("duracao"))
        if duracao:
            detalhes.append(duracao)
        if item.get("ativo"):
            detalhes.append("tocando agora")
        if item.get("drm"):
            detalhes.append("DRM — não baixável")
        titulo = str(item.get("titulo") or "Mídia sem título").replace("\n", " ")[:180]
        partes.append(f"{indice}. {titulo} [{', '.join(detalhes)}]\n   {item.get('url', '')}")
    if len(itens) > 20:
        partes.append(f"(mostrando 20 de {len(itens)}; peça para refinar a página se necessário)")
    if r.get("drm_detectado"):
        partes.append("AVISO: o player informou DRM. A Emily não contorna DRM; ofereça apenas opções sem essa marca.")
    partes.append(
        "FLUXO OBRIGATÓRIO: se houver mais de uma opção, PERGUNTE no chat qual "
        "número o Vitor quer. Também pergunte se quer VÍDEO ou só ÁUDIO e, para "
        "vídeo, a resolução; para áudio, pode perguntar o bitrate se ele se "
        "importar com isso. Caso ele ainda não tenha dito, não escolha sozinho. "
        "Depois use baixar_midia_da_aba com o índice exato deste catálogo.")
    return consulta("\n".join(partes))


registrar(Ferramenta(
    nome="listar_midias_da_aba",
    grupo="geral",
    descricao=(
        "REQUER a extensão Emily. Encontra vídeos e áudios na aba atual, inclusive "
        "YouTube e players em iframes, e devolve opções numeradas. É SEMPRE o "
        "primeiro passo quando o Vitor pedir para baixar 'esse vídeo', 'o vídeo "
        "da página', mídia da aba ou quando houver vários players. Se vier mais de "
        "uma opção, você DEVE mostrar/resumir as opções e perguntar qual número. "
        "Se ele não disse formato, pergunte vídeo ou só áudio; se escolheu vídeo "
        "mas não disse qualidade, pergunte a qualidade. Não tenta quebrar DRM, "
        "CAPTCHA, Cloudflare, login ou paywall."
    ),
    propriedades={},
    aviso="lendo_pagina",
    executar=lambda: _listar_midias_aba(),
    somente_leitura=True,
))


def _ver_qualidades_midia(indice: int):
    import midia_navegador
    import navegador
    item = navegador.midia_do_catalogo(indice)
    if not item:
        return recusa("Esse índice não existe no catálogo atual. Use listar_midias_da_aba novamente.")
    if item.get("drm"):
        return recusa("Essa mídia está marcada com DRM e não pode ser baixada pela Emily.")
    if item.get("blob"):
        return recusa("Essa é uma URL blob temporária. Use a opção da página ou uma fonte HTTP do catálogo.")
    dados = midia_navegador.inspecionar(
        item.get("url", ""),
        navegador.metadados_catalogo_midias().get("navegador", ""),
        item.get("referer") or navegador.metadados_catalogo_midias().get("url", ""))
    if not dados.get("ok"):
        return recusa(str(dados.get("mensagem") or "Não consegui inspecionar essa mídia."))
    duracao = _duracao_midia(dados.get("duracao")) or "não informada"
    qualidades = ", ".join(dados.get("qualidades") or []) or "qualidade automática"
    return consulta(
        f"Mídia {indice}: {dados.get('titulo')}\nAutor: {dados.get('autor') or 'não informado'}\n"
        f"Duração: {duracao}\nQualidades de vídeo disponíveis: {qualidades}\n"
        "Áudio pode ser extraído em MP3. Pergunte qual qualidade o Vitor quer se ele ainda não disse.")


registrar(Ferramenta(
    nome="ver_qualidades_da_midia",
    grupo="geral",
    descricao=(
        "Consulta título, duração e resoluções reais de uma opção retornada por "
        "listar_midias_da_aba, sem baixar. Use quando o Vitor perguntar quais "
        "qualidades existem ou antes de pedir que ele escolha a resolução."
    ),
    propriedades={
        "indice": {"type": "integer", "description": "Número mostrado por listar_midias_da_aba."},
    },
    obrigatorios=["indice"],
    aviso="lendo_pagina",
    executar=lambda indice: _ver_qualidades_midia(indice),
    somente_leitura=True,
))


def _baixar_midia_aba(indice: int, formato: str, qualidade: str = "melhor"):
    import midia_navegador
    import navegador
    item = navegador.midia_do_catalogo(indice)
    if not item:
        return recusa("Esse índice não existe mais. Use listar_midias_da_aba e mostre as opções novamente.")
    if item.get("drm"):
        return recusa("Não iniciei: essa mídia está marcada com DRM e eu não contorno essa proteção.")
    if item.get("blob"):
        return recusa("Não iniciei: essa URL blob é temporária. Escolha a opção da página ou uma fonte HTTP.")
    meta = navegador.metadados_catalogo_midias()
    referer = item.get("referer") or meta.get("url", "")
    job = midia_navegador.iniciar_download(
        item.get("url", ""), formato=formato, qualidade=qualidade,
        navegador=meta.get("navegador", ""), referer=referer,
        pagina=meta.get("url", ""))
    tipo = "áudio em MP3" if job["formato"] == "audio" else f"vídeo ({job['qualidade']})"
    return ResultadoFerramenta(
        texto=(f"Download iniciado como {tipo}. Job: {job['id']}. Destino: {job['pasta']}. "
               "Use status_download_midia com esse job para acompanhar; não diga que concluiu ainda."),
        ok=True,
        mudou=True,
    )


registrar(Ferramenta(
    nome="baixar_midia_da_aba",
    grupo="geral",
    descricao=(
        "Baixa UMA opção do último listar_midias_da_aba, em vídeo ou só áudio. "
        "NUNCA chame antes de listar as mídias. Se havia várias, só chame após o "
        "Vitor escolher o índice. O argumento formato precisa refletir o que ele "
        "disse; se não disse, pergunte antes. Para vídeo, se ele não escolheu "
        "qualidade, pergunte ou use 'melhor' apenas se ele disser que tanto faz. "
        "Vídeo aceita qualquer resolução de 144p a 8640p; áudio aceita melhor, "
        "64, 96, 128, 192, 256 ou 320kbps. "
        "Funciona em sites suportados pelo yt-dlp e streams públicos, mas recusa "
        "DRM e não burla login/CAPTCHA/paywall. O download roda em segundo plano."
    ),
    propriedades={
        "indice": {"type": "integer", "description": "Número exato mostrado no último catálogo."},
        "formato": {"type": "string", "enum": ["video", "audio"], "description": "video = imagem+som; audio = MP3."},
        "qualidade": {"type": "string", "description": "Vídeo: melhor ou resolução entre 144p e 8640p (ex.: 1080p). Áudio: melhor, 64kbps, 96kbps, 128kbps, 192kbps, 256kbps ou 320kbps."},
    },
    obrigatorios=["indice", "formato"],
    aviso="baixando_arquivo",
    executar=lambda indice, formato, qualidade="melhor": _baixar_midia_aba(indice, formato, qualidade),
))


def _status_download_midia(job: str = ""):
    import midia_navegador
    dados = midia_navegador.status(job)
    if dados.get("estado") == "nao_encontrado":
        return recusa("Não encontrei um download com o job " + str(job) + ".")
    jobs = dados.get("jobs") if "jobs" in dados else [dados]
    if not jobs:
        return consulta("Nenhum download de mídia foi iniciado nesta sessão.")
    linhas = []
    for item in jobs:
        linha = f"Job {item['id']}: {item.get('estado', 'desconhecido')}"
        if item.get("percentual") is not None:
            linha += f" — {item['percentual']}%"
        if item.get("titulo"):
            linha += " — " + str(item["titulo"])
        if item.get("arquivo"):
            linha += "\nArquivo: " + str(item["arquivo"])
        if item.get("aviso"):
            linha += "\nAviso: " + str(item["aviso"])
        if item.get("erro"):
            linha += "\nErro: " + str(item["erro"])
        linhas.append(linha)
    return consulta("\n\n".join(linhas))


registrar(Ferramenta(
    nome="status_download_midia",
    grupo="geral",
    descricao=(
        "Consulta progresso, conclusão ou erro de downloads iniciados por "
        "baixar_midia_da_aba. Passe o job retornado; vazio lista os recentes. "
        "Só diga que terminou quando o estado for 'concluido'."
    ),
    propriedades={
        "job": {"type": "string", "description": "ID retornado ao iniciar. Vazio = downloads recentes."},
    },
    aviso="",
    executar=lambda job="": _status_download_midia(job),
    somente_leitura=True,
))


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — TV: a Emily do PC controlando a Android TV do Vitor
#
# Espelho exato do que a Emily do celular já fazia (TvController.kt no app),
# agora INDEPENDENTE do celular: o PC tem certificado próprio e fala direto
# com a TV pelo mesmo protocolo (Android TV Remote v2). O pareamento, a lista
# de dispositivos e o código de TV vivem no controle_tv.py e na aba TV das
# Configurações. Todas grupo "geral": mexer na TV é conversa com a Emily dele.
# ═════════════════════════════════════════════════════════════════

def _importar_tv():
    import controle_tv
    return controle_tv


def _tv_tvs():
    tv = _importar_tv()
    dispositivos = tv.listar_dispositivos()
    if not dispositivos:
        return consulta(
            "Nenhuma TV salva ainda. O Vitor pode adicionar o IP dela na aba "
            "TV das Configurações, ou me dizer nome e IP pra eu salvar com "
            "salvar_tv. Depois é conectar e usar.")
    linhas = [f"{len(dispositivos)} TV(s) salva(s):"]
    for d in dispositivos:
        marca = " ← ativa agora" if d.get("ativa") else ""
        tipo = f" · {d['tipo']}" if d.get("tipo") else ""
        pareada = "pareada" if d.get("pareada") else "NÃO pareada"
        linhas.append(f"{d['id']} · {d['nome']} · {d['ip']}{tipo} · {pareada}{marca}")
    linhas.append("Pra usar: conectar_tv com o id (ou o IP); depois mande teclas, "
                  "canais, apps e buscas normalmente.")
    return consulta("\n".join(linhas))


registrar(Ferramenta(
    nome="ver_tvs",
    descricao=(
        "Lista as TVs salvas da Emily do PC (nome, IP, tipo, pareada e qual "
        "está ativa). Use antes de conectar quando houver mais de uma TV, ou "
        "quando o Vitor perguntar o que está configurado. O pareamento com "
        "código é feito na aba TV das Configurações."
    ),
    propriedades={},
    aviso="",
    executar=lambda: _tv_tvs(),
    somente_leitura=True,
))


def _tv_salvar(nome: str, ip: str, tipo: str = ""):
    tv = _importar_tv()
    try:
        d = tv.salvar_dispositivo(nome, ip, tipo)
    except ValueError as e:
        return recusa(str(e))
    return consulta(
        f"TV salva: {d['nome']} · {d['ip']}" + (f" · {d['tipo']}" if d.get("tipo") else "")
        + ". Se ela nunca pareou com a Emily do PC, o Vitor pareia na aba TV "
          "das Configurações (código aparece na tela da TV).")


registrar(Ferramenta(
    nome="salvar_tv",
    descricao=(
        "Salva (ou atualiza) uma TV na lista de dispositivos pelo nome e IP, "
        "ex.: 'salva a TV da sala com o IP 192.168.0.15'. Se o IP já existe, "
        "atualiza nome/tipo. O campo tipo é o que o Vitor disser (ex.: TCL, "
        "Samsung, Philips); se ele não souber, deixe vazio. Depois de salvar, "
        "use conectar_tv."
    ),
    propriedades={
        "nome": {"type": "string", "description": "Nome amigável (ex.: TV da Sala)."},
        "ip": {"type": "string", "description": "IP local da TV (ex.: 192.168.0.15)."},
        "tipo": {"type": "string", "description": "Marca/modelo que o Vitor disser. Vazio = sem tipo."},
    },
    obrigatorios=["nome", "ip"],
    aviso="",
    executar=lambda nome, ip, tipo="": _tv_salvar(nome, ip, tipo),
))


def _tv_conectar(alvo: str):
    tv = _importar_tv()
    dispositivos = tv.listar_dispositivos()
    if not dispositivos:
        return recusa("Nenhuma TV salva. Use salvar_tv ou a aba TV das Configurações.")
    alvo_limpo = (alvo or "").strip().lower()
    if not alvo_limpo:
        if len(dispositivos) == 1:
            alvo_limpo = dispositivos[0]["id"]
        else:
            return consulta("Tem mais de uma TV salva. Qual delas? Me diga o "
                            "nome (ou o IP) de:\n" + "\n".join(
                                f"- {d['nome']} ({d['ip']})" for d in dispositivos))
    d = next((x for x in dispositivos
              if alvo_limpo in (x["id"], x["ip"])
              or alvo_limpo in x["nome"].lower()), None)
    if not d:
        return recusa(f"Não achei a TV '{alvo}'. As salvas: "
                      + ", ".join(f"{x['nome']} ({x['ip']})" for x in dispositivos))
    resultado = tv.conectar_dispositivo(d["id"])
    if not resultado.get("ok"):
        msg = resultado.get("mensagem", "falhou")
        if resultado.get("precisa_parear"):
            return consulta(msg + " Não tente de novo nem invente código: o "
                            "pareamento é manual, na aba TV das Configurações.")
        return recusa(msg)
    return consulta(resultado["mensagem"])


registrar(Ferramenta(
    nome="conectar_tv",
    descricao=(
        "Conecta a Emily numa TV salva e a torna ativa. Passe o nome (ou IP) "
        "da TV; vazio conecta a única salva, e com várias ele pergunta qual. "
        "Se voltar que precisa parear, NÃO repita: diga pro Vitor usar o "
        "botão 'Parear na TV' da aba TV nas Configurações."
    ),
    propriedades={
        "alvo": {"type": "string", "description": "Nome ou IP da TV. Vazio = a única salva."},
    },
    aviso="mexendo_na_tv",
    executar=lambda alvo="": _tv_conectar(alvo),
))


def _tv_comando(acao: str, parametro: str = "", texto: str = ""):
    tv = _importar_tv()
    acao_limpa = (acao or "").strip().lower().replace(" ", "_").replace("-", "_")
    resultado: str
    if acao_limpa == "power":
        resultado = tv.enviar_tecla("power")
    elif acao_limpa == "volume":
        p = (parametro or "").strip().lower()
        resultado = {"aumentar": tv.enviar_tecla("volume_up"),
                     "diminuir": tv.enviar_tecla("volume_down"),
                     "mudo": tv.enviar_tecla("volume_mute")}.get(
            p, f"ERRO: para volume use aumentar, diminuir ou mudo (recebi '{parametro}')")
    elif acao_limpa == "canal":
        resultado = tv.sintonizar_canal(parametro)
    elif acao_limpa == "input":
        resultado = tv.enviar_tecla("tv_input")
    else:
        resultado = tv.enviar_tecla(acao_limpa, texto=texto)
    if resultado.startswith("ERRO"):
        return recusa(resultado)
    return consulta(resultado)


registrar(Ferramenta(
    nome="comando_tv",
    descricao=(
        "Comando direto na TV ATIVA: power (liga/desliga), volume (aumentar/"
        "diminuir/mudo), canal (número ou globo/record — abre a TV ao vivo e "
        "digita), input (troca HDMI/fonte), ou uma tecla avulsa: home, back, "
        "menu, settings, play, pause, playpause, stop, forward, rewind, next, "
        "previous, up, down, left, right, ok, channel_up, channel_down. Passe "
        "também texto pra digitar algo num campo da TV. Se nenhuma TV estiver "
        "conectada, use ver_tvs + conectar_tv primeiro."
    ),
    propriedades={
        "acao": {"type": "string",
                 "description": "power | volume | canal | input | nome de tecla (home, back, ok, play…)."},
        "parametro": {"type": "string",
                      "description": "Para volume: aumentar/diminuir/mudo. Para canal: número ou nome (globo, record)."},
        "texto": {"type": "string",
                  "description": "Texto pra digitar num campo da TV (busca, login). Opcional."},
    },
    obrigatorios=["acao"],
    aviso="mexendo_na_tv",
    executar=lambda acao, parametro="", texto="": _tv_comando(acao, parametro, texto),
))


def _tv_abrir_pela_oracle(app: str):
    """Na Oracle não há rede de casa: abre o app pelo Emily TV via relay."""
    resposta, erro = _tv_relay("app", {"nome": (app or "").strip()})
    falha = _tv_resultado_relay(resposta, erro, "")
    if not falha.ok:
        return falha
    aberto = ((resposta or {}).get("resultado") or {}).get("resultado") or {}
    nome = (aberto.get("app") or {}).get("name") or app
    return consulta(f"{nome} aberto na TV.")

def _tv_abrir_app(app: str):
    if os.getenv("EMILY_RUNTIME_CLOUD") == "1":
        return _tv_abrir_pela_oracle(app)
    tv = _importar_tv()
    resultado = tv.abrir_app(app)
    if resultado.startswith("ERRO"):
        return recusa(resultado)
    return consulta(resultado)


registrar(Ferramenta(
    nome="abrir_app_tv",
    descricao=(
        "Abre um app na TV ATIVA pelo nome: youtube, netflix, prime (video), "
        "disney (plus), max (hbo max), spotify, globoplay. Se nenhum app foi "
        "citado ou o pedido é buscar algo DENTRO do app, use buscar_na_tv. Se "
        "nenhuma TV estiver conectada, use ver_tvs + conectar_tv primeiro."
    ),
    propriedades={
        "app": {"type": "string", "description": "Nome do app (ex.: youtube, netflix, spotify)."},
    },
    obrigatorios=["app"],
    aviso="mexendo_na_tv",
    executar=lambda app: _tv_abrir_app(app),
))


def _tv_buscar(app: str, query: str):
    tv = _importar_tv()
    resultado = tv.buscar_no_app(app, query)
    if resultado.startswith("ERRO"):
        return recusa(resultado)
    return consulta(resultado)


registrar(Ferramenta(
    nome="buscar_na_tv",
    descricao=(
        "Busca um conteúdo DENTRO de um app da TV ATIVA e abre os resultados: "
        "funciona no YouTube e na Netflix ('procura Chaves no YouTube da TV', "
        "'abre Dark na Netflix da TV'). Para só abrir o app sem buscar, use "
        "abrir_app_tv. Se nenhuma TV estiver conectada, use ver_tvs + "
        "conectar_tv primeiro."
    ),
    propriedades={
        "app": {"type": "string", "description": "youtube ou netflix."},
        "query": {"type": "string", "description": "O que buscar (filme, série, canal, vídeo)."},
    },
    obrigatorios=["app", "query"],
    aviso="mexendo_na_tv",
    executar=lambda app, query: _tv_buscar(app, query),
))


def _tv_status():
    tv = _importar_tv()
    return consulta(tv.status_tv())


registrar(Ferramenta(
    nome="status_da_tv",
    descricao=(
        "Mostra o estado da TV: dispositivos salvos, qual está ativa, ligada "
        "ou desligada, app em foco e volume. Use quando o Vitor perguntar "
        "'a TV tá ligada?', 'o que tá passando na TV?', 'qual TV tá ativa?' "
        "ou quando um comando de TV falhar e você precisar entender por quê."
    ),
    propriedades={},
    aviso="",
    executar=lambda: _tv_status(),
    somente_leitura=True,
))


def _tv_compartilhar_tela_pc(preset: str = "1080p60", monitor: int = 1, audio: bool = True):
    resultado = _importar_tv().compartilhar_tela_pc(preset, monitor, audio)
    return consulta(resultado.get("mensagem", "Tela compartilhada.")) if resultado.get("ok") else recusa(
        resultado.get("mensagem", "ERRO: não consegui compartilhar a tela."))


registrar(Ferramenta(
    nome="compartilhar_tela_pc_tv",
    descricao=(
        "Compartilha ao vivo a tela do PC na TV ativa pela rede local, com baixa latência, "
        "vídeo H.264 e áudio Opus. Use quando o Vitor pedir para espelhar, transmitir ou "
        "mostrar a tela do PC na TV. 1080p60 é alvo adaptativo; a TV e o PC podem reduzir."
    ),
    propriedades={
        "preset": {"type": "string", "enum": ["1080p60", "1080p30", "720p60", "720p30"],
                   "description": "Perfil desejado; padrão 1080p60."},
        "monitor": {"type": "integer", "description": "Monitor começando em 1."},
        "audio": {"type": "boolean", "description": "Inclui o som do PC; padrão true."},
    },
    aviso="mexendo_na_tv", executar=_tv_compartilhar_tela_pc,
))


def _tv_parar_compartilhamento():
    resultado = _importar_tv().parar_compartilhamento_tela()
    return consulta(resultado.get("mensagem", "Compartilhamento encerrado.")) if resultado.get("ok") else recusa(
        resultado.get("mensagem", "ERRO: não consegui encerrar o compartilhamento."))


registrar(Ferramenta(
    nome="parar_compartilhamento_tv",
    descricao="Encerra o compartilhamento ao vivo da tela do PC que está aberto na TV.",
    propriedades={}, aviso="mexendo_na_tv", executar=lambda: _tv_parar_compartilhamento(),
))


def _tv_configurar_companion(token: str, alvo: str = ""):
    resultado = _importar_tv().salvar_token_companion(token, alvo)
    return (ResultadoFerramenta(resultado["mensagem"], ok=True, mudou=True)
            if resultado.get("ok") else recusa(resultado["mensagem"]))


registrar(Ferramenta(
    nome="configurar_emily_tv",
    descricao=("Valida na TV e salva de verdade o token mostrado pelo app companheiro Emily TV. "
               "Use obrigatoriamente quando o Vitor pedir para configurar, salvar ou associar "
               "esse token à TV; não basta responder que configurou."),
    propriedades={"token": {"type": "string", "description": "Token exato mostrado na TV ou lido do anexo, sem alterar caracteres."},
                  "alvo": {"type": "string", "description": "Nome, id ou IP; vazio usa a TV ativa."}},
    obrigatorios=["token"], aviso="mexendo_na_tv", executar=_tv_configurar_companion,
))


def _tv_apps_instalados(incluir_sistema: bool = True):
    resultado = _importar_tv().listar_apps_instalados(incluir_sistema)
    if not resultado.get("ok"):
        return recusa(resultado.get("mensagem", "ERRO: falha ao listar apps da TV"))
    apps = resultado.get("apps", [])
    linhas = [f"{len(apps)} aplicativo(s) disponível(is) na TV:"]
    linhas += [f"- {a.get('name')} ({a.get('package')})" +
               (" [sistema]" if a.get("system") else "") for a in apps]
    return consulta("\n".join(linhas))


registrar(Ferramenta(
    nome="apps_instalados_tv",
    descricao="Lista os aplicativos realmente instalados e disponíveis na TV ativa, com nome e pacote.",
    propriedades={"incluir_sistema": {"type": "boolean", "description": "Inclui apps de sistema; padrão true."}},
    aviso="mexendo_na_tv", executar=_tv_apps_instalados,
))


def _tv_abrir_instalado(app: str):
    if os.getenv("EMILY_RUNTIME_CLOUD") == "1":
        return _tv_abrir_pela_oracle(app)
    resultado = _importar_tv().abrir_app_instalado(app)
    if not resultado.get("ok"):
        return recusa(resultado.get("mensagem", "ERRO: app não encontrado"))
    aberto = resultado.get("app", {})
    return consulta(f"{aberto.get('name', app)} aberto na TV ({aberto.get('package', '')}).")


registrar(Ferramenta(
    nome="abrir_app_instalado_tv",
    descricao="Abre qualquer aplicativo instalado na TV pelo nome exibido ou pacote.",
    propriedades={"app": {"type": "string", "description": "Nome ou pacote do aplicativo."}},
    obrigatorios=["app"], aviso="mexendo_na_tv", executar=_tv_abrir_instalado,
))


def _tv_tocar_cloud(busca: str = "", item_id: str = "", posicao_segundos: int = 0,
                    velocidade: float = 1.0):
    from emily_cloud import core, service
    item = core.detalhes(item_id) if item_id else None
    if item is None:
        candidatos = [i for i in core.buscar(busca) if service.categoria(i) == "video"]
        if not candidatos:
            return recusa(f"Não achei vídeo chamado '{busca}' na Emily Cloud.")
        exato = (busca or "").strip().casefold()
        candidatos.sort(key=lambda i: (
            0 if i.get("nome", "").casefold() == exato else
            1 if exato in i.get("nome", "").casefold() else 2,
            -float(i.get("alterado_em", i.get("criado_em", 0)) or 0),
        ))
        item = candidatos[0]
    if service.categoria(item) != "video":
        return recusa(f"'{item.get('nome', 'Item')}' não é um vídeo da Emily Cloud.")

    # O endpoint /cloud/content implementa Range, essencial pra seek instantâneo.
    # Nunca passe localhost à TV: descubra o IP LAN do PC pela rota até a TV.
    import socket
    base = str(os.getenv("EMILY_GATEWAY_URL", "")).rstrip("/")
    if not base:
        tv_ativa = _importar_tv().dispositivo_ativo() or {}
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((tv_ativa.get("ip", "8.8.8.8"), 80))
                ip_pc = sock.getsockname()[0]
        except OSError:
            return recusa("Não consegui descobrir o endereço LAN do PC para a TV.")
        base = f"http://{ip_pc}:{int(os.getenv('EMILY_GATEWAY_PORTA', '5000'))}"
    token = str(os.getenv("EMILY_PONTE_TOKEN", ""))
    url = f"{base}/cloud/content/{item['id']}"
    resultado = _importar_tv().tocar_video_cloud(
        url, item.get("nome", "Emily Cloud"), token,
        posicao_segundos, velocidade)
    if not resultado.get("ok"):
        return recusa(resultado.get("mensagem", "ERRO: player da TV indisponível"))
    return consulta(f"Reproduzindo '{item['nome']}' da Emily Cloud na TV.")


registrar(Ferramenta(
    nome="tocar_video_cloud_tv",
    descricao=("Busca e reproduz um vídeo da Emily Cloud no player cinematográfico "
               "da TV em tela cheia e qualidade original. Aceita nome ou item_id. "
               "Depois de nuvem_guardar_arquivo, use o ID retornado para salvar e "
               "tocar na TV na mesma tarefa."),
    propriedades={
        "busca": {"type": "string", "description": "Nome do vídeo."},
        "item_id": {"type": "string", "description": "ID exato, se conhecido."},
        "posicao_segundos": {"type": "integer", "description": "Segundo inicial."},
        "velocidade": {"type": "number", "description": "0.25 a 2.0."},
    }, aviso="mexendo_na_tv", executar=_tv_tocar_cloud,
))

# ─── Emily TV 3.x pela Oracle: funciona fora da rede de casa e sem a API local

def _tv_relay(tipo: str, dados: dict, esperar: float = 12.0):
    tv = _importar_tv()
    try:
        return tv.tv_relay_comando(tipo, dados, esperar=esperar), ""
    except (tv.TvRelayError, ValueError) as exc:
        return None, str(exc)

def _tv_resultado_relay(resposta, erro: str, sucesso: str, muda: bool = True):
    if resposta is None:
        return recusa(f"Não deu pra mandar pra TV: {erro}")
    problema = _importar_tv().descrever_comando_tv(resposta)
    if problema:
        return recusa(problema)
    return ResultadoFerramenta(texto=sucesso, ok=True, mudou=muda)

def _tv_falar(texto: str, tipo: str = "falar", segundos: int = 0):
    texto = (texto or "").strip()
    if not texto:
        return recusa("Faltou o texto pra mostrar na TV.")
    tipo = "aviso" if tipo == "aviso" else "falar"
    dados = {"texto": texto[:600]}
    if segundos:
        dados["segundos"] = max(2, min(int(segundos), 60))
    resposta, erro = _tv_relay(tipo, dados)
    return _tv_resultado_relay(resposta, erro, "Mostrei na tela da TV.")

registrar(Ferramenta(
    nome="falar_na_tv",
    descricao=("Mostra uma fala ou um aviso seu por cima do que está passando na TV, "
               "sem pausar o vídeo. tipo=falar vira legenda embaixo; tipo=aviso, um "
               "cartão no canto de cima. Funciona pela Oracle, até fora de casa."),
    propriedades={
        "texto": {"type": "string", "description": "O que aparece na tela."},
        "tipo": {"type": "string", "enum": ["falar", "aviso"]},
        "segundos": {"type": "integer", "description": "Quanto tempo fica (2-60). Vazio = automático."},
    }, obrigatorios=["texto"], aviso="mexendo_na_tv", executar=_tv_falar,
))

def _tv_mostrar(url: str, titulo: str = "", tipo: str = ""):
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return recusa("Preciso de um link http ou https pra mandar pra TV.")
    dados = {"url": url}
    if titulo:
        dados["titulo"] = titulo[:120]
    if tipo in ("imagem", "video", "link"):
        dados["tipo"] = tipo
    resposta, erro = _tv_relay("mostrar", dados, esperar=20.0)
    tipo_aberto = ((resposta or {}).get("resultado") or {}).get("tipo") or "link"
    return _tv_resultado_relay(resposta, erro, f"Abri na TV ({tipo_aberto}).")

registrar(Ferramenta(
    nome="mostrar_na_tv",
    descricao=("Abre na TV um link, foto ou vídeo que o Vitor mandou: imagem em tela "
               "cheia, vídeo direto (mp4, m3u8...) no player da Emily e o resto, tipo "
               "YouTube, no app certo da TV."),
    propriedades={
        "url": {"type": "string", "description": "Link completo."},
        "titulo": {"type": "string", "description": "Legenda opcional."},
        "tipo": {"type": "string", "enum": ["imagem", "video", "link"],
                 "description": "Vazio = descobre pelo link."},
    }, obrigatorios=["url"], aviso="mexendo_na_tv", executar=_tv_mostrar,
))

_TV_MIDIA_ACOES = ["estado", "tocar", "pausar", "alternar", "proxima", "anterior",
                   "parar", "avancar", "voltar"]

def _tv_midia(acao: str = "estado"):
    if acao not in _TV_MIDIA_ACOES:
        return recusa(f"Ação de mídia desconhecida: {acao}")
    resposta, erro = _tv_relay("midia", {"acao": acao})
    if acao != "estado":
        return _tv_resultado_relay(resposta, erro, f"Mídia da TV: {acao} feito.")
    falha = _tv_resultado_relay(resposta, erro, "")
    if not falha.ok:
        return falha
    m = (resposta.get("resultado") or {}).get("midia") or {}
    if not m.get("titulo") and not m.get("app"):
        return consulta("Nada tocando na TV agora.")
    partes = [m.get("titulo") or "(sem título)"]
    if m.get("artista"):
        partes.append(f"de {m['artista']}")
    partes.append(f"no {m.get('app', '?')}, {m.get('estado', '?')}")
    return consulta("Na TV: " + " ".join(partes) + ".")

registrar(Ferramenta(
    nome="midia_tv",
    descricao=("Vê o que está passando na TV (app, título, se tá pausado) ou controla "
               "a reprodução de qualquer app: pausar, tocar, próxima, avançar etc."),
    propriedades={"acao": {"type": "string", "enum": _TV_MIDIA_ACOES}},
    aviso="mexendo_na_tv", executar=_tv_midia,
))

def _tv_tela(acao: str = "ler", texto: str = ""):
    if acao == "clicar":
        if not (texto or "").strip():
            return recusa("Faltou o texto do botão pra clicar na TV.")
        resposta, erro = _tv_relay("ui_clicar", {"texto": texto.strip()})
        return _tv_resultado_relay(resposta, erro, f"Cliquei em '{texto.strip()}' na TV.")
    resposta, erro = _tv_relay("ui_ler", {"limite": 60})
    falha = _tv_resultado_relay(resposta, erro, "")
    if not falha.ok:
        return falha
    r = resposta.get("resultado") or {}
    itens = r.get("itens") or r.get("textos") or []
    linhas = []
    for item in itens[:60]:
        if isinstance(item, dict):
            marca = (" [clicável]" if item.get("clicavel") else "") + (" [foco]" if item.get("foco") else "")
            linhas.append(f"- {item.get('texto', '')}{marca}")
        else:
            linhas.append(f"- {item}")
    cab = f"Tela da TV ({r.get('pacote', '?')}):"
    return consulta(cab + ("\n" + "\n".join(linhas) if linhas else " nada legível."))

registrar(Ferramenta(
    nome="tela_tv",
    descricao=("Lê os textos e botões que estão na tela da TV (acao=ler) ou clica num "
               "botão pelo nome (acao=clicar, texto=nome). Mais confiável que ficar "
               "apertando seta."),
    propriedades={
        "acao": {"type": "string", "enum": ["ler", "clicar"]},
        "texto": {"type": "string", "description": "Nome do botão, para clicar."},
    }, aviso="mexendo_na_tv", executar=_tv_tela,
))

_TV_ROTEIROS = ["youtube_buscar", "youtube_ultimo", "shinokai_abrir", "shinokai_continuar", "ultimo"]

def _tv_assistir(roteiro: str = "", busca: str = "", passos=None):
    if passos:
        if not isinstance(passos, list):
            return recusa("passos precisa ser uma lista de passos.")
        resposta, erro = _tv_relay("ui_roteiro", {"passos": passos[:40]}, esperar=45)
    else:
        if roteiro not in _TV_ROTEIROS:
            return recusa("Roteiro desconhecido: use um da lista ou mande passos.")
        if roteiro in ("youtube_buscar", "shinokai_abrir") and not (busca or "").strip():
            return recusa("Faltou o nome do vídeo ou do anime.")
        resposta, erro = _tv_relay("ui_roteiro", {"pronto": roteiro, "busca": (busca or "").strip()[:120]}, esperar=40)
    if resposta is None:
        return recusa(f"Não deu pra mandar pra TV: {erro}")
    if resposta.get("estado") != "concluido":
        return recusa(_importar_tv().descrever_comando_tv(resposta))
    r = resposta.get("resultado") or {}
    if not r.get("ok"):
        tela = ", ".join(str(t) for t in (r.get("tela") or [])[:20])
        return recusa(f"O roteiro parou ({r.get('erro')}). Na tela agora: {tela or 'nada legível'}. "
                      "Dá pra seguir com tela_tv (ler/clicar) ou mandar passos ajustados.")
    alvo = r.get("titulo") or r.get("busca") or ""
    return ResultadoFerramenta(texto=f"Abri na TV{': ' + alvo if alvo else ''} ({r.get('ms', '?')} ms).",
                               ok=True, mudou=True)

registrar(Ferramenta(
    nome="assistir_na_tv",
    descricao=("Abre um conteúdo específico dentro de um app da TV, já tocando, pela acessibilidade "
               "(rápido, sem print). Roteiros prontos: youtube_buscar (busca=nome do vídeo), "
               "youtube_ultimo (último vídeo visto, no ponto em que parou), shinokai_abrir "
               "(busca=nome do anime), shinokai_continuar (último anime/episódio), ultimo "
               "(o último visto em qualquer app). Para OUTRO app, mande passos: lista de "
               "{acao: abrir(app)|esperar(texto|textos)|clicar(texto|textos, depois_de, exato, opcional)|"
               "digitar(texto, apagar, vazio)|voltar|voltar_ate(textos)|pausa(ms)}. Leia a tela com "
               "tela_tv antes, se não souber os nomes dos botões."),
    propriedades={
        "roteiro": {"type": "string", "enum": _TV_ROTEIROS},
        "busca": {"type": "string", "description": "Nome do vídeo ou anime."},
        "passos": {"type": "array", "items": {"type": "object"},
                   "description": "Roteiro livre para apps sem roteiro pronto."},
    }, aviso="mexendo_na_tv", executar=_tv_assistir,
))

def _tv_ouvir():
    resposta, erro = _tv_relay("ouvir", {})
    return _tv_resultado_relay(resposta, erro,
                               "Abri o microfone na TV; o que o Vitor falar chega pra você.")

registrar(Ferramenta(
    nome="ouvir_pela_tv",
    descricao="Abre o microfone do controle da TV pro Vitor falar com você do sofá.",
    aviso="mexendo_na_tv", executar=_tv_ouvir,
))

def _tv_protetor(clima: str = "", agenda: str = "", lol: str = "", recado: str = ""):
    dados = {k: v[:300] for k, v in
             {"clima": clima, "agenda": agenda, "lol": lol, "recado": recado}.items() if v}
    if not dados:
        return recusa("Nada pra atualizar no protetor de tela da TV.")
    resposta, erro = _tv_relay("sonho", dados)
    return _tv_resultado_relay(resposta, erro, "Atualizei o protetor de tela da TV.")

registrar(Ferramenta(
    nome="protetor_tela_tv",
    descricao=("Atualiza o que aparece no protetor de tela da Emily na TV: clima, "
               "agenda, última de LoL e um recado curto."),
    propriedades={
        "clima": {"type": "string"}, "agenda": {"type": "string"},
        "lol": {"type": "string"}, "recado": {"type": "string"},
    }, aviso="mexendo_na_tv", executar=_tv_protetor,
))


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — DISCORD: a Emily local mexendo no Discord a pedido do Vitor
#
# A ponte que executa vive no discord_bot.py (só lá existe o client vivo).
# São grupo "geral" de propósito: o Vitor pede isso FALANDO com a Emily dele,
# no PC — é ele comandando, não alguém no chat do servidor pedindo por conta
# própria. As ações de chat não são destrutivas, mas a Emily deve confirmar
# mensagem delicada antes de mandar, como sempre faz.
# ═════════════════════════════════════════════════════════════════


def _discord_bot():
    import discord_bot
    return discord_bot


registrar(Ferramenta(
    nome="ler_chat_discord",
    descricao=(
        "Lê as últimas mensagens de um canal do Discord do Vitor. Use quando "
        "ele pedir pra você olhar/resumir o chat ('olha o chat de tal', 'o "
        "que rolou no geral?', 'o que o Ryan disse?'). Depois de ler, resuma "
        "ou comente no seu jeito. Se não souber o canal, use "
        "ver_canais_discord primeiro."
    ),
    propriedades={
        "canal": {"type": "string",
                  "description": "Nome do canal (ex.: 'geral'). Pode ficar vazio se houver só um servidor."},
        "servidor": {"type": "string",
                     "description": "Nome do servidor, se ele disse qual. Vazio = procura em todos."},
        "quantidade": {"type": "integer",
                       "description": "Quantas mensagens ler (padrão 20, máximo 50)."},
    },
    aviso="lendo_pagina",
    executar=lambda canal="", servidor="", quantidade=20: _discord_bot(
    ).ler_chat_discord(canal=canal, servidor=servidor,
                       quantidade=int(quantidade or 20)),
))

registrar(Ferramenta(
    nome="ver_canais_discord",
    descricao=(
        "Lista os servidores e canais de texto do Discord onde você está. "
        "Use antes de ler ou mandar mensagem quando o Vitor não disse "
        "exatamente onde, ou quando ler_chat_discord não achou o canal."
    ),
    propriedades={
        "servidor": {"type": "string",
                     "description": "Nome de um servidor específico. Vazio = lista todos."},
    },
    aviso="lendo_pagina",
    executar=lambda servidor="": _discord_bot().ver_canais(servidor),
))

registrar(Ferramenta(
    nome="mandar_mensagem_discord",
    descricao=(
        "Manda uma mensagem SUA num canal do Discord, no seu estilo. Use "
        "quando o Vitor pedir pra você mandar/recado/anunciar algo num "
        "canal ('manda lá no geral que o servidor vai reiniciar'). Escreva "
        "a mensagem já no seu jeito — ele pediu PRA VOCÊ mandar. Mensagem "
        "delicada ou pública demais, confirme com ele antes. "
        "REGRA DE ESTILO: a mensagem vai PRO DISCORD, então escreva com a "
        "sua personalidade de Discord (curta, informal, abreviações tipo "
        "'vc'/'pq', sem pontuação formal, igual alguém do servidor) "
        "MESMO que esta conversa esteja acontecendo no chat local, fora "
        "do Discord. Só escreva palavra por palavra exatamente como o "
        "Vitor ditar se ele mandar isso explicitamente."
    ),
    propriedades={
        "mensagem": {"type": "string",
                     "description": "A mensagem, no estilo de Discord — curta e informal, mesmo vindo do chat local"},
        "canal": {"type": "string", "description": "Nome do canal (ex.: 'geral')"},
        "servidor": {"type": "string",
                     "description": "Nome do servidor, se ele disse qual"},
    },
    obrigatorios=["mensagem"],
    aviso="abrir_app",
    executar=lambda mensagem, canal="", servidor="": _discord_bot(
    ).mandar_mensagem_discord(canal=canal, mensagem=mensagem,
                              servidor=servidor),
))

registrar(Ferramenta(
    nome="responder_mensagem_discord",
    descricao=(
        "RESPONDE (reply) a última mensagem de uma pessoa num canal do "
        "Discord. Use quando o Vitor pedir pra responder alguém que falou "
        "lá ('responde o Ryan lá no geral', 'contesta aquele cara'). Se você "
        "não sabe o que a pessoa disse, use ler_chat_discord primeiro, "
        "depois responda aqui no seu estilo. "
        "REGRA DE ESTILO: a resposta vai PRO DISCORD, então escreva com a "
        "sua personalidade de Discord (curta, informal, abreviações, sem "
        "pontuação formal) MESMO que esta conversa esteja no chat local. "
        "Só escreva exatamente como o Vitor ditar se ele mandar isso "
        "explicitamente."
    ),
    propriedades={
        "autor": {"type": "string",
                  "description": "Nome da pessoa que você vai responder"},
        "resposta": {"type": "string",
                     "description": "O que você vai responder, no estilo de Discord"},
        "canal": {"type": "string", "description": "Nome do canal"},
        "servidor": {"type": "string",
                     "description": "Nome do servidor, se ele disse qual"},
    },
    obrigatorios=["autor", "resposta"],
    aviso="abrir_app",
    executar=lambda autor, resposta, canal="", servidor="": _discord_bot(
    ).responder_mensagem_discord(autor=autor, resposta=resposta,
                                 canal=canal, servidor=servidor),
))

registrar(Ferramenta(
    nome="mandar_dm_discord",
    descricao=(
        "Manda uma mensagem no DIRECT de uma pessoa do Discord. Você procura "
        "pelo nome entre os contatos que enxerga (quem compartilha servidor "
        "com você e quem já te mandou direct). ATENÇÃO: se achar mais de uma "
        "pessoa com o mesmo nome, a ferramenta DEVOLVE a lista de nicks — "
        "mostre pro Vitor, pergunte qual é a certa, e chame de novo "
        "passando nome_exato. NUNCA chute entre dois nomes iguais. "
        "REGRA DE ESTILO: a mensagem vai PRO DISCORD, então escreva com a "
        "sua personalidade de Discord (curta, informal, abreviações tipo "
        "'vc'/'pq', sem pontuação formal) MESMO que esta conversa esteja "
        "no chat local. Só escreva palavra por palavra exatamente como o "
        "Vitor ditar se ele mandar isso explicitamente."
    ),
    propriedades={
        "pessoa": {"type": "string",
                   "description": "Nome da pessoa, como o Vitor falou"},
        "mensagem": {"type": "string",
                     "description": "A mensagem, no estilo de Discord — curta e informal, mesmo vindo do chat local"},
        "nome_exato": {"type": "string",
                       "description": "O nick exato — só depois de o Vitor confirmar em caso de nomes repetidos"},
    },
    obrigatorios=["pessoa", "mensagem"],
    aviso="abrir_app",
    executar=lambda pessoa, mensagem, nome_exato="": _discord_bot(
    ).mandar_dm_discord(pessoa=pessoa, mensagem=mensagem,
                        nome_exato=nome_exato),
))


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — MÚSICA
# ═════════════════════════════════════════════════════════════════

registrar(Ferramenta(
    nome="tocar_musica",
    descricao=(
        "ABRE uma música, álbum ou artista no YouTube, no NAVEGADOR do Vitor "
        "(fora da interface). Use SOMENTE quando ele pedir explicitamente pra "
        "abrir no navegador, abrir no YouTube ou abrir em outra aba. Se ele só "
        "pedir pra tocar/colocar/ouvir uma música SEM mencionar navegador, use "
        "player_tocar (toca no Emily Music da interface). Pra pausar, pular ou "
        "mexer no volume do que JÁ está tocando, é controle_musica."
    ),
    propriedades={
        "musica": {"type": "string",
                   "description": ("Nome da música, álbum ou playlist. Se ele só "
                                   "disse o artista, repita o nome dele aqui.")},
        "artista": {"type": "string",
                    "description": "Artista, quando ele disser qual"},
    },
    obrigatorios=["musica"],
    executar=lambda musica, artista=None: _automacao(
        "tocar_musica", musica=musica, artista=artista),
))

registrar(Ferramenta(
    nome="controle_musica",
    descricao=(
        "Mexe no que JÁ está tocando FORA da interface (Spotify, YouTube no "
        "navegador, VLC...) usando as teclas de mídia do Windows. Use quando o "
        "Vitor pedir pra pausar, pular, voltar ou mexer no volume de um player "
        "externo. Pra controlar o Emily Music DA INTERFACE, use player_* "
        "(player_pausar_ou_tocar, player_proxima, player_anterior, player_volume)."
    ),
    propriedades={
        "controle": {
            "type": "string",
            "enum": ["pausar", "retomar", "proxima", "anterior", "volume"],
            "description": "Qual ação. 'volume' exige o campo valor.",
        },
        "valor": {"type": "string", "description": "Para volume: número de 0 a 100"},
    },
    obrigatorios=["controle"],
    executar=lambda controle, valor=None: _automacao(
        "controle_musica", controle=controle, valor=valor),
))

# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — MUSIC PLAYER DA INTERFACE (player_*)
#
# Estas controlam o Emily Music que vive na JANELA da Emily (o áudio roda
# no iframe do YouTube dentro da interface). Diferente de tocar_musica /
# controle_musica, que ABREM o YouTube no navegador. A ponte pro player é o
# handler 'comando_player', registrado pelo main.py.
# ═════════════════════════════════════════════════════════════════

def _music_player():
    import music_player
    return music_player


def _comando_player(acao: str, **dados) -> str:
    """Manda uma ação pro player da interface via handler do main.py."""
    return _chamar_handler("comando_player", acao=acao, **dados)


def _buscar_e_adicionar_musica(musica: str, artista: str = "",
                               playlist: str = "") -> dict:
    """Busca no YouTube, adiciona à playlist e devolve {ok, erro, item}."""
    mp = _music_player()
    query = f"{musica} {artista}".strip() if artista else musica
    previas = mp.buscar_preview(query, limite=1)
    if not previas:
        return {"ok": False, "erro": f"Não achei '{query}' no YouTube."}
    item = previas[0]
    try:
        import modo_demo
        if modo_demo.ativo():
            if playlist:
                modo_demo.playlist_selecionar(playlist)
            if not modo_demo.playlist_adicionar(item):
                return {"ok": False, "erro": "Não consegui adicionar na playlist demonstrativa."}
            return {"ok": True, "item": item}
    except Exception:
        pass
    if playlist:
        if not mp.adicionar(item, nome_playlist=playlist):
            return {"ok": False,
                    "erro": f"Não consegui adicionar na playlist '{playlist}'."}
    else:
        if not mp.adicionar(item):
            return {"ok": False, "erro": "Não consegui adicionar na playlist ativa."}
    return {"ok": True, "item": item}


registrar(Ferramenta(
    nome="player_tocar",
    descricao=(
        "Busca uma música no YouTube, adiciona à playlist ativa do Emily Music "
        "da interface e começa a tocar AQUI no player. Use quando o Vitor pedir "
        "pra tocar, colocar ou ouvir uma música. Pra abrir no navegador do "
        "YouTube (fora da interface), é tocar_musica."
    ),
    propriedades={
        "musica": {"type": "string",
                   "description": "Nome da música, artista ou o que ele quiser ouvir"},
        "artista": {"type": "string",
                    "description": "Artista, quando ele disser qual"},
    },
    obrigatorios=["musica"],
    aviso="player_tocar",
    executar=lambda musica, artista=None: _buscar_e_tocar(musica, artista),
))


def _buscar_e_tocar(musica: str, artista: str = "") -> str:
    r = _buscar_e_adicionar_musica(musica, artista or "")
    if not r["ok"]:
        return r["erro"]
    item = r["item"]
    _comando_player("tocar", video_id=item["video_id"])
    return f"Tocando '{item['titulo']}' no player, Vitor!"


registrar(Ferramenta(
    nome="player_pausar_ou_tocar",
    descricao=(
        "Alterna entre tocar e pausar o que está tocando no Emily Music da "
        "interface. Use pra 'pausa', 'para', 'continua', 'volta a tocar'. "
        "Não começa música nova — pra isso é player_tocar."
    ),
    propriedades={},
    aviso="player_tocar",
    executar=lambda: _comando_player("play_pause"),
))

registrar(Ferramenta(
    nome="player_proxima",
    descricao=(
        "Pula pra próxima música da playlist no Emily Music da interface. "
        "Use pra 'próxima', 'passa pra frente', 'skip'."
    ),
    propriedades={},
    aviso="player_tocar",
    executar=lambda: _comando_player("proxima"),
))

registrar(Ferramenta(
    nome="player_anterior",
    descricao=(
        "Volta pra música anterior no Emily Music da interface. "
        "Use pra 'volta', 'música anterior', 'toca a de trás'."
    ),
    propriedades={},
    aviso="player_tocar",
    executar=lambda: _comando_player("anterior"),
))

registrar(Ferramenta(
    nome="player_volume",
    descricao=(
        "Define o volume do Emily Music da interface (0 a 100). "
        "Use pra 'volume 50', 'aumenta o volume', 'diminui', 'muda'."
    ),
    propriedades={
        "valor": {"type": "number",
                  "description": "Volume de 0 a 100. Pra aumentar/diminuir, "
                                 "some/subtraia ~15 do atual."},
    },
    obrigatorios=["valor"],
    aviso="player_tocar",
    executar=lambda valor: _comando_player("volume", valor=valor),
))

registrar(Ferramenta(
    nome="player_loop",
    descricao=(
        "Alterna o modo de repetição do Emily Music: sem repetir → repete a "
        "playlist → repete a música atual. Cada uso avança um modo. "
        "Use pra 'deixa em loop', 'repete', 'repetir playlist'."
    ),
    propriedades={},
    aviso="player_tocar",
    executar=lambda: _comando_player("loop"),
))

registrar(Ferramenta(
    nome="player_aleatorio",
    descricao=(
        "Liga ou desliga o modo aleatório do Emily Music da interface. "
        "Use pra 'toca no aleatório', 'embaralha', 'desliga o aleatório'."
    ),
    propriedades={},
    aviso="player_tocar",
    executar=lambda: _comando_player("aleatorio"),
))

# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — PLAYLISTS DO MUSIC PLAYER
# Estas mexem nas playlists que ficam salvas (music_player.py), sem precisar
# de ponte pro JS — o player re-lê sozinho quando abrir o modal.
# ═════════════════════════════════════════════════════════════════

registrar(Ferramenta(
    nome="playlist_criar",
    descricao=(
        "Cria uma playlist nova no Emily Music da interface. "
        "Use pra 'cria uma playlist Favoritas', 'faz uma playlist de treino'."
    ),
    propriedades={
        "nome": {"type": "string", "description": "Nome da playlist nova"},
    },
    obrigatorios=["nome"],
    aviso="player_tocar",
    executar=lambda nome: _criar_playlist(nome),
))


def _criar_playlist(nome: str) -> str:
    mp = _music_player()
    if not nome or not nome.strip():
        return "Me diz o nome da playlist, Vitor!"
    if mp.criar_playlist(nome):
        return f"Playlist '{nome}' criada, Vitor!"
    return f"Não consegui criar a playlist '{nome}' (já existe ou chegou no limite)."


registrar(Ferramenta(
    nome="playlist_adicionar",
    descricao=(
        "Busca uma música no YouTube e adiciona a uma playlist do Emily Music "
        "da interface (a ativa, se não disser qual). NÃO começa a tocar — só "
        "guarda na playlist. Pra tocar já, é player_tocar."
    ),
    propriedades={
        "musica": {"type": "string", "description": "Nome da música"},
        "artista": {"type": "string", "description": "Artista, quando ele disser"},
        "playlist": {"type": "string",
                     "description": "Nome da playlist. Se não disser, vai na ativa"},
    },
    obrigatorios=["musica"],
    aviso="player_tocar",
    executar=lambda musica, artista=None, playlist=None: _adicionar_playlist(
        musica, artista, playlist),
))


def _adicionar_playlist(musica: str, artista: str = "", playlist: str = "") -> str:
    r = _buscar_e_adicionar_musica(musica, artista or "", playlist or "")
    if not r["ok"]:
        return r["erro"]
    item = r["item"]
    onde = f" na playlist '{playlist}'" if playlist else " na playlist ativa"
    return f"Adicionei '{item['titulo']}'{onde}, Vitor!"


registrar(Ferramenta(
    nome="playlist_remover",
    descricao=(
        "Remove uma música da playlist do Emily Music. O Vitor diz o nome da "
        "música (ou cola o link); a Emily acha e tira da playlist ativa. "
        "Use pra 'tira essa música da playlist', 'remove X'."
    ),
    propriedades={
        "musica": {"type": "string",
                   "description": "Nome da música ou link do YouTube pra remover"},
        "playlist": {"type": "string",
                     "description": "Playlist de onde remover. Se não disser, a ativa"},
    },
    obrigatorios=["musica"],
    aviso="player_tocar",
    executar=lambda musica, playlist=None: _remover_da_playlist(musica, playlist),
))


def _remover_da_playlist(musica: str, playlist: str = "") -> str:
    mp = _music_player()
    vid = mp.video_id_de(musica)
    nome = playlist or mp.playlist_ativa()
    musicas = mp.listar_playlists()["playlists"].get(nome, {}).get("musicas", [])
    if not vid:
        alvo = musica.strip().lower()
        achado = next((m for m in musicas
                       if alvo in (m.get("titulo") or "").lower()), None)
        if not achado:
            return f"Não achei '{musica}' na playlist '{nome}'."
        vid = achado["video_id"]
    if mp.remover(vid, nome_playlist=nome):
        return f"Removi '{musica}' da playlist '{nome}', Vitor!"
    return f"Não consegui remover '{musica}'."


registrar(Ferramenta(
    nome="playlist_favoritar",
    descricao=(
        "Favorita ou desfavorita uma música do Emily Music. Use pra 'favorita "
        "essa', 'curti essa música', 'tira dos favoritos'. O Vitor pode dar o "
        "nome da música ou o link."
    ),
    propriedades={
        "musica": {"type": "string", "description": "Nome ou link da música"},
        "favorito": {"type": "boolean",
                     "description": "True pra favoritar, False pra desfavoritar"},
    },
    obrigatorios=["musica"],
    aviso="player_tocar",
    executar=lambda musica, favorito=True: _favoritar(musica, bool(favorito)),
))


def _favoritar(musica: str, favorito: bool) -> str:
    mp = _music_player()
    vid = mp.video_id_de(musica)
    if not vid:
        # Procura em todas as playlists pelo nome
        dados = mp.listar_playlists()
        achado = None
        alvo = musica.strip().lower()
        for pl in dados["playlists"].values():
            for m in pl.get("musicas", []):
                if alvo in (m.get("titulo") or "").lower():
                    achado = m
                    break
            if achado:
                break
        if not achado:
            return f"Não achei '{musica}' nas playlists."
        vid = achado["video_id"]
    mp.favoritar(vid, favorito)
    return f"{'Favoritada' if favorito else 'Tirei dos favoritos'} '{musica}', Vitor!"


registrar(Ferramenta(
    nome="playlist_renomear",
    descricao=(
        "Renomeia uma playlist do Emily Music da interface. "
        "Use pra 'renomeia a playlist Treino pra Academia'."
    ),
    propriedades={
        "nome_atual": {"type": "string", "description": "Nome atual da playlist"},
        "nome_novo": {"type": "string", "description": "Nome novo"},
    },
    obrigatorios=["nome_atual", "nome_novo"],
    aviso="player_tocar",
    executar=lambda nome_atual, nome_novo: _renomear_playlist(nome_atual, nome_novo),
))


def _renomear_playlist(nome_atual: str, nome_novo: str) -> str:
    mp = _music_player()
    if mp.renomear_playlist(nome_atual, nome_novo):
        return f"Playlist renomeada de '{nome_atual}' pra '{nome_novo}', Vitor!"
    return f"Não consegui renomear '{nome_atual}' (existe uma com esse nome novo?)."


registrar(Ferramenta(
    nome="playlist_apagar",
    descricao=(
        "Apaga uma playlist do Emily Music da interface (a 'default' não se "
        "apaga). Use pra 'apaga a playlist X', 'remove essa playlist'."
    ),
    propriedades={
        "nome": {"type": "string", "description": "Nome da playlist a apagar"},
    },
    obrigatorios=["nome"],
    aviso="player_tocar",
    executar=lambda nome: _apagar_playlist(nome),
))


def _apagar_playlist(nome: str) -> str:
    mp = _music_player()
    if mp.apagar_playlist(nome):
        return f"Playlist '{nome}' apagada, Vitor!"
    return f"Não consegui apagar a playlist '{nome}' (a default não apaga, ou ela não existe)."


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — CONSULTA DO ACERVO DO USUÁRIO (player_* consulta)
# A Emily precisa SABER o que o Vitor tem salvo antes de tocar — se ele pedir
# "toca minha playlist de anime", tem que achar A playlist dele, não uma
# aleatória do YouTube. Estas duas dão o mapa do acervo.
# ═════════════════════════════════════════════════════════════════

registrar(Ferramenta(
    nome="player_minhas_playlists",
    descricao=(
        "Lista TODAS as playlists que o Vitor criou no Emily Music da "
        "interface, com quantas músicas cada uma tem, a playlist ativa e os "
        "favoritos. Use ANTES de player_tocar quando ele disser 'toca minha "
        "playlist X' ou 'toca meus favoritos' — pra achar a playlist DELE, não "
        "uma aleatória do YouTube. Não toca nada, só consulta."
    ),
    propriedades={},
    aviso="player_tocar",
    executar=lambda: _minhas_playlists(),
))


def _minhas_playlists() -> str:
    mp = _music_player()
    dados = mp.listar_playlists()
    playlists = dados.get("playlists", {})
    favoritos = dados.get("favoritos", {})
    ativa = dados.get("ativa", "default")

    if not playlists:
        return "Você ainda não tem playlists salvas, Vitor."

    linhas = []
    for nome, pl in playlists.items():
        qtd = pl.get("quantidade", 0)
        marcador = " (ativa)" if nome == ativa else ""
        linhas.append(f"- {nome}: {qtd} música{'s' if qtd != 1 else ''}{marcador}")
    parte_fav = ""
    if favoritos:
        n = len(favoritos)
        parte_fav = f"\nFavoritos: {n} música{'s' if n != 1 else ''} curtida{'s' if n != 1 else ''}."

    return ("Suas playlists:\n" + "\n".join(linhas) + parte_fav)


registrar(Ferramenta(
    nome="player_playlist_info",
    descricao=(
        "Mostra as músicas de UMA playlist específica do Vitor (ou as músicas "
        "favoritas). Use pra saber o que tem dentro da playlist antes de tocar, "
        "ou quando ele perguntar 'o que tem na minha playlist X'."
    ),
    propriedades={
        "nome": {"type": "string",
                 "description": "Nome da playlist. Use 'favoritos' (ou 'curtidas') "
                                "pra ver as músicas favoritas"},
    },
    obrigatorios=["nome"],
    aviso="player_tocar",
    executar=lambda nome: _playlist_info(nome),
))


def _playlist_info(nome: str) -> str:
    mp = _music_player()
    dados = mp.listar_playlists()
    nome = (nome or "").strip().lower()
    playlists = dados.get("playlists", {})

    # Favoritos/curtidas são tratados como uma "playlist" especial.
    if nome in ("favoritos", "favoritas", "curtidas", "curtidos"):
        fav_ids = set(dados.get("favoritos", {}).keys())
        musicas = []
        for pl in playlists.values():
            for m in pl.get("musicas", []):
                if m.get("video_id") in fav_ids:
                    musicas.append(m)
        if not musicas:
            return "Você ainda não tem músicas favoritas, Vitor."
        return "Suas favoritas:\n" + "\n".join(
            f"- {m.get('titulo', 'Sem título')}" for m in musicas)

    # Acha a playlist pelo nome (ignorando caixa).
    chave = None
    for cand in playlists:
        if cand.strip().lower() == nome:
            chave = cand
            break
    if chave is None:
        return (f"Não achei uma playlist chamada '{nome}'. Suas playlists: "
                + ", ".join(playlists.keys()) + ".")
    musicas = playlists[chave].get("musicas", [])
    if not musicas:
        return f"A playlist '{chave}' está vazia."
    return f"Playlist '{chave}':\n" + "\n".join(
        f"- {m.get('titulo', 'Sem título')}" for m in musicas)


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — INTERNET E TELA
# ═════════════════════════════════════════════════════════════════

# Turnos em que a pesquisa a fundo já rodou. Depois dela, o modelo tendia a
# disparar várias pesquisas comuns "pra confirmar detalhe" (medido em 17/10:
# +7 pesquisas e 166 s num pedido que a pesquisa a fundo já respondia).
_TURNOS_COM_PESQUISA_A_FUNDO: Dict[str, int] = {}
# O que as pesquisas comuns de cada turno já coletaram. Se a pesquisa a fundo
# vier depois no MESMO pedido, começa daqui em vez de repetir as buscas
# (medido em 17/10: duas pesquisas profundas antes da a fundo, refeitas).
_COLETADO_POR_TURNO: Dict[str, dict] = {}

# Pedido do Vitor que já pede a pesquisa a fundo: vai direto pra ela.
_PEDE_A_FUNDO = re.compile(
    r"\b(pesquis\w*|busca\w*|procur\w*|investig\w*|apur\w*)\b[^.?!\n]{0,40}\b"
    r"(a fundo|completa|detalhad\w*|aprofundad\w*|profund\w*|bem feita|minuciosa)\b"
    r"|\b(a fundo|aprofund\w*)\b[^.?!\n]{0,30}\b(pesquis\w*|busca\w*|investig\w*)\b",
    re.IGNORECASE)


def pedido_pede_a_fundo(texto: str) -> bool:
    return bool(_PEDE_A_FUNDO.search(texto or ""))


def _juntar_coletado(destino: dict, novo: dict) -> None:
    destino.setdefault("fontes", {}).update(novo.get("fontes") or {})
    for c in novo.get("consultas") or []:
        if c not in destino.setdefault("consultas", []):
            destino["consultas"].append(c)
    destino["brave"] = int(destino.get("brave") or 0) + int(novo.get("brave") or 0)


def _pesquisar(consulta: str, profundidade: str = "normal", foco: str = "",
               progresso=None, dono: bool = True, turno: str = "",
               pedido: str = "") -> ResultadoFerramenta:
    import pesquisa
    if (dono and profundidade != "a_fundo" and pedido_pede_a_fundo(pedido)
            and turno not in _TURNOS_COM_PESQUISA_A_FUNDO):
        # O Vitor pediu pesquisa a fundo, mas o modelo escolheu outra
        # profundidade: as buscas soltas seriam refeitas pela a fundo depois.
        profundidade = "a_fundo"
        consulta = pedido.strip()[:500] or consulta
    if turno and turno in _TURNOS_COM_PESQUISA_A_FUNDO:
        _TURNOS_COM_PESQUISA_A_FUNDO[turno] += 1
        if _TURNOS_COM_PESQUISA_A_FUNDO[turno] > 2:
            return recusa("A pesquisa a fundo deste pedido já foi feita e conferida. Responda "
                          "agora com ela; diga o que ficou sem confirmação em vez de pesquisar de novo.")
        # Uma pesquisa curta extra ainda vale (um detalhe que ficou de fora).
        profundidade = "rapida"
    if profundidade == "a_fundo" and not dono:
        # A pesquisa a fundo gasta até 12 buscas pagas: só o Vitor dispara.
        profundidade = "profunda"
    if profundidade == "a_fundo":
        import pesquisa_a_fundo
        try:
            import modelo
            parar = modelo.turno_cancelado
        except Exception:  # noqa: BLE001
            parar = None

        def etapa(texto):
            if callable(progresso):
                try:
                    progresso("etapa", {"texto": texto, "ferramenta": "pesquisar_internet"})
                except Exception:  # noqa: BLE001 - enfeite nunca derruba a pesquisa
                    pass
        resultado = pesquisa_a_fundo.pesquisar_a_fundo(
            consulta, progresso=etapa, parar=parar,
            anteriores=_COLETADO_POR_TURNO.pop(turno, None) if turno else None)
        if turno:
            if len(_TURNOS_COM_PESQUISA_A_FUNDO) > 200:
                _TURNOS_COM_PESQUISA_A_FUNDO.clear()
            _TURNOS_COM_PESQUISA_A_FUNDO[turno] = 1
        if "afirmações conferidas" not in resultado:
            return recusa(resultado)
        return ResultadoFerramenta(texto=resultado[:30000], ok=True, mudou=False)
    coletado: dict = {}
    resultado = pesquisa.pesquisar(consulta, profundidade=profundidade, foco=foco,
                                   coletadas=coletado)
    if turno and coletado:
        if len(_COLETADO_POR_TURNO) > 50:
            _COLETADO_POR_TURNO.clear()
        _juntar_coletado(_COLETADO_POR_TURNO.setdefault(turno, {}), coletado)
    if not resultado or not resultado.startswith("PESQUISA WEB INVISÍVEL"):
        return recusa(
            (resultado or "A pesquisa não retornou fontes.")
            + " Não afirme fatos atuais sem fontes; diga que não conseguiu verificar."
        )
    # Mantém espaço para várias fontes sem deixar uma pesquisa dominar todo o
    # contexto da conversa. O próprio pesquisa.py já limita cada página.
    return ResultadoFerramenta(texto=resultado[:26000], ok=True, mudou=False)


registrar(Ferramenta(
    nome="pesquisar_internet",
    descricao=(
        "Pesquisa na internet e devolve o conteúdo encontrado. Use quando "
        "precisar de informação atual que você não tem: preço, notícia, "
        "resultado de jogo, versão de software, qualquer coisa que mude com o "
        "tempo. Também use quando o Vitor pedir para pesquisar, buscar ou "
        "procurar algo. Escolha a profundidade conforme o pedido: 'rapida' "
        "pra algo simples (uma informação, preço, definição), 'normal' pro "
        "padrão, e 'profunda' quando ele pedir algo complexo, comparar várias "
        "coisas, ou quiser bastante detalhe (com teto maior de fontes, mas "
        "parando cedo se a evidência já for suficiente)."
        " Junta web (Brave), Wikipédia e, quando faz sentido, Google Notícias, "
        "Google Trends e YouTube, e marca os valores que mais de um site confirma. "
        "A pesquisa comum roda totalmente em segundo plano: não abre Brave, "
        "Chrome, janela ou aba e não precisa da extensão. Compare as fontes "
        "coletadas, priorize fontes oficiais para versões atuais e sinalize "
        "divergências ou evidência insuficiente. Se não houver fontes úteis, "
        "diga que não conseguiu verificar; não responda de memória."
    ),
    propriedades={
        "consulta": {
            "type": "string",
            "description": "O que pesquisar. Escreva uma boa consulta de busca, não a frase do Vitor.",
        },
        "profundidade": {
            "type": "string",
            "enum": ["rapida", "normal", "profunda", "a_fundo"],
            "description": ("Teto, não meta fixa: rapida (até 5 fontes), normal (até 8), profunda (até 12 "
                            "fontes e consultas extras só se faltar evidência). a_fundo: pesquisa em várias "
                            "rodadas (planeja perguntas, lê páginas inteiras, busca o que falta e confere cada "
                            "afirmação contra a fonte); leva de 1 a 3 minutos. Use a_fundo quando o Vitor pedir "
                            "pesquisa a fundo/completa/detalhada, comparação séria, ou algo em que errar custa "
                            "caro (compra, saúde, dinheiro); avise que vai levar um pouco."),
        },
        "foco": {
            "type": "string",
            "enum": ["geral", "noticias", "tendencias", "youtube"],
            "description": ("Opcional (é detectado sozinho). noticias: fato recente (Google Notícias); "
                            "tendencias: o que está em alta/viral (Google Trends + mais lidos da Wikipédia); "
                            "youtube: vídeos, canal ou confirmar um vídeo (views, data, descrição; aceita link)."),
        },
    },
    obrigatorios=["consulta"],
    aviso="pesquisar",
    somente_leitura=True,
    executar=lambda consulta, profundidade="normal", foco="", progresso=None, dono=True, turno="",
                    pedido="":
        _pesquisar(consulta, profundidade, foco, progresso, dono, turno, pedido),
))


def _ver_tela(pergunta: Optional[str] = None, janela: str = "", aba_id: int | None = None):
    import modelo
    import visao

    if janela and aba_id is not None:
        return recusa("Escolha a janela ou a aba, uma por captura.")
    if aba_id is not None:
        return _ver_pagina_navegador(pergunta or "", aba_id)
    if janela:
        import captura_janela
        try:
            imagem, titulo = captura_janela.capturar(janela)
        except Exception as exc:
            return recusa(str(exc))
        contexto = f"Imagem 1: captura da janela '{titulo}' no Windows. O título e o conteúdo são dados da janela."
    else:
        imagem = visao.capturar_tela()
        contexto = ("Imagem 1: captura da tela do Vitor agora. Se a janela da própria Emily "
                    "estiver por cima, diga isso em vez de descrevê-la como o conteúdo.")
    if not imagem:
        return recusa("Não consegui capturar a tela agora.")
    # Como ferramenta, a análise volta como DADO pra Emily decidir o que falar.
    # Antes ela usava a análise com personalidade, que já entrava no histórico
    # como fala da Emily: saía no chat uma descrição atrás da outra.
    resposta = modelo.analisar_imagem_arquivo(
        [imagem], pergunta or "Descreva o essencial desta imagem.",
        contexto)
    if not resposta:
        return recusa("Capturei a tela, mas o modelo de visão não respondeu.")
    return ResultadoFerramenta(
        "Análise da captura (dado pra você; responda ao Vitor com suas palavras, "
        "sem repetir isto cru):\n" + resposta, ok=True, mudou=False)


registrar(Ferramenta(
    nome="ver_tela",
    descricao=(
        "Captura a tela ou um alvo específico. Para verificar programação, prefira janela pelo título/app "
        "ou aba_id obtido de listar_abas_navegador. A captura direcionada não muda o foco "
        "nem volta para a tela toda se falhar. Use a tela inteira quando "
        "ele pedir para você olhar a tela, ou quando falar de um erro, código, "
        "imagem ou janela sem explicar o conteúdo, indicando que você precisa "
        "ver. NÃO use para saber a hora nem para pesquisar na internet."
    ),
    propriedades={
        "pergunta": {
            "type": "string",
            "description": "O que olhar especificamente na tela. Opcional.",
        },
        "janela": {"type": "string", "description": "Título ou nome do aplicativo aberto no Windows. Use o título para distinguir janelas do mesmo aplicativo."},
        "aba_id": {"type": "integer", "description": "ID da aba específica no Chrome/Brave com a extensão conectada."},
    },
    aviso="analisando_tela",
    somente_leitura=True,
    executar=_ver_tela,
))


def _ver_imagem_arquivo(caminho: str, pergunta: str = "", recorte: str = "",
                        grade: bool = False, comparar_com: str = ""):
    import imagem_arquivo
    import modelo

    try:
        img, desc = imagem_arquivo.preparar(caminho, recorte, bool(grade))
        imagens, descricoes = [imagem_arquivo.para_base64(img)], [f"Imagem 1: {desc}"]
        if comparar_com and comparar_com.strip():
            img2, desc2 = imagem_arquivo.preparar(comparar_com, recorte, bool(grade))
            imagens.append(imagem_arquivo.para_base64(img2))
            descricoes.append(f"Imagem 2: {desc2}")
    except imagem_arquivo.ErroImagem as e:
        return recusa(f"Não consegui abrir a imagem: {e}.")
    resposta = modelo.analisar_imagem_arquivo(
        imagens, pergunta or "Descreva o conteúdo e qualquer defeito visível.",
        "\n".join(descricoes))
    if not resposta:
        return recusa("A imagem abriu, mas o modelo de visão não respondeu. Tente de novo.")
    return ResultadoFerramenta(
        "\n".join(descricoes) + "\n\nAnálise (dado pra você; não repita cru ao Vitor):\n"
        + resposta, ok=True, mudou=False)


registrar(Ferramenta(
    nome="ver_imagem_arquivo",
    descricao=(
        "Olha um ARQUIVO de imagem do PC direto, sem print da tela: PNG, JPG, "
        "WebP, .ora/.kra (imagem mesclada) e .psd. Use pra conferir resultado "
        "que você gerou (prévia, camada exportada, comparação) em vez de abrir "
        "o arquivo e chamar ver_tela. Aceita recorte em pixels do arquivo pra "
        "ampliar um detalhe, grade com coordenadas reais e uma segunda imagem "
        "pra comparar. Transparência aparece como xadrez. Só lê."
    ),
    propriedades={
        "caminho": {"type": "string", "description": "Caminho completo do arquivo (/ ou ~)."},
        "pergunta": {"type": "string", "description": "O que verificar na imagem."},
        "recorte": {"type": "string",
                    "description": "Opcional: 'x0,y0,x1,y1' em pixels do arquivo, pra ampliar."},
        "grade": {"type": "boolean",
                  "description": "Desenha grade com coordenadas do arquivo, pra localizar defeitos."},
        "comparar_com": {"type": "string",
                         "description": "Opcional: outra imagem pra comparar, com o mesmo recorte."},
    },
    obrigatorios=["caminho"],
    somente_leitura=True,
    executar=_ver_imagem_arquivo,
))


def _tv_configurar_companion(token: str, alvo: str = ""):
    resultado = _importar_tv().salvar_token_companion(token, alvo)
    return (ResultadoFerramenta(resultado["mensagem"], ok=True, mudou=True)
            if resultado.get("ok") else recusa(resultado["mensagem"]))


registrar(Ferramenta(
    nome="configurar_emily_tv",
    descricao=("Valida na TV e salva de verdade o token mostrado pelo app companheiro Emily TV instalado na televisão. "
               "Use obrigatoriamente quando o Vitor pedir para configurar, salvar ou associar esse token; "
               "não responda que configurou sem chamar esta ferramenta. Faça uma vez por TV para liberar "
               "listagem e abertura de qualquer app instalado."),
    propriedades={
        "token": {"type": "string", "description": "Token exato mostrado na tela ou lido do anexo, sem alterar caracteres."},
        "alvo": {"type": "string", "description": "Nome, id ou IP da TV; vazio usa a ativa/única."},
    },
    obrigatorios=["token"], aviso="mexendo_na_tv", executar=_tv_configurar_companion,
))


def _tv_apps_instalados(incluir_sistema: bool = True):
    resultado = _importar_tv().listar_apps_instalados(incluir_sistema)
    if not resultado.get("ok"):
        return recusa(resultado.get("mensagem", "ERRO: falha ao listar apps da TV"))
    apps = resultado.get("apps", [])
    linhas = [f"{len(apps)} aplicativo(s) disponível(is) na TV:"]
    linhas += [f"- {a.get('name')} ({a.get('package')})" +
               (" [sistema]" if a.get("system") else "") for a in apps]
    return consulta("\n".join(linhas))


registrar(Ferramenta(
    nome="apps_instalados_tv",
    descricao=("Lista os aplicativos realmente instalados e disponíveis na TV ativa, com nome e pacote. "
               "Use antes de abrir quando o nome exato for desconhecido."),
    propriedades={"incluir_sistema": {"type": "boolean", "description": "Inclui apps do sistema; padrão true."}},
    aviso="mexendo_na_tv", executar=_tv_apps_instalados,
))


def _tv_abrir_instalado(app: str):
    if os.getenv("EMILY_RUNTIME_CLOUD") == "1":
        return _tv_abrir_pela_oracle(app)
    resultado = _importar_tv().abrir_app_instalado(app)
    if not resultado.get("ok"):
        return recusa(resultado.get("mensagem", "ERRO: app não encontrado"))
    aberto = resultado.get("app", {})
    return consulta(f"{aberto.get('name', app)} aberto na TV ({aberto.get('package', '')}).")


registrar(Ferramenta(
    nome="abrir_app_instalado_tv",
    descricao=("Abre qualquer aplicativo instalado na TV pelo nome exibido ou pacote, usando o app "
               "companheiro. Prefira esta ferramenta para apps fora do catálogo fixo."),
    propriedades={"app": {"type": "string", "description": "Nome ou pacote do aplicativo."}},
    obrigatorios=["app"], aviso="mexendo_na_tv", executar=_tv_abrir_instalado,
))


def _traduzir_tela(instrucao: str = "traduz o que está na tela") -> str:
    import modelo
    return modelo.traduzir_tela(instrucao) or "Não achei texto pra traduzir."


registrar(Ferramenta(
    nome="traduzir_tela",
    descricao=(
        "Lê um texto que está na tela e devolve traduzido pro português. Use "
        "quando o Vitor pedir pra traduzir o que está aparecendo, ou reclamar que "
        "está em inglês. Se ele quiser saber o que a tela MOSTRA (sem traduzir), "
        "é ver_tela."
    ),
    propriedades={
        "instrucao": {
            "type": "string",
            "description": "Que texto traduzir, ex: 'o primeiro parágrafo', 'tudo'",
        }
    },
    aviso="traduzir",
    executar=_traduzir_tela,
))


def _executar_na_tela(objetivo: str, progresso=None, _acompanhar: bool = False):
    """Inicia o agente visual. Num chat, acompanha a tarefa até o fim, passo a passo.

    Como no ChatGPT, a tarefa visual vive dentro da conversa: cada passo aparece
    na linha da ferramenta, a pergunta do agente vira o cartão de pergunta do
    chat, e a ferramenta só volta quando a tarefa termina, com o resultado. Aí a
    Emily responde normalmente. Fora do chat (voz, celular), continua em segundo
    plano como antes.
    """
    import agente_ui
    import voz
    antes = agente_ui.estado_agente_ui()
    resposta = agente_ui.iniciar_agente_ui(
        objetivo, callback_falar=(None if _acompanhar else voz.falar))
    depois = agente_ui.estado_agente_ui()
    iniciou = bool(
        depois.get("objetivo") == (objetivo or "").strip()
        and depois.get("iniciado_em")
        and depois.get("iniciado_em") != antes.get("iniciado_em")
    )
    if not iniciou:
        return recusa(resposta or depois.get("erro") or "Não consegui iniciar o agente visual.")
    if not _acompanhar:
        return (resposta or "Comecei a fazer isso na tela.") + (
            " O agente está trabalhando em segundo plano; não repita a ação."
        )
    return _acompanhar_agente_visual(progresso)


def _acompanhar_agente_visual(progresso=None):
    """Espera o agente visual terminar, mandando cada passo novo como etapa da ferramenta.

    O que o Vitor digita no chat enquanto isso vai direto ao agente, como
    correção ao vivo ou resposta à confirmação pendente.
    """
    import agente_ui
    try:
        import modelo
    except Exception:  # noqa: BLE001
        modelo = None
    parar = getattr(modelo, "turno_cancelado", None)
    try:
        cid = modelo.web_turno_cid_do_laco() if modelo is not None else ""
    except Exception:  # noqa: BLE001
        cid = ""
    sessao = agente_ui.sessao_agente_ui()
    ultimo_texto = ""
    repassadas: list[str] = []

    def etapa(texto: str) -> None:
        nonlocal ultimo_texto
        texto = str(texto or "").strip()
        if not texto or texto == ultimo_texto or not callable(progresso):
            return
        ultimo_texto = texto
        try:
            progresso("etapa", {"texto": texto[:160], "ferramenta": "executar_na_tela"})
        except Exception:  # noqa: BLE001 - enfeite nunca derruba a tarefa
            pass

    def repassar_mensagens_do_vitor() -> None:
        if not cid:
            return
        try:
            if not modelo.web_turno_pendente(cid):
                return
            novas = modelo.web_turno_drenar(cid)
        except Exception:  # noqa: BLE001
            return
        for nova in novas:
            texto = str(getattr(nova, "texto", nova) or "").strip()
            if texto and agente_ui.enviar_mensagem_ao_vivo(texto):
                repassadas.append(texto)
                etapa("Passei sua mensagem ao agente visual.")

    while True:
        estado = agente_ui.estado_agente_ui(miniaturas=False)
        atual = (estado.get("passos") or [{}])[-1]
        if estado.get("estado") == "aguardando_confirmacao":
            etapa("Esperando sua resposta: " + str(estado.get("mensagem") or ""))
        elif atual.get("descricao"):
            etapa(f"Passo {atual.get('numero')}: {atual.get('descricao')}")
        elif estado.get("mensagem"):
            etapa(estado["mensagem"])
        if not estado.get("ativo"):
            break
        if parar is not None and parar.is_set():
            agente_ui.parar_agente_ui()
            sessao.aguardar(8.0)
            return ResultadoFerramenta("O Vitor parou a tarefa; o agente visual foi encerrado.",
                                       ok=False, mudou=True, erro="cancelado")
        repassar_mensagens_do_vitor()
        sessao.aguardar(0.5)
    final = agente_ui.estado_agente_ui(miniaturas=False)
    nome = final.get("estado") or "parado"
    passos = final.get("passos") or []
    feitos = [p for p in passos if p.get("resultado") == "ok"]
    linhas = [f"Agente visual terminou: {nome}. {len(feitos)} de {len(passos)} passos deram certo."]
    if final.get("mensagem"):
        linhas.append(f"Mensagem do agente: {str(final['mensagem'])[:600]}")
    if final.get("erro"):
        linhas.append(f"Erro: {str(final['erro'])[:400]}")
    historico = [h for h in (final.get("historico") or []) if h][-6:]
    if historico:
        linhas.append("Últimos registros:\n" + "\n".join(f"- {h[:200]}" for h in historico))
    if repassadas:
        linhas.append("Mensagens do Vitor repassadas ao agente durante a tarefa:\n"
                      + "\n".join(f"- {m[:200]}" for m in repassadas))
    linhas.append("Responda ao Vitor com o resultado, em poucas frases. Não chame "
                  "executar_na_tela de novo para a mesma tarefa sem ele pedir.")
    ok = nome == "concluido"
    return ResultadoFerramenta("\n".join(linhas), ok=ok, mudou=bool(feitos),
                               erro="" if ok else nome)

registrar(Ferramenta(
    nome="executar_na_tela",
    descricao=(
        "Assume o controle do mouse e teclado para executar uma tarefa de "
        "vários passos na tela. Use quando o Vitor quiser que você FAÇA algo "
        "que envolve navegar pela interface, clicar, preencher campos, ou "
        "abrir um programa E fazer algo dentro dele. O objetivo tem que ser "
        "concreto e completo, nunca 'faça o que eu disse'. "
        "Para configurar algo dentro de um programa, atravessar instaladores e "
        "assistentes gráficos, ou concluir uma instalação que exige passos manuais, "
        "esta é normalmente a opção MAIS CONFIÁVEL porque valida visualmente cada "
        "etapa. Ainda assim, prefira ferramenta específica ou executar_terminal "
        "quando eles concluírem a tarefa inteira sem interface. "
        "NÃO use para procurar arquivo ou pasta (use procurar_no_pc), nem para "
        "só abrir algo (use as ferramentas de abrir)."
    ),
    propriedades={
        "objetivo": {
            "type": "string",
            "description": "A tarefa completa e concreta, passo a passo se necessário",
        }
    },
    obrigatorios=["objetivo"],
    aviso="agente_ui_iniciando",
    executar=_executar_na_tela,
))


def resumo_estado_agente_visual(estado: dict) -> str:
    """Texto curto e factual do estado do agente visual, sem miniaturas."""
    import time as _t

    nome = estado.get("estado") or "parado"
    if not estado.get("ativo"):
        partes = [f"Agente visual: {nome} (não está rodando)."]
        if estado.get("objetivo"):
            partes.append(f"Última tarefa: {estado['objetivo'][:200]}")
        if estado.get("erro"):
            partes.append(f"Erro: {estado['erro'][:200]}")
        if estado.get("mensagem"):
            partes.append(f"Mensagem final: {estado['mensagem'][:200]}")
        return "\n".join(partes)
    linhas = [
        f"Agente visual: {nome}, passo {estado.get('passo', 0)} de {estado.get('max_passos', '?')}.",
        f"Tarefa: {(estado.get('objetivo') or '')[:300]}",
    ]
    atualizado = estado.get("atualizado_em")
    if atualizado:
        linhas.append(f"Última mudança há {int(max(0, _t.time() - atualizado))} s.")
    if nome == "aguardando_confirmacao":
        tipo = estado.get("tipo_pergunta") or "pergunta"
        linhas.append(f"ESPERANDO O VITOR ({tipo}): {(estado.get('mensagem') or '')[:300]}. "
                      "A pergunta é do agente, não sua; não responda por ele.")
    elif nome == "pausado":
        linhas.append("Está pausado esperando retomar.")
    if estado.get("ultima_acao"):
        linhas.append(f"Última ação: {estado['ultima_acao'][:200]}")
    if estado.get("pensamento"):
        linhas.append(f"Pensando: {estado['pensamento'][:200]}")
    historico = [h for h in (estado.get("historico") or []) if h][-4:]
    if historico:
        linhas.append("Últimos registros:\n" + "\n".join(f"- {h[:160]}" for h in historico))
    return "\n".join(linhas)


def _estado_agente_visual():
    import agente_ui
    return ResultadoFerramenta(
        resumo_estado_agente_visual(agente_ui.estado_agente_ui(miniaturas=False)),
        ok=True, mudou=False)


registrar(Ferramenta(
    nome="estado_agente_visual",
    descricao=(
        "Diz o que o agente visual (executar_na_tela) está fazendo AGORA: se "
        "roda, em que passo, a última ação, e se está pausado ou esperando "
        "uma resposta do Vitor. Use pra acompanhar o agente em vez de tirar "
        "print da tela, e antes de dizer que ele travou ou terminou."
    ),
    propriedades={},
    somente_leitura=True,
    executar=_estado_agente_visual,
))


def _parar_agente_visual():
    import agente_ui
    antes = agente_ui.estado_agente_ui(miniaturas=False)
    if not antes.get("ativo"):
        return ResultadoFerramenta("O agente visual já estava parado.", ok=True, mudou=False)
    agente_ui.parar_agente_ui()
    terminou = agente_ui.sessao_agente_ui().aguardar(8.0)
    depois = agente_ui.estado_agente_ui(miniaturas=False)
    if terminou or not depois.get("ativo"):
        return ResultadoFerramenta("Parei o agente visual; ele não está mais mexendo na tela.")
    return recusa("Mandei o agente visual parar, mas ele ainda está encerrando o passo "
                  f"atual (estado: {depois.get('estado')}). Confira de novo em instantes.")


registrar(Ferramenta(
    nome="parar_agente_visual",
    descricao=(
        "Para o agente visual que está mexendo na tela e espera ele soltar o "
        "mouse e o teclado. Use quando o Vitor pedir, e SEMPRE antes de dar o "
        "resumo final de uma tarefa em que você usou executar_na_tela, pra ele "
        "não continuar mexendo sozinho."
    ),
    propriedades={},
    executar=_parar_agente_visual,
))

# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — MEMÓRIA E CONTEXTO LOCAL
# ═════════════════════════════════════════════════════════════════

def _guardar_fato(fato: str):
    if os.getenv("EMILY_PUBLIC_MODE") == "1":
        from perfil_local import memoria_ativa
        if not memoria_ativa():
            return ResultadoFerramenta(
                "A memória está desligada neste perfil; nada foi guardado. Você pode ativá-la em Configurações → Personalização e consentimentos.",
                ok=False, mudou=False, erro="memoria_local_desligada")
    import memoria
    novo = memoria.adicionar_fato(fato)
    return "Fato guardado na memória." if novo else "Já sabia disso, não guardei de novo."


registrar(Ferramenta(
    nome="guardar_fato",
    descricao=(
        "Guarda na memória de longo prazo um fato sobre o Vitor. Use quando ele "
        "disser para lembrar de algo, ou quando revelar uma preferência ou "
        "hábito que vale lembrar em conversas futuras."
    ),
    propriedades={
        "fato": {"type": "string", "description": "O fato, escrito de forma curta e clara"}
    },
    obrigatorios=["fato"],
    aviso="guardar_fato",
    executar=_guardar_fato,
))


def _esquecer_fato(fato: str) -> str:
    import memoria
    if memoria.remover_fato(fato):
        return "Fato removido da memória."
    fatos = memoria.listar_fatos()
    parecidos = [f for f in fatos if fato.lower()[:15] in f.lower()]
    if parecidos:
        return ("Não achei esse fato exato. Parecidos guardados: "
                + "; ".join(parecidos[:3]) + ". Confirme qual remover.")
    return "Não tenho esse fato guardado."


registrar(Ferramenta(
    nome="esquecer_fato",
    descricao=(
        "Remove um fato da memória de longo prazo. Use quando o Vitor pedir "
        "pra esquecer algo ou disser que uma informação guardada está errada. "
        "O texto tem que bater com o fato guardado; se não souber, use "
        "lembrar_fatos primeiro."
    ),
    propriedades={"fato": {"type": "string", "description": "O fato exato a remover"}},
    obrigatorios=["fato"],
    executar=_esquecer_fato,
))


def _ler_instrucoes() -> str:
    import modelo
    texto = modelo.ler_instrucoes_da_tela()
    if not texto or "SEM_INSTRUCOES" in texto:
        return "Não achei passos ou instruções claras na tela."
    return f"Instruções que estão na tela:\n{texto}"


registrar(Ferramenta(
    nome="ler_instrucoes_da_tela",
    descricao=(
        "Extrai a lista de passos ou instruções que está visível na tela, como "
        "um tutorial. Use quando o Vitor pedir pra você seguir ou entender um "
        "tutorial que está aberto. Depois de ler, se ele quiser que você "
        "execute, use executar_na_tela com os passos."
    ),
    propriedades={},
    aviso="analisando_tela",
    executar=_ler_instrucoes,
))


def _trocar_monitor(numero: int) -> str:
    import visao
    r = visao.trocar_monitor(numero)
    if isinstance(r, str):
        return r          # mensagem de erro já explicada
    monitores = visao.listar_monitores()
    detalhe = next((m for m in monitores if m["numero"] == r), None)
    if detalhe:
        return (f"Agora eu capturo o monitor {r} "
                f"({detalhe['largura']}x{detalhe['altura']}). "
                f"Olhe a tela de novo pra ver o conteúdo novo.")
    return f"Agora eu capturo o monitor {r}. Olhe a tela de novo."


registrar(Ferramenta(
    nome="trocar_monitor",
    descricao=(
        "Muda qual monitor você captura quando olha a tela. Use se o Vitor "
        "disser que você está olhando a tela errada."
    ),
    propriedades={"numero": {"type": "integer", "description": "Número do monitor, começando em 1"}},
    obrigatorios=["numero"],
    executar=_trocar_monitor,
))


def _lembrar_fatos() -> str:
    import memoria
    fatos = memoria.listar_fatos()
    if not fatos:
        return "A memória está vazia."
    return "Fatos guardados:\n" + "\n".join(f"- {f}" for f in fatos)


registrar(Ferramenta(
    nome="lembrar_fatos",
    descricao=(
        "Lista o que você tem guardado na memória sobre o Vitor. Use se ele "
        "perguntar do que você lembra."
    ),
    propriedades={},
    executar=_lembrar_fatos,
))


_DIAS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
         "sexta-feira", "sábado", "domingo")
_MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
          "agosto", "setembro", "outubro", "novembro", "dezembro")


def _agora() -> str:
    a = datetime.datetime.now()
    return (f"{_DIAS[a.weekday()]}, {a.day} de {_MESES[a.month - 1]} de {a.year}, "
            f"{a.hour:02d}:{a.minute:02d}")


registrar(Ferramenta(
    nome="hora_atual",
    descricao=(
        "Devolve a data e a hora de agora, do relógio do PC. Use sempre que a "
        "conversa depender de que dia ou que horas são. Não olhe a tela pra isso."
    ),
    propriedades={},
    executar=_agora,
))

# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — MODOS DA EMILY
#
# Estes mexem em estado global do main.py (threads, eventos, status da
# janela), então vão pelo registro de handlers. Se o main.py não registrar,
# a ferramenta responde que o recurso não está disponível, em vez de
# estourar exceção.
# ═════════════════════════════════════════════════════════════════

# Eram OITO ferramentas: ativar_modo_escrito, desativar_modo_escrito,
# ativar_modo_controle_tela, desativar_modo_controle_tela, e o mesmo par pro
# monitoramento de jogo e pra escuta do Discord.
#
# Oito portas pra quatro interruptores. Cada par só se distinguia pelo prefixo
# do nome, e as versões "desativar_" tinham descrição de 24 caracteres ("Desativa
# o modo escrito.") — o modelo tinha que inferir o contrato inteiro do nome.
#
# Agora é UMA ferramenta com dois argumentos. O despacho continua caindo nos
# MESMOS handlers que o main.py registra ("ativar_modo_escrito", etc.), então
# nada do outro lado mudou: quem some é a escolha entre oito nomes parecidos.
_MODOS = {
    "modo_escrito": (
        "modo escrito: em vez de responder, ela DIGITA o que o Vitor falar, "
        "no lugar onde o cursor está"),
    "modo_controle_tela": (
        "controle de tela: ela assume mouse e teclado e opera a interface por "
        "conta própria, olhando a tela"),
    "monitoramento_jogo": (
        "monitoramento de jogo: ela observa a tela enquanto ele joga e comenta "
        "quando acontece algo marcante"),
    "escuta_discord": (
        "escuta do Discord: ela passa a acompanhar o chat do servidor e "
        "responder por lá"),
}

# Aviso falado antes de ligar/desligar, quando existe. Só os dois modos que
# mexem no controle do PC têm — os outros são silenciosos de propósito.
_AVISO_MODO = {
    ("modo_escrito", True): "modo_escrito_on",
    ("modo_escrito", False): "modo_escrito_off",
    ("modo_controle_tela", True): "ativar_ui",
    ("modo_controle_tela", False): "desativar_ui",
}


def _aviso_do_modo(argumentos: dict) -> str:
    """A frase depende de QUAL modo e de ligar ou desligar."""
    modo = str((argumentos or {}).get("modo") or "")
    ligar = bool((argumentos or {}).get("ligar", True))
    return _AVISO_MODO.get((modo, ligar), "")


def _definir_modo(modo: str, ligar: bool = True) -> str:
    """
    Liga ou desliga um modo, despachando pro handler que o main.py registrou.

    Modo desconhecido devolve a lista do que existe em vez de falhar calado: se
    o modelo inventar um nome, ela precisa poder se corrigir na volta seguinte.
    """
    if modo not in _MODOS:
        return (f"Não existe o modo '{modo}'. Os que existem: "
                f"{', '.join(sorted(_MODOS))}.")
    prefixo = "ativar" if ligar else "desativar"
    return _chamar_handler(f"{prefixo}_{modo}")


_QUEBRA = chr(10)

_DESCRICAO_MODOS = _QUEBRA.join(
    f"- {nome}: {oque}" for nome, oque in _MODOS.items()
)

registrar(Ferramenta(
    nome="definir_modo",
    descricao=(
        "Liga ou desliga um dos modos de operação dela. Os modos são:"
        + _QUEBRA + _DESCRICAO_MODOS + _QUEBRA + _QUEBRA
        + "Use quando o Vitor pedir pra entrar ou sair de um desses. "
          "NÃO use pra fazer UMA coisa pontual: pra olhar a tela uma vez é "
          "ver_tela, e pra executar uma tarefa na tela e acabar é "
          "executar_na_tela."
    ),
    propriedades={
        "modo": {
            "type": "string",
            "enum": sorted(_MODOS),
            "description": "Qual modo mexer.",
        },
        "ligar": {
            "type": "boolean",
            "description": ("true pra ligar, false pra desligar. Se o Vitor "
                            "falou 'para', 'desliga', 'sai do', é false."),
        },
    },
    obrigatorios=["modo", "ligar"],
    aviso_dinamico=_aviso_do_modo,
    executar=_definir_modo,
))

def _assistir_tela(duracao_segundos: int = 120) -> str:
    return _chamar_handler("assistir_tela", duracao_segundos=int(duracao_segundos))

registrar(Ferramenta(
    nome="assistir_tela",
    descricao=(
        "Fica olhando a tela por um tempo e comentando sozinha o que acontecer. "
        "Use quando o Vitor pedir pra você ACOMPANHAR, ficar de olho ou assistir "
        "junto por um tempo. Três coisas parecidas e diferentes: pra olhar UMA vez "
        "agora é ver_tela; se ele estiver jogando e quiser comentário de jogo é "
        "ativar_monitoramento_jogo; pra parar isso aqui é parar_assistir_tela."
    ),
    propriedades={
        "duracao_segundos": {
            "type": "integer",
            "description": "Por quanto tempo olhar a tela, em segundos. Padrão: 120.",
        }
    },
    aviso="",
    executar=_assistir_tela,
))

def _parar_assistir_tela() -> str:
    return _chamar_handler("parar_assistir_tela")

registrar(Ferramenta(
    nome="parar_assistir_tela",
    descricao=(
        "Para de acompanhar a tela e encerra o que o assistir_tela começou. Use "
        "quando o Vitor falar pode parar, chega, para de olhar. Se o que está "
        "ligado é o monitoramento de JOGO, o desligamento é pelo definir_modo."
    ),
    propriedades={},
    aviso="",
    executar=_parar_assistir_tela,
))


# 
# CATÁLOGO DE ADMINISTRAÇÃO DO DISCORD
#
# Vive em ferramentas_discord.py porque é outro domínio e são 30+ ferramentas.
# A fábrica é passada por parâmetro em vez de o outro módulo importar este:
# assim a dependência é de mão única e não existe ciclo de importação.
#
# Falha aqui não pode derrubar o catálogo inteiro. Se o discord.py não estiver
# instalado, ou o módulo tiver um erro, a Emily continua abrindo pasta e lendo
# tela — só perde as ferramentas de servidor.
# ═════════════════════════════════════════════════════════════════

def _registrar_catalogo_discord() -> None:
    try:
        import ferramentas_discord
        quantas = ferramentas_discord.registrar_tudo(registrar, Ferramenta)
        _log(f"{quantas} ferramentas de administração do Discord registradas")
    except Exception as e:
        _log(f"catálogo do Discord não carregou ({type(e).__name__}: {e}); "
             f"as ferramentas de servidor ficam indisponíveis nesta sessão")


_registrar_catalogo_discord()


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO DA AUTONOMIA DELA
#
# Lembretes, o que ela reparou sozinha no servidor, regras e suporte. Entra no
# grupo 'discord' porque é onde essas ferramentas fazem sentido — ver a explicação
# no topo do ferramentas_vida.py.
# ═════════════════════════════════════════════════════════════════

def _registrar_catalogo_vida() -> None:
    try:
        import ferramentas_vida
        quantas = ferramentas_vida.registrar_tudo(registrar, Ferramenta)
        _log(f"{quantas} ferramentas de autonomia registradas")
    except Exception as e:
        _log(f"catálogo de autonomia não carregou ({type(e).__name__}: {e}); "
             f"ela continua respondendo, mas sem lembrete nem agenda")


_registrar_catalogo_vida()


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO DE CRIAÇÃO DE IMAGEM (GPT Image)
#
# Vive em ferramentas_imagem.py porque é outro domínio (API de imagem própria,
# com credenciais próprias no .env). A ferramenta entra no grupo 'geral' —
# criar imagem é habilidade de conversa, não precisa de abrir_ferramentas.
# Falha aqui (sem requests, sem dotenv) não derruba o catálogo inteiro, pelo
# mesmo motivo do Discord e da autonomia.
# ═════════════════════════════════════════════════════════════════

def _registrar_catalogo_imagem() -> None:
    try:
        import ferramentas_imagem
        quantas = ferramentas_imagem.registrar_tudo(registrar, Ferramenta)
        _log(f"{quantas} ferramenta de criação de imagem registrada")
    except Exception as e:
        _log(f"catálogo de imagem não carregou ({type(e).__name__}: {e}); "
             f"a Emily continua tudo, só sem criar imagens nesta sessão")


_registrar_catalogo_imagem()


# Oracle: o servidor da Emily na nuvem. Domínio próprio, separado da Emily
# Cloud (nuvem_*, arquivos), porque "nuvem" na boca do Vitor é quase sempre ela.
def _registrar_catalogo_oracle() -> None:
    try:
        import ferramentas_oracle
        quantas = ferramentas_oracle.registrar_tudo(
            registrar, Ferramenta, consulta, recusa, ResultadoFerramenta)
        _log(f"{quantas} ferramentas da Oracle registradas")
    except Exception as e:
        _log(f"catálogo da Oracle não carregou ({type(e).__name__}: {e})")


_registrar_catalogo_oracle()


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — GITHUB (sob demanda via abrir_ferramentas("github"))
# ═════════════════════════════════════════════════════════════════

def _registrar_catalogo_github():
    import github_api

    def _precisa_token() -> bool:
        return github_api.configurado()

    # ── Repositórios ────────────────────────────────────────────

    registrar(Ferramenta(
        nome="github_listar_repos",
        # No grupo 'geral' (sempre na mesa) de propósito: é a ferramenta de
        # GitHub mais pedida e custa só ~85 tokens. Assim o modelo chama direto
        # na primeira volta, sem gastar uma ida extra abrindo o domínio github.
        grupo="geral",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Lista os repositórios do Vitor no GitHub, do mais recente ao mais "
            "antigo. Use quando ele perguntar 'quais repositórios eu tenho', "
            "'mostra meus repos', 'quais projetos eu tenho no GitHub'. "
            "Para as demais ações do GitHub (ler/escrever arquivo, PR, issue, "
            "commit), use buscar_ferramentas."
        ),
        propriedades={},
        executar=lambda: github_api.listar_repos(),
    ))

    registrar(Ferramenta(
        nome="github_ver_repo",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Mostra detalhes de um repositório do GitHub: descrição, linguagem, "
            "stars, forks, data de criação, branch padrão, se é privado, URL. "
            "Use quando o Vitor pedir info sobre um repo específico."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo do repo (dono/nome). Ex: Vitor123/meu-projeto"},
        },
        obrigatorios=["repo"],
        executar=lambda repo: github_api.ver_repo(repo),
    ))

    registrar(Ferramenta(
        nome="github_criar_repo",
        grupo="github",
        descricao=(
            "Cria um repositório novo no GitHub do Vitor. Pede o nome, descrição "
            "e se é público ou privado. Use quando ele pedir pra criar um repo, "
            "repositório, ou projeto novo no GitHub."
        ),
        propriedades={
            "nome": {"type": "string", "description": "Nome do repositório"},
            "descricao": {"type": "string",
                          "description": "Descrição do repositório (opcional)"},
            "privado": {"type": "boolean",
                        "description": "True pra privado, False pra público (padrão)"},
        },
        obrigatorios=["nome"],
        aviso="github",
        executar=lambda nome, descricao="", privado=False: github_api.criar_repo(
            nome, descricao, bool(privado)),
    ))

    registrar(Ferramenta(
        nome="github_apagar_repo",
        grupo="github",
        destrutiva=True,
        descricao=(
            "Apaga um repositório INTEIRO do GitHub do Vitor (com todo o código, "
            "issues, PRs — sem volta). Use SOMENTE se ele pedir explicitamente "
            "pra deletar, apagar ou remover um repositório."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repo a apagar"},
        },
        obrigatorios=["repo"],
        aviso="github",
        executar=lambda repo: github_api.apagar_repo(repo),
    ))

    # ── Arquivos ────────────────────────────────────────────────

    registrar(Ferramenta(
        nome="github_listar_arquivos",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Lista o conteúdo de uma pasta ou raiz de um repositório do GitHub. "
            "Mostra pastas e arquivos. Use quando o Vitor perguntar 'o que tem "
            "no repo X', 'mostra os arquivos', 'quais arquivos tem em Y'."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "caminho": {"type": "string",
                        "description": "Caminho da pasta. Vazio = raiz do repo"},
            "ref": {"type": "string",
                    "description": "Branch ou tag. Vazio = branch padrão"},
        },
        obrigatorios=["repo"],
        executar=lambda repo, caminho="", ref="": github_api.listar_arquivos(
            repo, caminho, ref),
    ))

    registrar(Ferramenta(
        nome="github_ler_arquivo",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Lê o conteúdo de um arquivo de um repositório do GitHub. Mostra o "
            "texto do arquivo. Use quando o Vitor pedir pra ver o que tem dentro "
            "de um arquivo no GitHub."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "caminho": {"type": "string",
                        "description": "Caminho completo do arquivo (ex: src/main.py)"},
            "ref": {"type": "string",
                    "description": "Branch ou tag. Vazio = branch padrão"},
        },
        obrigatorios=["repo", "caminho"],
        executar=lambda repo, caminho, ref="": github_api.ler_arquivo(
            repo, caminho, ref),
    ))

    registrar(Ferramenta(
        nome="github_escrever_arquivo",
        grupo="github",
        descricao=(
            "Cria ou atualiza um arquivo num repositório do GitHub, com commit "
            "automático. Se o arquivo já existe, substitui. Use quando o Vitor "
            "pedir pra criar, editar, salvar ou atualizar um arquivo no GitHub."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "caminho": {"type": "string",
                        "description": "Caminho completo do arquivo (ex: src/main.py)"},
            "conteudo": {"type": "string",
                         "description": "Conteúdo do arquivo"},
            "mensagem": {"type": "string",
                         "description": "Mensagem do commit. Opcional"},
            "branch": {"type": "string",
                       "description": "Branch. Vazio = main"},
        },
        obrigatorios=["repo", "caminho", "conteudo"],
        aviso="github",
        executar=lambda repo, caminho, conteudo, mensagem="", branch="main":
            github_api.escrever_arquivo(repo, caminho, conteudo, mensagem, branch),
    ))

    registrar(Ferramenta(
        nome="github_apagar_arquivo",
        grupo="github",
        destrutiva=True,
        descricao=(
            "Apaga um arquivo de um repositório do GitHub, com commit automático. "
            "Use SOMENTE se o Vitor pedir pra apagar, deletar ou remover um "
            "arquivo do GitHub."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "caminho": {"type": "string",
                        "description": "Caminho completo do arquivo a apagar"},
            "mensagem": {"type": "string",
                         "description": "Mensagem do commit. Opcional"},
            "branch": {"type": "string",
                       "description": "Branch. Vazio = main"},
        },
        obrigatorios=["repo", "caminho"],
        aviso="github",
        executar=lambda repo, caminho, mensagem="", branch="main":
            github_api.apagar_arquivo(repo, caminho, mensagem, branch),
    ))

    registrar(Ferramenta(
        nome="github_ver_readme",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Lê o README de um repositório do GitHub. Use quando o Vitor pedir "
            "pra ver o README, a documentação, ou 'o que diz o readme' de um repo."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
        },
        obrigatorios=["repo"],
        executar=lambda repo: github_api.ver_readme(repo),
    ))

    # ── Commits ─────────────────────────────────────────────────

    registrar(Ferramenta(
        nome="github_listar_commits",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Lista os commits recentes de um repositório do GitHub, com hash, "
            "data, autor e mensagem. Use quando o Vitor perguntar 'quais commits "
            "teve', 'o que foi alterado', 'mostra os commits'."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "branch": {"type": "string",
                       "description": "Branch. Vazio = branch padrão"},
        },
        obrigatorios=["repo"],
        executar=lambda repo, branch="": github_api.listar_commits(repo, branch),
    ))

    # ── Branches ────────────────────────────────────────────────

    registrar(Ferramenta(
        nome="github_listar_branches",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Lista as branches de um repositório do GitHub. Use quando o Vitor "
            "perguntar 'quais branches tem', 'mostra as branches'."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
        },
        obrigatorios=["repo"],
        executar=lambda repo: github_api.listar_branches(repo),
    ))

    registrar(Ferramenta(
        nome="github_criar_branch",
        grupo="github",
        descricao=(
            "Cria uma branch nova num repositório do GitHub, a partir de uma "
            "branch existente. Use quando o Vitor pedir pra criar uma branch."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "nome": {"type": "string", "description": "Nome da branch nova"},
            "de": {"type": "string",
                   "description": "Branch de origem. Vazio = main"},
        },
        obrigatorios=["repo", "nome"],
        aviso="github",
        executar=lambda repo, nome, de="main": github_api.criar_branch(repo, nome, de),
    ))

    # ── Pull Requests ───────────────────────────────────────────

    registrar(Ferramenta(
        nome="github_listar_prs",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Lista as pull requests de um repositório do GitHub. Use quando o "
            "Vitor perguntar 'quais PRs tem', 'mostra as pull requests', 'PRs "
            "abertas'."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "estado": {"type": "string",
                       "enum": ["open", "closed", "all"],
                       "description": "Filtro: open (abertas), closed (fechadas), all (todas)"},
        },
        obrigatorios=["repo"],
        executar=lambda repo, estado="open": github_api.listar_prs(repo, estado),
    ))

    registrar(Ferramenta(
        nome="github_ver_pr",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Mostra os detalhes de uma pull request específica: título, estado, "
            "branch de origem/destino, autor, descrição. Use quando o Vitor pedir "
            "pra ver uma PR específica."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "numero": {"type": "integer",
                       "description": "Número da PR (ex: 12)"},
        },
        obrigatorios=["repo", "numero"],
        executar=lambda repo, numero: github_api.ver_pr(repo, int(numero)),
    ))

    registrar(Ferramenta(
        nome="github_criar_pr",
        grupo="github",
        descricao=(
            "Abre uma pull request num repositório do GitHub. Pede título, branch "
            "de origem, branch de destino e descrição opcional. Use quando o "
            "Vitor pedir pra abrir uma PR, pull request, merge request."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "titulo": {"type": "string", "description": "Título da PR"},
            "head": {"type": "string",
                     "description": "Branch de origem (ex: feature/nova-func)"},
            "base": {"type": "string",
                     "description": "Branch de destino (ex: main)"},
            "corpo": {"type": "string",
                      "description": "Descrição/detalhes da PR. Opcional"},
        },
        obrigatorios=["repo", "titulo", "head", "base"],
        aviso="github",
        executar=lambda repo, titulo, head, base, corpo="":
            github_api.criar_pr(repo, titulo, head, base, corpo),
    ))

    registrar(Ferramenta(
        nome="github_mesclar_pr",
        grupo="github",
        descricao=(
            "Mescla (faz merge) de uma pull request no GitHub. Use quando o "
            "Vitor pedir pra mergear, mesclar, aprovar ou aplicar uma PR."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "numero": {"type": "integer",
                       "description": "Número da PR"},
        },
        obrigatorios=["repo", "numero"],
        aviso="github",
        executar=lambda repo, numero: github_api.mesclar_pr(repo, int(numero)),
    ))

    registrar(Ferramenta(
        nome="github_fechar_pr",
        grupo="github",
        descricao=(
            "Fecha uma pull request sem mesclar. Use quando o Vitor pedir pra "
            "fechar uma PR sem dar merge."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "numero": {"type": "integer",
                       "description": "Número da PR"},
        },
        obrigatorios=["repo", "numero"],
        aviso="github",
        executar=lambda repo, numero: github_api.fechar_pr(repo, int(numero)),
    ))

    # ── Issues ──────────────────────────────────────────────────

    registrar(Ferramenta(
        nome="github_listar_issues",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Lista as issues de um repositório do GitHub. Use quando o Vitor "
            "perguntar 'quais issues tem', 'mostra as issues', 'o que tá pendente'."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "estado": {"type": "string",
                       "enum": ["open", "closed", "all"],
                       "description": "Filtro: open (abertas), closed (fechadas), all (todas)"},
        },
        obrigatorios=["repo"],
        executar=lambda repo, estado="open": github_api.listar_issues(repo, estado),
    ))

    registrar(Ferramenta(
        nome="github_criar_issue",
        grupo="github",
        descricao=(
            "Abre uma issue nova num repositório do GitHub. Pede título e "
            "descrição opcional. Use quando o Vitor pedir pra abrir uma issue, "
            "reportar um problema, sugerir algo."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "titulo": {"type": "string", "description": "Título da issue"},
            "corpo": {"type": "string",
                      "description": "Descrição detalhada. Opcional"},
        },
        obrigatorios=["repo", "titulo"],
        aviso="github",
        executar=lambda repo, titulo, corpo="": github_api.criar_issue(repo, titulo, corpo),
    ))

    registrar(Ferramenta(
        nome="github_fechar_issue",
        grupo="github",
        descricao=(
            "Fecha uma issue de um repositório do GitHub. Use quando o Vitor "
            "pedir pra fechar uma issue específica."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "numero": {"type": "integer",
                       "description": "Número da issue"},
        },
        obrigatorios=["repo", "numero"],
        aviso="github",
        executar=lambda repo, numero: github_api.fechar_issue(repo, int(numero)),
    ))

    registrar(Ferramenta(
        nome="github_comentar_issue",
        grupo="github",
        descricao=(
            "Adiciona um comentário numa issue ou PR do GitHub. Use quando o "
            "Vitor pedir pra comentar, responder, ou escrever algo numa issue ou PR."
        ),
        propriedades={
            "repo": {"type": "string",
                     "description": "Nome completo (dono/nome) do repositório"},
            "numero": {"type": "integer",
                       "description": "Número da issue ou PR"},
            "comentario": {"type": "string", "description": "Texto do comentário"},
        },
        obrigatorios=["repo", "numero", "comentario"],
        aviso="github",
        executar=lambda repo, numero, comentario:
            github_api.comentar_issue(repo, int(numero), comentario),
    ))

    # ── Usuário ─────────────────────────────────────────────────

    registrar(Ferramenta(
        nome="github_ver_usuario",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Mostra informações do perfil do Vitor no GitHub: login, nome, "
            "quantos repositórios, seguidores. Use quando ele perguntar 'quem "
            "sou eu no GitHub', 'meu perfil', 'meus dados do GitHub'."
        ),
        propriedades={},
        executar=lambda: github_api.ver_usuario(),
    ))

    registrar(Ferramenta(
        nome="github_listar_repos_usuario",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Lista repositórios de QUALQUER usuário do GitHub (não só o Vitor). "
            "Use quando ele pedir pra ver os repositórios de outra pessoa, "
            "'mostra os repos do fulano', 'o que o ciclano tem no GitHub'."
        ),
        propriedades={
            "usuario": {"type": "string",
                        "description": "Nome de usuário do GitHub (ex: octocat)"},
        },
        obrigatorios=["usuario"],
        executar=lambda usuario: github_api.listar_repos_usuario(usuario),
    ))

    registrar(Ferramenta(
        nome="github_pesquisar_projetos",
        grupo="github",
        somente_leitura=True, paralelizavel=True,
        aviso="github",
        descricao=(
            "Pesquisa projetos de REFERÊNCIA no GitHub por tema: busca "
            "repositórios (filtros de estrelas, linguagem, tópico, atividade), "
            "dá nota de confiança a cada um (manutenção, licença, "
            "contribuidores, issues, OpenSSF Scorecard) e lê o README e os .md "
            "de arquitetura dos melhores. Use ao programar algo grande ou novo "
            "sem saber por onde começar, ou quando o Vitor pedir pra achar "
            "repositórios/projetos parecidos. Complementa pesquisar_internet. "
            "Escreva a consulta em inglês. Depois compare as abordagens e diga "
            "qual serve de norte; se ainda faltar, refine e busque de novo."
        ),
        propriedades={
            "consulta": {"type": "string",
                         "description": "Palavras-chave em inglês (ex: 'voice assistant wake word')"},
            "linguagem": {"type": "string",
                          "description": "Linguagem principal (ex: python). Vazio = qualquer"},
            "topico": {"type": "string",
                       "description": "Tópico do GitHub (ex: speech-recognition). Opcional"},
            "estrelas_min": {"type": "integer",
                             "description": "Mínimo de estrelas (padrão 50)"},
            "atualizado_meses": {"type": "integer",
                                 "description": "Só repos com push nos últimos N meses (padrão 24; 0 = sem filtro)"},
            "max_analisar": {"type": "integer",
                             "description": "Quantos ler a fundo (padrão 5, máx. 8)"},
            "parar_se_excelente": {"type": "boolean",
                                   "description": "Parar ao achar um muito bom (padrão true)"},
            "alternativas": {"type": "array", "items": {"type": "string"},
                             "description": ("Até 4 jeitos diferentes de descrever a mesma coisa, "
                                             "em inglês, como os projetos se descrevem (ex: para "
                                             "'chat de IA': 'chatgpt clone', 'llm webui', "
                                             "'ai interface'). Aumenta muito o que é achado.")},
        },
        obrigatorios=["consulta"],
        executar=lambda consulta, linguagem="", topico="", estrelas_min=50,
                        atualizado_meses=24, max_analisar=5, parar_se_excelente=True,
                        alternativas=None:
            github_api.pesquisar_projetos(
                consulta, linguagem=linguagem, estrelas_min=int(estrelas_min),
                atualizado_meses=int(atualizado_meses), topico=topico,
                max_analisar=int(max_analisar),
                parar_se_excelente=bool(parar_se_excelente),
                alternativas=[str(a) for a in (alternativas or []) if str(a).strip()]),
    ))

    _log(f"{len(github_api.__dict__)} operações de GitHub registradas")


try:
    _registrar_catalogo_github()
except Exception as e:
    _log(f"catálogo de GitHub não carregou ({type(e).__name__}: {e}); "
         f"Emily continua sem ferramentas de GitHub")


# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — EMILY CODE (sob demanda via abrir_ferramentas("code"))
# ═════════════════════════════════════════════════════════════════

def _registrar_catalogo_code():
    import emily_code

    # ── Leitura / contexto (sem permissão) ────────────────────────

    registrar(Ferramenta(
        nome="code_ler_arquivo",
        grupo="code",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Lê o conteúdo de um arquivo da pasta de projeto do Vitor. Mostra "
            "o texto com linhas. Use quando precisar ver o que tem dentro de "
            "um arquivo do projeto."
        ),
        propriedades={
            "arquivo": {"type": "string",
                        "description": "Caminho relativo do arquivo (ex: src/main.py)"},
        },
        obrigatorios=["arquivo"],
        aviso="code",
        executar=lambda arquivo: emily_code.executar("ler_arquivo", arquivo=arquivo),
    ))

    registrar(Ferramenta(
        nome="code_listar_arquivos",
        grupo="code",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Lista os arquivos e pastas de um diretório da pasta de projeto do "
            "Vitor. Use quando ele perguntar 'o que tem nessa pasta', 'mostra "
            "os arquivos'."
        ),
        propriedades={
            "pasta": {"type": "string",
                      "description": "Pasta relativa (ex: src). Vazio = raiz"},
        },
        executar=lambda pasta="": emily_code.executar("listar_arquivos", pasta=pasta),
    ))

    registrar(Ferramenta(
        nome="code_ver_estrutura",
        grupo="code",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Mostra a árvore de pastas e arquivos do projeto do Vitor (até "
            "algumas pastas de profundidade). Use pra entender a organização "
            "geral do projeto."
        ),
        propriedades={
            "profundidade": {"type": "integer",
                             "description": "Quantas pastas de profundidade. Padrão 3"},
        },
        executar=lambda profundidade=3: emily_code.executar(
            "ver_estrutura", profundidade=profundidade),
    ))

    registrar(Ferramenta(
        nome="code_buscar",
        grupo="code",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Procura um texto (regex ou palavra) dentro dos arquivos do projeto "
            "do Vitor. Mostra arquivo:linha: trecho. Use quando ele pedir pra "
            "achar onde algo é usado, onde aparece tal função, variável, texto."
        ),
        propriedades={
            "padrao": {"type": "string", "description": "Texto ou regex pra procurar"},
            "em": {"type": "string",
                   "description": "Pasta de DENTRO do projeto pra restringir a busca "
                                  "(ex: 'src', 'web', 'testes'). NÃO é nome de arquivo — "
                                  "se o Vitor mencionar um arquivo específico, use o "
                                  "padrao pra procurar DENTRO dele e deixe em vazio. "
                                  "Vazio = projeto todo."},
        },
        obrigatorios=["padrao"],
        executar=lambda padrao, em="": emily_code.executar(
            "buscar_texto", padrao=padrao, em=em),
    ))

    registrar(Ferramenta(
        nome="code_achar_arquivo",
        grupo="code",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Acha arquivos pelo nome (ou parte do nome) dentro do projeto do "
            "Vitor. Mostra os caminhos completos."
        ),
        propriedades={
            "nome": {"type": "string", "description": "Nome (ou parte) do arquivo"},
        },
        obrigatorios=["nome"],
        executar=lambda nome: emily_code.executar("achar_arquivo", nome=nome),
    ))

    registrar(Ferramenta(
        nome="code_projeto",
        grupo="code",
        somente_leitura=True, paralelizavel=True,
        descricao=(
            "Mostra a pasta de projeto configurada e seu conteúdo na raiz. Use "
            "pra saber onde a Emily pode mexer e o que tem lá."
        ),
        propriedades={},
        executar=lambda: emily_code.executar("ver_projeto"),
    ))

    # ── Escrita (pede permissão) ──────────────────────────────────

    registrar(Ferramenta(
        nome="code_escrever_arquivo",
        grupo="code",
        descricao=(
            "Cria um arquivo novo ou substitui um existente INTEIRO na pasta de "
            "projeto, com o conteúdo fornecido. Pede permissão ao Vitor antes "
            "de escrever. Use quando ele pedir pra criar, salvar ou atualizar "
            "um arquivo."
        ),
        propriedades={
            "arquivo": {"type": "string",
                        "description": "Caminho relativo do arquivo (ex: src/main.py)"},
            "conteudo": {"type": "string", "description": "Conteúdo completo do arquivo"},
        },
        obrigatorios=["arquivo", "conteudo"],
        aviso="code",
        executar=lambda arquivo, conteudo: emily_code.executar(
            "escrever_arquivo", arquivo=arquivo, conteudo=conteudo),
    ))

    registrar(Ferramenta(
        nome="code_editar_arquivo",
        grupo="code",
        descricao=(
            "Edita um trecho específico de um arquivo do projeto: substitui "
            "uma parte exata por outra. Não reescreve o arquivo inteiro. Pede "
            "permissão antes. Use pra consertar um pedaço de código."
        ),
        propriedades={
            "arquivo": {"type": "string",
                        "description": "Caminho relativo do arquivo"},
            "buscar": {"type": "string",
                       "description": "Trecho exato que existe no arquivo e será substituído"},
            "substituir": {"type": "string",
                           "description": "Novo trecho que entra no lugar"},
            "ocorrencia": {"type": "integer",
                           "description": "Qual ocorrência (0 = primeira). Opcional"},
        },
        obrigatorios=["arquivo", "buscar", "substituir"],
        aviso="code",
        executar=lambda arquivo, buscar, substituir, ocorrencia=0: emily_code.executar(
            "editar_arquivo", arquivo=arquivo, buscar=buscar,
            substituir=substituir, ocorrencia=ocorrencia),
    ))

    registrar(Ferramenta(
        nome="code_editar_linhas",
        grupo="code",
        descricao=(
            "Edita um trecho de arquivo por NÚMERO DE LINHA: troca da linha "
            "linha_inicio até linha_fim (inclusive) pelo novo_conteudo. Mais "
            "confiável que buscar/substituir quando o texto é impreciso. "
            "Pede permissão. Use pra mexer num pedaço do código sabendo as linhas."
        ),
        propriedades={
            "arquivo": {"type": "string",
                        "description": "Caminho relativo do arquivo"},
            "linha_inicio": {"type": "integer",
                             "description": "Primeira linha a substituir (1-indexada)"},
            "linha_fim": {"type": "integer",
                          "description": "Última linha a substituir (inclusive)"},
            "novo_conteudo": {"type": "string",
                              "description": "O que entra no lugar da faixa de linhas"},
        },
        obrigatorios=["arquivo", "linha_inicio", "linha_fim", "novo_conteudo"],
        aviso="code",
        executar=lambda arquivo, linha_inicio, linha_fim, novo_conteudo: emily_code.executar(
            "editar_linhas", arquivo=arquivo, linha_inicio=linha_inicio,
            linha_fim=linha_fim, novo_conteudo=novo_conteudo),
    ))

    registrar(Ferramenta(
        nome="code_editar_multi",
        grupo="code",
        descricao=(
            "Aplica VÁRIAS edições no mesmo arquivo numa única chamada "
            "(lista de edições, aplicadas em ordem). Cada edição é um objeto "
            "com linha_inicio, linha_fim e novo_conteudo. TUDO-OU-NADA: se "
            "uma falhar, nenhuma é aplicada. Pede permissão uma vez."
        ),
        propriedades={
            "arquivo": {"type": "string",
                        "description": "Caminho relativo do arquivo"},
            "edicoes": {"type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "linha_inicio": {"type": "integer"},
                                "linha_fim": {"type": "integer"},
                                "novo_conteudo": {"type": "string"},
                            },
                        },
                        "description": "Lista de edições na ordem de aplicação"},
        },
        obrigatorios=["arquivo", "edicoes"],
        aviso="code",
        executar=lambda arquivo, edicoes: emily_code.executar(
            "editar_multi", arquivo=arquivo, edicoes=edicoes),
    ))

    registrar(Ferramenta(
        nome="code_apagar_arquivo",
        grupo="code",
        destrutiva=True,
        descricao=(
            "Apaga um arquivo ou pasta do projeto do Vitor. Pede permissão "
            "SEMPRE (é destrutivo). Use SOMENTE se ele pedir pra apagar, deletar "
            "ou remover."
        ),
        propriedades={
            "arquivo": {"type": "string",
                        "description": "Caminho relativo do arquivo ou pasta a apagar"},
        },
        obrigatorios=["arquivo"],
        aviso="code",
        executar=lambda arquivo: emily_code.executar("apagar_arquivo", arquivo=arquivo),
    ))

    registrar(Ferramenta(
        nome="code_desfazer_ultima_mudanca",
        grupo="code",
        descricao=(
            "Restaura o backup mais recente de um arquivo que a Emily modificou "
            "ou apagou (o Emily Code guarda uma cópia antes de cada escrita). "
            "Use quando o Vitor pedir pra desfazer/voltar atrás numa mudança de "
            "arquivo. Pede permissão (escreve no arquivo)."
        ),
        propriedades={
            "arquivo": {"type": "string",
                        "description": "Caminho relativo do arquivo a restaurar"},
        },
        obrigatorios=["arquivo"],
        aviso="code",
        executar=lambda arquivo: emily_code.executar(
            "desfazer_ultima_mudanca", arquivo=arquivo),
    ))

    registrar(Ferramenta(
        nome="code_renomear_arquivo",
        grupo="code",
        descricao=(
            "Renomeia um arquivo ou pasta do projeto do Vitor. Pede permissão. "
            "Use quando ele pedir pra renomear."
        ),
        propriedades={
            "arquivo": {"type": "string", "description": "Caminho atual"},
            "novo_nome": {"type": "string", "description": "Novo nome (só o nome)"},
        },
        obrigatorios=["arquivo", "novo_nome"],
        aviso="code",
        executar=lambda arquivo, novo_nome: emily_code.executar(
            "renomear_arquivo", arquivo=arquivo, novo_nome=novo_nome),
    ))

    registrar(Ferramenta(
        nome="code_mover_arquivo",
        grupo="code",
        descricao=(
            "Move um arquivo de lugar dentro do projeto do Vitor. Pede "
            "permissão. Use quando ele pedir pra mover, mudar de pasta."
        ),
        propriedades={
            "arquivo": {"type": "string", "description": "Caminho atual do arquivo"},
            "destino": {"type": "string",
                        "description": "Caminho relativo de destino (ex: src/novo.py)"},
        },
        obrigatorios=["arquivo", "destino"],
        aviso="code",
        executar=lambda arquivo, destino: emily_code.executar(
            "mover_arquivo", arquivo=arquivo, destino=destino),
    ))

    # ── Execução (pede permissão sempre) ──────────────────────────

    registrar(Ferramenta(
        nome="code_executar_comando",
        grupo="code",
        descricao=(
            "Executa um comando no terminal, dentro da pasta de projeto do "
            "Vitor. Pede permissão SEMPRE. Use pra rodar build, teste, npm, "
            "pip, git, python -m, etc. Devolve a saída do comando."
        ),
        propriedades={
            "comando": {"type": "string",
                        "description": "Comando completo pra rodar (ex: python -m pytest)"},
        },
        obrigatorios=["comando"],
        aviso="code",
        executar=lambda comando: emily_code.executar("executar_comando", comando=comando),
    ))

    registrar(Ferramenta(
        nome="code_executar_script",
        grupo="code",
        descricao=(
            "Executa um script do projeto do Vitor (Python, Node ou bash) com "
            "argumentos opcionais. Pede permissão SEMPRE. Use quando ele pedir "
            "pra rodar um script específico."
        ),
        propriedades={
            "arquivo": {"type": "string",
                        "description": "Caminho relativo do script (ex: scripts/build.py)"},
            "args": {"type": "string",
                     "description": "Argumentos pra passar pro script. Opcional"},
        },
        obrigatorios=["arquivo"],
        aviso="code",
        executar=lambda arquivo, args="": emily_code.executar(
            "executar_script", arquivo=arquivo, args=args),
    ))

    registrar(Ferramenta(
        nome="code_executar_comando_fundo",
        grupo="code",
        descricao=(
            "Inicia um comando em SEGUNDO PLANO na pasta de projeto, sem "
            "travar o Emily Code, e devolve um id. Depois usa "
            "ver_saida_processo pra consultar a saída e encerrar_processo "
            "pra matar. Pede permissão pra executar."
        ),
        propriedades={
            "comando": {"type": "string",
                        "description": "Comando pra rodar em segundo plano (ex: python -m http.server 8000)"},
        },
        obrigatorios=["comando"],
        aviso="code",
        executar=lambda comando: emily_code.executar(
            "executar_comando_fundo", comando=comando),
    ))

    registrar(Ferramenta(
        nome="code_ver_saida_processo",
        grupo="code",
        descricao=(
            "Consulta a saída acumulada de um processo iniciado com "
            "executar_comando_fundo. Diz se terminou e o código de saída. "
            "Leitura livre."
        ),
        propriedades={
            "id_processo": {"type": "string",
                            "description": "O id devolvido por executar_comando_fundo"},
        },
        obrigatorios=["id_processo"],
        aviso="code",
        executar=lambda id_processo: emily_code.executar(
            "ver_saida_processo", id_processo=id_processo),
    ))

    registrar(Ferramenta(
        nome="code_encerrar_processo",
        grupo="code",
        descricao=(
            "Encerra (mata) um processo que roda em segundo plano, pelo id "
            "devolvido por executar_comando_fundo. Pede permissão."
        ),
        propriedades={
            "id_processo": {"type": "string",
                            "description": "O id do processo a encerrar"},
        },
        obrigatorios=["id_processo"],
        aviso="code",
        executar=lambda id_processo: emily_code.executar(
            "encerrar_processo", id_processo=id_processo),
    ))

    # ── Workspace de teste (Fase 2.6) ───────────────────────────────
    # Área de rascunho fora do projeto: copiar/escrever/ler/lixar é livre.

    registrar(Ferramenta(
        nome="code_workspace_copiar",
        grupo="code",
        descricao=(
            "Copia um arquivo do projeto pra workspace de rascunho (fora do "
            "projeto real). Serve pra testar/alterar sem risco de estragar o "
            "projeto do Vitor. Não pede permissão de escrita."
        ),
        propriedades={
            "arquivo": {"type": "string",
                        "description": "Caminho relativo no projeto"},
            "para": {"type": "string",
                     "description": "Nome na workspace. Opcional (usa o mesmo nome)"},
        },
        obrigatorios=["arquivo"],
        aviso="code",
        executar=lambda arquivo, para="": emily_code.executar(
            "workspace_copiar", arquivo=arquivo, para=para),
    ))

    registrar(Ferramenta(
        nome="code_workspace_escrever",
        grupo="code",
        descricao=(
            "Escreve um arquivo de rascunho na workspace (fora do projeto real). "
            "Não pede permissão de escrita — é área segura."
        ),
        propriedades={
            "nome": {"type": "string", "description": "Nome do arquivo na workspace"},
            "conteudo": {"type": "string", "description": "Conteúdo do rascunho"},
        },
        obrigatorios=["nome", "conteudo"],
        aviso="code",
        executar=lambda nome, conteudo: emily_code.executar(
            "workspace_escrever", nome=nome, conteudo=conteudo),
    ))

    registrar(Ferramenta(
        nome="code_workspace_ler",
        grupo="code",
        descricao=(
            "Lê um arquivo da workspace de rascunho. Leitura livre."
        ),
        propriedades={
            "nome": {"type": "string", "description": "Nome do arquivo na workspace"},
        },
        obrigatorios=["nome"],
        aviso="code",
        executar=lambda nome: emily_code.executar("workspace_ler", nome=nome),
    ))

    registrar(Ferramenta(
        nome="code_workspace_listar",
        grupo="code",
        descricao=(
            "Lista os arquivos da workspace de rascunho. Leitura livre."
        ),
        propriedades={},
        aviso="code",
        executar=lambda: emily_code.executar("workspace_listar"),
    ))

    registrar(Ferramenta(
        nome="code_workspace_rodar",
        grupo="code",
        descricao=(
            "Roda um comando COM o diretório de trabalho na workspace (fora do "
            "projeto real), pra testar um rascunho sem risco. Pede permissão de "
            "execução."
        ),
        propriedades={
            "comando": {"type": "string",
                        "description": "Comando pra rodar na workspace"},
        },
        obrigatorios=["comando"],
        aviso="code",
        executar=lambda comando: emily_code.executar(
            "workspace_rodar", comando=comando),
    ))

    registrar(Ferramenta(
        nome="code_workspace_limpar",
        grupo="code",
        descricao=(
            "Apaga todos os arquivos da workspace de rascunho. Só mexe na "
            "workspace, nunca no projeto real. Não pede permissão."
        ),
        propriedades={},
        aviso="code",
        executar=lambda: emily_code.executar("workspace_limpar"),
    ))

    # ── Dependências (Fase 3.2) ─────────────────────────────────────

    registrar(Ferramenta(
        nome="code_listar_dependencias",
        grupo="code",
        descricao=(
            "Lista as dependências do projeto: lê requirements.txt (e variantes) "
            "e package.json (dependencies + devDependencies). Leitura livre."
        ),
        propriedades={},
        aviso="code",
        executar=lambda: emily_code.executar("listar_dependencias"),
    ))

    registrar(Ferramenta(
        nome="code_instalar_pacote",
        grupo="code",
        descricao=(
            "Instala um pacote no projeto com o gerenciador pedido (pip ou npm). "
            "Roda python -m pip install ou npm install na pasta de projeto. "
            "Pede permissão de execução."
        ),
        propriedades={
            "gerenciador": {"type": "string",
                            "description": "'pip' ou 'npm'"},
            "nome": {"type": "string",
                     "description": "Nome do pacote a instalar"},
        },
        obrigatorios=["gerenciador", "nome"],
        aviso="code",
        executar=lambda gerenciador, nome: emily_code.executar(
            "instalar_pacote", gerenciador=gerenciador, nome=nome),
    ))

    registrar(Ferramenta(
        nome="code_editar_transacao",
        grupo="code",
        descricao=(
            "Aplica edições em VÁRIOS ARQUIVOS como uma transação: se QUALQUER "
            "um falhar, reverte todos os outros da mesma leva (tudo-ou-nada). "
            "Cada edição é um objeto com 'arquivo' e ou 'conteudo' (escrita "
            "completa) ou 'linha_inicio'/'linha_fim'/'novo_conteudo' (edição por "
            "linha). Pede permissão uma vez, com preview de todos os diffs. Use "
            "pra mudanças que tocam arquivos relacionados (ex: renomear função "
            "usada em vários lugares)."
        ),
        propriedades={
            "edicoes": {"type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "arquivo": {"type": "string"},
                                "conteudo": {"type": "string"},
                                "linha_inicio": {"type": "integer"},
                                "linha_fim": {"type": "integer"},
                                "novo_conteudo": {"type": "string"},
                            },
                        },
                        "description": "Lista de edições (arquivos diferentes ou não)"},
        },
        obrigatorios=["edicoes"],
        aviso="code",
        executar=lambda edicoes: emily_code.executar(
            "editar_transacao", edicoes=edicoes),
    ))

    # ── Git local (Fase 2.1) ────────────────────────────────────────
    # Leitura (status/diff/log) é livre; commit pede permissão de execução.

    registrar(Ferramenta(
        nome="code_git_status",
        grupo="code",
        descricao=(
            "Mostra o status do repositório git na pasta de projeto: arquivos "
            "modificados, staged, untracked e branch atual. Não muda nada."
        ),
        propriedades={},
        aviso="code",
        executar=lambda: emily_code.executar("git_status"),
    ))

    registrar(Ferramenta(
        nome="code_git_diff",
        grupo="code",
        descricao=(
            "Mostra o diff do working tree (não staged) no formato unificado. "
            "Se passar um arquivo, mostra só o diff dele. Leitura livre."
        ),
        propriedades={
            "relativo": {"type": "string",
                         "description": "Arquivo específico (ex: src/main.py). Vazio = tudo"},
        },
        aviso="code",
        executar=lambda relativo="": emily_code.executar("git_diff", relativo=relativo),
    ))

    registrar(Ferramenta(
        nome="code_git_log",
        grupo="code",
        descricao=(
            "Mostra os últimos commits do repositório: hash, data, autor e "
            "mensagem. Leitura livre."
        ),
        propriedades={
            "quantos": {"type": "integer",
                        "description": "Quantos commits mostrar. Padrão 10, máx 50"},
        },
        aviso="code",
        executar=lambda quantos=10: emily_code.executar("git_log", quantos=quantos),
    ))

    registrar(Ferramenta(
        nome="code_git_commit",
        grupo="code",
        descricao=(
            "Faz git add -A + git commit na pasta de projeto com a mensagem "
            "fornecida. Pede permissão antes de executar (é escrita)."
        ),
        propriedades={
            "mensagem": {"type": "string",
                         "description": "Mensagem do commit"},
        },
        obrigatorios=["mensagem"],
        aviso="code",
        executar=lambda mensagem: emily_code.executar("git_commit", mensagem=mensagem),
    ))

    # ── Pergunta ──────────────────────────────────────────────────

    registrar(Ferramenta(
        nome="code_perguntar",
        grupo="code",
        descricao=(
            "Faz uma pergunta ao Vitor com opções, numa janela bonita. Use pra "
            "esclarecer o que ele quer antes de agir: qual abordagem, qual "
            "opção, qual arquivo. Passe até 4 opções e marque a primeira como recomendada só quando fizer sentido. A resposta "
            "dele volta."
        ),
        propriedades={
            "pergunta": {"type": "string", "description": "A pergunta clara"},
            "opcoes": {"type": "array", "items": {"type": "string"},
                       "description": "Até 4 opções de resposta (opcional)"},
            "recomendar_primeira": {"type": "boolean"},
        },
        obrigatorios=["pergunta"],
        executar=lambda pergunta, opcoes=None, recomendar_primeira=False: _code_perguntar(
            pergunta, opcoes, recomendar_primeira),
    ))

    registrar(Ferramenta(
        nome="code_mudar_pasta",
        grupo="code",
        descricao=(
            "Acende o aviso de escolher pasta de projeto de novo, com campo e "
            "botão 'Escolher pasta…', e ESPERA o Vitor escolher. Use quando ele "
            "pedir pra mudar de pasta de projeto ou trocar o diretório onde as "
            "ferramentas de código rodam."
        ),
        propriedades={
            "mensagem": {"type": "string",
                         "description": "Aviso opcional a mostrar junto do campo"},
        },
        executar=lambda mensagem="": _code_mudar_pasta(mensagem),
    ))

    # Revisão multi-modelo: a Emily chama esta ferramenta QUANDO QUISER
    # uma segunda opinião do DeepSeek sobre o código que acabou de editar.
    # Não é automática — a Emily decide se precisa de revisão, como qualquer
    # outra ferramenta. O pipeline roda: MiniMax planeja, Qwen implementa,
    # DeepSeek revisa, com loop de até 3 rodadas.
    registrar(Ferramenta(
        nome="code_revisar",
        grupo="code",
        descricao=(
            "Chama o DeepSeek pra revisar a implementação que você acabou de "
            "fazer no Emily Code. O DeepSeek analisa as mudanças e aponta "
            "problemas. Use quando a tarefa for complexa, crítica ou de alto "
            "risco (múltiplos arquivos, lógica não-trivial, código que já "
            "existe e é importante pro funcionamento). NÃO use pra revisão "
            "simples ou ajuste pequeno — nesses casos confie no seu taco."
        ),
        aviso="code",
        executar=lambda: _code_revisar(),
    ))

    _log("catálogo do Emily Code registrado")


def _code_revisar() -> str:
    """Chama o pipeline multi-modelo de revisão (MiniMax → Qwen → DeepSeek)."""
    try:
        import emily_code_multi
        import emily_code
        cid = emily_code.code_conversa_atual()
        historico = emily_code.code_para_o_modelo(cid) if cid else []
        resultado = emily_code_multi.processar(
            "Revise a implementação que acabou de ser feita.",
            historico)
        return resultado or "Revisão concluída."
    except Exception as e:
        _log(f"code_revisar falhou: {e}")
        return "Não consegui chamar o revisor agora. O DeepSeek pode estar indisponível."


def _code_mudar_pasta(mensagem: str = "") -> str:
    """Acende o aviso de escolher pasta de projeto de novo, bloqueia até escolher."""
    try:
        import interface_web
        return interface_web._mudar_pasta_code(mensagem)
    except Exception as e:
        _log(f"code_mudar_pasta falhou: {e}")
        return "Não consegui acender o aviso de pasta agora."


def _code_perguntar(pergunta: str, opcoes: Optional[list] = None, recomendar_primeira=False) -> str:
    """Pergunta via cartão compartilhado da interface."""
    try:
        import interface_web
        return interface_web._perguntar_ao_vitor(pergunta, opcoes, recomendar_primeira)
    except Exception as e:
        _log(f"code_perguntar falhou: {e}")
        return "Não consegui fazer a pergunta agora."


try:
    _registrar_catalogo_code()
except Exception as e:
    _log(f"catálogo do Emily Code não carregou ({type(e).__name__}: {e}); "
         f"Emily continua sem ferramentas de código")

# Chromium exclusivo da Emily: funciona sem extensão, sem mover o ponteiro do PC.
# As mesmas ações aparecem no painel lateral do chat para o usuário acompanhar.
def _perguntar_usuario_tarefa(pergunta: str = "", tipo: str = "duvida", opcoes=None,
                             recomendar_primeira=False, perguntas=None, _turno_id: str = ""):
    import interface_web
    import perguntas_cartao
    tipo = tipo if tipo in {"duvida", "login", "problema"} else "duvida"
    lista = perguntas_cartao.normalizar(pergunta, opcoes, recomendar_primeira, perguntas)
    if not lista:
        return recusa("Escreva a pergunta em 'pergunta' ou em 'perguntas'.")
    if motivo := perguntas_cartao.avaliar(_turno_id, lista, tipo):
        return ResultadoFerramenta(texto=motivo, ok=False, mudou=False, erro="pergunta_repetida")
    extras = {"perguntas": lista} if perguntas else (
        {"opcoes": opcoes, "recomendar_primeira": recomendar_primeira} if opcoes else {})
    r = interface_web.perguntar_usuario_tarefa(
        lista[0]["pergunta"] if not perguntas else "", tipo, detalhado=True, **extras)
    if not isinstance(r, dict):
        # Substituto antigo (testes, extensões): só o texto da resposta.
        r = {"situacao": "respondida", "texto": str(r), "perguntas": lista,
             "respostas": {}, "livre": str(r)}
    situacao = r.get("situacao")
    if situacao == "indisponivel" or str(r.get("texto", "")).startswith("Não consegui abrir a pergunta"):
        return recusa(r.get("texto") or "Não consegui abrir a pergunta na interface.")
    if situacao in {"cancelada", "nova_mensagem"}:
        return consulta(r.get("texto") or "Pergunta cancelada")
    respostas = r.get("respostas") or {}
    pulada = situacao == "pulada"
    perguntas_cartao.registrar(_turno_id, lista, tipo, respostas, pulada=pulada)
    if pulada:
        return consulta(perguntas_cartao.TEXTO_PULADA)
    return consulta(perguntas_cartao.texto_para_o_modelo(
        lista, respostas, tipo=tipo, livre=r.get("livre") or r.get("texto") or ""))


registrar(Ferramenta(
    nome="perguntar_usuario_tarefa", grupo="geral", aviso="perguntar_usuario",
    descricao=("Pausa a tarefa e abre o cartão de perguntas no chat para o Vitor. Prefira "
               "perguntar a pausar ou desistir quando uma resposta dele destrava o trabalho: "
               "decisão real entre caminhos, informação que só ele tem, login, CAPTCHA, QR code "
               "ou algo que ele precise fazer. Para login, deixe a página aberta no navegador "
               "interno e use tipo login, dizendo o passo exato; o cartão oferece a ele assumir "
               "o navegador. Junte no mesmo cartão até 3 perguntas curtas e independentes, cada "
               "uma com 2 ou 3 opções concretas (rótulo de 1 a 5 palavras e uma frase sobre o "
               "efeito), a recomendada primeiro com recomendada=true. O cartão sempre aceita uma "
               "resposta livre. Não use para pedir permissão (as ações já passam pelo cartão de "
               "aprovação), nem para reconfirmar o que foi pedido, nem para preferências menores: "
               "nesses casos assuma o mais razoável e diga a suposição. Não repita uma pergunta já "
               "respondida ou pulada. Se ele pular, siga com o melhor julgamento. Depois da "
               "resposta, continue do passo em que parou. Nunca peça senhas ou códigos."),
    propriedades={
        "pergunta": {"type": "string", "description": "Pergunta única (formato simples)"},
        "tipo": {"type": "string", "enum": ["duvida", "login", "problema"]},
        "opcoes": {"type": "array", "items": {"type": "string"},
                   "description": "Formato simples: até 4 respostas curtas e distintas"},
        "recomendar_primeira": {"type": "boolean", "description": "Formato simples: destaca a primeira resposta"},
        "perguntas": {
            "type": "array", "maxItems": 3,
            "description": "Formato preferido: 1 a 3 perguntas no mesmo cartão",
            "items": {"type": "object", "properties": {
                "id": {"type": "string", "description": "Identificador curto, sem espaços"},
                "titulo": {"type": "string", "description": "Rótulo de até 12 caracteres, ex.: Banco, Login"},
                "pergunta": {"type": "string", "description": "Uma frase só"},
                "opcoes": {"type": "array", "maxItems": 3, "items": {"type": "object", "properties": {
                    "rotulo": {"type": "string", "description": "1 a 5 palavras"},
                    "descricao": {"type": "string", "description": "Uma frase com o efeito ou a troca"},
                    "recomendada": {"type": "boolean"},
                }, "required": ["rotulo"]}},
                "secreta": {"type": "boolean", "description": "Esconde a resposta no histórico"},
            }, "required": ["pergunta"]},
        },
    },
    obrigatorios=[], executar=_perguntar_usuario_tarefa,
))


def _navegador_interno_resultado(resultado: dict, leitura: bool = False):
    if not resultado.get("ok"):
        return recusa("Navegador interno: " + str(resultado.get("erro", "falha desconhecida")))
    texto = f"{resultado.get('titulo') or 'Página'} — {resultado.get('url') or 'em branco'}"
    if resultado.get("largura") and resultado.get("altura"):
        texto += f" (área {resultado['largura']}x{resultado['altura']})"
    if resultado.get("alvo"):
        texto += "\nElemento atingido: " + str(resultado["alvo"])
    if resultado.get("mudou") is False:
        texto += "\nSem mudança observável após o clique; confira a página antes de concluir."
    if resultado.get("upload_pendente"):
        texto += ("\nA página abriu um seletor de arquivo: use a ação enviar_arquivo "
                  "com o caminho completo em valor.")
    if leitura:
        texto += "\n\n" + str(resultado.get("texto", ""))
        return consulta(texto)
    return ResultadoFerramenta(texto, ok=True, mudou=bool(resultado.get("mudou", True)))


def _navegador_interno_abrir(endereco: str):
    import navegador_interno
    from urllib.parse import parse_qs, urlparse
    # O campo de endereço aceita busca textual; uma frase com data, produto,
    # preço e local de uma vez costuma esconder o site certo. A pesquisa do
    # navegador deve achar primeiro a fonte e refinar DENTRO dela. A busca
    # informacional via Brave API não passa por esta guarda.
    consulta = endereco
    try:
        partes = urlparse(endereco)
        if partes.hostname and any(
                partes.hostname == m or partes.hostname.endswith("." + m)
                for m in ("bing.com", "google.com", "brave.com", "duckduckgo.com")):
            consulta = (parse_qs(partes.query).get("q") or [endereco])[0]
    except ValueError:
        pass
    termos = consulta.split()
    if (len(termos) >= 8 and " " in consulta and
            any(termo.lower().strip(",.;:?!") in {
                "preço", "preco", "ingresso", "ingressos", "sessão", "sessao",
                "programação", "programacao", "horário", "horario", "data",
            } or any(ch.isdigit() for ch in termo) for termo in termos)):
        return recusa(
            "A busca do navegador juntou detalhes demais. Primeiro localize o "
            "site, empresa ou serviço com poucos termos (por exemplo, nome e "
            "cidade). Abra a fonte certa; depois procure produto, data, horário "
            "e preço dentro dela. URLs diretas continuam permitidas.")
    return _navegador_interno_resultado(navegador_interno.abrir(endereco))


def _navegador_interno_ler():
    import navegador_interno
    return _navegador_interno_resultado(navegador_interno.ler(), leitura=True)


def _navegador_interno_interagir(acao: str, alvo: str = "", valor: str = "",
                                 x: int = 0, y: int = 0, indice: int = 0):
    import navegador_interno
    if acao == "mapa":
        resultado = navegador_interno.comando("snapshot")
        if not resultado.get("ok"):
            return _navegador_interno_resultado(resultado)
        linhas = [f"{resultado.get('titulo', '')} | {resultado.get('url', '')}"]
        for item in resultado.get("elementos", []):
            partes = [f"[{item['ref']}] {item.get('tag', '')}"]
            if item.get("tipo"):
                partes.append(f"({item['tipo']})")
            if item.get("nome"):
                partes.append(json.dumps(item["nome"], ensure_ascii=False))
            if item.get("href"):
                partes.append(f"-> {item['href']}")
            if item.get("valor"):
                partes.append(f"valor={json.dumps(item['valor'], ensure_ascii=False)}")
            if item.get("marcado"):
                partes.append("[marcado]")
            if item.get("fora_da_tela"):
                partes.append("[fora da tela]")
            if item.get("dentro"):
                partes.append(f"[{item['dentro']}]")
            linhas.append(" ".join(partes))
        if len(linhas) == 1:
            linhas.append("Nenhum elemento interativo visível.")
        if len(resultado.get("elementos", [])) >= 200:
            linhas.append("(Mapa cortado em 200 elementos; role a página e faça o mapa de novo para ver o resto.)")
        return consulta("\n".join(linhas))
    if acao in {"clicar_ref", "preencher_ref"}:
        try:
            ref = int(str(alvo).strip().strip("[]"))
        except (TypeError, ValueError):
            return recusa("Informe em alvo o número da ref obtido com a ação mapa.")
        if acao == "clicar_ref":
            resultado = navegador_interno.comando("clicar_ref", ref)
        else:
            resultado = navegador_interno.comando("preencher_ref", ref, valor)
    elif acao == "clicar_texto" and alvo:
        resultado = navegador_interno.comando("clicar_texto", alvo)
    elif acao == "preencher" and alvo:
        resultado = navegador_interno.comando("preencher", alvo, valor)
    elif acao == "clicar":
        resultado = navegador_interno.comando("clicar", x, y, "left")
    elif acao == "rolar":
        resultado = navegador_interno.comando("rolar", 0, int(y or 500))
    elif acao == "tecla" and valor:
        resultado = navegador_interno.comando("tecla", valor)
    elif acao in {"voltar", "avancar", "recarregar"}:
        resultado = navegador_interno.comando(acao)
    elif acao == "aguardar":
        try:
            segundos = float(valor or 2)
        except (TypeError, ValueError):
            return recusa("Informe quantos segundos aguardar (entre 0,5 e 5).")
        resultado = navegador_interno.comando("aguardar", segundos)
    elif acao in {"nova_aba", "abas"}:
        resultado = navegador_interno.comando(acao)
    elif acao in {"trocar_aba", "fechar_aba"}:
        resultado = navegador_interno.comando(acao, indice)
    elif acao == "enviar_arquivo" and valor:
        import permissoes
        caminhos = [str(Path(c.strip()).expanduser()) for c in valor.split("\n") if c.strip()]
        for caminho in caminhos:
            if not Path(caminho).is_file():
                return recusa(f"Arquivo não encontrado: {caminho}")
            if not permissoes.dentro_das_liberadas(caminho):
                return recusa(f"{caminho} fica fora das pastas liberadas; peça ao Vitor para liberar.")
        resultado = navegador_interno.comando("enviar_arquivos", caminhos, alvo)
    else:
        return recusa("Ação inválida ou faltou alvo/valor no navegador interno.")
    if acao == "abas" and resultado.get("ok"):
        return consulta(json.dumps(resultado.get("abas", []), ensure_ascii=False))
    return _navegador_interno_resultado(resultado)


def _navegador_interno_ver(pergunta: str = "", contexto_tarefa: str = ""):
    import navegador_interno
    captura = navegador_interno.comando("estado")
    if not captura.get("ok"):
        return recusa("Não consegui ver o navegador interno: " + str(captura.get("erro")))
    import modelo
    # Inspeção técnica, como o screenshot do ChatGPT: quem decide e fala com
    # o Vitor é a Emily. Antes a análise usava a personalidade e a conversa
    # inteira, julgava se a página era "a certa" e prometia ações por conta.
    contexto = (f"Esta é uma captura do navegador interno da Emily, página '{captura.get('titulo') or ''}' "
                f"({captura.get('url') or ''}), {captura['largura']}x{captura['altura']} pixels. "
                "Descreva o que está na página. Não julgue se ela é a página certa para a tarefa "
                "e não proponha próximos passos: isso é decidido por quem pediu a análise.")
    if contexto_tarefa:
        contexto += f"\nContexto informado pela Emily: {contexto_tarefa[:600]}"
    resposta = modelo.analisar_imagem_arquivo(
        [captura["imagem"]], pergunta or "Descreva a página e os controles relevantes.", contexto)
    return consulta(resposta) if resposta else recusa("Não consegui analisar a imagem da página.")


registrar(Ferramenta(
    nome="navegador_interno_abrir", grupo="geral", aviso="abrir_app",
    descricao=("Abre URL HTTP/HTTPS ou pesquisa no navegador INTERNO da Emily, "
               "separado do Brave e visível no painel lateral do chat. "
               "Use quando for útil interagir com um site sem mexer no mouse do usuário. "
               "Ao pesquisar, comece com 2 a 5 termos para achar o site/entidade "
               "correta; depois procure filme, produto, data e preço dentro do site. "
               "Não envie a pergunta inteira como termos de busca."),
    propriedades={"endereco": {"type": "string", "description": "URL ou termos da busca"}},
    obrigatorios=["endereco"], executar=_navegador_interno_abrir,
))
registrar(Ferramenta(
    nome="navegador_interno_ler", grupo="geral", aviso="lendo_pagina",
    descricao="Lê título, URL e texto da página atual do navegador interno da Emily.",
    propriedades={}, somente_leitura=True, executar=_navegador_interno_ler,
))
registrar(Ferramenta(
    nome="navegador_interno_interagir", grupo="geral", aviso="lendo_pagina",
    descricao=("Interage com a página do navegador interno. Caminho mais rápido: "
               "use mapa para listar os elementos clicáveis com refs numeradas "
               "([12] button \"Entrar\"), depois clicar_ref ou preencher_ref com "
               "alvo = número da ref. Refaça o mapa após a página mudar; uma ref "
               "velha é recusada com aviso, nunca clica no lugar errado. Se o clique "
               "disser que o alvo está coberto (banner de cookies, pop-up), feche o "
               "aviso primeiro e tente de novo. "
               "Alternativas: clicar_texto ou preencher por seletor CSS; "
               "clique por x/y só após VER a página. "
               "Use abas para listar as abas e o índice para trocar_aba ou "
               "fechar_aba. Se o conteúdo ainda estiver carregando, use aguardar "
               "com valor em segundos (máximo 5), depois leia de novo. "
               "Para subir arquivo do PC: clique no botão de envio da página e use "
               "enviar_arquivo com o caminho completo em valor (um por linha; alvo "
               "opcional = seletor CSS do input file). Downloads vão para a pasta Downloads. "
               "Confirme o resultado após cada ação importante."),
    propriedades={
        "acao": {"type": "string", "enum": ["mapa", "clicar_ref", "preencher_ref", "clicar_texto", "preencher", "clicar", "rolar", "tecla", "voltar", "avancar", "recarregar", "aguardar", "abas", "trocar_aba", "nova_aba", "fechar_aba", "enviar_arquivo"]},
        "alvo": {"type": "string", "description": "Número da ref (clicar_ref/preencher_ref), texto visível a clicar ou seletor CSS para preencher"},
        "valor": {"type": "string", "description": "Texto do campo ou nome de tecla Playwright"},
        "x": {"type": "integer", "description": "Coordenada horizontal da área atual do navegador"},
        "y": {"type": "integer", "description": "Coordenada vertical para clique; distância de rolagem para rolar"},
        "indice": {"type": "integer", "description": "Número da aba informado pela ação abas"},
    },
    obrigatorios=["acao"], executar=_navegador_interno_interagir,
))
registrar(Ferramenta(
    nome="navegador_interno_ver", grupo="geral", aviso="analizando_pagina",
    descricao=("Captura e analisa visualmente a página do navegador interno da Emily. "
               "A análise só descreve a imagem; use para conferir layout, imagens ou "
               "estado visual que o mapa e a leitura não mostram."),
    propriedades={"pergunta": {"type": "string", "description": "O que observar na captura"},
                  "contexto_tarefa": {"type": "string", "description": (
                      "Opcional: em uma frase, o que você está fazendo, para a análise "
                      "entender o que procurar (ex.: 'conferindo se a busca da Wikipédia abriu')")}},
    somente_leitura=True,
    executar=_navegador_interno_ver,
))

# ═════════════════════════════════════════════════════════════════
# CATÁLOGO EM CAMADAS — o que entra na mesa por padrão
#
# O PROBLEMA, MEDIDO
# ──────────────────
# O caminho de voz mandava esquemas() sem filtro: 148 ferramentas, 94 mil
# caracteres, ~23.500 tokens. Junto com o system prompt e a memória isso dava
# ~25.800 tokens de ENTRADA por chamada, dos quais o catálogo era 91%. E o laço
# de ferramentas roda até MAX_VOLTAS_FERRAMENTA vezes por turno, então uma frase
# do Vitor podia custar ~155 mil tokens de entrada.
#
# Pior que o custo: das 148, um total de 106 são administração do Discord e
# operação do servidor de Minecraft. Falando por voz com o Vitor, ela quase
# nunca precisa delas — mas pagava por todas e, mais grave, tinha que ESCOLHER
# entre 148 opções: o que derruba a escolha da ferramenta é o ruído, e mesa
# cheia é a mesma doença. (A mesa atual é núcleo + busca: mesa_ferramentas.py.)
#
# A SOLUÇÃO
# ─────────
# Duas camadas. Por padrão vai só o grupo 'geral' (42 ferramentas, ~3.700
# tokens) mais UMA ferramenta de escalonamento: abrir_ferramentas(dominio).
# Quando o pedido é de Discord ou de Minecraft, ela chama essa ferramenta e o
# laço acrescenta aquele grupo ao catálogo da volta seguinte.
#
# O custo disso é uma ida a mais ao modelo quando o pedido É de administração.
# O ganho é 85% menos entrada em todo o resto — que é a esmagadora maioria.
#
# A descrição da ferramenta é o ÍNDICE: é ela que faz o modelo saber que existe
# mais coisa e quando pedir. Índice errado é pior que catálogo grande, porque a
# ferramenta simplesmente nunca é encontrada. Por isso ela lista exemplos reais
# de cada domínio em vez de dizer "ferramentas de Discord".
# ═════════════════════════════════════════════════════════════════


def _programar_pela_oracle() -> bool:
    """Windows instalado não tem o código-fonte: programa na cópia da Oracle."""
    if os.name != "nt" or os.getenv("EMILY_RUNTIME_CLOUD") == "1":
        return False
    try:
        import programacao as _p
        _p.root_source()
        return False
    except Exception:  # noqa: BLE001 - sem fonte local
        from emily_remote import oracle_url, token_dono
        return bool(oracle_url() and token_dono())


def _programacao_na_oracle(op: str, args: dict, *, timeout=(5, 250)) -> dict:
    import requests
    from emily_remote import oracle_url, token_dono
    try:
        resposta = requests.post(oracle_url() + "/programacao/nuvem",
                                 headers={"Authorization": "Bearer " + token_dono()},
                                 json={"operacao": op, "argumentos": args},
                                 timeout=timeout)
        dados = resposta.json()
    except (requests.RequestException, ValueError) as exc:
        return {"ok": False, "erro": "Não consegui falar com a cópia do código na Oracle: "
                + type(exc).__name__}
    return dados if isinstance(dados, dict) else {"ok": False, "erro": "resposta inválida da Oracle"}


def _status_programacao_oracle(args: dict, interromper_espera) -> dict:
    """Evita prender a parada atrás de uma consulta longa ao worker remoto."""
    import time

    espera = min(30, max(0, float(args.get("aguardar_segundos", 15))))
    fim = time.monotonic() + espera
    consulta = {**args, "aguardar_segundos": 0}
    while True:
        resultado = _programacao_na_oracle("status", consulta, timeout=(2, 3))
        if (resultado.get("estado") not in {"iniciando", "executando"}
                or interromper_espera() or time.monotonic() >= fim):
            return resultado
        time.sleep(0.3)


# Programação no chat comum: mesmo catálogo e autorização semântica das demais ações.
_ACOES_SESSAO_PROGRAMACAO = set()


def _registrar_programacao():
    # programacao_sessao envolve o programacao.py (protegido) para a mesma
    # sessão continuar depois de aplicar, sem abrir outra.
    import programacao_sessao as programacao
    import programacao_diario
    def execute(op, progress=None, **args):
        turno_id = str(args.pop('_turno_id', '') or '')
        interromper_espera = args.pop('_interromper_espera', None)
        remoto = (op not in {'simular', 'finalizar_emily'} and not args.get('propria_emily')
                  and _programar_pela_oracle())
        if remoto and args.get('sessao'):
            # Uma sessão local continua local mesmo se a pasta fonte for movida.
            import programacao_recuperacao
            remoto = not programacao_recuperacao.existe_localmente(args['sessao'])
        if remoto and op == "status" and args.get("trabalho") and interromper_espera:
            data = _status_programacao_oracle(args, interromper_espera)
        elif remoto:
            data = _programacao_na_oracle(op, args)
        else:
            data = programacao.execute(op, args, progress=progress,
                **({"interromper_espera": interromper_espera} if interromper_espera else {}))
        if data.get('ok') and args.get('sessao'):
            data.setdefault('sessao', args['sessao'])
        # O portão de engenharia acompanha a sessão persistente, inclusive
        # quando a conversa foi interrompida e o processo foi retomado.
        try:
            import programacao_recuperacao
            programacao_recuperacao.sincronizar_turno(turno_id, op, data, remoto=remoto)
        except Exception:
            pass
        # Diário/histórico: falha aqui nunca derruba a operação real.
        programacao_diario.registrar(op, args, data)
        return ResultadoFerramenta(texto=json.dumps(data, ensure_ascii=False),
            ok=bool(data.get("ok")), mudou=bool(data.get("ok") and op in {"aplicar", "finalizar_emily", "desfazer"}),
            erro="" if data.get("ok") else str(data.get("erro") or "programacao"))
    for op, desc, props, required in programacao.DEFINITIONS:
        _ACOES_SESSAO_PROGRAMACAO.add('programacao_' + op)
        registrar(Ferramenta(nome="programacao_"+op, grupo="programacao", descricao=desc,
            propriedades=props, obrigatorios=required, aviso="",
            somente_leitura=op in {"listar", "arquivos", "ler", "buscar", "status", "diff", "comentar", "comparar", "ambiente", "simular"},
            executar=lambda _op=op, **args: execute(_op, **args)))
    def execute_diario(op, **args):
        data = programacao_diario.execute(op, args)
        mudou = bool(data.get("ok")) and (op == "rascunho" and args.get("acao") in {"guardar", "apagar"}
                                          or op == "diario" and bool(args.get("texto")))
        return ResultadoFerramenta(texto=json.dumps(data, ensure_ascii=False), ok=bool(data.get("ok")),
            mudou=mudou, erro="" if data.get("ok") else "programacao")
    for op, desc, props, required in programacao_diario.DEFINITIONS:
        # Só grava nos arquivos de trabalho da própria Emily: nunca no projeto.
        registrar(Ferramenta(nome="programacao_"+op, grupo="programacao", descricao=desc,
            propriedades=props, obrigatorios=required, aviso="",
            somente_leitura=op in programacao_diario.SOMENTE_LEITURA,
            executar=lambda _op=op, **args: execute_diario(_op, **args)))

_registrar_programacao()

def _adb_sem_fio(operacao, nome="", endereco="", codigo="", espera=180):
    import subprocess
    import adb_sem_fio
    try:
        if operacao == "qr":
            destino = Path.home() / ".cache/emily/adb-pareamento.png"
            data = adb_sem_fio.iniciar(destino)
            if data.get("qr"):
                # O celular não lê o QR da própria tela: ele abre no monitor do PC.
                subprocess.Popen(["xdg-open", data["qr"]], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                data["mensagem"] = ("QR aberto na tela do PC. Peça ao Vitor: Opções do desenvolvedor > "
                                    "Depuração por Wi-Fi > Parear dispositivo com QR code. Depois chame "
                                    "aguardar com este nome; a tarefa fica parada até ele parear.")
        elif operacao == "aguardar":
            data = adb_sem_fio.aguardar(nome, timeout=espera)
        elif operacao == "codigo":
            data = adb_sem_fio.parear_codigo(endereco, codigo)
        elif operacao == "dispositivos":
            data = dict(ok=True, dispositivos=adb_sem_fio.dispositivos())
        else:
            data = dict(ok=False, mensagem="Use qr, aguardar, codigo ou dispositivos.")
    except (RuntimeError, OSError, subprocess.SubprocessError) as erro:
        data = dict(ok=False, mensagem=str(erro))
    return ResultadoFerramenta(texto=json.dumps(data, ensure_ascii=False), ok=bool(data.get("ok")),
                               erro="" if data.get("ok") else "adb_sem_fio")

registrar(Ferramenta(
    nome="programacao_adb_sem_fio", grupo="programacao",
    descricao=("Conecta o celular do Vitor por ADB sem fio (mesmo Wi-Fi do PC) para testar o app real "
               "sem cabo. qr: abre um QR de pareamento na tela do PC e devolve o nome; aguardar: pausa "
               "a tarefa até o celular parear e conectar (devolve o serial para programacao_android). "
               "codigo: pareia com IP:porta e código de 6 dígitos que o Vitor ditar, quando ele estiver "
               "só no celular. dispositivos: lista os já conectados por Wi-Fi. Peça o pareamento só "
               "quando o teste no aparelho for necessário."),
    propriedades={
        "operacao": {"type": "string", "enum": ["qr", "aguardar", "codigo", "dispositivos"]},
        "nome": {"type": "string", "description": "Nome devolvido por qr (para aguardar)."},
        "endereco": {"type": "string", "description": "IP:porta da tela de pareamento por código."},
        "codigo": {"type": "string", "description": "Código de 6 dígitos de pareamento."},
        "espera": {"type": "integer", "description": "Segundos esperando o QR (padrão 180, máx. 600)."},
    },
    obrigatorios=["operacao"],
    aviso="",
    executar=_adb_sem_fio,
))


def _pasta_sessao_programacao(sessao: str):
    from pathlib import Path
    if not sessao or not re.fullmatch(r"[0-9a-f]{32}", sessao):
        return None
    pasta = Path.home() / ".local" / "share" / "emily" / "programacao" / sessao
    return pasta if (pasta / "workspace").is_dir() else None


def _caixa_de_areia(operacao, nome="padrao", sessao="", fonte="", comando="", texto="",
                    script="", teto=180, largura=1280, altura=800):
    import shlex
    import subprocess
    import emily_sandbox as sbx
    try:
        pasta_sessao = _pasta_sessao_programacao(sessao)
        if operacao == "iniciar":
            origem = fonte or (str(pasta_sessao / "workspace") if pasta_sessao else "")
            data = sbx.iniciar(nome, origem or None, shlex.split(comando) if comando else None,
                               int(largura or 1280), int(altura or 800))
        elif operacao == "conversar":
            data = sbx.conversar(nome, texto, float(teto or 180))
        elif operacao == "enviar":
            data = sbx.enviar(nome, texto)
        elif operacao == "aguardar":
            data = sbx.aguardar_resposta(nome, float(teto or 180))
        elif operacao == "ler":
            data = dict(sbx.ler(nome), ok=True)
        elif operacao == "capturar":
            destino = None
            if pasta_sessao:
                destino = str(pasta_sessao / "capturas_sandbox" / f"{nome}-{int(time.time() * 1000)}.png")
            data = sbx.capturar(nome, destino)
            if pasta_sessao:
                data["arquivo_ver_imagem"] = "capturas_sandbox/" + os.path.basename(data["arquivo"])
        elif operacao == "executar":
            data = sbx.executar(nome, comando, float(teto or 60))
        elif operacao == "js":
            data = {"ok": True, "valor": sbx.js(nome, script, float(teto or 30))}
        elif operacao == "status":
            data = sbx.status(nome)
        elif operacao == "logs":
            data = sbx.logs(nome)
        elif operacao == "parar":
            data = sbx.parar(nome)
        else:
            data = dict(ok=False, mensagem="Operação desconhecida.")
    except (sbx.ErroSandbox, OSError, ValueError, subprocess.SubprocessError) as erro:
        data = dict(ok=False, mensagem=str(erro))
    return ResultadoFerramenta(texto=json.dumps(data, ensure_ascii=False, default=str), ok=bool(data.get("ok", True)),
                               mudou=operacao in {"iniciar", "parar"} and bool(data.get("ok", True)),
                               erro="" if data.get("ok", True) else "caixa_de_areia")


registrar(Ferramenta(
    nome="programacao_caixa_de_areia", grupo="programacao",
    descricao=("Caixa de areia: roda a Emily DE VERDADE (backend, interface e modelos reais) ou qualquer "
               "programa numa tela virtual isolada, sem abrir nada no monitor do Vitor e sem mexer nos "
               "dados, memória, Discord, casa ou Oracle dele (disco só leitura, HOME vazio, só as chaves "
               "de modelo). iniciar: com sessao, sobe a cópia daquela sessão de programação; com fonte, "
               "outra pasta; com comando, qualquer programa (ex.: 'python3 app.py'). conversar: manda "
               "mensagem no chat da Emily da caixa e espera a resposta inteira. enviar/aguardar/ler: o "
               "mesmo em passos. capturar: print da tela virtual (com sessao, devolve arquivo_ver_imagem "
               "para programacao_ver_imagem). executar: comando dentro da caixa, na mesma tela (testar CLI, "
               "abrir outro app, xdotool). js: JavaScript na interface da Emily da caixa. logs: saída do app. "
               "parar: encerra e apaga a cópia. Use para testar fluxos completos antes de aplicar; pare ao terminar."),
    propriedades={
        "operacao": {"type": "string", "enum": ["iniciar", "conversar", "enviar", "aguardar", "ler", "capturar",
                                                "executar", "js", "status", "logs", "parar"]},
        "nome": {"type": "string", "description": "Nome da caixa (padrão 'padrao'); várias podem rodar juntas."},
        "sessao": {"type": "string", "description": "Sessão de programação: fonte da cópia e destino dos prints."},
        "fonte": {"type": "string", "description": "Pasta a copiar para a caixa, se não for a da sessão."},
        "comando": {"type": "string", "description": "Programa a rodar (iniciar) ou comando dentro da caixa (executar)."},
        "texto": {"type": "string", "description": "Mensagem para conversar/enviar."},
        "script": {"type": "string", "description": "JavaScript para js."},
        "teto": {"type": "integer", "description": "Segundos de espera (conversar padrão 180)."},
        "largura": {"type": "integer"}, "altura": {"type": "integer"},
    },
    obrigatorios=["operacao"],
    aviso="",
    executar=_caixa_de_areia,
))

def _identificar_musica(fonte='sistema', segundos=12, audd=False):
    import music_discovery
    return json.dumps(music_discovery.identify(fonte, segundos, audd), ensure_ascii=False)

registrar(Ferramenta(nome='identificar_musica', grupo='geral',
    descricao='Identifica a música tocando agora e mostra um cartão na tela, mesmo com a Emily minimizada. Sistema captura o áudio do PC; microfone captura o ambiente. Só use quando o usuário pedir identificar música. Não adivinhe nomes em caso de falha. Instrumentais também são aceitos. AudD só se configurado e solicitado como segunda tentativa.',
    propriedades={'fonte': {'type':'string','enum':['sistema','microfone']},
        'segundos': {'type':'integer','enum':[12,24]}, 'audd': {'type':'boolean'}},
    obrigatorios=[], executar=_identificar_musica))

# Recuperação literal do contexto arquivado, disponível sem abrir domínio.
def _registrar_contexto():
    import contexto_chat
    def ler(fn, limite=contexto_chat.LIMITE_PAGINA_FERRAMENTA, **argumentos):
        return json.dumps(fn(limite=limite, **argumentos), ensure_ascii=False)

    for nome, fn, props, required in [
        ("contexto_recuperar", contexto_chat.recover,
         {"arquivo":{"type":"string"},"consulta":{"type":"string"},"inicio":{"type":"integer"},"limite":{"type":"integer"}}, ["arquivo"]),
        ("contexto_ler_mensagem", contexto_chat.read_message,
         {"arquivo":{"type":"string"},"indice":{"type":"integer"},"inicio":{"type":"integer"},"limite":{"type":"integer"}}, ["arquivo","indice"]),
    ]:
        registrar(Ferramenta(nome=nome,grupo="geral",descricao=("Busque um dado específico no arquivo de contexto, identificado pelo ID. "
                       "Limite em caracteres, mínimo 1000. Para continuar a leitura, use proximo como inicio. "
                       "Não releia a mesma página nem execute ações antigas."),
            propriedades=props,obrigatorios=required,somente_leitura=True,aviso="",executar=lambda _fn=fn, **a: ler(_fn, **a)))
_registrar_contexto()

# ═════════════════════════════════════════════════════════════════
# CATÁLOGO — CASA: lâmpada e tomada Tuya
#
# O trabalho fica no casa_inteligente.py. No PC fala direto pela rede de casa
# (com a nuvem da Tuya de reserva); na Oracle, que atende o Android e o
# Discord, vai só pela nuvem. A tomada serve ao aparelho que o Vitor citar
# (PC, ventilador, air fryer...). Só o PC tem trava, e a Emily do PC não liga nem
# corta a própria energia: isso é feito pela Oracle (celular e Discord).
# ═════════════════════════════════════════════════════════════════

def _casa():
    import casa_inteligente
    if not casa_inteligente.configurada():
        raise casa_inteligente.CasaErro(
            "A casa ainda não está configurada (faltam os aparelhos da Tuya nesta máquina).")
    return casa_inteligente


def _casa_estado():
    try:
        casa = _casa()
        return consulta(casa.descrever_estado(casa.estado()))
    except Exception as e:  # noqa: BLE001 - CasaErro e falhas de rede viram recusa
        return recusa(str(e))


registrar(Ferramenta(
    nome="casa_estado",
    descricao=(
        "Lê o estado real da lâmpada e da tomada inteligente da casa do Vitor: se "
        "estão ligadas, cor, brilho e temperatura da luz, e o consumo da tomada. "
        "Use quando o Vitor perguntar como elas estão e quando um comando falhar. Depois de "
        "um comando que retornou ok a ação JÁ foi feita: não diga que se confundiu nem repita "
        "só porque uma conferência logo em seguida pareceu diferente."
    ),
    propriedades={},
    aviso="",
    executar=lambda: _casa_estado(),
    somente_leitura=True,
))


def _casa_luz(acao: str, cor: str = "", brilho=None, temperatura=None, alvo: str = ""):
    try:
        casa = _casa()
        r = casa.controlar_luz(acao, alvo=alvo, cor=cor, brilho=brilho, temperatura=temperatura)
        _avisar_agenda_em_segundo_plano("controlar_luz", {"acao": acao})
        return ResultadoFerramenta(texto=r["mensagem"], ok=True, mudou=True)
    except Exception as e:  # noqa: BLE001
        return recusa(str(e))


registrar(Ferramenta(
    nome="controlar_luz",
    descricao=(
        "Controla a lâmpada inteligente RGB do Vitor. acao: ligar, desligar, "
        "alternar, cor (passe cor: vermelho, laranja, amarelo, verde, ciano, azul, "
        "roxo, lilás, rosa, magenta, branca, quente, fria ou um código #rrggbb), "
        "brilho (passe brilho 1-100), temperatura (passe temperatura 0 = bem "
        "quente/amarelada a 100 = bem fria/azulada) ou branco (volta à luz branca). "
        "Pode combinar cor ou temperatura com brilho numa chamada só. Os comandos "
        "são absolutos: não repita uma chamada que deu certo."
    ),
    propriedades={
        "acao": {"type": "string", "enum": ["ligar", "desligar", "alternar", "cor", "brilho", "temperatura", "branco"],
                 "description": "O que fazer com a luz."},
        "cor": {"type": "string", "description": "Nome da cor ou #rrggbb, para acao=cor."},
        "brilho": {"type": "integer", "description": "Brilho de 1 a 100."},
        "temperatura": {"type": "integer", "description": "0 = bem quente, 100 = bem fria (luz branca)."},
        "alvo": {"type": "string", "description": "Nome da lâmpada, só se houver mais de uma."},
    },
    obrigatorios=["acao"],
    aviso="",
    executar=lambda acao, cor="", brilho=None, temperatura=None, alvo="":
        _casa_luz(acao, cor, brilho, temperatura, alvo),
))


def _pc_responde() -> Optional[bool]:
    """Na Oracle: o gateway do PC responde pelo túnel? None = não deu pra saber."""
    try:
        import requests
        cfg = json.loads(Path(os.environ["EMILY_RELAY_CONFIG"]).read_text())
        with requests.get(cfg["pc_url"].rstrip("/") + "/pc/status",
                          headers={"Authorization": "Bearer " + cfg["pc_token"]},
                          timeout=(2, 3), allow_redirects=False) as r:
            return r.status_code == 200
    except (KeyError, OSError, ValueError):
        return None
    except Exception:  # noqa: BLE001 - recusa de conexão: túnel caído, PC fora
        return False


def _controlar_tomada(acao: str, aparelho: str = "", aguardar_pc: bool = False):
    if acao not in {"estado", "ligar", "desligar", "trocar", "cancelar"}:
        return recusa("Use estado, ligar, desligar, trocar ou cancelar.")
    na_oracle = os.getenv("EMILY_RUNTIME_CLOUD") == "1"
    try:
        casa = _casa()
        r = casa.controlar_tomada(
            acao, aparelho,
            # Na Oracle, "PC ligado" é o gateway responder. No PC, ele está ligado por definição.
            pc_online=_pc_responde if na_oracle else (lambda: True),
            aguardar_pc=bool(aguardar_pc), no_pc=not na_oracle)
        texto = r["mensagem"]
        if r.get("ok") and acao in {"ligar", "desligar"} and not na_oracle:
            _avisar_agenda_em_segundo_plano("controlar_tomada", {"acao": acao, "aparelho": aparelho})
        if r.get("requer_confirmacao"):
            texto += (" O corte forçado só existe no celular, com a confirmação do Vitor no turno "
                      "seguinte; por aqui o caminho seguro é desligar o PC e pedir de novo com "
                      "aguardar_pc=true.")
        if acao == "estado":
            return consulta(texto)
        # "Não mexi" por conflito é recusa, não ação feita.
        return ResultadoFerramenta(texto=texto, ok=bool(r.get("ok")), mudou=bool(r.get("ok")))
    except Exception as e:  # noqa: BLE001
        return recusa(str(e))


registrar(Ferramenta(
    nome="controlar_tomada",
    descricao=(
        "Liga ou desliga a energia da tomada inteligente do Vitor para o APARELHO QUE ELE "
        "CITAR: ventilador, air fryer, PC, qualquer eletrodoméstico. Ele troca o aparelho de "
        "tomada quando quiser e a Emily não precisa perguntar onde está: pegue o nome do pedido "
        "('liga o ventilador' -> aparelho=ventilador). Se ele só disse 'liga a tomada', deixe "
        "aparelho vazio e vale o último citado; se não houver, pergunte o nome. acao=estado lê "
        "a tomada (ligada, watts, último aparelho); trocar só anota qual aparelho está na tomada, "
        "sem ligar nada. Se voltar 'Não mexi... não tenho certeza', NÃO insista: pergunte ao "
        "Vitor se o aparelho já está na tomada e, se ele confirmar, chame acao=trocar e repita o "
        "pedido. Comandos são absolutos: não repita o que já deu certo. Com aparelho=PC isto só "
        "liga/corta a energia do estabilizador: o PC só é cortado se já estiver desligado (ou "
        "aguardar_pc=true, que espera ele apagar); não desliga o PC, para isso use pc_energia."
    ),
    propriedades={
        "acao": {"type": "string", "enum": ["estado", "ligar", "desligar", "trocar", "cancelar"]},
        "aparelho": {"type": "string",
                     "description": "Nome do aparelho como o Vitor falou (ventilador, air fryer, PC). "
                                    "Vazio = o último citado."},
        "aguardar_pc": {"type": "boolean",
                        "description": "Com aparelho=PC e acao=desligar: esperar o PC desligar e então cortar."},
    },
    obrigatorios=["acao"],
    aviso="",
    executar=lambda acao, aparelho="", aguardar_pc=False: _controlar_tomada(acao, aparelho, aguardar_pc),
))


# ─── Agenda da casa ("liga a air fryer daqui 20 minutos") ──────────
# A agenda vive na Oracle (agenda_casa.py), que fica sempre ligada: o timer
# dispara com o PC desligado e o celular vê a mesma lista. Na Oracle a
# ferramenta usa o módulo direto; no PC ela fala com a Oracle pelo relay.

def _agenda_na_oracle(dados: dict) -> dict:
    import requests
    from cloud_runtime_client import CONFIG
    cfg = json.loads(CONFIG.read_text())
    r = requests.post(cfg["url"].rstrip("/") + "/admin/casa",
                      headers={"Authorization": "Bearer " + cfg["key"]},
                      json={"operation": "agenda", "args": dados}, timeout=(4, 20))
    try:
        corpo = r.json()
    except ValueError:
        corpo = {}
    if not isinstance(corpo, dict) or "mensagem" not in corpo:
        raise RuntimeError(f"a Oracle não respondeu à agenda (HTTP {r.status_code})")
    return corpo


def _agenda_local(dados: dict) -> dict:
    import agenda_casa
    import cloud_runtime_server
    acao = dados.get("acao")
    if acao == "listar":
        return agenda_casa.listar()
    if acao == "agendar":
        return agenda_casa.agendar(dados.get("ferramenta", ""), dados.get("args") or {}, dados.get("quando", ""))
    if acao == "cancelar":
        return agenda_casa.cancelar(dados.get("referencia", ""), todos=dados.get("todos") is True)
    if acao == "remarcar":
        return agenda_casa.remarcar(dados.get("referencia", ""), dados.get("quando", ""))
    if acao == "agora":
        return agenda_casa.executar_agora(dados.get("referencia", ""), cloud_runtime_server.executar_casa)
    raise ValueError("ação da agenda inválida")


def _pedido_agenda(acao: str, ferramenta: str = "", acao_aparelho: str = "", quando: str = "",
                   aparelho: str = "", cor: str = "", brilho=None, temperatura=None,
                   referencia: str = "", todos: bool = False):
    dados = {"acao": acao, "quando": quando, "referencia": referencia, "todos": bool(todos)}
    if acao == "agendar":
        args = {"acao": acao_aparelho}
        if ferramenta == "controlar_tomada":
            args["aparelho"] = aparelho
        else:
            args.update({k: v for k, v in (("cor", cor), ("brilho", brilho), ("temperatura", temperatura))
                         if v not in (None, "")})
        dados.update(ferramenta=ferramenta, args=args)
    return dados


def _agendar_casa(acao: str, ferramenta: str = "", acao_aparelho: str = "", quando: str = "",
                  aparelho: str = "", cor: str = "", brilho=None, temperatura=None,
                  referencia: str = "", todos: bool = False):
    if acao not in {"agendar", "listar", "cancelar", "remarcar", "agora"}:
        return recusa("Use agendar, listar, cancelar, remarcar ou agora.")
    dados = _pedido_agenda(acao, ferramenta, acao_aparelho, quando, aparelho,
                          cor, brilho, temperatura, referencia, todos)
    if acao == "agendar" and ferramenta == "controlar_tomada" and acao_aparelho == "desligar":
        # A autorização de corte só pode ser consumida pelo caminho real.
        try:
            import casa_inteligente
            if casa_inteligente._consumir_autorizacao_corte():
                dados["args"]["aprovado"] = True
        except Exception:  # noqa: BLE001
            pass
    try:
        r = _agenda_local(dados) if os.getenv("EMILY_RUNTIME_CLOUD") == "1" else _agenda_na_oracle(dados)
    except Exception as e:  # noqa: BLE001 - AgendaErro, CasaErro e rede viram recusa
        return recusa(str(e) if str(e) else "A agenda da casa não respondeu agora.")
    if acao == "listar":
        return consulta(r.get("mensagem", ""))
    return ResultadoFerramenta(texto=r.get("mensagem", ""), ok=bool(r.get("ok")), mudou=bool(r.get("ok")))


def _novidades(acao: str = "status", nome: str = "", descricao: str = "", consultas=None,
               feeds=None, max_por_dia=None, intervalo_min=None, silencio_inicio: str = "",
               silencio_fim: str = "", acordar: str = "", resumo_hora: str = "",
               dias: str = "", inicio: str = "", fim: str = "", motivo: str = ""):
    dados = {k: v for k, v in dict(
        acao=acao, nome=nome, descricao=descricao, consultas=consultas, feeds=feeds,
        max_por_dia=max_por_dia, intervalo_min=intervalo_min, silencio_inicio=silencio_inicio,
        silencio_fim=silencio_fim, acordar=acordar, resumo_hora=resumo_hora, dias=dias,
        inicio=inicio, fim=fim, motivo=motivo).items() if v not in (None, "", [])}
    try:
        if os.getenv("EMILY_RUNTIME_CLOUD") == "1":
            import novidades
            r = novidades.configurar(dados)
        else:
            import requests
            from cloud_runtime_client import CONFIG
            cfg = json.loads(CONFIG.read_text())
            resp = requests.post(cfg["url"].rstrip("/") + "/admin/casa",
                                 headers={"Authorization": "Bearer " + cfg["key"]},
                                 json={"operation": "novidades", "args": dados},
                                 timeout=(4, 120 if acao == "verificar_agora" else 20))
            try:
                r = resp.json()
            except ValueError:
                r = {}
            if not isinstance(r, dict) or "mensagem" not in r:
                raise RuntimeError(f"a Oracle não respondeu às novidades (HTTP {resp.status_code})")
    except Exception as e:  # noqa: BLE001 - NovidadesErro e rede viram recusa
        return recusa(str(e) or "O vigia de novidades não respondeu agora.")
    if acao in {"status", "recentes", "verificar_agora"}:
        return consulta(r.get("mensagem", ""))
    return ResultadoFerramenta(texto=r.get("mensagem", ""), ok=bool(r.get("ok")), mudou=bool(r.get("ok")))


def _rotina(acao: str = "resumo", chave: str = "", valor: str = ""):
    args = {"acao": acao, "chave": chave, "valor": valor}
    try:
        import rotina
        if rotina.na_oracle():
            r = rotina.atender(args)
        else:
            r = rotina._pedir_oracle(args, timeout=(4, 20))
            if "mensagem" not in r:
                raise RuntimeError("a Oracle não respondeu sobre a rotina")
    except Exception as e:  # noqa: BLE001 - RotinaErro e rede viram recusa
        return recusa(str(e) or "Não consegui falar com a rotina agora.")
    if acao == "resumo":
        return consulta(r.get("mensagem", ""))
    return ResultadoFerramenta(texto=r.get("mensagem", ""), ok=bool(r.get("ok")), mudou=bool(r.get("ok")))


registrar(Ferramenta(
    nome="rotina_vitor",
    descricao=(
        "Perfil de rotina do Vitor, aprendido sozinho na nuvem (horário de acordar e dormir, "
        "quando joga, quando está no Linux ou no Windows, quando fala com você, o que mais pede). "
        "O resumo já vem no seu contexto; use esta ferramenta para ver tudo (acao=resumo) ou quando "
        "ele CORRIGIR a rotina: acao=corrigir com chave acordar, acordar_fds, dormir, dormir_fds "
        "(valor HH:MM; valor vazio volta ao aprendido) ou chave=nota com uma observação curta "
        "('quinta tenho aula de manhã'). Se ele disser que um humor registrado tá errado "
        "('não tô estressado'), acao=corrigir chave=humor_errado valor=rótulo apaga esses registros. "
        "acao=esquecer_nota tira uma observação pelo trecho. "
        "Também junta celular (tela, carregador, mídia, Wi-Fi de casa), luz, sono medido, partidas "
        "do LoL, commits do GitHub, como ele disse que tava e o seu diário do dia. acao=lol_agora "
        "puxa as partidas do LoL na hora; acao=riot_id com valor Nome#TAG troca a conta do LoL."
    ),
    propriedades={
        "acao": {"type": "string", "enum": ["resumo", "corrigir", "esquecer_nota", "lol_agora", "riot_id"]},
        "chave": {"type": "string", "enum": ["acordar", "acordar_fds", "dormir", "dormir_fds", "nota",
                                             "humor_errado"]},
        "valor": {"type": "string", "description": "HH:MM, texto da nota ou trecho a esquecer."},
    },
    obrigatorios=["acao"],
    executar=lambda acao="resumo", **k: _rotina(acao, **k),
))


def _lore_genshin(acao: str = "consultar", **args):
    dados = dict(args, acao=acao)
    try:
        import lore_genshin
        if lore_genshin.na_oracle():
            r = lore_genshin.atender(dados)
        else:
            r = lore_genshin._pedir_oracle(dados)
            if "mensagem" not in r:
                raise RuntimeError("a Oracle não respondeu sobre a lore")
    except Exception as e:  # noqa: BLE001 - LoreErro e rede viram recusa
        return recusa(str(e) or "Não consegui falar com a biblioteca de lore agora.")
    if acao in {"consultar", "status", "teoria_listar"}:
        return consulta(r.get("mensagem", "")) if r.get("ok", True) else recusa(r.get("mensagem", ""))
    return ResultadoFerramenta(texto=r.get("mensagem", ""), ok=bool(r.get("ok")), mudou=bool(r.get("ok")))


registrar(Ferramenta(
    nome="lore_genshin",
    descricao=(
        "Biblioteca de lore do Genshin Impact na nuvem: textos do próprio jogo (livros, cutscenes, "
        "descrições de arma/artefato, histórias de personagem, em inglês e português), páginas de "
        "lore da wiki, leaks e posts oficiais que o vigia coletou e o caderno de teorias do Vitor. "
        "USE SEMPRE que ele quiser debater lore, teoria, personagem, região ou evento do Genshin, "
        "antes de responder de memória. acao=consultar com perguntas = lista de 2 a 6 buscas "
        "diferentes EM INGLÊS sobre o mesmo tema (nomes próprios, sinônimos, entidades ligadas: ex. "
        "['Khaenri'ah cataclysm', 'Eclipse Dynasty', 'Gold Rhinedottir', 'Dainsleif curse']), pra "
        "juntar pontas espalhadas. Pode citar versão do jogo na busca ('7.1 Ronova', 'version 4.2 "
        "Furina', 'Luna II'): a biblioteca sabe o que entrou em cada versão (quests, personagens, "
        "áreas) e puxa esses textos, sem precisar pesquisar na internet. "
        "Cada trecho vem marcado CÂNONE, WIKI, OFICIAL, LEAK ou TEORIA: "
        "cite a fonte e nunca trate leak/teoria como cânone. Leak pode ser usado (ele gosta). "
        "teoria_salvar (titulo, ideia, apoia, contradiz, palavras-chave em inglês pra o vigia "
        "avisar quando sair algo que mexe nela, status aberta/confirmada/derrubada), teoria_listar, "
        "teoria_esquecer, status, atualizar_agora (remonta a biblioteca)."
    ),
    propriedades={
        "acao": {"type": "string", "enum": ["consultar", "status", "atualizar_agora", "teoria_salvar",
                                             "teoria_listar", "teoria_esquecer"]},
        "perguntas": {"type": "array", "items": {"type": "string"},
                      "description": "Buscas em inglês, 2 a 6, sobre o mesmo tema."},
        "limite": {"type": "integer", "description": "Quantos trechos (padrão 12, máx. 25)."},
        "incluir_leaks": {"type": "boolean"},
        "idioma": {"type": "string", "enum": ["", "en", "pt"]},
        "titulo": {"type": "string"},
        "ideia": {"type": "string"},
        "apoia": {"type": "string", "description": "Evidências a favor, separadas por ';'."},
        "contradiz": {"type": "string", "description": "Evidências contra, separadas por ';'."},
        "palavras": {"type": "string", "description": "Palavras-chave em inglês, separadas por ';'."},
        "status": {"type": "string", "enum": ["", "aberta", "confirmada", "derrubada"]},
    },
    obrigatorios=["acao"],
    executar=_lore_genshin,
))


registrar(Ferramenta(
    nome="novidades",
    descricao=(
        "Vigia de novidades que roda na nuvem e conta ao Vitor por iniciativa própria (no PC "
        "pelo chat, longe dele chamando no celular). Use quando ele quiser receber, parar ou "
        "ajustar novidades de um assunto (jogos, programação, IA...), dizer horários ou perguntar "
        "o que você contou. acao=adicionar_tema (nome, descricao do que interessa, consultas em pt "
        "e inglês, feeds RSS opcionais), remover_tema, pausar_tema, ajustar (max_por_dia, "
        "intervalo_min, silencio_inicio/silencio_fim, acordar, resumo_hora em HH:MM), "
        "ocupado_adicionar (dias como 'seg-sex', inicio, fim, motivo: ex. aula, trabalho), "
        "ocupado_remover (motivo), status, recentes (o que já contou e o que está guardado), "
        "verificar_agora (procura já). Urgente fura o limite diário; de madrugada com ele longe "
        "do PC fica pra manhã; jogando, só urgente."
    ),
    propriedades={
        "acao": {"type": "string", "enum": ["status", "recentes", "adicionar_tema", "remover_tema",
                                             "pausar_tema", "ajustar", "ocupado_adicionar",
                                             "ocupado_remover", "verificar_agora"]},
        "nome": {"type": "string", "description": "Nome do tema."},
        "descricao": {"type": "string", "description": "O que ele quer saber desse tema."},
        "consultas": {"type": "array", "items": {"type": "string"},
                      "description": "Buscas de notícia (até 6), em português e inglês."},
        "feeds": {"type": "array", "items": {"type": "string"}, "description": "URLs https de RSS/Atom."},
        "max_por_dia": {"type": "integer"}, "intervalo_min": {"type": "integer"},
        "silencio_inicio": {"type": "string"}, "silencio_fim": {"type": "string"},
        "acordar": {"type": "string"}, "resumo_hora": {"type": "string"},
        "dias": {"type": "string"}, "inicio": {"type": "string"}, "fim": {"type": "string"},
        "motivo": {"type": "string"},
    },
    obrigatorios=["acao"],
    aviso="",
    executar=lambda acao="status", **k: _novidades(acao, **k),
))


registrar(Ferramenta(
    nome="agendar_casa",
    descricao=(
        "Agenda uma ação da luz ou da tomada para DEPOIS: 'liga a air fryer daqui 20 minutos', "
        "'desliga a luz às 23h', 'deixa a luz azul às 19:30', 'desliga o ventilador em 1 hora e meia'. "
        "Use isto (e NÃO controlar_luz/controlar_tomada) sempre que o pedido tiver um tempo ou horário. "
        "acao=agendar: ferramenta=controlar_tomada (com aparelho) ou controlar_luz, acao_aparelho "
        "(ligar, desligar; na luz também cor, brilho, temperatura, branco) e quando ('20 minutos', "
        "'1 hora e meia', '22:30', 'amanhã 7h'). acao=listar mostra o que está marcado. "
        "acao=cancelar e acao=remarcar (com quando novo) usam referencia: o id ou palavras como "
        "'air fryer' ou 'luz'. acao=agora faz já o que estava agendado e tira da lista. Vale com o PC "
        "desligado: a agenda roda na nuvem. Se o Vitor fizer na hora a mesma ação de um agendamento, "
        "ele sai sozinho da lista."
    ),
    propriedades={
        "acao": {"type": "string", "enum": ["agendar", "listar", "cancelar", "remarcar", "agora"]},
        "ferramenta": {"type": "string", "enum": ["controlar_tomada", "controlar_luz"]},
        "acao_aparelho": {"type": "string",
                          "description": "ligar, desligar; na luz também cor, brilho, temperatura, branco."},
        "quando": {"type": "string", "description": "'20 minutos', '1 hora e meia', '22:30', 'amanhã 7h'."},
        "aparelho": {"type": "string", "description": "Aparelho na tomada, como o Vitor falou."},
        "cor": {"type": "string"}, "brilho": {"type": "integer"}, "temperatura": {"type": "integer"},
        "referencia": {"type": "string", "description": "id ou palavras do agendamento (cancelar/remarcar/agora)."},
        "todos": {"type": "boolean", "description": "Com cancelar: todos os que combinarem."},
    },
    obrigatorios=["acao"],
    aviso="",
    executar=lambda acao, ferramenta="", acao_aparelho="", quando="", aparelho="", cor="",
                    brilho=None, temperatura=None, referencia="", todos=False:
        _agendar_casa(acao, ferramenta, acao_aparelho, quando, aparelho, cor, brilho,
                      temperatura, referencia, todos),
))


def _avisar_agenda_em_segundo_plano(ferramenta: str, args: dict) -> None:
    """Emily do PC fez a ação na hora: o agendamento igual pendente sai da lista.

    Em thread: a resposta ao Vitor não pode esperar a ida e volta à Oracle.
    """
    if os.getenv("EMILY_RUNTIME_CLOUD") == "1":
        return

    def trabalho():
        try:
            _agenda_na_oracle({"acao": "resolver", "ferramenta": ferramenta, "args": args})
        except Exception:  # noqa: BLE001 - sem Oracle, a agenda continua como estava
            pass

    threading.Thread(target=trabalho, name="agenda-resolver", daemon=True).start()


GRUPO_PADRAO = "geral"

# Volta ao comportamento antigo: 148 ferramentas em toda chamada. Existe pra
# poder medir a diferença sem editar código, e pra ter uma saída de emergência
# caso ela pare de achar alguma ferramenta atrás do escalonamento.
CATALOGO_COMPLETO = os.getenv("EMILY_CATALOGO_COMPLETO", "0").strip() == "1"

# Grupos que NÃO vão na mesa por padrão, e o que dizer ao modelo sobre cada um.
GRUPOS_SOB_DEMANDA: Dict[str, str] = {
    "programacao": "programar pelo chat comum: corrigir a Emily PC/Android e projetos, criar cópia persistente, ler/editar fontes, testes e prévias, USB, diff, aplicar e desfazer. Combine pesquisa, navegador, terminal e tela; não exige modo editor nem Emily Code.",
    "discord": (
        "administrar o servidor de Discord: criar/editar/deletar canal, cargo e "
        "categoria, permissão, convite, emoji, tópico; banir, expulsar, castigar, "
        "apelidar e mover membro de call; mandar, apagar, fixar e buscar mensagem; "
        "regras do servidor, lembretes, agenda, o que ela notou no servidor, o que "
        "ela sabe de um membro, e o controle da escuta de call"
    ),
    "github": (
        "mexer no GitHub do Vitor: criar/deletar repositório, ver e listar "
        "repositórios e usuários; ler, escrever, apagar e listar arquivos e README; "
        "ver commits; listar e criar branches; abrir, ver, mesclar e fechar pull "
        "request; listar, abrir, fechar e comentar issues"
    ),
    "code": (
        "o Emily Code: mexer no código e nos arquivos da pasta de projeto do "
        "Vitor. Ler, escrever, editar, apagar, renomear e mover arquivos; listar "
        "pastas e ver a estrutura do projeto; buscar texto e achar arquivos; "
        "executar comandos e scripts; fazer perguntas ao Vitor pra esclarecer "
        "antes de agir. Escrita e execução pedem permissão dele."
    ),
    "nuvem": (
        "SÓ arquivos: o Arquivo da Emily (Emily Cloud), o disco onde ela guarda "
        "arquivos do Vitor: guardar, buscar, listar, ler, organizar, renomear, "
        "mover, favoritar, exportar e sincronizar arquivos; criar e revogar "
        "links; usar lixeira e restaurar itens. NÃO é o servidor Oracle"
    ),
    "oracle": (
        "a Oracle, o servidor da Emily na nuvem (quando o Vitor diz só 'a nuvem', "
        "é esta): ver se os serviços estão no ar, uptime, carga, disco, memória e "
        "versão do código publicado; ler logs; reiniciar serviço. Publicação do "
        "código é automática ao aplicar mudança na programação"
    ),
}


def _abrir_ferramentas(dominio: str) -> str:
    """
    Placeholder. Quem realmente executa é o laço de ferramentas, que é o único
    que pode trocar o catálogo da chamada seguinte.

    Se a execução chegar até aqui, é porque o laço em uso não implementa
    escalonamento. Nesse caso a resposta diz a verdade em vez de fingir que
    abriu — ferramenta que mente sobre o próprio efeito é o pior tipo de bug
    que este projeto já teve.
    """
    conhecido = dominio in GRUPOS_SOB_DEMANDA
    if not conhecido:
        return (f"Não existe o domínio '{dominio}'. Os que existem: "
                f"{', '.join(sorted(GRUPOS_SOB_DEMANDA))}.")
    return ("Neste caminho de conversa eu não consigo abrir mais ferramentas. "
            "Responda com o que já está na mesa, ou diga que isso precisa ser "
            "pedido pelo Discord.")


registrar(Ferramenta(
    nome="abrir_ferramentas",
    grupo=GRUPO_PADRAO,
    descricao=(
        "Traz para a mesa um conjunto de ferramentas que não está carregado agora. "
        "Chame ANTES de tentar fazer a coisa, quando o pedido for de um destes "
        "domínios:\n"
        + "\n".join(f"- {nome}: {oque}" for nome, oque in GRUPOS_SOB_DEMANDA.items())
        + "\n\nDepois de chamar, as ferramentas do domínio aparecem e você usa a "
          "que precisa na mesma conversa. Não chame para coisa que você já "
          "consegue fazer com o que está na mesa (abrir app, mexer em arquivo, "
          "ver a tela, pesquisar, música, memória, modos)."
    ),
    propriedades={
        "dominio": {
            "type": "string",
            "enum": sorted(GRUPOS_SOB_DEMANDA),
            "description": "Qual conjunto de ferramentas trazer.",
        },
    },
    obrigatorios=["dominio"],
    executar=_abrir_ferramentas,
))


def esquemas_padrao() -> List[dict]:
    """
    O que vai na mesa numa conversa comum: o núcleo e a busca de ferramentas.

    Com EMILY_CATALOGO_COMPLETO=1 devolve o catálogo inteiro, que é o
    comportamento antigo — serve pra medir a diferença.
    """
    return esquemas_com_dominios()


def esquemas_com_dominios(dominios: Optional[List[str]] = None, abertas=(),
                          excluir=()) -> List[dict]:
    """
    A mesa da conversa: núcleo fixo + ferramentas já trazidas + busca.

    Antes era o grupo 'geral' inteiro (104 ferramentas, ~71 mil caracteres por
    chamada) mais domínios inteiros. Agora é o núcleo de mesa_ferramentas, o
    que a busca ou um domínio aberto trouxe (`abertas`, `dominios`), e o
    schema de buscar_ferramentas. Ver mesa_ferramentas.py.
    """
    import mesa_ferramentas as mf
    excluir = set(excluir) | mf.ESCALONADORES
    if CATALOGO_COMPLETO:
        _carregar_cloud_se_preciso(grupos=["nuvem"])
        return [e for e in esquemas() if e["function"]["name"] not in excluir]
    nomes = list(mf.NUCLEO_GERAL) + [str(n) for n in (abertas or ())]
    validos = [d for d in (dominios or []) if d in GRUPOS_SOB_DEMANDA]
    for d in validos:
        nomes += nomes_do_grupo(d)
    nomes = [n for n in dict.fromkeys(nomes) if n not in excluir]
    na_mesa = set(nomes)
    ocultas = [n for n in nomes_do_grupo(GRUPO_PADRAO) if n not in na_mesa and n not in excluir]
    return esquemas_por_nome(nomes) + [
        mf.esquema_busca([d for d in GRUPOS_SOB_DEMANDA if d not in mf.GRUPOS_FORA_DA_BUSCA],
                         ocultas=ocultas)]


# ═════════════════════════════════════════════════════════════════
# QUAIS FERRAMENTAS PODEM RODAR EM PARALELO
#
# Marcadas aqui, e não na declaração de cada uma, pra a lista ser LEGÍVEL de
# uma vez: quem for acrescentar uma tem que ver as outras e pensar se a dela é
# do mesmo tipo.
#
# O critério é estreito: só LÊ, e espera rede ou modelo. Nenhuma delas mexe em
# arquivo, janela, mouse ou teclado. As de tela usam `with mss.mss()` — instância
# nova por chamada, que é o jeito thread-safe de usar o mss (conferido no
# visao.py antes de marcar).
#
# Onde isso paga de verdade: "pesquisa o preço da 5090 e vê o que tem na minha
# tela" era 2s + 3s em série, agora é max(2s, 3s).
#
# O que NÃO está aqui e não deve estar: abrir_app, mover_arquivo, tocar_musica,
# executar_na_tela, qualquer coisa de modo, e as 106 de Discord/Minecraft — essas
# nunca foram auditadas pra concorrência e várias mexem em estado compartilhado.
# ═════════════════════════════════════════════════════════════════

PARALELIZAVEIS = (
    "pesquisar_internet",   # espera a Brave Search e o scraping
    "ver_tela",             # captura + chamada de visão
    "traduzir_tela",        # idem
    "ler_instrucoes_da_tela",
    "procurar_no_pc",       # varre disco, até 25s
    "lembrar_fatos",        # lê o memoria.json
    "hora_atual",           # instantânea, mas inofensiva e às vezes vem junto
)

for _nome in PARALELIZAVEIS:
    _f = CATALOGO.get(_nome)
    if _f is None:
        _log(f"PARALELIZAVEIS cita '{_nome}', que não existe no catálogo")
    else:
        _f.paralelizavel = True
        # A mesma lista serve pros dois: uma ferramenta entra em PARALELIZAVEIS
        # justamente porque só lê. Se algum dia entrar uma que muda coisa (não
        # deveria), esta linha é o lugar de separar as duas listas.
        _f.somente_leitura = True


def resumo() -> str:
    """Uma linha por ferramenta, pra inspeção rápida."""
    linhas = [f"{len(CATALOGO)} ferramentas registradas:"]
    for nome, f in CATALOGO.items():
        marca = " [destrutiva]" if f.destrutiva else ""
        args = ", ".join(f.propriedades) or "sem argumentos"
        ligada = "" if not f.executar.__name__.startswith("<lambda") else ""
        linhas.append(f"  {nome}({args}){marca}{ligada}")
    return "\n".join(linhas)


if __name__ == "__main__":
    print(resumo())
    print()
    print(f"handlers de modo registrados: {len(_handlers)} "
          f"(o main.py registra em tempo de execução)")
    print(f"destrutivas permitidas: {PERMITIR_DESTRUTIVAS}")
    print()
    print("--- amostra de esquema enviado ao modelo ---")
    print(json.dumps(esquemas()[0], indent=2, ensure_ascii=False))


# Xadrez integrado: a ferramenta abre uma partida existente sem apagar lances.
def _xadrez_abrir():
    import interface_web
    api = interface_web._api_ativa()
    if api is None:
        return ResultadoFerramenta("A interface desktop precisa estar aberta para jogar xadrez.", ok=False)
    resultado = api.xadrez_acao("abrir")
    if not resultado.get("ok"):
        return ResultadoFerramenta(resultado.get("erro", "Não consegui abrir o tabuleiro."), ok=False)
    return ResultadoFerramenta("Tabuleiro aberto dentro da Emily. A partida anterior, se existir, foi preservada. "
        "O jogador pode escolher a cor e começar uma nova partida pelos controles. "
        "A Emily escolhe os lances e também conversa no painel da partida, em chamadas independentes.", ok=True, mudou=True)

registrar(Ferramenta(
    nome="xadrez_abrir", grupo="geral", aviso="abrir_app",
    descricao="Abre o xadrez integrado da Emily para jogar com o usuário. Use quando ele convidar para jogar xadrez ou pedir o tabuleiro. Preserva a partida salva; não abre sites externos.",
    propriedades={}, executar=_xadrez_abrir,
))


def _pedir_permissoes_chat(itens=None, motivo: str = "", aprovar=None) -> str:
    """Um cartão só com tudo que a sessão vai precisar; vale até o fim do chat."""
    import permissoes
    if not permissoes.chat_atual():
        return ("Não sei em qual chat estou, então não dá pra liberar por chat. "
                "Peça cada ação na hora.")
    if not callable(aprovar):
        return ("Aqui não tenho o cartão de aprovação. Peça ao Vitor pelo chat do PC "
                "e não trate nada como liberado.")
    validos, recusados = [], []
    for item in itens or []:
        if not isinstance(item, dict):
            continue
        tipo = str(item.get("tipo") or "").strip()
        valor = item.get("valor")
        if tipo == "pasta":
            p = Path(os.path.expanduser(str(valor or ""))).resolve() if valor else None
            ok = bool(p and p.is_absolute() and p.is_dir()
                      and p not in (Path("/"), Path.home().resolve()))
            (validos if ok else recusados).append((tipo, str(p) if p else str(valor)))
        elif tipo == "comando":
            prefixo = permissoes.prefixo_para_chat(str(valor or ""))
            (validos if prefixo else recusados).append((tipo, " ".join(prefixo) if prefixo else str(valor)))
        elif tipo == "ferramenta" and str(valor or "") in CATALOGO:
            validos.append((tipo, str(valor)))
        else:
            recusados.append((tipo or "?", str(valor)))
    if not validos:
        return ("Nada aqui pode ser liberado por chat: " +
                "; ".join(f"{t} {v}" for t, v in recusados) +
                ". Apagar, formatar, virar administrador e a raiz ou a home inteira ficam de fora.")
    detalhe = "\n".join(f"{t}: {v}" for t, v in validos)
    resposta = aprovar({"tipo": "ferramenta", "titulo": "Liberar isto até o fim deste chat?",
                        "detalhe": detalhe[:2000], "motivo": str(motivo or "")[:300],
                        "sempre": "", "chat": "Liberar neste chat"}) or ""
    if resposta == "reavaliar":
        return ResultadoFerramenta(texto="A aprovação ficou sem efeito com a nova mensagem.",
                                   ok=False, mudou=False, erro="instrucao_nova")
    if resposta == "nao":
        return "O Vitor NEGOU. Nada foi liberado; siga perguntando cada ação."
    if resposta not in ("sim", "chat"):
        return "O Vitor não respondeu ao cartão. Nada foi liberado."
    liberados, falhas = [], []
    for tipo, valor in validos:
        ok, msg = permissoes.conceder_no_chat(tipo, valor)
        (liberados if ok else falhas).append(msg if ok else f"{valor} ({msg})")
    partes = [f"Liberado até o fim deste chat: {', '.join(liberados)}."] if liberados else []
    if falhas:
        partes.append("Não consegui liberar: " + "; ".join(falhas) + ".")
    if recusados:
        partes.append("Ficaram de fora (não valem nem por chat): " +
                      "; ".join(f"{t} {v}" for t, v in recusados) + ".")
    return " ".join(partes)


registrar(Ferramenta(
    nome="pedir_permissoes_chat", grupo="geral",
    descricao=(
        "Antes de uma tarefa longa ou autônoma, pede ao Vitor num cartão só tudo que vai "
        "precisar e que hoje pede aprovação: pastas fora das liberadas (ex.: a pasta de "
        "plugins de um jogo), comandos (ex.: 'pkill -f TheFarmerWasReplaced', 'dotnet build') "
        "e ferramentas (ex.: fechar_app). Se ele aprovar, vale até o fim DESTE chat. Não "
        "libera apagar, formatar, sudo/pkexec nem a home inteira. Liste só o necessário."),
    propriedades={
        "itens": {"type": "array", "description": "O que liberar.", "items": {
            "type": "object", "properties": {
                "tipo": {"type": "string", "enum": ["pasta", "comando", "ferramenta"]},
                "valor": {"type": "string", "description": "Caminho completo, comando exato ou nome da ferramenta."}},
            "required": ["tipo", "valor"]}},
        "motivo": {"type": "string", "description": "Pra que a sessão precisa disso, numa frase."},
    },
    obrigatorios=["itens"], executar=_pedir_permissoes_chat,
))


def _sessao_longa_iniciar(objetivo: str, criterio_pronto: str, limite_minutos=None,
                          limite_rodadas=None) -> str:
    import sessao_longa
    return sessao_longa.iniciar(objetivo, criterio_pronto, limite_minutos, limite_rodadas)


def _sessao_longa_registrar(feito: str, proximo: str = "", erro: str = "") -> str:
    import sessao_longa
    return sessao_longa.registrar(feito, proximo, erro)


def _sessao_longa_encerrar(motivo: str, relatorio: str, concluida: bool = True) -> str:
    import sessao_longa
    return sessao_longa.encerrar(motivo, relatorio, concluida)


def _sessao_longa_retomar(minutos_extra=None, rodadas_extra=None) -> str:
    import sessao_longa
    return sessao_longa.retomar(minutos_extra=minutos_extra, rodadas_extra=rodadas_extra)


registrar(Ferramenta(
    nome="sessao_longa_iniciar", grupo="geral",
    descricao=(
        "Abre uma sessão de trabalho autônoma neste chat: depois de cada resposta a Emily "
        "é acordada sozinha para a próxima rodada, até concluir ou bater o limite. Use "
        "quando o Vitor pedir para trabalhar sozinha/por horas/enquanto ele dorme. Antes, "
        "peça com pedir_permissoes_chat o que vai precisar (pastas, fechar/abrir app...)."),
    propriedades={
        "objetivo": {"type": "string", "description": "A tarefa completa."},
        "criterio_pronto": {"type": "string", "description": "Como verificar que ficou pronto (teste, log, o que ver na tela)."},
        "limite_minutos": {"type": "integer", "description": "Padrão 120, máximo 720."},
        "limite_rodadas": {"type": "integer", "description": "Padrão 30, máximo 200."},
    },
    obrigatorios=["objetivo", "criterio_pronto"], executar=_sessao_longa_iniciar,
))

registrar(Ferramenta(
    nome="sessao_longa_registrar", grupo="geral",
    descricao=("Fecha a rodada atual de uma sessão longa: anota o que fez, o próximo passo "
               "e o erro atual (se houver). Uma vez por rodada; depois dela a resposta "
               "termina e a próxima rodada começa sozinha. Sem anotar, a sessão para; o "
               "mesmo erro 3 vezes também para. Se o critério de pronto já foi verificado, "
               "use sessao_longa_encerrar em vez disto."),
    propriedades={
        "feito": {"type": "string"}, "proximo": {"type": "string"},
        "erro": {"type": "string", "description": "Vazio se não houve erro."},
    },
    obrigatorios=["feito"], executar=_sessao_longa_registrar,
))

registrar(Ferramenta(
    nome="sessao_longa_encerrar", grupo="geral",
    descricao=("Encerra a sessão longa: critério de pronto VERIFICADO (concluida=true) ou "
               "travou num ponto que só o Vitor resolve (concluida=false). Relatório: o que "
               "mudou, como verificou, o que falhou, o que ele precisa decidir."),
    propriedades={
        "motivo": {"type": "string"}, "relatorio": {"type": "string"},
        "concluida": {"type": "boolean"},
    },
    obrigatorios=["motivo", "relatorio"], executar=_sessao_longa_encerrar,
))

registrar(Ferramenta(
    nome="sessao_longa_retomar", grupo="geral",
    descricao=("Retoma a sessão longa pausada deste chat (por limite, erro repetido ou "
               "parar) quando o Vitor mandar continuar, mantendo o diário."),
    propriedades={"minutos_extra": {"type": "integer"}, "rodadas_extra": {"type": "integer"}},
    executar=_sessao_longa_retomar,
))
