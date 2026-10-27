"""Pesquisa a fundo: conferência de citações, rodadas, lacunas, teto e relatório. Sem rede."""
import json

import pytest

import pesquisa as p
import pesquisa_a_fundo as pf


PAGINA = ("A Nvidia anunciou a GeForce RTX 5090 em janeiro de 2025. No Brasil, a placa chegou "
          "com preço sugerido de R$ 15.999 e começou a ser vendida em 30 de janeiro. "
          "A RTX 5090 tem 32 GB de memória GDDR7 e consome até 575 W.")


# ── Conferência (sem LLM) ──

def test_citacao_literal_confere_ignorando_acento_e_pontuacao():
    assert pf.citacao_confere("preço sugerido de R$ 15.999 e começou a ser vendida", PAGINA)
    assert pf.citacao_confere("PRECO SUGERIDO DE R$ 15.999, E COMECOU A SER VENDIDA", PAGINA)


def test_citacao_com_rotulo_colado_confere_mas_numero_inventado_nao():
    pagina = "Gigabyte Placa gráfica GeForce RTX 5090 Gaming OC 32G 4,8 de 5 estrelas Preço R$ 34.699,90"
    assert pf.citacao_confere("Gigabyte Placa gráfica GeForce RTX 5090 Gaming OC 32G Preço R$ 34.699,90", pagina)
    assert not pf.citacao_confere("Gigabyte Placa gráfica GeForce RTX 5090 Gaming OC 32G Preço R$ 29.699,90", pagina)


def test_citacao_inventada_nao_confere():
    assert not pf.citacao_confere("preço sugerido de R$ 12.999 no lançamento oficial", PAGINA)
    assert not pf.citacao_confere("tem 32 GB", PAGINA)  # curta demais não confirma nada


def test_citacao_longa_com_pequena_diferenca_confere():
    longa = ("A Nvidia anunciou a GeForce RTX 5090 em janeiro de 2025 No Brasil a placa chegou com "
             "preço sugerido de R$ 15.999 e começou a ser vendida")
    assert pf.citacao_confere(longa, PAGINA)


def test_mesma_afirmacao_exige_mesmos_numeros():
    assert pf._mesma_afirmacao("A RTX 5090 custa R$ 15.999 no Brasil",
                               "No Brasil a RTX 5090 custa R$ 15.999")
    assert not pf._mesma_afirmacao("A RTX 5090 custa R$ 15.999 no Brasil",
                                   "A RTX 5090 custa R$ 17.499 no Brasil")


def test_confianca_conta_sites_independentes():
    est = pf.Estado(pedido="x")
    c = lambda d: {"url": f"https://{d}/a", "dominio": d, "citacao": "...", "data": ""}
    pf._registrar_afirmacao(est, "A RTX 5090 custa R$ 15.999", 1, c("a.com"))
    pf._registrar_afirmacao(est, "A RTX 5090 custa R$ 15.999 no Brasil", 1, c("b.com"))
    pf._registrar_afirmacao(est, "RTX 5090 custa R$ 15.999", 1, c("c.com"))
    [a] = est.afirmacoes
    assert pf.confianca(a) == "alta" and a.dominios == {"a.com", "b.com", "c.com"}


def test_divergencia_de_numero_vira_conflito():
    est = pf.Estado(pedido="x")
    c = lambda d: {"url": f"https://{d}/a", "dominio": d, "citacao": "...", "data": ""}
    pf._registrar_afirmacao(est, "O preço da RTX 5090 no Brasil é R$ 15.999", 1, c("a.com"))
    pf._registrar_afirmacao(est, "O preço da RTX 5090 no Brasil é R$ 18.499", 1, c("b.com"))
    assert len(pf._conflitos(est)) == 1


# ── Pipeline completo, com modelo e busca simulados ──

