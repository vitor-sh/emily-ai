"""Leitura segura dos metadados das sessões de programação.

Versões antigas liam JSON UTF-8 com a codificação padrão do Windows e depois o
regravavam em UTF-8. Cada ciclo adicionava mojibake ao objetivo. Consultas são
sempre somente leitura; arquivos exagerados ganham um resumo limitado e nunca
são carregados inteiros na memória.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

LIMITE_JSON = 8 * 1024 * 1024
LIMITE_RESUMO = 1024 * 1024
LIMITE_OBJETIVO = 2000
LIMITE_LINHA_JSONL = 256 * 1024
MAX_LINHAS_JSONL = 100_000

# "Ã" isolado pode ser legítimo; as sequências abaixo são características de
# UTF-8 interpretado como cp1252, inclusive depois de várias regravações.
_MOJIBAKE = re.compile(
    r"Ã[\u0080-\u00ff\u0192]|Ãƒ|Â[\u0080-\u00ff]|â[\u0080-\u00ff\u0192]|ð[\u0080-\u00ff]"
)


class MetadadosExcedemLimite(ValueError):
    """O arquivo não é seguro para json.loads; o original continua intacto."""

    def __init__(self, caminho, tamanho):
        self.caminho = Path(caminho)
        self.tamanho = int(tamanho)
        super().__init__(
            f"Os metadados antigos têm {self.tamanho} bytes e não serão carregados "
            "inteiros. A consulta resumida preserva o arquivo original."
        )


def _pontos_mojibake(texto: str) -> int:
    return len(_MOJIBAKE.findall(texto))


def _bytes_cp1252(texto: str) -> bytes:
    """Inverte inclusive controles U+0080–U+009F deixados pelo cp1252."""
    saida = bytearray()
    for caractere in texto:
        ponto = ord(caractere)
        if 0x80 <= ponto <= 0x9F:
            saida.append(ponto)
        else:
            saida.extend(caractere.encode("cp1252"))
    return bytes(saida)


def reparar_mojibake(texto):
    """Desfaz camadas comprováveis sem alterar texto comum ou adivinhar texto."""
    if not isinstance(texto, str) or not _pontos_mojibake(texto):
        return texto
    atual = texto
    for _ in range(16):
        antes = _pontos_mojibake(atual)
        if not antes:
            break
        try:
            candidato = _bytes_cp1252(atual).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            break
        depois = _pontos_mojibake(candidato)
        # Duas famílias de marcadores podem trocar de quantidade sem mudar a
        # soma (ÃƒÂ -> ÃƒÆ’Ã‚Â). Só aceita patamar se a próxima camada
        # comprovadamente diminuir a corrupção; nunca força texto comum.
        if candidato == atual or depois > antes:
            break
        if depois == antes:
            try:
                seguinte = _bytes_cp1252(candidato).decode('utf-8')
            except (UnicodeEncodeError, UnicodeDecodeError):
                break
            if _pontos_mojibake(seguinte) >= antes:
                break
        atual = candidato
    return atual


def reparar_textos(valor):
    if isinstance(valor, str):
        return reparar_mojibake(valor)
    if isinstance(valor, list):
        return [reparar_textos(item) for item in valor]
    if isinstance(valor, tuple):
        return tuple(reparar_textos(item) for item in valor)
    if isinstance(valor, dict):
        return {chave: reparar_textos(item) for chave, item in valor.items()}
    return valor


def decodificar_bytes(bruto: bytes) -> str:
    try:
        return bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return bruto.decode("cp1252")
        except UnicodeDecodeError:
            return bruto.decode("utf-8", errors="replace")


def decodificar_texto(caminho, limite=LIMITE_JSON) -> str:
    caminho = Path(caminho)
    tamanho = caminho.stat().st_size
    if tamanho > limite:
        raise MetadadosExcedemLimite(caminho, tamanho)
    return decodificar_bytes(caminho.read_bytes())


def ler_json(caminho, limite=LIMITE_JSON):
    return reparar_textos(json.loads(decodificar_texto(caminho, limite)))


def _decodificar_string_parcial(texto: str, inicio: int, limite=LIMITE_OBJETIVO):
    """Lê uma string JSON do prefixo, mesmo quando o restante é gigante."""
    cru = []
    escapado = False
    completo = False
    # O limite vale para o resultado, não para escapes JSON.
    for caractere in texto[inicio:inicio + 16000]:
        if caractere == '"' and not escapado:
            completo = True
            break
        cru.append(caractere)
        if caractere == "\\" and not escapado:
            escapado = True
        else:
            escapado = False
        if not escapado and len(cru) >= limite * 2:
            break
    fragmento = "".join(cru)
    for _ in range(8):
        try:
            valor = json.loads('"' + fragmento + '"')
            return reparar_mojibake(valor[:limite]), completo and len(valor) <= limite
        except ValueError:
            fragmento = fragmento[:-1]
    return "", False


def _campo_texto(texto: str, chave: str, ultimo=False):
    marcas = list(re.finditer(r'"' + re.escape(chave) + r'"\s*:\s*"', texto))
    if not marcas:
        return "", False
    marca = marcas[-1] if ultimo else marcas[0]
    return _decodificar_string_parcial(texto, marca.end())


def _campo_numero(texto: str, chave: str):
    marca = re.search(r'"' + re.escape(chave) + r'"\s*:\s*(-?\d+(?:\.\d+)?)', texto)
    return float(marca.group(1)) if marca else 0


def resumo_sessao(caminho):
    """Devolve os campos de consulta sem jamais regravar a sessão.

    Arquivos normais usam o JSON completo. Nos corrompidos/exagerados, lê no
    máximo 2 MiB (começo e fim), recupera o que for comprovável e sinaliza o
    que não foi possível afirmar.
    """
    caminho = Path(caminho)
    tamanho = caminho.stat().st_size
    if tamanho <= LIMITE_JSON:
        dados = ler_json(caminho)
        if isinstance(dados, dict):
            return dict(dados, metadados_excedem_limite=False, tamanho_bytes=tamanho)
        raise ValueError('Metadados da sessão não são um objeto JSON.')
    with caminho.open("rb") as arquivo:
        inicio = decodificar_bytes(arquivo.read(LIMITE_RESUMO))
        if tamanho > LIMITE_RESUMO:
            arquivo.seek(-LIMITE_RESUMO, 2)
            fim = decodificar_bytes(arquivo.read(LIMITE_RESUMO))
        else:
            fim = ""
    objetivo, objetivo_completo = _campo_texto(inicio, "objetivo")
    identidade, _ = _campo_texto(inicio, "id")
    projeto, _ = _campo_texto(inicio, "projeto")
    estado, _ = _campo_texto(fim, "estado", ultimo=True)
    estados = {"preparando", "aplicado", "desfeito", "publicando", "publicado", "falha_publicacao"}
    if estado not in estados:
        estado = "metadados_excedem_limite"
    if not objetivo:
        objetivo = "Objetivo antigo não recuperado no resumo seguro."
    elif not objetivo_completo:
        objetivo += "…"
    return {
        "id": identidade or caminho.parent.name,
        "objetivo": objetivo,
        "projeto": projeto,
        "criado": _campo_numero(inicio, "criado"),
        "estado": estado,
        "aplicacao": None,
        "jobs": [],
        "eventos": [],
        "metadados_excedem_limite": True,
        "tamanho_bytes": tamanho,
        "aviso_metadados": (
            "Metadados antigos excedem o limite seguro; esta consulta é resumida. "
            "O arquivo original foi preservado e não pode ser usado para aplicar código."
        ),
    }


def ler_jsonl(caminho):
    """Lê registros úteis sem carregar uma linha corrompida sem limite."""
    caminho = Path(caminho)
    if not caminho.is_file():
        return []
    itens = []
    with caminho.open('r', encoding='utf-8-sig', errors='replace') as arquivo:
        for numero in range(MAX_LINHAS_JSONL):
            linha = arquivo.readline(LIMITE_LINHA_JSONL + 1)
            if not linha:
                break
            if len(linha) > LIMITE_LINHA_JSONL and not linha.endswith('\n'):
                # Descarta somente o restante da linha exagerada; a próxima
                # entrada continua legível e o arquivo não é alterado.
                while linha and not linha.endswith('\n'):
                    linha = arquivo.readline(LIMITE_LINHA_JSONL + 1)
                continue
            try:
                item = reparar_textos(json.loads(linha))
                if isinstance(item, dict):
                    itens.append(item)
            except (ValueError, json.JSONDecodeError):
                continue
    return itens


def salvar_json(caminho, dados):
    """Mantém o formato atômico antigo, mas nunca depende do locale do Windows."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    dados = reparar_textos(dados)
    # Objetivo e eventos não podem crescer sem limite nem engolir a saída
    # inteira de uma ferramenta. O código e os logs completos ficam nos seus
    # arquivos próprios; os metadados guardam apenas o resumo consultável.
    if isinstance(dados, dict):
        if isinstance(dados.get("objetivo"), str):
            dados["objetivo"] = dados["objetivo"][:LIMITE_OBJETIVO]
        if isinstance(dados.get("eventos"), list):
            eventos = []
            for evento in dados["eventos"][-120:]:
                if isinstance(evento, dict) and isinstance(evento.get("texto"), str):
                    evento = dict(evento, texto=evento["texto"][:1200])
                eventos.append(evento)
            dados["eventos"] = eventos
    import os
    import uuid
    temporario = caminho.with_name(f'.{caminho.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp')
    try:
        with temporario.open("w", encoding="utf-8", newline="\n") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False, indent=2)
        try:
            os.chmod(temporario, 0o600)
        except OSError:
            pass
        # Antivírus, indexador e o worker podem segurar o destino por alguns
        # instantes no Windows. Cada escritor tem um temporário único e a
        # substituição tenta de novo sem deixar um JSON pela metade.
        for tentativa in range(12):
            try:
                os.replace(temporario, caminho)
                break
            except PermissionError:
                if os.name != "nt" or tentativa == 11:
                    raise
                time.sleep(0.05 * (tentativa + 1))
    finally:
        try:
            temporario.unlink(missing_ok=True)
        except OSError:
            pass


def listar_sessoes(store, limite=20):
    store = Path(store)
    if not store.is_dir():
        return []
    arquivos = sorted(store.glob("*/session.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    resultado = []
    for caminho in arquivos[:limite]:
        try:
            resumo = resumo_sessao(caminho)
            item = {chave: resumo.get(chave) for chave in ("id", "objetivo", "estado", "criado")}
            item["metadados_excedem_limite"] = bool(resumo.get("metadados_excedem_limite"))
            if resumo.get("aviso_metadados"):
                item["aviso"] = resumo["aviso_metadados"]
            resultado.append(item)
        except (OSError, ValueError, json.JSONDecodeError):
            # Um arquivo inválido não pode derrubar a recuperação das demais.
            resultado.append({
                "id": caminho.parent.name, "objetivo": "Metadados ilegíveis; arquivo preservado.",
                "estado": "metadados_ilegiveis", "criado": caminho.stat().st_mtime or time.time(),
                "metadados_excedem_limite": False,
            })
    return resultado
