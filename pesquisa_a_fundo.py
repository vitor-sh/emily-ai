"""
pesquisa_a_fundo.py — pesquisa em várias rodadas com conferência por afirmação.

Por que esse arquivo existe
───────────────────────────
A pesquisa comum (pesquisa.py) faz UMA passada: busca, junta trechos e entrega.
Os modos "deep research" dos sites grandes fazem outra coisa, e é isso que este
módulo copia, adaptado ao bolso da Emily:

  1. PLANO       o modelo quebra a pergunta em 3–5 perguntas que precisam de
                 resposta e escreve uma consulta de busca pra cada.
  2. RODADAS     para cada pergunta ainda aberta: busca (Brave + grátis),
                 lê a página INTEIRA das melhores fontes (não só o trecho),
                 e o modelo extrai AFIRMAÇÕES curtas, cada uma com a citação
                 literal do trecho que a sustenta.
  3. LACUNAS     o modelo olha o que já foi apurado e diz o que falta; só
                 essas lacunas viram busca na rodada seguinte (no máximo 3).
  4. CONFERÊNCIA cada afirmação é checada contra o texto da fonte: a citação
                 tem que estar mesmo na página (checagem de string, sem LLM),
                 e fontes independentes que dizem o mesmo somam confiança.
                 Afirmação sem citação real é descartada.
  5. RELATÓRIO   o que volta pro modelo da conversa são as afirmações
                 conferidas, com grau de confiança, fontes e datas, mais as
                 divergências e o que ficou sem resposta.

Custo
─────
  - Brave: teto de BRAVE_TETO chamadas pela pesquisa inteira (padrão 12).
  - Modelo: rota 'code_revisor' (Haiku) para plano, extração e lacunas, que é
    trabalho mecânico. Cada etapa tem teto de tokens.
  - Só roda quando pedido explicitamente (profundidade 'a_fundo'): a
    pesquisa comum continua igual e barata.
"""

from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

import pesquisa as p

ROTA = "code_revisor"          # modelo rápido e barato para as etapas mecânicas
MAX_RODADAS = 3
MAX_PERGUNTAS = 5
PAGINAS_POR_RODADA = 6
CHARS_POR_PAGINA = 12000       # página inteira, não o trecho de 1.300 da comum
BRAVE_TETO = 12
TEMPO_MAXIMO_S = 150


def _log(msg: str) -> None:
    print(f"[PESQUISA-FUNDO] {msg}")


# ═════════════════════════════════════════════════════════════════
# MODELO
# ═════════════════════════════════════════════════════════════════

def _json(texto: str):
    """Primeiro objeto/lista JSON da resposta (o modelo às vezes põe texto em volta)."""
    texto = texto or ""
    for abre, fecha in (("{", "}"), ("[", "]")):
        i, j = texto.find(abre), texto.rfind(fecha)
        if i != -1 and j > i:
            try:
                return json.loads(texto[i:j + 1])
            except ValueError:
                continue
    return None


def _perguntar(sistema: str, usuario: str, max_tokens: int = 1500):
    import llm
    try:
        r = llm.chamar([{"role": "system", "content": sistema},
                        {"role": "user", "content": usuario}],
                       rota_nome=ROTA, max_tokens=max_tokens, stream=False)
    except Exception as e:  # noqa: BLE001 - etapa falhou, quem chama segue com o que tem
        _log(f"modelo falhou: {e}")
        return None
    return _json(r if isinstance(r, str) else "".join(r))


_PLANO = """Você planeja uma pesquisa na internet. Hoje é {hoje}.
Quebre o pedido em 2 a {n} PERGUNTAS objetivas que, respondidas, resolvem o
pedido inteiro (inclua a mais óbvia). Em cada pergunta e consulta, nomeie o
assunto EXATO do jeito mais comum, para não misturar homônimos: time de futebol
é o masculino profissional a menos que o pedido diga outro ("Cruzeiro futebol
masculino Brasileirão", não só "Cruzeiro"); produto com o modelo completo. Para cada uma, escreva uma consulta de
busca curta e boa (palavras-chave, não frase), no idioma em que a melhor fonte
provavelmente está. Marque "atual": true se a resposta muda com o tempo.
Responda SÓ com JSON:
{{"perguntas":[{{"pergunta":"...","consulta":"...","atual":true}}]}}"""