@pytest.fixture
def simulado(monkeypatch, tmp_path):
    """Brave e grátis falsos; o modelo responde conforme a etapa (plano/extração/lacunas)."""
    chamadas_brave = []
    monkeypatch.setattr(p, "BRAVE_API_KEY", "teste")
    monkeypatch.setattr(p, "_arquivo_uso_brave", lambda: tmp_path / "uso.json")

    def contexto(query, perfil, fontes):
        chamadas_brave.append(query)
        p._uso_turno.usadas = getattr(p._uso_turno, "usadas", 0) + 1
        if "lojas" in query:
            p._adicionar_fonte(fontes, url="https://loja.com.br/rtx", titulo="Loja",
                               conteudo="RTX 5090 em promoção por R$ 15.999 à vista hoje.", origem="Brave")
        else:
            p._adicionar_fonte(fontes, url="https://tecnoblog.net/rtx", titulo="Tecnoblog",
                               conteudo=PAGINA, origem="Brave", data="2026-10-10")
            p._adicionar_fonte(fontes, url="https://adrenaline.com.br/rtx", titulo="Adrenaline",
                               conteudo=PAGINA, origem="Brave", data="2026-10-12")
        return True, ""

    def web(query, offset, fontes, freshness="", idioma="pt-br"):
        chamadas_brave.append(query)
        p._uso_turno.usadas = getattr(p._uso_turno, "usadas", 0) + 1
        return False, False, ""

    monkeypatch.setattr(p, "_consultar_contexto_brave", contexto)
    monkeypatch.setattr(p, "_consultar_web_brave", web)
    monkeypatch.setattr(p, "_extrair_conteudo_pagina", lambda url, limite=5000: None)

    etapas = []

    def modelo(sistema, usuario, max_tokens=1500):
        if "planeja uma pesquisa" in sistema:
            etapas.append("plano")
            return {"perguntas": [{"pergunta": "Qual o preço da RTX 5090 no Brasil?", "consulta": "rtx 5090 preço brasil", "atual": True},
                                  {"pergunta": "Quanta memória ela tem?", "consulta": "rtx 5090 memória", "atual": False}]}
        if "extrai fatos" in sistema:
            etapas.append("extrair")
            fontes = [int(n) for n in __import__("re").findall(r"=== FONTE (\d+):", usuario)]
            saida = []
            for n in fontes:
                bloco = usuario.split(f"=== FONTE {n}:")[1]
                if "15.999 e começou" in bloco:
                    saida.append({"fonte": n, "pergunta": 1, "afirmacao": "A RTX 5090 tem preço sugerido de R$ 15.999 no Brasil",
                                  "citacao": "preço sugerido de R$ 15.999 e começou a ser vendida"})
                    saida.append({"fonte": n, "pergunta": 2, "afirmacao": "A RTX 5090 tem 32 GB de memória GDDR7",
                                  "citacao": "A RTX 5090 tem 32 GB de memória GDDR7"})
                    # Alucinação: citação que não existe na página.
                    saida.append({"fonte": n, "pergunta": 1, "afirmacao": "A RTX 5090 custa R$ 9.999",
                                  "citacao": "a placa custa apenas R$ 9.999 em todas as lojas"})
            return {"afirmacoes": saida}
        if "revisa uma pesquisa" in sistema:
            etapas.append("lacunas")
            if etapas.count("lacunas") == 1:
                return {"lacunas": [{"pergunta": 1, "motivo": "confirmar preço em loja",
                                     "consulta": "rtx 5090 preço lojas brasil"}]}
            return {"lacunas": []}
        return None

    monkeypatch.setattr(pf, "_perguntar", modelo)
    return chamadas_brave, etapas


def test_rodadas_lacunas_e_relatorio(simulado):
    chamadas_brave, etapas = simulado
    texto = pf.pesquisar_a_fundo("quanto custa a RTX 5090 no Brasil e quanta memória tem?")
    assert etapas[0] == "plano" and "lacunas" in etapas and etapas.count("extrair") >= 1
    assert "rtx 5090 preço lojas brasil" in chamadas_brave       # a lacuna virou busca
    assert "Afirmações descartadas por não baterem com a página: 2" in texto
    assert "R$ 9.999" not in texto                               # alucinação nunca entra
    assert "A RTX 5090 tem preço sugerido de R$ 15.999 no Brasil" in texto
    assert "confiança média" in texto                            # 2 sites independentes
    assert "adrenaline.com.br" in texto and "tecnoblog.net" in texto
    assert "URL: https://tecnoblog.net/rtx" in texto             # links da interface
    assert len(chamadas_brave) <= pf.BRAVE_TETO
    assert p._uso_turno.teto is None


