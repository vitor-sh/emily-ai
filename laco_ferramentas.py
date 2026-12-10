"""
laco_ferramentas.py — o motor que EXECUTA as ferramentas que o modelo pediu.

Por que esse arquivo existe
───────────────────────────
A Emily tinha CINCO laços de tool calling: conversa por voz (345 linhas),
administração do Discord (350), chat do jogo, e duas variantes de "obrigar
ferramenta". Cada um repetia a mesma mecânica — montar o turno do assistente com
os tool_calls, travar repetição idêntica, executar, devolver o resultado, decidir
se algo mudou.

Repetir não seria tão grave se as cópias fossem iguais. Elas DIVERGIRAM:

  - o laço de voz registrava o que foi executado pra lembrar no turno seguinte;
    o do Discord não registrava nada.
  - o laço do Discord decidia se a ação mudou algo no mundo (é o que alimenta a
    máquina de promessa); o de voz não decidia — qualquer ferramenta contava
    como ação.
  - o freio de repetição idêntica existia nos dois, com mensagens diferentes.

Ou seja: cada laço tinha metade dos consertos que o outro já tinha. Este módulo
é a mecânica, uma vez. A POLÍTICA de cada caminho (o que falar, quando obrigar
ferramenta, como emitir no TTS ou no chat, qual personalidade) fica no modelo.py,
onde ela pertence — porque ali as diferenças são de propósito.

O que ele NÃO faz
─────────────────
Não chama o modelo, não decide quantas voltas dar, não fala nada. Recebe as
chamadas que o modelo pediu, executa, e devolve o que aconteceu.
"""

from __future__ import annotations

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

import ferramentas
import saida_ferramentas


# ═════════════════════════════════════════════════════════════════
# ASSINATURA DE CHAMADA — o freio de repetição
# ═════════════════════════════════════════════════════════════════

def assinatura_argumentos(argumentos_json: str) -> str:
    """
    Forma canônica dos argumentos, pra comparar duas chamadas.

    Compara o VALOR, não o texto: '{"a":1,"b":2}' e '{"b":2, "a":1}' são a mesma
    chamada, e sem normalizar o freio deixaria passar a repetição.
    """
    try:
        dados = json.loads(argumentos_json or "{}")
    except (json.JSONDecodeError, TypeError):
        return (argumentos_json or "").strip()
    if isinstance(dados, dict):
        return json.dumps(dados, sort_keys=True, ensure_ascii=False)
    return json.dumps(dados, ensure_ascii=False)


# ═════════════════════════════════════════════════════════════════
# O QUE ACONTECEU COM UMA CHAMADA
# ═════════════════════════════════════════════════════════════════

@dataclass
class Execucao:
    """Uma chamada de ferramenta e o que saiu dela."""
    nome: str
    id_chamada: str
    argumentos: dict
    resultado: ferramentas.ResultadoFerramenta
    # A chamada foi barrada porque era idêntica a uma que já rodou neste turno.
    repetida: bool = False
    # A chamada tentou contornar o bloqueio de UMA rodada criado por uma
    # repetição anterior. Isso consome o bloqueio, sem renová-lo para sempre.
    bloqueio_temporario: bool = False
    # A chamada era buscar/abrir_ferramentas: mexeu no catálogo, não no mundo.
    escalonou: bool = False

    @property
    def agiu(self) -> bool:
        """Mudou algo no mundo? Escalonar e repetir não contam."""
        if self.repetida or self.escalonou:
            return False
        return self.resultado.ok and self.resultado.mudou

    def mensagem(self, integral=False) -> dict:
        """
        O turno 'tool' que volta pro modelo.

        Com teto: esse texto fica no contexto em TODAS as voltas seguintes, então
        uma página lida inteira pagava dezenas de milhares de tokens por volta.
        O corte mantém começo e fim (saida_ferramentas.limitar_resultado).
        """
        texto = str(self.resultado.texto or "")
        return {"role": "tool", "tool_call_id": self.id_chamada,
                "content": texto if integral else saida_ferramentas.limitar_resultado(texto)}


