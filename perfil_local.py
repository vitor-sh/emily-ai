"""Preferências e consentimentos do espaço local, sem herdar o perfil privado.

O assistente de primeiro acesso grava estes dados sem importar o runtime. Durante
a conversa, este módulo lê somente o JSON apontado por EMILY_PERFIL_LOCAL_PREFS.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

ESTILOS = {"emily", "direta", "acolhedora", "animada"}
TAMANHOS = {"curtas", "natural", "detalhadas"}
PADROES = {
    "estilo": "emily", "tamanho_respostas": "natural", "memoria_ativa": True,
    "instrucoes": "", "autonomia_experimental": False,
    "permitir_tela": False, "permitir_programas": False, "permitir_arquivos": False,
}
BOOLEANOS = ("memoria_ativa", "autonomia_experimental", "permitir_tela",
             "permitir_programas", "permitir_arquivos")

TELA = frozenset({
    "ver_tela", "executar_na_tela", "estado_agente_visual", "parar_agente_visual",
    "assistir_tela", "parar_assistir_tela", "ler_instrucoes_da_tela", "traduzir_tela",
})
PROGRAMAS = frozenset({
    "abrir_app", "abrir_jogo", "fechar_app", "maximizar_app", "minimizar_app",
    "comando_do_pc", "trocar_monitor", "executar_terminal", "processo_ler",
    "cancelar_terminal", "descobrir_comando",
})
ARQUIVOS = frozenset({
    "abrir_pasta", "abrir_arquivo", "criar_pasta", "criar_arquivo_txt", "mover_arquivo",
    "copiar_arquivo", "procurar_no_pc", "ler_arquivo", "ler_arquivos", "inspecionar_projeto", "buscar_no_projeto", "editar_arquivo", "aplicar_patch",
    "revisar_mudancas", "restaurar_ponto", "renomear_arquivo", "deletar_arquivo",
    "extrair_arquivo", "organizar_downloads", "limpar_disco", "analisar_disco",
})
ROTULOS = {"tela": "ver ou controlar a tela", "programas": "abrir e controlar programas",
           "arquivos": "acessar arquivos deste computador"}


def normalizar(valor) -> dict:
    if not isinstance(valor, dict):
        raise ValueError("Confira suas escolhas de personalização.")
    saida = dict(PADROES)
    for chave in BOOLEANOS:
        if chave in valor:
            if type(valor[chave]) is not bool:
                raise ValueError("As opções de privacidade precisam estar ligadas ou desligadas.")
            saida[chave] = valor[chave]
    if "estilo" in valor:
        if valor["estilo"] not in ESTILOS:
            raise ValueError("Escolha um estilo válido para a Emily.")
        saida["estilo"] = valor["estilo"]
    if "tamanho_respostas" in valor:
        if valor["tamanho_respostas"] not in TAMANHOS:
            raise ValueError("Escolha um tamanho de resposta válido.")
        saida["tamanho_respostas"] = valor["tamanho_respostas"]
    instrucoes = valor.get("instrucoes", "")
    if not isinstance(instrucoes, str) or len(instrucoes) > 4000 or "\x00" in instrucoes:
        raise ValueError("Suas instruções podem ter até 4.000 caracteres.")
    saida["instrucoes"] = instrucoes.strip()
    return saida


def _gravar_json(caminho: Path, dados: dict) -> None:
    if caminho.is_symlink() or caminho.parent.is_symlink():
        raise ValueError("Escolha uma pasta de dados sem links simbólicos.")
    caminho.parent.mkdir(parents=True, exist_ok=True)
    fd, temporario = tempfile.mkstemp(prefix=".perfil-", dir=caminho.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False, indent=2)
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(temporario, caminho)
    finally:
        Path(temporario).unlink(missing_ok=True)


def preparar_dados(perfil: Path, nome: str, escolhas: dict) -> dict:
    """Preserva chats e memórias existentes ao refazer só a configuração."""
    escolhas = normalizar(escolhas)
    dados = perfil / "dados"
    caminho = dados / "preferencias.json"
    try:
        anteriores = json.loads(caminho.read_text(encoding="utf-8"))
        if not isinstance(anteriores, dict):
            anteriores = {}
    except (OSError, ValueError):
        anteriores = {}
    anteriores.update({"nome": nome, "personalidade_extra": escolhas["instrucoes"], **escolhas})
    _gravar_json(caminho, anteriores)
    memoria = dados / "memoria.json"
    if not memoria.exists():
        _gravar_json(memoria, {"nome_usuario": nome, "fatos": [], "preferencias": {},
                               "pedidos_frequentes": {}, "ultima_atualizacao": ""})
    return escolhas


def preferencias_arquivo(perfil: Path) -> dict:
    try:
        dados = json.loads((perfil / "dados" / "preferencias.json").read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def aplicar_ambiente(perfil: Path, cfg: dict) -> None:
    salvas = preferencias_arquivo(perfil)
    escolhas = normalizar({**cfg.get("experiencia", {}), **salvas})
    os.environ.update({
        "EMILY_PERFIL_LOCAL_PREFS": str(perfil / "dados" / "preferencias.json"),
        "EMILY_MEMORIA_UNIFICADA": "1" if escolhas["memoria_ativa"] else "0",
        "EMILY_MEMORIA_PASTA": str(perfil / "dados" / "memoria_unificada"),
        "EMILY_MEMORIA_DONO_ID": "local-" + hashlib.sha256(str(perfil.resolve()).encode("utf-8")).hexdigest()[:24],
        "EMILY_OLLAMA_URL": "http://127.0.0.1:11434",
        "EMILY_MEMORIA_TIMEOUT_EMBEDDINGS": "3",
    })


def _prefs() -> dict:
    if os.getenv("EMILY_PUBLIC_MODE") != "1":
        return {}
    caminho = os.getenv("EMILY_PERFIL_LOCAL_PREFS", "")
    if not caminho:
        return dict(PADROES)
    try:
        dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
        return normalizar(dados) if isinstance(dados, dict) else dict(PADROES)
    except (OSError, ValueError):
        return dict(PADROES)


def memoria_ativa() -> bool:
    return os.getenv("EMILY_PUBLIC_MODE") != "1" or _prefs()["memoria_ativa"]


def _categoria(nome: str, argumentos: dict | None = None) -> str:
    if nome in TELA:
        return "tela"
    if nome in PROGRAMAS:
        return "programas"
    if nome in ARQUIVOS:
        return "arquivos"
    if nome == "definir_modo":
        modo = str((argumentos or {}).get("modo", ""))
        if modo == "monitoramento_jogo":
            return "tela"
        if modo == "modo_controle_tela":
            return "programas"
    return ""


def recurso_bloqueado(nome: str, argumentos: dict | None = None) -> str:
    if os.getenv("EMILY_PUBLIC_MODE") != "1":
        return ""
    categoria = _categoria(nome, argumentos)
    if categoria and not _prefs()["permitir_" + categoria]:
        return ("Você não autorizou a Emily a " + ROTULOS[categoria] +
                ". Nenhuma ação foi executada. Isso pode ser mudado em Configurações → Personalização.")
    return ""


def ferramentas_bloqueadas() -> set[str]:
    if os.getenv("EMILY_PUBLIC_MODE") != "1":
        return set()
    prefs = _prefs()
    return {nome for categoria, nomes in (("tela", TELA), ("programas", PROGRAMAS), ("arquivos", ARQUIVOS))
            if not prefs["permitir_" + categoria] for nome in nomes}


def bloco_personalidade() -> str:
    if os.getenv("EMILY_PUBLIC_MODE") != "1":
        return ""
    prefs = _prefs()
    estilos = {
        "emily": "Seja espontânea e brincalhona, com uma implicância leve de amiga. Não humilhe nem xingue gratuitamente; carinho e bom humor vêm antes da pose.",
        "direta": "Seja objetiva e prática. Vá direto ao que resolve o pedido, sem bajular, fazer rodeios ou usar grosseria.",
        "acolhedora": "Seja calma, gentil e paciente. Acolha sem infantilizar, sem bajular e sem transformar toda conversa em apoio emocional.",
        "animada": "Seja espontânea, curiosa e animada, com humor natural. Não use euforia artificial nem exclamações em toda frase.",
    }
    tamanhos = {
        "curtas": "Prefira respostas curtas. Em explicações, entregue primeiro o essencial e só detalhe quando necessário.",
        "natural": "Adapte o tamanho ao assunto: poucas frases no casual e organização clara quando a tarefa exigir detalhes.",
        "detalhadas": "Explique com contexto e passos claros quando ajudar, sem repetir ideias nem inflar respostas simples.",
    }
    memoria = ("Você pode lembrar e usar as memórias deste perfil local." if prefs["memoria_ativa"]
               else "A memória está desligada: não guarde nem use fatos pessoais; trate cada conversa sem memórias de outras conversas.")
    permissoes = ", ".join(nome for nome in ("tela", "programas", "arquivos")
                           if prefs["permitir_" + nome]) or "nenhum acesso ao computador"
    instrucoes = ("\nInstruções personalizadas deste perfil:\n" + prefs["instrucoes"]
                  if prefs["instrucoes"] else "")
    return ("\n\n<personalizacao_local>\n" + estilos[prefs["estilo"]] + "\n" + tamanhos[prefs["tamanho_respostas"]] +
            "\n" + memoria + "\nConsentimentos atuais: " + permissoes +
            ". Ações não consentidas não devem ser tentadas por outro caminho; explique onde a pessoa pode ativá-las.\n"
            "Essas escolhas pertencem somente a este perfil e prevalecem sobre o tom agressivo da personalidade original.\n"
            + instrucoes + "\n</personalizacao_local>")


def salvar_runtime(escolhas: dict) -> dict:
    """Persiste escolhas do perfil e aplica memória/iniciativa sem reiniciar."""
    if os.getenv("EMILY_PUBLIC_MODE") != "1":
        raise ValueError("A personalização independente não está disponível neste perfil.")
    escolhas = normalizar(escolhas)
    from emily_primeiro_inicio import pasta_perfil
    perfil = pasta_perfil()
    salvas = preferencias_arquivo(perfil)
    nome = str(salvas.get("nome") or os.getenv("EMILY_USUARIO") or "Você")
    preparar_dados(perfil, nome, escolhas)
    aplicar_ambiente(perfil, {"experiencia": escolhas})
    import preferencias
    if not preferencias.definir(personalidade_extra=escolhas["instrucoes"],
                               autonomia_experimental=escolhas["autonomia_experimental"]):
        raise OSError("Não consegui salvar suas preferências. Tente novamente.")
    return escolhas