_EXTRAIR = """Você extrai fatos de páginas da web para uma pesquisa. Hoje é {hoje}.
Perguntas da pesquisa:
{perguntas}

Para cada página abaixo, extraia as afirmações que ajudam a responder alguma
pergunta. Regras:
- Afirmação curta e autossuficiente (com o sujeito: "A RTX 5090 custa R$ 15.999
  na Kabum", não "custa R$ 15.999").
- A afirmação diz SÓ o que o trecho diz. Não acrescente data, mês, ano, lugar,
  loja ou número que não esteja no trecho (se a página é de junho e o trecho não
  diz o mês, não escreva "em outubro").
- "citacao": copie LITERALMENTE, sem mudar nada, um trecho de 5 a 30 palavras
  da página que sustenta a afirmação. Se não houver trecho literal, NÃO inclua
  a afirmação.
- "pergunta": o número da pergunta que ela responde.
- "data_evento": se o fato é um evento com data (jogo, lançamento, anúncio,
  promoção) E o trecho diz a data, escreva AAAA-MM-DD. Senão, deixe "".
- Não invente nada que não esteja na página. Ignore propaganda e comentários.
- Se a página fala de OUTRA coisa com o mesmo nome (time feminino, sub-20,
  outro modelo, outra cidade) e a pergunta não pediu isso, não extraia.
- No máximo 6 afirmações por página.
Responda SÓ com JSON:
{{"afirmacoes":[{{"fonte":N,"pergunta":N,"afirmacao":"...","citacao":"...","data_evento":""}}]}}"""

_LACUNAS = """Você revisa uma pesquisa em andamento. Hoje é {hoje}.
Pedido original: {pedido}

Perguntas e o que já foi apurado (com quantas fontes independentes):
{estado}

Diga o que AINDA falta para responder o pedido com segurança. Conta como
lacuna SÓ: pergunta sem resposta; números que se contradizem entre fontes;
fato que muda com o tempo cuja fonte mais recente é antiga (mais de 2 semanas
quando é preço, placar, agenda ou notícia). NÃO é lacuna pedir "mais uma
confirmação" de algo que já tem 2+ fontes concordando. Para cada lacuna, uma consulta de busca diferente
das já feitas ({feitas}). Se já está suficiente, devolva lista vazia.
No máximo 3 lacunas. Responda SÓ com JSON:
{{"lacunas":[{{"pergunta":N,"motivo":"...","consulta":"..."}}]}}"""


# ═════════════════════════════════════════════════════════════════
# ESTADO
# ═════════════════════════════════════════════════════════════════

@dataclass
class Afirmacao:
    texto: str
    pergunta: int
    citacoes: List[dict] = field(default_factory=list)  # {url, dominio, citacao, data}
    data_evento: str = ""   # quando o fato aconteceu (≠ data da página)

    @property
    def dominios(self) -> set:
        return {c["dominio"] for c in self.citacoes}


@dataclass
class Estado:
    pedido: str
    perguntas: List[dict] = field(default_factory=list)
    afirmacoes: List[Afirmacao] = field(default_factory=list)
    fontes: Dict[str, dict] = field(default_factory=dict)     # url -> fonte (com texto da página)
    lidas: set = field(default_factory=set)
    consultas: List[str] = field(default_factory=list)
    rodadas: int = 0
    descartadas: int = 0
    avisos: List[str] = field(default_factory=list)
    extras: List[str] = field(default_factory=list)


# ═════════════════════════════════════════════════════════════════
# CONFERÊNCIA (sem LLM)
# ═════════════════════════════════════════════════════════════════

def _normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFKD", (texto or "").casefold())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[“”\"'‘’`´]", "", t)
    return re.sub(r"[^\w%$€]+", " ", t).strip()


_NUMERO = re.compile(r"\d+(?:[.,]\d+)*")


def citacao_confere(citacao: str, texto_pagina: str) -> bool:
    """
    A citação está mesmo na página? Compara sem acento, caixa e pontuação.

    Três regras, da mais forte para a mais tolerante:
      1. a citação inteira aparece na página;
      2. 80% das janelas de 6 palavras aparecem (o modelo juntou duas frases);
      3. as palavras aparecem NA ORDEM dentro de um trecho curto da página,
         com até 15% faltando (o modelo colou um rótulo como "Preço" que na
         página fica numa célula ao lado).
    Em todas, TODO número da citação tem que existir na página: é o número
    inventado que transforma uma citação em alucinação.
    Citação com menos de 4 palavras nunca confirma nada.
    """
    c = _normalizar(citacao)
    palavras = c.split()
    if len(palavras) < 4:
        return False
    pagina = _normalizar(texto_pagina)
    numeros_pagina = set(_NUMERO.findall(pagina))
    if any(n not in numeros_pagina for n in _NUMERO.findall(c)):
        return False
    if c in pagina:
        return True
    if len(palavras) >= 10:
        janelas = [" ".join(palavras[i:i + 6]) for i in range(len(palavras) - 5)]
        if sum(1 for j in janelas if j in pagina) / len(janelas) >= 0.8:
            return True
    return _em_ordem(palavras, pagina.split())


