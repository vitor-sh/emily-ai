"""Lâmpada e tomada Tuya: vocabulário, conversões e a trava da energia do PC.

Nada aqui toca a rede: os aparelhos são um devices.json de mentira e o
transporte é substituído por um registro em memória.
"""
import json

import pytest

import casa_inteligente as casa


LUZ = {"name": "Smart Lamp", "id": "luz123", "key": "k", "ip": "10.0.0.2", "version": "3.5",
       "category": "dj", "mapping": {
           "20": {"code": "switch_led", "type": "Boolean", "values": {}},
           "21": {"code": "work_mode", "type": "Enum", "values": {}},
           "22": {"code": "bright_value_v2", "type": "Integer", "values": {"min": 10, "max": 1000}},
           "23": {"code": "temp_value_v2", "type": "Integer", "values": {"min": 0, "max": 1000}},
           "24": {"code": "colour_data_v2", "type": "Json", "values": {}}}}
TOMADA = {"name": "Smart Plug", "id": "tom456", "key": "k", "ip": "10.0.0.3", "version": "3.5",
          "category": "cz", "mapping": {
              "1": {"code": "switch_1", "type": "Boolean", "values": {}},
              "19": {"code": "cur_power", "type": "Integer", "values": {"scale": 1}},
              "20": {"code": "cur_voltage", "type": "Integer", "values": {"scale": 1}},
              "38": {"code": "relay_status", "type": "Enum", "values": {}}}}


@pytest.fixture(autouse=True)
def _sem_pergunta_extra(monkeypatch):
    """Estes testes cobrem a trava do PC ligado. A chave 'sempre pergunta'
    (padrão ligada) tem os testes dela em test_permissoes.py."""
    monkeypatch.setattr(casa, "_corte_sempre_pergunta", lambda: False)


@pytest.fixture
def casa_falsa(tmp_path, monkeypatch):
    (tmp_path / "devices.json").write_text(json.dumps([LUZ, TOMADA]))
    monkeypatch.setenv("EMILY_CASA_DIR", str(tmp_path))
    estados = {
        "luz123": {"switch_led": False, "work_mode": "white", "bright_value_v2": 1000,
                   "temp_value_v2": 1000, "colour_data_v2": {"h": 30, "s": 1000, "v": 500}},
        "tom456": {"switch_1": True, "cur_power": 1500, "cur_voltage": 1270, "relay_status": "memory"},
    }
    enviados = []

    def ler(d, transporte=""):
        return dict(estados[d["id"]])

    def enviar(d, comandos, transporte=""):
        enviados.append((d["id"], dict(comandos)))
        estados[d["id"]].update(comandos)
        return "local"

    monkeypatch.setattr(casa, "ler", ler)
    monkeypatch.setattr(casa, "enviar", enviar)
    # A thread de aprendizado acorda segundos depois do teste e leria a tomada de
    # verdade (inclusive pela nuvem). Os testes dela chamam a função direto.
    monkeypatch.setattr(casa, "_aprender_depois", lambda *a, **k: None)
    casa._pendente.clear()
    casa._espera.clear()
    return estados, enviados


def test_dispositivos_ganham_tipo_e_nome_amigavel(casa_falsa):
    nomes = {d["id"]: (d["tipo"], d["nome"]) for d in casa.dispositivos()}
    assert nomes == {"luz123": ("luz", "Lâmpada"), "tom456": ("tomada", "Tomada")}
    assert casa.tomada_pc()["id"] == "tom456"


@pytest.mark.parametrize("acao,esperado", [("ligar", True), ("desligar", False)])
def test_ligar_e_desligar_sao_absolutos(casa_falsa, acao, esperado):
    _, enviados = casa_falsa
    r = casa.controlar_luz(acao)
    assert r["ok"] and enviados == [("luz123", {"switch_led": esperado})]


