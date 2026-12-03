"""Evita retransmitir logs idênticos sem cortar evidência nova ou estado atual."""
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
            if prior and prior[0]==output:
                job['saida']=''
                job['saida_inalterada']=True
                job['saida_referencia_tool_call_id']=prior[1]
                msg=dict(msg,content=json.dumps(data,ensure_ascii=False))
            else: cache[key]=(output,msg.get('tool_call_id',''))
        result.append(msg)
    return result



def arquivar_resultados_antigos(mensagens, raiz, arquivar):
    """Preserva resultados recentes e substitui só a parte volumosa dos antigos."""
    indices = [i for i, msg in enumerate(mensagens) if msg.get("role") == "tool"]
    lotes = [i for i, msg in enumerate(mensagens)
             if msg.get("role") == "assistant" and msg.get("tool_calls")]
    limite = lotes[-2] if len(lotes) >= 2 else 0
    candidatos = []
    for i in indices[:-8]:
        if i >= limite:
            break
        msg = mensagens[i]
        texto = msg.get("content")
        if isinstance(texto, str) and len(texto) > 16000:
            candidatos.append((i, msg, texto))
    # Agrupa reduções grandes para evitar invalidar o prefixo em cada volta.
    if sum(len(texto) - 8200 for _, _, texto in candidatos) < 64000:
        return mensagens

    resultado = list(mensagens)
    for i, msg, texto in candidatos:
        try:
            arquivo = arquivar([msg])
            if not (raiz / (arquivo + ".json")).is_file():
                continue
        except OSError:
            continue
        retorno = (
            texto[:6000]
            + f"\n\n[Resultado anterior abreviado. Arquivo original: {arquivo}. "
              "Para consultar o conteúdo exato, use contexto_recuperar com esse arquivo.]\n\n"
            + texto[-2000:]
        )
        resultado[i] = {**msg, "content": retorno}
    return resultado
