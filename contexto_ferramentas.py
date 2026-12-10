"""Evita retransmitir logs idênticos sem cortar evidência nova ou estado atual."""
import hashlib
import json


def mensagens_economicas(mensagens, cache):
    result=[]
    for msg in mensagens:
        try:
            data=json.loads(msg.get('content',''))
        except (ValueError,TypeError):
            result.append(msg);continue
        job=data.get('publicacao') or data if isinstance(data,dict) else None
        if isinstance(job,dict) and job.get('trabalho') and isinstance(job.get('saida'),str) and job['saida']:
            key=job['trabalho'];output=job['saida']
            prior=cache.get(key)
            digest=hashlib.sha256(output.encode("utf-8")).digest()
            if prior and prior[0]==digest:
                job['saida']=''
                job['saida_inalterada']=True
                job['saida_referencia_tool_call_id']=prior[1]
                msg=dict(msg,content=json.dumps(data,ensure_ascii=False))
            else: cache[key]=(digest,msg.get('tool_call_id',''))
        result.append(msg)
    return result




LEITURAS_CONTEXTO = frozenset({"contexto_recuperar", "contexto_ler_mensagem"})


# limite=8000 (09/12): era 1200 tokens. Uma leitura de ~150 linhas de código
# já passava disso e chegava ao modelo cortada no meio, o que forçava novas
# leituras do mesmo trecho. 8000 é o teto que o Fedora usava por resultado.
def recibos_para_modelo(mensagens, arquivar, limite=8000, *, execucoes=()):
    """Arquiva a saída integral antes do primeiro envio e preserva pares e recibos."""
    from saida_ferramentas import limitar_resultado, tokens_aproximados

    leituras = {e.id_chamada for e in execucoes if e.nome in LEITURAS_CONTEXTO}
    recibos = []
    for mensagem in mensagens:
        texto = mensagem["content"]
        # A página já está arquivada e tem cursor próprio. Re-arquivar uma
        # cópia da leitura cria outra referência ao mesmo dado.
        if mensagem.get("tool_call_id") in leituras or tokens_aproximados(texto) <= limite:
            recibos.append(mensagem)
            continue
        try:
            arquivo = arquivar([mensagem])
        except (OSError, ValueError, UnicodeError):
            # O limite legado só é aplicado quando a cópia completa não pode ser salva.
            conteudo = limitar_resultado(texto)
        else:
            reduzido = limitar_resultado(texto, limite)
            try:
                dados = json.loads(reduzido)
            except ValueError:
                dados = None
            nota = f"Arquivo original: {arquivo}. Use contexto_recuperar ou contexto_ler_mensagem."
            if isinstance(dados, dict):
                conteudo = json.dumps(dict(dados, contexto_saida=nota), ensure_ascii=False)
            else:
                conteudo = reduzido + "\n" + nota
        recibos.append(dict(mensagem, content=conteudo))
    return recibos


_MARCADOR_TRILHA = "Evidências anteriores do executor"


