"""Catálogo real de ferramentas compartilhado pelo agente visual e pela Emily."""
from __future__ import annotations

# Não iniciar outro controlador do desktop dentro da sessão que já o controla.
EXCLUIDAS = frozenset({"executar_na_tela", "assistir_tela", "parar_assistir_tela",
                      "definir_modo", "modo_bastidor"})

# Além do núcleo da conversa: o que o prompt do agente visual manda usar
# (baixar, extrair, mexer em arquivo) sem precisar de busca.
EXTRAS_VISUAL = ("extrair_arquivo", "copiar_arquivo", "renomear_arquivo",
                 "baixar_arquivo_navegador")


def mesa(dominios=(), abertas=()):
    """Núcleo + extras do agente visual, com busca no resto (mesa_ferramentas)."""
    import mesa_ferramentas
    m = mesa_ferramentas.mesa_geral(abertas=abertas, extras_base=EXTRAS_VISUAL,
                                    excluir=EXCLUIDAS, rotulo="AGENTE-UI")
    for dominio in dominios:
        m.tratar(mesa_ferramentas.NOME_ABRIR, {"dominio": dominio})
    return m


def catalogo(dominios=(), abertas=()):
    return mesa(dominios, abertas).esquemas()


def texto_catalogo(esquemas):
    import json
    # Parâmetros inteiros; descrições compactas evitam pagar o catálogo inteiro
    # de conversa a cada captura e a cada verificação de clique.
    itens = []
    for e in esquemas:
        f = e["function"]
        itens.append({"nome": f["name"], "descricao": f["description"][:650],
                      "parametros": f["parameters"]})
    return json.dumps(itens, ensure_ascii=False, separators=(",", ":"))
