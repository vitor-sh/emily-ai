import pytest


@pytest.fixture
def conv(monkeypatch, tmp_path):
    import conversas
    monkeypatch.setattr(conversas, "ARQUIVO", tmp_path / "conversas.json")
    monkeypatch.setattr(conversas, "_ouvintes_externos", [])
    conversas.recarregar()
    yield conversas
    conversas.recarregar()


def _m(papel, texto, quando):
    return {"papel": papel, "texto": texto, "quando": float(quando)}


def _base(conv):
    cid = "chat1"
    msgs = [_m("user", "oi", 10), _m("assistant", "e ai", 11)]
    assert conv.gravar_externa(cid, "T", 1, 11, msgs)
    return cid, msgs


def test_celular_offline_e_pc_continuaram_juntam_as_duas_caudas(conv):
    cid, base = _base(conv)
    # PC continuou depois que a energia voltou
    pc = base + [_m("user", "voltei no pc", 300), _m("assistant", "oi pc", 301)]
    assert conv.gravar_externa(cid, "T", 1, 301, pc)
    # celular conversou durante a queda (mais cedo), com ramo maior e mexida antiga
    cel = base + [_m("user", "sem energia", 100), _m("assistant", "calma", 101),
                  _m("user", "voltou", 200), _m("assistant", "boa", 201)]
    assert conv.gravar_externa(cid, "T", 1, 201, cel, ramo=1)
    textos = [m["texto"] for m in conv.abrir(cid)]
    assert textos == ["oi", "e ai", "sem energia", "calma", "voltou", "boa",
                      "voltei no pc", "oi pc"]


def test_push_repetido_depois_da_mescla_nao_duplica(conv):
    cid, base = _base(conv)
    pc = base + [_m("user", "pc", 300), _m("assistant", "r pc", 301)]
    conv.gravar_externa(cid, "T", 1, 301, pc)
    cel = base + [_m("user", "cel", 100), _m("assistant", "r cel", 101)]
    conv.gravar_externa(cid, "T", 1, 101, cel)
    conv.gravar_externa(cid, "T", 1, 101, cel)
    textos = [m["texto"] for m in conv.abrir(cid)]
    assert textos == ["oi", "e ai", "cel", "r cel", "pc", "r pc"]


def test_copia_velha_sem_mensagem_nova_continua_rejeitada(conv):
    cid, base = _base(conv)
    pc = base + [_m("user", "pc", 300), _m("assistant", "r pc", 301)]
    conv.gravar_externa(cid, "T", 1, 301, pc)
    assert conv.gravar_externa(cid, "T", 1, 50, base) is False
    assert len(conv.abrir(cid)) == 4


def test_regeneracao_do_celular_nao_vira_mescla(conv):
    cid, base = _base(conv)
    regen = [_m("user", "oi", 10), _m("assistant", "resposta nova", 400)]
    assert conv.gravar_externa(cid, "T", 1, 400, regen, ramo=1)
    textos = [m["texto"] for m in conv.abrir(cid)]
    assert textos == ["oi", "resposta nova"]