def compactar_trilha(mensagens, arquivar):
    """Encurta a trilha repetida sem separar chamadas, resultados ou falas humanas."""
    from contexto_chat import estimate
    from saida_ferramentas import truncar_meio

    blocos = []
    leituras = {}
    i = 0
    while i < len(mensagens):
        chamada = mensagens[i]
        ids = {c.get("id") for c in chamada.get("tool_calls") or []}
        if chamada.get("role") != "assistant" or not ids or None in ids:
            i += 1
            continue
        inicio = i
        i += 1
        recibos = set()
        while i < len(mensagens) and mensagens[i].get("role") == "tool":
            recibos.add(mensagens[i].get("tool_call_id"))
            i += 1
        if ids == recibos:
            blocos.append((inicio, i))
            leituras.update({
                c["id"]: c["function"]["name"]
                for c in chamada["tool_calls"]
                if c.get("function", {}).get("name") in LEITURAS_CONTEXTO
            })

    # Uma página recuperada entra integralmente na próxima decisão. Após uma
    # nova ação, só o cursor fica na trilha, com o ID na chamada original.
    if leituras and len(blocos) > 1:
        mensagens = list(mensagens)
        for inicio, fim in blocos[:-1]:
            for indice in range(inicio + 1, fim):
                msg = mensagens[indice]
                if msg.get("tool_call_id") not in leituras:
                    continue
                try:
                    dados = json.loads(msg["content"])
                    if not isinstance(dados, dict) or dados.get("ok") is not True:
                        continue
                except (KeyError, TypeError, ValueError):
                    continue
                if "trechos" not in dados and "texto" not in dados:
                    continue
                recibo = {chave: dados[chave] for chave in (
                    "ok", "arquivo", "total", "proximo", "total_caracteres",
                ) if chave in dados}
                recibo["nota"] = "Página já entregue. Use o cursor para continuar se faltar um dado."
                mensagens[indice] = dict(msg, content=json.dumps(recibo, ensure_ascii=False))
    blocos = [(inicio, fim, estimate(mensagens[inicio:fim])) for inicio, fim in blocos]
    # Aguenta algumas rodadas antes de reescrever o prefixo para o cache.
    # Se o contexto continuar crescendo, reduza ao miolo recente entre podas.
    if not blocos or (len(blocos) <= 5 and sum(b[2] for b in blocos) <= 4800):
        return mensagens

    recentes = []
    tokens = 0
    for bloco in reversed(blocos):
        if recentes and (len(recentes) == 3 or tokens + bloco[2] > 2600):
            break
        recentes.append(bloco)
        tokens += bloco[2]
    antigos = blocos[:len(blocos) - len(recentes)]
    resultado = list(mensagens)
    try:
        # Um resultado longo e recente continua no seu par. O texto inteiro
        # permanece disponível pelo arquivo, inclusive quando só existe um par.
        for inicio, fim, _ in recentes:
            for indice in range(inicio + 1, fim):
                atual = resultado[indice]
                if atual.get("tool_call_id") in leituras:
                    continue
                texto = atual.get("content")
                if (isinstance(texto, str) and len(texto.encode("utf-8")) > 7200
                        and "Arquivo original:" not in texto[-230:]):
                    arquivo = arquivar([atual])
                    resultado[indice] = dict(atual, content=truncar_meio(texto, 1600) +
                        f"\nArquivo original: {arquivo}. Use contexto_recuperar para a saída completa.")

        if not antigos:
            return resultado
        tirar = {i for inicio, fim, _ in antigos for i in range(inicio, fim)}
        # Arquive a memória anterior junto para manter uma referência curta e
        # recuperável à cadeia inteira, sem acumular um resumo por rodada.
        tirar.update(i for i, msg in enumerate(resultado[:antigos[-1][1]])
                     if msg.get("role") == "assistant" and
                     str(msg.get("content") or "").startswith(_MARCADOR_TRILHA))
        anterior = [resultado[i] for i in sorted(tirar)]
        arquivo = arquivar(anterior)

        from tarefa_pendente import acoes
        linhas = []
        # Leituras do arquivo e atualizações do plano não são achados.
        for acao in reversed(acoes(anterior, limite=12)):
            if acao["ferramenta"] in LEITURAS_CONTEXTO or acao["ferramenta"] == "atualizar_plano":
                continue
            if len(linhas) == 5:
                break
            args = acao["argumentos"][:180]
            recibo = acao.get("resultado", "").replace("\n", " ")[:190]
            linhas.append(f"- {acao['ferramenta']} {args} — {recibo}")
        resumo = (
            f"{_MARCADOR_TRILHA}. Arquivo original: {arquivo}. "
            "Se faltar um detalhe necessário, busque somente esse detalhe no arquivo. "
            "Use as observações para avançar; não repita a investigação já feita.\n" + "\n".join(reversed(linhas))
        )
        saida = []
        for i, msg in enumerate(resultado):
            if i == antigos[0][0]:
                saida.append({"role": "assistant", "content": resumo})
            if i not in tirar:
                saida.append(msg)
        return saida
    except (OSError, ValueError, UnicodeError):
        return mensagens


def _recibos_do_executor(execucoes):
    from saida_ferramentas import truncar_meio
    from trabalho_codigo import e_verificacao

    recentes = {}
    marcos = {}
    for indice in range(len(execucoes) - 1, -1, -1):
        e = execucoes[indice]
        if e.repetida or e.escalonou or e.nome in LEITURAS_CONTEXTO | {"atualizar_plano"}:
            continue
        if len(recentes) < 6:
            recentes[indice] = e
        if not e.resultado.ok:
            continue
        if e.nome == "revisar_mudancas":
            marcos.setdefault("revisao", (indice, e))
        elif e.nome in {"perguntar_usuario_tarefa", "code_perguntar"}:
            marcos.setdefault("resposta_usuario", (indice, e))
        elif e.nome == "executar_terminal" and e_verificacao(e.argumentos.get("comando", "")):
            if (e.resultado.texto or "").startswith("Código de saída: 0\n"):
                marcos.setdefault("verificacao", (indice, e))
        elif e.resultado.mudou:
            marcos.setdefault("alteracao", (indice, e))
    recentes.update(marcos.values())
    return [{
        "ferramenta": e.nome,
        "argumentos": truncar_meio(json.dumps(e.argumentos, ensure_ascii=False, default=str), 100),
        "resultado": truncar_meio(e.resultado.texto or "", 160),
        "ok": e.resultado.ok,
        "mudou": e.resultado.mudou,
    } for _, e in sorted(recentes.items())]


