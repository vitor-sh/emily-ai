"""Decide como avançar ou pausar um turno de programação a partir de recibos."""
from collections import Counter, deque
from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import time

from orcamento_agente import STATUS_PROGRAMACAO, inventario_amplo, trabalho_ativo
from retomada_programacao import CONSULTA_POS_TESTE, DIAGNOSTICO


LEITURAS = frozenset({
    "programacao_status", "pc_programacao_status", "programacao_ler", "programacao_buscar",
    "programacao_diff", "programacao_arquivos", "programacao_listar", "programacao_comparar",
    "programacao_historico", "programacao_ambiente", "ler_arquivo", "ler_arquivos",
    "buscar_no_projeto", "inspecionar_projeto", "revisar_mudancas", "code_ler_arquivo",
    "code_achar_arquivo", "contexto_recuperar", "contexto_ler_mensagem",
})
LEITURAS_PONTUAIS = frozenset({"programacao_ler", "programacao_buscar", "ler_arquivo",
                             "ler_arquivos", "buscar_no_projeto", "code_ler_arquivo"})
EDICOES_SESSAO = frozenset({"programacao_editar", "programacao_criar", "programacao_resolver",
                           "programacao_atualizar"})
EFEITOS = frozenset({
    "aplicar_patch", "editar_arquivo", "escrever_arquivo", "criar_arquivo",
    "programacao_aplicar", "programacao_desfazer", "programacao_finalizar_emily",
    "code_escrever_arquivo", "code_editar_arquivo", "code_apagar_arquivo",
    "code_renomear_arquivo", "code_mover_arquivo",
})
EXECUCOES_SESSAO = frozenset({"programacao_executar", "programacao_testar_mudanca",
                               "pc_programacao_executar"})
INICIO_SESSAO = frozenset({"programacao_iniciar", "pc_programacao_iniciar"})
SAIDA_ZERO = "Código de saída: 0\n"
ERROS_CONTROLE = frozenset({"consulta_repetida", "inventario_repetido", "trilha_em_loop",
                           "repetida", "efeito_ja_registrado", "etapa_recuperacao"})
EXPLORACAO_MAXIMA = 16
EXTENSAO_POR_LEITURAS_NOVAS = 12
RECUPERACAO_MAXIMA = 8
DIAGNOSTICO_DURANTE_RECUPERACAO = 16
CONSULTAS_IGUAIS = 2
REPETICOES_MAXIMAS = 3
RECIBOS_MAXIMOS = 256
PRAZO_SEM_ATIVIDADE = 90 * 60
INTERVALO_STATUS = 2


class Fase(Enum):
    TRABALHANDO = "trabalhando"
    RECUPERANDO = "recuperando"
    PAUSADA = "pausada"


@dataclass(frozen=True)
class Direcao:
    fase: Fase
    motivo: str = ""

    @property
    def orientacao(self):
        return (
            self.motivo + " Use a última evidência disponível. Faça uma alteração autorizada, "
            "rode uma verificação relevante ou faça uma leitura pontual ligada à próxima ação. "
            "Se precisar de uma decisão indispensável, abra o cartão de perguntas. "
            "Se houver um impedimento concreto, cite o resultado que o demonstra. "
            "Dê o resumo final quando a entrega estiver concluída."
        )


