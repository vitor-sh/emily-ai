"""Separação entre perfil privado e perfil sem senha do instalador Windows."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys

import pytest

import acesso_windows
import emily_primeiro_inicio as inicio


@pytest.fixture(autouse=True)
def _ambiente_restaurado():
    """Aplicar um perfil muda variáveis globais; nunca contaminar outro teste."""
    antes = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(antes)


def configuracao(nome="Ana"):
    return {"schema": inicio.SCHEMA, "nome": nome, "provedor": "ollama",
            "base": "http://127.0.0.1:11434/v1", "modelo": "modelo-local", "chave": ""}


def test_verificador_nao_contem_senha_e_recusa_palpite():
    senha = "senha-mestra-de-teste"
    cfg = acesso_windows.gerar_verificador(senha, bytes(range(32)))
    assert senha not in json.dumps(cfg)
    assert cfg["hash"] == hashlib.pbkdf2_hmac(
        "sha256", senha.encode(), bytes(range(32)), acesso_windows.ITERACOES).hex()
    assert acesso_windows.senha_valida(senha, cfg)
    assert not acesso_windows.senha_valida("outra-senha", cfg)
    assert not acesso_windows.senha_valida("", cfg)


def test_credenciais_so_abrem_com_senha_e_detectam_alteracao():
    segredo = b"EMILY_PONTE_TOKEN=token-teste\nOUTRA_CHAVE=valor\n"
    cfg = acesso_windows.empacotar_privado("senha-mestra-de-teste", segredo)
    assert "token-teste" not in json.dumps(cfg)
    assert "EMILY_PONTE_TOKEN" not in json.dumps(cfg)
    assert acesso_windows.abrir_privado("senha-mestra-de-teste", cfg) == segredo
    assert acesso_windows.abrir_privado("senha-errada", cfg) is None
    cfg["conteudo"] = ("00" if cfg["conteudo"][:2] != "00" else "01") + cfg["conteudo"][2:]
    assert acesso_windows.abrir_privado("senha-mestra-de-teste", cfg) is None


def test_api_privada_nao_expoe_nome_e_so_desbloqueia_com_senha(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    perfil = tmp_path / "publico"
    cfg = configuracao()
    inicio._gravar(perfil, "configuracao.json", json.dumps({**cfg, "concluido": True}))
    verificador = acesso_windows.empacotar_privado(
        "senha-mestra-de-teste", b"EMILY_PONTE_TOKEN=token-teste\n")
    api = acesso_windows.ApiAcesso(perfil, verificador)
    assert "Ana" not in json.dumps(api.estado())
    assert api.entrar_privado("errada")["ok"] is False
    assert api.escolha == ""
    assert api.entrar_privado("senha-mestra-de-teste")["ok"] is True
    assert api.escolha == "privado"


def test_falha_ao_guardar_entrada_privada_nao_esconde_login(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    verificador = acesso_windows.empacotar_privado(
        "senha-mestra-de-teste", b"EMILY_PONTE_TOKEN=token-teste\n")
    api = acesso_windows.ApiAcesso(tmp_path, verificador)
    import acesso_memoria_windows
    monkeypatch.setattr(acesso_memoria_windows, "guardar",
                        lambda _: (_ for _ in ()).throw(OSError("sem acesso")))
    resultado = api.entrar_privado("senha-mestra-de-teste")
    assert not resultado["ok"]
    assert api.escolha == ""
    assert acesso_windows.ultima_escolha() == ""


def test_configuracao_visitante_usa_somente_pasta_separada(monkeypatch, tmp_path):
    publico = tmp_path / "visitante"
    monkeypatch.setenv("EMILY_PUBLIC_HOME", str(publico))
    monkeypatch.delenv("EMILY_PUBLIC_MODE", raising=False)
    assert inicio.pasta_perfil() == publico
    inicio._gravar(publico, "configuracao.json", json.dumps({**configuracao("Rafa"), "concluido": True}))
    cfg = inicio.carregar(publico)
    inicio.aplicar(publico, cfg)
    assert os.environ["EMILY_PUBLIC_MODE"] == "1"
    assert os.environ["EMILY_CONFIG_FILE"] == str(publico / "provedor.env")
    assert os.environ["EMILY_PUBLIC_CONFIG"] == str(publico / "configuracao.json")
    assert "Vitor" not in (publico / "provedor.env").read_text(encoding="utf-8")
    assert os.environ["EMILY_USUARIO"] == "Rafa"
    assert json.loads((publico / "configuracao.json").read_text())["nome"] == "Rafa"


def test_sincronizacao_nao_busca_token_nem_inicia_no_visitante(monkeypatch):
    import sincronizacao_desktop as sync
    monkeypatch.setenv("EMILY_PUBLIC_MODE", "1")
    monkeypatch.setenv("EMILY_PONTE_TOKEN", "token-que-nao-pode-ser-usado")
    monkeypatch.setenv("EMILY_SYNC_URL", "https://gateway.invalid")
    assert sync._config() == ("", "")
    assert not sync.sincronizar_uma_vez()
    assert not sync.sincronizar_preferencias_uma_vez()
    sync.iniciar()
    assert sync._thread is None


def test_todo_instalador_oferece_senha_e_visitante_sem_ler_env_privado(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    class OSWindows:
        name = "nt"
        environ = os.environ
        execv = os.execv
        replace = os.replace
        urandom = os.urandom
        getenv = os.getenv
    monkeypatch.setattr(acesso_windows, "os", OSWindows)
    monkeypatch.setattr(acesso_windows.sys, "frozen", True, raising=False)
    monkeypatch.setattr(acesso_windows.sys, "_MEIPASS", str(tmp_path), raising=False)
    (tmp_path / "acesso-privado.json").write_text(json.dumps(
        acesso_windows.empacotar_privado("senha-mestra-de-teste", b"TOKEN=nao-abrir\n")))
    publico = tmp_path / "visitante"
    monkeypatch.setenv("EMILY_PUBLIC_HOME", str(publico))
    monkeypatch.delenv("EMILY_PUBLIC_MODE", raising=False)
    monkeypatch.delenv("EMILY_ACESSO_PRIVADO", raising=False)  # Simula boot antes de qualquer perfil.
    inicio._gravar(publico, "configuracao.json", json.dumps({**configuracao("Rafa"), "concluido": True}))
    chamadas = []
    monkeypatch.setattr(acesso_windows, "_reabrir", lambda: chamadas.append("reabrir"))
    monkeypatch.setattr(acesso_windows, "_escolher", lambda perfil, verificador: ("visitante", None))
    acesso_windows.garantir_acesso()
    assert os.environ["EMILY_PUBLIC_MODE"] == "1"
    assert chamadas == ["reabrir"]
    assert (publico / "configuracao.json").is_file()
    assert "senha-mestra-de-teste" not in (publico / "provedor.env").read_text()


def test_troca_de_perfil_nao_passa_token_para_o_processo_visitante(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("EMILY_PUBLIC_MODE", "1")
    monkeypatch.setenv("EMILY_PONTE_TOKEN", "nao-carregar")
    monkeypatch.delenv("EMILY_ACESSO_PRIVADO", raising=False)
    chamadas = []
    monkeypatch.setattr(acesso_windows, "_reabrir", lambda: chamadas.append("reabrir"))
    acesso_windows.trocar_perfil()
    assert chamadas == ["reabrir"]
    assert acesso_windows.ultima_escolha() == ""
    assert not (tmp_path / "Emily" / "trocar-perfil.txt").exists()
    assert acesso_windows._destino_troca() == ""


def test_escolha_de_visitante_entra_direto_e_sair_volta_a_selecao(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    acesso_windows.lembrar_escolha("visitante")
    assert acesso_windows.ultima_escolha() == "visitante"
    assert (tmp_path / "Emily" / "ultimo-perfil.txt").read_text() == "visitante"
    acesso_windows.esquecer_escolha()
    assert acesso_windows.ultima_escolha() == ""
    assert not (tmp_path / "Emily" / "trocar-perfil.txt").exists()


def test_sair_nao_apaga_dados_nem_desbloqueio_de_outro_perfil(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    acesso_windows.lembrar_escolha("privado")
    (tmp_path / "Emily" / "perfil-privado.windows").write_bytes(b"dpapi-falso")
    (tmp_path / "Emily" / "memoria.json").write_text('{"fatos":["preservar"]}')
    chamadas = []
    monkeypatch.setattr(acesso_windows, "_reabrir", lambda: chamadas.append("reabrir"))
    acesso_windows.trocar_perfil()
    assert chamadas == ["reabrir"]
    assert acesso_windows.ultima_escolha() == ""
    assert not (tmp_path / "Emily" / "perfil-privado.windows").exists()
    assert (tmp_path / "Emily" / "memoria.json").read_text() == '{"fatos":["preservar"]}'


def test_reabertura_privada_so_com_dpapi_valido(monkeypatch, tmp_path):
    class OSWindows:
        name = "nt"
        environ = os.environ
        execv = os.execv
        replace = os.replace
        urandom = os.urandom
        getenv = os.getenv
    monkeypatch.setattr(acesso_windows, "os", OSWindows)
    monkeypatch.setattr(acesso_windows.sys, "frozen", True, raising=False)
    monkeypatch.setattr(acesso_windows.sys, "_MEIPASS", str(tmp_path), raising=False)
    (tmp_path / "acesso-privado.json").write_text(json.dumps(acesso_windows.empacotar_privado(
        "senha-mestra-de-teste", b"TOKEN=credencial-protegida\n")))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("EMILY_ACESSO_PRIVADO", raising=False)
    from acesso_memoria_windows import guardar
    guardar(b"TOKEN=credencial-protegida\n")
    acesso_windows.lembrar_escolha("privado")
    monkeypatch.setattr(acesso_windows, "_escolher", lambda *_: pytest.fail("abriu login sem tentar DPAPI"))
    acesso_windows.garantir_acesso()
    assert os.environ["EMILY_ACESSO_PRIVADO"] == "1"
    assert os.environ["TOKEN"] == "credencial-protegida"
    acesso_windows.esquecer_escolha()


def test_dpapi_corrompida_volta_a_tela_sem_marcar_privado(monkeypatch, tmp_path):
    class OSWindows:
        name = "nt"
        environ = os.environ
        execv = os.execv
        replace = os.replace
        urandom = os.urandom
        getenv = os.getenv
    monkeypatch.setattr(acesso_windows, "os", OSWindows)
    monkeypatch.setattr(acesso_windows.sys, "frozen", True, raising=False)
    monkeypatch.setattr(acesso_windows.sys, "_MEIPASS", str(tmp_path), raising=False)
    (tmp_path / "acesso-privado.json").write_text(json.dumps(acesso_windows.empacotar_privado(
        "senha-mestra-de-teste", b"TOKEN=nao-abrir\n")))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("EMILY_ACESSO_PRIVADO", raising=False)
    acesso_windows.lembrar_escolha("privado")
    (tmp_path / "Emily" / "perfil-privado.windows").write_bytes(b"invalido")
    monkeypatch.setattr(acesso_windows, "_escolher", lambda *_: (_ for _ in ()).throw(SystemExit(0)))
    with pytest.raises(SystemExit):
        acesso_windows.garantir_acesso()
    assert os.getenv("EMILY_ACESSO_PRIVADO") != "1"
    assert acesso_windows.ultima_escolha() == ""


def test_bootstrap_escolhe_antes_de_carregar_credenciais():
    texto = (Path(__file__).parents[1] / "emily_acesso_windows.py").read_text(encoding="utf-8")
    inicio = texto.index("def iniciar() -> None:")
    assert texto.index("acesso_windows.garantir_acesso()", inicio) < texto.index("_carregar_ambiente()", inicio)


def test_preflight_do_build_sem_argumentos_nao_abre_tela_nem_env(monkeypatch):
    """O exe é ensaiado sem flags: deve desbloquear, validar e encerrar sozinho."""
    import types
    import emily_acesso_windows as entrada
    cfg = acesso_windows.empacotar_privado(
        "senha-mestra-de-teste", b"EMILY_PONTE_TOKEN=credencial-falsa\n")
    monkeypatch.setenv("EMILY_MASTER_PASSWORD", "senha-mestra-de-teste")
    monkeypatch.setenv("EMILY_PREFLIGHT", "1")
    monkeypatch.delenv("EMILY_PUBLIC_MODE", raising=False)
    monkeypatch.setattr(sys, "argv", ["Emily.exe"])
    monkeypatch.setattr(acesso_windows, "_verificador", lambda: cfg)
    monkeypatch.setattr(acesso_windows, "_escolher", lambda *_: pytest.fail("abriu a tela no build"))

    bootstrap = types.ModuleType("emily_bootstrap")
    bootstrap._carregar_ambiente = lambda: pytest.fail("leu o .env aberto")
    bootstrap._preparar_compatibilidade_linux = lambda: None
    bootstrap._preparar_runtime = lambda: None
    bootstrap._validar_configuracao_privada = lambda: None
    atualizador = types.ModuleType("atualizador_emily")
    atualizador.rodar_preflight = lambda: 0
    monkeypatch.setitem(sys.modules, "emily_bootstrap", bootstrap)
    monkeypatch.setitem(sys.modules, "atualizador_emily", atualizador)
    with pytest.raises(SystemExit) as saida:
        entrada.iniciar()
    assert saida.value.code == 0
    assert os.environ["EMILY_ACESSO_PRIVADO"] == "1"
    assert "EMILY_MASTER_PASSWORD" not in os.environ


def test_preflight_desbloqueia_sem_abrir_a_tela(monkeypatch):
    import emily_acesso_windows as entrada
    segredo = b"EMILY_PONTE_TOKEN=credencial-falsa\n"
    cfg = acesso_windows.empacotar_privado("senha-mestra-de-teste", segredo)
    monkeypatch.setenv("EMILY_MASTER_PASSWORD", "senha-mestra-de-teste")
    monkeypatch.setattr(sys, "argv", ["Emily.exe", "--config-preflight"])
    monkeypatch.setattr(acesso_windows, "_verificador", lambda: cfg)
    entrada._preflight_privado()
    assert os.environ["EMILY_ACESSO_PRIVADO"] == "1"
    assert os.environ["EMILY_PONTE_TOKEN"] == "credencial-falsa"
    assert "EMILY_MASTER_PASSWORD" not in os.environ


def test_personalidade_sem_dono_e_sem_extra_privado(monkeypatch):
    from personalidade_emily import aplicar_preferencias
    monkeypatch.setenv("EMILY_PUBLIC_MODE", "1")
    resultado = aplicar_preferencias(
        "<identidade>Emily, filha do Vitor</identidade> Chame Vitor com carinho.",
        "Rafa", "Preferências privadas do Vitor")
    assert "filha do Vitor" not in resultado
    assert "Chame Rafa com carinho." in resultado
    assert "Preferências privadas" not in resultado
    assert "Tsundere" not in resultado  # fixture mínima não carrega o restante da persona
