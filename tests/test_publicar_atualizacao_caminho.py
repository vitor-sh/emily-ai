"""Regressão: o publicador carrega publicar_atualizacao.py por caminho (importlib), então a
pasta EmilyAPP2 não está no sys.path e `from publicar_oracle import ...` falhava com
ModuleNotFoundError depois do APK já compilado."""
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "EmilyAPP2" / "publicar_atualizacao.py"


def test_import_do_publicar_oracle_funciona_quando_carregado_por_caminho(tmp_path, monkeypatch):
    # Pasta falsa no lugar de EmilyAPP2, com um publicar_oracle que só registra a chamada.
    falsa = tmp_path / "EmilyAPP2"
    falsa.mkdir()
    marcador = tmp_path / "chamado.txt"
    (falsa / "publicar_oracle.py").write_text(
        "from pathlib import Path\n"
        f"def publicar_apk(apk):\n    Path({str(marcador)!r}).write_text(str(apk))\n",
        encoding="utf-8",
    )
    # APK e metadados que o script confere antes de publicar (versionCode = 5).
    saida = tmp_path / "apk"
    saida.mkdir()
    (saida / "app-debug.apk").write_bytes(b"apk de teste")
    (saida / "output-metadata.json").write_text(
        json.dumps({"elements": [{"versionCode": 5}]}), encoding="utf-8")
    (tmp_path / "home" / ".android").mkdir(parents=True)
    (tmp_path / "home" / ".android" / "debug.keystore").write_bytes(b"k")
    (falsa / "version.properties").write_text("4\n", encoding="utf-8")

    # Carrega do mesmo jeito que o programacao_deploy.py: por caminho, sem o diretório no sys.path.
    sys.modules.pop("publicar_oracle", None)
    monkeypatch.setattr(sys, "path", [p for p in sys.path if Path(p or ".").resolve() != RAIZ / "EmilyAPP2"])
    spec = importlib.util.spec_from_file_location("emily_apk_publish_teste", SCRIPT)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)

    monkeypatch.setattr(modulo, "ROOT", falsa)
    monkeypatch.setattr(modulo, "VERSION", falsa / "version.properties")
    monkeypatch.setattr(modulo, "OUTPUT", saida / "app-debug.apk")
    monkeypatch.setattr(modulo, "DEST", tmp_path / "destino")
    monkeypatch.setattr(modulo, "NUVEM", False)
    monkeypatch.setattr(modulo.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    # Sem gradle, sem script de música e sem limpeza de disco de verdade.
    monkeypatch.setattr(modulo.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0))

    try:
        modulo.publicar()
    finally:
        sys.modules.pop("publicar_oracle", None)

    assert marcador.read_text() == str(saida / "app-debug.apk")
    assert json.loads((tmp_path / "destino" / "latest.json").read_text())["version_code"] == 5
