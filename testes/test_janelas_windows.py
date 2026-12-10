"""Catálogo de apps e janelas do Windows: achar o app certo e a janela dele."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import janelas_windows as jw  # noqa: E402
from janelas_windows import App, Janela  # noqa: E402

APPS = [
    App("Steam", r"C:\Program Files (x86)\Steam\steam.exe", "steam.exe"),
    App("Steam Support Center", "https://help.steampowered.com/"),
    App("Bloco de notas", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"),
    App("Visual Studio Code", r"C:\Users\x\AppData\Local\Programs\Microsoft VS Code\Code.exe", "code.exe"),
    App("Discord", "com.squirrel.Discord.Discord"),
    App("Windows PowerShell", "{1AC14E77}\\WindowsPowerShell\\v1.0\\powershell.exe", "powershell.exe"),
    App("Windows PowerShell ISE", "{1AC14E77}\\WindowsPowerShell\\v1.0\\powershell_ise.exe"),
    App("Configurações", "windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows.immersivecontrolpanel"),
]


@pytest.mark.parametrize("pedido, esperado", [
    ("steam", "Steam"),
    ("Steam", "Steam"),
    ("notepad", "Bloco de notas"),
    ("bloco de notas", "Bloco de notas"),
    ("vscode", "Visual Studio Code"),
    ("code", "Visual Studio Code"),
    ("discord", "Discord"),
    ("configuracoes", "Configurações"),
    ("settings", "Configurações"),
])
def test_resolver_app_acha_o_app_certo(pedido, esperado):
    app, candidatos = jw.resolver_app(pedido, APPS)
    assert app is not None and app.nome == esperado
    assert candidatos == []


def test_nome_ambiguo_devolve_candidatos_sem_escolher():
    app, candidatos = jw.resolver_app("powershell", APPS)
    assert app is None
    assert {c.nome for c in candidatos} == {"Windows PowerShell", "Windows PowerShell ISE"}


def test_nome_inexistente_nao_inventa():
    assert jw.resolver_app("photoshop", APPS) == (None, [])
    assert jw.resolver_app("", APPS) == (None, [])


@pytest.mark.parametrize("nome", ["powershell", "PowerShell", "Windows PowerShell", "prompt de comando", "cmd",
                                  "terminal", "Bitwarden", "executar"])
def test_terminais_e_cofres_de_senha_ficam_bloqueados(nome):
    assert jw.bloqueado(nome)


@pytest.mark.parametrize("nome", ["steam", "discord", "bloco de notas"])
def test_apps_comuns_nao_sao_bloqueados(nome):
    assert not jw.bloqueado(nome)


JANELAS = [
    Janela(10, "Steam", 1, "steamwebhelper.exe", area=900_000),
    Janela(11, "Amigos", 1, "steamwebhelper.exe", area=120_000),
    Janela(20, "projeto - Visual Studio Code", 2, "code.exe", area=2_000_000),
    Janela(30, "Sem título - Bloco de notas", 3, "notepad.exe", area=500_000),
    Janela(40, "Discord | #geral", 4, "discord.exe", area=1_500_000),
    Janela(50, "Steam - vídeo no YouTube - Brave", 5, "brave.exe", area=2_100_000),
]


def test_janela_do_app_vem_pelo_processo_e_a_maior_primeiro():
    achadas = jw.janelas_do_app("steam", JANELAS)
    # A aba do Brave com "Steam" no título não conta: o processo decide.
    assert [j.hwnd for j in achadas] == [10, 11]


def test_janela_do_app_pelo_exe_do_catalogo():
    app = App("Meu Editor", r"C:\x\editor.exe", "editor.exe")
    janelas = JANELAS + [Janela(60, "doc.txt", 6, "editor.exe", area=10)]
    assert [j.hwnd for j in jw.janelas_do_app(app, janelas)] == [60]


def test_sem_processo_conhecido_procura_pelo_titulo():
    janelas = [Janela(70, "Planilha1 - LibreOffice Calc", 7, "soffice.bin", area=10)]
    assert [j.hwnd for j in jw.janelas_do_app("LibreOffice Calc", janelas)] == [70]
    assert jw.janelas_do_app("Photoshop", janelas) == []


def test_abrir_ou_focar_traz_a_janela_existente_sem_abrir_de_novo(monkeypatch):
    monkeypatch.setattr(jw.os, "name", "nt")
    monkeypatch.setattr(jw, "apps_instalados", lambda forcar=False: list(APPS))
    monkeypatch.setattr(jw, "janelas_abertas", lambda: list(JANELAS))
    trazidas, lancados = [], []
    monkeypatch.setattr(jw, "trazer_para_frente", lambda hwnd, tempo=1.5: trazidas.append(hwnd) or True)
    monkeypatch.setattr(jw, "_lancar", lambda app: lancados.append(app))

    r = jw.abrir_ou_focar("steam")

    assert r.ok and r.janela.hwnd == 10
    assert trazidas == [10] and lancados == []


def test_abrir_ou_focar_lanca_pelo_catalogo_e_espera_a_janela(monkeypatch):
    monkeypatch.setattr(jw.os, "name", "nt")
    monkeypatch.setattr(jw, "apps_instalados", lambda forcar=False: list(APPS))
    monkeypatch.setattr(jw.time, "sleep", lambda s: None)
    chamadas = {"n": 0}

    def abertas():
        chamadas["n"] += 1
        if chamadas["n"] < 3:
            return [j for j in JANELAS if j.processo != "discord.exe"]
        return list(JANELAS)

    monkeypatch.setattr(jw, "janelas_abertas", abertas)
    lancados, trazidas = [], []
    monkeypatch.setattr(jw, "_lancar", lambda app: lancados.append(app.nome))
    monkeypatch.setattr(jw, "trazer_para_frente", lambda hwnd, tempo=1.5: trazidas.append(hwnd) or True)

    r = jw.abrir_ou_focar("discord", tempo=5)

    assert r.ok and r.janela.hwnd == 40
    assert lancados == ["Discord"] and trazidas == [40]


def test_abrir_ou_focar_recusa_ambiguo_e_bloqueado(monkeypatch):
    monkeypatch.setattr(jw.os, "name", "nt")
    monkeypatch.setattr(jw, "apps_instalados", lambda forcar=False: list(APPS))
    monkeypatch.setattr(jw, "janelas_abertas", lambda: [])
    monkeypatch.setattr(jw, "_lancar", lambda app: pytest.fail("não devia abrir nada"))

    assert not jw.abrir_ou_focar("powershell").ok
    ambiguo = jw.abrir_ou_focar("windows")
    assert not ambiguo.ok and "ambíguo" in ambiguo.mensagem and ambiguo.candidatos
    inexistente = jw.abrir_ou_focar("photoshop")
    assert not inexistente.ok and "listar_apps" in inexistente.mensagem


def test_lancar_usa_o_id_do_menu_iniciar(monkeypatch):
    chamado = {}
    monkeypatch.setattr(jw.subprocess, "Popen", lambda args, **kw: chamado.setdefault("args", args))
    jw._lancar(App("Bloco de notas", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"))
    assert chamado["args"] == ["explorer.exe", "shell:AppsFolder\\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"]
