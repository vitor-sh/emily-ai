"""Entrada congelada do instalador: desbloqueia antes de importar o runtime.

O bootstrap histórico também lê um .env ao lado do executável. Aqui, uma vez
que o perfil privado foi aberto por senha, as credenciais já estão na memória
deste processo e nenhum arquivo de ambiente é lido novamente.
"""
from __future__ import annotations

import io
import os
import sys


def _preflight_privado() -> None:
    """Permite ao build provar a abertura real, sem tela nem .env aberto."""
    if (not ({"--config-preflight", "--gateway-preflight"} & set(sys.argv))
            and not os.getenv("EMILY_PREFLIGHT")):
        return
    senha = os.environ.pop("EMILY_MASTER_PASSWORD", "")
    if not senha or os.getenv("EMILY_PUBLIC_MODE") == "1":
        return
    import acesso_windows
    segredo = acesso_windows.abrir_privado(senha)
    if segredo is None:
        raise SystemExit("a senha do build não abriu as credenciais empacotadas")
    from dotenv import dotenv_values
    for chave, valor in dotenv_values(stream=io.StringIO(segredo.decode("utf-8"))).items():
        if chave and valor is not None:
            os.environ[chave] = valor
    os.environ["EMILY_ACESSO_PRIVADO"] = "1"


def iniciar() -> None:
    if "--browser-preflight" in sys.argv:
        import navegador_interno
        navegador_interno.validar_empacotamento()
        return
    import acesso_windows
    if (os.name == "nt" and getattr(sys, "frozen", False)
            and not ({"--config-preflight", "--gateway-preflight"} & set(sys.argv))
            and not os.getenv("EMILY_PREFLIGHT") and os.getenv("EMILY_PUBLIC_MODE") != "1"
            and acesso_windows.ultima_escolha() == "visitante"):
        os.environ["EMILY_PUBLIC_MODE"] = "1"
        from emily_primeiro_inicio import aplicar, carregar, pasta_perfil
        perfil = pasta_perfil()
        cfg = carregar(perfil)
        if cfg is not None:
            aplicar(perfil, cfg)
    # O ensaio do empacotador desbloqueia o perfil privado em memória antes
    # da escolha interativa. Sem isso, uma invocação sem argumentos abriria a
    # WebView no runner e aguardaria uma senha que ninguém pode digitar.
    _preflight_privado()
    acesso_windows.garantir_acesso()
    from emily_bootstrap import (
        _carregar_ambiente,
        _preparar_compatibilidade_linux,
        _preparar_runtime,
        _validar_configuracao_privada,
    )
    # No perfil privado desbloqueado, só a cópia em memória é autorizada. No
    # visitante, _carregar_ambiente retorna sem tocar no .env da instalação.
    if os.getenv("EMILY_ACESSO_PRIVADO") != "1":
        _carregar_ambiente()
    if "--public-preflight" in sys.argv:
        if os.getenv("EMILY_PUBLIC_MODE") != "1" or os.getenv("EMILY_ACESSO_PRIVADO") == "1":
            raise SystemExit("O preflight público precisa de um ambiente público isolado.")
        import llm
        rota = llm.rota("conversa")
        if rota.provedor != "publico" or rota.modelo != "modelo-de-teste":
            raise SystemExit("O modo público não carregou o provedor da configuração.")
        return
    if "--config-preflight" in sys.argv:
        _validar_configuracao_privada()
        return
    _preparar_runtime()
    _preparar_compatibilidade_linux()
    if os.name == "nt" and "--gateway-filho" in sys.argv:
        import gateway_windows_entry
        gateway_windows_entry.iniciar()
        return
    if os.name == "nt" and "--gateway" in sys.argv:
        import gateway_windows_entry
        gateway_windows_entry.supervisionar()
        return
    if os.name == "nt" and "--gateway-preflight" in sys.argv:
        import gateway_windows_entry
        gateway_windows_entry.iniciar(validar=True)
        return
    # Não iniciar threads nem a interface no ensaio do empacotador/atualizador.
    if os.getenv("EMILY_PREFLIGHT"):
        import atualizador_emily
        raise SystemExit(atualizador_emily.rodar_preflight())
    if os.name == "nt" and getattr(sys, "frozen", False) and os.getenv("EMILY_PUBLIC_MODE") != "1":
        try:
            import windows_update
            if windows_update.verificar_e_instalar():
                return
        except Exception as exc:
            print(f"[BOOTSTRAP] atualização Windows adiada: {exc}")
    import main  # noqa: F401 — mantém o ponto de entrada original


if __name__ == "__main__":
    iniciar()