def test_alternar_le_o_estado_antes(casa_falsa):
    estados, enviados = casa_falsa
    casa.controlar_luz("alternar")
    assert enviados[-1][1] == {"switch_led": True}


def test_cor_por_nome_vira_hsv_com_brilho(casa_falsa):
    _, enviados = casa_falsa
    r = casa.controlar_luz("cor", cor="Azul", brilho=50)
    comandos = enviados[-1][1]
    assert comandos["work_mode"] == "colour" and comandos["switch_led"] is True
    assert comandos["colour_data_v2"]["h"] == 240 and comandos["colour_data_v2"]["s"] == 1000
    assert comandos["colour_data_v2"]["v"] == casa._pct_para(50, 10, 1000)
    assert "azul" in r["mensagem"]


def test_cor_hex_e_cor_desconhecida(casa_falsa):
    _, enviados = casa_falsa
    casa.controlar_luz("cor", cor="#ff0000")
    assert enviados[-1][1]["colour_data_v2"]["h"] == 0
    with pytest.raises(casa.CasaErro, match="Não conheço a cor"):
        casa.controlar_luz("cor", cor="cor de burro quando foge")


@pytest.mark.parametrize("cor,temp", [("quente", 0), ("fria", 1000)])
def test_luz_quente_e_fria_vao_para_o_branco(casa_falsa, cor, temp):
    _, enviados = casa_falsa
    casa.controlar_luz("cor", cor=cor)
    assert enviados[-1][1] == {"switch_led": True, "work_mode": "white", "temp_value_v2": temp}


def test_brilho_respeita_o_modo_atual(casa_falsa):
    estados, enviados = casa_falsa
    casa.controlar_luz("brilho", brilho=100)
    assert enviados[-1][1] == {"switch_led": True, "bright_value_v2": 1000}
    estados["luz123"]["work_mode"] = "colour"
    casa.controlar_luz("brilho", brilho=1)
    assert enviados[-1][1]["colour_data_v2"] == {"h": 30, "s": 1000, "v": casa._pct_para(1, 10, 1000)}


def test_acao_invalida_e_temperatura_sem_valor(casa_falsa):
    with pytest.raises(casa.CasaErro):
        casa.controlar_luz("piscar")
    with pytest.raises(casa.CasaErro):
        casa.controlar_luz("temperatura")


def test_resumo_da_tomada_aplica_escala(casa_falsa):
    estados, _ = casa_falsa
    d = casa.tomada_pc()
    info = casa.resumo_tomada(d, estados["tom456"])
    assert info["potencia_w"] == 150.0 and info["tensao_v"] == 127.0
    assert info["ao_voltar_energia"] == "volta como estava"


def test_estado_descreve_tudo_e_mostra_o_aparelho_da_tomada(casa_falsa):
    texto = casa.descrever_estado(casa.estado())
    assert "Lâmpada: desligada" in texto
    assert "Tomada: ligada, consumindo 150 W" in texto
    casa.lembrar_aparelho("ventilador")
    assert "Tomada (aparelho: ventilador): ligada, consumindo 150 W" in casa.descrever_estado(casa.estado())


# ── A trava: a tomada alimenta o PC ───────────────────────────────

def test_nao_corta_energia_com_pc_ligado(casa_falsa):
    _, enviados = casa_falsa
    r = casa.energia_pc("desligar", pc_online=lambda: True)
    assert r["ok"] is False and r["requer_confirmacao"] and enviados == []


def test_consumo_alto_conta_como_ligado_mesmo_sem_gateway(casa_falsa):
    _, enviados = casa_falsa
    r = casa.energia_pc("desligar", pc_online=lambda: False)
    assert r["requer_confirmacao"] and "150 W" in r["mensagem"] and enviados == []


def test_sem_leitura_de_consumo_nao_arrisca(casa_falsa):
    estados, enviados = casa_falsa
    estados["tom456"]["cur_power"] = None
    r = casa.energia_pc("desligar", pc_online=lambda: None)
    assert r["requer_confirmacao"] and enviados == []


