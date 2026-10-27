import json

import ferramentas
import laco_ferramentas
import llm
import mesa_ferramentas as mf


def _nomes(esquemas):
    return [e["function"]["name"] for e in esquemas]


def test_mesa_padrao_e_bem_menor_que_o_grupo_geral():
    geral = ferramentas.esquemas(grupos=["geral"])
    mesa = ferramentas.esquemas_padrao()
    assert len(json.dumps(mesa, ensure_ascii=False)) < len(json.dumps(geral, ensure_ascii=False)) / 2
    nomes = _nomes(mesa)
    assert mf.NOME_BUSCA in nomes and "abrir_ferramentas" not in nomes
    assert {"executar_terminal", "pesquisar_internet", "controlar_tomada", "criar_pasta"} <= set(nomes)


def test_busca_traz_ferramenta_e_ela_vai_para_a_mesa():
    mesa = mf.mesa_geral()
    assert "ver_formularios_navegador" not in _nomes(mesa.esquemas())
    texto = mesa.tratar(mf.NOME_BUSCA, {"consulta": "ver os formulários da página no navegador"})
    assert "ver_formularios_navegador" in texto
    assert "ver_formularios_navegador" in _nomes(mesa.esquemas())


def test_busca_acha_dominios_sob_demanda():
    mesa = mf.mesa_geral()
    assert "banir_membro_discord" in mesa.tratar(mf.NOME_BUSCA, {"consulta": "banir membro do servidor"})
    assert "github_criar_issue" in mesa.tratar(mf.NOME_BUSCA, {"consulta": "abrir issue no github"})


def test_emily_code_fica_fora_da_busca_livre():
    mesa = mf.mesa_geral()
    texto = mesa.tratar(mf.NOME_BUSCA, {"consulta": "ler arquivo do projeto e editar código", "limite": 16})
    assert "code_" not in texto
    busca = next(e for e in mesa.esquemas() if e["function"]["name"] == mf.NOME_BUSCA)
    assert "code" not in busca["function"]["parameters"]["properties"]["dominio"]["enum"]
    # Quem ainda abre o domínio explicitamente continua conseguindo.
    mesa.tratar("abrir_ferramentas", {"dominio": "code"})
    assert "code_ler_arquivo" in _nomes(mesa.esquemas())


def test_dominio_inteiro_por_buscar_ou_abrir():
    mesa = mf.mesa_geral()
    mesa.tratar(mf.NOME_BUSCA, {"dominio": "github"})
    assert "github_mesclar_pr" in _nomes(mesa.esquemas())
    assert "não está disponível" in mesa.tratar("abrir_ferramentas", {"dominio": "inexistente"})


def test_discord_publico_nao_alcanca_ferramentas_do_pc():
    mesa = mf.mesa_discord(eh_dono=False, falada_na_call=False)
    assert not mesa.permite("executar_terminal")
    assert "executar_terminal" not in mesa.tratar(mf.NOME_BUSCA, {"consulta": "executar comando no terminal"})
    assert mesa.permite("banir_membro_discord")
    call = mf.mesa_discord(eh_dono=False, falada_na_call=True)
    assert call.permite("pesquisar_internet") and not call.permite("ver_tela")
    assert mf.mesa_discord(eh_dono=True, falada_na_call=True).permite("executar_terminal")


def _chamada(nome, args=None, ident="c1"):
    return llm.ChamadaFerramenta(id=ident, nome=nome, argumentos=json.dumps(args or {}))


def test_motor_carrega_ferramenta_permitida_chamada_pelo_nome(monkeypatch):
    chamadas = []
    tool = ferramentas.Ferramenta(nome="teste_fora_do_nucleo", descricao="teste", grupo="geral",
                                  somente_leitura=True, executar=lambda: chamadas.append(1) or "ok")
    monkeypatch.setitem(ferramentas.CATALOGO, tool.nome, tool)
    mesa = mf.mesa_geral()
    motor = laco_ferramentas.Motor(catalogo=[], mesa=mesa)
    assert tool.nome not in _nomes(motor.catalogo)
    [e] = motor.executar([_chamada(tool.nome)])
    assert e.resultado.ok and chamadas == [1]
    assert tool.nome in _nomes(motor.catalogo)


def test_motor_recusa_ferramenta_fora_da_barreira():
    mesa = mf.mesa_discord(eh_dono=False, falada_na_call=False)
    motor = laco_ferramentas.Motor(catalogo=[], mesa=mesa)
    [e] = motor.executar([_chamada("executar_terminal", {"comando": "id"})])
    assert not e.resultado.ok and e.resultado.erro == "fora_do_catalogo"


def test_motor_busca_conta_como_escalonamento():
    motor = laco_ferramentas.Motor(catalogo=[], mesa=mf.mesa_geral())
    [e] = motor.executar([_chamada(mf.NOME_BUSCA, {"consulta": "compartilhar a tela na tv"})])
    assert e.escalonou and not motor.usou_ferramenta
    assert "compartilhar_tela_pc_tv" in _nomes(motor.catalogo)


def test_resultado_grande_volta_cortado_para_o_modelo(monkeypatch):
    tool = ferramentas.Ferramenta(nome="teste_saida_enorme", descricao="teste", grupo="geral",
                                  somente_leitura=True,
                                  executar=lambda: "INICIO " + "z" * 200_000 + " FIM")
    monkeypatch.setitem(ferramentas.CATALOGO, tool.nome, tool)
    motor = laco_ferramentas.Motor(catalogo=[], mesa=mf.mesa_geral())
    execucoes = motor.executar([_chamada(tool.nome)])
    [msg] = motor.mensagens(execucoes)
    assert "INICIO" in msg["content"] and "FIM" in msg["content"]
    assert len(msg["content"]) < 40_000


def test_catalogo_completo_continua_como_saida_de_emergencia(monkeypatch):
    monkeypatch.setattr(ferramentas, "CATALOGO_COMPLETO", True)
    nomes = _nomes(ferramentas.esquemas_padrao())
    assert "banir_membro_discord" in nomes and mf.NOME_BUSCA not in nomes
