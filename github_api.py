"""
github_api.py — Camada de acesso à API do GitHub da Emily.

Mesmo padrão do pesquisa.py: lê a token do .env, monta as chamadas REST e
devolve textos prontos pra ferramenta mostrar. Nenhuma lógica de "qual
ferramenta" aqui — isso é do ferramentas.py.

Requisitos:
- .env com GITHUB_TOKEN=<personal access token> (escopo repo pra ler/escrever,
  delete_repo pra apagar repositório, etc.)
"""

from __future__ import annotations

import base64
import copy
import math
import os
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import quote

import requests
from dotenv import load_dotenv

load_dotenv()

GITHUB_TOKEN = (os.getenv("GITHUB_TOKEN") or os.getenv("BROXAS_GITHUB_TOKEN") or "").strip()
GITHUB_USUARIO = os.getenv("GITHUB_USUARIO", "").strip()

_BASE = "https://api.github.com"
_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}


class ErroGitHub(Exception):
    """Erro da API do GitHub com mensagem pronta pro usuário."""


def configurado() -> bool:
    return bool(GITHUB_TOKEN)


def _cabecalhos() -> dict:
    return {**_HEADERS, "Authorization": f"Bearer {GITHUB_TOKEN}"}


def _api(method: str, path: str, corpo: Optional[dict] = None) -> dict:
    """Chamada REST com a token. Devolve o JSON da resposta ou {}."""
    if not configurado():
        raise ErroGitHub(
            "GitHub não configurado. Adicione GITHUB_TOKEN no .env "
            "(Personal Access Token) e reinicie a Emily."
        )
    url = _BASE + path
    try:
        resp = requests.request(
            method, url, headers=_cabecalhos(),
            json=corpo, timeout=30,
        )
    except requests.RequestException as e:
        raise ErroGitHub(f"Não consegui falar com o GitHub: {e}") from e

    if resp.status_code in (200, 201):
        try:
            return resp.json() if resp.content else {}
        except ValueError:
            return {}
    if resp.status_code == 204:
        return {}

    try:
        msg = resp.json().get("message", "") or ""
    except ValueError:
        msg = ""
    if resp.status_code == 401:
        raise ErroGitHub("Token do GitHub inválida ou expirada. Confere o GITHUB_TOKEN no .env.")
    if resp.status_code == 403:
        raise ErroGitHub(
            f"GitHub negou acesso (403). "
            f"{msg or 'A token pode não ter o escopo pra essa ação.'}"
        )
    if resp.status_code == 404:
        raise ErroGitHub(f"Não achei isso no GitHub (404): {msg or path}")
    raise ErroGitHub(f"GitHub respondeu {resp.status_code}: {msg or 'erro desconhecido'}")


def _texto_de_item(item: dict) -> str:
    """Nome + descrição de um repo, numa linha legível."""
    nome = item.get("name") or item.get("full_name") or ""
    desc = (item.get("description") or "").strip()
    privado = " (privado)" if item.get("private") else ""
    return f"- {nome}{privado}" + (f": {desc}" if desc else "")


def _amigavel(func):
    """Captura ErroGitHub e devolve o texto — a ferramenta não pode levantar
    exceção (o laço contaria como 'falhou'). Token ausente, 403, 404, tudo vira
    uma resposta de texto clara pro Vitor."""
    from functools import wraps

    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except ErroGitHub as e:
            return str(e)
        except Exception as e:  # noqa: BLE001
            return f"Não consegui (erro inesperado): {type(e).__name__}: {e}"
    return wrapper


# ═════════════════════════════════════════════════════════════════
# REPOSITÓRIOS
# ═════════════════════════════════════════════════════════════════

@_amigavel
def listar_repos() -> str:
    """Lista os repositórios do usuário autenticado."""
    dados = _api("GET", "/user/repos?per_page=100&sort=updated")
    if not dados:
        return "Você não tem nenhum repositório, ou o GitHub não devolveu nada."
    linhas = [_texto_de_item(item) for item in dados if isinstance(item, dict)]
    return "Seus repositórios:\n" + "\n".join(linhas)


@_amigavel
def ver_repo(repo: str) -> str:
    """Detalhes de um repositório específico (dono já incluído no nome)."""
    dados = _api("GET", f"/repos/{repo}")
    linhas = [
        f"Nome: {dados.get('full_name', repo)}",
        f"Descrição: {dados.get('description') or '(sem descrição)'}",
        f"Linguagem: {dados.get('language') or 'não definida'}",
        f"Stars: {dados.get('stargazers_count', 0)}  Forks: {dados.get('forks_count', 0)}",
        f"Criado: {dados.get('created_at', '?')[:10]}  Atualizado: {dados.get('updated_at', '?')[:10]}",
        f"URL: {dados.get('html_url', '')}",
        f"Padrão: {dados.get('default_branch', 'main')}  Privado: {bool(dados.get('private'))}",
    ]
    return "\n".join(linhas)


@_amigavel
def criar_repo(nome: str, descricao: str = "", privado: bool = False) -> str:
    corpo = {"name": nome, "private": bool(privado)}
    if descricao.strip():
        corpo["description"] = descricao.strip()
    dados = _api("POST", "/user/repos", corpo)
    url = dados.get("html_url", f"https://github.com/{nome}")
    visib = "privado" if dados.get("private") else "público"
    return f"Repositório '{nome}' criado ({visib}). {url}"


@_amigavel
def apagar_repo(repo: str) -> str:
    _api("DELETE", f"/repos/{repo}")
    return f"Repositório '{repo}' apagado do GitHub."


# ═════════════════════════════════════════════════════════════════
# ARQUIVOS E CONTEÚDO
# ═════════════════════════════════════════════════════════════════