def test_para_quando_o_vitor_aperta_parar(simulado):
    import threading
    ev = threading.Event(); ev.set()
    texto = pf.pesquisar_a_fundo("qualquer coisa", parar=ev)
    assert "interrompida" in texto


def test_sem_plano_usa_a_propria_pergunta(monkeypatch):
    monkeypatch.setattr(pf, "_perguntar", lambda *a, **k: None)
    perguntas = pf.planejar("preço da rtx 5090")
    assert len(perguntas) == 1 and perguntas[0]["atual"] is True


def test_ferramenta_aceita_a_fundo_so_para_o_dono(monkeypatch):
    import ferramentas
    usado = []
    monkeypatch.setattr(pf, "pesquisar_a_fundo", lambda c, progresso=None, parar=None, anteriores=None:
                        usado.append("fundo") or "PESQUISA ... 3 afirmações conferidas ...")
    monkeypatch.setattr(p, "pesquisar", lambda c, profundidade="normal", foco="", n_sites=None, coletadas=None:
                        usado.append(profundidade) or "PESQUISA WEB INVISÍVEL — x")
    assert ferramentas._pesquisar("x", "a_fundo", dono=True).ok and usado[-1] == "fundo"
    ferramentas._pesquisar("x", "a_fundo", dono=False)
    assert usado[-1] == "profunda"


# ── Regras novas, a partir do teste real de 17/10 ──

def test_placar_escrito_de_jeitos_diferentes_e_o_mesmo_fato():
    assert pf._mesma_afirmacao("O Cruzeiro perdeu para o Bragantino por 4 a 2",
                               "O Cruzeiro perdeu de 4×2 para o Bragantino no dia 12/10")
    assert pf._mesma_afirmacao("O próximo jogo do Cruzeiro é contra o Grêmio em 18 de outubro às 16h",
                               "Próximo jogo do Cruzeiro: Grêmio, 18/10, 16h")


def test_variacao_de_escrita_nao_e_divergencia_mas_numero_diferente_e():
    est = pf.Estado(pedido="x")
    c = lambda d: {"url": f"https://{d}/a", "dominio": d, "citacao": "...", "data": ""}
    pf._registrar_afirmacao(est, "O último jogo do Cruzeiro foi derrota de 4 a 2 para o Bragantino", 1, c("a.com"))
    pf._registrar_afirmacao(est, "O último jogo do Cruzeiro foi derrota de 4×2 para o Bragantino no dia 12/10", 1, c("b.com"))
    assert len(est.afirmacoes) == 1 and pf._conflitos(est) == []
    pf._registrar_afirmacao(est, "O último jogo do Cruzeiro foi derrota de 3 a 1 para o Bragantino", 1, c("c.com"))
    assert len(pf._conflitos(est)) == 1


def test_afirmacao_com_mes_inventado_e_descartada():
    est = pf.Estado(pedido="x", perguntas=[{"pergunta": "preço?", "consulta": "x", "atual": True}])
    pagina = "Já no topo da lista, a RTX 5090 (R$ 22.000) é um monstro de performance para quem pode pagar."
    lidas = [{"url": "https://pcbuilder.com.br/a", "titulo": "t", "texto_lido": pagina, "data": "2026-06-20"}]
    respostas = [{"pergunta": 1, "afirmacao": "A RTX 5090 custa R$ 22.000 no Brasil em outubro de 2026",
                  "citacao": "a RTX 5090 (R$ 22.000) é um monstro de performance"}]
    import types
    original = pf._perguntar
    pf._perguntar = lambda *a, **k: {"afirmacoes": respostas}
    try:
        assert pf.extrair(est, lidas) == 0 and est.descartadas == 1
        respostas[0]["afirmacao"] = "A RTX 5090 custa R$ 22.000 no Brasil"
        assert pf.extrair(est, lidas) == 1
    finally:
        pf._perguntar = original