# ═════════════════════════════════════════════════════════════════
# PARALELISMO — deliberadamente conservador
#
# Ferramenta deste projeto quase sempre MEXE no computador do Vitor: abre app,
# move arquivo, clica, manda mensagem. Rodar duas dessas ao mesmo tempo é pedir
# pra duas threads disputarem o mouse, e a ordem em que ele pediu ("maximiza e
# depois clica") deixa de ser respeitada.
#
# Então o default é SEQUENCIAL, e paralelo é opt-in por ferramenta
# (Ferramenta.paralelizavel). Só entra aí ferramenta que:
#   1. só LÊ (não muda estado nenhum), e
#   2. gasta tempo esperando rede ou modelo — senão não há o que ganhar.
#
# Onde isso paga: "pesquisa quanto custa uma 5090 e olha o que tem na minha
# tela" hoje é 2s + 3s em série. Em paralelo é max(2s, 3s).
#
# A ordem do histórico é preservada de qualquer forma: o resultado volta na
# posição original, mesmo tendo sido executado fora de ordem.
# ═════════════════════════════════════════════════════════════════

# Quantas ferramentas paralelizáveis rodam de uma vez. Baixo de propósito: o
# limitador de taxa do llm.py é por rota, e disparar seis chamadas de visão
# juntas só faz cinco delas esperarem ficha com a thread parada.
MAX_PARALELAS = 3

# Ferramentas que mexem na mesa, não no mundo.
_ESCALONADORES = frozenset({"abrir_ferramentas", "buscar_ferramentas"})


def _pode_paralelizar(nome: str) -> bool:
    f = ferramentas.CATALOGO.get(nome)
    return bool(f and getattr(f, "paralelizavel", False))


# ═════════════════════════════════════════════════════════════════
# O MOTOR
# ═════════════════════════════════════════════════════════════════

