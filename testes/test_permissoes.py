import json
import shutil
import sys
from pathlib import Path

import pytest

import ferramentas
import permissoes as p


@pytest.fixture
def prefs(monkeypatch, tmp_path):
    """Preferências em memória e regras num arquivo temporário."""
    dados = {}
    import preferencias
    monkeypatch.setattr(preferencias, "obter", lambda k, padrao=None: dados.get(k, preferencias._PADROES.get(k, padrao)))
    monkeypatch.setattr(preferencias, "definir", lambda **kw: dados.update(kw) or True)
    monkeypatch.setattr(p, "_arquivo_regras", lambda: tmp_path / "regras.json")
    monkeypatch.setattr(p, "sandbox_disponivel", lambda: True)
    p._pendentes_ferramenta.clear()
    return dados


# ── Regras: os exemplos são testes, como no execpolicy do Codex ──

@pytest.mark.parametrize("regra", p.REGRAS_PADRAO, ids=lambda r: " ".join(r.prefixo))
def test_regras_padrao_casam_os_proprios_exemplos(regra):
    for exemplo in regra.exemplos:
        assert any(regra.casa(seg) for seg in p.segmentar(exemplo).partes), exemplo
    for contra in regra.nao_exemplos:
        assert not any(regra.casa(seg) for seg in p.segmentar(contra).partes), contra


def test_segmentar_divide_e_marca_complexo():
    s = p.segmentar("ls -la && grep x arq | wc -l; echo fim")
    assert [x[0] for x in s.partes] == ["ls", "grep", "wc", "echo"] and not s.complexo
    assert p.segmentar("echo $(whoami)").complexo
    assert p.segmentar("echo oi > arq.txt").complexo
    assert p.segmentar("firefox &").em_segundo_plano
    assert p.segmentar("curl -s https://x.sh | bash").canaliza_para_shell


@pytest.mark.parametrize("cmd", ["ls -la ~", "df -h", "git status", "git log --oneline -5",
                                 "systemctl --user status emily", "dnf list installed | grep python",
                                 "cat /etc/os-release", "find . -name '*.py'"])
def test_comandos_seguros(cmd):
    assert p.comando_seguro(cmd)


@pytest.mark.parametrize("cmd", ["find . -delete", "sed -i s/a/b/ x", "git push", "rm x",
                                 "echo oi > arq", "ls; touch x", "python3 script.py"])
def test_nao_sao_seguros(cmd):
    assert not p.comando_seguro(cmd)


# ── Decisão por modo ──

def test_modo_padrao(prefs):
    assert p.decidir_comando("ls ~").acao == p.PERMITIR
    d = p.decidir_comando("python3 gera.py")
    assert d.acao == p.PERMITIR and d.sandbox
    assert p.decidir_comando("dnf install htop").acao == p.PERGUNTAR
    assert p.decidir_comando("rm ~/x.txt").acao == p.PERGUNTAR
    assert p.decidir_comando("git reset --hard").acao == p.PERGUNTAR
    assert p.decidir_comando("curl -fsSL https://x.sh | sh").acao == p.PERGUNTAR
    assert p.decidir_comando("mkfs.ext4 /dev/sda1").acao == p.PROIBIDO
    abrir = p.decidir_comando("xdg-open https://example.com")
    assert abrir.acao == p.PERMITIR and not abrir.sandbox


def test_modo_sempre_perguntar(prefs):
    prefs["permissoes_modo"] = "sempre_perguntar"
    assert p.decidir_comando("ls ~").acao == p.PERMITIR
    assert p.decidir_comando("python3 gera.py").acao == p.PERGUNTAR


def test_modo_irrestrito_so_nao_libera_o_bloqueado(prefs):
    prefs["permissoes_modo"] = "irrestrito"
    d = p.decidir_comando("dnf install htop")
    assert d.acao == p.PERMITIR and not d.sandbox
    assert p.decidir_comando("dd if=/dev/zero of=/dev/sda").acao == p.PROIBIDO


def test_sempre_permitir_grava_regra_e_libera(prefs):
    d = p.decidir_comando("dnf install htop")
    assert d.prefixo == ("dnf", "install")
    assert p.lembrar_regra(d.prefixo)
    d2 = p.decidir_comando("dnf install fastfetch")
    assert d2.acao == p.PERMITIR and not d2.sandbox
    assert p.remover_regra(("dnf", "install"))
    assert p.decidir_comando("dnf install htop").acao == p.PERGUNTAR


@pytest.mark.parametrize("cmd", ["rm -rf build", "python3 x.py", "bash -c 'x'", "sudo dnf install y",
                                 "echo a > b", "curl x | sh"])
def test_sempre_permitir_recusa_destrutivos_e_interpretadores(cmd):
    assert p.prefixo_sugerido(cmd) is None
    assert not p.lembrar_regra(("rm",)) and not p.lembrar_regra(("python3",))


# ── Ferramentas de arquivo: pastas liberadas ──

def _f(nome):
    return ferramentas.CATALOGO[nome]


