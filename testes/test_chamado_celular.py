"""Chamado do Vitor: PC quando ele está mexendo, celular quando está longe."""
import importlib.util
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import chamado_celular as cc
import interface_web
import presenca_pc


@pytest.fixture(autouse=True)
def isolado(monkeypatch):
    enviados, notificados = [], []
    monkeypatch.setattr(cc, "_chamados", {})
    monkeypatch.setattr(cc, "enviar_celular", lambda d: enviados.append(d) or True)
    monkeypatch.setattr(cc, "notificar_pc", lambda t, x: notificados.append((t, x)))
    monkeypatch.setattr(cc, "resumidor", lambda texto: "apagar a pasta de cache do navegador")
    monkeypatch.setattr(cc, "INTERVALO_VIGIA_S", 0.05)
    return SimpleNamespace(enviados=enviados, notificados=notificados)


def _parado(monkeypatch, segundos):
    monkeypatch.setattr(presenca_pc, "segundos_sem_mexer", lambda agora=None: segundos)


def test_ativo_no_pc_notifica_o_sistema_e_nao_chama_o_celular(monkeypatch, isolado):
    _parado(monkeypatch, 5)
    assert cc.abrir("a" * 32, "Qual mod eu instalo?", vigiar=False) == "pc"
    assert isolado.notificados and isolado.enviados == []


def test_ausente_depois_de_20_segundos_sem_mexer(monkeypatch):
    monkeypatch.setattr(cc, "JANELA_ATIVO_S", 20.0)
    _parado(monkeypatch, 15)
    assert cc.vitor_no_pc() is True
    _parado(monkeypatch, 20)
    assert cc.vitor_no_pc() is True
    _parado(monkeypatch, 21)
    assert cc.vitor_no_pc() is False


def test_janela_padrao_e_curta():
    import os
    if "EMILY_CHAMADO_ATIVO_S" in os.environ:
        pytest.skip("janela sobrescrita por variável de ambiente")
    assert cc.JANELA_ATIVO_S == 20.0


def test_longe_do_pc_chama_o_celular_com_personalidade(monkeypatch, isolado):
    _parado(monkeypatch, 900)
    assert cc.abrir("b" * 32, "Qual mod eu instalo?", vigiar=False) == "celular"
    d = isolado.enviados[0]
    assert d["id"] == "b" * 32 and d["tipo"] == "duvida"
    assert "Vitor" in d["chamada"] and d["bronca"] and "Qual mod" in d["assunto"]
    assert isolado.notificados == []


def test_video_tocando_sem_mexer_conta_como_presente(monkeypatch):
    monkeypatch.setattr(presenca_pc, "_ultima_entrada", time.time() - 1000)
    monkeypatch.setattr(presenca_pc, "_ultimo_uso_emily", time.time() - 1000)
    monkeypatch.setattr(presenca_pc, "_ultima_midia", time.time())
    assert presenca_pc.ativo() is True
    assert cc.vitor_no_pc() is True             # mídia rolando = ele tá perto


def test_midia_pausada_ha_mais_de_20s_conta_como_longe(monkeypatch, isolado):
    monkeypatch.setattr(cc, "JANELA_ATIVO_S", 20.0)
    monkeypatch.setattr(presenca_pc, "_ultima_entrada", time.time() - 1000)
    monkeypatch.setattr(presenca_pc, "_ultimo_uso_emily", 0.0)
    monkeypatch.setattr(presenca_pc, "_ultima_midia", time.time() - 25)
    assert cc.vitor_no_pc() is False
    assert cc.abrir("m" * 32, "Qual mod eu instalo?", vigiar=False) == "celular"
    assert isolado.enviados and isolado.notificados == []


def test_permissao_resume_sem_ler_o_comando(monkeypatch, isolado):
    _parado(monkeypatch, 900)
    cc.abrir("c" * 32, "Permitir esta ação?", aprovacao=True, titulo="Permitir esta ação?",
             detalhe="executar_terminal(comando=rm -rf ~/.cache/BraveSoftware)", vigiar=False)
    assunto = isolado.enviados[0]["assunto"]
    assert "rm -rf" not in assunto and "~/.cache" not in assunto
    assert "apagar a pasta de cache" in assunto and "sim ou não" in assunto


def test_resumo_com_cara_de_comando_cai_no_resumo_simples(monkeypatch):
    monkeypatch.setattr(cc, "resumidor", lambda t: "rodar sudo dnf install foo")
    r = cc.resumir_acao("Permitir?", "executar_terminal(comando=sudo dnf install foo)")
    assert "sudo" not in r and "executar terminal" in r


def test_sumiu_do_pc_sem_responder_sobe_pro_celular(monkeypatch, isolado):
    estado = {"parado": 5}
    monkeypatch.setattr(presenca_pc, "segundos_sem_mexer", lambda agora=None: estado["parado"])
    assert cc.abrir("d" * 32, "Pergunta", vigiar=True) == "pc"
    time.sleep(0.15)
    assert isolado.enviados == []
    estado["parado"] = 600
    for _ in range(40):
        if isolado.enviados:
            break
        time.sleep(0.05)
    assert len(isolado.enviados) == 1
    cc.fechar("d" * 32)


