"""O aviso automático de arquivo novo nos Downloads foi desligado de vez."""
import ast
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _fonte(nome):
    return (RAIZ / nome).read_text(encoding="utf-8")


def _funcao(fonte, nome):
    arvore = ast.parse(fonte)
    for no in ast.walk(arvore):
        if isinstance(no, ast.FunctionDef) and no.name == nome:
            return no
    raise AssertionError(f"{nome} não encontrada")


def test_main_nao_registra_callback_de_aviso():
    src = _fonte("main.py")
    assert not re.search(r"^\s*automacao\.definir_callback_download\(", src, re.M)


def test_inicializar_nao_liga_o_monitor():
    src = _fonte("automacao.py")
    corpo = ast.unparse(_funcao(src, "inicializar"))
    assert "iniciar_monitor_downloads" not in corpo


def test_frases_nao_religam_o_monitor():
    src = _fonte("automacao.py")
    assert "return iniciar_monitor_downloads()" not in src


def _carregar_trecho_monitor():
    """Executa só o trecho do monitor, com dependências mínimas."""
    src = _fonte("automacao.py")
    arvore = ast.parse(src)
    nomes = {"MONITOR_DOWNLOADS_DESATIVADO", "_download_observer",
             "_download_callback", "_downloads_notificados",
             "_download_pendente", "_EXTENSOES_COMPACTADAS"}
    funcs = {"definir_callback_download", "_notificar_download_concluido",
             "iniciar_monitor_downloads", "parar_monitor_downloads"}
    partes = []
    for no in arvore.body:
        if isinstance(no, (ast.Assign, ast.AnnAssign)):
            alvos = no.targets if isinstance(no, ast.Assign) else [no.target]
            if any(getattr(a, "id", None) in nomes for a in alvos):
                partes.append(ast.unparse(no))
        elif isinstance(no, ast.FunctionDef) and no.name in funcs:
            partes.append(ast.unparse(no))
    ns = {"Optional": __import__("typing").Optional, "Path": Path,
          "_WATCHDOG_DISPONIVEL": True, "PASTA_MAP": {"downloads": [Path("/tmp")]}}

    class _ObserverProibido:
        def __init__(self, *a, **k):
            raise AssertionError("o monitor não pode ser criado")

    ns["Observer"] = _ObserverProibido
    ns["_MonitorDownloads"] = object
    exec("\n".join(partes), ns)
    return ns


def test_iniciar_monitor_nao_cria_observador():
    ns = _carregar_trecho_monitor()
    assert ns["MONITOR_DOWNLOADS_DESATIVADO"] is True
    msg = ns["iniciar_monitor_downloads"]()
    assert "desativado" in msg
    assert ns["_download_observer"] is None


def test_iniciar_para_um_monitor_que_ja_estava_vivo():
    ns = _carregar_trecho_monitor()

    class _Vivo:
        parado = False
        def is_alive(self): return not self.parado
        def stop(self): self.parado = True
        def join(self, timeout=None): pass

    vivo = _Vivo()
    ns["_download_observer"] = vivo
    ns["iniciar_monitor_downloads"]()
    assert vivo.parado
    assert ns["_download_observer"] is None


def test_notificacao_nao_fala_nem_manda_para_chat():
    ns = _carregar_trecho_monitor()
    avisos = []
    ns["definir_callback_download"](avisos.append)
    ns["_notificar_download_concluido"](Path("/tmp/video.mp4"))
    ns["_notificar_download_concluido"](Path("/tmp/pacote.zip"))
    assert avisos == []
    assert ns["_download_pendente"] is None