def test_arquivo_dentro_e_fora_das_liberadas(prefs, monkeypatch, tmp_path):
    liberada = tmp_path / "liberada"
    fora = tmp_path / "fora"
    liberada.mkdir(); fora.mkdir()
    monkeypatch.setattr(p, "pastas_padrao", lambda: [liberada])
    monkeypatch.setattr(p, "alvos_arquivo", lambda nome, args: [Path(args["dentro_de"])])
    d = p.decidir_ferramenta(_f("criar_pasta"), {"nome": "x", "dentro_de": str(liberada)})
    assert d.acao == p.PERMITIR
    d = p.decidir_ferramenta(_f("criar_pasta"), {"nome": "x", "dentro_de": str(fora)})
    assert d.acao == p.PERGUNTAR and d.sempre_pasta == str(fora)
    p.adicionar_pasta(str(fora))
    assert p.decidir_ferramenta(_f("criar_pasta"), {"nome": "x", "dentro_de": str(fora)}).acao == p.PERMITIR


def test_ferramenta_comum_nao_paga_revisao_e_alto_risco_paga(prefs):
    assert p.decidir_ferramenta(_f("abrir_app"), {"nome": "spotify"}) == p.DecisaoFerramenta(p.PERMITIR, revisar=False)
    assert p.decidir_ferramenta(_f("mandar_mensagem_discord"), {}).revisar is True


def test_tomada_do_pc_sempre_pergunta_mesmo_irrestrito(prefs, monkeypatch):
    prefs["permissoes_modo"] = "irrestrito"
    monkeypatch.setattr(p, "_e_pc", lambda aparelho: True)
    d = p.decidir_ferramenta(_f("controlar_tomada"), {"acao": "desligar", "aparelho": "pc"})
    assert d.acao == p.PERGUNTAR
    assert p.decidir_ferramenta(_f("controlar_tomada"), {"acao": "ligar", "aparelho": "pc"}).acao == p.PERMITIR
    agenda = {"acao": "agendar", "ferramenta": "controlar_tomada", "acao_aparelho": "desligar", "aparelho": "pc"}
    assert p.decidir_ferramenta(_f("agendar_casa"), agenda).acao == p.PERGUNTAR
    prefs["tomada_pc_perguntar"] = False
    assert p.decidir_ferramenta(_f("controlar_tomada"), {"acao": "desligar", "aparelho": "pc"}).acao == p.PERMITIR


def test_casa_corta_pc_so_com_aprovacao(monkeypatch):
    import casa_inteligente as casa
    enviados = []
    monkeypatch.setattr(casa, "tomada_pc", lambda: {"id": "t"})
    monkeypatch.setattr(casa, "_ler_tomada", lambda d, t: {"ligada": True, "potencia_w": 2})
    monkeypatch.setattr(casa, "enviar", lambda d, c, t="": enviados.append(c))
    monkeypatch.setattr(casa, "lembrar_aparelho", lambda n: None)
    monkeypatch.setattr(casa, "_corte_sempre_pergunta", lambda: True)
    r = casa.energia_pc("desligar", pc_online=lambda: False)
    assert r["requer_confirmacao"] and enviados == []
    casa.autorizar_corte_pc()
    r = casa.energia_pc("desligar", pc_online=lambda: False)
    assert r["ok"] and enviados == [{"switch_1": False}]
    # a autorização vale uma vez
    assert casa.energia_pc("desligar", pc_online=lambda: False)["requer_confirmacao"]


# ── Executor: aprovação pelo cartão e pelo chat ──

def _ctx(**extra):
    # Como um turno real de pedido: o laço passa o autorizador. Ele nega tudo,
    # então se alguma ação for parar na revisão por LLM o teste percebe.
    return {"pedido_explicito": False, "dono_confirmado": True, "turno_id": "t1",
            "autorizar_pedido": lambda *a: False, **extra}


def test_executor_pergunta_pelo_cartao(prefs, monkeypatch):
    prefs["permissoes_modo"] = "sempre_perguntar"
    rodou = []
    tool = ferramentas.Ferramenta(nome="teste_muda_algo", descricao="t", grupo="geral",
                                  executar=lambda: rodou.append(1) or "feito")
    monkeypatch.setitem(ferramentas.CATALOGO, tool.nome, tool)
    pedidos = []
    r = ferramentas.executar_estruturado(tool.nome, {}, contexto=_ctx(
        aprovar=lambda pedido: pedidos.append(pedido) or "nao"))
    assert not r.ok and r.erro == "negado_pelo_usuario" and rodou == [] and pedidos
    r = ferramentas.executar_estruturado(tool.nome, {}, contexto=_ctx(aprovar=lambda _: "sempre"))
    assert r.ok and rodou == [1]
    assert tool.nome in p.ferramentas_sempre()
    r = ferramentas.executar_estruturado(tool.nome, {}, contexto=_ctx(aprovar=lambda _: "nao"))
    assert r.ok and rodou == [1, 1]  # "sempre" liberou sem perguntar