def _chave(*dados):
    bruto = json.dumps(dados, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(bruto.encode()).hexdigest()


def _consulta(nome, args):
    if nome in STATUS_PROGRAMACAO:
        return _chave(nome, args.get("sessao"), args.get("trabalho"))
    if nome in LEITURAS:
        return _chave(nome, args)
    return None


def _json(texto):
    try:
        dados = json.loads(texto or "")
    except (TypeError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


class ControleProgramacao:
    def __init__(self, *, clock=time.monotonic):
        self.clock = clock
        self.ponto = None
        self._fase = Fase.TRABALHANDO
        self._motivo = ""
        self._sem_marco = 0
        self._repeticoes = 0
        self._tentativas = 0
        self._passos_recuperacao = 0
        self._consultas = deque(maxlen=RECIBOS_MAXIMOS)
        self._marcos = deque(maxlen=RECIBOS_MAXIMOS)
        self._reservas = Counter()
        self._achados = deque(maxlen=EXTENSAO_POR_LEITURAS_NOVAS)
        self._jobs = {}
        self._inventarios = 0
        self._comentario_pendente = False
        self._mudou_arquivos = False
        self._ultima_atividade = clock()

    def direcao(self, *, entrega, estagnou=False, inventario=False):
        janela = (RECUPERACAO_MAXIMA if self.acao_direta
                  else EXPLORACAO_MAXIMA + len(self._achados))
        # Critério do Fedora: só entra em recuperação quando as chamadas são
        # recusadas em sequência, quando o orçamento vê os MESMOS resultados
        # se repetindo, ou por inatividade real. Ler arquivos e varrer o
        # projeto antes de editar não é estagnação; a contagem de passos sem
        # edição/teste (janela) e de inventários pausava trabalho legítimo.
        if self._fase is Fase.TRABALHANDO and (
                self._repeticoes >= REPETICOES_MAXIMAS or estagnou
                or self.clock() - self._ultima_atividade >= PRAZO_SEM_ATIVIDADE):
            self._fase = Fase.RECUPERANDO
            self._motivo = "As últimas tentativas ficaram sem um avanço confirmado."
        if self._fase is Fase.RECUPERANDO and (
                self._tentativas >= RECUPERACAO_MAXIMA
                or entrega and self._passos_recuperacao >= DIAGNOSTICO_DURANTE_RECUPERACAO):
            self._fase = Fase.PAUSADA
        return Direcao(self._fase, self._motivo)

    @property
    def verificacao_focada(self):
        return self.ponto is not None and self.ponto.etapa in {"verificar", "acompanhar"}

    @property
    def proximo_passo_focado(self):
        return self.ponto is not None and self.ponto.etapa == "continuar_plano"

    @property
    def acao_direta(self):
        return self.verificacao_focada or self.proximo_passo_focado

    def ferramentas_da_etapa(self):
        nomes = self.ponto.ferramentas
        if self.proximo_passo_focado and self._sem_marco % 2 == 0:
            return nomes - CONSULTA_POS_TESTE
        return nomes

    @property
    def acao_focada(self):
        # Na intervenção, dê espaço para obter o trecho necessário e, depois,
        # priorize o conjunto de ações da etapa já identificada.
        return (self.ponto is not None and self._fase is Fase.RECUPERANDO
                and self._passos_recuperacao >= 2)

    @property
    def permite_leitura_na_decisao(self):
        # Intercale a proposta concreta com uma oportunidade de obter uma
        # âncora que faltou. O limite também vale se o modelo só pedir leituras.
        return self._passos_recuperacao % 2 != 0

    def reservar(self, nome, args):
        """Reserva uma consulta antes de preencher o lote paralelo."""
        if self.proximo_passo_focado and nome in CONSULTA_POS_TESTE:
            if nome not in self.ferramentas_da_etapa() or self._reservas:
                return "etapa_recuperacao"
        if self.acao_focada and nome in DIAGNOSTICO and nome not in self.ponto.ferramentas:
            return "etapa_recuperacao"
        if (self.acao_direta and nome == "programacao_executar"
                and args.get("finalidade") != "teste"):
            return "etapa_recuperacao"
        if (self.verificacao_focada and nome == "programacao_status" and self.ponto.trabalho
                and args.get("trabalho") != self.ponto.trabalho):
            return "etapa_recuperacao"
        if (self._fase is Fase.RECUPERANDO and nome == "executar_terminal"
                and inventario_amplo(str(args.get("comando") or ""))):
            return "inventario_repetido"
        chave = _consulta(nome, args)
        if chave is None:
            return ""
        if chave in self._jobs:
            # Mesmo processo vivo pode ser consultado novamente. Uma sequência
            # de chamadas concorrentes ou imediatas só leria o mesmo estado.
            if self._reservas[chave] or self.clock() - self._jobs[chave] < INTERVALO_STATUS:
                return "consulta_em_espera"
        elif self._consultas.count(chave) + self._reservas[chave] >= CONSULTAS_IGUAIS:
            return "consulta_repetida"
        self._reservas[chave] += 1
        return ""

    def observar(self, execucoes, *, revisao_local_mudou=False, aguardando=False,
                 leitura_nova=False):
        """Avança uma decisão; só o executor confirma mutação, teste ou espera."""
        if self.ponto is not None:
            self.ponto = self.ponto.observar(execucoes)
        houve_marco = False
        achado = None
        recusou = bool(execucoes) and all(e.repetida or e.resultado.erro in ERROS_CONTROLE
                                          for e in execucoes)
        from trabalho_codigo import e_verificacao

        for e in execucoes:
            args = e.argumentos or {}
            chave = _consulta(e.nome, args)
            if e.resultado.erro == "consulta_em_espera":
                aguardando = True
            if e.repetida or e.resultado.erro in ERROS_CONTROLE | {"abortado", "instrucao_nova"}:
                continue
            if e.nome == "executar_terminal" and inventario_amplo(str(args.get("comando") or "")):
                self._inventarios += 1
            if chave is not None:
                self._consultas.append(chave)
            if not e.resultado.ok:
                self._jobs.pop(chave, None)
                continue
            texto = e.resultado.texto or ""
            if e.nome in LEITURAS_PONTUAIS and texto.strip():
                leitura = _chave(e.nome, args.get("sessao"), args.get("arquivo") or args.get("caminho"),
                                texto)
                if leitura not in self._achados:
                    achado = leitura
            if e.nome in STATUS_PROGRAMACAO:
                dados = _json(texto)
                if trabalho_ativo(e.nome, texto):
                    self._jobs[chave] = self.clock()
                else:
                    self._jobs.pop(chave, None)
                houve_marco |= self._testes_confirmados(args.get("sessao"), dados)
            elif e.nome in EXECUCOES_SESSAO:
                dados = _json(texto)
                if dados.get("trabalho") and dados.get("estado") in {"iniciando", "executando"}:
                    # O teste foi iniciado pelo executor. A consulta específica
                    # precisa passar mesmo se um status geral estiver em cache.
                    aguardando |= args.get("finalidade", "teste") == "teste"
                houve_marco |= self._testes_confirmados(args.get("sessao"), dados)
            elif e.nome in EDICOES_SESSAO:
                dados = _json(texto)
                if dados.get("ok") and (e.nome != "programacao_atualizar" or dados.get("atualizados")):
                    revisao = dados.get("revisao")
                    houve_marco |= (self._marco("edicao", args.get("sessao"), revisao)
                                    if revisao else self._marco("edicao", e.nome, args))
            elif e.nome in EFEITOS and e.resultado.mudou:
                houve_marco |= self._marco("edicao", e.nome, args)
            elif e.nome == "executar_terminal":
                comando = str(args.get("comando") or "")
                if revisao_local_mudou:
                    houve_marco |= self._marco("edicao", e.nome, comando, args.get("pasta"))
                elif texto.startswith(SAIDA_ZERO) and e_verificacao(comando):
                    houve_marco |= self._marco("teste-local", comando, args.get("pasta"))
            elif e.nome in INICIO_SESSAO:
                # Preparar uma cópia ajuda uma vez por projeto. Reabrir cópias
                # com IDs diferentes não substitui uma alteração ou um teste.
                dados = _json(texto)
                if dados.get("sessao") or dados.get("id"):
                    houve_marco |= self._marco("inicio", dados.get("projeto") or args.get("projeto"))
        self._reservas.clear()
        if achado and len(self._achados) < EXTENSAO_POR_LEITURAS_NOVAS:
            self._achados.append(achado)
            if len(self._achados) % 4 == 0:
                self._comentario_pendente = True

        if houve_marco:
            self._fase = Fase.TRABALHANDO
            self._motivo = ""
            self._sem_marco = self._tentativas = self._repeticoes = self._inventarios = 0
            self._passos_recuperacao = 0
            self._ultima_atividade = self.clock()
            self._achados.clear()
            self._comentario_pendente = True
            # Um teste pode liberar recuperação, mas reler a mesma árvore só
            # ganha entradas de novo se o trabalho realmente mudou.
            if self._mudou_arquivos:
                self._consultas.clear()
        elif not aguardando:
            self._sem_marco += 1
            self._repeticoes = self._repeticoes + 1 if recusou else 0
            if self._fase is Fase.RECUPERANDO:
                self._passos_recuperacao += 1
                # Regra do executor antigo: resultados novos sustentam a
                # investigação. Cinco rodadas não equivalem a um travamento.
                descobriu = (leitura_nova or achado) and not self.acao_direta
                self._tentativas = 0 if descobriu else self._tentativas + 1
        else:
            self._ultima_atividade = self.clock()
        self._mudou_arquivos = False
        return houve_marco

    def _testes_confirmados(self, sessao, dados):
        testes = dados.get("testes_aprovados") or []
        if dados.get("finalidade") == "teste" and dados.get("estado") == "concluido":
            testes = [dados]
        avancou = False
        for teste in testes:
            if isinstance(teste, dict) and teste.get("comando") and teste.get("codigo_saida") == 0:
                avancou |= self._marco("teste-sessao", sessao, teste["comando"],
                                       teste.get("revisao") or dados.get("revisao_atual"))
        return avancou

    def _marco(self, tipo, *dados):
        chave = _chave(tipo, dados)
        if chave in self._marcos:
            return False
        self._marcos.append(chave)
        self._mudou_arquivos |= tipo == "edicao"
        return True

    def nova_instrucao(self):
        """Direção nova ganha janela própria e uma observação atualizada."""
        self.ponto = None
        self._fase = Fase.TRABALHANDO
        self._motivo = ""
        self._sem_marco = self._tentativas = self._repeticoes = self._inventarios = 0
        self._passos_recuperacao = 0
        self._consultas.clear()
        self._achados.clear()
        self._jobs.clear()
        self._comentario_pendente = False
        self._ultima_atividade = self.clock()

    def checkpoint(self):
        return {"fase": self._fase.value, "sem_marco": self._sem_marco,
                "repeticoes": self._repeticoes, "tentativas": self._tentativas,
                "passos_recuperacao": self._passos_recuperacao,
                "inventarios": self._inventarios, "consultas": list(self._consultas),
                "marcos": list(self._marcos), "achados": list(self._achados)}

    def retomar(self, dados, ciclos=()):
        if not isinstance(dados, dict):
            # Migração: já há histórico de consultas, mas uma retomada merece
            # uma observação atual de cada estado, inclusive de jobs ativos.
            for item in ciclos:
                if isinstance(item, dict) and item.get("estagio") == "concluida":
                    chave = _consulta(item.get("ferramenta"), _json(item.get("argumentos")))
                    if chave and chave not in self._consultas:
                        self._consultas.append(chave)
            return
        # Retomar ("continua") começa uma janela nova em TRABALHANDO, como no
        # Fedora. Antes, os contadores e a fase de recuperação voltavam do
        # checkpoint e a tarefa pausava de novo poucos passos depois.
        # Consultas, achados e marcos seguem restaurados para não repetir ações.
        consultas = dados.get("consultas")
        if isinstance(consultas, list):
            # Um acesso por alvo volta a ser permitido para detectar mudanças
            # externas à Emily enquanto o chat estava parado.
            self._consultas.extend(dict.fromkeys(c for c in consultas[-RECIBOS_MAXIMOS:]
                                                 if isinstance(c, str) and len(c) == 64))
        achados = dados.get("achados")
        if isinstance(achados, list):
            self._achados.extend(a for a in achados[-EXTENSAO_POR_LEITURAS_NOVAS:]
                                 if isinstance(a, str) and len(a) == 64)
        marcos = dados.get("marcos")
        if isinstance(marcos, list):
            self._marcos.extend(c for c in marcos[-RECIBOS_MAXIMOS:]
                                if isinstance(c, str) and len(c) == 64)

    def retomar_pela_edicao(self, dados):
        if (self.ponto is not None and self.ponto.etapa == "implementar" and self.ponto.alvos
                and dados.get("fase") == Fase.PAUSADA.value
                and (dados.get("passos_recuperacao") or dados.get("tentativas") or 0) >= 5):
            self._passos_recuperacao = 2

    def convite_comentario(self):
        if self._comentario_pendente and self._fase is Fase.TRABALHANDO:
            return (
                "Houve um marco confirmado ou uma sequência de achados nas ferramentas. Se fizer sentido, "
                "diga em uma frase o que mudou ou o que falta, usando comentario_progresso."
            )
        return ""

    def comentou(self):
        self._comentario_pendente = False

