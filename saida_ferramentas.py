"""
saida_ferramentas.py — o que volta das ferramentas para o modelo.

Por que esse arquivo existe
───────────────────────────
Cada caminho cortava a saída do seu jeito: o terminal guardava só os primeiros
4000 caracteres de cada stream (o erro, que costuma estar no FIM, sumia), o
terminal remoto guardava os primeiros 16000, o agente visual fazia 4500+1500 e
o resto do laço não cortava nada — uma página lida inteira ia pro contexto e
ficava lá pagando token em todas as voltas seguintes.

O padrão aqui vem do Codex CLI (utils/string/src/truncate.rs e
utils/output-truncation): manter COMEÇO e FIM, marcar quanto saiu do meio e
dizer o tamanho original, para o modelo saber que não viu tudo. O corte é feito
ao gravar o resultado no histórico, não só na tela.

Também mora aqui a normalização dos pares chamada/resultado (Codex:
context_manager/normalize.rs): todo tool_call do assistente precisa de um
resultado, e resultado sem chamada não pode ir pro provedor. Sem isso, um laço
interrompido ou uma compactação que cortou no meio de um par devolve 400.
"""

from __future__ import annotations

import os
from typing import List, Optional, Sequence

# Aproximação do Codex: 4 bytes por token. Barata e boa o bastante para
# decidir corte; o número real vem do provedor.
BYTES_POR_TOKEN = 4

# Teto padrão de uma saída de ferramenta no histórico. O Codex usa 10k; aqui é
# um pouco menor porque a mesma conversa alimenta a voz, em que cada token a
# mais no contexto é latência antes da primeira frase.
LIMITE_TOKENS = int(os.getenv("EMILY_LIMITE_SAIDA_TOKENS", "8000"))

# Variáveis que deixam a saída de comando limpa para um modelo ler: sem cor,
# sem paginador esperando tecla, sem barra de progresso redesenhando a linha.
# Mesmo conjunto do Codex (unified_exec/process_manager.rs::UNIFIED_EXEC_ENV),
# menos a troca de idioma: o Vitor lê as mensagens em português.
ENV_LIMPO = {
    "NO_COLOR": "1",
    "TERM": "dumb",
    "PAGER": "cat",
    "GIT_PAGER": "cat",
    "GH_PAGER": "cat",
    "SYSTEMD_PAGER": "cat",
    "GIT_TERMINAL_PROMPT": "0",
    # Testes rodados pela Emily não deixam __pycache__ espalhado no projeto.
    "PYTHONDONTWRITEBYTECODE": "1",
}


def ambiente_limpo(base: Optional[dict] = None) -> dict:
    """Cópia do ambiente com as variáveis de saída limpa aplicadas."""
    env = dict(os.environ if base is None else base)
    env.update(ENV_LIMPO)
    return env


def tokens_aproximados(texto: str) -> int:
    return (len((texto or "").encode("utf-8")) + BYTES_POR_TOKEN - 1) // BYTES_POR_TOKEN


def _cortar_bytes(dados: bytes, inicio: int, fim: int) -> str:
    """Decodifica um trecho sem quebrar caractere multibyte nas pontas."""
    return dados[inicio:fim].decode("utf-8", errors="ignore")


def truncar_meio(texto: str, limite_tokens: int = LIMITE_TOKENS) -> str:
    """
    Mantém começo e fim, corta o meio e avisa.

    Devolve o texto intacto quando cabe. Quando não cabe, o formato é:

        Aviso: saída truncada (tokens originais: N, linhas: L)
        <começo>
        …X tokens cortados…
        <fim>
    """
    texto = texto or ""
    dados = texto.encode("utf-8")
    limite_bytes = max(0, int(limite_tokens)) * BYTES_POR_TOKEN
    if len(dados) <= limite_bytes:
        return texto
    metade = limite_bytes // 2
    cabeca = _cortar_bytes(dados, 0, metade)
    cauda = _cortar_bytes(dados, len(dados) - metade, len(dados))
    cortados = (len(dados) - 2 * metade + BYTES_POR_TOKEN - 1) // BYTES_POR_TOKEN
    linhas = texto.count("\n") + 1
    return (f"Aviso: saída truncada (tokens originais: {tokens_aproximados(texto)}, "
            f"linhas: {linhas})\n{cabeca}\n…{cortados} tokens cortados…\n{cauda}")


class CabecaCauda:
    """
    Buffer de saída de processo com memória limitada: metade começo, metade fim.

    Para comando que imprime sem parar (build, download, log). Guardar tudo
    estoura a memória; guardar só o começo perde o erro final. Mesmo desenho do
    HeadTailBuffer do Codex.
    """

    def __init__(self, limite_bytes: int = 1 << 20):
        self.limite = max(2, int(limite_bytes))
        self._cabeca = bytearray()
        self._cauda = bytearray()
        self.omitidos = 0

    def escrever(self, dados: bytes) -> None:
        if not dados:
            return
        metade = self.limite // 2
        falta_cabeca = metade - len(self._cabeca)
        if falta_cabeca > 0:
            self._cabeca += dados[:falta_cabeca]
            dados = dados[falta_cabeca:]
        if not dados:
            return
        self._cauda += dados
        excesso = len(self._cauda) - (self.limite - metade)
        if excesso > 0:
            del self._cauda[:excesso]
            self.omitidos += excesso

    def __len__(self) -> int:
        return len(self._cabeca) + len(self._cauda)

    def texto(self) -> str:
        cabeca = bytes(self._cabeca).decode("utf-8", errors="replace")
        cauda = bytes(self._cauda).decode("utf-8", errors="ignore")
        if not self.omitidos:
            return cabeca + cauda
        return f"{cabeca}\n… {self.omitidos} bytes omitidos …\n{cauda}"