class Motor:
    """
    Executa as ferramentas de um turno e guarda o que aconteceu.

    Um Motor por turno de conversa. Ele é dono de três coisas que antes viviam
    soltas em variáveis locais de cada laço:

      - o catálogo ativo (que muda quando um domínio é aberto)
      - as chamadas já executadas (o freio de repetição)
      - o veredito acumulado: usou ferramenta? mudou algo no mundo?
    """

    def __init__(
        self,
        catalogo: List[dict],
        rotulo: str = "MOTOR",
        abrir_dominio: Optional[Callable[[dict], str]] = None,
        recalcular_catalogo: Optional[Callable[[], List[dict]]] = None,
        registrar_acao: Optional[Callable[[str, dict, str], None]] = None,
        contexto_execucao: Optional[dict] = None,
        mesa=None,
    ):
        """
        catalogo            — o que está na mesa agora
        abrir_dominio       — trata abrir_ferramentas; None desliga o
                              escalonamento (é o caso do Discord e do jogo, que
                              já recebem o catálogo certo de fora)
        recalcular_catalogo — chamado depois de abrir um domínio, pra o motor
                              saber a nova mesa
        registrar_acao      — grava a ação pro turno seguinte lembrar
        mesa                — mesa_ferramentas.Mesa: núcleo + busca. Com ela,
                              buscar_ferramentas/abrir_ferramentas mexem na
                              mesa, e uma ferramenta PERMITIDA chamada pelo
                              nome entra na hora em vez de voltar erro.
        """
        self.mesa = mesa
        self.catalogo = list(mesa.esquemas() if mesa is not None and not catalogo else catalogo)
        self.rotulo = rotulo
        self._abrir_dominio = abrir_dominio
        self._recalcular = recalcular_catalogo
        self._registrar_acao = registrar_acao
        self._contexto_execucao = dict(contexto_execucao or {})

        self.ja_executadas: Set[Tuple[str, str]] = set()
        # Nomes temporariamente fora da próxima rodada após repetição sem
        # progresso. O laço do modelo filtra o catálogo e executar() também
        # barra a invocação direta, que antes contornava esse filtro pela Mesa.
        self.bloqueios_temporarios: Set[str] = set()
        self.execucoes: List[Execucao] = []
        self._buscas_web = 0
        self._limite_buscas_web = 3
        self._trava_buscas_web = threading.Lock()
        self._revisao_navegador = 0
        self._revisao_mutacoes = 0
        self._assinaturas_por_id: dict[str, Tuple[str, str]] = {}
        self._resultados_anteriores: dict[Tuple[str, str], str] = {}
        self.ciclo_ferramentas: dict[str, dict] = {}
        self._efeitos_anteriores: dict[str, str] = {}
        self._efeitos_turno: dict[str, str] = {}
        self._trava_ciclo = threading.Lock()

    # ── Veredito do turno ─────────────────────────────────────────

    @property
    def usou_ferramenta(self) -> bool:
        """Rodou alguma ferramenta de verdade? Escalonar não conta."""
        return any(not e.escalonou and not e.repetida for e in self.execucoes)

    @property
    def agiu(self) -> bool:
        """
        Mudou algo no mundo?

        É este booleano que a máquina de promessa lê. Quando ele mente pra
        'sim', o pedido do Vitor é marcado como cumprido e a cobrança do turno
        seguinte não acontece — o pedido morre calado. Por isso ele sai de
        ResultadoFerramenta.ok/mudou, que é fato, e não de reconhecer o
        português do resultado.
        """
        return any(e.agiu for e in self.execucoes)

    @property
    def ultimo_resultado(self) -> str:
        """Texto da última ferramenta que rodou de verdade."""
        for e in reversed(self.execucoes):
            if not e.escalonou:
                return e.resultado.texto or ""
        return ""

    @property
    def falhas(self) -> List[Execucao]:
        return [e for e in self.execucoes
                if not e.escalonou and not e.repetida and not e.resultado.ok]

    # ── Montagem do turno ─────────────────────────────────────────

    @staticmethod
    def mensagem_do_assistente(chamadas: Sequence, preambulo: str = "") -> dict:
        """
        O turno do assistente que PEDIU as ferramentas.

        O preâmbulo vai no content de propósito: se o turno do assistente for
        com content vazio, o modelo perde a própria frase e na volta seguinte
        repete o que já disse.
        """
        import base64

        tool_calls = []
        for c in chamadas:
            assinatura = getattr(c, "thought_signature", None)
            tool_calls.append({
                "id": c.id,
                "type": "function",
                "function": {"name": c.nome, "arguments": c.argumentos},
                "thought_signature": (base64.b64encode(assinatura).decode()
                                      if assinatura else None),
            })
        return {"role": "assistant", "content": preambulo or "",
                "tool_calls": tool_calls}

    # ── Execução ──────────────────────────────────────────────────

    def _log(self, msg: str) -> None:
        print(f"[{self.rotulo}] {msg}")

    def _barrar_repetida(self, c) -> Optional[Execucao]:
        """
        Barra só a chamada IDÊNTICA (mesmo nome E mesmos argumentos).

        Nome igual com argumento diferente é sequência legítima e passa: "abre o
        site A e o site B" precisa de abrir_site duas vezes. A versão antiga
        chaveava só pelo nome e fazia metade do pedido.
        """
        if c.nome in {"programacao_status", "programacao_ler", "programacao_buscar", "programacao_diff", "programacao_arquivos", "programacao_listar", "programacao_comparar", "programacao_atualizar", "programacao_resolver", "programacao_previa", "programacao_aplicar", "programacao_publicar", "programacao_diario", "programacao_historico", "programacao_rascunho",
                      # Caixa de areia é isolada: reiniciar depois de parar, recapturar
                      # ou mandar a mesma mensagem de teste de novo é trabalho novo.
                      "programacao_caixa_de_areia"}:
            return None
        if c.nome == "processo_ler" and not (c.args().get("enviar") or c.args().get("parar")):
            # Repetir a leitura é o contrato dos processos em segundo plano.
            return None
        argumentos = assinatura_argumentos(c.argumentos)
        if c.nome in {"ler_arquivo", "ler_arquivos", "inspecionar_projeto", "buscar_no_projeto", "revisar_mudancas"}:
            argumentos = f"arquivos:{self._revisao_mutacoes}:{argumentos}"
        if c.nome in {"contexto_recuperar", "contexto_ler_mensagem"}:
            import contexto_chat
            try:
                argumentos = json.dumps(contexto_chat.argumentos_recuperacao(c.nome, c.args()),
                                        sort_keys=True, ensure_ascii=False)
            except (KeyError, TypeError, ValueError, OverflowError):
                pass  # O executor reporta argumentos inválidos pelo caminho usual.
        if c.nome in {"programacao_executar", "programacao_testar_mudanca"} or (c.nome == "programacao_android" and c.args().get("operacao") == "compilar"):
            # Mesmo teste após corrigir a cópia é trabalho novo, não duplicação.
            try:
                import programacao
                folder, data = programacao.load(c.args().get("sessao"))
                argumentos = programacao.revision(folder, data) + ':' + argumentos
            except (OSError, ValueError, TypeError, KeyError):
                pass
        elif c.nome == "executar_terminal":
            # Rerodar verificação depois de uma mutação confirmada é trabalho
            # novo. A exceção nunca vale para comandos mutáveis/destrutivos.
            try:
                import trabalho_codigo
                if trabalho_codigo.e_verificacao(str(c.args().get("comando") or "")):
                    argumentos = f"verificacao:{self._revisao_mutacoes}:{argumentos}"
            except (ImportError, AttributeError, TypeError):
                pass
        # A mesma leitura em uma página NOVA é uma ação diferente. Antes,
        # navegador_interno_ler({}) era barrado para o resto do turno após a
        # primeira visita, mesmo depois de abrir outro site.
        if c.nome in {"navegador_interno_ler", "navegador_interno_ver"}:
            argumentos = f"{self._revisao_navegador}:{argumentos}"
        elif (c.nome == "navegador_interno_interagir"
              and c.args().get("acao") in {"aguardar", "rolar"}):
            # Esperar ou rolar novamente depois que a página mudou é uma nova
            # observação/posição, não um duplo clique perigoso.
            argumentos = f"{self._revisao_navegador}:{argumentos}"
        assinatura = (c.nome, argumentos)
        if assinatura not in self.ja_executadas:
            self.ja_executadas.add(assinatura)
            self._assinaturas_por_id[str(c.id)] = assinatura
            return None

        self._log(f"'{c.nome}' com os mesmos argumentos já rodou neste turno, "
                  f"recusando repetição.")
        anterior = self._resultados_anteriores.get(assinatura, "")
        if c.nome in {"contexto_recuperar", "contexto_ler_mensagem"}:
            return Execucao(
                nome=c.nome, id_chamada=c.id, argumentos=c.args(), repetida=True,
                resultado=ferramentas.ResultadoFerramenta(
                    texto="Esta página já foi entregue. Use o resultado anterior ou avance pelo cursor.",
                    ok=False, mudou=False, erro="repetida"))
        detalhe = ("\nResultado anterior: " + anterior[:1600]) if anterior else ""
        return Execucao(
            nome=c.nome, id_chamada=c.id, argumentos=c.args(), repetida=True,
            resultado=ferramentas.ResultadoFerramenta(
                texto=(f"Essa chamada de '{c.nome}' com esses mesmos argumentos "
                       f"já foi feita neste estado do trabalho. Inspecione o resultado "
                       f"anterior e faça a correção/inspeção necessária antes de tentar "
                       f"de novo. Uma verificação só pode ser rerodada depois de nova "
                       f"mutação confirmada; não use outra ferramenta para contornar "
                       f"o bloqueio.{detalhe}"),
                ok=False, mudou=False, erro="repetida"),
        )

    def atualizar_bloqueios_temporarios(self, execucoes: Sequence[Execucao], *, trabalho_local=False) -> Set[str]:
        """Uma duplicada cria bloqueio; tentar contorná-lo o consome uma vez."""
        manter_disponiveis = {"executar_terminal", "ler_arquivo", "ler_arquivos",
                              "buscar_no_projeto", "inspecionar_projeto", "revisar_mudancas",
                              "contexto_recuperar", "contexto_ler_mensagem"} if trabalho_local else set()
        self.bloqueios_temporarios = {
            e.nome for e in execucoes if e.repetida and not e.bloqueio_temporario
            and e.nome not in manter_disponiveis
        }
        return set(self.bloqueios_temporarios)

    def _escalonar(self, c) -> Execucao:
        """buscar_ferramentas / abrir_ferramentas: muda a mesa, não o mundo."""
        argumentos = c.args()
        if self.mesa is not None:
            texto = self.mesa.tratar(c.nome, argumentos)
            self.catalogo = list(self.mesa.esquemas())
        else:
            texto = self._abrir_dominio(argumentos)
            if self._recalcular:
                self.catalogo = list(self._recalcular())
        return Execucao(nome=c.nome, id_chamada=c.id, argumentos=argumentos,
                        escalonou=True,
                        resultado=ferramentas.ResultadoFerramenta(
                            texto=texto, ok=True, mudou=False))

    def _na_mesa(self, nome: str) -> bool:
        return nome in {item.get("function", {}).get("name") for item in self.catalogo}

    @staticmethod
    def _assinatura_efeito(c) -> str:
        dados = c.args()
        return hashlib.sha256(json.dumps([c.nome, dados], sort_keys=True,
                                         ensure_ascii=False).encode()).hexdigest()

    def restaurar_efeitos(self, anteriores) -> None:
        if isinstance(anteriores, dict):
            self._efeitos_anteriores = {
                chave: resumo[:300] for chave, resumo in list(anteriores.items())[-60:]
                if isinstance(chave, str) and len(chave) == 64 and isinstance(resumo, str)
            }

    def efeitos_do_checkpoint(self) -> dict:
        dados = {**self._efeitos_anteriores, **self._efeitos_turno}
        return dict(list(dados.items())[-60:])

    def _efeito_na_retomada(self, c) -> Optional[Execucao]:
        if not self._efeitos_anteriores:
            return None
        anterior = self._efeitos_anteriores.get(self._assinatura_efeito(c))
        if anterior is None:
            return None
        return Execucao(
            c.nome, c.id, c.args(), repetida=True, bloqueio_temporario=True,
            resultado=ferramentas.ResultadoFerramenta(
                texto=("Esta mesma ação já foi registrada antes da pausa. "
                       "Confira o efeito atual com uma consulta antes de decidir o próximo passo. "
                       f"Registro anterior: {anterior}"),
                ok=False, mudou=False, erro="efeito_ja_registrado"))

    def _registrar_ciclo(self, c, estagio: str, resultado=None) -> None:
        with self._trava_ciclo:
            item = self.ciclo_ferramentas.get(str(c.id), {
                "id": str(c.id), "ferramenta": c.nome,
                "argumentos": assinatura_argumentos(c.argumentos)[:400],
            })
            item["estagio"] = estagio
            if c.nome == "executar_terminal" and "inventario" not in item:
                from orcamento_agente import inventario_amplo
                item["inventario"] = inventario_amplo(str(c.args().get("comando") or ""))
            if resultado is not None:
                item["resultado"] = str(getattr(resultado, "texto", resultado))[:600]
                item["ok"] = bool(getattr(resultado, "ok", False))
                if (c.nome not in {"executar_terminal", "processo_ler", "atualizar_plano"}
                        and not c.nome.startswith(("navegador_", "programacao_previa"))
                        and (item["ok"] and getattr(resultado, "mudou", False)
                             or estagio == "incerta" and c.nome in ferramentas.CATALOGO
                             and not ferramentas.CATALOGO[c.nome].somente_leitura)):
                    assinatura = self._assinatura_efeito(c)
                    relato = item["resultado"][:300]
                    if estagio == "incerta":
                        relato = "Resultado incerto. " + relato
                    item["assinatura_efeito"] = assinatura
                    item["resumo_efeito"] = relato
                    self._efeitos_turno[assinatura] = relato
            self.ciclo_ferramentas[str(c.id)] = item
            callback = self._contexto_execucao.get("on_tool_lifecycle")
            if callable(callback):
                try:
                    callback(dict(item))
                except Exception as erro:
                    self._log(f"não consegui registrar o ciclo da ferramenta: {erro}")

    def _executar_uma(self, c) -> Execucao:
        argumentos = c.args()
        if c.nome in {"contexto_recuperar", "contexto_ler_mensagem"} and (
                str(argumentos.get("arquivo") or "") in self._contexto_execucao.get("trilhas_em_loop", ())):
            return Execucao(nome=c.nome, id_chamada=c.id, argumentos=argumentos,
                resultado=ferramentas.ResultadoFerramenta(
                    texto=("Esta trilha contém resultados já observados neste turno. Para obter um fato novo, "
                           "leia o arquivo original do projeto ou avance para a ação ou verificação atual."),
                    ok=False, mudou=False, erro="trilha_em_loop"))
        bloqueio = ferramentas.bloqueio_navegador_pessoal(c.nome, argumentos, self._contexto_execucao)
        if bloqueio is not None:
            return Execucao(nome=c.nome, id_chamada=c.id, argumentos=argumentos, resultado=bloqueio)
        if self.mesa is not None and not self._na_mesa(c.nome):
            if self.mesa.permite(c.nome):
                # Os prompts citam ferramentas pelo nome; exigir uma busca antes
                # custaria uma volta inteira. Permitida = pode entrar direto.
                self.mesa.abrir([c.nome])
                self.catalogo = list(self.mesa.esquemas())
                self._log(f"'{c.nome}' chamada direto; trazida pra mesa.")
            else:
                return Execucao(nome=c.nome, id_chamada=c.id, argumentos=argumentos,
                    resultado=ferramentas.ResultadoFerramenta(
                        texto=(f"A ferramenta '{c.nome}' não está disponível neste canal. "
                               "Use buscar_ferramentas para achar a certa ou resolva com "
                               "as que estão disponíveis."),
                        ok=False, mudou=False, erro="fora_do_catalogo"))
        elif callable(self._contexto_execucao.get("autorizar_pedido")) and not self._na_mesa(c.nome):
            return Execucao(nome=c.nome, id_chamada=c.id, argumentos=argumentos,
                resultado=ferramentas.ResultadoFerramenta(texto="Ferramenta fora do catálogo autorizado deste turno. Abra o domínio disponível ou escolha outro meio.", ok=False, mudou=False, erro="fora_do_catalogo"))
        if c.nome == "pesquisar_internet":
            with self._trava_buscas_web:
                if not self._buscas_web and (
                        argumentos.get("profundidade") in {"profunda", "a_fundo"}
                        or ferramentas.pedido_pede_a_fundo(self._contexto_execucao.get("pedido_usuario", ""))):
                    self._limite_buscas_web = 6
                if self._buscas_web >= self._limite_buscas_web:
                    return Execucao(nome=c.nome, id_chamada=c.id, argumentos=argumentos,
                        resultado=ferramentas.ResultadoFerramenta(
                            texto="Limite de buscas deste pedido atingido. Responda com as fontes "
                                  "já coletadas e diga o que ficou incerto. Abrir o navegador só "
                                  "para repetir a conferência não acrescenta evidência.",
                            ok=False, mudou=False, erro="limite_pesquisa_turno"))
                self._buscas_web += 1
        self._registrar_ciclo(c, "iniciada")
        try:
            resultado = ferramentas.executar_estruturado(
                c.nome, argumentos, contexto=self._contexto_execucao)
        except BaseException as erro:
            self._registrar_ciclo(c, "incerta", str(erro))
            raise
        self._registrar_ciclo(
            c, "incerta" if getattr(resultado, "erro", "") == "resultado_incerto"
            else "concluida", resultado)
        if self._registrar_acao:
            try:
                self._registrar_acao(c.nome, argumentos, resultado.texto)
            except Exception as e:  # noqa: BLE001
                # Registro é memória, não ação. Se ele falhar, a ferramenta já
                # rodou — derrubar o turno aqui seria trocar um esquecimento por
                # uma falha visível.
                self._log(f"não consegui registrar a ação {c.nome}: {e}")
        return Execucao(nome=c.nome, id_chamada=c.id, argumentos=argumentos,
                        resultado=resultado)

    def _registrar_resultado(self, c, execucao: Execucao) -> None:
        """Liga uma chamada ao seu resultado e avança a revisão após mutação real."""
        assinatura = self._assinaturas_por_id.get(str(c.id))
        if assinatura is not None and execucao.resultado.erro in {"instrucao_nova", "abortado"}:
            self.ja_executadas.discard(assinatura)
            return
        if assinatura is not None:
            self._resultados_anteriores[assinatura] = str(execucao.resultado.texto or "")
        if execucao.resultado.ok and execucao.resultado.mudou:
            self._revisao_mutacoes += 1
            if c.nome in {"navegador_interno_abrir", "navegador_interno_interagir"}:
                self._revisao_navegador += 1

    def executar(
        self,
        chamadas: Sequence,
        antes=None,
        depois=None,
        parar=None,
        reavaliar=None,
    ) -> List[Execucao]:
        """
        Executa as chamadas de UMA resposta do modelo, na ordem pedida.

        antes(nome, argumentos)  — chamado antes de cada execução (aviso falado,
                                   painel de progresso)
        depois(nome, resultado)  — chamado depois de cada execução

        Devolve as execuções na ORDEM ORIGINAL, mesmo quando um trecho rodou em
        paralelo. Ordem é o que o Vitor percebe: ele pediu A e depois B.
        """
        pendentes = list(chamadas)
        saida: List[Execucao] = []

        def interrompida(c):
            if parar is not None and parar.is_set():
                erro, motivo = "abortado", "O Vitor parou a tarefa antes desta ferramenta rodar."
            elif reavaliar and reavaliar():
                erro, motivo = "instrucao_nova", "Esta ferramenta não iniciou. Reavalie a ação com a nova mensagem."
            else:
                return None
            return Execucao(c.nome, c.id, c.args(),
                            ferramentas.ResultadoFerramenta(texto=motivo, ok=False, mudou=False, erro=erro))

        def preparar(c):
            if resultado := interrompida(c):
                return resultado
            self._log(f"Ferramenta pedida: {c.nome}({c.argumentos})")
            if c.nome in self.bloqueios_temporarios:
                return Execucao(c.nome, c.id, c.args(), repetida=True, bloqueio_temporario=True,
                    resultado=ferramentas.ResultadoFerramenta(
                        texto=f"'{c.nome}' está temporariamente bloqueada após uma repetição. "
                              "Escolha uma ação diferente que avance o objetivo.",
                        ok=False, mudou=False, erro="repetida"))
            controle = self._contexto_execucao.get("controle_programacao")
            ferramentas_da_decisao = self._contexto_execucao.get("ferramentas_da_decisao")
            if ferramentas_da_decisao and c.nome not in ferramentas_da_decisao:
                erro = "etapa_recuperacao"
            else:
                erro = controle.reservar(c.nome, c.args()) if controle is not None else ""
            # Um turno iniciado com o modelo anterior ainda usa esta flag.
            if (controle is None and self._contexto_execucao.get("consulta_focada")
                    and c.nome == "executar_terminal"):
                from orcamento_agente import inventario_amplo
                if inventario_amplo(str(c.args().get("comando") or "")):
                    erro = "inventario_repetido"
            if erro:
                explicacao = {
                    "consulta_repetida": ("A mesma consulta já foi feita nesta etapa. Use o resultado "
                                          "registrado ou leia uma fonte que responda uma dúvida diferente."),
                    "consulta_em_espera": ("Já há um trabalho ativo confirmado. Aguarde o resultado "
                                           "ou avance uma etapa independente."),
                    "inventario_repetido": ("A recuperação pede uma fonte específica, uma alteração "
                                            "autorizada ou uma verificação relevante."),
                    "etapa_recuperacao": ("O ponto de execução já foi recuperado. Use uma ferramenta "
                                         "da etapa atual, com a sessão ou trabalho indicados."),
                }[erro]
                return Execucao(
                    c.nome, c.id, c.args(), repetida=True, bloqueio_temporario=True,
                    resultado=ferramentas.ResultadoFerramenta(
                        texto=explicacao, ok=False, mudou=False, erro=erro))
            if resultado := self._efeito_na_retomada(c) or self._barrar_repetida(c):
                return resultado
            if c.nome in _ESCALONADORES and (self.mesa is not None or self._abrir_dominio):
                return self._escalonar(c)
            self._registrar_ciclo(c, "solicitada")
            if antes:
                antes(c.nome, c.args())
            return None

        def executar_preparada(c):
            if resultado := interrompida(c):
                self._registrar_ciclo(c, "descartada", resultado.resultado)
                return resultado
            return self._executar_uma(c)

        def em_paralelo(c):
            # Só ferramentas já carregadas podem executar juntas. Ativar
            # uma ferramenta altera o catálogo compartilhado pelo turno.
            return (_pode_paralelizar(c.nome) and c.nome not in _ESCALONADORES
                    and (self.mesa is None or self._na_mesa(c.nome)))

        i = 0
        while i < len(pendentes):
            c = pendentes[i]
            if resultado := interrompida(c):
                saida.append(resultado)
                i += 1
                continue
            fim = i + 1
            if em_paralelo(c):
                while fim < min(len(pendentes), i + MAX_PARALELAS) and em_paralelo(pendentes[fim]):
                    fim += 1
            bloco = pendentes[i:fim]
            # Reserve assinaturas na ordem original antes de abrir workers.
            # Assim uma repetição no mesmo lote também é identificada.
            resultados = [preparar(chamada) for chamada in bloco]
            executar = [chamada for chamada, resultado in zip(bloco, resultados) if resultado is None]
            if len(executar) > 1:
                with ThreadPoolExecutor(max_workers=len(executar)) as pool:
                    concluidas = iter(pool.map(executar_preparada, executar))
                    resultados = [next(concluidas) if r is None else r for r in resultados]
            elif executar:
                resultados[resultados.index(None)] = executar_preparada(executar[0])
            for chamada, resultado in zip(bloco, resultados):
                self._registrar_resultado(chamada, resultado)
                if depois and not (resultado.repetida or resultado.escalonou):
                    depois(resultado.nome, resultado.resultado)
            saida.extend(resultados)
            i = fim

        self.execucoes.extend(e for e in saida if e.resultado.erro not in {"instrucao_nova", "abortado"})
        return saida

    def mensagens(self, execucoes: Sequence[Execucao], integral=False) -> List[dict]:
        """Os turnos 'tool' que voltam pro modelo, na ordem."""
        return [e.mensagem(integral=integral) for e in execucoes]




