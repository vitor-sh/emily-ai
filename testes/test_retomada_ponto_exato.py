"""Parada (botão, falha ou laço sem avanço) guarda onde a tarefa estava e a
mensagem pro Vitor não leva instrução interna."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _exec(nome, args, texto="{}"):
    return SimpleNamespace(nome=nome, argumentos=args, escalonou=False, repetida=False,
                           resultado=SimpleNamespace(texto=texto, ok=True, mudou=True))


def test_pendente_guarda_sessao_e_plano_e_orienta_reuso(tmp_path, monkeypatch):
    import tarefa_pendente as tp
    monkeypatch.setattr(tp, "ROOT", tmp_path / "pend")
    monkeypatch.setattr(tp.contexto_chat, "archive", lambda msgs: "arq123")
    hist = [{"role": "user", "content": "corrige a rolagem"}]
    meta = {"sessoes_programacao": ["abc123"],
            "plano": [{"passo": "Ler código", "estado": "concluido"},
                      {"passo": "Editar tela", "estado": "em_andamento"}],
            "interrompido": True}
    tp.save("k", hist, hist + [{"role": "assistant", "content": "lendo"}], meta)
    msg = tp.restore("k", hist + [{"role": "user", "content": "continua"}])
    assert msg and msg["role"] == "system"
    texto = msg["content"]
    assert "abc123" in texto and "NÃO chame programacao_iniciar" in texto
    assert "[em_andamento] Editar tela" in texto
    assert "parada pelo Vitor" in texto


def test_pendente_sem_meta_continua_compativel(tmp_path, monkeypatch):
    import tarefa_pendente as tp
    monkeypatch.setattr(tp, "ROOT", tmp_path / "pend")
    monkeypatch.setattr(tp.contexto_chat, "archive", lambda msgs: "arq")
    hist = [{"role": "user", "content": "x"}]
    tp.save("k2", hist, hist)
    msg = tp.restore("k2", hist)
    assert msg and "Sessão de programação em uso" not in msg["content"]


# IDs reais têm 32 hexadecimais. retomada_programacao.sessoes_confirmadas só
# aceita esse formato, para um texto qualquer não virar sessão a retomar.
S1 = "a" * 32
S9 = "9" * 32


def test_meta_retomada_acha_sessao_por_argumento_e_por_resultado():
    import modelo
    import trabalho_codigo as tc
    tc._turnos.pop("t-meta", None)
    tc.atualizar_plano("t-meta", [{"passo": "A", "estado": "em_andamento"}])
    motor = SimpleNamespace(
        _contexto_execucao={"turno_id": "t-meta"},
        execucoes=[
            _exec("programacao_iniciar", {"objetivo": "x"}, json.dumps({"ok": True, "sessao": S1})),
            _exec("programacao_ler", {"sessao": S1, "arquivo": "a.py"}),
            _exec("ler_arquivo", {"caminho": "/x"}),
        ])
    meta = modelo._meta_retomada(motor, interrompido=True)
    assert meta["sessoes_programacao"] == [S1]
    assert meta["plano"] == [{"passo": "A", "estado": "em_andamento"}]
    assert meta["interrompido"] is True


def test_cancelamento_salva_ponto_em_vez_de_apagar(tmp_path, monkeypatch):
    import modelo
    import tarefa_pendente as tp
    monkeypatch.setattr(tp, "ROOT", tmp_path / "pend")
    monkeypatch.setattr(tp.contexto_chat, "archive", lambda msgs: "arq")
    hist = [{"role": "user", "content": "refatora"}]
    motor = SimpleNamespace(_contexto_execucao={"turno_id": "t-cancel"},
                            execucoes=[_exec("programacao_status", {"sessao": S9})])
    antes = list(modelo.historico)
    try:
        texto = modelo._encerrar_por_cancelamento(motor, "k3", hist + [], hist)
    finally:
        modelo.historico[:] = antes
    assert texto == ""
    msg = tp.restore("k3", hist)
    assert msg and S9 in msg["content"]


def test_pendencia_do_plano_continua_disponivel_para_o_modelo():
    import trabalho_codigo as tc
    tc._turnos.pop("t-ress", None)
    tc.atualizar_plano("t-ress", [{"passo": "Enviar log", "estado": "pendente"}])
    assert any("Enviar log" in p for p in tc.pendencias("t-ress"))