def test_relatorio_marca_fonte_antiga_em_fato_que_muda():
    est = pf.Estado(pedido="x", perguntas=[{"pergunta": "próximo jogo?", "consulta": "x", "atual": True}])
    c = lambda d, data: {"url": f"https://{d}/a", "dominio": d, "citacao": "...", "data": data}
    pf._registrar_afirmacao(est, "O próximo jogo do Cruzeiro é contra o Grêmio em 18/10", 1, c("ge.com", "2026-10-15"))
    pf._registrar_afirmacao(est, "O próximo jogo do Cruzeiro é contra o São Paulo em 7/10", 1, c("lance.com.br", "2026-09-19"))
    texto = pf.relatorio(est, 1, 0)
    assert "fonte de 2026-09-19, mais antiga que as outras" in texto
    assert texto.index("Grêmio") < texto.index("São Paulo")  # a mais recente primeiro no empate


def test_ultimo_jogo_ordena_pela_data_do_evento_nao_pelos_sites(monkeypatch):
    monkeypatch.setattr(pf.time, "strftime", lambda fmt, *a: "2026-10-17" if fmt == "%Y-%m-%d" else "17/10/2026")
    est = pf.Estado(pedido="x", perguntas=[{"pergunta": "Qual foi o último resultado do Cruzeiro?", "consulta": "x", "atual": True}])
    c = lambda d: {"url": f"https://{d}/a", "dominio": d, "citacao": "...", "data": "2026-10-16"}
    for d in ("a.com", "b.com", "c.com"):
        pf._registrar_afirmacao(est, "O Cruzeiro venceu o São Paulo por 2 a 0", 1, c(d), "2026-10-07")
    pf._registrar_afirmacao(est, "O Cruzeiro perdeu para o Bragantino por 4 a 2", 1, c("d.com"), "2026-10-12")
    texto = pf.relatorio(est, 1, 0)
    assert texto.index("Bragantino") < texto.index("São Paulo")


def test_proximo_jogo_que_ja_passou_fica_marcado(monkeypatch):
    monkeypatch.setattr(pf.time, "strftime", lambda fmt, *a: "2026-10-17" if fmt == "%Y-%m-%d" else "17/10/2026")
    est = pf.Estado(pedido="x", perguntas=[{"pergunta": "Quando é o próximo jogo do Cruzeiro?", "consulta": "x", "atual": True}])
    c = lambda d: {"url": f"https://{d}/a", "dominio": d, "citacao": "...", "data": ""}
    pf._registrar_afirmacao(est, "O Cruzeiro joga contra o São Paulo no dia 7 de outubro", 1, c("a.com"), "2026-10-07")
    pf._registrar_afirmacao(est, "O Cruzeiro enfrenta o Grêmio no dia 18 de outubro às 16h", 1, c("b.com"), "2026-10-18")
    texto = pf.relatorio(est, 1, 0)
    assert texto.index("Grêmio") < texto.index("São Paulo") and "JÁ PASSOU" in texto


def test_data_do_evento_so_vale_se_esta_no_trecho():
    assert pf._data_evento_valida("2026-10-12", "Data: 12 de outubro de 2026 (segunda-feira)", "") == "2026-10-12"
    assert pf._data_evento_valida("2026-10-12", "O Cruzeiro perdeu por 4 a 2", "2026-10-13") == ""
    assert pf._data_evento_valida("2026-10-18", "domingo, dia 18, às 16h", "2026-10-15") == "2026-10-18"


def test_depois_da_pesquisa_a_fundo_so_cabe_uma_pesquisa_curta(monkeypatch):
    import ferramentas
    profs = []
    monkeypatch.setattr(pf, "pesquisar_a_fundo", lambda c, progresso=None, parar=None, anteriores=None:
                        "PESQUISA ... 5 afirmações conferidas ...")
    monkeypatch.setattr(p, "pesquisar", lambda c, profundidade="normal", foco="", n_sites=None, coletadas=None:
                        profs.append(profundidade) or "PESQUISA WEB INVISÍVEL — x")
    ferramentas._TURNOS_COM_PESQUISA_A_FUNDO.clear()
    assert ferramentas._pesquisar("x", "a_fundo", turno="t1").ok
    assert ferramentas._pesquisar("y", "profunda", turno="t1").ok and profs == ["rapida"]
    assert not ferramentas._pesquisar("z", "normal", turno="t1").ok   # terceira: responde já
    assert ferramentas._pesquisar("w", "normal", turno="t2").ok        # outro turno, normal
    assert profs[-1] == "normal"


