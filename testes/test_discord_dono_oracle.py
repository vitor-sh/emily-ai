"""Discord na Oracle: o Vitor (por ID) usa as ferramentas que não dependem do PC."""
import types

import pytest

import ferramentas
import mesa_ferramentas as mf
import progresso_discord as pd
from cloud_runtime_client import ferramenta_local_na_nuvem


@pytest.fixture(autouse=True)
def _modo_oracle(monkeypatch):
    # Só durante cada teste: não pode vazar pros outros arquivos da suíte.
    monkeypatch.setenv("EMILY_RUNTIME_CLOUD", "1")


def _f(nome):
    return ferramentas.CATALOGO[nome]


def test_ferramentas_sem_pc_rodam_na_oracle():
    for nome in ("controlar_luz", "controlar_tomada", "agendar_casa", "casa_estado",
                 "pesquisar_internet", "guardar_fato", "lembrar_fatos",
                 "programacao_iniciar", "programacao_editar", "programacao_aplicar",
                 "oracle_status"):
        assert ferramenta_local_na_nuvem(_f(nome)), nome


def test_ferramentas_do_pc_continuam_indo_pro_pc():
    for nome in ("executar_terminal", "abrir_app", "ler_arquivo", "deletar_arquivo"):
        assert not ferramenta_local_na_nuvem(_f(nome)), nome


def test_github_depende_do_token_local(monkeypatch):
    import github_api
    monkeypatch.setattr(github_api, "GITHUB_TOKEN", "x")
    assert ferramenta_local_na_nuvem(_f("github_pesquisar_projetos"))
    monkeypatch.setattr(github_api, "GITHUB_TOKEN", "")
    assert not ferramenta_local_na_nuvem(_f("github_pesquisar_projetos"))


def test_mesa_do_dono_no_servidor_alcanca_casa_e_codigo():
    mesa = mf.mesa_discord(eh_dono=True, falada_na_call=False)
    for nome in ("controlar_luz", "agendar_casa", "programacao_iniciar",
                 "github_pesquisar_projetos", "banir_membro_discord"):
        assert nome in mesa.permitidas, nome


def test_terceiro_no_servidor_nao_alcanca_casa_nem_codigo():
    mesa = mf.mesa_discord(eh_dono=False, falada_na_call=False)
    for nome in ("controlar_luz", "controlar_tomada", "programacao_iniciar",
                 "executar_terminal", "guardar_fato"):
        assert nome not in mesa.permitidas, nome
    call = mf.mesa_discord(eh_dono=False, falada_na_call=True)
    assert "controlar_luz" not in call.permitidas


def _painel(animado):
    msg = types.SimpleNamespace(channel=None)
    return pd.Painel(msg, None, teto=3600 if animado else 300, animado=animado)


def test_painel_do_dono_tem_cabecalho_de_codigo_e_comentario():
    p = _painel(True)
    p.evento("ferramenta", {"nome": "programacao_iniciar", "args": {}})
    p.evento("fala", {"texto": "achei a trava no cliente da Oracle"})
    with p._lock:
        texto = p._desenhar()
    assert "mexendo no código" in texto
    assert "*achei a trava no cliente da Oracle*" in texto
    primeira_ferramenta = texto.splitlines()[1]
    assert primeira_ferramenta.split()[1] in pd._QUADROS
    p.finalizar()
    with p._lock:
        assert "pronto" in p._desenhar()


def test_comentar_nao_vira_linha_duplicada():
    p = _painel(True)
    p.evento("ferramenta", {"nome": "programacao_comentar", "args": {"texto": "oi"}})
    p.evento("fala", {"texto": "oi"})
    assert len(p._linhas) == 1


def test_painel_de_terceiro_continua_simples():
    p = _painel(False)
    p.evento("ferramenta", {"nome": "ver_canais_discord", "args": {}})
    with p._lock:
        texto = p._desenhar()
    assert "trabalhando" not in texto and "passos" not in texto
    assert texto.startswith("-# ◌")
    assert p._teto == 300