def _em_ordem(palavras: List[str], pagina: List[str]) -> bool:
    """As palavras da citação aparecem em ordem num trecho de até 2x o tamanho dela."""
    janela = max(12, 2 * len(palavras))
    minimo = max(4, int(len(palavras) * 0.85 + 0.999))
    primeiras = {i for i, w in enumerate(pagina) if w == palavras[0]} | \
                {i for i, w in enumerate(pagina) if len(palavras) > 1 and w == palavras[1]}
    for inicio in sorted(primeiras):
        achadas, j = 0, inicio
        fim = min(len(pagina), inicio + janela)
        for w in palavras:
            k = j
            while k < fim and pagina[k] != w:
                k += 1
            if k < fim:
                achadas += 1
                j = k + 1
        if achadas >= minimo:
            return True
    return False


_MESES = {"janeiro": "1", "fevereiro": "2", "marco": "3", "abril": "4", "maio": "5",
          "junho": "6", "julho": "7", "agosto": "8", "setembro": "9", "outubro": "10",
          "novembro": "11", "dezembro": "12", "jan": "1", "fev": "2", "mar": "3", "abr": "4",
          "jun": "6", "jul": "7", "ago": "8", "set": "9", "out": "10", "nov": "11", "dez": "12"}


def _numeros(texto: str, meses: bool = True) -> set:
    """
    Os números que importam numa afirmação, normalizados.

    "4×2", "4 a 2" e "4-2" viram {4, 2}; "12/10" e "12 de outubro" viram
    {12, 10}; "R$ 15.999" e "R$ 15999" viram {15999}. Ano solto (2026) fica
    de fora: uma fonte escreve o ano e a outra não, e isso não muda o fato.
    """
    t = _normalizar(texto)
    saida = set()
    for n in re.findall(r"\d+(?:[.,]\d{3})+(?:,\d+)?|\d+(?:,\d+)?", t):
        n = re.sub(r"[.,](?=\d{3}\b)", "", n).replace(",", ".")
        if re.fullmatch(r"(?:19|20)\d{2}", n):
            continue
        saida.add(n.rstrip("0").rstrip(".") if "." in n else n.lstrip("0") or "0")
    if meses:
        for palavra in t.split():
            if palavra in _MESES and len(palavra) > 3:
                saida.add(_MESES[palavra])
    return saida


def _palavras(texto: str) -> set:
    return {w[:6] for w in _normalizar(texto).split() if len(w) > 3 and not w[0].isdigit()}


def _parecidas(a: str, b: str) -> float:
    pa, pb = _palavras(a), _palavras(b)
    if not pa or not pb:
        return 0.0
    return len(pa & pb) / min(len(pa), len(pb))


def _mesma_afirmacao(a: str, b: str) -> bool:
    """
    Duas afirmações dizem o mesmo fato?

    Falam do mesmo assunto (palavras em comum) e os números são compatíveis:
    iguais, ou os de uma estão todos contidos na outra ("derrota por 4 a 2" e
    "derrota por 4-2 no dia 12/10" são o mesmo fato, a segunda com mais dado).
    """
    na, nb = _numeros(a), _numeros(b)
    if na != nb and not (na and nb and (na <= nb or nb <= na)):
        return False
    if not na and not nb:
        return _parecidas(a, b) >= 0.75
    # Dois ou mais números batendo ("4 a 2", "18/10 16h") já identificam o
    # fato; aí basta pouca palavra em comum ("derrotou" × "perdeu").
    return _parecidas(a, b) >= (0.34 if len(na & nb) >= 2 else 0.5)


def _registrar_afirmacao(estado: Estado, texto: str, pergunta: int, citacao: dict,
                        data_evento: str = "") -> None:
    for a in estado.afirmacoes:
        if a.pergunta == pergunta and _mesma_afirmacao(a.texto, texto):
            if citacao["url"] not in {c["url"] for c in a.citacoes}:
                a.citacoes.append(citacao)
            # Fica a versão com mais dado ("4 a 2 no dia 12/10" > "4 a 2").
            if len(_numeros(texto)) > len(_numeros(a.texto)):
                a.texto = texto
            if data_evento and not a.data_evento:
                a.data_evento = data_evento
            return
    estado.afirmacoes.append(Afirmacao(texto, pergunta, [citacao], data_evento))


