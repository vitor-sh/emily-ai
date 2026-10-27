"""UI Automation no Windows: conversão de elementos e leitura com UIA falso."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import percepcao_ui  # noqa: E402


def test_conversao_de_botao_campo_e_senha():
    botao = percepcao_ui.elemento_uia_para_bruto(50000, " Salvar ", (100, 50, 180, 80))
    assert botao == {"papel": "botão", "nome": "Salvar", "x": 100, "y": 50, "largura": 80,
                     "altura": 30, "posicao_confiavel": True, "habilitado": True}
    campo = percepcao_ui.elemento_uia_para_bruto(50004, "", (0, 0, 200, 30), ajuda="Pesquisar")
    assert campo["papel"] == "campo" and campo["nome"] == "Pesquisar"
    vazio = percepcao_ui.elemento_uia_para_bruto(50004, "", (0, 0, 200, 30))
    assert vazio["nome"] == "(vazio)"
    senha = percepcao_ui.elemento_uia_para_bruto(50004, "Senha", (0, 0, 200, 30), senha=True)
    assert senha["papel"] == "campo de senha"


def test_conversao_descarta_o_que_nao_aponta():
    assert percepcao_ui.elemento_uia_para_bruto(50033, "Painel", (0, 0, 50, 50)) is None
    assert percepcao_ui.elemento_uia_para_bruto(50000, "Ok", (0, 0, 50, 50), fora_da_tela=True) is None
    assert percepcao_ui.elemento_uia_para_bruto(50000, "", (0, 0, 50, 50)) is None
    assert percepcao_ui.elemento_uia_para_bruto(50000, "Ok", (0, 0, 2, 50)) is None
    desligado = percepcao_ui.elemento_uia_para_bruto(50000, "Ok", (0, 0, 50, 50), habilitado=False)
    assert desligado["habilitado"] is False


def _elemento(tipo, nome, ret, **extra):
    return SimpleNamespace(
        CachedControlType=tipo, CachedName=nome,
        CachedBoundingRectangle=SimpleNamespace(left=ret[0], top=ret[1], right=ret[2], bottom=ret[3]),
        CachedIsEnabled=extra.get("habilitado", True), CachedIsOffscreen=extra.get("fora", False),
        CachedIsPassword=False, CachedHelpText="",
    )


class _Lista:
    def __init__(self, itens):
        self.itens = itens
        self.Length = len(itens)

    def GetElement(self, i):
        return self.itens[i]


def test_leitor_uia_junta_janela_ativa_e_barra_de_tarefas(monkeypatch):
    por_janela = {
        11: _Lista([_elemento(50000, "Salvar", (100, 50, 180, 80)),
                    _elemento(50000, "Escondido", (0, 0, 40, 40), fora=True)]),
        22: _Lista([_elemento(50000, "Iniciar", (0, 1040, 48, 1080))]),
    }
    uia = SimpleNamespace(ElementFromHandle=lambda h: SimpleNamespace(
        FindAllBuildCache=lambda escopo, cond, cache: por_janela[h]))
    leitor = percepcao_ui.LeitorUIAutomation()
    leitor._preparado, leitor._uia = True, uia
    monkeypatch.setattr(percepcao_ui.LeitorUIAutomation, "_janelas", staticmethod(lambda: [11, 22]))
    nomes = [e["nome"] for e in leitor.ler({"left": 0, "top": 0, "width": 1920, "height": 1080})]
    assert nomes == ["Salvar", "Iniciar"]


def test_leitor_uia_fica_indisponivel_fora_do_windows():
    if os.name == "nt":
        return
    assert percepcao_ui.LeitorUIAutomation().disponivel() is False


def test_acessibilidade_no_windows_delega_pro_uia(monkeypatch):
    falso = SimpleNamespace(disponivel=lambda: True, ler=lambda g: [{"nome": "Ok"}])
    monkeypatch.setattr(percepcao_ui, "LeitorUIAutomation", lambda: falso)
    monkeypatch.setattr(percepcao_ui.os, "name", "nt")
    leitor = percepcao_ui.LeitorAcessibilidade()
    try:
        assert leitor.disponivel() is True
    finally:
        monkeypatch.undo()
    assert leitor.ler({"width": 10}) == [{"nome": "Ok"}]