@pytest.mark.parametrize("fala,esperado", [
    ("sim, pode fazer", "sim"), ("pode", "sim"), ("libera aí", "sim"),
    ("não", "nao"), ("Não, para com isso", "nao"), ("nem pensar", "nao"),
    ("pode sim", "sim"), ("hã?", ""), ("", ""),
])
def test_interpretar_sim_nao(fala, esperado):
    assert cc.interpretar_sim_nao(fala) == esperado


def test_resposta_do_celular_na_permissao(monkeypatch, isolado):
    _parado(monkeypatch, 900)
    t = "e" * 32
    cc.abrir(t, "Permitir?", aprovacao=True, detalhe="abrir_app(nome=x)", vigiar=False)
    r = cc.responder_do_celular(t, "sei lá")
    assert r["entendido"] is False and cc.resposta(t) is None
    r = cc.responder_do_celular(t, "pode sim")
    assert r["entendido"] is True and cc.resposta(t) == "sim"
    # Resposta repetida não muda nada.
    assert cc.responder_do_celular(t, "não")["ok"] is False and cc.resposta(t) == "sim"


def test_respondeu_no_pc_avisa_o_celular_pra_parar(monkeypatch, isolado):
    _parado(monkeypatch, 900)
    t = "f" * 32
    cc.abrir(t, "Pergunta", vigiar=False)
    cc.fechar(t)
    for _ in range(40):
        if len(isolado.enviados) == 2:
            break
        time.sleep(0.02)
    assert isolado.enviados[-1] == {"id": t, "tipo": "fim"}


def test_respondida_antes_do_chamado_abrir_nao_chama_ninguem(monkeypatch, isolado):
    _parado(monkeypatch, 900)
    t = "9" * 32
    cc.fechar(t)                       # respondeu no PC enquanto o resumo era gerado
    assert cc.abrir(t, "Pergunta", vigiar=False) == ""
    assert isolado.enviados == [] and cc.ativos() == []


def test_resumo_lento_nao_trava_o_cancelar(monkeypatch, isolado):
    _parado(monkeypatch, 900)
    monkeypatch.setattr(cc, "resumidor", lambda texto: time.sleep(3) or "fazer algo")
    janela = _Janela()
    monkeypatch.setattr(interface_web, "_api_ativa", lambda: SimpleNamespace(_j=janela))
    cancelar = threading.Event()
    saida = {}
    th = threading.Thread(target=lambda: saida.update(r=interface_web.pedir_aprovacao(
        {"titulo": "Permitir?", "detalhe": "abrir_app(nome=x)"}, cancelar=cancelar)))
    th.start()
    _esperar_ticket(janela, "aprovacao")
    cancelar.set()
    th.join(1)
    assert saida.get("r") == "nao"


# ── Integração com as esperas da interface ──────────────────────────

class _Janela:
    _janela = True
    _visivel = True
    _cid = "t"

    def __init__(self):
        self.eventos, self.conversa = [], []

    def _push(self, nome, dados):
        self.eventos.append((nome, dados))

    def _registrar_na_conversa(self, papel, texto, **_kwargs):
        self.conversa.append((papel, texto))

    def add_mensagem_usuario(self, *_):
        pass


def _esperar_ticket(janela, evento, chamado=False):
    for _ in range(150):
        for nome, d in janela.eventos:
            if nome == evento and (not chamado or d["id"] in cc.ativos()):
                return d["id"]
        time.sleep(0.02)
    raise AssertionError("cartão não apareceu")


def test_pergunta_respondida_pelo_celular_libera_a_tarefa(monkeypatch, isolado):
    _parado(monkeypatch, 900)
    janela = _Janela()
    monkeypatch.setattr(interface_web, "_api_ativa", lambda: SimpleNamespace(_j=janela))
    saida = {}
    th = threading.Thread(target=lambda: saida.update(r=interface_web.perguntar_usuario_tarefa("Qual mod?")))
    th.start()
    ticket = _esperar_ticket(janela, "pergunta_usuario", chamado=True)
    assert cc.responder_do_celular(ticket, "o de câmera")["entendido"]
    th.join(3)
    assert saida["r"] == "o de câmera"
    assert ("user", "o de câmera") in janela.conversa
    assert ("pergunta_usuario_fim", {"id": ticket}) in janela.eventos


def test_aprovacao_negada_pelo_celular(monkeypatch, isolado):
    _parado(monkeypatch, 900)
    janela = _Janela()
    monkeypatch.setattr(interface_web, "_api_ativa", lambda: SimpleNamespace(_j=janela))
    saida = {}
    th = threading.Thread(target=lambda: saida.update(r=interface_web.pedir_aprovacao(
        {"titulo": "Permitir esta ação?", "detalhe": "executar_terminal(comando=reboot)"})))
    th.start()
    ticket = _esperar_ticket(janela, "aprovacao", chamado=True)
    cc.responder_do_celular(ticket, "não, nem pensar")
    th.join(3)
    assert saida["r"] == "nao"


