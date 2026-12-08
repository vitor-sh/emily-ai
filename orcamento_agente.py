"""Continuidade orientada a atividade, sem teto total para tarefas em progresso."""
import hashlib
import json
import re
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

_INSPECAO_TERMINAL = re.compile(
    r"\b(?:get-content|get-childitem|select-string|rg|git\s+(?:grep|ls-files|show))(?=\s|$)", re.I)
_ACAO_TERMINAL = re.compile(
    r"\b(?:set-content|add-content|out-file|remove-item|move-item|copy-item|new-item|apply_patch|"
    r"python|node|pytest|ssh|git\s+(?:apply|commit|checkout|switch|add|push|pull|reset|restore|merge))\b|>>?", re.I)


def _linhas_inspecao(comando, texto):
    if (not texto.startswith("Código de saída: 0\n") or "\nSaída:\n" not in texto
            or not _INSPECAO_TERMINAL.search(comando) or _ACAO_TERMINAL.search(comando)):
        return None
    linhas = texto.split("\nSaída:\n", 1)[1].splitlines()
    # Variações com números de linha, espaços ou diferentes janelas de leitura
    # não convertem as mesmas linhas em uma descoberta nova.
    return {re.sub(r"\s+", " ", re.sub(r"^\s*\d+\s*[:|]\s*|(?<=:)\d+(?=:)", "", linha)).strip()
            for linha in linhas if linha.strip()}


def evidencias_do_lote(execucoes, *, codigo=False, arquivos_do_turno=()):
    """Falhas e consultas de espera não renovam o orçamento de progresso."""
    evidencias = []
    aguardando = False
    for execucao in execucoes:
        if execucao.repetida or getattr(execucao, "escalonou", False) or not execucao.resultado.ok:
            continue
        nome = execucao.nome
        texto = execucao.resultado.texto or ""
        argumentos = execucao.argumentos or {}
        if nome == "atualizar_plano":
            continue  # O plano registra o avanço, o próprio texto não o comprova.
        if nome in {"contexto_recuperar", "contexto_ler_mensagem"}:
            # Alterar o tamanho ou filtro da mesma página não produz avanço.
            try:
                arquivo = argumentos["arquivo"]
                if arquivo in arquivos_do_turno:
                    continue  # São resultados que já foram entregues neste turno.
                dados = json.loads(texto)
                if nome == "contexto_recuperar":
                    paginas = [(linha["indice"], 0) for linha in dados["trechos"]]
                else:
                    inicio = max(0, int(argumentos.get("inicio", 0)))
                    paginas = [(int(argumentos["indice"]), inicio)] if dados["texto"] else []
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            for pagina in paginas:
                assinatura = json.dumps([arquivo, pagina], ensure_ascii=False)
                evidencias.append(hashlib.sha256(assinatura.encode()).digest())
            continue
        if nome in {"executar_terminal", "processo_ler"}:
            if nome == "executar_terminal":
                linhas = _linhas_inspecao(str(argumentos.get("comando") or ""), texto)
                if linhas is not None:
                    escopo = str(argumentos.get("pasta") or "")
                    evidencias.extend(hashlib.sha256(json.dumps(
                        ["inspecao", escopo, linha], ensure_ascii=False).encode()).digest()
                        for linha in linhas if linha)
                    continue
            if texto.startswith("Processo ainda rodando, sessao_id: "):
                aguardando = True
            if texto.startswith(("Processo ainda rodando, sessao_id: ", "Código de saída: ")):
                # A linha com duração muda a cada leitura sem mudar o trabalho.
                linhas = texto.split("\n", 2)
                if len(linhas) > 1 and linhas[1].startswith("Tempo: "):
                    texto = "\n".join(linhas[::2])
            # Comandos diferentes que voltam ao mesmo estado e à mesma saída
            # não renovam a busca. Entradas interativas continuam distintas.
            escopo = ("pasta", "sessao_id", "entrada", "enviar")
            argumentos = {chave: argumentos[chave] for chave in escopo if argumentos.get(chave)}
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
                "caminho", "arquivo", "sessao", "trabalho", "projeto", "pasta",
                "sessao_id", "entrada", "enviar",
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
        self._apoio_sem_marco = 0
        self._passos_concluidos = 0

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

    def observar_plano(self, execucoes, plano, arquivos_do_turno, *, ja_tinha_plano):
        """Detecta replanejamento em círculo mesmo com novas saídas de leitura."""
        from trabalho_codigo import e_verificacao

        concluidos = sum(p["estado"] == "concluido" for p in plano)
        marco = concluidos > self._passos_concluidos
        self._passos_concluidos = max(self._passos_concluidos, concluidos)
        repetiu_apoio = False
        for e in execucoes:
            args = e.argumentos or {}
            if e.nome == "atualizar_plano":
                repetiu_apoio |= ja_tinha_plano
            elif e.nome in {"contexto_recuperar", "contexto_ler_mensagem"}:
                # A compactação do mesmo turno gera novos identificadores.
                # Uma nova página ou filtro ainda revisita observações do mesmo turno.
                arquivo = args.get("arquivo")
                repetiu_apoio |= isinstance(arquivo, str) and arquivo in arquivos_do_turno
            elif e.resultado.ok and not e.repetida:
                if e.nome == "executar_terminal":
                    marco |= ((e.resultado.texto or "").startswith("Código de saída: 0\n")
                              and e_verificacao(str(args.get("comando") or "")))
                elif (e.nome in {"aplicar_patch", "editar_arquivo"}
                      or e.nome.startswith(("programacao_", "pc_programacao_"))):
                    marco |= bool(e.resultado.mudou)
        if marco:
            self._apoio_sem_marco = 0
        elif repetiu_apoio:
            self._apoio_sem_marco += 1

    @property
    def replanejamento_circular(self):
        return self._apoio_sem_marco >= 5

    def nova_instrucao(self):
        """Dá espaço para a nova direção, preservando as ações já observadas."""
        self.sem_avanco = 0
        self._apoio_sem_marco = self._passos_concluidos = 0
        self.ultima_atividade = self.ultima_evidencia = self.clock()

    def interromper(self):
        return (self.replanejamento_circular or self.sem_avanco >= self.repeticoes or
                self.clock() - self.ultima_atividade >= self.inatividade)

    @property
    def motivo(self):
        if self.replanejamento_circular:
            return 'A tarefa voltou ao plano ou aos registros várias vezes sem concluir uma etapa.'
        if self.sem_avanco >= self.repeticoes:
            return 'As mesmas tentativas se repetiram sem nova evidência ou processo ativo.'
        return 'Não houve atividade confirmada durante a janela de recuperação.'
