import tv_eventos as te


class RelayFalso:
    def __init__(self, eventos):
        self._eventos = eventos
        self.comandos = []

    def eventos(self, desde):
        return [e for e in self._eventos if e["id"] > desde]

    def comando(self, tipo, dados, device_id=""):
        self.comandos.append((tipo, dados, device_id))


def _ev(i, tipo, **dados):
    return {"id": i, "tipo": tipo, "device_id": "tv1", "dados": dados}


def test_primeira_vez_so_marca_antigos(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_DATA_DIR", str(tmp_path))
    relay = RelayFalso([_ev(5, "voz", texto="velho")])
    chamadas = []
    assert te.ciclo(relay, responder_voz=lambda t: chamadas.append(t) or "x") == ["antigos marcados"]
    assert chamadas == [] and relay.comandos == [] and te.ler_ultimo_id() == 5


def test_voz_responde_na_tv_e_nao_repete(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_DATA_DIR", str(tmp_path))
    te.gravar_ultimo_id(1)
    relay = RelayFalso([_ev(2, "voz", texto="oi emily")])
    ouvidas = []
    feitos = te.ciclo(relay, responder_voz=lambda t: ouvidas.append(t) or "Oi Vitor")
    assert feitos == ["voz respondida"] and ouvidas == ["oi emily"]
    assert relay.comandos[0][0] == "falar" and relay.comandos[0][1]["texto"] == "Oi Vitor"
    assert relay.comandos[0][2] == "tv1"
    assert te.ciclo(relay, responder_voz=lambda t: ouvidas.append(t) or "de novo") == []
    assert ouvidas == ["oi emily"]


def test_luz_executa_e_avisa(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_DATA_DIR", str(tmp_path))
    te.gravar_ultimo_id(0)
    relay = RelayFalso([_ev(1, "luz", acao="ligar", origem="sonho"),
                        _ev(2, "luz", acao="explodir")])
    acoes = []
    feitos = te.ciclo(relay, luz=lambda a: acoes.append(a) or {"ok": True, "mensagem": "Liguei."})
    assert acoes == ["ligar"] and feitos == ["luz ligar ok", "luz ignorada (explodir)"]
    assert [c[0] for c in relay.comandos] == ["aviso", "sonho"]
    assert relay.comandos[1][1] == {"luz": "ligada"}


def test_evento_que_falha_nao_trava_os_outros(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_DATA_DIR", str(tmp_path))
    te.gravar_ultimo_id(0)
    relay = RelayFalso([_ev(1, "voz", texto="a"), _ev(2, "midia", estado="tocando")])

    def quebra(_):
        raise RuntimeError("modelo fora")
    feitos = te.ciclo(relay, responder_voz=quebra)
    assert feitos == ["voz falhou: RuntimeError", "ignorado (midia)"]
    assert te.ler_ultimo_id() == 2


class RelayComAudio(RelayFalso):
    def __init__(self, eventos):
        super().__init__(eventos)
        self.audios = []

    def audio(self, mp3):
        self.audios.append(mp3)
        return "a" * 32


def test_voz_manda_audio_junto_da_legenda(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_DATA_DIR", str(tmp_path))
    te.gravar_ultimo_id(1)
    relay = RelayComAudio([_ev(2, "voz", texto="que horas são")])
    feitos = te.ciclo(relay, responder_voz=lambda t: "São cinco", gerar_audio=lambda t: b"MP3")
    assert feitos == ["voz respondida"] and relay.audios == [b"MP3"]
    tipo, dados, _ = relay.comandos[0]
    assert tipo == "falar" and dados["texto"] == "São cinco" and dados["audio_id"] == "a" * 32


def test_voz_sem_audio_ainda_mostra_legenda(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_DATA_DIR", str(tmp_path))
    te.gravar_ultimo_id(1)
    relay = RelayComAudio([_ev(2, "voz", texto="oi")])

    def quebra(_t):
        raise RuntimeError("fish fora")

    assert te.ciclo(relay, responder_voz=lambda t: "Oi", gerar_audio=quebra) == ["voz respondida"]
    assert relay.comandos[0][1]["texto"] == "Oi" and "audio_id" not in relay.comandos[0][1]


def test_texto_falavel_tira_markdown_e_link():
    import voz_tv
    assert voz_tv.texto_falavel("**Oi** Vitor, vê https://x.com/a `ok`") == "Oi Vitor, vê ok"


def test_voz_local_so_registra_sem_responder(tmp_path, monkeypatch):
    monkeypatch.setenv("EMILY_DATA_DIR", str(tmp_path))
    import tv_eventos
    registros = []

    class R:
        def __init__(self): self.cmds = []
        def comando(self, *a, **k): self.cmds.append(a)
    r = R()
    ev = {"id": 9, "tipo": "voz_local", "device_id": "tv",
          "dados": {"texto": "abre o youtube", "app": "YouTube"}}
    rot = tv_eventos.tratar_evento(ev, r, lambda t: "nao devia", lambda a: {},
                                   registrar_local=lambda t, resp: registros.append((t, resp)))
    assert rot == "voz local (YouTube)"
    assert r.cmds == []
    assert registros == [("abre o youtube", "Abri o YouTube.")]
