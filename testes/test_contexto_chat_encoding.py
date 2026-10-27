"""contexto_chat precisa gravar/ler em UTF-8 explícito.

No Windows o padrão é cp1252: emoji ou '\ufffd' no histórico estourava
UnicodeEncodeError no archive(), derrubava o laço de ferramentas e deixava
um .tmp vazio na pasta contexto-chat.
"""
import importlib
import pathlib

import pytest


@pytest.fixture
def cc(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_DATA_DIR", str(tmp_path))
    import contexto_chat
    mod = importlib.reload(contexto_chat)
    yield mod
    monkeypatch.delenv("EMILY_DATA_DIR")
    importlib.reload(contexto_chat)


def _simula_cp1252(monkeypatch):
    orig_w = pathlib.Path.write_text
    orig_r = pathlib.Path.read_text

    def w(self, data, encoding=None, errors=None, newline=None):
        return orig_w(self, data, encoding=encoding or "cp1252",
                      errors=errors, newline=newline)

    def r(self, encoding=None, errors=None):
        return orig_r(self, encoding=encoding or "cp1252", errors=errors)

    monkeypatch.setattr(pathlib.Path, "write_text", w)
    monkeypatch.setattr(pathlib.Path, "read_text", r)


def test_archive_e_recover_com_emoji_no_padrao_cp1252(cc, monkeypatch):
    _simula_cp1252(monkeypatch)
    msgs = [{"role": "user", "content": "oi emily \U0001F600 caf\u00e9 \ufffd"},
            {"role": "assistant", "content": "a\u00e7\u00e3o ok"}]
    ident = cc.archive(msgs)
    assert not list(cc.ROOT.glob("*.tmp"))
    raw = (cc.ROOT / (ident + ".json")).read_bytes().decode("utf-8")
    assert "\U0001F600" in raw
    out = cc.recover(ident)
    assert "caf\u00e9" in str(out)