# ── Pedido que pede "a fundo" e reaproveitamento das buscas do mesmo turno ──

@pytest.mark.parametrize("pedido,esperado", [
    ("Emily, faz uma pesquisa a fundo sobre IAs misturando jogos", True),
    ("pesquisa bem completa pra mim sobre a RTX 5090", True),
    ("quero uma busca detalhada disso", True),
    ("aprofunda essa pesquisa", True),
    ("pesquisa o preço da RTX 5090", False),
    ("liga a luz", False),
])
def test_detecta_pedido_de_pesquisa_a_fundo(pedido, esperado):
    import ferramentas
    assert ferramentas.pedido_pede_a_fundo(pedido) is esperado


def test_pesquisa_comum_vira_a_fundo_quando_o_vitor_pediu(monkeypatch):
    import ferramentas
    chamado = []
    monkeypatch.setattr(pf, "pesquisar_a_fundo", lambda c, progresso=None, parar=None, anteriores=None:
                        chamado.append(c) or "PESQUISA ... 5 afirmações conferidas ...")
    monkeypatch.setattr(p, "pesquisar", lambda *a, **k: pytest.fail("não devia rodar a comum"))
    ferramentas._TURNOS_COM_PESQUISA_A_FUNDO.clear()
    r = ferramentas._pesquisar("ias jogos", "profunda", turno="t9",
                               pedido="faz uma pesquisa a fundo sobre IAs misturando jogos")
    assert r.ok and chamado == ["faz uma pesquisa a fundo sobre IAs misturando jogos"]
    # Para quem não é o dono, o pedido não promove pra a fundo.
    monkeypatch.setattr(p, "pesquisar", lambda c, profundidade="normal", foco="", n_sites=None, coletadas=None:
                        "PESQUISA WEB INVISÍVEL — x")
    assert ferramentas._pesquisar("x", "profunda", dono=False, turno="t10", pedido="pesquisa a fundo x").ok


def test_a_fundo_reaproveita_o_que_a_pesquisa_comum_do_turno_achou(monkeypatch):
    import ferramentas
    ferramentas._TURNOS_COM_PESQUISA_A_FUNDO.clear(); ferramentas._COLETADO_POR_TURNO.clear()

    def comum(c, profundidade="normal", foco="", n_sites=None, coletadas=None):
        coletadas.update(fontes={"https://a.com/x": {"url": "https://a.com/x", "titulo": "A",
                                                    "conteudo": "texto", "origens": ["Brave"]}},
                         consultas=[c], brave=3)
        return "PESQUISA WEB INVISÍVEL — x"
    recebido = {}
    monkeypatch.setattr(p, "pesquisar", comum)
    monkeypatch.setattr(pf, "pesquisar_a_fundo", lambda c, progresso=None, parar=None, anteriores=None:
                        recebido.update(anteriores or {}) or "PESQUISA ... 2 afirmações conferidas ...")
    ferramentas._pesquisar("ias jogos", "profunda", turno="t11", pedido="o que são essas IAs de jogos?")
    ferramentas._pesquisar("ias jogos", "a_fundo", turno="t11", pedido="o que são essas IAs de jogos?")
    assert recebido["brave"] == 3 and "https://a.com/x" in recebido["fontes"]
    assert recebido["consultas"] == ["ias jogos"]
    assert "t11" not in ferramentas._COLETADO_POR_TURNO   # consumido


def test_rodada_zero_desconta_o_teto_e_nao_repete_consulta(simulado):
    chamadas_brave, _ = simulado
    anteriores = {"fontes": {}, "consultas": ["rtx 5090 preço brasil"], "brave": 10}
    texto = pf.pesquisar_a_fundo("quanto custa a RTX 5090 no Brasil e quanta memória tem?",
                                 anteriores=anteriores)
    assert "rtx 5090 preço brasil" not in chamadas_brave      # já tinha sido feita
    assert len(chamadas_brave) <= pf.BRAVE_TETO - 10          # o gasto anterior conta
    assert "chamadas pagas:" in texto