def registro_para_revisao(mensagens, execucoes=(), retomada=()):
    """O verificador recebe fatos recentes, não a persona e logs brutos do agente."""
    from saida_ferramentas import truncar_meio
    from tarefa_pendente import MARKER as PENDENTE, acoes
    falas = [
        {"role": "user", "content": truncar_meio(m["content"], 750)}
        for m in mensagens
        if m.get("role") == "user" and isinstance(m.get("content"), str)
    ][-8:]
    contexto = [
        {"role": m["role"], "content": truncar_meio(m["content"], 750)}
        for m in mensagens[1:]
        if isinstance(m.get("content"), str) and m["content"].startswith(
            (PENDENTE, "CONTEXTO COMPACTADO DA CONVERSA", _MARCADOR_TRILHA))
    ][-3:]
    evidencias = _recibos_do_executor(execucoes) or acoes(mensagens, limite=10)
    if retomada:
        # Mantém ao menos a confirmação de ações distintas do trecho parado.
        por_ferramenta = {e["ferramenta"]: e for e in retomada
                          if e["situacao_anterior"] == "Concluída"}
        prioritarias = ("perguntar_usuario_tarefa", "code_perguntar", "aplicar_patch",
                        "editar_arquivo", "revisar_mudancas", "executar_terminal")
        historico = [por_ferramenta[nome] for nome in prioritarias if nome in por_ferramenta]
        if historico:
            contexto.append({"role": "tool", "content": json.dumps(historico, ensure_ascii=False)})
    if evidencias:
        contexto.append({"role": "tool", "content": json.dumps(evidencias, ensure_ascii=False)})
    return falas + contexto


def contexto_programacao(mensagens, ferramentas, modelo, saida, chave, arquivar, *,
                         pedido, ativo, execucoes=(), limite=None, progresso=None):
    """Recupera espaço com dados do executor, sem solicitar outro resumo ao modelo."""
    from contexto_chat import ContextoCheio, _boundaries, estimate, meter
    from saida_ferramentas import truncar_meio

    atual = meter(mensagens, ferramentas, modelo, saida, chave)
    alvo = min(atual["threshold"], atual["effective_limit"] - atual["reserved_output"])
    if limite is not None:
        alvo = min(alvo, limite)
    if atual["used"] <= alvo:
        return mensagens, atual

    inicio = next((i for i, msg in enumerate(mensagens)
                   if msg["role"] not in {"system", "developer"}), len(mensagens))
    base, historico = mensagens[:inicio], mensagens[inicio:]
    limites = set(_boundaries(historico))
    indices_fixos = {i for i, msg in enumerate(historico)
                     if msg is ativo or msg is pedido or msg.get("meta")}
    recibos = _recibos_do_executor(execucoes)
    reserva = 350 + estimate(recibos)
    tamanho_base = estimate(base) + estimate(ferramentas)
    escolhidos = set(indices_fixos)
    usados = tamanho_base + reserva + estimate([historico[i] for i in sorted(escolhidos)])

    # Seleciona os blocos mais recentes que cabem. Tool calls e resultados
    # permanecem juntos e a última orientação humana conserva a sua posição.
    cortes = sorted(limites | {0, len(historico)})
    for a, b in reversed(list(zip(cortes, cortes[1:]))):
        bloco = [i for i in range(a, b) if i not in indices_fixos]
        if not bloco:
            continue
        custo = estimate([historico[i] for i in bloco])
        if usados + custo <= alvo:
            escolhidos.update(bloco)
            usados += custo

    omitidas = [m for i, m in enumerate(historico) if i not in escolhidos]
    if not omitidas:
        raise ContextoCheio("O pedido e as instruções atuais ocupam a janela disponível.")
    mantidas = [m for i, m in enumerate(historico) if i in escolhidos]
    if tamanho_base + reserva + estimate(mantidas) > alvo:
        raise ContextoCheio("O pedido atual e seus anexos ocupam a janela disponível.")

    try:
        arquivo = arquivar(omitidas)
    except (OSError, ValueError, UnicodeError) as erro:
        if limite is None and atual["used"] + atual["reserved_output"] < atual["effective_limit"]:
            return mensagens, {**atual, "compactacao_adiada": True}
        raise ContextoCheio("O arquivo de contexto não pôde ser gravado.") from erro
    # Leva também as falas mais recentes que saíram da janela. São referência
    # de contexto, com acesso à íntegra e sem transformar falas antigas em ordens.
    falas = [truncar_meio(m["content"], 240) for m in omitidas
             if m.get("role") == "user" and isinstance(m.get("content"), str)][-3:]
    estado = {
        "role": "assistant",
        "content": f"{_MARCADOR_TRILHA}. Arquivo original: {arquivo}.\n"
                   "Use o pedido atual e os resultados confirmados. Consulte o arquivo "
                   "somente para recuperar um detalhe necessário à próxima ação.\n"
                   + json.dumps({"falas_arquivadas": falas, "recibos": recibos},
                                ensure_ascii=False),
    }
    compacto = base + [estado] + mantidas
    resultado = meter(compacto, ferramentas, modelo, saida, chave)
    if resultado["used"] >= atual["used"] or resultado["used"] > alvo:
        raise ContextoCheio("O contexto não coube após preservar a tarefa no arquivo local.")
    resultado.update(compacted=True, before=atual["used"], archive=arquivo)
    if progresso:
        progresso("compactacao", {"estado": "concluido",
                  "texto": "Contexto organizado. Continuando do último resultado.", **resultado})
    return compacto, resultado
