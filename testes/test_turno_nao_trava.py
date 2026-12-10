"""A Emily não pode pausar uma tarefa que deu certo.

Caso real (10/12, wiki do Genshin): numa retomada, os primeiros passos refaziam
o caminho já conhecido e contavam como repetição. Depois, com o resultado
pronto, a revisão pedia "continue" a cada volta, o rascunho era retido sem
nenhuma ferramenta e cada volta somava uma tentativa sem avanço, até a tarefa
ser pausada com a mensagem genérica de estagnação. Os rascunhos retidos ainda
iam para o histórico como falas da Emily, e o modelo passou a responder
"Tua mensagem chegou vazia, Vitor".
"""
import pytest

from orcamento_agente import OrcamentoAgente


def _orcamento_com(evidencias):
    anterior = OrcamentoAgente()
    anterior.registrar(evidencias)
    novo = OrcamentoAgente()
    novo.retomar(anterior.checkpoint())
    return novo


def test_retomada_pode_rever_o_caminho_conhecido_sem_contar_repeticao():
    vistas = [bytes([i]) * 32 for i in range(3)]
    orc = _orcamento_com(vistas)
    for ev in vistas:
        assert orc.registrar([ev]) is False
        assert orc.sem_avanco == 0
    assert not orc.interromper()


def test_retomada_ainda_para_um_laco_de_repeticao_de_verdade():
    vista = bytes([7]) * 32
    orc = _orcamento_com([vista])
    for _ in range(orc.repeticoes + 3):
        orc.registrar([vista])
    assert orc.interromper()


class Fluxo:
    def __init__(self, chamadas=(), texto=""):
        self.chamadas = list(chamadas)
        self.preambulo = ""
        self._texto = texto

    def quer_ferramenta(self):
        return bool(self.chamadas)

    def texto(self):
        return iter([self._texto])

    def texto_integral(self):
        return self._texto


def _preparar(monkeypatch, fluxos, revisoes):
    import ferramentas
    import llm
    import modelo
    import politica_agente
    vistos = []

    def chamar(mensagens, *_a, **_kw):
        vistos.append([dict(m) for m in mensagens])
        return next(fluxos)

    monkeypatch.setattr(llm, "chamar_com_ferramentas", chamar)
    monkeypatch.setattr(ferramentas, "executar_estruturado", lambda _n, _a, contexto=None:
                        ferramentas.ResultadoFerramenta("Página aberta: Wikipédia", ok=True, mudou=True))
    monkeypatch.setattr(politica_agente, "revisar_se_preciso", lambda *_a, **_kw: next(revisoes))
    monkeypatch.setattr(modelo, "_mensagens_para_turno", lambda *_a, **_kw: [{"role": "system", "content": "Teste"}])
    for nome in ("_emitir_fala", "_falar_aviso", "_registrar_memoria_unificada",
                 "registrar_ferramenta_executada", "_promessa_pendente_consumir"):
        monkeypatch.setattr(modelo, nome, lambda *_a, **_kw: None)
    monkeypatch.setattr(modelo, "_memoria_unificada_ativa", lambda: True)
    return modelo, vistos


def test_revisao_que_pede_continue_sem_parar_nao_pausa_a_tarefa(monkeypatch):
    import llm
    resultado = "Testei o roteiro: o mapa trocou de página e a busca abriu."
    fluxos = iter([Fluxo([llm.ChamadaFerramenta("1", "navegador_interno_abrir",
                                                 '{"endereco":"https://pt.wikipedia.org"}')])]
                  + [Fluxo(texto=resultado) for _ in range(30)])
    revisoes = iter([{"continuar": True, "desfecho": "continuar", "texto": resultado}] * 30)
    modelo, vistos = _preparar(monkeypatch, fluxos, revisoes)
    anterior = list(modelo.historico)
    modelo.definir_historico([])
    try:
        resposta = modelo.conversar_com_ferramentas("Testa o navegador na Wikipédia", canal="web")
    finally:
        modelo.definir_historico(anterior)
    assert resposta.strip() == resultado
    assert "Não consegui produzir evidência" not in resposta
    # 1 volta com ferramenta + 1 resposta + no máximo 3 retenções.
    assert len(vistos) <= 1 + 1 + modelo.RETENCOES_MAXIMAS_RESPOSTA


def test_rascunho_retido_nao_vira_fala_da_emily_no_historico(monkeypatch):
    import llm
    textos = ["Rascunho um, ainda vou conferir.", "Rascunho dois, falta um passo.", "Pronto, conferi tudo."]
    fluxos = iter([Fluxo([llm.ChamadaFerramenta("1", "navegador_interno_abrir", '{"endereco":"https://x.org"}')])]
                  + [Fluxo(texto=t) for t in textos])
    revisoes = iter([{"continuar": True, "desfecho": "continuar", "texto": textos[0]},
                     {"continuar": True, "desfecho": "continuar", "texto": textos[1]},
                     {"continuar": False, "desfecho": "concluido", "texto": textos[2], "tarefa_encerrada": True}])
    modelo, vistos = _preparar(monkeypatch, fluxos, revisoes)
    anterior = list(modelo.historico)
    modelo.definir_historico([])
    try:
        resposta = modelo.conversar_com_ferramentas("Abre o site x", canal="web")
    finally:
        modelo.definir_historico(anterior)
    assert resposta.strip() == textos[2]
    ultima = vistos[-1]
    falas_emily = [m["content"] for m in ultima if m["role"] == "assistant" and m.get("content")]
    assert not any(t in falas_emily for t in textos[:2]), "rascunho retido não pode ir como fala dela"
    notas = [m["content"] for m in ultima if m["role"] == "system" and str(m.get("content", "")).startswith("RASCUNHO RETIDO")]
    assert len(notas) == 1 and textos[1] in notas[0], "só o rascunho mais recente fica, como nota"


def test_rascunho_que_so_promete_ganha_mais_chances_mas_nao_pausa(monkeypatch):
    import llm
    promessa = "Vou continuar."
    fluxos = iter([Fluxo([llm.ChamadaFerramenta("1", "navegador_interno_abrir", '{"endereco":"https://x.org"}')])]
                  + [Fluxo(texto=promessa) for _ in range(30)])
    revisoes = iter([{"continuar": True, "desfecho": "continuar", "texto": promessa}] * 30)
    modelo, vistos = _preparar(monkeypatch, fluxos, revisoes)
    anterior = list(modelo.historico)
    modelo.definir_historico([])
    try:
        resposta = modelo.conversar_com_ferramentas("Abre o site x", canal="web")
    finally:
        modelo.definir_historico(anterior)
    assert "Não consegui produzir evidência" not in resposta
    assert len(vistos) <= 1 + 1 + 2 * modelo.RETENCOES_MAXIMAS_RESPOSTA