def test_falha_no_chamado_nao_derruba_a_pergunta(monkeypatch):
    janela = _Janela()
    monkeypatch.setattr(interface_web, "_api_ativa", lambda: SimpleNamespace(_j=janela))
    monkeypatch.setattr(cc, "abrir", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    saida = {}
    th = threading.Thread(target=lambda: saida.update(r=interface_web.perguntar_usuario_tarefa("Oi?")))
    th.start()
    ticket = _esperar_ticket(janela, "pergunta_usuario")
    janela_api = interface_web.Api.__new__(interface_web.Api)
    janela_api._j = janela
    assert janela_api.responder_pergunta_usuario(ticket, "tudo certo")
    th.join(3)
    assert saida["r"] == "tudo certo"


# ── Rotas ───────────────────────────────────────────────────────────

def test_rotas_do_servidor_exigem_token(monkeypatch, isolado):
    import servidor
    monkeypatch.setattr(servidor, "_PONTE_TOKEN", "segredo")
    c = servidor.app.test_client()
    t = "a1" * 16
    assert c.post("/chamado/responder", json={"id": t, "texto": "sim"}).status_code == 401
    assert c.get(f"/chamado/estado/{t}").status_code == 401
    h = {"Authorization": "Bearer segredo"}
    assert c.post("/chamado/responder", json={"id": "../x", "texto": "sim"}, headers=h).status_code == 400
    _parado(monkeypatch, 900)
    cc.abrir(t, "Pergunta?", vigiar=False)
    assert c.get(f"/chamado/estado/{t}", headers=h).get_json()["aberto"] is True
    r = c.post("/chamado/responder", json={"id": t, "texto": "pode ir"}, headers=h).get_json()
    assert r["ok"] and r["entendido"] and cc.resposta(t) == "pode ir"
    assert c.get(f"/chamado/estado/{t}", headers=h).get_json()["aberto"] is False


def test_rota_do_gateway_so_aceita_o_pc(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_HK_PERMANENTE", "0")
    monkeypatch.setenv("EMILY_BROWSER_PERMANENTE", "0")
    path = Path(__file__).resolve().parents[1] / "emily-gateway-service/emily_gateway.py"
    spec = importlib.util.spec_from_file_location("gateway_chamado_test", path)
    gw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gw)
    monkeypatch.setattr(gw, "_cfg", lambda k, d="": {"EMILY_PONTE_TOKEN": "s",
                                                     "EMILY_FIREBASE_SERVICE_ACCOUNT": "/k.json"}.get(k, d))
    enviados = []
    monkeypatch.setattr(gw, "enviar_push_dados", lambda dados, **k: enviados.append(dados) or {"name": "m"})
    c = gw.APP.test_client()
    h = {"Authorization": "Bearer s"}
    ok = {"id": "c" * 32, "tipo": "aprovacao", "chamada": "Vitor!", "bronca": "Demorou", "assunto": "Posso?"}
    assert c.post("/android/push/chamado", json=ok).status_code == 401
    assert c.post("/android/push/chamado", json=ok, headers={**h, "X-Forwarded-For": "1.2.3.4"}).status_code == 403
    assert c.post("/android/push/chamado", json=ok, headers=h,
                  environ_base={"REMOTE_ADDR": "10.0.0.5"}).status_code == 403
    assert c.post("/android/push/chamado", json={**ok, "tipo": "x"}, headers=h).status_code == 400
    assert c.post("/android/push/chamado", json={**ok, "assunto": ""}, headers=h).status_code == 400
    assert c.post("/android/push/chamado", json=ok, headers=h).status_code == 200
    assert c.post("/android/push/chamado", json={"id": "c" * 32, "tipo": "fim"}, headers=h).status_code == 200
    assert enviados[0]["type"] == "chamado" and enviados[0]["assunto"] == "Posso?"
    assert enviados[1] == {"type": "chamado", "id": "c" * 32, "tipo": "fim"}


def test_toast_windows_escapa_texto_e_codifica_comando():
    import base64
    cmd = cc._comando_toast_windows("Vitor's <PC>", "liga & atende")
    assert cmd[0].lower().startswith("powershell") and cmd[-2] == "-EncodedCommand"
    script = base64.b64decode(cmd[-1]).decode("utf-16-le")
    assert "Vitor''s &lt;PC&gt;" in script
    assert "liga &amp; atende" in script
    assert "ToastNotificationManager" in script


def test_notificacao_pc_no_windows_usa_toast(monkeypatch):
    chamados = []
    monkeypatch.setattr(cc.os, "name", "nt")
    monkeypatch.setattr(cc.subprocess, "Popen", lambda cmd, **kw: chamados.append(cmd))
    cc._notificar_pc_padrao("Oi", "Teste")
    assert len(chamados) == 1 and chamados[0][-2] == "-EncodedCommand"
