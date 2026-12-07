"""
mesa_ferramentas.py — quais ferramentas vão para o modelo em cada chamada.

Por que esse arquivo existe
───────────────────────────
Medido em 15/10/2026: o catálogo padrão mandava 104 ferramentas e ~71 mil
caracteres de schema em TODA chamada (com o comentário de progresso, ~94 mil).
O resto entrava por domínio inteiro: pedir uma coisa de Discord trazia 57
ferramentas (+46 mil caracteres) de uma vez.

O Codex CLI resolve isso com ferramentas adiadas (tools/src/tool_discovery.rs,
core/src/tools/handlers/tool_search.rs): um núcleo pequeno fica sempre na mesa,
o resto fica num índice BM25, e a ferramenta `tool_search` traz só as que
casam com o pedido (8 por padrão) para a chamada seguinte.

Aqui é igual, com dois cuidados da Emily:

  - A busca só enxerga o que o caminho PERMITE. O Discord de terceiros não pode
    achar terminal nem arquivo do PC buscando; a barreira continua sendo o
    conjunto `permitidas`, decidido por quem monta a mesa, nunca pelo modelo.
  - Chamar direto uma ferramenta permitida que ainda não estava na mesa
    funciona (ela é carregada na hora). Os prompts citam ferramentas pelo nome
    — criar_pasta, descobrir_comando, *_navegador — e exigir uma busca antes
    seria pagar uma volta inteira pra nada.

`abrir_ferramentas(dominio)` continua aceito pelo mesmo motivo: histórico,
testes e o agente visual ainda chamam por ele.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import Dict, Iterable, List, Optional, Sequence

NOME_BUSCA = "buscar_ferramentas"
NOME_ABRIR = "abrir_ferramentas"
ESCALONADORES = frozenset({NOME_BUSCA, NOME_ABRIR})

LIMITE_BUSCA = 8          # igual ao TOOL_SEARCH_DEFAULT_LIMIT do Codex
LIMITE_BUSCA_MAX = 16

# Palavras que não ajudam a achar ferramenta nenhuma.
_VAZIAS = frozenset("""
a o as os um uma uns umas de do da dos das em no na nos nas por pra pro para com
sem e ou que se ao aos à às é ser use usa usar quando como mais muito já não
the of to and or in on for with
""".split())


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or "").lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _termos(texto: str) -> List[str]:
    """Palavras úteis, sem acento, com um radical grosseiro de plural/gênero."""
    saida = []
    for palavra in re.findall(r"[a-z0-9]+", _normalizar(texto)):
        if len(palavra) < 2 or palavra in _VAZIAS:
            continue
        saida.append(palavra)
        # 'canais'→'canal', 'cargos'→'cargo', 'mensagens'→'mensagem': casa a
        # forma do pedido com a da descrição sem dicionário.
        for fim, troca in (("ais", "al"), ("ns", "m"), ("oes", "ao"), ("s", "")):
            if len(palavra) > 4 and palavra.endswith(fim):
                saida.append(palavra[: -len(fim)] + troca)
                break
    return saida


class IndiceBM25:
    """BM25 simples (k1=1.5, b=0.75). Sem dependência: o índice tem ~200 itens."""

    def __init__(self, documentos: Dict[str, str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = {chave: Counter(_termos(texto)) for chave, texto in documentos.items()}
        self.tam = {chave: sum(c.values()) for chave, c in self.docs.items()}
        self.media = (sum(self.tam.values()) / len(self.tam)) if self.tam else 1.0
        df: Counter = Counter()
        for c in self.docs.values():
            df.update(c.keys())
        n = max(1, len(self.docs))
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def buscar(self, consulta: str, limite: int = LIMITE_BUSCA,
               dentro: Optional[Iterable[str]] = None) -> List[str]:
        termos = set(_termos(consulta))
        if not termos:
            return []
        candidatos = self.docs if dentro is None else {
            k: self.docs[k] for k in dentro if k in self.docs}
        pontos = []
        for chave, contagem in candidatos.items():
            nota = 0.0
            norm = self.k1 * (1 - self.b + self.b * self.tam[chave] / (self.media or 1))
            for t in termos:
                f = contagem.get(t)
                if f:
                    nota += self.idf[t] * f * (self.k1 + 1) / (f + norm)
            if nota > 0:
                pontos.append((nota, chave))
        pontos.sort(key=lambda x: (-x[0], x[1]))
        return [chave for _, chave in pontos[:max(1, limite)]]


# ═════════════════════════════════════════════════════════════════
# NÚCLEO — o que fica sempre na mesa
#
# Critério: o que é pedido toda semana (medido no diagnóstico de execução e
# nos prompts), o que precisa responder em menos de um segundo (casa, player),
# e o que os prompts de sistema mandam usar pelo nome. O resto do grupo 'geral'
# continua a uma busca de distância, e chamado pelo nome entra direto.
# ═════════════════════════════════════════════════════════════════

NUCLEO_GERAL = (
    # terminal e sistema
    "executar_terminal", "processo_ler", "cancelar_terminal", "descobrir_comando", "hora_atual",
    # web (baixar mídia da aba é pedido comum; fora da mesa o modelo ia pela
    # lista de abas em ~metade das vezes — medido em tools/avaliar_ferramentas.py)
    "pesquisar_internet", "abrir_site", "listar_midias_da_aba",
    # apps e arquivos
    "abrir_app", "fechar_app", "abrir_pasta", "abrir_arquivo", "criar_pasta",
    "criar_arquivo_txt", "mover_arquivo", "procurar_no_pc", "ler_arquivo", "editar_arquivo",
    # programação (patch atômico, plano, revisão e ponto de restauração)
    "aplicar_patch", "atualizar_plano", "revisar_mudancas", "restaurar_ponto",
    # tela
    "ver_tela", "executar_na_tela", "estado_agente_visual", "parar_agente_visual",
    "ver_imagem_arquivo",
    # música
    "tocar_musica", "player_tocar", "player_pausar_ou_tocar", "controle_musica",
    # casa
    "controlar_luz", "controlar_tomada", "casa_estado", "agendar_casa",
    # memória, conversa e controle
    "guardar_fato", "lembrar_fatos", "perguntar_usuario_tarefa", "definir_modo",
    "desfazer_ultima_acao", "contexto_recuperar",
    # sessão longa autônoma e permissões por chat
    "pedir_permissoes_chat", "sessao_longa_iniciar", "sessao_longa_registrar",
    "sessao_longa_encerrar", "sessao_longa_retomar",
    # o prompt manda abrir o tabuleiro por esta, pelo nome
    "xadrez_abrir",
)

ENTRADA_PROGRAMACAO = (
    "inspecionar_projeto", "programacao_iniciar", "programacao_ambiente",
    "programacao_ler", "programacao_buscar", "programacao_executar", "programacao_status",
)

ENTRADA_EMILY_CODE = (
    "code_projeto", "code_listar_arquivos", "code_ler_arquivo", "code_buscar",
    "code_editar_transacao", "code_executar_comando_fundo", "code_ver_saida_processo",
    "code_git_diff", "code_perguntar",
)

NUCLEO_PROGRAMACAO = (
    "inspecionar_projeto", "buscar_no_projeto", "ler_arquivos", "ler_arquivo", "editar_arquivo",
    "aplicar_patch", "executar_terminal", "processo_ler", "atualizar_plano", "revisar_mudancas",
    "perguntar_usuario_tarefa", "contexto_recuperar", "navegador_interno_abrir",
    "navegador_interno_ler", "navegador_interno_interagir", "navegador_interno_ver",
)

# Administração de Discord mais pedida. O resto (banir, emoji, permissões,
# hierarquia, convites...) está no resumo de capacidades do prompt e entra
# por busca.
NUCLEO_DISCORD = (
    "enviar_mensagem_discord", "listar_canais_discord", "listar_membros_discord",
    "info_servidor_discord", "criar_canais_discord", "editar_canal_discord",
    "deletar_canais_discord", "criar_cargos_discord", "atribuir_cargo_discord",
    "remover_cargo_discord", "apagar_mensagem_discord", "limpar_mensagens_discord",
    "castigar_membro_discord", "mover_membro_call_discord",
    "marcar_lembrete_discord", "o_que_sei_do_membro_discord",
    "lembrar_de_membro_discord", "regras_do_servidor", "ficar_quieta_na_call",
    "voltar_a_falar_na_call", "meu_estado_discord", "desfazer_acao_discord",
)

# Grupos que nunca entram por busca. O Emily Code foi substituído pela
# programação no chat comum e não deve mais ser oferecido por inferência; quem
# ainda o usa abre o domínio explicitamente.
GRUPOS_FORA_DA_BUSCA = frozenset({"code"})


def iniciou_trabalho_local(execucoes):
    """Reconhece operações observadas, inclusive quando o pedido veio por referência."""
    terminais = 0
    for execucao in execucoes:
        if execucao.repetida or not execucao.resultado.ok:
            continue
        if execucao.nome == "inspecionar_projeto" or execucao.nome.startswith(
                ("programacao_", "pc_programacao_")):
            return True
        if execucao.nome == "executar_terminal":
            terminais += 1
    return terminais >= 2


def esquemas_para_trabalho_local(catalogo, descobertas, usadas):
    """Mantém operações locais e descoberta quando a tarefa já está no terminal."""
    nomes = set(NUCLEO_PROGRAMACAO) | {
        NOME_BUSCA, "contexto_ler_mensagem", "descobrir_comando",
        "cancelar_terminal", "pedir_permissoes_chat", "restaurar_ponto",
    }
    nomes.update(descobertas)
    nomes.update(usadas)
    from ferramentas import FERRAMENTAS_NAVEGADOR_PESSOAL
    nomes.difference_update(FERRAMENTAS_NAVEGADOR_PESSOAL)
    if not any(esquema.get("function", {}).get("name") == NOME_BUSCA for esquema in catalogo):
        return catalogo
    filtrados = []
    for esquema in catalogo:
        fn = esquema.get("function", {})
        nome = fn.get("name")
        if nome == NOME_BUSCA:
            dominios = fn.get("parameters", {}).get("properties", {}).get("dominio", {}).get("enum", ())
            filtrados.append(esquema_busca(dominios))
        elif nome in nomes:
            filtrados.append(esquema)
    return filtrados


def nomes_do_grupo(grupo: str) -> List[str]:
    import ferramentas
    return ferramentas.nomes_do_grupo(grupo)


def _indice_global() -> IndiceBM25:
    """Índice de todo o catálogo; reconstruído só quando o catálogo muda."""
    import ferramentas
    assinatura = (len(ferramentas.CATALOGO), id(ferramentas.CATALOGO))
    cache = getattr(_indice_global, "_cache", None)
    if cache and cache[0] == assinatura:
        return cache[1]
    docs = {}
    for nome, f in ferramentas.CATALOGO.items():
        props = " ".join(f"{k} {v.get('description', '')}" for k, v in (f.propriedades or {}).items()
                         if isinstance(v, dict))
        # O nome pesa em dobro: 'listar_cargos_discord' é a melhor descrição
        # de si mesma.
        nome_legivel = nome.replace("_", " ")
        docs[nome] = f"{nome_legivel} {nome_legivel} {f.grupo} {f.descricao} {props}"
    indice = IndiceBM25(docs)
    _indice_global._cache = (assinatura, indice)
    return indice


def esquema_busca(dominios: Sequence[str] = (), ocultas: Sequence[str] = ()) -> dict:
    """
    O schema de buscar_ferramentas. Vai em toda chamada, então é curto.

    `ocultas` são os NOMES das ferramentas do dia a dia que não estão na mesa.
    Medido em 16/10 (tools/avaliar_ferramentas.py): sem saber que existem, o
    modelo improvisava com o terminal ou o ver_tela em vez de buscar
    (extrair zip, organizar downloads, ler artigo do navegador). Só o nome custa
    ~1,4 mil caracteres, contra ~45 mil dos schemas inteiros, e permite chamar
    direto (a mesa carrega a ferramenta permitida chamada pelo nome).
    """
    dominios = sorted(set(dominios))
    texto_dominio = (" Ou restrinja a busca pelo tipo de ferramenta com 'dominio': "
                     + ", ".join(dominios) + ".") if dominios else ""
    if ocultas:
        texto_dominio += (" Também existem, e podem ser chamadas direto pelo nome: "
                          + ", ".join(sorted(set(ocultas))) + ".")
    props = {
        "consulta": {"type": "string",
                     "description": "O que você precisa fazer, em poucas palavras."},
        "limite": {"type": "integer",
                   "description": f"Quantas ferramentas carregar (padrão {LIMITE_BUSCA})."},
    }
    if dominios:
        props["dominio"] = {"type": "string", "enum": dominios}
    return {"type": "function", "function": {
        "name": NOME_BUSCA,
        "description": (
            "Nem todas as suas ferramentas estão carregadas agora. Quando faltar "
            "a ferramenta certa para o pedido, busque por ela aqui: as encontradas "
            "ficam disponíveis na próxima etapa. Não diga que não consegue sem "
            "antes buscar." + texto_dominio),
        "parameters": {"type": "object", "properties": props, "required": []},
    }}


class Mesa:
    """
    O catálogo de um caminho de conversa: núcleo fixo + o que foi aberto.

    base       — nomes sempre na mesa, na ordem em que vão ao modelo
    permitidas — nomes que podem entrar por busca ou chamada direta
                 (a base já conta como permitida)
    extras     — schemas que não estão no CATALOGO (ex.: delegar_tarefa)
    abertas    — nomes já trazidos (pode vir de um turno anterior)
    """

    def __init__(self, base: Sequence[str], permitidas: Iterable[str] = (),
                 extras: Sequence[dict] = (), abertas: Iterable[str] = (),
                 dominios: Optional[Dict[str, Sequence[str]]] = None,
                 rotulo: str = "MESA", fonte=None):
        import ferramentas
        self.rotulo = rotulo
        # fonte(abertas) -> schemas: quem monta a lista que vai ao modelo. A
        # mesa geral usa ferramentas.esquemas_com_dominios, o ponto único que
        # o resto do projeto (e os testes) já conhece.
        self._fonte = fonte
        self._ultimos: set = set()
        self._restritas: set = set()
        self.base = [n for n in dict.fromkeys(base) if ferramentas.existe(n)]
        self.permitidas = set(self.base) | {n for n in permitidas if n in ferramentas.CATALOGO}
        self.extras = list(extras)
        self.abertas: List[str] = []
        # Permitidas que só entram por domínio explícito, nunca por busca.
        self.ocultas: set = set()
        # dominio -> nomes permitidos daquele grupo (para abrir_ferramentas)
        self.dominios = {d: [n for n in nomes if n in self.permitidas]
                         for d, nomes in (dominios or {}).items()}
        self.dominios = {d: n for d, n in self.dominios.items() if n}
        self.abrir(abertas)

    # ── estado ────────────────────────────────────────────────────

    @property
    def buscaveis(self) -> List[str]:
        return [n for n in self.permitidas
                if n not in self.base and n not in self.abertas and n not in self.ocultas]

    def tem(self, nome: str) -> bool:
        return nome in self.base or nome in self.abertas or any(
            e.get("function", {}).get("name") == nome for e in self.extras)

    def permite(self, nome: str) -> bool:
        return nome in self.permitidas or nome in self._ultimos

    def abrir(self, nomes: Iterable[str]) -> List[str]:
        novos = []
        for n in nomes:
            if n in self.permitidas and n not in self.base and n not in self.abertas:
                self.abertas.append(n)
                novos.append(n)
        return novos

    def restringir_navegador_pessoal(self):
        from ferramentas import FERRAMENTAS_NAVEGADOR_PESSOAL
        bloqueadas = FERRAMENTAS_NAVEGADOR_PESSOAL
        self._restritas.update(bloqueadas)
        self.permitidas.difference_update(bloqueadas)
        self._ultimos.difference_update(bloqueadas)
        self.base[:] = [n for n in self.base if n not in bloqueadas]
        self.abertas[:] = [n for n in self.abertas if n not in bloqueadas]
        self.dominios = {d: [n for n in nomes if n not in bloqueadas] for d, nomes in self.dominios.items()}
        self.abrir(NUCLEO_PROGRAMACAO)

    def esquemas(self) -> List[dict]:
        import ferramentas
        if self._fonte is not None:
            saida = list(self._fonte(list(self.abertas))) + list(self.extras)
        else:
            nomes = list(dict.fromkeys(self.base + self.abertas))
            saida = ferramentas.esquemas_por_nome(nomes) + list(self.extras)
            if self.buscaveis:
                saida.append(esquema_busca(
                    [d for d in self.dominios if d not in GRUPOS_FORA_DA_BUSCA]))
        if self._restritas:
            saida = [e for e in saida if e.get("function", {}).get("name") not in self._restritas]
        self._ultimos = {e.get("function", {}).get("name") for e in saida}
        return saida

    # ── a ferramenta de busca ─────────────────────────────────────

    def tratar(self, nome: str, argumentos: Optional[dict]) -> str:
        """Executa buscar_ferramentas / abrir_ferramentas e devolve o texto pro modelo."""
        import ferramentas
        args = argumentos if isinstance(argumentos, dict) else {}
        dominio = str(args.get("dominio") or "").strip().lower()
        if nome == NOME_ABRIR and not dominio:
            dominio = str(args.get("consulta") or "").strip().lower()

        consulta = str(args.get("consulta") or "").strip()
        try:
            limite = int(args.get("limite") or LIMITE_BUSCA)
        except (TypeError, ValueError):
            limite = LIMITE_BUSCA
        limite = max(1, min(LIMITE_BUSCA_MAX, limite))
        if dominio:
            if dominio not in self.dominios:
                existentes = ", ".join(sorted(self.dominios)) or "nenhum"
                return (f"O conjunto '{dominio}' não está disponível neste canal. "
                        f"Disponíveis: {existentes}. Busque pelo que precisa com 'consulta'.")
            nomes = self.dominios[dominio]
            if nome == NOME_ABRIR or (not consulta and not args.get("limite")):
                novos = self.abrir(nomes)
                print(f"[{self.rotulo}] domínio '{dominio}' aberto ({len(novos)} ferramentas)")
                return (f"Pronto: as ferramentas de '{dominio}' estão disponíveis agora. "
                        "Chame a que resolve o pedido.")
            if not consulta:
                novos = self.abrir([n for n in nomes if not self.tem(n)][:limite])
                carregadas = ", ".join(novos) or "nenhuma nova"
                return (f"Ferramentas carregadas de '{dominio}': {carregadas}. "
                        "Para carregar só a ferramenta certa, busque com 'consulta' ou chame "
                        "diretamente pelo nome. Disponíveis no domínio: " + ", ".join(nomes))

        if not consulta:
            return "Diga em 'consulta' o que você precisa fazer."
        escopo = set(self.dominios[dominio]) if dominio else self.permitidas - self.ocultas
        achadas = _indice_global().buscar(consulta, limite, dentro=escopo)
        if not achadas:
            return (f"Nenhuma ferramenta casou com '{consulta}'. Tente outras palavras, "
                    "ou resolva com o terminal/as ferramentas que já estão disponíveis.")
        self.abrir(achadas)
        print(f"[{self.rotulo}] busca {consulta!r} -> {', '.join(achadas)}")
        linhas = []
        for n in achadas:
            f = ferramentas.CATALOGO[n]
            resumo = " ".join(f.descricao.split())
            linhas.append(f"- {n}: {resumo[:160]}{'…' if len(resumo) > 160 else ''}")
        return ("Estas ferramentas estão disponíveis a partir de agora; chame a que "
                "resolve o pedido:\n" + "\n".join(linhas))


# ═════════════════════════════════════════════════════════════════
# MESAS PRONTAS
# ═════════════════════════════════════════════════════════════════

def _dominios_buscaveis() -> Dict[str, List[str]]:
    """Cada domínio + as ferramentas do 'geral' com o mesmo prefixo/sufixo
    (github_listar_repos mora no geral, mas é do domínio github)."""
    import ferramentas
    geral = nomes_do_grupo("geral")
    saida = {}
    for d in ferramentas.GRUPOS_SOB_DEMANDA:
        extras = [n for n in geral if n.startswith(d + "_") or n.endswith("_" + d)]
        saida[d] = list(dict.fromkeys(nomes_do_grupo(d) + extras))
    return saida


def mesa_geral(abertas: Iterable[str] = (), extras_base: Sequence[str] = (),
               extras: Sequence[dict] = (), excluir: Iterable[str] = (),
               rotulo: str = "MESA", para_codigo: bool = False) -> Mesa:
    """
    A mesa da conversa do Vitor (PC, web, voz, direct do dono): núcleo do
    'geral' + busca no resto do 'geral' e nos domínios sob demanda.
    """
    import ferramentas
    from perfil_local import ferramentas_bloqueadas
    excluir = set(excluir) | ESCALONADORES | ferramentas_bloqueadas()
    if para_codigo:
        excluir.update(ferramentas.FERRAMENTAS_NAVEGADOR_PESSOAL)
    if ferramentas.CATALOGO_COMPLETO:
        # Saída de emergência antiga: tudo na mesa, sem busca.
        ferramentas._carregar_cloud_se_preciso(grupos=["nuvem"])
        tudo = [n for n in ferramentas.CATALOGO if n not in excluir]
        return Mesa(tudo, extras=extras, rotulo=rotulo)
    ferramentas._carregar_cloud_se_preciso(grupos=["nuvem"])
    dominios = {d: [n for n in nomes if n not in excluir]
                for d, nomes in _dominios_buscaveis().items()}
    permitidas = set(nomes_do_grupo("geral")) - excluir
    for nomes in dominios.values():
        permitidas.update(nomes)
    nucleo = NUCLEO_PROGRAMACAO if para_codigo else NUCLEO_GERAL
    # As ferramentas da sessão entram juntas só quando a tarefa já opera na cópia.
    base = [n for n in (*nucleo, *extras_base) if n not in excluir]

    def fonte(abertas):
        return ferramentas.esquemas_com_dominios(
            abertas=[*extras_base, *abertas], excluir=excluir - ESCALONADORES)

    mesa = Mesa(base, permitidas=permitidas, extras=extras, dominios=dominios,
                rotulo=rotulo, fonte=None if para_codigo else fonte)
    # O Emily Code continua abrível pelo domínio, mas não aparece em busca livre.
    for d in GRUPOS_FORA_DA_BUSCA:
        mesa.ocultas.update(mesa.dominios.get(d, ()))
    if not para_codigo:
        mesa.abrir(abertas)
    return mesa


def mesa_discord(eh_dono: bool, falada_na_call: bool) -> Mesa:
    """
    A mesa do Discord. A barreira de acesso é a mesma de antes:
      - servidor: só o grupo 'discord'
      - call pública: + pesquisar_internet e hora_atual (somente leitura)
      - dono na call: + o grupo 'geral' inteiro
    """
    import ferramentas
    discord = nomes_do_grupo("discord")
    base = list(NUCLEO_DISCORD)
    permitidas = set(discord)
    if eh_dono and not falada_na_call:
        # Dono no chat do servidor: a mesma mesa da conversa dele (núcleo +
        # busca nos domínios: casa, programação, GitHub, memória...) com o
        # Discord junto. eh_dono vem do ID confirmado, nunca do modelo.
        mesa = mesa_geral(extras_base=list(NUCLEO_DISCORD), rotulo="DISCORD")
        mesa.permitidas.update(discord)
        return mesa
    if falada_na_call and eh_dono:
        base += list(NUCLEO_GERAL)
        permitidas |= set(nomes_do_grupo("geral")) - ESCALONADORES
    elif falada_na_call:
        base += ["pesquisar_internet", "hora_atual"]
    if ferramentas.CATALOGO_COMPLETO:
        return Mesa(sorted(permitidas | set(base)), rotulo="DISCORD")
    return Mesa(base, permitidas=permitidas, rotulo="DISCORD")
