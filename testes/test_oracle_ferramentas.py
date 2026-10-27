"""'Nuvem' do Vitor é a Oracle; Emily Cloud (arquivos) é outro domínio."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import ferramentas
import ferramentas_oracle as fo
import permissoes

RAIZ = Path(__file__).resolve().parents[1]

SAIDA = (
    "servico emily-cloud active\n"
    "servico emily-relay active\n"
    "release abc123\n"
    "uptime up 12 days\n"
    "carga 0.07 0.08 0.03\n"
    "disco 30G de 45G usados (68%)\n"
    "memoria 1.8Gi de 11Gi usados\n"
)


def test_dominios_oracle_e_nuvem_separados_e_descritos():
    assert "oracle" in ferramentas.GRUPOS_SOB_DEMANDA
    assert "nuvem" in ferramentas.GRUPOS_SOB_DEMANDA
    assert "NÃO é o servidor Oracle" in ferramentas.GRUPOS_SOB_DEMANDA["nuvem"]
    assert "é esta" in ferramentas.GRUPOS_SOB_DEMANDA["oracle"]


def test_catalogo_oracle_registrado_com_quatro_ferramentas():
    nomes = set(ferramentas.nomes_do_grupo("oracle"))
    assert nomes == {"oracle_status", "oracle_logs", "oracle_reiniciar", "oracle_eventos_android"}
    assert ferramentas.CATALOGO["oracle_status"].somente_leitura
    assert ferramentas.CATALOGO["oracle_eventos_android"].somente_leitura
    assert not ferramentas.CATALOGO["oracle_reiniciar"].somente_leitura


def test_nuvem_status_aponta_para_oracle_status():
    ferramentas._carregar_cloud_se_preciso(grupos=["nuvem"])
    assert "oracle_status" in ferramentas.CATALOGO["nuvem_status"].descricao


def test_reiniciar_exige_revisao_e_status_nao():
    assert permissoes.nivel_ferramenta(ferramentas.CATALOGO["oracle_status"]) == "leitura"
    assert permissoes.nivel_ferramenta(ferramentas.CATALOGO["oracle_reiniciar"]) == "alto"


def test_formatar_status_compara_release_e_aponta_servico_parado():
    ok, texto = fo.formatar_status(SAIDA, "abc123")
    assert ok and "igual ao último publicado" in texto and "68%" in texto
    ok, texto = fo.formatar_status(SAIDA.replace("emily-relay active", "emily-relay failed"), "outro")
    assert not ok and "parados: emily-relay" in texto and "Diferem" in texto


def test_servico_fora_da_lista_nunca_chega_ao_ssh():
    with mock.patch.object(fo, "_ssh") as ssh:
        assert not fo.logs("emily-cloud; rm -rf /")[0]
        assert not fo.reiniciar("sshd")[0]
        ssh.assert_not_called()
        assert fo._servico_valido("Emily-Relay.service") == "emily-relay"


def test_logs_limita_linhas_e_oculta_segredo():
    with mock.patch.object(fo, "_ssh", return_value=(0, "a Authorization: Bearer segredo123 b")) as ssh:
        ok, texto = fo.logs("emily-relay", 99999)
        assert ok and "segredo123" not in texto and "<oculto>" in texto
        assert "-n 200 " in ssh.call_args[0][0]


def test_ssh_ignora_config_global_e_falha_sem_chave(tmp_path):
    assert fo._comando_ssh("x")[:3] == ["ssh", "-F", "/dev/null"]
    with mock.patch.object(fo, "CHAVE", tmp_path / "nao-existe"):
        codigo, texto = fo._ssh("uptime")
        assert codigo == -1 and "chave" in texto


def test_reiniciar_confirma_estado_ativo():
    with mock.patch.object(fo, "_ssh", return_value=(0, "active")):
        assert fo.reiniciar("emily-cloud") == (True, "emily-cloud reiniciado; estado agora: active.")
    with mock.patch.object(fo, "_ssh", return_value=(0, "failed")):
        assert fo.reiniciar("emily-cloud")[0] is False


def test_eventos_android_filtra_limita_e_recusa_tipo_estranho():
    with mock.patch.object(fo, "_ssh", return_value=(0, "== aparelho ab12\n{\"tipo\":\"bolha\"}")) as ssh:
        ok, texto = fo.eventos_android(9999, "bolha")
        assert ok and "bolha" in texto
        cmd = ssh.call_args[0][0]
        assert "tail -n 400" in cmd and "grep -F '\"tipo\":\"bolha\"'" in cmd
    with mock.patch.object(fo, "_ssh") as ssh:
        assert not fo.eventos_android(10, "x'; rm -rf /")[0]
        ssh.assert_not_called()
    with mock.patch.object(fo, "_ssh", return_value=(0, "SEM_LOG")):
        ok, texto = fo.eventos_android()
        assert ok and "ainda não mandou" in texto


def test_interface_e_build_conhecem_a_oracle():
    js = (RAIZ / "web" / "app.js").read_text(encoding="utf-8")
    assert "'oracle_status'" in js and "Verificando a Oracle" in js
    assert '"ferramentas_oracle"' in (RAIZ / "build_emily.py").read_text(encoding="utf-8")