def test_corta_quando_pc_esta_desligado(casa_falsa):
    estados, enviados = casa_falsa
    estados["tom456"]["cur_power"] = 20  # 2 W: só o estabilizador
    r = casa.energia_pc("desligar", pc_online=lambda: False)
    assert r["ok"] and enviados == [("tom456", {"switch_1": False})]


def test_confirmacao_exige_id_certo_e_expira(casa_falsa):
    _, enviados = casa_falsa
    relogio = [1000.0]
    pedido = casa.energia_pc("desligar", pc_online=lambda: True, agora=lambda: relogio[0])
    errado = casa.energia_pc("confirmar_desligar", pc_online=lambda: True,
                             confirmation_id="outro", agora=lambda: relogio[0])
    assert errado["ok"] is False and enviados == []
    relogio[0] += casa.CONFIRMACAO_TTL + 1
    expirado = casa.energia_pc("confirmar_desligar", pc_online=lambda: True,
                               confirmation_id=pedido["confirmation_id"], agora=lambda: relogio[0])
    assert expirado["ok"] is False and enviados == []


def test_confirmacao_valida_corta_uma_vez(casa_falsa):
    _, enviados = casa_falsa
    pedido = casa.energia_pc("desligar", pc_online=lambda: True)
    ok = casa.energia_pc("confirmar_desligar", pc_online=lambda: True,
                         confirmation_id=pedido["confirmation_id"])
    de_novo = casa.energia_pc("confirmar_desligar", pc_online=lambda: True,
                              confirmation_id=pedido["confirmation_id"])
    assert ok["ok"] and de_novo["ok"] is False
    assert enviados == [("tom456", {"switch_1": False})]


def test_aguardar_corta_depois_de_duas_leituras_desligado(casa_falsa, monkeypatch):
    estados, enviados = casa_falsa
    monkeypatch.setattr(casa, "INTERVALO_ESPERA_S", 0.01)
    online = [True]
    r = casa.energia_pc("desligar", pc_online=lambda: online[0], aguardar_pc=True)
    assert r["aguardando"] and enviados == []
    online[0] = False
    estados["tom456"]["cur_power"] = 20
    for _ in range(300):
        if not casa._espera.get("ativa"):
            break
        import time; time.sleep(0.01)
    assert enviados == [("tom456", {"switch_1": False})]
    assert casa._espera["resultado"] == "energia cortada depois que o PC desligou"


def test_cancelar_espera_nao_corta(casa_falsa, monkeypatch):
    _, enviados = casa_falsa
    monkeypatch.setattr(casa, "INTERVALO_ESPERA_S", 0.05)
    casa.energia_pc("desligar", pc_online=lambda: True, aguardar_pc=True)
    assert casa.energia_pc("cancelar", pc_online=lambda: True)["ok"]
    import time; time.sleep(0.2)
    assert enviados == [] and not casa._espera.get("ativa")


def test_ligar_energia_cancela_espera(casa_falsa, monkeypatch):
    _, enviados = casa_falsa
    monkeypatch.setattr(casa, "INTERVALO_ESPERA_S", 0.05)
    casa.energia_pc("desligar", pc_online=lambda: True, aguardar_pc=True)
    r = casa.energia_pc("ligar", pc_online=lambda: True)
    assert r["ok"] and enviados == [("tom456", {"switch_1": True})] and "BIOS" in r["mensagem"]


# ── Transporte ────────────────────────────────────────────────────

def test_auto_cai_para_a_nuvem_quando_local_falha(tmp_path, monkeypatch):
    (tmp_path / "devices.json").write_text(json.dumps([LUZ]))
    monkeypatch.setenv("EMILY_CASA_DIR", str(tmp_path))
    d = casa.luzes()[0]

    def local_falha():
        raise OSError("timeout")

    assert casa._via(d, local_falha, lambda: "ok", "auto") == ("ok", "nuvem")
    with pytest.raises(casa.CasaErro):
        casa._via(d, local_falha, lambda: "ok", "local")


