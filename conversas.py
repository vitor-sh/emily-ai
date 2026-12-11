"""
conversas.py — o histórico de conversas da interface, uma por chat.

O PEDIDO
────────
"quero que adicione o sistema de chats ali, igual funciona no GPT, claude...
que cada historico fica salvo em cada chat e eu consigo abrir"

TRÊS DECISÕES QUE IMPORTAM
──────────────────────────
1. GRAVAÇÃO ATÔMICA. Escreve num arquivo temporário e só então substitui o
   original (os.replace). Não é preciosismo: isto é o histórico de conversa do
   Vitor, e o programa fecha por Ctrl+C, por crash de driver de áudio e pelo
   atexit. Gravar direto no arquivo final deixa uma janela em que um fechamento
   no meio da escrita corta o JSON e apaga TODAS as conversas de uma vez. O
   replace é atômico no Windows e no Linux.

2. ID E TÍTULO SÃO SEPARADOS. O título vem da primeira mensagem e pode ser
   trocado; o id nunca muda. Título como chave quebraria no primeiro "renomeia
   essa conversa", e duas conversas começadas com a mesma frase colidiriam.

3. TETO EM CONVERSA E EM MENSAGEM. Sem teto, o arquivo cresce pra sempre e a
   interface passa a carregar megabytes no boot. A conversa mais velha sai
   quando estoura, que é o comportamento de qualquer app de chat.

O QUE ESTE MÓDULO NÃO FAZ
─────────────────────────
Não fala com o modelo e não sabe o que é contexto de LLM. Ele guarda e devolve
texto. Quem decide reconstruir o contexto da Emily ao abrir uma conversa antiga
é a interface, chamando o modelo.py — separado de propósito, porque assim este
arquivo dá pra testar sem subir nada.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import unicodedata
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlsplit

# Fica na casa do usuário, não na pasta do projeto: é dado dele, e não deve
# entrar no repositório nem ser apagado num git clean.
ARQUIVO = Path(os.getenv("EMILY_ARQUIVO_CONVERSAS",
                         str(Path.home() / ".emily_conversas.json")))

# Quantas conversas guardar. Passando disso, a mais antiga sai.
MAX_CONVERSAS = int(os.getenv("EMILY_MAX_CONVERSAS", "80"))

# Quantas mensagens por conversa. Conversa de voz longa pode passar de mil.
MAX_MENSAGENS = int(os.getenv("EMILY_MAX_MENSAGENS_CONVERSA", "400"))

# Tamanho do título derivado da primeira mensagem.
MAX_TITULO = 46

_lock = threading.RLock()
_cache: Optional[dict] = None
_cache_id: tuple[str, int] | None = None
# Hash do JSON de cada conversa como está no banco: _salvar só regrava a
# conversa cujo hash mudou, em vez do acervo inteiro a cada mensagem.
_hashes: Dict[str, str] = {}
_apagadas_lidas: Dict[str, float] = {}
_con: Optional[sqlite3.Connection] = None
_con_caminho = ""
_trava_local = threading.local()


def _caminho_db() -> Path:
    """O banco fica ao lado do JSON antigo (ARQUIVO continua sendo a referência)."""
    return ARQUIVO.with_suffix(".db")


@contextmanager
def _bloqueio_entre_processos():
    """Serializa edições da janela e do gateway no mesmo histórico.

    Reentrante na mesma thread: flock de um segundo descritor do mesmo
    processo travaria para sempre esperando o primeiro.
    """
    if getattr(_trava_local, "nivel", 0):
        _trava_local.nivel += 1
        try:
            yield
        finally:
            _trava_local.nivel -= 1
        return
    _trava_local.nivel = 1
    try:
        with _bloqueio_arquivo():
            yield
    finally:
        _trava_local.nivel = 0


@contextmanager
def _bloqueio_arquivo():
    trava_path = ARQUIVO.with_name(ARQUIVO.name + ".lock")
    trava_path.parent.mkdir(parents=True, exist_ok=True)
    with trava_path.open("a+b") as trava:
        if os.name == "nt":
            import msvcrt
            if trava.tell() == 0:
                trava.write(b"0")
                trava.flush()
            trava.seek(0)
            msvcrt.locking(trava.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                trava.seek(0)
                msvcrt.locking(trava.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(trava.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(trava.fileno(), fcntl.LOCK_UN)


_ESQUEMA = """
CREATE TABLE IF NOT EXISTS conversas (
    id     TEXT PRIMARY KEY,
    mexida REAL NOT NULL DEFAULT 0,
    dados  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS apagadas (
    id     TEXT PRIMARY KEY,
    quando REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
"""


def _hash(texto: str) -> str:
    return hashlib.sha1(texto.encode("utf-8")).hexdigest()


def _conexao() -> sqlite3.Connection:
    """Uma conexão por caminho de banco; os testes trocam ARQUIVO à vontade."""
    global _con, _con_caminho, _cache, _cache_id
    caminho = str(_caminho_db())
    if _con is not None and _con_caminho == caminho:
        return _con
    if _con is not None:
        try:
            _con.close()
        except sqlite3.Error:
            pass
        _con = None
        _cache, _cache_id = None, None
        _hashes.clear()
        _apagadas_lidas.clear()
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(caminho, timeout=30, check_same_thread=False,
                          isolation_level=None)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=FULL")
    con.executescript(_ESQUEMA)
    _migrar_json(con)
    _con, _con_caminho = con, caminho
    return con


def _migrar_json(con: sqlite3.Connection) -> None:
    """Importa o ~/.emily_conversas.json antigo uma única vez.

    O JSON não é apagado: vira <nome>.antes-do-sqlite.json, que é o backup.
    JSON corrompido segue a regra antiga (vira .quebrado.json e começa limpo).
    """
    if con.execute("SELECT 1 FROM meta WHERE chave='migrado'").fetchone():
        return
    dados = None
    quebrado = False
    con.execute("BEGIN IMMEDIATE")
    try:
        if con.execute("SELECT 1 FROM meta WHERE chave='migrado'").fetchone():
            con.execute("COMMIT")
            return
        if ARQUIVO.exists():
            try:
                with open(ARQUIVO, encoding="utf-8") as f:
                    dados = json.load(f)
                if not isinstance(dados, dict) or not isinstance(dados.get("conversas"), list):
                    raise ValueError("formato inesperado")
            except (json.JSONDecodeError, ValueError, OSError) as e:
                _log(f"não consegui ler o histórico ({e}); começando limpo")
                dados, quebrado = None, True
        for c in (dados or {}).get("conversas", []):
            if isinstance(c, dict) and c.get("id"):
                con.execute(
                    "INSERT OR REPLACE INTO conversas(id, mexida, dados) VALUES(?,?,?)",
                    (str(c["id"]), float(c.get("mexida", 0) or 0),
                     json.dumps(c, ensure_ascii=False)))
        apagadas = (dados or {}).get("apagadas", {})
        for cid, quando in (apagadas.items() if isinstance(apagadas, dict) else []):
            try:
                con.execute("INSERT OR REPLACE INTO apagadas(id, quando) VALUES(?,?)",
                            (str(cid), float(quando)))
            except (TypeError, ValueError):
                continue
        con.execute("INSERT OR REPLACE INTO meta(chave, valor) VALUES('migrado', ?)",
                    (str(time.time()),))
        con.execute("INSERT OR IGNORE INTO meta(chave, valor) VALUES('geracao', '1')")
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    destino = None
    if dados is not None:
        destino = ARQUIVO.with_suffix(".antes-do-sqlite.json")
        _log(f"histórico migrado para {_caminho_db().name} "
             f"({len(dados.get('conversas', []))} conversas); backup em {destino.name}")
    elif quebrado:
        destino = ARQUIVO.with_suffix(".quebrado.json")
        _log(f"o arquivo velho ficou em {destino.name}")
    if destino is not None:
        try:
            ARQUIVO.replace(destino)
        except OSError:
            pass


def _id_arquivo() -> tuple[str, int]:
    """Identidade do acervo: muda a cada gravação de qualquer processo."""
    try:
        linha = _conexao().execute(
            "SELECT valor FROM meta WHERE chave='geracao'").fetchone()
        return str(_caminho_db()), int(linha[0]) if linha else 0
    except (sqlite3.Error, OSError, ValueError):
        return str(_caminho_db()), -1


def _log(msg: str) -> None:
    print(f"[CONVERSAS] {msg}")


# ═════════════════════════════════════════════════════════════════
# DISCO
# ═════════════════════════════════════════════════════════════════

def _vazio() -> dict:
    return {"versao": 1, "conversas": []}


def _carregar() -> dict:
    global _cache, _cache_id
    with _lock:
        arquivo_id = _id_arquivo()
        if _cache is not None and _cache_id == arquivo_id:
            return _cache
        dados = _vazio()
        _hashes.clear()
        _apagadas_lidas.clear()
        try:
            con = _conexao()
            # Leitura num snapshot só: outro processo gravando no meio não
            # deixa a lista meio nova, meio velha.
            con.execute("BEGIN")
            try:
                geracao = con.execute(
                    "SELECT valor FROM meta WHERE chave='geracao'").fetchone()
                linhas = con.execute(
                    "SELECT id, dados FROM conversas ORDER BY mexida").fetchall()
                apagadas = con.execute("SELECT id, quando FROM apagadas").fetchall()
            finally:
                con.execute("COMMIT")
            for cid, bruto in linhas:
                try:
                    c = json.loads(bruto)
                except json.JSONDecodeError:
                    _log(f"conversa {cid} ilegível no banco; ignorada")
                    continue
                if isinstance(c, dict):
                    dados["conversas"].append(c)
                    _hashes[cid] = _hash(bruto)
            dados["apagadas"] = {cid: float(q) for cid, q in apagadas}
            _apagadas_lidas.update(dados["apagadas"])
            arquivo_id = (str(_caminho_db()), int(geracao[0]) if geracao else 0)
        except (sqlite3.Error, OSError) as e:
            # Banco ilegível não pode impedir a Emily de abrir; nada é apagado.
            _log(f"não consegui ler o histórico ({e})")
            arquivo_id = (str(_caminho_db()), -1)
        _cache = dados
        _cache_id = arquivo_id
        return _cache


def _salvar() -> None:
    """Grava só as conversas que mudaram, numa transação. Ver a decisão 1."""
    global _cache_id, _cache
    with _lock:
        dados = _cache if _cache is not None else _carregar()
        atuais: Dict[str, str] = {}
        for c in dados.get("conversas", []):
            if isinstance(c, dict) and c.get("id"):
                atuais[str(c["id"])] = json.dumps(c, ensure_ascii=False)
        apagadas = {str(k): float(v) for k, v in (dados.get("apagadas") or {}).items()}
        try:
            con = _conexao()
            con.execute("BEGIN IMMEDIATE")
            try:
                for cid in [k for k in _hashes if k not in atuais]:
                    con.execute("DELETE FROM conversas WHERE id=?", (cid,))
                for cid, bruto in atuais.items():
                    if _hashes.get(cid) == _hash(bruto):
                        continue
                    mexida = float(json.loads(bruto).get("mexida", 0) or 0)
                    con.execute(
                        "INSERT OR REPLACE INTO conversas(id, mexida, dados) VALUES(?,?,?)",
                        (cid, mexida, bruto))
                for cid in [k for k in _apagadas_lidas if k not in apagadas]:
                    con.execute("DELETE FROM apagadas WHERE id=?", (cid,))
                for cid, quando in apagadas.items():
                    if _apagadas_lidas.get(cid) != quando:
                        con.execute(
                            "INSERT OR REPLACE INTO apagadas(id, quando) VALUES(?,?)",
                            (cid, quando))
                con.execute(
                    "UPDATE meta SET valor = CAST(valor AS INTEGER) + 1 "
                    "WHERE chave='geracao'")
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise
            _hashes.clear()
            _hashes.update({k: _hash(v) for k, v in atuais.items()})
            _apagadas_lidas.clear()
            _apagadas_lidas.update(apagadas)
            _cache_id = _id_arquivo()
        except (sqlite3.Error, OSError) as e:
            _log(f"não consegui gravar: {e}")
            # O cache tem mudanças que não chegaram ao disco: descarta para a
            # próxima leitura refletir o que de fato ficou gravado.
            _cache, _cache_id = None, None


def recarregar() -> None:
    """Joga o cache fora. Só pra teste e pra quem editar o arquivo à mão."""
    global _cache, _cache_id
    with _lock:
        _cache = None
        _cache_id = None


# ═════════════════════════════════════════════════════════════════
# TÍTULO
# ═════════════════════════════════════════════════════════════════

def titulo_de(texto: str) -> str:
    """
    Título a partir da primeira mensagem.

    Corta em espaço, não no meio da palavra: "analisa a pasta de mo…" fica pior
    que "analisa a pasta de…" e custa a mesma coisa fazer certo.
    """
    limpo = re.sub(r"\s+", " ", (texto or "").strip())
    limpo = re.sub(r"^@?emily[,:\s]+", "", limpo, flags=re.IGNORECASE).strip()
    if not limpo:
        return "Conversa nova"
    if len(limpo) <= MAX_TITULO:
        return limpo
    corte = limpo[:MAX_TITULO]
    if " " in corte:
        corte = corte[:corte.rindex(" ")]
    return corte.rstrip(".,;:!?-") + "…"


# ═════════════════════════════════════════════════════════════════
# API
# ═════════════════════════════════════════════════════════════════

def criar(primeira: str = "") -> str:
    """Abre uma conversa nova e devolve o id."""
    with _lock, _bloqueio_entre_processos():
        dados = _carregar()
        cid = uuid.uuid4().hex[:12]
        agora = time.time()
        dados["conversas"].append({
            "id": cid,
            "titulo": titulo_de(primeira),
            "criada": agora,
            "mexida": agora,
            "ramo": 0,
            "mensagens": [],
        })
        # Sem poda: com o SQLite gravando só a conversa mexida, o acervo pode
        # crescer. Quem quer tirar da frente arquiva; nada some calado.
        _salvar()
        return cid


def _achar(cid: str) -> Optional[dict]:
    for c in _carregar()["conversas"]:
        if c.get("id") == cid:
            return c
    return None


def _fontes_validas(fontes) -> List[dict]:
    """Guarda apenas links web curtos; dados de pesquisa não viram prompt."""
    saida = []
    vistos = set()
    for item in fontes if isinstance(fontes, list) else []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()[:1000]
        try:
            partes = urlsplit(url)
        except ValueError:
            continue
        if (partes.scheme not in {"https", "http"} or not partes.hostname
                or partes.username or partes.password or url in vistos):
            continue
        vistos.add(url)
        saida.append({"titulo": str(item.get("titulo") or partes.hostname)[:160],
                      "url": url})
        if len(saida) >= 16:
            break
    return saida


def acrescentar(cid: str, papel: str, texto: str, fontes=None,
               requisicao_id: str = "", anexos=None,
               durante_tarefa: bool = False, trilha=None,
               manter_pendente: bool = False, cartao=None) -> Optional[int]:
    """Guarda uma mensagem. papel = 'user' ou 'emily'.

    durante_tarefa: fala do Vitor no meio de uma tarefa (mensagem nova ou
    resposta de cartão). Continua no histórico e não toma o lugar do turno
    pendente da tarefa."""
    if not cid or not texto or not texto.strip():
        return
    with _lock, _bloqueio_entre_processos():
        c = _achar(cid)
        if c is None:
            return
        mensagem = {
            "papel": "emily" if papel == "emily" else "user",
            "texto": texto,
            "quando": time.time(),
        }
        if papel == "user" and anexos:
            mensagem["anexos"] = [str(a) for a in anexos if isinstance(a, str)][:12]
        if papel == "user" and requisicao_id:
            mensagem["requisicao_id"] = str(requisicao_id)[:80]
        if papel == "user" and durante_tarefa:
            mensagem["durante_tarefa"] = True
        if papel == "user" and isinstance(cartao, dict) and cartao.get("perguntas"):
            # Resposta a um cartão de perguntas: a tela redesenha o cartão
            # respondido ("Perguntou N coisas") quando a conversa reabre.
            mensagem["cartao"] = cartao
        fontes_ok = _fontes_validas(fontes) if papel == "emily" else []
        if fontes_ok:
            mensagem["fontes"] = fontes_ok
        c["mensagens"].append(mensagem)
        if papel == "user" and durante_tarefa:
            pass  # a tarefa em andamento continua sendo o turno pendente
        elif papel == "user":
            anterior = c.get("turno_pendente")
            retoma = _pendencia_e_tarefa(anterior) and pedido_de_retomada(texto)
            if retoma:
                anterior = _origem_da_retomada(c, anterior)
                mensagem["retoma_tarefa"] = True
            if _pendencia_e_tarefa(anterior):
                c["turno_para_retomada"] = anterior
            else:
                c.pop("turno_para_retomada", None)
            # Gravado junto do pedido: um crash antes da primeira ferramenta
            # ainda deixa visível a tarefa que ficou sem resposta.
            c["turno_pendente"] = {
                "pedido": texto[:500], "passo": "Preparando a resposta",
                "situacao": "em andamento", "conferir_acao": False,
                "quando": time.time(), "etapas": [], "tarefa": False,
                "indice_pedido": len(c["mensagens"]) - 1,
            }
            if retoma:
                pendente = c["turno_pendente"]
                pendente["indice_retomada"] = len(c["mensagens"]) - 1
                if type(anterior.get("indice_pedido")) is int:
                    origem = anterior["indice_pedido"]
                    pendente["indice_pedido"] = origem
                    mensagens = c["mensagens"]
                    if 0 <= origem < len(mensagens):
                        pendente["pedido"] = str(mensagens[origem].get("texto") or texto)[:500]
                else:
                    pendente.pop("indice_pedido", None)
        elif papel == "emily":
            atividade = _trilha_com_retomada(c, trilha)
            if atividade:
                mensagem["trilha"] = atividade
            if manter_pendente and isinstance(c.get("turno_pendente"), dict):
                c["turno_pendente"].update(parado=True, tarefa=True, trilha=atividade)
            else:
                c.pop("turno_pendente", None)
                c.pop("turno_para_retomada", None)
            c.pop("_galhos_antes_regen", None)
        # Preserve o original inteiro; o contexto de inferência é compactado separadamente.
        c["mexida"] = max(time.time(), float(c.get("mexida", 0)) + 0.001)
        # Conversa criada sem primeira mensagem (o Vitor clicou "Novo" e só
        # depois escreveu) ganha o título aqui.
        if c.get("titulo") in ("", "Conversa nova") and papel == "user":
            c["titulo"] = titulo_de(texto)
        _salvar()
        return len(c["mensagens"]) - 1


def localizar_requisicao(requisicao_id: str) -> Optional[str]:
    """Reconcilia envios cujo ACK da ponte JavaScript se perdeu."""
    chave = str(requisicao_id or "")[:80]
    if not chave:
        return None
    with _lock:
        for c in _carregar()["conversas"]:
            if any(m.get("requisicao_id") == chave for m in c.get("mensagens", [])):
                return c.get("id")
    return None


def turno_pendente(cid: str) -> Optional[dict]:
    """Ponto seguro para o usuário decidir após fechamento inesperado."""
    with _lock:
        c = _achar(cid)
        pendente = (c or {}).get("turno_pendente")
        return dict(pendente) if isinstance(pendente, dict) else None


def _pendencia_e_tarefa(pendente: object) -> bool:
    """Só ações reais ganham o aviso de tarefa interrompida no chat."""
    return bool(isinstance(pendente, dict) and (
        pendente.get("parado") or pendente.get("tarefa") or pendente.get("etapas")
        or pendente.get("conferir_acao")
        or pendente.get("passo") == "Regenerando a resposta"
    ))


def turno_pendente_visivel(cid: str) -> Optional[dict]:
    pendente = turno_pendente(cid)
    return pendente if _pendencia_e_tarefa(pendente) else None


PEDIDO_RETOMAR_TURNO = "Continue a tarefa anterior. Confira o estado atual antes de repetir qualquer ação."


def pedido_de_retomada(texto: str) -> bool:
    """Reconhece uma ordem humana para continuar a tarefa já aberta."""
    if texto == PEDIDO_RETOMAR_TURNO:
        return True
    t = "".join(c for c in unicodedata.normalize("NFKD", (texto or "").casefold())
                if not unicodedata.combining(c)).strip()
    if not t or len(t) > 1200 or t.endswith("?"):
        return False
    if re.match(r"^(?:nao|pare|cancele|esqueca)\b", t):
        return False
    prefixo = r"^(?:(?:emily+|emili|por favor)[\s,]+)*(?:pode\s+)?"
    if not re.match(prefixo + r"(?:continu(?:a+r?|e+)|retom[ae](?:r)?|prossig[ao]|volta|volte)\b", t):
        return False
    if re.search(r"\b(?:outra tarefa|novo assunto|mudar de assunto|nao (?:continue|continua|retome|retoma|mexa|mexer))\b", t):
        return False
    # Retomadas curtas e referências inequívocas também funcionam quando a
    # mensagem explica por que parou ou acrescenta uma instrução à tarefa.
    return bool(re.fullmatch(prefixo + r"(?:continua+|continue+|retoma|retome|prossiga)"
                             r"(?:[\s,]+(?:agora|ai|emily+|amiga|por favor|de novo|outra vez|novamente|isso|a tarefa|essa tarefa))*[.!…]*", t)
                or re.search(r"\b(?:de onde parou|pra onde (?:tinha )?parado|onde (?:voce |tu )?(?:tinha )?parou"
                             r"|(?:a |essa |mesma )?tarefa anterior|mesma tarefa|de onde (?:tinha )?parado"
                             r"|volta (?:pra|para) onde|ponto (?:salvo|em que parou))\b", t))


def _origem_da_retomada(c, pendente):
    """Reata uma retomada já salva como pedido independente por uma versão anterior."""
    mensagens = c.get("mensagens", [])
    atual = pendente.get("indice_pedido")
    anterior = c.get("turno_para_retomada") or {}
    origem = anterior.get("indice_pedido")
    if (type(atual) is int and type(origem) is int and 0 <= origem < atual < len(mensagens)
            and pedido_de_retomada(str(mensagens[atual].get("texto") or ""))
            and mensagens[origem].get("papel") == "user"):
        # As versões anteriores podiam deslocar o pedido a cada tentativa.
        # As falas durante a tarefa continuam sendo recuperadas como complementos.
        for indice in range(origem, -1, -1):
            mensagem = mensagens[indice]
            if mensagem.get("papel") != "user" or mensagem.get("durante_tarefa"):
                continue
            if not pedido_de_retomada(str(mensagem.get("texto") or "")):
                return dict(pendente, indice_pedido=indice)
    return pendente


def retomada_em_curso(cid: str, texto: str) -> bool:
    with _lock:
        c = _achar(cid) or {}
        p = c.get("turno_pendente") or {}
        i = p.get("indice_retomada")
        mensagens = c.get("mensagens", [])
        return bool(type(i) is int and 0 <= i < len(mensagens)
                    and (mensagens[i].get("retoma_tarefa") or texto == PEDIDO_RETOMAR_TURNO)
                    and str(mensagens[i].get("texto") or "").strip() == texto.strip())


def _trilha_com_retomada(conversa, trilha):
    """Mantém os passos anteriores à retomada separados pela mensagem que a iniciou."""
    atual = conversa.get("turno_pendente") or {}
    anterior = conversa.get("turno_para_retomada") or {}
    indice = atual.get("indice_retomada")
    antigos = anterior.get("trilha")
    if type(indice) is int and isinstance(antigos, list) and antigos:
        return (antigos + [{"tipo": "complemento", "indice": indice}] + (trilha or []))[-200:]
    return trilha or []


def pedidos_da_retomada(cid: str) -> str:
    """Recupera as falas do usuário do turno parado, inclusive os complementos."""
    with _lock:
        c = _achar(cid) or {}
        anterior = c.get("turno_para_retomada")
        if not _pendencia_e_tarefa(anterior):
            return ""
        mensagens = c.get("mensagens", [])
        origem = anterior.get("indice_pedido")
        if type(origem) is int and 0 <= origem < len(mensagens):
            pedido = [
                m.get("texto", "") for i, m in enumerate(mensagens[origem:], origem)
                if m.get("papel") == "user" and (i == origem or m.get("durante_tarefa"))
                and m.get("texto") and m["texto"] != PEDIDO_RETOMAR_TURNO
            ]
            if pedido:
                return "\n".join(pedido)
        pedidos = []
        for mensagem in reversed(mensagens):
            if mensagem.get("papel") != "user":
                break
            texto = mensagem.get("texto", "")
            if texto and texto != PEDIDO_RETOMAR_TURNO:
                pedidos.append(texto)
        return "\n".join(reversed(pedidos))


def proposta_da_retomada(cid: str) -> str:
    """Recupera a proposta imediatamente anterior à aprovação original."""
    with _lock:
        c = _achar(cid) or {}
        anterior = c.get("turno_para_retomada") or c.get("turno_pendente")
        if not _pendencia_e_tarefa(anterior):
            return ""
        mensagens = c.get("mensagens", [])
        origem = anterior.get("indice_pedido")
        if type(origem) is int and 0 < origem < len(mensagens):
            proposta = mensagens[origem - 1]
            if proposta.get("papel") in {"emily", "assistant"}:
                return str(proposta.get("texto") or "")
        return ""


def atividade_da_retomada(cid: str) -> list:
    """Comprovantes do chat parado, antes de recriar o fluxo de ferramentas."""
    with _lock:
        c = _achar(cid) or {}
        anterior = c.get("turno_para_retomada") or {}
        return [
            {"ferramenta": e["nome"], "situacao_anterior": e["situacao"]}
            for e in anterior.get("trilha", [])
            if e.get("tipo") == "ferramenta" and e.get("nome") and e.get("situacao")
        ]


def contexto_retomada(cid: str) -> str:
    """Resumo factual dos passos antes do crash, sem fingir que deram certo."""
    with _lock:
        c = _achar(cid)
        ponto = (c or {}).get("turno_para_retomada")
        if not isinstance(ponto, dict):
            return ""
        linhas = [f"Pedido interrompido: {ponto.get('pedido', '')[:500]}"]
        for etapa in ponto.get("etapas", [])[-12:]:
            linhas.append(
                f"- {etapa.get('nome', 'Ferramenta')}: "
                f"{etapa.get('situacao', 'resultado não confirmado')} "
                f"{etapa.get('resultado', '')[:500]}")
        if ponto.get("conferir_acao"):
            linhas.append("A última ação pode ter acontecido; confirme o estado antes de repetir.")
        return "\n".join(linhas)


def atualizar_turno_pendente(cid: str, *, passo: str = "", situacao: str = "",
                             conferir_acao: Optional[bool] = None,
                             etapa: Optional[dict] = None,
                             tarefa: bool = False) -> None:
    if not cid:
        return
    with _lock, _bloqueio_entre_processos():
        c = _achar(cid)
        pendente = (c or {}).get("turno_pendente")
        if not isinstance(pendente, dict):
            return
        if tarefa or etapa:
            pendente["tarefa"] = True
        if passo:
            pendente["passo"] = passo[:160]
        if situacao:
            pendente["situacao"] = situacao[:120]
        if conferir_acao is not None:
            pendente["conferir_acao"] = bool(conferir_acao)
        if etapa:
            etapas = pendente.setdefault("etapas", [])
            nome = str(etapa.get("nome") or "Ferramenta")[:100]
            if etapa.get("iniciar"):
                etapas.append({"nome": nome, "situacao": "resultado não confirmado"})
                del etapas[:-12]
            else:
                alvo = next((e for e in reversed(etapas)
                             if e.get("nome") == nome
                             and e.get("situacao") == "resultado não confirmado"), None)
                if alvo is None:
                    alvo = {"nome": nome}
                    etapas.append(alvo)
                    del etapas[:-12]
                alvo["situacao"] = str(etapa.get("situacao") or "resultado recebido")[:100]
                alvo["resultado"] = str(etapa.get("resultado") or "")[:500]
        pendente["quando"] = time.time()
        _salvar()


def marcar_turno_parado(cid: str, trilha: list) -> None:
    """Mantém o pedido e a atividade mesmo sem uma resposta da Emily."""
    with _lock, _bloqueio_entre_processos():
        c = _achar(cid)
        pendente = (c or {}).get("turno_pendente")
        if isinstance(pendente, dict):
            pendente.update(parado=True, trilha=_trilha_com_retomada(c, trilha))
            _salvar()


def dispensar_turno_pendente(cid: str) -> bool:
    with _lock, _bloqueio_entre_processos():
        c = _achar(cid)
        if not c or "turno_pendente" not in c:
            return False
        del c["turno_pendente"]
        _salvar()
        return True


def listar() -> List[dict]:
    """Metadados das conversas, da mexida mais recente pra mais antiga."""
    with _lock:
        saida = [
            {"id": c["id"], "titulo": c.get("titulo") or "Conversa",
             "criada": c.get("criada", 0), "mexida": c.get("mexida", 0),
             "ramo": int(c.get("ramo", 0)),
             "pendente": _pendencia_e_tarefa(c.get("turno_pendente")),
             "fixada": bool(c.get("fixada")),
             "arquivada": bool(c.get("arquivada")),
             "nao_lida": bool(c.get("nao_lida")),
             "ordem_fixa": float(c.get("ordem_fixa") or 0),
             "quantas": len(c.get("mensagens", []))}
            for c in _carregar()["conversas"] if c.get("id")
        ]
    saida.sort(key=lambda c: -c["mexida"])
    return saida


def abrir(cid: str) -> List[dict]:
    """As mensagens de uma conversa. Lista vazia se não existir."""
    with _lock:
        c = _achar(cid)
        return list(c.get("mensagens", [])) if c else []


def truncar_para_regenerar(cid: str, indice: int) -> Optional[dict]:
    """Volta a conversa ao pedido que gerou uma resposta salva.

    O índice é da lista persistida, não da posição visual na tela. A operação
    remove a resposta escolhida e tudo abaixo dela antes da nova geração.
    """
    with _lock, _bloqueio_entre_processos():
        c = _achar(cid)
        mensagens = c.get("mensagens", []) if c else []
        if not isinstance(indice, int) or isinstance(indice, bool) or not 0 <= indice < len(mensagens):
            return None
        if mensagens[indice].get("papel") != "emily":
            return None
        usuario = next((i for i in range(indice - 1, -1, -1)
                        if mensagens[i].get("papel") == "user"), None)
        if usuario is None:
            return None
        pedido = str(mensagens[usuario].get("texto") or "").strip()
        if not pedido:
            return None
        # Snapshot pra restaurar_regeneracao_falha desfazer o galho também.
        c["_galhos_antes_regen"] = {
            "ramo": int(c.get("ramo", 0)) + 1,
            "galhos": json.loads(json.dumps(c.get("galhos") or {})),
        }
        # A resposta velha não é apagada: vira uma versão desse pedido.
        _guardar_galho(c, usuario)
        c["turno_pendente"] = {
            "pedido": pedido[:500], "passo": "Regenerando a resposta",
            "situacao": "em andamento", "conferir_acao": False,
            "quando": time.time(), "etapas": [], "tarefa": True,
        }
        c["ramo"] = int(c.get("ramo", 0)) + 1
        c["mexida"] = max(time.time(), float(c.get("mexida", 0)) + 0.001)
        _salvar()
        return {"pedido": pedido, "mensagens": list(mensagens),
                "indice_usuario": usuario, "ramo": c["ramo"]}


# ═════════════════════════════════════════════════════════════════
# VERSÕES (árvore de mensagens)
#
# Ideia do LibreChat (parentMessageId), adaptada sem quebrar a sync:
# c["mensagens"] continua sendo o caminho ATIVO em linha reta, que é o que
# o modelo, a interface e o celular leem. As outras respostas de um pedido
# ficam em c["galhos"]["<índice do pedido>"] = {"versoes": [...], "ativa": k}.
# Cada versão guarda a cauda depois do pedido e os galhos que nasceram
# dentro dela, então a árvore pode ter galho dentro de galho. A versão
# ativa fica vazia ali: o conteúdo dela é o próprio c["mensagens"].
# ═════════════════════════════════════════════════════════════════

MAX_VERSOES = 10


def _mesma(a: dict, b: dict) -> bool:
    return (a.get("papel") == b.get("papel")
            and (a.get("texto") or "") == (b.get("texto") or ""))


def _separar_subgalhos(galhos: dict, u: int) -> dict:
    """Tira de galhos os pontos que ficam depois do pedido u (moram na cauda)."""
    return {k: galhos.pop(k) for k in [k for k in galhos if int(k) > u]}


def _guardar_galho(c: dict, u: int) -> None:
    """Guarda a cauda depois do pedido u como versão e abre uma nova, vazia e ativa."""
    mensagens = c["mensagens"]
    galhos = c.setdefault("galhos", {})
    cauda = {"mensagens": list(mensagens[u + 1:]),
             "galhos": _separar_subgalhos(galhos, u)}
    ponto = galhos.get(str(u))
    if not isinstance(ponto, dict) or not ponto.get("versoes"):
        ponto = {"versoes": [cauda], "ativa": 0}
        galhos[str(u)] = ponto
    else:
        ponto["versoes"][int(ponto.get("ativa", 0))] = cauda
    ponto["versoes"].append({"mensagens": [], "galhos": {}})
    del ponto["versoes"][:-MAX_VERSOES]
    ponto["ativa"] = len(ponto["versoes"]) - 1
    del mensagens[u + 1:]


def versoes(cid: str) -> Dict[str, dict]:
    """{"<índice do pedido>": {"total": n, "atual": k}} com k começando em 1."""
    with _lock:
        c = _achar(cid)
        if c is None:
            return {}
        total_msgs = len(c.get("mensagens", []))
        saida = {}
        for k, ponto in (c.get("galhos") or {}).items():
            try:
                u = int(k)
            except (TypeError, ValueError):
                continue
            lista = ponto.get("versoes") if isinstance(ponto, dict) else None
            if lista and len(lista) > 1 and u < total_msgs:
                saida[str(u)] = {"total": len(lista),
                                 "atual": int(ponto.get("ativa", 0)) + 1}
        return saida


def trocar_versao(cid: str, indice_usuario: int, versao: int) -> Optional[List[dict]]:
    """Ativa a versão `versao` (1 = mais antiga) da resposta ao pedido indicado.

    Devolve as mensagens do novo caminho ativo, ou None se não der.
    """
    if (not isinstance(indice_usuario, int) or isinstance(indice_usuario, bool)
            or not isinstance(versao, int) or isinstance(versao, bool)):
        return None
    with _lock, _bloqueio_entre_processos():
        c = _achar(cid)
        if c is None:
            return None
        galhos = c.get("galhos") or {}
        ponto = galhos.get(str(indice_usuario))
        mensagens = c.get("mensagens", [])
        u, k = indice_usuario, versao - 1
        if (not isinstance(ponto, dict) or not 0 <= k < len(ponto.get("versoes", []))
                or u >= len(mensagens) or mensagens[u].get("papel") != "user"):
            return None
        ativa = int(ponto.get("ativa", 0))
        if k == ativa:
            return list(mensagens)
        ponto["versoes"][ativa] = {"mensagens": list(mensagens[u + 1:]),
                                   "galhos": _separar_subgalhos(galhos, u)}
        escolhida = ponto["versoes"][k]
        del mensagens[u + 1:]
        mensagens.extend(escolhida.get("mensagens") or [])
        galhos.update(escolhida.get("galhos") or {})
        ponto["versoes"][k] = {"mensagens": [], "galhos": {}}
        ponto["ativa"] = k
        # Trocar de galho é como regenerar pra sync: ramo maior vence no celular.
        c["ramo"] = int(c.get("ramo", 0)) + 1
        c["mexida"] = max(time.time(), float(c.get("mexida", 0)) + 0.001)
        c.pop("_galhos_antes_regen", None)
        _salvar()
        return list(mensagens)


def _galhos_para_externa(atual: dict, novas: List[dict], ramo_novo: int) -> dict:
    """Galhos que sobrevivem a uma conversa vinda do celular.

    O app só conhece o caminho ativo. Se ele regenerou (ramo maior) e a
    resposta mudou depois de um pedido, a resposta que o PC tinha vira
    uma versão em vez de sumir. Pontos cujo pedido não bate mais caem.
    """
    temp = {"mensagens": list(atual.get("mensagens", [])),
            "galhos": json.loads(json.dumps(atual.get("galhos") or {}))}
    velhas = temp["mensagens"]
    i = 0
    while i < min(len(velhas), len(novas)) and _mesma(velhas[i], novas[i]):
        i += 1
    if (ramo_novo > int(atual.get("ramo", 0)) and 0 < i < len(velhas)
            and velhas[i - 1].get("papel") == "user"
            and velhas[i].get("papel") == "emily"):
        _guardar_galho(temp, i - 1)
    limite = min(i, len(novas))
    return {k: v for k, v in temp["galhos"].items()
            if k.isdigit() and int(k) < limite}


def restaurar_regeneracao_falha(cid: str, indice_usuario: int,
                               ramo: int, originais: List[dict]) -> bool:
    """Desfaz um corte se o turno terminou sem resposta, preservando a sync."""
    with _lock, _bloqueio_entre_processos():
        c = _achar(cid)
        if c is None or int(c.get("ramo", 0)) != ramo:
            return False
        atual = c.get("mensagens", [])
        if atual != originais[:indice_usuario + 1]:
            return False  # alguém já respondeu/editou; não sobrescrever
        c["mensagens"] = list(originais)
        antes = c.pop("_galhos_antes_regen", None)
        if isinstance(antes, dict) and antes.get("ramo") == ramo:
            if antes.get("galhos"):
                c["galhos"] = antes["galhos"]
            else:
                c.pop("galhos", None)
        c.pop("turno_pendente", None)
        c.pop("turno_para_retomada", None)
        c["ramo"] = ramo + 1
        c["mexida"] = max(time.time(), float(c.get("mexida", 0)) + 0.001)
        _salvar()
        return True


def renomear(cid: str, titulo: str) -> bool:
    novo = re.sub(r"\s+", " ", (titulo or "").strip())[:120]
    if not novo:
        return False
    with _lock, _bloqueio_entre_processos():
        c = _achar(cid)
        if c is None:
            return False
        c["titulo"] = novo
        c["mexida"] = max(time.time(), float(c.get("mexida", 0)) + 0.001)
        _salvar()
        return True


def renomear_se_titulo(cid: str, esperado: str, titulo: str) -> bool:
    """Atualiza um título automático sem sobrescrever renomeações concorrentes."""
    novo = re.sub(r"\s+", " ", (titulo or "").strip())[:120]
    if not novo:
        return False
    with _lock, _bloqueio_entre_processos():
        c = _achar(cid)
        if c is None or c.get("titulo") != esperado:
            return False
        c["titulo"] = novo
        c["mexida"] = max(time.time(), float(c.get("mexida", 0)) + 0.001)
        _salvar()
        return True


def _marcar(cid: str, campo: str, valor: bool) -> bool:
    """Liga/desliga uma marca de organização sem mexer em 'mexida'.

    Não muda a ordem da lista nem vence uma edição do celular na sync.
    """
    with _lock, _bloqueio_entre_processos():
        c = _achar(cid)
        if c is None:
            return False
        if valor:
            c[campo] = time.time()
        else:
            c.pop(campo, None)
        _salvar()
        return True


def marcar_nao_lida(cid: str, nao_lida: bool = True) -> bool:
    """Marca de leitura da lista lateral: só a interface do PC usa."""
    return _marcar(cid, "nao_lida", nao_lida)


def ordenar_fixadas(ids: List[str]) -> bool:
    """Ordem manual das fixadas (arrastar na lista). Não mexe em 'mexida'."""
    ordem = [str(i) for i in (ids or []) if isinstance(i, str)][:200]
    if not ordem:
        return False
    with _lock, _bloqueio_entre_processos():
        mudou = False
        for posicao, cid in enumerate(ordem, start=1):
            c = _achar(cid)
            if c is not None and c.get("fixada") and c.get("ordem_fixa") != posicao:
                c["ordem_fixa"] = posicao
                mudou = True
        if mudou:
            _salvar()
        return True


def ramificar(cid: str, ate_indice: Optional[int] = None) -> Optional[str]:
    """Cópia da conversa (até a mensagem ate_indice, inclusive) num chat novo.

    Copia só o caminho ativo das mensagens; versões, tarefa pendente e marcas
    de organização ficam na original."""
    with _lock, _bloqueio_entre_processos():
        dados = _carregar()
        origem = _achar(cid)
        if origem is None:
            return None
        mensagens = list(origem.get("mensagens", []))
        if isinstance(ate_indice, int) and not isinstance(ate_indice, bool) and ate_indice >= 0:
            mensagens = mensagens[:ate_indice + 1]
        if not mensagens:
            return None
        copia = []
        for m in mensagens:
            item = {k: v for k, v in m.items()
                    if k in {"papel", "texto", "quando", "fontes", "anexos", "trilha", "cartao"}}
            if item.get("texto"):
                copia.append(json.loads(json.dumps(item, ensure_ascii=False)))
        if not copia:
            return None
        novo = uuid.uuid4().hex[:12]
        agora = time.time()
        base = re.sub(r"\s+", " ", str(origem.get("titulo") or "Conversa").strip())
        dados["conversas"].append({
            "id": novo,
            "titulo": (f"Ramo · {base}")[:120],
            "criada": agora,
            "mexida": agora,
            "ramo": 0,
            "ramificada_de": cid,
            "mensagens": copia,
        })
        _salvar()
        return novo


def fixar(cid: str, fixada: bool = True) -> bool:
    """Fixada fica no topo da lista. Fixar tira do arquivo."""
    if fixada:
        _marcar(cid, "arquivada", False)
    else:
        _marcar(cid, "ordem_fixa", False)
    return _marcar(cid, "fixada", fixada)


def arquivar(cid: str, arquivada: bool = True) -> bool:
    """Arquivada sai da lista principal, mas continua guardada e buscável."""
    if arquivada:
        _marcar(cid, "fixada", False)
        _marcar(cid, "ordem_fixa", False)
    return _marcar(cid, "arquivada", arquivada)


def _normalizar(texto: str) -> str:
    """Minúsculo e sem acento: 'configuração' acha 'configuracao'."""
    decomposto = unicodedata.normalize("NFKD", texto or "")
    return "".join(ch for ch in decomposto if not unicodedata.combining(ch)).lower()


def buscar(texto: str, limite: int = 40) -> List[dict]:
    """Busca no título e no conteúdo das mensagens, inclusive nas arquivadas.

    Todas as palavras precisam aparecer na conversa (em qualquer mensagem).
    Devolve [{id, titulo, trecho, onde}] da mais recente pra mais antiga.
    """
    termos = [t for t in _normalizar(texto).split() if t]
    if not termos:
        return []
    saida = []
    with _lock:
        conversas_ = sorted(_carregar()["conversas"],
                            key=lambda c: -float(c.get("mexida", 0) or 0))
        for c in conversas_:
            if not c.get("id") or not c.get("mensagens"):
                continue
            titulo = str(c.get("titulo") or "")
            mensagens = [str(m.get("texto") or "") for m in c.get("mensagens", [])]
            tudo = _normalizar(titulo + "\n" + "\n".join(mensagens))
            if not all(t in tudo for t in termos):
                continue
            onde, trecho = "titulo", ""
            if not all(t in _normalizar(titulo) for t in termos):
                onde = "mensagem"
                for original in reversed(mensagens):
                    norm = _normalizar(original)
                    pos = norm.find(termos[0])
                    if pos >= 0:
                        # Sem acento removido de letra decomposta, as posições
                        # batem com o original e o trecho sai com acento.
                        base = original if len(norm) == len(original) else norm
                        ini = max(0, pos - 40)
                        trecho = re.sub(r"\s+", " ", base[ini:pos + 80]).strip()
                        if ini:
                            trecho = "…" + trecho
                        break
            saida.append({"id": c["id"], "titulo": titulo or "Conversa",
                          "trecho": trecho[:140], "onde": onde,
                          "arquivada": bool(c.get("arquivada"))})
            if len(saida) >= limite:
                break
    return saida


def apagar(cid: str) -> bool:
    with _lock, _bloqueio_entre_processos():
        dados = _carregar()
        antes = len(dados["conversas"])
        excluida = next((c for c in dados["conversas"] if c.get("id") == cid), None)
        dados["conversas"] = [c for c in dados["conversas"]
                              if c.get("id") != cid]
        if len(dados["conversas"]) == antes:
            return False
        # TOMBSTONE de sincronizacao: quem apagou, quando. O celular (e
        # qualquer interface) usa isso pra apagar a mesma conversa do lado dele.
        apagadas = dados.setdefault("apagadas", {})
        apagadas[cid] = max(time.time(), float((excluida or {}).get("mexida", 0)) + 0.001)
        # Tombstone velho nao serve pra nada: 30 dias e fora.
        limite = time.time() - 30 * 24 * 3600
        for velho in [k for k, v in apagadas.items() if v < limite]:
            del apagadas[velho]
        _salvar()
        return True


def vazia(cid: str) -> bool:
    """
    True se a conversa não tem mensagem nenhuma.

    Serve pra a interface não deixar rastro: clicar 'Novo' e não escrever nada
    não deve criar uma linha vazia na lista.
    """
    c = _achar(cid)
    return c is None or not c.get("mensagens")


def para_o_modelo(cid: str) -> List[dict]:
    """
    As mensagens no formato de histórico do modelo.py.

    Existe aqui, e não no modelo.py, porque quem sabe o formato guardado é este
    arquivo. O modelo só recebe uma lista de {role, content} e não precisa saber
    que existe um arquivo de conversas.
    """
    saida = []
    for m in abrir(cid):
        texto = (m.get("texto") or "").strip()
        if not texto:
            continue
        saida.append({
            "role": "assistant" if m.get("papel") == "emily" else "user",
            "content": texto,
        })
    return saida


# ════════════════════════════════════════════════════════════════
# SINCRONIZACAO COM O CELULAR
#
# Tombstones de exclusao + upsert de conversa vinda de fora.
# Quem usa: servidor.py nas rotas /chats/* da ponte com o app.
# ════════════════════════════════════════════════════════════════

def listar_apagadas() -> List[dict]:
    """Tombstones de exclusao: [{id, quando}]. Pra o outro lado saber o que apagar."""
    with _lock:
        dados = _carregar()
        return [{"id": k, "quando": v} for k, v in dados.get("apagadas", {}).items()]


def geracao_atual() -> int:
    """Contador do acervo: sobe a cada gravação, de qualquer processo."""
    with _lock:
        return _id_arquivo()[1]


def esperar_mudanca(geracao: int, timeout: float = 25.0,
                    intervalo: float = 0.25) -> tuple[int, bool]:
    """Long-poll da sincronização: volta assim que o acervo mudar.

    [geracao] é a última que o outro lado viu. Negativa = ainda não viu nada,
    volta na hora. Devolve (geração atual, mudou). Lê o contador do banco,
    então enxerga gravações de outros processos (gateway, desktop).
    """
    fim = time.monotonic() + max(0.0, float(timeout))
    while True:
        atual = geracao_atual()
        if atual < 0:
            # Banco ilegível: segura um pouco para o cliente não girar em falso.
            time.sleep(max(0.0, min(2.0, fim - time.monotonic())))
            return atual, True
        if geracao < 0 or atual != geracao:
            return atual, True
        restante = fim - time.monotonic()
        if restante <= 0:
            return atual, False
        time.sleep(min(intervalo, restante))


# Ouvintes de mudança vinda de fora (celular, outro PC). A interface usa isso
# para redesenhar a lista na hora, em vez de esperar o próximo clique.
_ouvintes_externos: list = []
_avisos_pendentes: set = set()
_aviso_lock = threading.Lock()
_aviso_evento = threading.Event()
_aviso_thread: Optional[threading.Thread] = None


def ao_mudar_externo(fn) -> None:
    """Registra fn(cids: set) chamada quando outro dispositivo mexer nas conversas."""
    if fn not in _ouvintes_externos:
        _ouvintes_externos.append(fn)


def avisar_mudanca_externa(cid: str = "") -> None:
    """Agenda o aviso aos ouvintes, juntando rajadas numa chamada só."""
    global _aviso_thread
    if not _ouvintes_externos:
        return
    with _aviso_lock:
        _avisos_pendentes.add(str(cid or ""))
        _aviso_evento.set()
        if _aviso_thread is None or not _aviso_thread.is_alive():
            _aviso_thread = threading.Thread(target=_laco_avisos, daemon=True,
                                             name="conversas-avisos")
            _aviso_thread.start()


def _laco_avisos() -> None:
    while True:
        _aviso_evento.wait()
        time.sleep(0.15)   # junta push + delete + título que chegam juntos
        with _aviso_lock:
            _aviso_evento.clear()
            cids = set(_avisos_pendentes)
            _avisos_pendentes.clear()
        for fn in list(_ouvintes_externos):
            try:
                fn(cids)
            except Exception as e:  # noqa: BLE001 - ouvinte de UI não derruba a sync
                _log(f"ouvinte de mudança falhou: {e}")


def gravar_externa(cid: str, titulo: str, criada: float, mexida: float,
                   mensagens: List[dict], ramo: int = 0) -> bool:
    """Upsert vindo de fora; avisa a interface quando gravou de verdade."""
    ok = _gravar_externa(cid, titulo, criada, mexida, mensagens, ramo)
    if ok:
        avisar_mudanca_externa(cid)
    return ok


def _normalizar_externas(mensagens: List[dict], atual: Optional[dict]) -> List[dict]:
    """Converte mensagens do celular pro formato interno, mantendo fontes já salvas."""
    fontes_anteriores = {
        (m.get("papel"), m.get("texto"), m.get("quando")): m.get("fontes")
        for m in (atual or {}).get("mensagens", [])
        if m.get("fontes")
    }
    trilhas_locais = {
        (m.get("texto"), m.get("quando")): m["trilha"]
        for m in (atual or {}).get("mensagens", []) if m.get("trilha")
    }
    saida = []
    for m in mensagens or []:
        if not isinstance(m, dict):
            continue
        texto = str(m.get("texto") or "").strip()
        if not texto:
            continue
        mensagem = {
            # celular manda "assistant"; formato interno usa "emily"
            "papel": "emily" if m.get("papel") in ("emily", "assistant") else "user",
            "texto": texto,
            "quando": float(m.get("quando") or 0),
        }
        if mensagem["papel"] == "emily":
            trilha = trilhas_locais.get((texto, mensagem["quando"]))
            if trilha:
                mensagem["trilha"] = trilha
            fontes = _fontes_validas(
                m.get("fontes") or fontes_anteriores.get(
                    (mensagem["papel"], texto, mensagem["quando"])))
            if fontes:
                mensagem["fontes"] = fontes
        saida.append(mensagem)
    return saida


def _turnos(mensagens: List[dict]) -> List[List[dict]]:
    """Agrupa a cauda em turnos: cada pedido do usuário com as respostas dele."""
    turnos: List[List[dict]] = []
    for m in mensagens:
        if m.get("papel") == "user" or not turnos:
            turnos.append([m])
        else:
            turnos[-1].append(m)
    return turnos


def _mesclar_divergentes(locais: List[dict], externas: List[dict]) -> Optional[List[dict]]:
    """Junta duas cópias que ganharam pedidos novos cada uma do seu lado.

    Acontece quando um aparelho fica sem falar com o outro (queda de energia,
    internet, PC desligado) e a conversa continua dos dois lados. Só mescla
    quando as duas caudas começam com pedido do usuário; cauda começando por
    resposta da Emily é regeneração e segue a regra de versões. Devolve None
    quando não há divergência (um lado só estendeu o outro).
    """
    i = 0
    while i < min(len(locais), len(externas)) and _mesma(locais[i], externas[i]):
        i += 1
    cauda_local, cauda_externa = locais[i:], externas[i:]
    if not cauda_local or not cauda_externa:
        return None
    if cauda_local[0].get("papel") != "user" or cauda_externa[0].get("papel") != "user":
        return None
    vistos = set()
    turnos = []
    for turno in _turnos(cauda_local) + _turnos(cauda_externa):
        chave = tuple((m.get("papel"), m.get("texto")) for m in turno)
        if chave in vistos:
            continue
        vistos.add(chave)
        turnos.append(turno)
    turnos.sort(key=lambda t: float(t[0].get("quando") or 0))
    return list(locais[:i]) + [m for t in turnos for m in t]


def _gravar_externa(cid: str, titulo: str, criada: float, mexida: float,
                    mensagens: List[dict], ramo: int = 0) -> bool:
    """
    Upsert de uma conversa vinda de fora (sincronizacao com o celular).

    Recebe a conversa JA no formato interno ({papel, texto, quando}), com o id
    de quem criou. Grava so se [mexida] nao for mais antiga do que a que ja
    existe aqui (last-write-wins: quem mexeu por ultimo vence a conversa
    inteira). Recriar uma conversa apagada limpa o tombstone dela.
    """
    if not cid:
        return False
    if not isinstance(ramo, int) or isinstance(ramo, bool) or ramo < 0:
        return False
    with _lock, _bloqueio_entre_processos():
        dados = _carregar()
        apagada_em = float(dados.get("apagadas", {}).get(cid, 0) or 0)
        if apagada_em and apagada_em >= float(mexida or 0):
            return False
        atual = _achar(cid)
        ramo_atual = int(atual.get("ramo", 0)) if atual else 0
        # Os dois lados ganharam mensagens próprias (ex.: celular offline):
        # junta as duas caudas em vez de uma conversa apagar a outra.
        mescladas = (_mesclar_divergentes(atual.get("mensagens", []),
                                          _normalizar_externas(mensagens, atual))
                     if atual is not None else None)
        if mescladas is not None:
            c = atual
            limite = next((i for i, (a, b) in enumerate(
                zip(c.get("mensagens", []), mescladas)) if not _mesma(a, b)),
                min(len(c.get("mensagens", [])), len(mescladas)))
            c["mensagens"] = mescladas
            c["galhos"] = {k: v for k, v in (c.get("galhos") or {}).items()
                           if k.isdigit() and int(k) < limite}
            if not c["galhos"]:
                c.pop("galhos", None)
            c["ramo"] = max(ramo, ramo_atual)
            c["mexida"] = max(time.time(), float(mexida or 0),
                              float(c.get("mexida", 0)) + 0.001)
            dados["conversas"].sort(key=lambda x: x.get("mexida", 0), reverse=True)
            _salvar()
            return True
        if atual is not None and (ramo < ramo_atual or
                (ramo == ramo_atual and float(atual.get("mexida", 0)) >= float(mexida or 0))):
            return False   # o PC esta mais novo; quem mandou e que precisa baixar
        nova = {
            "id": cid,
            "titulo": re.sub(r"\s+", " ", (titulo or "").strip())[:120] or "Conversa",
            "criada": float(criada or time.time()),
            "mexida": (max(float(mexida or 0), time.time(),
                           float(atual.get("mexida", 0)) + 0.001)
                       if atual is not None and ramo > ramo_atual
                       else float(mexida or time.time())),
            "ramo": ramo,
            "mensagens": [],
        }
        # Fixar e arquivar são organização local do PC: o celular não manda
        # esses campos, então a sincronização não pode apagá-los.
        for campo in ("fixada", "arquivada", "nao_lida", "ordem_fixa", "ramificada_de"):
            if atual is not None and atual.get(campo):
                nova[campo] = atual[campo]
        nova["mensagens"] = _normalizar_externas(mensagens, atual)
        # Sincronização também preserva o histórico completo.
        # O celular só manda o caminho ativo: as versões do PC não podem sumir.
        # Ramo maior = o celular regenerou: mesmo sem galho prévio, a resposta
        # que o PC tinha precisa virar versão em vez de sumir.
        if atual is not None and (atual.get("galhos") or ramo > ramo_atual):
            galhos = _galhos_para_externa(atual, nova["mensagens"], ramo)
            if galhos:
                nova["galhos"] = galhos
        outros = [c for c in dados["conversas"] if c.get("id") != cid]
        outros.append(nova)
        outros.sort(key=lambda c: c.get("mexida", 0), reverse=True)
        dados["conversas"] = outros
        dados.get("apagadas", {}).pop(cid, None)
        _salvar()
        return True


# ═════════════════════════════════════════════════════════════════
# DIAGNÓSTICO
# ═════════════════════════════════════════════════════════════════

def _diagnosticar() -> int:
    print("=" * 66)
    print("  CONVERSAS")
    print("=" * 66)
    print(f"  arquivo:        {ARQUIVO}")
    print(f"  existe:         {ARQUIVO.exists()}")
    print(f"  teto:           {MAX_CONVERSAS} conversas, "
          f"{MAX_MENSAGENS} mensagens cada")
    print()
    lista = listar()
    print(f"  {len(lista)} conversa(s) guardada(s):")
    for c in lista[:12]:
        quando = time.strftime("%d/%m %H:%M", time.localtime(c["mexida"]))
        print(f"    [{c['id']}] {c['quantas']:3d} msg  {quando}  {c['titulo']}")
    print()
    print("-- título derivado da primeira mensagem --")
    for exemplo in ("analisa a pasta de mods ai e me diz o que tem de bom",
                    "oi", "   ", "@emily monta o pack broxasRPG pra mim",
                    "linha1\nlinha2"):
        print(f"    {exemplo[:40]!r:44s} -> {titulo_de(exemplo)!r}")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_diagnosticar())
