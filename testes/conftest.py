"""Testes não herdam a conexão privada de produção do computador."""
import os
import tempfile
from pathlib import Path

import pytest

# ─── Isolamento dos dados reais ───────────────────────────────────────────
# Vários módulos calculam caminhos com Path.home() quando são importados
# (ex.: o segredo da ponte do navegador). Se um teste importar um deles com
# o HOME real, pode regravar arquivo de produção, como já aconteceu com o
# gateway. Por isso o HOME vira uma pasta temporária ANTES de qualquer
# módulo da Emily ser importado (o conftest carrega antes dos testes). Os
# pacotes do usuário continuam visíveis: o site-packages já está no sys.path.
_HOME_REAL = Path(os.environ.get("EMILY_HOME_REAL") or os.path.expanduser("~")).resolve()
_DADOS_REAIS = _HOME_REAL / ".local" / "share" / "emily"
# HOME falso global é opcional (EMILY_TESTES_ISOLAR=1): ligado por padrão ele
# quebrava 40 testes que leem de propósito a instalação e a config reais
# (pacote dist/, provedor do modelo, memória). O detector abaixo roda sempre
# e aponta o arquivo exato se algum teste gravar nos dados reais.
_ISOLAR = os.environ.get("EMILY_TESTES_ISOLAR") == "1"

# O provedor escolhido no processo real (ex.: EMILY_PROVEDOR_LLM=omniroute) só
# existe se o .env com a seção dele estiver ao lado do código. Numa cópia sem
# .env (cópia de envio, CI), a variável herdada derrubaria o import do llm.
if not (Path(__file__).resolve().parent.parent / ".env").is_file() and not os.getenv("EMILY_CONFIG_FILE"):
    os.environ.pop("EMILY_PROVEDOR_LLM", None)
if _ISOLAR:
    _HOME_TESTE = Path(tempfile.mkdtemp(prefix="emily-testes-home-"))
    for _sub in ("Downloads", "Documentos", "Imagens", "Desktop", ".config", ".cache",
                 ".local/share", ".local/state"):
        (_HOME_TESTE / _sub).mkdir(parents=True, exist_ok=True)
    os.environ["EMILY_HOME_REAL"] = str(_HOME_REAL)
    os.environ["HOME"] = str(_HOME_TESTE)
    if os.name == "nt":
        # No Windows o Path.home() lê USERPROFILE, não HOME; e os dados de
        # app ficam em APPDATA/LOCALAPPDATA.
        for _sub in ("AppData/Roaming", "AppData/Local"):
            (_HOME_TESTE / _sub).mkdir(parents=True, exist_ok=True)
        # O Chromium do Playwright mora em LOCALAPPDATA\ms-playwright; sem isso
        # a pasta falsa esconde o navegador já instalado.
        _local_real = os.environ.get("LOCALAPPDATA")
        if _local_real and not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(_local_real) / "ms-playwright")
        os.environ["USERPROFILE"] = str(_HOME_TESTE)
        os.environ["APPDATA"] = str(_HOME_TESTE / "AppData/Roaming")
        os.environ["LOCALAPPDATA"] = str(_HOME_TESTE / "AppData/Local")
    os.environ["XDG_CONFIG_HOME"] = str(_HOME_TESTE / ".config")
    os.environ["XDG_CACHE_HOME"] = str(_HOME_TESTE / ".cache")
    os.environ["XDG_DATA_HOME"] = str(_HOME_TESTE / ".local/share")
    os.environ["XDG_STATE_HOME"] = str(_HOME_TESTE / ".local/state")
else:
    _HOME_TESTE = _HOME_REAL

# Pastas de trabalho das sessões de programação ficam DENTRO dos dados reais;
# elas mudam o tempo todo e não são dado do Vitor.
_IGNORAR_DADOS = ("programacao", "caixa_de_areia", "logs", "__pycache__",
                  "codigo-oracle-espelho")