def test_nuvem_sem_chave_local_vai_direto(tmp_path, monkeypatch):
    sem_chave = {**LUZ, "key": "", "ip": ""}
    (tmp_path / "devices.json").write_text(json.dumps([sem_chave]))
    monkeypatch.setenv("EMILY_CASA_DIR", str(tmp_path))
    chamado = []
    d = casa.luzes()[0]
    assert casa._via(d, lambda: chamado.append(1), lambda: "n", "auto") == ("n", "nuvem")
    assert chamado == []


def test_cor_local_ida_e_volta_no_formato_hex(casa_falsa):
    d = casa.luzes()[0]
    codigo, valor = casa._converter_dp(d, "24", "00f003e80064")
    assert codigo == "colour_data_v2" and valor == {"h": 240, "s": 1000, "v": 100}


def test_erro_de_permissao_explica_renovacao():
    assert "IoT Core" in casa._erro_tuya({"Payload": "permission deny"})


def test_ferramentas_registradas_e_energia_so_na_nuvem(monkeypatch):
    import ferramentas
    assert {"casa_estado", "controlar_luz"} <= set(ferramentas.CATALOGO)
    assert ferramentas.CATALOGO["casa_estado"].somente_leitura is True
    assert "energia_pc" not in ferramentas.CATALOGO
    assert "controlar_tomada" in ferramentas.CATALOGO
    from cloud_runtime_client import ferramenta_local_na_nuvem
    for nome in ("casa_estado", "controlar_luz", "controlar_tomada"):
        assert ferramenta_local_na_nuvem(ferramentas.CATALOGO[nome])


@pytest.mark.parametrize("texto,acao", [("Emily, acende a luz!", "ligar"), ("apaga a lâmpada do quarto", "desligar"),
                                        ("desliga a luz pra mim", "desligar")])
def test_atalho_literal_da_luz(texto, acao):
    import comandos_rapidos
    assert comandos_rapidos.parse(texto) == ("controlar_luz", {"acao": acao})


@pytest.mark.parametrize("texto", ["não apaga a luz", "apaga a luz depois", "como liga a luz?",
                                   "apaga a luz e desliga o pc", "desliga a energia do pc", "desliga a tomada"])
def test_atalho_nao_pega_pedido_incerto_nem_energia(texto):
    import comandos_rapidos
    assert comandos_rapidos.parse(texto) is None


def test_rota_casa_da_oracle(casa_falsa, tmp_path, monkeypatch):
    import cloud_runtime_server as server
    import ferramentas
    config = tmp_path / "relay.json"
    config.write_text(json.dumps({"upload_key": "k-test"}))
    monkeypatch.setenv("EMILY_RELAY_CONFIG", str(config))
    monkeypatch.setattr(ferramentas, "_pc_responde", lambda: True)
    http = server.create_app().test_client()
    h = {"Authorization": "Bearer k-test"}
    assert http.post("/casa", json={"operation": "estado"}).status_code == 401
    estado = http.post("/casa", headers=h, json={"operation": "estado", "args": {}}).get_json()
    assert estado["ok"] and "Lâmpada" in estado["mensagem"] and "hsv" not in json.dumps(estado)
    luz = http.post("/casa", headers=h, json={"operation": "luz", "args": {"acao": "cor", "cor": "verde"}}).get_json()
    assert luz["ok"] and "verde" in luz["mensagem"]
    assert http.post("/casa", headers=h, json={"operation": "luz", "args": {"acao": "ligar", "x": 1}}).status_code == 400
    corte = http.post("/casa", headers=h, json={"operation": "energia_pc", "args": {"acao": "desligar"}}).get_json()
    assert corte["requer_confirmacao"] and casa_falsa[1][-1][0] == "luz123"


