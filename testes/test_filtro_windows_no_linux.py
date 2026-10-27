import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="filtro do terminal Linux")


@pytest.fixture
def filtro(monkeypatch):
    import shutil
    import terminal

    instalados = {"pwsh": "/usr/bin/pwsh"}
    monkeypatch.setattr(shutil, "which", lambda nome: instalados.get(nome))
    return terminal._parece_windows_no_linux


@pytest.mark.parametrize("cmd", [
    "sudo dnf install -y powershell",
    "curl -sSL https://packages.microsoft.com/config/rhel/9/prod.repo | sudo tee /etc/yum.repos.d/microsoft.repo",
    "rpm -q powershell",
    "pwsh -NoProfile -Command Get-ChildItem",
    "echo New-Item",
    "grep -r Set-Content .",
    "wine C:\\\\Windows\\\\notepad.exe",
    "ls ~/Downloads && echo ok",
    "LANG=C python3 script.py",
])
def test_comandos_linux_passam(filtro, cmd):
    assert filtro(cmd) is False


@pytest.mark.parametrize("cmd", [
    "New-Item -ItemType Directory -Path ~/Teste",
    "powershell.exe -Command dir",
    "powershell -Command dir",
    "cmd /c dir",
    "ls && Remove-Item foo",
    "copy C:\\\\x D:\\\\y",
    "C:\\\\Windows\\\\notepad.exe",
])
def test_comandos_windows_barrados(filtro, cmd):
    assert filtro(cmd) is True


def test_executar_recusa_sem_rodar(monkeypatch, filtro):
    import terminal

    chamadas = []
    monkeypatch.setattr(terminal, "_rodar_shell", lambda *a: chamadas.append(a))
    texto, ok = terminal.executar("Remove-Item -Recurse ~/x")
    assert not ok and "Linux" in texto and chamadas == []
