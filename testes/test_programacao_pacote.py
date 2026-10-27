"""Regressão de 17/10: no pacote (dist/Emily/_internal) os scripts auxiliares da
programação não existem, e todo teste/prévia voltava "interrompido"."""
import json
import shutil
import sys
import time
from pathlib import Path

import pytest

import programacao

RAIZ = Path(__file__).resolve().parents[1]


def test_script_acha_o_auxiliar_na_origem_quando_nao_esta_ao_lado(tmp_path, monkeypatch):
    # Simula _internal: programacao.py "mora" numa pasta sem os auxiliares.
    falso = tmp_path / "_internal" / "programacao.py"
    falso.parent.mkdir()
    monkeypatch.setattr(programacao, "__file__", str(falso))
    monkeypatch.setattr(programacao, "_pastas_origem", lambda: [RAIZ])
    for nome in ("programacao_worker.py", "programacao_preview.py", "programacao_deploy.py"):
        assert programacao.script(nome) == RAIZ / nome


def test_script_ausente_em_todo_lugar_explica(tmp_path, monkeypatch):
    monkeypatch.setattr(programacao, "__file__", str(tmp_path / "programacao.py"))
    monkeypatch.setattr(programacao, "_pastas_origem", lambda: [])
    with pytest.raises(ValueError, match="não foi encontrado"):
        programacao.script("programacao_worker.py")


@pytest.mark.skipif(sys.platform != "linux", reason="executor em Python separado")
def test_teste_roda_de_verdade_mesmo_com_modulo_fora_da_fonte(tmp_path, monkeypatch):
    falso = tmp_path / "_internal" / "programacao.py"
    falso.parent.mkdir()
    monkeypatch.setattr(programacao, "__file__", str(falso))
    monkeypatch.setattr(programacao, "_pastas_origem", lambda: [RAIZ])
    pasta = tmp_path / "sessao"
    (pasta / "workspace").mkdir(parents=True)
    (pasta / "workspace" / "ok.py").write_text("print('rodou')\n")
    data = dict(id="x", projeto=str(tmp_path), base={}, jobs=[], estado="preparando", eventos=[])
    monkeypatch.setattr(programacao, "revision", lambda folder, data: "r1")
    r = programacao.job_start(pasta, data, f"{sys.executable} ok.py", "comando")
    jid = r["trabalho"]
    for _ in range(60):
        r = programacao.status(pasta, data, jid)
        if r["estado"] not in ("iniciando", "executando"):
            break
        time.sleep(0.2)
    assert r["estado"] == "concluido", r
    assert "rodou" in r["saida"]


@pytest.mark.skipif(sys.platform != "linux", reason="executor em Python separado")
def test_executor_que_nao_inicia_devolve_o_motivo_na_hora(tmp_path, monkeypatch):
    quebrado = tmp_path / "programacao_worker.py"
    quebrado.write_text("raise SystemExit('ambiente quebrado de propósito')\n")
    monkeypatch.setattr(programacao, "script", lambda nome: quebrado)
    pasta = tmp_path / "sessao"
    (pasta / "workspace").mkdir(parents=True)
    data = dict(id="x", projeto=str(tmp_path), base={}, jobs=[], estado="preparando", eventos=[])
    monkeypatch.setattr(programacao, "revision", lambda folder, data: "r1")
    r = programacao.job_start(pasta, data, "echo oi", "comando")
    assert r["estado"] == "falhou" and "ambiente quebrado de propósito" in (r.get("erro") or "")
    assert "ambiente da Emily" in r["erro"]


def test_ler_agents_md_do_nivel_acima(tmp_path, monkeypatch):
    projeto = tmp_path / "Projeto Emily" / "minha-ia"
    projeto.mkdir(parents=True)
    (tmp_path / "Projeto Emily" / "AGENTS.md").write_text("# Preferências do usuário\n- teste\n")
    sessao = tmp_path / "loja"
    (sessao / "workspace").mkdir(parents=True)
    data = dict(id="a" * 32, projeto=str(projeto), base={}, jobs=[], estado="preparando", eventos=[])
    (sessao / "session.json").write_text(json.dumps(data))
    monkeypatch.setattr(programacao, "STORE", tmp_path)
    # load valida o formato do id da sessão; aqui basta a lógica do ler.
    monkeypatch.setattr(programacao, "load", lambda sid: (sessao, data))
    r = programacao.execute("ler", {"sessao": "a" * 32, "arquivo": "AGENTS.md"})
    assert r["ok"] and "Preferências do usuário" in r["texto"]


def test_copia_leva_java_e_regras_do_android(tmp_path):
    # Sem .java a lib vendorizada da TV (com/kunal52) sumia e o build falhava.
    app = tmp_path / "EmilyAPP2" / "app"
    (app / "src/main/java/com/kunal52").mkdir(parents=True)
    (app / "src/main/java/com/kunal52/Remote.java").write_text("class Remote {}\n")
    (app / "proguard-rules.pro").write_text("-keep class com.kunal52.** { *; }\n")
    nomes = programacao.files(tmp_path)
    assert "EmilyAPP2/app/src/main/java/com/kunal52/Remote.java" in nomes
    assert "EmilyAPP2/app/proguard-rules.pro" in nomes


def test_executor_nao_herda_o_provedor_do_processo_principal():
    # Herdado, EMILY_PROVEDOR_LLM=omniroute (ou um .env achado subindo pastas)
    # fazia todo teste que importa llm morrer no import.
    texto = (RAIZ / "programacao_worker.py").read_text()
    assert "env['EMILY_PROVEDOR_LLM'] = ''" in texto