def test_ferramenta_sem_casa_recusa_sem_quebrar(tmp_path, monkeypatch):
    import ferramentas
    monkeypatch.setenv("EMILY_CASA_DIR", str(tmp_path))
    r = ferramentas.executar_estruturado("controlar_luz", {"acao": "ligar"})
    assert r.ok is False and "não está configurada" in r.texto


# ── Tomada para qualquer aparelho ─────────────────────────────────

@pytest.fixture
def tomada_livre(casa_falsa, monkeypatch):
    """Tomada desligada, sem nada aprendido; o aprendizado em segundo plano fica desligado."""
    estados, enviados = casa_falsa
    estados["tom456"].update(switch_1=False, cur_power=0)
    return estados, enviados


@pytest.mark.parametrize("pedido,nome", [("o ventilador", "ventilador"), ("a Air Fryer", "air fryer"),
                                         ("a minha air fryer", "air fryer"), ("", "")])
def test_nome_do_aparelho_e_limpo(pedido, nome):
    assert casa.limpar_aparelho(pedido) == nome


@pytest.mark.parametrize("nome,pc", [("PC", True), ("o computador", True), ("estabilizador", True),
                                      ("ventilador", False), ("air fryer", False), ("pcb da tv", False)])
def test_reconhece_o_pc_pelo_nome(nome, pc):
    assert casa.eh_pc(nome) is pc


def test_liga_e_desliga_o_ventilador_direto(tomada_livre):
    estados, enviados = tomada_livre
    r = casa.controlar_tomada("ligar", "o ventilador", pc_online=lambda: True)
    assert r["ok"] and "ventilador" in r["mensagem"]
    assert enviados == [("tom456", {"switch_1": True})]
    estados["tom456"].update(cur_power=400)      # 40 W: ventilador ligado
    r = casa.controlar_tomada("desligar", "ventilador", pc_online=lambda: True)
    assert r["ok"] and enviados[-1] == ("tom456", {"switch_1": False})


def test_trocar_de_aparelho_nao_precisa_de_cadastro(tomada_livre):
    _, enviados = tomada_livre
    casa.controlar_tomada("ligar", "ventilador", pc_online=lambda: True)
    casa.controlar_tomada("desligar", "ventilador", pc_online=lambda: True)
    casa.controlar_tomada("ligar", "air fryer", pc_online=lambda: True)
    assert casa.ultimo_aparelho()["nome"] == "air fryer"
    assert [c for _, c in enviados] == [{"switch_1": True}, {"switch_1": False}, {"switch_1": True}]


def test_sem_nome_vale_o_ultimo_aparelho(tomada_livre):
    _, enviados = tomada_livre
    casa.lembrar_aparelho("ventilador")
    r = casa.controlar_tomada("ligar", "", pc_online=lambda: True)
    assert r["ok"] and "ventilador" in r["mensagem"]


def test_sem_nome_e_sem_historico_pergunta(tomada_livre):
    with pytest.raises(casa.CasaErro, match="Qual aparelho"):
        casa.controlar_tomada("ligar", "", pc_online=lambda: True)


def test_nome_citado_vence_o_ultimo(tomada_livre):
    casa.lembrar_aparelho("ventilador")
    casa.controlar_tomada("ligar", "air fryer", pc_online=lambda: True)
    assert casa.ultimo_aparelho()["nome"] == "air fryer"


def test_pc_continua_com_a_trava_pelo_nome(casa_falsa):
    _, enviados = casa_falsa            # tomada ligada, 150 W, PC respondendo
    r = casa.controlar_tomada("desligar", "o PC", pc_online=lambda: True)
    assert r["ok"] is False and r["requer_confirmacao"] and enviados == []


