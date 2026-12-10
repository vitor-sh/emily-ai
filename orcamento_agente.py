"""Continuidade orientada a atividade, sem teto total para tarefas em progresso."""
import hashlib
import json
import re
import time
from collections import deque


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
    r"\b(?:get-content|get-childitem|select-string|get-process|get-scheduledtask|"
    r"get-nettcpconnection|get-netipaddress|get-ciminstance|get-command|"
    r"rg|git\s+(?:grep|ls-files|show))(?=\s|$)", re.I)
_ACAO_TERMINAL = re.compile(
    r"\b(?:set-content|add-content|out-file|remove-item|move-item|copy-item|new-item|apply_patch|"
    r"python|node|pytest|ssh|git\s+(?:apply|commit|checkout|switch|add|push|pull|reset|restore|merge))\b|>>?", re.I)
_FONTES_INVENTARIO = re.compile(
    r"(?P<arquivos>\b(?:get-childitem|get-content|select-string|test-path|"
    r"find|rg|grep)\b)|"
    r"(?P<repositorio>\bgit\b[^\r\n;|]{0,220}\b(?:status|log|show|grep|ls-files|remote)\b)|"
    r"(?P<processos>\b(?:get-process|get-ciminstance|tasklist|ps|pgrep)\b)|"
    r"(?P<servicos>\b(?:get-scheduledtask|get-service|schtasks|systemctl|"
    r"crontab)\b)|"
    r"(?P<rede>\b(?:get-nettcpconnection|get-netipaddress|netstat|ss|"
    r"invoke-webrequest|invoke-restmethod)\b)|"
    r"(?P<executaveis>\b(?:get-command|where\.exe|which)\b)", re.I)
_ACAO_COMPOSTA = re.compile(
    r"(?:^|[;\n|{&])\s*(?:set-content|add-content|out-file|remove-item|move-item|"
    r"copy-item|new-item|apply_patch|start-process|stop-process|start-service|"
    r"restart-service|stop-service|start-scheduledtask|python(?:3|\.exe)?|"
    r"node(?:\.exe)?|pytest|npm|dotnet|gradle|"
    r"git\b[^;\n|]{0,180}\b(?:apply|commit|checkout|switch|add|push|pull|reset|restore|merge)|"
    r"mv|cp|rm|mkdir|touch|tee)(?=\s|$)", re.I)


def inventario_amplo(comando):
    """Distingue varredura de várias fontes, consulta focada e ação composta."""
    if _ACAO_COMPOSTA.search(comando):
        return False
    fontes = list(_FONTES_INVENTARIO.finditer(comando))
    if len(fontes) < 2 or not re.search(r"[;\n]|&&", comando):
        return False
    familias = {fonte.lastgroup for fonte in fontes}
    if len(familias) >= 2:
        return True
    # Ler dois arquivos específicos no mesmo lote é uma consulta focada.
    return bool(re.search(r"\bget-childitem\b|\brg\s+--files|\bfind\s+", comando, re.I))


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
                comando = str(argumentos.get("comando") or "")
                # Lógica do Fedora: uma varredura com resultado novo é evidência
                # nova. Só a repetição do MESMO resultado deixa de contar.
                linhas = _linhas_inspecao(comando, texto)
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


LIMITE_INVENTARIOS = 8