def _retrato_dados_reais() -> dict:
    retrato = {}
    if not _DADOS_REAIS.is_dir():
        return retrato
    for raiz, dirs, arquivos in os.walk(_DADOS_REAIS):
        rel = Path(raiz).relative_to(_DADOS_REAIS)
        if rel.parts and rel.parts[0] in _IGNORAR_DADOS:
            dirs[:] = []
            continue
        for nome in arquivos:
            p = Path(raiz) / nome
            try:
                st = p.stat()
            except OSError:
                continue
            retrato[str(p)] = (st.st_mtime_ns, st.st_size)
    return retrato


def pytest_sessionstart(session):
    session.config._emily_retrato_dados = _retrato_dados_reais()
    session.config._emily_inicio_ns = __import__("time").time_ns()


def pytest_sessionfinish(session, exitstatus):
    antes = getattr(session.config, "_emily_retrato_dados", None)
    if antes is None:
        return
    inicio = session.config._emily_inicio_ns
    depois = _retrato_dados_reais()
    # Só conta o que mudou DURANTE a bateria; a Emily rodando ao lado também
    # grava, então isto avisa em vez de reprovar e mostra o caminho exato.
    mexidos = sorted(
        p for p, info in depois.items()
        if (antes.get(p) != info and info[0] >= inicio)
    )
    novos = sorted(p for p in depois if p not in antes)
    suspeitos = sorted(set(mexidos) | set(novos))
    if suspeitos:
        rep = session.config.pluginmanager.get_plugin("terminalreporter")
        linhas = "\n".join(f"  {p}" for p in suspeitos[:20])
        msg = ("\nAVISO: arquivos nos dados reais da Emily mudaram durante os testes "
               "(pode ser a Emily rodando ao lado, ou um teste vazando):\n" + linhas + "\n")
        if rep:
            rep.write_line(msg)
        else:
            print(msg)


@pytest.fixture(autouse=True)
def backups_do_editor_fora_dos_dados(monkeypatch, request, tmp_path):
    """editor_assistant grava backup em ~/.local/share/emily/editor-ai-backups
    quando aplica; nos testes isso ia parar nos dados reais (o detector pegou)."""
    if "editor" not in request.node.nodeid:
        return
    casa = tmp_path / "home-editor"
    casa.mkdir()
    monkeypatch.setenv("HOME", str(casa))


@pytest.fixture(autouse=True)
def home_isolado():
    """Com isolamento ligado, confere que nenhum teste devolveu o HOME real."""
    if _ISOLAR:
        assert Path.home() == _HOME_TESTE, "um teste trocou o HOME de volta pro real"
    yield

@pytest.fixture(autouse=True)
def isolate_cloud_host(monkeypatch, tmp_path):
    import cloud_runtime_client
    monkeypatch.setattr(cloud_runtime_client, 'CONFIG', tmp_path/'cloud-host.json')


@pytest.fixture(autouse=True)
def sem_fontes_gratis_de_verdade(monkeypatch, request):
    """A pesquisa junta fontes grátis da internet (fontes_extras). Nos testes
    elas ficam vazias por padrão, para nenhum teste depender de rede; quem
    testa as próprias fontes usa a marca `fontes_reais`."""
    if request.node.get_closest_marker("fontes_reais"):
        return
    import fontes_extras
    monkeypatch.setattr(fontes_extras, "coletar", lambda tarefas, prazo_s=10: {})


@pytest.fixture(autouse=True)
def chamado_sem_efeito_real(monkeypatch):
    """Perguntas e aprovações abertas nos testes nunca chamam o celular, o
    notify-send nem o modelo de verdade."""
    import chamado_celular
    monkeypatch.setattr(chamado_celular, "_chamados", {})
    monkeypatch.setattr(chamado_celular, "_fechados", set())
    monkeypatch.setattr(chamado_celular, "enviar_celular", lambda dados: True)
    monkeypatch.setattr(chamado_celular, "notificar_pc", lambda titulo, texto: None)
    monkeypatch.setattr(chamado_celular, "resumidor", lambda texto: "")
    monkeypatch.setattr(chamado_celular, "tv_assistindo", lambda: False)
    monkeypatch.setattr(chamado_celular, "enviar_tv", lambda dados: True)
    monkeypatch.setattr(chamado_celular, "eventos_tv", lambda desde: [])


def pytest_configure(config):
    config.addinivalue_line("markers", "fontes_reais: o teste controla as fontes grátis da pesquisa por conta própria")