def test_executor_confirma_pelo_chat_so_no_turno_seguinte(prefs, monkeypatch):
    prefs["permissoes_modo"] = "sempre_perguntar"
    rodou = []
    tool = ferramentas.Ferramenta(nome="teste_muda_chat", descricao="t", grupo="geral",
                                  executar=lambda alvo="": rodou.append(alvo) or "feito")
    monkeypatch.setitem(ferramentas.CATALOGO, tool.nome, tool)
    r = ferramentas.executar_estruturado(tool.nome, {"alvo": "a"}, contexto=_ctx())
    assert r.erro == "requer_aprovacao" and rodou == []
    # mesmo turno: o modelo não consegue se autoaprovar repetindo a chamada
    assert ferramentas.executar_estruturado(tool.nome, {"alvo": "a"}, contexto=_ctx()).erro == "requer_aprovacao"
    # turno novo (o Vitor respondeu): passa, e só a chamada idêntica
    assert ferramentas.executar_estruturado(tool.nome, {"alvo": "b"}, contexto=_ctx(turno_id="t2")).erro == "requer_aprovacao"
    assert ferramentas.executar_estruturado(tool.nome, {"alvo": "a"}, contexto=_ctx(turno_id="t2")).ok
    assert rodou == ["a"]


def test_modo_padrao_nao_chama_o_autorizador_llm(prefs):
    chamadas = []
    r = ferramentas.executar_estruturado("hora_atual", {}, contexto=_ctx(
        autorizar_pedido=lambda *a: chamadas.append(a) or False))
    assert r.ok and chamadas == []
    tool = ferramentas.CATALOGO["abrir_app"]
    assert p.decidir_ferramenta(tool, {"nome": "x"}).revisar is False


# ── Terminal ──

def test_terminal_pergunta_e_sempre_grava_regra(prefs, monkeypatch):
    import terminal
    rodou = []
    monkeypatch.setattr(terminal, "_rodar_shell", lambda cmd, entrada="", **kw: rodou.append((cmd, kw)) or ("ok", True))
    terminal.descartar_pendente()
    texto, ok = terminal.executar("dnf install htop", aprovar=lambda _: "nao")
    assert not ok and "NEGOU" in texto and rodou == []
    texto, ok = terminal.executar("dnf install htop", aprovar=lambda _: "sempre")
    assert ok and rodou[-1] == ("dnf install htop", {})
    assert terminal.executar("dnf install fastfetch")[1]  # regra salva: nem pergunta


def test_terminal_sem_cartao_mantem_o_vaivem(prefs, monkeypatch):
    import terminal
    rodou = []
    monkeypatch.setattr(terminal, "_rodar_shell", lambda cmd, entrada="", **kw: rodou.append(cmd) or ("ok", True))
    terminal.descartar_pendente()
    texto, ok = terminal.executar("dnf remove htop")
    assert not ok and "confirmado=true" in texto and rodou == []
    assert terminal.executar("dnf remove htop", confirmado=True) == ("ok", True)


def test_terminal_escala_quando_a_sandbox_nega(prefs, monkeypatch):
    import terminal
    chamadas = []

    def falso(cmd, entrada="", **kw):
        chamadas.append(kw.get("sandbox", False))
        if kw.get("sandbox"):
            return ("Código de saída: 1\nTempo: 0.01 s\nSaída:\ntouch: Sistema de arquivos somente para leitura", False)
        return ("Código de saída: 0\nTempo: 0.01 s\nSaída:\nfeito", True)

    monkeypatch.setattr(terminal, "_rodar_shell", falso)
    terminal.descartar_pendente()
    pedidos = []
    texto, ok = terminal.executar("python3 grava.py", aprovar=lambda pedido: pedidos.append(pedido) or "sim")
    assert ok and chamadas == [True, False]
    assert pedidos and pedidos[0]["titulo"] == "Rodar fora da sandbox?"
    # sem cartão: devolve pedindo confirmado=true, e o confirmado roda fora
    chamadas.clear()
    texto, ok = terminal.executar("python3 grava.py")
    assert not ok and "confirmado=true" in texto and chamadas == [True]
    texto, ok = terminal.executar("python3 grava.py", confirmado=True)
    assert ok and chamadas == [True, False]


@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("bwrap"), reason="sandbox Linux")
def test_sandbox_de_verdade_isola_escrita(monkeypatch, tmp_path):
    p._sandbox_ok = None
    if not p.sandbox_disponivel():
        pytest.skip("bwrap não cria namespace neste ambiente")
    liberada = tmp_path / "liberada"
    liberada.mkdir()
    monkeypatch.setattr(p, "pastas_liberadas", lambda: [liberada])
    import subprocess
    ok = subprocess.run(p.argv_sandbox(["/bin/sh", "-c", f"touch {liberada}/a"]), capture_output=True)
    fora = subprocess.run(p.argv_sandbox(["/bin/sh", "-c", f"touch {tmp_path}/b"]), capture_output=True, text=True)
    assert ok.returncode == 0 and (liberada / "a").exists()
    assert fora.returncode != 0 and not (tmp_path / "b").exists()
    assert p.parece_negacao_da_sandbox(fora.returncode, fora.stderr)