@_amigavel
def listar_arquivos(repo: str, caminho: str = "", ref: str = "") -> str:
    path = f"/repos/{repo}/contents"
    if caminho.strip():
        path += "/" + caminho.strip().strip("/")
    if ref.strip():
        path += "?ref=" + ref.strip()
    dados = _api("GET", path)
    if not dados:
        return f"'{caminho or '/'}' está vazio ou não existe no repo '{repo}'."
    linhas = []
    for item in (dados if isinstance(dados, list) else [dados]):
        if not isinstance(item, dict):
            continue
        tipo = "📁" if item.get("type") == "dir" else "📄"
        linhas.append(f"{tipo} {item.get('name', '')}")
    return (f"Conteúdo de '{caminho or '/'}' em '{repo}':\n" + "\n".join(linhas)) if linhas else \
        f"'{caminho or '/'}' não tem nada pra listar."


@_amigavel
def ler_arquivo(repo: str, caminho: str, ref: str = "") -> str:
    path = f"/repos/{repo}/contents/{caminho.strip().strip('/')}"
    if ref.strip():
        path += "?ref=" + ref.strip()
    dados = _api("GET", path)
    if not isinstance(dados, dict):
        return f"Não consegui ler '{caminho}'."
    if dados.get("type") == "file" and dados.get("content"):
        try:
            conteudo = base64.b64decode(dados["content"]).decode("utf-8", errors="replace")
        except Exception:
            conteudo = "(arquivo binário — não dá pra mostrar como texto)"
    else:
        conteudo = "(não é um arquivo de texto simples)"
    tamanho = dados.get("size", 0)
    return f"'{caminho}' em '{repo}' ({tamanho} bytes):\n\n{conteudo}"


@_amigavel
def escrever_arquivo(repo: str, caminho: str, conteudo: str,
                     mensagem: str = "", branch: str = "main") -> str:
    """Cria ou atualiza um arquivo. Lê o sha atual pra poder substituir."""
    path = f"/repos/{repo}/contents/{caminho.strip().strip('/')}"
    corpo: dict = {
        "message": mensagem.strip() or f"Atualiza {caminho}",
        "content": base64.b64encode(conteudo.encode("utf-8")).decode("utf-8"),
        "branch": branch.strip() or "main",
    }
    try:
        atual = _api("GET", path)
        if isinstance(atual, dict) and atual.get("sha"):
            corpo["sha"] = atual["sha"]
    except ErroGitHub:
        pass  # arquivo ainda não existe — cria sem sha
    dados = _api("PUT", path, corpo)
    commit = ""
    if isinstance(dados, dict) and dados.get("commit", {}).get("sha"):
        commit = dados["commit"]["sha"][:7]
    return f"Arquivo '{caminho}' salvo em '{repo}' (commit {commit})."


@_amigavel
def apagar_arquivo(repo: str, caminho: str, mensagem: str = "",
                   branch: str = "main") -> str:
    path = f"/repos/{repo}/contents/{caminho.strip().strip('/')}"
    atual = _api("GET", path)
    if not isinstance(atual, dict) or not atual.get("sha"):
        return f"Não achei o arquivo '{caminho}' em '{repo}'."
    corpo = {
        "message": mensagem.strip() or f"Apaga {caminho}",
        "sha": atual["sha"],
        "branch": branch.strip() or "main",
    }
    _api("DELETE", path, corpo)
    return f"Arquivo '{caminho}' apagado de '{repo}'."


@_amigavel
def ver_readme(repo: str) -> str:
    try:
        dados = _api("GET", f"/repos/{repo}/readme")
    except ErroGitHub as e:
        return f"{e}"
    if isinstance(dados, dict) and dados.get("content"):
        try:
            return base64.b64decode(dados["content"]).decode("utf-8", errors="replace")
        except Exception:
            return "(README não é texto simples)"
    return "(sem README)"


# ═════════════════════════════════════════════════════════════════
# COMMITS
# ═════════════════════════════════════════════════════════════════

@_amigavel
def listar_commits(repo: str, branch: str = "") -> str:
    path = f"/repos/{repo}/commits?per_page=30"
    if branch.strip():
        path += "&sha=" + branch.strip()
    dados = _api("GET", path)
    if not isinstance(dados, list):
        return f"Não achei commits em '{repo}'."
    linhas = []
    for c in dados:
        if not isinstance(c, dict):
            continue
        sha = (c.get("sha") or "")[:7]
        msg = (c.get("commit", {}).get("message") or "").split("\n")[0]
        autor = (c.get("commit", {}).get("author", {}).get("name")) or "?"
        data = (c.get("commit", {}).get("author", {}).get("date") or "")[:10]
        linhas.append(f"{sha} {data} {autor}: {msg}")
    return f"Commits de '{repo}':\n" + "\n".join(linhas) if linhas else "Nenhum commit."


# ═════════════════════════════════════════════════════════════════
# BRANCHES
# ═════════════════════════════════════════════════════════════════

@_amigavel
def listar_branches(repo: str) -> str:
    dados = _api("GET", f"/repos/{repo}/branches?per_page=100")
    if not isinstance(dados, list):
        return f"Não achei branches em '{repo}'."
    nomes = [b.get("name") for b in dados if isinstance(b, dict) and b.get("name")]
    return f"Branches de '{repo}':\n" + "\n".join(f"- {n}" for n in nomes) if nomes else "Sem branches."