def formatar_comando(stdout: str, stderr: str, codigo: Optional[int],
                     segundos: float, limite_tokens: int = LIMITE_TOKENS) -> str:
    """
    Resultado de comando no formato fixo que o modelo aprende a ler.

        Código de saída: 0
        Tempo: 1.25 s
        Saída:
        ...

    O stderr vem separado por uma linha, depois do stdout. O orçamento é do
    conjunto, não de cada stream: stdout vazio não desperdiça a metade dele.
    """
    stdout = (stdout or "").strip()
    stderr = (stderr or "").strip()
    corpo = stdout
    if stderr:
        corpo = (corpo + "\n--- erros ---\n" + stderr) if corpo else stderr
    if not corpo:
        corpo = "(o comando terminou sem imprimir nada)"
    cabecalho = []
    if codigo is not None:
        cabecalho.append(f"Código de saída: {codigo}")
    cabecalho.append(f"Tempo: {max(0.0, segundos):.2f} s")
    reserva = tokens_aproximados("\n".join(cabecalho)) + 8
    corpo = truncar_meio(corpo, max(256, limite_tokens - reserva))
    return "\n".join(cabecalho) + "\nSaída:\n" + corpo


def _encolher_json(valor, limite_bytes: int):
    """Corta as strings grandes de um JSON até ele caber, preservando a estrutura."""
    import json

    def tamanho(v):
        return len(json.dumps(v, ensure_ascii=False).encode("utf-8"))

    for _ in range(12):
        excesso = tamanho(valor) - limite_bytes
        if excesso <= 0:
            return valor
        # A maior string folha paga o excesso (mais uma folga pro aviso).
        caminho, maior = None, ""
        pilha = [((), valor)]
        while pilha:
            rota, atual = pilha.pop()
            if isinstance(atual, dict):
                pilha.extend((rota + (k,), v) for k, v in atual.items())
            elif isinstance(atual, list):
                pilha.extend((rota + (i,), v) for i, v in enumerate(atual))
            elif isinstance(atual, str) and len(atual) > len(maior):
                caminho, maior = rota, atual
        if caminho is None or len(maior) < 512:
            return None
        alvo = max(256, len(maior.encode("utf-8")) - excesso - 256)
        novo = truncar_meio(maior, alvo // BYTES_POR_TOKEN)
        if not caminho:
            return novo
        pai = valor
        for chave in caminho[:-1]:
            pai = pai[chave]
        pai[caminho[-1]] = novo
    return valor if tamanho(valor) <= limite_bytes else None


def limitar_resultado(texto: str, limite_tokens: int = LIMITE_TOKENS) -> str:
    """
    Teto de um resultado de ferramenta antes de entrar no histórico.

    Resultado em JSON (status de trabalho, publicação, nuvem) continua sendo
    JSON válido: o corte vai dentro da maior string, não no meio da estrutura —
    quem lê o JSON depois (contexto_ferramentas, a interface) segue funcionando.
    """
    texto = texto if isinstance(texto, str) else str(texto or "")
    limite_bytes = max(1, int(limite_tokens)) * BYTES_POR_TOKEN
    if len(texto.encode("utf-8")) <= limite_bytes:
        return texto
    inicio = texto.lstrip()[:1]
    if inicio in ("{", "["):
        import json
        try:
            dados = json.loads(texto)
        except ValueError:
            dados = None
        if dados is not None:
            menor = _encolher_json(dados, limite_bytes)
            if menor is not None:
                return menor if isinstance(menor, str) else json.dumps(menor, ensure_ascii=False)
    return truncar_meio(texto, limite_tokens)


# ═════════════════════════════════════════════════════════════════
# PARES CHAMADA / RESULTADO
# ═════════════════════════════════════════════════════════════════

RESULTADO_ABORTADO = ("abortado: esta ferramenta não devolveu resultado (o turno foi "
                      "interrompido ou o registro foi cortado). Ela pode ter executado "
                      "em parte; confira o estado antes de repetir.")


def normalizar_pares(mensagens: Sequence[dict]) -> List[dict]:
    """
    Garante que o histórico enviado ao provedor tenha pares válidos.

    - tool_call sem resultado ganha um resultado sintético "abortado", logo
      depois dos resultados que existem daquele turno;
    - resultado ('tool') cujo id não foi pedido por nenhum assistente anterior
      é removido.

    Não toca em nada quando o histórico já está certo (o caso comum), para não
    mudar os bytes do prefixo à toa.
    """
    saida: List[dict] = []
    pendentes: List[str] = []   # ids pedidos pelo último assistente, sem resultado ainda
    pedidos: set = set()
    mudou = False

    def fechar_pendentes():
        nonlocal mudou
        for ident in pendentes:
            saida.append({"role": "tool", "tool_call_id": ident,
                          "content": RESULTADO_ABORTADO})
            mudou = True
        pendentes.clear()

    for msg in mensagens or []:
        if not isinstance(msg, dict):
            saida.append(msg)
            continue
        papel = msg.get("role")
        if papel == "tool":
            ident = msg.get("tool_call_id")
            if ident in pendentes:
                pendentes.remove(ident)
                saida.append(msg)
            elif ident in pedidos:
                # Resultado duplicado do mesmo id: o provedor recusa o segundo.
                mudou = True
            else:
                mudou = True  # órfão
            continue
        # Qualquer outra mensagem fecha o bloco de resultados do assistente anterior.
        fechar_pendentes()
        saida.append(msg)
        if papel == "assistant":
            for chamada in msg.get("tool_calls") or []:
                ident = (chamada or {}).get("id")
                if ident and ident not in pedidos:
                    pedidos.add(ident)
                    pendentes.append(ident)
    fechar_pendentes()
    return saida if mudou else list(mensagens or [])
