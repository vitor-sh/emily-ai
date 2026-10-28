"""Cronometra os métodos da Api da interface (os que a tela chama ao abrir telas), sem janela.

Mede a 1ª chamada (inclui imports preguiçosos) e a 2ª (regime). Não altera nada:
só chama métodos de leitura. Uso: python3 tools/bench_api.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
t0 = time.perf_counter()
import interface_web  # noqa: E402

print(f"import interface_web: {(time.perf_counter() - t0) * 1000:.0f} ms")


class JanelaFalsa:
    _janela = None
    _avatar = ""

    def __getattr__(self, nome):
        return lambda *a, **k: None


api = interface_web.Api(JanelaFalsa())
METODOS = [
    "perfil", "listar_conversas", "estado_perfil", "estado_automacao", "listar_memoria", "sistema",
    "listar_pessoas_discord", "volume_voz", "discord_modelo", "ptt_tecla_estado",
    "gateway_endpoint_estado", "visual_modelo_estado", "tv_dispositivos", "agente_ui_estado",
    "code_listar_conversas", "cloud_listar",
]
for m in METODOS:
    fn = getattr(api, m, None)
    if fn is None:
        print(f"{m:26s} (não existe)")
        continue
    tempos = []
    for _ in range(2):
        a = time.perf_counter()
        try:
            fn()
            erro = ""
        except Exception as e:  # noqa: BLE001
            erro = f" ERRO {type(e).__name__}: {str(e)[:60]}"
        tempos.append((time.perf_counter() - a) * 1000)
    print(f"{m:26s} 1ª {tempos[0]:7.0f} ms   2ª {tempos[1]:7.0f} ms{erro}", flush=True)
os._exit(0)