@_amigavel
def criar_branch(repo: str, nome: str, de: str = "main") -> str:
    # Primeiro pega o sha do commit de onde a branch vai nascer.
    try:
        refs = _api("GET", f"/repos/{repo}/git/ref/heads/{de}")
    except ErroGitHub:
        refs = _api("GET", f"/repos/{repo}/git/ref/heads/main")
    sha = refs.get("object", {}).get("sha") if isinstance(refs, dict) else None
    if not sha:
        return f"Não achei a branch de origem '{de}' em '{repo}'."
    _api("POST", f"/repos/{repo}/git/refs",
         {"ref": f"refs/heads/{nome}", "sha": sha})
    return f"Branch '{nome}' criada em '{repo}' (a partir de '{de}')."


# ═════════════════════════════════════════════════════════════════
# PULL REQUESTS
# ═════════════════════════════════════════════════════════════════

@_amigavel
def listar_prs(repo: str, estado: str = "open") -> str:
    dados = _api("GET", f"/repos/{repo}/pulls?state={estado}&per_page=30")
    if not isinstance(dados, list):
        return f"Não achei PRs em '{repo}'."
    linhas = []
    for p in dados:
        if not isinstance(p, dict):
            continue
        n = p.get("number")
        titulo = p.get("title") or "?"
        estado_txt = p.get("state", "?")
        linhas.append(f"#{n} [{estado_txt}] {titulo}")
    return f"PRs ({estado}) de '{repo}':\n" + "\n".join(linhas) if linhas else \
        f"Nenhuma PR {estado} em '{repo}'."


@_amigavel
def ver_pr(repo: str, numero: int) -> str:
    dados = _api("GET", f"/repos/{repo}/pulls/{numero}")
    if not isinstance(dados, dict):
        return f"Não achei a PR #{numero} em '{repo}'."
    linhas = [
        f"PR #{dados.get('number')}: {dados.get('title', '')}",
        f"Estado: {dados.get('state', '?')}",
        f"De {dados.get('head', {}).get('ref', '?')} → {dados.get('base', {}).get('ref', '?')}",
        f"Autor: {dados.get('user', {}).get('login', '?')}",
        f"Criada: {dados.get('created_at', '?')[:10]}",
    ]
    if dados.get("body"):
        linhas.append(f"\nDescrição:\n{dados['body']}")
    return "\n".join(linhas)


@_amigavel
def criar_pr(repo: str, titulo: str, head: str, base: str,
             corpo: str = "") -> str:
    payload = {"title": titulo, "head": head, "base": base}
    if corpo.strip():
        payload["body"] = corpo.strip()
    dados = _api("POST", f"/repos/{repo}/pulls", payload)
    url = dados.get("html_url", "") if isinstance(dados, dict) else ""
    return f"PR #{dados.get('number')} aberta em '{repo}': {titulo} {url}"


@_amigavel
def mesclar_pr(repo: str, numero: int) -> str:
    try:
        _api("PUT", f"/repos/{repo}/pulls/{numero}/merge")
    except ErroGitHub as e:
        return f"{e}"
    return f"PR #{numero} mesclada em '{repo}'."


@_amigavel
def fechar_pr(repo: str, numero: int) -> str:
    dados = _api("PATCH", f"/repos/{repo}/pulls/{numero}", {"state": "closed"})
    return f"PR #{numero} fechada em '{repo}'." if isinstance(dados, dict) else "Não consegui fechar a PR."


# ═════════════════════════════════════════════════════════════════
# ISSUES
# ═════════════════════════════════════════════════════════════════

@_amigavel
def listar_issues(repo: str, estado: str = "open") -> str:
    dados = _api("GET", f"/repos/{repo}/issues?state={estado}&per_page=30")
    if not isinstance(dados, list):
        return f"Não achei issues em '{repo}'."
    linhas = []
    for i in dados:
        if not isinstance(i, dict):
            continue
        if i.get("pull_request"):
            continue  # issues no GitHub incluem PRs; pula
        n = i.get("number")
        titulo = i.get("title") or "?"
        linhas.append(f"#{n} {titulo}")
    return f"Issues ({estado}) de '{repo}':\n" + "\n".join(linhas) if linhas else \
        f"Nenhuma issue {estado} em '{repo}'."


@_amigavel
def criar_issue(repo: str, titulo: str, corpo: str = "") -> str:
    payload = {"title": titulo}
    if corpo.strip():
        payload["body"] = corpo.strip()
    dados = _api("POST", f"/repos/{repo}/issues", payload)
    url = dados.get("html_url", "") if isinstance(dados, dict) else ""
    return f"Issue #{dados.get('number')} aberta em '{repo}': {titulo} {url}"


@_amigavel
def fechar_issue(repo: str, numero: int) -> str:
    dados = _api("PATCH", f"/repos/{repo}/issues/{numero}", {"state": "closed"})
    return f"Issue #{numero} fechada em '{repo}'." if isinstance(dados, dict) else "Não consegui fechar a issue."


@_amigavel
def comentar_issue(repo: str, numero: int, comentario: str) -> str:
    dados = _api("POST", f"/repos/{repo}/issues/{numero}/comments",
                 {"body": comentario})
    return f"Comentário adicionado na issue #{numero} de '{repo}'." if isinstance(dados, dict) else "Não consegui comentar."


# ═════════════════════════════════════════════════════════════════
# USUÁRIO
# ═════════════════════════════════════════════════════════════════

@_amigavel
def ver_usuario() -> str:
    dados = _api("GET", "/user")
    if not isinstance(dados, dict):
        return "Não consegui ver seu usuário do GitHub."
    linhas = [
        f"Login: {dados.get('login', '?')}",
        f"Nome: {dados.get('name') or '(sem nome)'}",
        f"Repos públicos: {dados.get('public_repos', 0)}  Seguidores: {dados.get('followers', 0)}",
        f"Perfil: {dados.get('html_url', '')}",
    ]
    return "\n".join(linhas)


