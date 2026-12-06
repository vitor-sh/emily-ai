"""Continuidade orientada a atividade, sem teto total para tarefas em progresso."""
import hashlib
import json
import time


def trabalho_ativo(nome, texto):
    # Só o status estruturado do executor conta como espera. Texto livre,
    # uma prévia aberta ou uma promessa do modelo não renovam o orçamento.
    if nome not in STATUS_PROGRAMACAO:
        return False
    ativos = {'iniciando', 'executando', 'publicando'}
    try:
        dados = json.loads(texto)
        if dados.get('ok') is not True:
            return False
        pub = dados.get('publicacao')
        if isinstance(pub, dict) and pub.get('estado') in ativos:
            return True
        if bool(dados.get('trabalho')) and dados.get('estado') in ativos:
            return True
        # Status da sessão inteira: processo ativo aparece na lista de trabalhos.
        return any(isinstance(t, dict) and t.get('estado') in ativos
                   for t in (dados.get('trabalhos_ativos') or dados.get('trabalhos') or []))
    except (ValueError, TypeError, AttributeError):
        return False


STATUS_PROGRAMACAO = frozenset({"programacao_status", "pc_programacao_status"})


def evidencias_do_lote(execucoes, *, codigo=False):
    """Falhas e consultas de espera não renovam o orçamento de progresso."""
    evidencias = []
    aguardando = False
    for execucao in execucoes:
        if execucao.repetida or not execucao.resultado.ok:
            continue
        nome = execucao.nome
        texto = execucao.resultado.texto or ""
        argumentos = execucao.argumentos or {}
        if nome in {"executar_terminal", "processo_ler"}:
            if texto.startswith("Processo ainda rodando, sessao_id: "):
                aguardando = True
            if texto.startswith(("Processo ainda rodando, sessao_id: ", "Código de saída: ")):
                # A linha com duração muda a cada leitura sem mudar o trabalho.
                linhas = texto.split("\n", 2)
                texto = "\n".join(linhas[::2])
        if nome in STATUS_PROGRAMACAO:
            if trabalho_ativo(nome, texto):
                aguardando = True
            if codigo:
                # A duração escolhida para a consulta e o relógio do processo
                # não mudam o estado. Só retenha marcos do executor.
                try:
                    status = json.loads(texto)
                    if not isinstance(status, dict):
                        continue
                except (ValueError, TypeError):
                    continue
                texto = json.dumps({
                    chave: status.get(chave) for chave in (
                        "sessao", "trabalho", "estado", "fase", "revisao_atual",
                        "codigo_saida", "testes_aprovados", "trabalhos_ativos",
                    )
                }, sort_keys=True, default=str)
                argumentos = {}
        if codigo:
            # Duas consultas com filtros diferentes que devolvem o mesmo
            # resultado não são dois avanços. Preserve o escopo de arquivos.
            argumentos = {chave: argumentos[chave] for chave in (
                "caminho", "arquivo", "sessao", "trabalho", "projeto",
            ) if chave in argumentos}
        assinatura = json.dumps([nome, argumentos, texto], sort_keys=True, default=str)
        evidencias.append(hashlib.sha256(assinatura.encode()).digest())
    return evidencias, aguardando


class OrcamentoAgente:
    def __init__(self, *, clock=time.monotonic, repeticoes=8, inatividade=600,
                 limite_espera=None):
        self.clock = clock
        self.repeticoes = repeticoes
        self.inatividade = inatividade
        self.ultima_atividade = clock()
        self.ultima_evidencia = self.ultima_atividade
        self.limite_espera = limite_espera
        self.vistas = set()
        self.sem_avanco = 0

    def registrar(self, evidencias, *, aguardando=False, sucesso=True):
        novas = set(evidencias) - self.vistas
        self.vistas.update(evidencias)
        # Um erro novo ajuda no diagnóstico, mas não prova avanço. Sem esta
        # distinção, falhas diferentes renovavam o orçamento para sempre.
        agora = self.clock()
        avancou = bool(novas and sucesso)
        if avancou:
            self.ultima_evidencia = agora
        espera_valida = aguardando and (
            self.limite_espera is None or agora - self.ultima_evidencia < self.limite_espera)
        if avancou or espera_valida:
            self.sem_avanco = 0
            self.ultima_atividade = agora
        else:
            self.sem_avanco += 1
        return avancou

    def nova_instrucao(self):
        """Dá espaço para a nova direção, preservando as ações já observadas."""
        self.sem_avanco = 0
        self.ultima_atividade = self.ultima_evidencia = self.clock()

    def interromper(self):
        return (self.sem_avanco >= self.repeticoes or
                self.clock() - self.ultima_atividade >= self.inatividade)

    @property
    def motivo(self):
        if self.sem_avanco >= self.repeticoes:
            return 'As mesmas tentativas se repetiram sem nova evidência ou processo ativo.'
        return 'Não houve atividade confirmada durante a janela de recuperação.'