def test_emily_do_pc_nao_liga_nem_corta_a_propria_energia(casa_falsa):
    _, enviados = casa_falsa
    with pytest.raises(casa.CasaErro, match="celular"):
        casa.controlar_tomada("desligar", "PC", pc_online=lambda: True, no_pc=True)
    assert enviados == []
    # Outro aparelho no mesmo PC: sem restrição.
    estados, _ = casa_falsa
    estados["tom456"].update(switch_1=False, cur_power=0)
    assert casa.controlar_tomada("ligar", "ventilador", pc_online=lambda: True, no_pc=True)["ok"]


def test_nao_corta_o_pc_achando_que_e_o_ventilador(casa_falsa):
    """Tomada ligada puxando 150 W, PC no ar, nunca informaram o aparelho: pode ser o PC."""
    _, enviados = casa_falsa
    r = casa.controlar_tomada("desligar", "ventilador", pc_online=lambda: True)
    assert r["ok"] is False and r["conflito_pc"] and enviados == []
    assert "me confirma" in r["mensagem"] and "acao=" not in r["mensagem"]


def test_depois_de_confirmar_a_troca_o_ventilador_desliga(casa_falsa):
    _, enviados = casa_falsa
    casa.controlar_tomada("trocar", "ventilador", pc_online=lambda: True)
    r = casa.controlar_tomada("desligar", "ventilador", pc_online=lambda: True)
    assert r["ok"] and enviados == [("tom456", {"switch_1": False})]


def test_pc_desligado_nao_pode_ser_a_carga(casa_falsa):
    """Gateway fora do ar: a palavra do Vitor vale, mesmo sem histórico."""
    _, enviados = casa_falsa
    assert casa.controlar_tomada("desligar", "ventilador", pc_online=lambda: False)["ok"]
    assert enviados == [("tom456", {"switch_1": False})]


def test_consumo_baixo_demais_para_ser_pc_libera(casa_falsa):
    estados, enviados = casa_falsa
    estados["tom456"].update(cur_power=300)      # 30 W... abaixo do limite de PC ligado
    estados["tom456"].update(cur_power=200)      # 20 W
    assert casa.controlar_tomada("desligar", "ventilador", pc_online=lambda: True)["ok"]
    assert enviados


def test_consumo_destoante_do_aparelho_aprendido_avisa(casa_falsa):
    estados, enviados = casa_falsa
    casa.lembrar_aparelho("ventilador")
    casa._aprender_consumo("ventilador", 40.0)
    r = casa.controlar_tomada("desligar", "ventilador", pc_online=lambda: True)   # 150 W na tomada
    assert r["ok"] is False and "costuma puxar" in r["mensagem"] and enviados == []


def test_consumo_parecido_do_aparelho_aprendido_segue(casa_falsa):
    estados, enviados = casa_falsa
    casa.lembrar_aparelho("ventilador")
    casa._aprender_consumo("ventilador", 140.0)
    assert casa.controlar_tomada("desligar", "ventilador", pc_online=lambda: True)["ok"]


def test_aprende_consumo_tipico_sem_o_pc(casa_falsa):
    casa._aprender_consumo("ventilador", 40.0)
    casa._aprender_consumo("ventilador", 44.0)
    casa._aprender_consumo("pc", 300.0)
    casa._aprender_consumo("lixo", 1.0)
    tipicos = casa._estado_tomada()["tipicos"]
    assert tipicos == {"ventilador": 42.0}


def test_palpite_pelo_consumo_so_com_um_candidato(casa_falsa):
    casa._aprender_consumo("ventilador", 40.0)
    casa._aprender_consumo("air fryer", 1500.0)
    assert casa.adivinhar_aparelho(42.0) == "ventilador"
    assert casa.adivinhar_aparelho(900.0) is None
    assert casa.adivinhar_aparelho(1.0) is None
    casa._aprender_consumo("abajur", 38.0)
    assert casa.adivinhar_aparelho(40.0) is None           # dois candidatos: não chuta


