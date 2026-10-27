"""Cartão de permissão/pergunta na TV quando ela está ligada com mídia rodando."""
import time

import chamado_celular as cc


def _preparar(monkeypatch, assistindo=True):
    enviados, eventos = [], []
    monkeypatch.setattr(cc, "tv_assistindo", lambda: assistindo)
    monkeypatch.setattr(cc, "enviar_tv", lambda d: enviados.append(d) or True)
    monkeypatch.setattr(cc, "eventos_tv", lambda desde: [e for e in eventos if e["id"] > desde])
    monkeypatch.setattr(cc, "vitor_no_pc", lambda agora=None: True)
    monkeypatch.setattr(cc, "INTERVALO_TV_S", 0.02)
    return enviados, eventos


def _esperar(cond, limite=2.0):
    fim = time.time() + limite
    while time.time() < fim:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_aprovacao_vai_pra_tv_com_comando_e_opcoes(monkeypatch):
    enviados, _ = _preparar(monkeypatch)
    cc.abrir("t1", "Rodar comando?", aprovacao=True, titulo="Rodar no terminal",
             detalhe="dnf check-update", sempre="dnf check-update", vigiar=False)
    assert enviados and enviados[0]["tipo"] == "aprovacao"
    assert enviados[0]["detalhe"] == "dnf check-update"
    assert enviados[0]["sempre"] and enviados[0]["id"] == "t1"
    cc.fechar("t1")


def test_sem_midia_na_tv_nao_manda_nada(monkeypatch):
    enviados, _ = _preparar(monkeypatch, assistindo=False)
    cc.abrir("t2", "Qual pasta?", vigiar=False)
    assert enviados == []
    cc.fechar("t2")


def test_resposta_da_tv_chega_pra_quem_espera(monkeypatch):
    enviados, eventos = _preparar(monkeypatch)
    eventos.append({"id": 5, "tipo": "midia", "dados": {}})
    cc.abrir("t3", "Permitir?", aprovacao=True, titulo="x", detalhe="y", vigiar=False)
    # Evento antigo com o mesmo id não vale: só o que veio depois do cartão.
    eventos.append({"id": 6, "tipo": "chamado_resposta", "dados": {"id": "t3", "resposta": "sempre"}})
    assert _esperar(lambda: cc.resposta("t3") == "sempre")
    cc.fechar("t3")
    time.sleep(0.05)
    assert not any(d.get("tipo") == "fim" for d in enviados), "quem respondeu foi a TV"


def test_aprovacao_recusa_texto_qualquer():
    cc._chamados["t4"] = {"aprovacao": True, "resposta": None, "no_celular": False}
    assert cc.responder_da_tv("t4", "vai la") is False
    assert cc.responder_da_tv("t4", "nao") is True
    assert cc.resposta("t4") == "nao"


def test_pergunta_aceita_texto_digitado_e_opcoes(monkeypatch):
    enviados, _ = _preparar(monkeypatch)
    cc.abrir("t5", "Qual nome?", opcoes=["A", "B"], vigiar=False)
    assert enviados[0]["opcoes"] == ["A", "B"]
    assert cc.responder_da_tv("t5", "Bleach temporada 2")
    assert cc.resposta("t5") == "Bleach temporada 2"
    cc.fechar("t5")


def test_respondeu_no_pc_fecha_a_janela_da_tv(monkeypatch):
    enviados, _ = _preparar(monkeypatch)
    cc.abrir("t6", "Permitir?", aprovacao=True, titulo="x", detalhe="y", vigiar=False)
    cc.fechar("t6")
    assert _esperar(lambda: any(d.get("tipo") == "fim" and d["id"] == "t6" for d in enviados))


def test_tv_assistindo_padrao_le_o_estado(monkeypatch):
    import controle_tv
    agora = time.time()
    monkeypatch.setattr(controle_tv, "tv_relay_estado", lambda: [
        {"online": True, "atualizado": agora, "estado": {"midia": {"estado": "tocando"}}}])
    assert cc._tv_assistindo_padrao()
    monkeypatch.setattr(controle_tv, "tv_relay_estado", lambda: [
        {"online": True, "atualizado": agora - 3600, "estado": {"midia": {"estado": "pausado"}}}])
    assert not cc._tv_assistindo_padrao()
    monkeypatch.setattr(controle_tv, "tv_relay_estado", lambda: [
        {"online": False, "atualizado": agora, "estado": {"midia": {"estado": "tocando"}}}])
    assert not cc._tv_assistindo_padrao()


def test_app_sem_midia_na_frente_conta_como_assistindo(monkeypatch):
    import controle_tv
    agora = time.time()
    estado = {"online": True, "atualizado": agora,
              "estado": {"tela_ligada": True, "frente": {"app": "com.shinokai.app"}}}
    monkeypatch.setattr(controle_tv, "tv_relay_estado", lambda: [estado])
    assert cc._tv_assistindo_padrao()
    estado["estado"]["frente"]["app"] = "com.google.android.tvlauncher"
    assert not cc._tv_assistindo_padrao()
    estado["estado"].update(tela_ligada=False, frente={"app": "com.shinokai.app"})
    assert not cc._tv_assistindo_padrao()
