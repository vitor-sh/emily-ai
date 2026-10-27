import datetime

import modelo


def _bh(*a):
    return datetime.datetime(*a, tzinfo=modelo._fuso_bh())


def test_bloco_horario_avisa_sobre_utc():
    bloco = modelo._bloco_horario()
    assert "AGORA em Belo Horizonte:" in bloco
    assert "UTC" in bloco
    assert "Current time is" in bloco


def test_hora_congelada_e_atualizada_em_tarefa_longa():
    system = "abc" + modelo._bloco_horario() + "\n\nextra"
    agora = datetime.datetime.now(modelo._fuso_bh()) + datetime.timedelta(hours=3)
    novo = modelo._atualizar_horario_system(system, agora)
    esperado = f"{agora.day:02d}/{agora.month:02d}/{agora.year}, {agora.hour:02d}:{agora.minute:02d}."
    assert esperado in novo
    assert novo.startswith("abc") and novo.endswith("extra")
    assert novo.count("AGORA em Belo Horizonte:") == 1


def test_nao_reescreve_por_poucos_minutos():
    system = ("x\n\nAGORA em Belo Horizonte: segunda-feira, 26/10/2026, 10:50. resto")
    assert modelo._atualizar_horario_system(system, _bh(2026, 10, 26, 10, 55)) == system


def test_vira_o_dia_e_dia_da_semana():
    system = "AGORA em Belo Horizonte: segunda-feira, 26/10/2026, 23:50. resto"
    novo = modelo._atualizar_horario_system(system, _bh(2026, 10, 27, 0, 30))
    assert "terça-feira, 27/10/2026, 00:30." in novo
    assert novo.endswith(" resto")


def test_sem_bloco_ou_nao_texto_fica_igual():
    assert modelo._atualizar_horario_system("sem hora", _bh(2026, 1, 1, 0, 0)) == "sem hora"
    lista = [{"type": "text", "text": "x"}]
    assert modelo._atualizar_horario_system(lista) is lista