def _data_evento_valida(valor, citacao: str, data_pagina: str) -> str:
    """AAAA-MM-DD só se o dia e o mês estão no trecho citado (ou o mês é o da página)."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(valor or "").strip())
    if not m:
        return ""
    dia, mes = m.group(3).lstrip("0"), m.group(2).lstrip("0")
    nums = _numeros(citacao)
    mes_pagina = data_pagina[5:7].lstrip("0") if re.match(r"\d{4}-\d{2}", data_pagina or "") else ""
    if dia in nums and (mes in nums or mes == mes_pagina):
        return m.group(0)
    return ""


def _conflitos(estado: Estado) -> List[tuple]:
    """
    Afirmações do mesmo assunto com números INCOMPATÍVEIS (nenhum contém o
    outro): R$ 22.000 × R$ 70.000, dia 14 × dia 23. Variação de escrita do
    mesmo fato não é conflito.
    """
    saida = []
    por_pergunta: Dict[int, List[Afirmacao]] = {}
    for a in estado.afirmacoes:
        por_pergunta.setdefault(a.pergunta, []).append(a)
    for lista in por_pergunta.values():
        for i, a in enumerate(lista):
            for b in lista[i + 1:]:
                na, nb = _numeros(a.texto), _numeros(b.texto)
                if not na or not nb or na <= nb or nb <= na:
                    continue
                if _parecidas(a.texto, b.texto) >= 0.6:
                    saida.append((a, b))
    return saida[:6]


def confianca(a: Afirmacao) -> str:
    n = len(a.dominios)
    if n >= 3:
        return "alta"
    if n == 2:
        return "média"
    return "baixa (uma fonte)"


# ═════════════════════════════════════════════════════════════════
# ETAPAS
# ═════════════════════════════════════════════════════════════════

def _hoje() -> str:
    return time.strftime("%d/%m/%Y")


def planejar(pedido: str) -> List[dict]:
    plano = _perguntar(_PLANO.format(hoje=_hoje(), n=MAX_PERGUNTAS), pedido, 700)
    perguntas = []
    for item in (plano or {}).get("perguntas", [])[:MAX_PERGUNTAS]:
        if isinstance(item, dict) and str(item.get("consulta") or "").strip():
            perguntas.append({"pergunta": str(item.get("pergunta") or item["consulta"]).strip(),
                              "consulta": str(item["consulta"]).strip()[:200],
                              "atual": bool(item.get("atual"))})
    if not perguntas:
        # Sem plano (modelo falhou): a própria pergunta vira a única linha.
        perguntas = [{"pergunta": pedido, "consulta": p._extrair_query(pedido), "atual": True}]
    return perguntas


def buscar(estado: Estado, consulta: str, atual: bool) -> List[dict]:
    """Brave (web + contexto) e grátis para uma consulta. Devolve fontes novas."""
    fontes: Dict[str, dict] = {}
    perfil = p._perfil_pesquisa("normal")
    if consulta in estado.consultas:
        return []
    estado.consultas.append(consulta)
    if p.BRAVE_API_KEY and p._brave_disponivel_no_turno():
        p._consultar_contexto_brave(consulta, perfil, fontes)
    if atual and p.BRAVE_API_KEY and p._brave_disponivel_no_turno():
        # Fato que muda: uma busca web recente além do contexto. Fato estável
        # (especificação, história) se resolve só com o contexto + grátis.
        p._consultar_web_brave(consulta, 0, fontes, freshness="pm")
    import fontes_extras as fx
    foco = p.detectar_foco(consulta)
    tarefas = p._tarefas_gratis(consulta, {**perfil, "nome": "profunda"}, foco)
    tarefas.pop("hacker_news", None)
    if foco != "youtube":
        # Busca no YouTube leva ~8 s; só entra quando o assunto é vídeo.
        tarefas.pop("youtube", None)
    coletado = fx.coletar(tarefas, prazo_s=12)
    if coletado.get("tendencias"):
        estado.extras.append("EM ALTA NO GOOGLE (BR):\n" + "\n".join(
            f"- {t['titulo']}: {t['conteudo']}" for t in coletado["tendencias"][:12]))
    for nome, itens in coletado.items():
        if nome in ("tendencias", "mais_vistas"):
            continue
        for item in itens:
            p._adicionar_fonte(fontes, url=item["url"], titulo=item["titulo"],
                               conteudo=item["conteudo"], origem=item["origem"],
                               data=item.get("data", ""))
    novas = [f for url, f in fontes.items() if url not in estado.fontes]
    for f in novas:
        estado.fontes[f["url"]] = f
    return novas


def _escolher_para_ler(estado: Estado, candidatas: List[dict], termos: str) -> List[dict]:
    """As melhores fontes ainda não lidas, uma por site, priorizando oficial/recente."""
    lista = [f for f in candidatas if f["url"] not in estado.lidas]
    chaves = p._termos_da_consulta(termos)
    lista.sort(key=lambda f: (p._relevancia_fonte(f, chaves), bool(f.get("data")),
                              len(f.get("conteudo", ""))), reverse=True)
    escolhidas, dominios = [], set()
    for f in lista:
        d = p._dominio(f["url"])
        # Vídeo e Wikipédia não precisam de leitura HTTP: o conteúdo já veio inteiro.
        if d in dominios:
            continue
        escolhidas.append(f)
        dominios.add(d)
        if len(escolhidas) >= PAGINAS_POR_RODADA:
            break
    return escolhidas


def ler(fontes: List[dict]) -> List[dict]:
    """Página inteira por HTTP quando dá; senão, o trecho que a busca já trouxe."""
    def uma(f):
        texto = f.get("conteudo", "")
        origens = " ".join(f.get("origens") or [])
        if not any(o in origens for o in ("YouTube", "Wikipédia", "Trends", "Hacker News")):
            pagina = p._extrair_conteudo_pagina(f["url"], limite=CHARS_POR_PAGINA)
            if pagina and len(pagina) > len(texto):
                texto = pagina
        return {**f, "texto_lido": texto}
    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(uma, fontes))


def extrair(estado: Estado, lidas: List[dict]) -> int:
    """
    Afirmações com citação literal; só as que conferem com a página entram.

    Uma chamada por página, em paralelo: juntar 6 páginas inteiras num pedido
    só estourava a resposta do modelo e o JSON vinha cortado (medido em
    17/10: rodada inteira com 0 afirmações). Por página, cada resposta é
    pequena e uma página ruim não derruba as outras.
    """
    if not lidas:
        return 0
    perguntas = "\n".join(f"{i + 1}. {q['pergunta']}" for i, q in enumerate(estado.perguntas))
    sistema = _EXTRAIR.format(hoje=_hoje(), perguntas=perguntas)

    def uma(par):
        i, f = par
        bloco = (f"=== FONTE {i}: {f['titulo']} ({p._dominio(f['url'])}"
                 + (f", {f['data']}" if f.get("data") else "") + ") ===\n"
                 + f["texto_lido"][:CHARS_POR_PAGINA])
        r = _perguntar(sistema, bloco, max_tokens=1400)
        itens = (r or {}).get("afirmacoes", []) if isinstance(r, dict) else []
        for item in itens:
            if isinstance(item, dict):
                item["fonte"] = i   # uma página por chamada: a fonte é esta
        return itens

    with ThreadPoolExecutor(max_workers=min(6, len(lidas))) as pool:
        respostas = [item for lista in pool.map(uma, enumerate(lidas, 1)) for item in lista]
    aceitas = 0
    for item in respostas:
        try:
            fonte = lidas[int(item["fonte"]) - 1]
            pergunta = int(item.get("pergunta") or 1)
            texto = str(item["afirmacao"]).strip()
            citacao = str(item["citacao"]).strip()
        except (KeyError, ValueError, TypeError, IndexError):
            continue
        if not texto or not (1 <= pergunta <= len(estado.perguntas)):
            continue
        if not citacao_confere(citacao, fonte["texto_lido"]):
            estado.descartadas += 1
            continue
        # O número/mês da afirmação tem que estar no trecho citado (ou ser o
        # mês da própria página): é assim que "em outubro" entrava num texto
        # de junho que não dizia o mês.
        # Números do sujeito que vêm da pergunta (o "5090" de "RTX 5090") são
        # permitidos; MESES da pergunta não, porque é exatamente assim que
        # um "em outubro" sem base entrava.
        data_fonte = str(fonte.get("data") or "")
        extras = {data_fonte[5:7].lstrip("0")} if re.match(r"\d{4}-\d{2}", data_fonte) else set()
        extras |= _numeros(estado.perguntas[pergunta - 1]["pergunta"] + " " + estado.pedido, meses=False)
        if not _numeros(texto) <= (_numeros(citacao) | extras):
            estado.descartadas += 1
            continue
        _registrar_afirmacao(estado, texto, pergunta, {
            "url": fonte["url"], "dominio": p._dominio(fonte["url"]),
            "citacao": citacao[:300], "data": fonte.get("data", ""), "titulo": fonte["titulo"]},
            _data_evento_valida(item.get("data_evento"), citacao, data_fonte))
        aceitas += 1
    for f in lidas:
        estado.lidas.add(f["url"])
    return aceitas


def lacunas(estado: Estado) -> List[dict]:
    linhas = []
    for i, q in enumerate(estado.perguntas, 1):
        achados = [a for a in estado.afirmacoes if a.pergunta == i]
        linhas.append(f"{i}. {q['pergunta']}")
        if not achados:
            linhas.append("   (nada apurado ainda)")
        for a in sorted(achados, key=lambda a: -len(a.dominios))[:5]:
            linhas.append(f"   - {a.texto} [{len(a.dominios)} fonte(s)]")
    resposta = _perguntar(_LACUNAS.format(hoje=_hoje(), pedido=estado.pedido,
                                          estado="\n".join(linhas),
                                          feitas=" | ".join(estado.consultas[-12:])),
                          "Liste as lacunas.", max_tokens=600)
    saida = []
    for item in (resposta or {}).get("lacunas", [])[:3]:
        consulta = str((item or {}).get("consulta") or "").strip()
        if consulta and consulta not in estado.consultas:
            try:
                pergunta = int(item.get("pergunta") or 1)
            except (TypeError, ValueError):
                pergunta = 1
            saida.append({"pergunta": pergunta, "consulta": consulta[:200],
                          "motivo": str(item.get("motivo") or "")[:160]})
    return saida


# ═════════════════════════════════════════════════════════════════
# RELATÓRIO
# ═════════════════════════════════════════════════════════════════

def _pergunta_temporal(texto: str) -> str:
    t = _normalizar(texto)
    if re.search(r"\b(ultim\w*|mais recente|mais nov\w*|acabou de)\b", t):
        return "ultimo"
    if re.search(r"\b(proxim\w*|quando (?:e|sera|vai)|vai acontecer|agenda)\b", t):
        return "proximo"
    return ""


_SOCIAIS = {"facebook.com", "reddit.com", "x.com", "twitter.com", "instagram.com",
            "tiktok.com", "youtube.com", "quora.com"}


def _data_recente(a: Afirmacao) -> str:
    datas = [c["data"] for c in a.citacoes if re.match(r"\d{4}-\d{2}-\d{2}", str(c.get("data") or ""))]
    return max(datas, default="")


def _dias_entre(a: str, b: str) -> int:
    from datetime import date
    try:
        return abs((date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days)
    except ValueError:
        return 0


def relatorio(estado: Estado, segundos: float, pagas: int) -> str:
    total_fontes = len({c["url"] for a in estado.afirmacoes for c in a.citacoes})
    sites = len({c["dominio"] for a in estado.afirmacoes for c in a.citacoes})
    linhas = [
        "PESQUISA WEB INVISÍVEL — profundidade a fundo (várias rodadas, conferida)",
        f"Pergunta pesquisada: {estado.pedido}",
        (f"Cobertura: {len(estado.afirmacoes)} afirmações conferidas em {total_fontes} fontes "
         f"de {sites} sites · {len(estado.lidas)} páginas lidas inteiras · "
         f"{estado.rodadas} rodada(s) · {segundos:.0f}s · chamadas pagas: {pagas}"),
        f"Afirmações descartadas por não baterem com a página: {estado.descartadas}",
        "Consultas executadas: " + " | ".join(estado.consultas),
        "",
        "COMO USAR: cada afirmação abaixo foi conferida — a citação existe na página "
        "da fonte. Confiança alta = 3+ sites independentes; média = 2; baixa = 1 só "
        "(diga que só uma fonte confirma). Em pergunta de 'último' ou 'próximo', "
        "quem decide é a data do evento ('aconteceu/acontece em'), não quantos sites "
        "repetem: as afirmações já vêm nessa ordem. Em fato que muda, a fonte mais "
        "recente vale mais. Se houver divergência, mostre os dois lados com as "
        "fontes. O que estiver em 'sem resposta' você NÃO sabe: diga isso, não "
        "complete com memória. Cite as fontes pelo nome do site. Esta pesquisa "
        "já fez várias rodadas e conferiu as fontes: RESPONDA AGORA com ela; não "
        "faça outras pesquisas para confirmar o que já está aqui.",
        "",
    ]
    for i, q in enumerate(estado.perguntas, 1):
        achados = [a for a in estado.afirmacoes if a.pergunta == i]
        tempo = _pergunta_temporal(q["pergunta"])
        hoje = time.strftime("%Y-%m-%d")
        if tempo == "ultimo":
            # "Último X": o evento mais recente que já aconteceu vence, mesmo
            # com menos sites. Quantidade de fontes não diz o que é mais novo.
            achados.sort(key=lambda a: (bool(a.data_evento and a.data_evento <= hoje),
                                        a.data_evento if a.data_evento <= hoje else "",
                                        len(a.dominios)), reverse=True)
        elif tempo == "proximo":
            futuros = sorted((a for a in achados if a.data_evento >= hoje), key=lambda a: (a.data_evento, -len(a.dominios)))
            outros = sorted((a for a in achados if not a.data_evento >= hoje),
                            key=lambda a: (len(a.dominios), _data_recente(a)), reverse=True)
            achados = futuros + outros
        else:
            # Mais sites primeiro; empate, a mais recente.
            achados.sort(key=lambda a: (len(a.dominios), _data_recente(a)), reverse=True)
        mais_nova = max((_data_recente(a) for a in achados), default="")
        linhas.append(f"### Pergunta {i}: {q['pergunta']}")
        if not achados:
            linhas.append("(sem resposta conferida)")
        for a in achados[:6]:
            data = _data_recente(a)
            marcas = []
            # Página antiga só é suspeita quando o fato pode ter mudado desde
            # então; um jogo marcado para o futuro continua valendo.
            if (q.get("atual") and data and mais_nova and _dias_entre(data, mais_nova) > 14
                    and not (a.data_evento and a.data_evento >= hoje)):
                marcas.append(f"fonte de {data}, mais antiga que as outras: pode estar desatualizada")
            if tempo == "proximo" and a.data_evento and a.data_evento < hoje:
                marcas.append(f"evento de {a.data_evento}: JÁ PASSOU, não é o próximo")
            sociais = {d for d in a.dominios if d in _SOCIAIS}
            if sociais and len(sociais) == len(a.dominios):
                marcas.append("só rede social/fórum")
            linhas.append(f"- {a.texto}")
            linhas.append(f"  confiança {confianca(a)} · sites: {', '.join(sorted(a.dominios))}"
                          + (f" · aconteceu/acontece em: {a.data_evento}" if a.data_evento else "")
                          + (f" · data da fonte: {data}" if data else "")
                          + (" · ATENÇÃO: " + "; ".join(marcas) if marcas else ""))
            linhas.append(f"  citação ({a.citacoes[0]['dominio']}): \"{a.citacoes[0]['citacao']}\"")
        if len(achados) > 6:
            linhas.append(f"  (+{len(achados) - 6} afirmações menos confirmadas omitidas)")
        linhas.append("")
    conflitos = _conflitos(estado)
    if conflitos:
        linhas.append("DIVERGÊNCIAS ENTRE FONTES:")
        for a, b in conflitos:
            linhas.append(f"- \"{a.texto}\" ({', '.join(sorted(a.dominios))})  ×  "
                          f"\"{b.texto}\" ({', '.join(sorted(b.dominios))})")
        linhas.append("")
    sem = [q["pergunta"] for i, q in enumerate(estado.perguntas, 1)
           if not any(a.pergunta == i for a in estado.afirmacoes)]
    if sem:
        linhas.append("SEM RESPOSTA CONFERIDA: " + " | ".join(sem))
        linhas.append("")
    for bloco in estado.extras[:1]:
        linhas += [bloco, ""]
    # Lista de fontes no formato que a interface já entende (links embaixo da resposta).
    vistas = set()
    for a in estado.afirmacoes:
        for c in a.citacoes:
            if c["url"] in vistas:
                continue
            vistas.add(c["url"])
            linhas += [f"--- Fonte {len(vistas)}: {c.get('titulo') or c['dominio']} ---",
                       f"Site: {c['dominio']}", f"URL: {c['url']}",
                       *([f"Data: {c['data']}"] if c.get("data") else []), ""]
    if estado.avisos:
        linhas.append("Avisos: " + "; ".join(dict.fromkeys(estado.avisos)))
    return "\n".join(linhas)


# ═════════════════════════════════════════════════════════════════
# ORQUESTRAÇÃO
# ═════════════════════════════════════════════════════════════════

def pesquisar_a_fundo(pedido: str, progresso: Optional[Callable[[str], None]] = None,
                      parar: Optional[threading.Event] = None,
                      anteriores: Optional[dict] = None) -> str:
    """
    anteriores — o que pesquisas comuns do MESMO pedido já buscaram
    ({fontes, consultas, brave}). Vira a rodada zero: as fontes entram como
    candidatas a leitura, as consultas não são repetidas e as chamadas pagas
    já feitas descontam do teto da pesquisa inteira.
    """
    inicio = time.monotonic()
    aviso = progresso or (lambda _t: None)
    estado = Estado(pedido=p._extrair_query(pedido).strip()[:500] or pedido)
    anteriores = anteriores or {}
    ja_pagas = int(anteriores.get("brave") or 0)
    p._uso_turno.usadas = ja_pagas
    p._uso_turno.teto = BRAVE_TETO
    reaproveitadas: List[dict] = []
    for url, f in (anteriores.get("fontes") or {}).items():
        if f.get("conteudo") and url not in estado.fontes:
            estado.fontes[url] = f
            reaproveitadas.append(f)
    estado.consultas.extend(c for c in anteriores.get("consultas") or [] if c not in estado.consultas)
    if reaproveitadas:
        _log(f"reaproveitando {len(reaproveitadas)} fontes e {len(estado.consultas)} consultas "
             f"de pesquisas anteriores deste pedido ({ja_pagas} pagas já gastas)")
    try:
        aviso("Planejando a pesquisa")
        estado.perguntas = planejar(estado.pedido)
        _log(f"plano: {[q['consulta'] for q in estado.perguntas]}")
        fila = [{"pergunta": i + 1, "consulta": q["consulta"], "atual": q["atual"]}
                for i, q in enumerate(estado.perguntas)]
        while fila and estado.rodadas < MAX_RODADAS:
            if parar is not None and parar.is_set():
                estado.avisos.append("pesquisa interrompida pelo Vitor")
                break
            if time.monotonic() - inicio > TEMPO_MAXIMO_S:
                estado.avisos.append(f"parei no limite de {TEMPO_MAXIMO_S}s")
                break
            estado.rodadas += 1
            aviso(f"Rodada {estado.rodadas}: buscando {len(fila)} consulta(s)")
            # Em sequência de propósito: o teto da Brave (p._uso_turno) é por
            # thread, e as chamadas já são serializadas pelo ritmo de 1 s da
            # Brave. As fontes grátis de cada busca rodam em paralelo por dentro.
            candidatas: List[dict] = list(reaproveitadas) if estado.rodadas == 1 else []
            for item in fila:
                if parar is not None and parar.is_set():
                    break
                candidatas.extend(buscar(estado, item["consulta"], item.get("atual", True)))
            termos = " ".join(item["consulta"] for item in fila)
            para_ler = _escolher_para_ler(estado, candidatas, termos)
            aviso(f"Rodada {estado.rodadas}: lendo {len(para_ler)} páginas inteiras")
            lidas = ler(para_ler)
            antes = len(estado.afirmacoes)
            aceitas = extrair(estado, lidas)
            novas_afirmacoes = len(estado.afirmacoes) - antes
            _log(f"rodada {estado.rodadas}: {len(candidatas)} candidatas, {len(lidas)} lidas, "
                 f"{aceitas} afirmações conferidas, {estado.descartadas} descartadas no total")
            if estado.rodadas >= MAX_RODADAS:
                break
            if estado.rodadas > 1 and novas_afirmacoes < 2:
                # A rodada de lacunas quase não trouxe fato novo: outra rodada
                # só gastaria busca. Para aqui.
                _log("rodada sem ganho: parando")
                break
            aviso(f"Rodada {estado.rodadas}: conferindo o que falta")
            fila = [{"pergunta": l["pergunta"], "consulta": l["consulta"], "atual": True,
                     "motivo": l.get("motivo", "")} for l in lacunas(estado)]
            if fila:
                _log("lacunas: " + " | ".join(f"{l['consulta']} ({l.get('motivo', '')})" for l in fila))
            if not p._brave_disponivel_no_turno() and fila:
                estado.avisos.append("teto de buscas pagas atingido")
    finally:
        pagas = getattr(p._uso_turno, "usadas", 0)   # inclui as das pesquisas anteriores
        p._uso_turno.teto = None
    texto = relatorio(estado, time.monotonic() - inicio, pagas)
    _log(f"fim: {len(estado.afirmacoes)} afirmações, {estado.rodadas} rodadas, {pagas} pagas, "
         f"{time.monotonic() - inicio:.0f}s")
    return texto
