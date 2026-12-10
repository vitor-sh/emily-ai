"""Reproduz a pausa do log de 09/12: leituras novas em tarefa de código e retomada.

Rodar: veja WINDOWS.md, seção "Testes".
"""
from types import SimpleNamespace as NS

from controle_programacao import ControleProgramacao, Fase
from orcamento_agente import OrcamentoAgente, evidencias_do_lote


def _exec(nome, args, texto):
    return NS(nome=nome, argumentos=args, repetida=False, escalonou=False,
              resultado=NS(ok=True, mudou=False, texto=texto, erro=None))


def _leituras(n):
    lote = []
    for i in range(n):
        if i % 2:
            lote.append(_exec("ler_arquivo", {"caminho": "navegador_interno.py", "inicio": i * 40},
                              f"trecho {i} do arquivo"))
        else:
            cmd = (f"git status --short; Get-ChildItem -Recurse web; "
                   f"Select-String -Path navegador_interno.py -Pattern 'def {i}'")
            lote.append(_exec("executar_terminal", {"comando": cmd, "pasta": "ws"},
                              f"Código de saída: 0\nTempo: 0.5 s\nSaída:\nlinha nova {i}"))
    return lote


def _rodar(controle, orcamento, execucoes):
    for e in execucoes:
        ev, aguardando = evidencias_do_lote([e], codigo=True)
        orcamento.registrar(ev, aguardando=aguardando)
        controle.observar([e], aguardando=aguardando)
        d = controle.direcao(entrega=True,
                             estagnou=orcamento.interromper() and not orcamento.aguardando,
                             inventario=orcamento.inventario_repetido)
        if d.fase is not Fase.TRABALHANDO:
            return d
    return None


def test_investigacao_com_leituras_novas_nao_pausa():
    controle, orcamento = ControleProgramacao(), OrcamentoAgente()
    assert _rodar(controle, orcamento, _leituras(40)) is None


def test_retomada_comeca_trabalhando():
    controle = ControleProgramacao()
    controle.retomar({"fase": "pausada", "sem_marco": 30, "tentativas": 8,
                      "repeticoes": 2, "consultas": [], "marcos": [], "achados": []})
    orcamento = OrcamentoAgente()
    orcamento.retomar({"sem_avanco": 7, "inventarios": 8, "apoio_sem_marco": 5, "evidencias": []})
    assert controle.direcao(entrega=True).fase is Fase.TRABALHANDO
    assert _rodar(controle, orcamento, _leituras(10)) is None


def test_varreduras_com_resultado_novo_contam_como_avanco():
    orcamento = OrcamentoAgente()
    for i in range(12):
        cmd = f"git status --short; Get-ChildItem -Recurse web{i}; Get-Process"
        e = _exec("executar_terminal", {"comando": cmd, "pasta": "ws"},
                  f"Código de saída: 0\nTempo: 0.5 s\nSaída:\nresultado {i}")
        ev, aguardando = evidencias_do_lote([e], codigo=True)
        orcamento.registrar(ev, aguardando=aguardando)
    assert orcamento.sem_avanco == 0 and not orcamento.interromper()


def test_mesmo_resultado_repetido_ainda_para():
    controle, orcamento = ControleProgramacao(), OrcamentoAgente()
    mesmo = [_exec("ler_arquivo", {"caminho": "a.py"}, "igual") for _ in range(12)]
    d = _rodar(controle, orcamento, mesmo)
    assert d is not None and d.fase is Fase.RECUPERANDO