@_amigavel
def listar_repos_usuario(usuario: str) -> str:
    """Repos de QUALQUER usuário do GitHub, não só o autenticado."""
    dados = _api("GET", f"/users/{usuario}/repos?per_page=100&sort=updated")
    if not isinstance(dados, list):
        return f"Não achei repositórios do usuário '{usuario}'."
    linhas = [_texto_de_item(item) for item in dados if isinstance(item, dict)]
    return f"Repositórios de '{usuario}':\n" + "\n".join(linhas) if linhas else \
        f"'{usuario}' não tem repositórios públicos."


# ═════════════════════════════════════════════════════════════════
# PESQUISA DE PROJETOS DE REFERÊNCIA
# Acha repositórios por tema, dá uma nota de confiança a cada um e lê os
# .md principais. Só LÊ: nunca clona nem executa código de terceiros.
# ═════════════════════════════════════════════════════════════════

_SCORECARD = "https://api.securityscorecards.dev/projects/github.com/"
# .md que costumam explicar como o projeto é organizado, além do README.
_DOCS_UTEIS = ("architecture.md", "design.md", "contributing.md",
               "overview.md", "docs/architecture.md", "docs/design.md",
               "docs/overview.md", "docs/readme.md", "docs/index.md")
_LIMITE_README = 4000
_LIMITE_DOC = 1500

# Cache curto das leituras da pesquisa: repetir/ajustar uma busca em poucos
# minutos não gasta de novo o limite de ~30 buscas por minuto do GitHub.
_CACHE_TTL = 600  # segundos
_CACHE_MAX = 500
_CACHE: dict = {}
_CACHE_STATS = {"hits": 0}


