"""A consulta do chat continua com contexto local quando o Ollama não responde."""

from pathlib import Path
from types import SimpleNamespace
import sys
import urllib.request

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from memoria_unificada import ArmazenamentoMemoria, ConfigMemoria, RecuperadorMemoria
from memoria_unificada import embeddings


def test_ollama_da_prazo_curto_so_para_busca_e_recupera_depois(monkeypatch):
    agora = [100.0]
    tempos = []
    monkeypatch.setattr(embeddings, "time", SimpleNamespace(monotonic=lambda: agora[0]))

    class Resposta:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b'{"embeddings": [[1.0, 0.0]]}'

    def urlopen(_pedido, *, timeout):
        tempos.append(timeout)
        if len(tempos) == 1:
            raise TimeoutError("Ollama indisponível")
        return Resposta()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    provedor = embeddings.ProvedorOllama("teste", "http://127.0.0.1:1", timeout=30)
    with pytest.raises(embeddings.ErroEmbeddings):
        provedor.gerar_consulta("primeira pergunta")
    assert provedor.gerar_consulta("pergunta seguinte") is None
    assert provedor.gerar(["indexação em segundo plano"]) == [[1.0, 0.0]]
    agora[0] += 31
    assert provedor.gerar_consulta("Ollama restabelecido") == [1.0, 0.0]
    assert tempos == [1.5, 30, 1.5]


def test_busca_sem_vetor_mantem_conversa_recente(monkeypatch, tmp_path):
    provedor = embeddings.ProvedorOllama("teste", "http://127.0.0.1:1")
    tempos = []

    def expirar(_pedido, *, timeout):
        tempos.append(timeout)
        raise TimeoutError("Ollama indisponível")

    monkeypatch.setattr(urllib.request, "urlopen", expirar)
    cfg = ConfigMemoria(pasta_dados=tmp_path)
    recente = SimpleNamespace(papel="user", texto="Lembrete local", timestamp=100, id="evento")
    journal = SimpleNamespace(listar_recentes=lambda *a, **k: [recente],
                              buscar_texto=lambda *a, **k: [])

    storage = ArmazenamentoMemoria.__new__(ArmazenamentoMemoria)
    storage._colecao = SimpleNamespace(count=lambda: 1)
    storage.provedor_embeddings = provedor
    recuperador = RecuperadorMemoria(journal, storage, cfg)

    for _ in range(2):
        contexto = recuperador.contexto_completo("dono", "qual o lembrete?")
        assert "Lembrete local" in contexto.para_prompt()
        assert not contexto.fatos
    assert tempos == [1.5]