class OrcamentoAgente:
    def __init__(self, *, clock=time.monotonic, repeticoes=8, inatividade=600,
                 limite_espera=None):
        self.clock = clock
        self.repeticoes = repeticoes
        self.inatividade = inatividade
        self.ultima_atividade = clock()
        self.ultima_evidencia = self.ultima_atividade
        self.limite_espera = limite_espera
        self.vistas = {}
        self.sem_avanco = 0
        self._apoio_sem_marco = 0
        self._passos_concluidos = 0
        self._inventarios = 0
        self.ultimo_marco = self.ultima_atividade
        self.aguardando = False
        self._restauradas: set = set()
        self._reencontros = 0

    def registrar(self, evidencias, *, aguardando=False, sucesso=True):
        novas = set(evidencias).difference(self.vistas)
        # Numa retomada, rever o estado já conhecido ("confira o estado atual
        # antes de repetir") é o que foi pedido. Os primeiros reencontros com
        # evidências restauradas não contam como tentativa repetida.
        reencontro = bool(evidencias) and not novas and self._reencontros > 0 and set(evidencias) <= self._restauradas
        if reencontro:
            self._reencontros -= 1
        self.vistas.update(dict.fromkeys(novas))
        # Um erro novo ajuda no diagnóstico, mas não prova avanço. Sem esta
        # distinção, falhas diferentes renovavam o orçamento para sempre.
        agora = self.clock()
        avancou = bool(novas and sucesso)
        if reencontro:
            self.ultima_atividade = agora
            return False
        if avancou:
            self.ultima_evidencia = agora
        espera_valida = aguardando and (
            self.limite_espera is None or agora - self.ultima_evidencia < self.limite_espera)
        self.aguardando = espera_valida
        if avancou or espera_valida:
            self.sem_avanco = 0
            self.ultima_atividade = agora
        else:
            self.sem_avanco += 1
        return avancou

    def observar_plano(self, execucoes, plano, arquivos_do_turno, *, ja_tinha_plano, codigo=False):
        """Detecta replanejamento em círculo mesmo com novas saídas de leitura."""
        from trabalho_codigo import e_verificacao

        concluidos = sum(p["estado"] == "concluido" for p in plano)
        marco = concluidos > self._passos_concluidos
        self._passos_concluidos = max(self._passos_concluidos, concluidos)
        passou_etapa = marco
        verificou_ou_mudou = False
        inventarios = 0
        repetiu_apoio = False
        for e in execucoes:
            args = e.argumentos or {}
            if (e.nome == "executar_terminal" and not e.repetida
                    and getattr(e.resultado, "erro", None) not in {"inventario_repetido", "abortado", "instrucao_nova"}):
                inventarios += inventario_amplo(str(args.get("comando") or ""))
            if e.nome == "atualizar_plano":
                repetiu_apoio |= ja_tinha_plano
            elif e.nome in {"contexto_recuperar", "contexto_ler_mensagem"}:
                # A compactação do mesmo turno gera novos identificadores.
                # Uma nova página ou filtro ainda revisita observações do mesmo turno.
                arquivo = args.get("arquivo")
                repetiu_apoio |= isinstance(arquivo, str) and arquivo in arquivos_do_turno
            elif e.resultado.ok and not e.repetida:
                if e.nome == "executar_terminal":
                    comando = str(args.get("comando") or "")
                    texto = e.resultado.texto or ""
                    verificado = (texto.startswith("Código de saída: 0\n") and e_verificacao(comando)
                                  and any(r not in self.vistas for r in evidencias_do_lote([e], codigo=codigo)[0]))
                    passou_etapa |= verificado
                    verificou_ou_mudou |= verificado
                    marco |= verificado
                    if not inventario_amplo(comando) and _linhas_inspecao(comando, texto):
                        evidencias, _ = evidencias_do_lote([e], codigo=codigo, arquivos_do_turno=arquivos_do_turno)
                        marco |= any(r not in self.vistas for r in evidencias)
                elif e.nome in {"ler_arquivo", "ler_arquivos", "buscar_no_projeto"}:
                    evidencias, _ = evidencias_do_lote([e], codigo=codigo, arquivos_do_turno=arquivos_do_turno)
                    marco |= bool(e.resultado.texto) and any(r not in self.vistas for r in evidencias)
                elif (e.nome in {"aplicar_patch", "editar_arquivo"}
                      or e.nome.startswith(("programacao_", "pc_programacao_"))):
                    passou_etapa |= bool(e.resultado.mudou)
                    verificou_ou_mudou |= bool(e.resultado.mudou)
                    marco |= bool(e.resultado.mudou)
        if passou_etapa:
            self.ultimo_marco = self.clock()
        self._inventarios = 0 if verificou_ou_mudou else min(self._inventarios + inventarios, LIMITE_INVENTARIOS)
        if marco:
            self._apoio_sem_marco = 0
        elif repetiu_apoio:
            self._apoio_sem_marco += 1
        return passou_etapa

    # As duas travas abaixo disparavam com investigação legítima (ler arquivos
    # e varrer o projeto antes de editar) e empurravam a tarefa para a pausa.
    # Voltamos ao critério do Fedora: só resultados repetidos ou inatividade
    # param a tarefa. Os contadores continuam no checkpoint para diagnóstico.
    @property
    def replanejamento_circular(self):
        return False

    @property
    def inventario_repetido(self):
        return False

    def checkpoint(self):
        return {
            "inventarios": self._inventarios,
            "apoio_sem_marco": min(self._apoio_sem_marco, 5),
            "sem_avanco": min(self.sem_avanco, self.repeticoes),
            "evidencias": [r.hex() for r in deque(self.vistas, maxlen=256) if isinstance(r, bytes)],
        }

    def retomar(self, dados, ciclos=()):
        """Restaura o que se repetiu nesta tarefa, inclusive checkpoints antigos."""
        if isinstance(dados, dict):
            # Retomar ("continua") ganha uma janela nova, como no Fedora.
            # Restaurar sem_avanco perto do limite fazia a tarefa pausar de
            # novo logo nos primeiros passos. As evidências já vistas seguem
            # restauradas, então repetir o mesmo resultado continua sem contar.
            restauradas = [
                bytes.fromhex(ident) for ident in dados.get("evidencias", [])[-256:]
                if isinstance(ident, str) and re.fullmatch(r"[0-9a-f]{64}", ident)]
            self.vistas.update(dict.fromkeys(restauradas))
            self._restauradas = set(restauradas)
            # Folga para reconferir o caminho já feito; limitada para que um
            # laço de repetição de verdade ainda pare.
            self._reencontros = min(len(self._restauradas), self.repeticoes)
            return

        # Até a versão anterior, as últimas ações tinham os argumentos
        # limitados a 400 caracteres. Só contamos o prefixo se há fontes
        # identificáveis e o registro confirma que o comando chegou a rodar.
        for item in ciclos:
            if item.get("ferramenta") != "executar_terminal" or item.get("estagio") != "concluida":
                continue
            if "inventario" in item:
                self._inventarios += bool(item["inventario"])
                continue
            bruto = item.get("argumentos") or ""
            try:
                comando = json.loads(bruto).get("comando") or ""
            except (ValueError, AttributeError, TypeError):
                inicio = re.match(r'^\{"comando":\s*"', bruto)
                comando = bruto[inicio.end():].replace(r"\n", "\n").replace(r"\t", " ") if inicio else ""
            self._inventarios += inventario_amplo(comando)
        self._inventarios = min(self._inventarios, LIMITE_INVENTARIOS)

    def nova_instrucao(self):
        """Dá espaço para a nova direção, preservando as ações já observadas."""
        self.sem_avanco = 0
        self._inventarios = 0
        self._apoio_sem_marco = self._passos_concluidos = 0
        self.ultimo_marco = self.ultima_atividade = self.ultima_evidencia = self.clock()
        self.aguardando = False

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