def _get_cache(path: str):
    """GET com cache em memória (só respostas de sucesso)."""
    agora = time.monotonic()
    item = _CACHE.get(path)
    if item and agora - item[0] < _CACHE_TTL:
        _CACHE_STATS["hits"] += 1
        return copy.deepcopy(item[1])
    dados = _api("GET", path)
    if len(_CACHE) >= _CACHE_MAX:
        for chave, _ in sorted(_CACHE.items(), key=lambda kv: kv[1][0])[:_CACHE_MAX // 5]:
            _CACHE.pop(chave, None)
    _CACHE[path] = (agora, copy.deepcopy(dados))
    return dados


def limpar_cache() -> None:
    _CACHE.clear()
    _CACHE_STATS["hits"] = 0


def _montar_query(consulta: str, linguagem: str = "", estrelas_min: int = 0,
                  atualizado_meses: int = 0, topico: str = "",
                  agora: Optional[datetime] = None) -> str:
    """Monta a string q= da busca de repositórios do GitHub."""
    partes = [consulta.strip()] if consulta and consulta.strip() else []
    if topico.strip():
        partes.append(f"topic:{topico.strip().lower().replace(' ', '-')}")
    if linguagem.strip():
        ling = linguagem.strip()
        partes.append(f'language:"{ling}"' if " " in ling else f"language:{ling}")
    if estrelas_min and estrelas_min > 0:
        partes.append(f"stars:>={int(estrelas_min)}")
    if atualizado_meses and atualizado_meses > 0:
        agora = agora or datetime.now(timezone.utc)
        desde = (agora - timedelta(days=30 * int(atualizado_meses))).date().isoformat()
        partes.append(f"pushed:>={desde}")
    partes.append("archived:false")
    return " ".join(partes)


def buscar_repos(consulta: str, linguagem: str = "", estrelas_min: int = 0,
                 atualizado_meses: int = 0, topico: str = "",
                 limite: int = 15, ordem: str = "stars") -> list:
    """Busca crua: lista de dicts de repositório. ordem='stars' (desc) ou ''
    para a melhor correspondência do GitHub."""
    q = _montar_query(consulta, linguagem, estrelas_min, atualizado_meses, topico)
    limite = max(1, min(int(limite), 50))
    ordenar = f"&sort={ordem}&order=desc" if ordem else ""
    dados = _get_cache(f"/search/repositories?q={quote(q)}{ordenar}&per_page={limite}")
    itens = dados.get("items") if isinstance(dados, dict) else None
    return [i for i in (itens or []) if isinstance(i, dict)]


def _dias_desde(iso: str, agora: datetime) -> Optional[int]:
    if not iso:
        return None
    try:
        quando = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max(0, (agora - quando).days)


def avaliar_confianca(repo: dict, contribuidores: Optional[int] = None,
                      tem_release: Optional[bool] = None,
                      scorecard: Optional[float] = None,
                      agora: Optional[datetime] = None) -> dict:
    """Nota 0-100 a partir de sinais públicos. Estrela sozinha não decide:
    manutenção, licença, gente contribuindo e issues pesam junto."""
    agora = agora or datetime.now(timezone.utc)
    pontos, motivos = 0.0, []

    estrelas = int(repo.get("stargazers_count") or 0)
    pontos += min(25.0, 5 * math.log10(estrelas + 1))
    motivos.append(f"{estrelas} estrelas, {int(repo.get('forks_count') or 0)} forks")

    dias = _dias_desde(repo.get("pushed_at") or "", agora)
    if dias is None:
        motivos.append("data do último push desconhecida")
    elif dias <= 90:
        pontos += 25
        motivos.append(f"ativo (push há {dias} dias)")
    elif dias <= 365:
        pontos += 18
        motivos.append(f"push há {dias} dias")
    elif dias <= 730:
        pontos += 8
        motivos.append(f"parado há {dias} dias")
    else:
        motivos.append(f"sem push há {dias} dias")

    lic = (repo.get("license") or {}).get("spdx_id") if isinstance(repo.get("license"), dict) else None
    if lic and lic != "NOASSERTION":
        pontos += 10
        motivos.append(f"licença {lic}")
    else:
        motivos.append("sem licença clara (não dá pra copiar código)")

    if contribuidores is not None:
        if contribuidores >= 20:
            pontos += 15
        elif contribuidores >= 5:
            pontos += 10
        elif contribuidores >= 2:
            pontos += 5
        motivos.append(f"{contribuidores}{'+' if contribuidores >= 100 else ''} contribuidores")

    if tem_release:
        pontos += 5
        motivos.append("publica releases")

    issues = int(repo.get("open_issues_count") or 0)
    proporcao = issues / max(estrelas, 1)
    if proporcao < 0.05:
        pontos += 10
    elif proporcao < 0.15:
        pontos += 5
    else:
        motivos.append(f"muita issue aberta pro tamanho ({issues})")

    if repo.get("fork"):
        pontos -= 10
        motivos.append("é fork de outro projeto")

    if scorecard is not None:
        pontos += max(-10.0, min(10.0, (scorecard - 5) * 2))
        motivos.append(f"OpenSSF Scorecard {scorecard:.1f}/10")

    abandonado = bool(repo.get("archived")) or (dias is not None and dias > 730)
    if repo.get("archived"):
        pontos -= 40
        motivos.append("ARQUIVADO")

    nota = int(round(max(0.0, min(100.0, pontos))))
    if abandonado:
        rotulo = "abandonado"
    elif nota >= 70:
        rotulo = "confiável"
    elif nota >= 45:
        rotulo = "ok"
    else:
        rotulo = "fraco"
    return {"nota": nota, "rotulo": rotulo, "motivos": motivos}


def _contar_contribuidores(nome: str) -> Optional[int]:
    try:
        dados = _get_cache(f"/repos/{nome}/contributors?per_page=100&anon=1")
    except ErroGitHub:
        return None
    return len(dados) if isinstance(dados, list) else None


def _tem_release(nome: str) -> Optional[bool]:
    try:
        dados = _get_cache(f"/repos/{nome}/releases?per_page=1")
    except ErroGitHub:
        return None
    return bool(dados) if isinstance(dados, list) else None


def _nota_scorecard(nome: str) -> Optional[float]:
    """Nota pública do OpenSSF Scorecard. Só manda o nome do repo; se não
    tiver ou a API cair, segue sem ela."""
    try:
        resp = requests.get(_SCORECARD + nome, timeout=8)
        if resp.status_code != 200:
            return None
        nota = resp.json().get("score")
        return float(nota) if nota is not None else None
    except (requests.RequestException, ValueError, TypeError):
        return None


def _decodificar(dados) -> str:
    if isinstance(dados, dict) and dados.get("content"):
        try:
            return base64.b64decode(dados["content"]).decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            return ""
    return ""


def _cortar(texto: str, limite: int) -> str:
    texto = (texto or "").strip()
    return texto if len(texto) <= limite else texto[:limite].rstrip() + "\n[...cortado]"


def _ler_docs(nome: str) -> dict:
    """README, pastas da raiz e os .md de arquitetura/contribuição."""
    resultado = {"readme": "", "estrutura": [], "docs": {}}
    try:
        resultado["readme"] = _cortar(_decodificar(_get_cache(f"/repos/{nome}/readme")),
                                      _LIMITE_README)
    except ErroGitHub:
        pass

    caminhos = {}
    try:
        raiz = _get_cache(f"/repos/{nome}/contents")
    except ErroGitHub:
        raiz = []
    for item in raiz if isinstance(raiz, list) else []:
        caminho = item.get("path") or ""
        tipo = item.get("type")
        resultado["estrutura"].append(caminho + ("/" if tipo == "dir" else ""))
        caminhos[caminho.lower()] = caminho
    if "docs" in caminhos:
        try:
            pasta = _get_cache(f"/repos/{nome}/contents/{quote(caminhos['docs'])}")
        except ErroGitHub:
            pasta = []
        for item in pasta if isinstance(pasta, list) else []:
            caminho = item.get("path") or ""
            caminhos[caminho.lower()] = caminho

    for alvo in _DOCS_UTEIS:
        real = caminhos.get(alvo)
        if not real or len(resultado["docs"]) >= 3:
            continue
        try:
            texto = _decodificar(_get_cache(f"/repos/{nome}/contents/{quote(real)}"))
        except ErroGitHub:
            continue
        if texto.strip():
            resultado["docs"][real] = _cortar(texto, _LIMITE_DOC)
    return resultado


def _analisar(repo: dict, ler_docs: bool = True) -> dict:
    nome = repo.get("full_name") or ""
    avaliacao = avaliar_confianca(
        repo,
        contribuidores=_contar_contribuidores(nome),
        tem_release=_tem_release(nome),
        scorecard=_nota_scorecard(nome),
    )
    return {"repo": repo, "avaliacao": avaliacao,
            "docs": _ler_docs(nome) if ler_docs else None}


def _linha_candidato(repo: dict) -> str:
    desc = (repo.get("description") or "").strip()
    if len(desc) > 140:
        desc = desc[:140] + "..."
    return (f"- {repo.get('full_name')} ({repo.get('stargazers_count', 0)} estrelas, "
            f"{repo.get('language') or 'linguagem ?'}, push {str(repo.get('pushed_at') or '?')[:10]})"
            + (f": {desc}" if desc else ""))


def _bloco_analise(analise: dict) -> str:
    repo, av, docs = analise["repo"], analise["avaliacao"], analise["docs"]
    linhas = [
        f"### {repo.get('full_name')}  |  confiança {av['nota']}/100 ({av['rotulo']})",
        f"URL: {repo.get('html_url', '')}",
        f"Descrição: {repo.get('description') or '(sem descrição)'}",
        f"Linguagem: {repo.get('language') or '?'}  Tópicos: {', '.join(repo.get('topics') or []) or '-'}",
        "Sinais: " + "; ".join(av["motivos"]),
    ]
    if docs:
        if docs["estrutura"]:
            linhas.append("Raiz: " + ", ".join(docs["estrutura"][:40]))
        linhas.append("README:\n" + (docs["readme"] or "(sem README)"))
        for caminho, texto in docs["docs"].items():
            linhas.append(f"{caminho}:\n{texto}")
    return "\n".join(linhas)


_VAZIAS = {
    "a", "an", "the", "of", "for", "and", "or", "with", "to", "in", "on", "by",
    "o", "os", "as", "de", "do", "da", "dos", "das", "e", "em", "para", "pra",
    "com", "um", "uma", "no", "na", "que", "best", "good", "open", "source",
    "project", "projects", "repo", "repository", "github", "app", "tool",
}


def _termos(texto: str) -> list:
    """Palavras úteis da consulta, sem repetir e sem palavra vazia."""
    vistos, saida = set(), []
    for t in re.findall(r"[a-z0-9][a-z0-9+#.\-]*", (texto or "").lower()):
        t = t.strip(".-")
        if len(t) < 2 or t in _VAZIAS or t in vistos:
            continue
        vistos.add(t)
        saida.append(t)
    return saida


def _planejar_buscas(consulta: str, topico: str = "", alternativas=None) -> list:
    """Várias buscas complementares, porque a do GitHub exige TODAS as palavras
    na descrição/nome/tópicos: 'chat interface llm' deixa de fora o Open WebUI
    ('AI Interface', sem 'chat'). Por isso: frase exata (melhor correspondência),
    palavras com OR (por estrelas), tópicos derivados e frases alternativas."""
    buscas, chaves = [], set()

    def add(q="", t="", ordem="stars"):
        q, t = (q or "").strip(), (t or "").strip()
        chave = (q.lower(), t.lower(), ordem)
        if (q or t) and chave not in chaves:
            chaves.add(chave)
            buscas.append(dict(consulta=q, topico=t, ordem=ordem))

    if topico.strip():
        add(t=topico)
    termos = _termos(consulta)
    if consulta.strip():
        add(q=consulta, ordem="")  # melhor correspondência do próprio GitHub
        add(q=consulta)
    for alt in (alternativas or [])[:4]:
        add(q=alt)
    if len(termos) > 1:
        add(q=" OR ".join(termos[:5]))
    for t in termos[:3]:
        add(t=t)
    for a, b in zip(termos, termos[1:]):
        add(t=f"{a}-{b}")
    # a busca do GitHub aceita ~30 por minuto; expansão e awesome somam até 3
    return buscas[:8]


def _coletar(buscas: list, linguagem: str, estrelas_min: int, atualizado_meses: int) -> list:
    candidatos, vistos = [], set()
    for b in buscas:
        try:
            achados = buscar_repos(b["consulta"], linguagem, estrelas_min, atualizado_meses,
                                   b["topico"], limite=20, ordem=b.get("ordem", "stars"))
        except ErroGitHub as e:
            if not candidatos and b is buscas[0]:
                raise
            if "403" in str(e) or "429" in str(e):
                break  # limite de busca: segue com o que já tem
            continue
        for repo in achados:
            nome = repo.get("full_name")
            if nome and nome not in vistos:
                vistos.add(nome)
                candidatos.append(repo)
    return candidatos


# Tópicos genéricos demais pra servir de sinônimo do tema.
_TOPICOS_GENERICOS = {
    "python", "javascript", "typescript", "java", "go", "golang", "rust", "c", "cpp",
    "csharp", "php", "ruby", "kotlin", "swift", "dart", "shell", "html", "css",
    "react", "vue", "nextjs", "nodejs", "docker", "kubernetes", "linux", "windows",
    "macos", "android", "ios", "hacktoberfest", "awesome", "awesome-list", "open-source",
    "opensource", "self-hosted", "selfhosted", "api", "cli", "library", "framework",
    "tool", "tools", "app", "web", "webapp", "productivity", "free",
    "ai", "artificial-intelligence", "machine-learning", "deep-learning", "ml",
    "generative-ai", "genai",
}


def _topicos_descobertos(candidatos: list, termos: list, ja_buscados: set,
                         limite: int = 2) -> list:
    """Tópicos que se repetem entre os melhores resultados e ainda não foram
    buscados: é como o próprio ecossistema chama o tema (ex.: 'chatgpt' para
    'chat interface llm'), e pega projeto que se descreve com outras palavras."""
    melhores = sorted(candidatos, key=lambda r: _ordem_busca(r, termos), reverse=True)
    melhores = [r for r in melhores if _relevancia(r, termos) >= 0.5][:10]
    contagem = Counter()
    for repo in melhores:
        for t in set(repo.get("topics") or []):
            contagem[t.lower()] += 1
    excluir = set(termos) | {t.lower() for t in ja_buscados} | _TOPICOS_GENERICOS
    return [t for t, n in contagem.most_common()
            if n >= 2 and t not in excluir][:limite]


def _passa_filtros(repo: dict, linguagem: str, estrelas_min: int,
                   atualizado_meses: int) -> bool:
    if repo.get("archived") or not repo.get("full_name"):
        return False
    if int(repo.get("stargazers_count") or 0) < (estrelas_min or 0):
        return False
    if linguagem.strip() and (repo.get("language") or "").lower() != linguagem.strip().lower():
        return False
    if atualizado_meses and atualizado_meses > 0:
        dias = _dias_desde(repo.get("pushed_at") or "", datetime.now(timezone.utc))
        if dias is not None and dias > 30 * int(atualizado_meses):
            return False
    return True


_LINK_GH = re.compile(r"https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")
_DONOS_IGNORADOS = {"sponsors", "topics", "features", "orgs", "settings", "marketplace",
                    "collections", "about", "login", "apps", "search", "trending"}


def _links_da_lista(readme: str, termos: list, proprio: str, limite: int = 10) -> list:
    """Repositórios citados num README awesome, priorizando as linhas que falam
    do tema."""
    achados, vistos = [], {proprio.lower()}
    for pos, linha in enumerate((readme or "").splitlines()):
        baixa = linha.lower()
        peso = sum(1 for t in termos if t in baixa)
        for dono, nome in _LINK_GH.findall(linha):
            nome = re.sub(r"\.git$", "", nome).rstrip(".")
            completo = f"{dono}/{nome}"
            if dono.lower() in _DONOS_IGNORADOS or completo.lower() in vistos or not nome:
                continue
            if nome.lower().startswith("awesome"):
                continue  # lista apontando pra outra lista, não é projeto
            vistos.add(completo.lower())
            achados.append((-peso, pos, completo))
    achados.sort()
    return [c for _, _, c in achados[:limite]]


def _da_lista_awesome(termos: list, linguagem: str, estrelas_min: int,
                      atualizado_meses: int, ja: set):
    """Acha uma lista awesome-* do tema e devolve (nome_da_lista, repos novos)."""
    if not termos:
        return None, []
    # o nome da lista raramente tem todas as palavras: tenta pares diferentes
    tentativas = [termos[:2]]
    if len(termos) > 2:
        tentativas.append([termos[0], termos[-1]])
    lista = None
    for par in tentativas:
        listas = buscar_repos("awesome " + " ".join(par), estrelas_min=20, limite=10)
        lista = next((r for r in listas
                      if (r.get("name") or (r.get("full_name") or "").split("/")[-1])
                      .lower().startswith("awesome")
                      # o tema tem que estar no NOME da lista: a descrição engana
                      # ('awesome-react-generator' cita "terminal" e "file")
                      and any(t in (r.get("name") or r.get("full_name") or "").lower()
                              for t in par)), None)
        if lista:
            break
    if not lista:
        return None, []
    nome_lista = lista.get("full_name") or ""
    try:
        readme = _decodificar(_get_cache(f"/repos/{nome_lista}/readme"))
    except ErroGitHub:
        return nome_lista, []
    repos = []
    for completo in _links_da_lista(readme, termos, nome_lista):
        if completo in ja:
            continue
        try:
            repo = _get_cache(f"/repos/{completo}")
        except ErroGitHub:
            continue
        if isinstance(repo, dict) and _passa_filtros(repo, linguagem, estrelas_min,
                                                     atualizado_meses):
            repos.append(repo)
    return nome_lista, repos


def _relevancia(repo: dict, termos: list) -> float:
    """Fração dos termos que aparecem no nome, descrição ou tópicos (0 a 1)."""
    if not termos:
        return 1.0
    texto = " ".join([repo.get("full_name") or "", repo.get("description") or "",
                      " ".join(repo.get("topics") or [])]).lower()
    topicos = set(repo.get("topics") or [])
    pontos = 0.0
    for t in termos:
        if t in topicos:
            pontos += 1.0
        elif t in texto:
            pontos += 0.85
    return min(1.0, pontos / len(termos))


def _ordem_busca(repo: dict, termos: list) -> float:
    """Junta relevância e popularidade (log), pra um projeto gigante pouco
    relacionado não passar na frente de um certeiro, e vice-versa."""
    estrelas = max(1, int(repo.get("stargazers_count") or 0))
    popularidade = min(1.0, math.log10(estrelas) / 5)  # 100k estrelas = 1
    return 0.55 * _relevancia(repo, termos) + 0.45 * popularidade


def _reservar_vagas(ordenados: list, novos: list, termos: list, descobertos: list,
                    vagas: int = 3, a_partir: int = 5, topo: int = 15) -> list:
    """Garante que os melhores achados novos (sinônimos/awesome) apareçam no topo.
    Mexer no peso geral sobe projeto gigante genérico; reservar poucas vagas não."""
    def nota(r):
        topicos = {t.lower() for t in r.get("topics") or []}
        fracao = (sum(1 for t in descobertos if t in topicos) / len(descobertos)
                  if descobertos else 0.0)
        rel = max(_relevancia(r, termos), 0.75 * fracao)
        estrelas = max(1, int(r.get("stargazers_count") or 0))
        return 0.55 * rel + 0.45 * min(1.0, math.log10(estrelas) / 5)

    no_topo = {r.get("full_name") for r in ordenados[:topo]}
    escolhidos = [r for r in sorted(novos, key=nota, reverse=True)
                  if r.get("full_name") not in no_topo][:vagas]
    if not escolhidos:
        return ordenados
    nomes = {r.get("full_name") for r in escolhidos}
    resto = [r for r in ordenados if r.get("full_name") not in nomes]
    pos = min(a_partir, len(resto))
    return resto[:pos] + escolhidos + resto[pos:]


@_amigavel
def pesquisar_projetos(consulta: str, linguagem: str = "", estrelas_min: int = 50,
                       atualizado_meses: int = 24, topico: str = "",
                       max_analisar: int = 5, parar_se_excelente: bool = True,
                       alternativas=None, usar_awesome: bool = True) -> str:
    """Busca projetos de referência, avalia confiança e lê os .md dos melhores."""
    if not (consulta or "").strip() and not (topico or "").strip():
        return "Me diz o tema da busca (consulta ou tópico)."
    max_analisar = max(0, min(int(max_analisar), 8))
    hits_antes = _CACHE_STATS["hits"]

    termos = _termos(" ".join([consulta or "", topico or ""] + list(alternativas or [])))
    buscas = _planejar_buscas(consulta, topico, alternativas)
    candidatos = _coletar(buscas, linguagem, estrelas_min, atualizado_meses)
    relaxou = False
    if len(candidatos) < 5 and (atualizado_meses or estrelas_min > 10):
        # filtro apertado demais: afrouxa uma vez antes de desistir
        try:
            extra = _coletar(buscas[:2], linguagem, max(10, estrelas_min // 5), 0)
        except ErroGitHub:
            if not candidatos:
                raise
            extra = []
        nomes = {r.get("full_name") for r in candidatos}
        candidatos += [r for r in extra if r.get("full_name") not in nomes]
        relaxou = bool(extra)

    # 1) sinônimos: tópicos que se repetem nos melhores resultados
    descobertos = _topicos_descobertos(candidatos, termos,
                                       {b["topico"] for b in buscas if b["topico"]})
    if descobertos:
        # tópico junto das palavras da consulta (OR): sozinho, 'chatgpt' traz
        # qualquer projeto gigante de IA e afoga os certeiros
        com_termos = " OR ".join(termos[:5])
        try:
            extra = _coletar([dict(consulta=com_termos, topico=t, ordem="stars")
                              for t in descobertos],
                             linguagem, estrelas_min, atualizado_meses)
        except ErroGitHub:
            extra = []  # limite no meio: segue com o que já tem
        nomes = {r.get("full_name") for r in candidatos}
        novos_sinonimo = [r for r in extra if r.get("full_name") not in nomes]
        candidatos += novos_sinonimo
    else:
        novos_sinonimo = []

    # 2) lista awesome do tema
    lista_awesome, da_lista = None, set()
    if usar_awesome:
        try:
            nomes = {r.get("full_name") for r in candidatos}
            lista_awesome, novos = _da_lista_awesome(termos, linguagem, estrelas_min,
                                                     atualizado_meses, nomes)
        except ErroGitHub:
            novos = []
        candidatos += novos
        da_lista = {r.get("full_name") for r in novos}

    if not candidatos:
        return (f"Não achei repositório para '{consulta or topico}' com esses filtros "
                f"(estrelas >= {estrelas_min}, push nos últimos {atualizado_meses} meses). "
                "Tenta termos em inglês, menos estrelas ou um período maior.")

    candidatos.sort(key=lambda r: _ordem_busca(r, termos), reverse=True)
    candidatos = _reservar_vagas(candidatos, novos_sinonimo, termos, descobertos)
    novos_lista = [r for r in candidatos if r.get("full_name") in da_lista]
    candidatos = _reservar_vagas(candidatos, novos_lista, termos, [], vagas=2, a_partir=8)
    analises, parou_cedo = [], False
    for repo in candidatos[:max_analisar]:
        analise = _analisar(repo)
        analises.append(analise)
        if parar_se_excelente and analise["avaliacao"]["nota"] >= 85 \
                and _relevancia(repo, termos) >= 0.6 \
                and analise["avaliacao"]["rotulo"] == "confiável" \
                and analise["docs"] and analise["docs"]["readme"]:
            parou_cedo = True
            break
    analises.sort(key=lambda a: a["avaliacao"]["nota"], reverse=True)

    saida = [f"Busca no GitHub: '{consulta or topico}' | {len(candidatos)} candidatos "
             f"(estrelas >= {estrelas_min}, push nos últimos {atualizado_meses} meses"
             + (f", linguagem {linguagem}" if linguagem else "") + f"; {len(buscas)} buscas "
             "combinadas: frase, palavras com OR, tópicos e alternativas)."]
    if relaxou:
        saida.append("Pouco resultado com esses filtros, então também busquei com menos "
                     "estrelas e sem limite de atividade.")
    if descobertos:
        saida.append("Tópicos descobertos nos melhores resultados e buscados também: "
                     + ", ".join(descobertos) + ".")
    if lista_awesome:
        saida.append(f"Lista awesome consultada: {lista_awesome} "
                     f"({len(da_lista)} projeto(s) novo(s) tirado(s) dela"
                     + (", marcados com [awesome]" if da_lista else "") + ").")
    reaproveitadas = _CACHE_STATS["hits"] - hits_antes
    if reaproveitadas:
        saida.append(f"Reaproveitei {reaproveitadas} resposta(s) do cache dos últimos "
                     "minutos, sem gastar limite do GitHub.")
    if parou_cedo:
        saida.append(f"Parei cedo: {analises[0]['repo'].get('full_name')} já é muito bom.")
    saida.append("\n## Candidatos\n" + "\n".join(
        _linha_candidato(r) + (" [awesome]" if r.get("full_name") in da_lista else "")
        for r in candidatos[:15]))
    if analises:
        saida.append("\n## Analisados a fundo (maior confiança primeiro)")
        saida.extend("\n" + _bloco_analise(a) for a in analises)
        saida.append(
            "\nObservação: a nota vem de sinais públicos (estrelas, manutenção, licença, "
            "contribuidores, issues, Scorecard), não de ter rodado o código. Compare as "
            "abordagens dos READMEs e aproveite ideias e arquitetura; copiar código só "
            "respeitando a licença.")
    return "\n".join(saida)