def test_estado_da_tomada_mostra_o_palpite(casa_falsa):
    estados, _ = casa_falsa
    casa.lembrar_aparelho("ventilador")
    casa._aprender_consumo("air fryer", 150.0)
    texto = casa.descrever_estado(casa.estado())
    assert "pelo consumo parece ser air fryer" in texto


def test_estado_da_tomada_para_um_aparelho(tomada_livre):
    casa.lembrar_aparelho("ventilador")
    r = casa.controlar_tomada("estado", "", pc_online=lambda: True)
    assert r["ok"] and "ventilador" in r["mensagem"] and "desligada" in r["mensagem"]


def test_memoria_corrompida_nao_quebra(tomada_livre, tmp_path):
    (tmp_path / casa.ESTADO_TOMADA).write_text("{lixo")
    assert casa.ultimo_aparelho() is None
    assert casa.controlar_tomada("ligar", "ventilador", pc_online=lambda: True)["ok"]
    assert casa.ultimo_aparelho()["nome"] == "ventilador"


def test_acao_invalida_da_tomada(tomada_livre):
    with pytest.raises(casa.CasaErro):
        casa.controlar_tomada("explodir", "ventilador", pc_online=lambda: True)


def test_rota_tomada_da_oracle(tomada_livre, tmp_path, monkeypatch):
    import cloud_runtime_server as server
    import ferramentas
    config = tmp_path / "relay2.json"
    config.write_text(json.dumps({"upload_key": "k-test"}))
    monkeypatch.setenv("EMILY_RELAY_CONFIG", str(config))
    monkeypatch.setattr(ferramentas, "_pc_responde", lambda: True)
    http = server.create_app().test_client()
    h = {"Authorization": "Bearer k-test"}
    r = http.post("/casa", headers=h, json={"operation": "tomada", "args": {"acao": "ligar", "aparelho": "ventilador"}}).get_json()
    assert r["ok"] and "ventilador" in r["mensagem"]
    assert http.post("/casa", headers=h, json={"operation": "tomada", "args": {"acao": "ligar", "x": 1}}).status_code == 400
    assert http.post("/casa", headers=h, json={"operation": "tomada", "args": {}}).status_code == 400


def test_ferramenta_controlar_tomada_no_pc_nao_corta_o_proprio_pc(casa_falsa, monkeypatch):
    import ferramentas
    monkeypatch.delenv("EMILY_RUNTIME_CLOUD", raising=False)
    r = ferramentas.executar_estruturado("controlar_tomada", {"acao": "desligar", "aparelho": "PC"})
    assert r.ok is False and "celular" in r.texto


def test_aprendizado_em_segundo_plano_mede_depois_de_ligar(tmp_path, monkeypatch):
    (tmp_path / "devices.json").write_text(json.dumps([LUZ, TOMADA]))
    monkeypatch.setenv("EMILY_CASA_DIR", str(tmp_path))
    monkeypatch.setattr(casa, "ESPERA_APRENDER_S", 0)
    monkeypatch.setattr(casa, "_ler_tomada", lambda d, t: {"potencia_w": 42.0})
    d = next(x for x in casa.dispositivos() if x["tipo"] == "tomada")
    casa._aprender_depois("ventilador", d, "").join(timeout=5)
    assert casa._estado_tomada(tmp_path)["tipicos"] == {"ventilador": 42.0}


def test_aprendizado_que_falha_nunca_quebra(tmp_path, monkeypatch):
    (tmp_path / "devices.json").write_text(json.dumps([LUZ, TOMADA]))
    monkeypatch.setenv("EMILY_CASA_DIR", str(tmp_path))
    monkeypatch.setattr(casa, "ESPERA_APRENDER_S", 0)

    def falha(d, t):
        raise casa.CasaErro("sem rede")

    monkeypatch.setattr(casa, "_ler_tomada", falha)
    d = next(x for x in casa.dispositivos() if x["tipo"] == "tomada")
    casa._aprender_depois("ventilador", d, "").join(timeout=5)
    assert casa._estado_tomada(tmp_path) == {}


# ── Estado coerente: leitura atrasada da nuvem e timeout que aplicou ──

@pytest.fixture
def nuvem_lenta(tmp_path, monkeypatch):
    """Transporte real de casa.ler/enviar, com a nuvem devolvendo o estado ANTIGO."""
    (tmp_path / "devices.json").write_text(json.dumps([LUZ, TOMADA]))
    monkeypatch.setenv("EMILY_CASA_DIR", str(tmp_path))
    casa._recentes.clear()
    real = {"luz123": {"switch_led": False}, "tom456": {"switch_1": False, "cur_power": 0}}
    visivel = {k: dict(v) for k, v in real.items()}      # o que a leitura devolve (atrasado)
    modo = {"envio": "ok"}

    def ler_cru(d, transporte=""):
        return dict(visivel[d["id"]])

    def via(d, local, nuvem, transporte):
        if modo["envio"] == "falha":
            real[d["id"]].update(modo["comandos"])
            visivel[d["id"]].update(modo["comandos"]) if modo.get("aplicado") else None
            raise casa.CasaErro("timeout da nuvem")
        return None, "nuvem"

    monkeypatch.setattr(casa, "_ler_cru", ler_cru)
    monkeypatch.setattr(casa, "_via", via)
    return visivel, modo


def test_leitura_logo_apos_comando_nao_volta_ao_estado_antigo(nuvem_lenta):
    d = casa.luzes()[0]
    casa.enviar(d, {"switch_led": True})
    assert casa.ler(d)["switch_led"] is True          # a nuvem ainda diz False


def test_comando_antigo_deixa_de_valer(nuvem_lenta, monkeypatch):
    d = casa.luzes()[0]
    casa.enviar(d, {"switch_led": True})
    monkeypatch.setattr(casa, "RECENTE_S", -1)
    assert casa.ler(d)["switch_led"] is False


def test_timeout_que_ja_aplicou_conta_como_sucesso(nuvem_lenta):
    visivel, modo = nuvem_lenta
    modo.update(envio="falha", comandos={"switch_led": True}, aplicado=True)
    d = casa.luzes()[0]
    assert casa.enviar(d, {"switch_led": True}) == "verificado"


def test_falha_real_continua_sendo_erro(nuvem_lenta):
    visivel, modo = nuvem_lenta
    modo.update(envio="falha", comandos={"switch_led": True}, aplicado=False)
    with pytest.raises(casa.CasaErro, match="timeout"):
        casa.enviar(casa.luzes()[0], {"switch_led": True})


def test_tomada_desligada_nao_mostra_consumo_velho(casa_falsa):
    estados, _ = casa_falsa
    estados["tom456"].update(switch_1=False, cur_power=880)
    info = casa.resumo_tomada(casa.tomada(), estados["tom456"])
    assert info["potencia_w"] == 0.0
    assert "consumindo" not in casa.descrever_estado(casa.estado())


def test_ventilador_em_velocidade_menor_nao_trava(casa_falsa):
    estados, enviados = casa_falsa
    estados["tom456"].update(cur_power=300)           # 30 W
    casa.lembrar_aparelho("ventilador")
    casa._aprender_consumo("ventilador", 90.0)
    r = casa.controlar_tomada("desligar", "ventilador", pc_online=lambda: True)
    assert r["ok"] and enviados[-1][1] == {"switch_1": False}


def test_consumo_acima_do_maximo_visto_ainda_avisa(casa_falsa):
    estados, enviados = casa_falsa
    casa.lembrar_aparelho("ventilador")
    casa._aprender_consumo("ventilador", 40.0)
    casa._aprender_consumo("ventilador", 60.0)
    r = casa.controlar_tomada("desligar", "ventilador", pc_online=lambda: True)   # 150 W
    assert r["ok"] is False and "costuma puxar" in r["mensagem"] and enviados == []
