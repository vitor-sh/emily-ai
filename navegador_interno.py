"""Navegador isolado da Emily, controlado por uma única thread Playwright.

O Chromium renderiza numa janela virtual. A interface mostra capturas do
viewport e encaminha apenas eventos recebidos dentro desse viewport; nenhuma
ação usa o ponteiro ou teclado do desktop.
"""

from __future__ import annotations

import base64
import os
import queue
import re
import secrets
import shutil
import sys
import threading
import time
from concurrent.futures import Future
from pathlib import Path
from urllib.parse import quote, urlparse

from emily_paths import pasta_dados

LARGURA = 1280
ALTURA = 800
_fila: queue.Queue = queue.Queue()
_thread: threading.Thread | None = None
_lock = threading.Lock()
_condicao = threading.Condition(_lock)
_encerrando = False
_limpando = False
_falha_inicio = (0.0, "")
_usuario_ativo = False
_revisao_usuario = 0
SOMENTE_LEITURA = {"estado", "ler", "abas", "info", "snapshot"}

# Mapa de elementos interativos com referências numeradas (estilo browser-use /
# Playwright MCP): a IA age por "ref" em vez de coordenada ou texto.
JS_SNAPSHOT = r"""(limite) => {
  // Como no ChatGPT (dom_cua): as refs ficam num WeakMap, sem atributo no
  // DOM, então a página não vê nem apaga. A mesma ref vale para o mesmo
  // elemento enquanto o documento não for trocado.
  const w = window;
  if (!w.__emilyRefs || w.__emilyRefs.doc !== document) {
    w.__emilyRefs = {doc: document, porEl: new WeakMap(), porRef: new Map(), n: 0, geracao: (w.__emilyRefs?.geracao || 0) + 1};
  }
  const R = w.__emilyRefs;
  R.porRef.clear();
  const sel = 'a[href],button,input:not([type=hidden]),textarea,select,summary,' +
    '[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=radio],' +
    '[role=option],[role=combobox],[role=switch],[role=searchbox],[role=textbox],' +
    '[contenteditable=""],[contenteditable=true],[onclick],[tabindex]:not([tabindex="-1"])';
  const sensivel = /pass|senha|otp|2fa|cvc|cvv|card|cart[aã]o|token|one-time/i;
  const vw = (w.visualViewport && w.visualViewport.width) || innerWidth;
  const vh = (w.visualViewport && w.visualViewport.height) || innerHeight;
  const out = [];
  const raizes = [[document, 0, 0]];
  const visitar = (raiz, dx, dy) => {
    for (const e of raiz.querySelectorAll('*')) {
      if (e.shadowRoot) raizes.push([e.shadowRoot, dx, dy]);
      if (e.tagName === 'IFRAME') {
        try { const d = e.contentDocument; if (d) { const r = e.getBoundingClientRect(); raizes.push([d, dx + r.left, dy + r.top]); } } catch (_) {}
      }
    }
    for (const e of raiz.querySelectorAll(sel)) {
      if (out.length >= limite) return;
      if (e.disabled || e.getAttribute('aria-hidden') === 'true' || e.hidden) continue;
      const r = e.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) continue;
      const st = getComputedStyle(e);
      if (st.visibility === 'hidden' || st.display === 'none' || Number(st.opacity) < 0.02) continue;
      const top = r.top + dy, bottom = r.bottom + dy;
      if (bottom < -vh || top > vh * 3) continue;
      let ref = R.porEl.get(e);
      if (!ref) { ref = ++R.n; R.porEl.set(e, ref); }
      R.porRef.set(ref, e);
      const ehCampo = e.tagName === 'INPUT' || e.tagName === 'TEXTAREA' || e.tagName === 'SELECT';
      const tipoCampo = (e.getAttribute('type') || '') + ' ' + (e.name || '') + ' ' + (e.id || '') + ' ' + (e.autocomplete || '');
      const segredo = ehCampo && (e.type === 'password' || sensivel.test(tipoCampo));
      const rotulo = (e.getAttribute('aria-label') || (ehCampo ? '' : e.innerText) || e.placeholder ||
        e.title || e.getAttribute('alt') || (e.labels && e.labels[0] && e.labels[0].innerText) || e.name || '')
        .replace(/\s+/g, ' ').trim().slice(0, 80);
      const item = {ref, tag: e.tagName.toLowerCase(), nome: rotulo};
      const tipo = e.getAttribute('role') || (e.tagName === 'INPUT' ? e.type : '');
      if (tipo) item.tipo = tipo;
      if (ehCampo && e.tagName !== 'SELECT' && e.value) item.valor = segredo ? '<oculto>' : String(e.value).slice(0, 60);
      if (e.href) item.href = String(e.href).slice(0, 140);
      if (e.checked) item.marcado = true;
      if (st.pointerEvents === 'none') item.sem_clique = true;
      if (top < 0 || bottom > vh || r.left + dx > vw || r.right + dx < 0) item.fora_da_tela = true;
      if (raiz !== document) item.dentro = raiz instanceof ShadowRoot ? 'shadow' : 'iframe';
      out.push(item);
    }
  };
  for (let i = 0; i < raizes.length && out.length < limite; i++) visitar(...raizes[i]);
  return {geracao: R.geracao, url: location.href, elementos: out};
}"""

# Resolve uma ref do mapa para o elemento, sem atributo no DOM.
JS_REF = r"""(ref) => {
  const R = window.__emilyRefs;
  if (!R || R.doc !== document) return 'pagina_trocou';
  const e = R.porRef.get(ref);
  if (!e) return 'sumiu';
  if (!e.isConnected) return 'removido';
  return e;
}"""

# Teste de acertabilidade (o "hittable / covered" do ChatGPT): o centro do
# elemento é ele mesmo, ou algo por cima dele? Devolve quem cobre.
JS_ACERTA = r"""(e) => {
  e.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
  const doc = e.ownerDocument;
  // Elemento dentro de iframe: rola o iframe também e soma o deslocamento dele.
  let ox = 0, oy = 0, janela = doc.defaultView;
  while (janela && janela.frameElement) {
    janela.frameElement.scrollIntoView({block: 'nearest', behavior: 'instant'});
    const fr = janela.frameElement.getBoundingClientRect();
    ox += fr.left; oy += fr.top; janela = janela.parent;
  }
  const r = e.getBoundingClientRect();
  if (r.width < 1 || r.height < 1) return {estado: 'sem_posicao'};
  const lx = r.left + r.width / 2, ly = r.top + r.height / 2;
  const x = lx + ox, y = ly + oy;
  let topo = doc.elementFromPoint(lx, ly);
  while (topo && topo.shadowRoot) { const d = topo.shadowRoot.elementFromPoint(x, y); if (!d || d === topo) break; topo = d; }
  if (!topo) return {estado: 'fora', x, y};
  if (topo === e || e.contains(topo) || topo.contains(e) && topo.tagName === 'LABEL') return {estado: 'livre', x, y};
  const desc = el => {
    let t = el.tagName.toLowerCase();
    if (el.id) t += '#' + el.id;
    const c = (typeof el.className === 'string' ? el.className : '').trim().split(/\s+/).filter(Boolean).slice(0, 2);
    if (c.length) t += '.' + c.join('.');
    const txt = (el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60);
    return txt ? t + ' "' + txt + '"' : t;
  };
  // Sobe até o bloco que cobre (o banner inteiro, não um span dentro dele).
  let bloco = topo;
  for (let i = 0; i < 6 && bloco.parentElement && bloco.parentElement !== doc.body; i++) {
    const p = bloco.parentElement, pr = p.getBoundingClientRect();
    if (pr.width * pr.height > innerWidth * innerHeight * 0.9) break;
    bloco = p;
  }
  return {estado: 'coberto', x, y, por: desc(bloco)};
}"""

# Campo escondido atrás de um ícone (busca da Wikipédia em telas estreitas):
# acha o botão que abre a busca ou o campo visível equivalente.
JS_REVELAR_CAMPO = r"""(e) => {
  const visivel = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none'; };
  if (visivel(e)) return 'visivel';
  const form = e.closest('form');
  const busca = e.type === 'search' || /search|busca|pesquis|q$/i.test((e.name || '') + ' ' + (e.id || ''));
  const candidatos = [];
  if (form) candidatos.push(...form.querySelectorAll('button,[role=button],a,label'));
  if (busca) candidatos.push(...document.querySelectorAll(
    '[aria-label*="earch" i],[aria-label*="esquis" i],[aria-label*="usca" i],[title*="earch" i],[title*="esquis" i],a[href*="Special:Search"],a[href*="Especial:Pesquisar"],.search-toggle,#searchIcon'));
  for (const c of candidatos) {
    if (c === e || !visivel(c)) continue;
    c.click();
    return 'abriu';
  }
  return 'escondido';
}"""

# Quadros do painel: o Chromium manda um JPEG por mudança na tela
# (Page.startScreencast) e o painel busca pelo HTTP local, sem passar
# base64 pela ponte do pywebview. Antes era uma captura completa a cada 600 ms.
TOKEN_FLUXO = secrets.token_urlsafe(24)
ROTA_QUADRO = "/__emily_navegador/quadro"
_quadro_cond = threading.Condition()
_quadro: dict = {"seq": 0, "jpeg": b"", "cursor_emily": None, "clique": 0}
_interesse_quadro = 0.0
# Mostra o cursor certo no painel (mão em link, I em texto). "auto" do CSS
# vira texto/link/padrão como o Chrome decide.
JS_CURSOR = """([x,y]) => {
  const e = document.elementFromPoint(x,y);
  if (!e) return 'default';
  let c = getComputedStyle(e).cursor || 'auto';
  if (c.includes('url(')) {
    const p = c.split(',').map(s => s.trim()).filter(s => s && !s.startsWith('url('));
    c = p[p.length - 1] || 'auto';
  }
  if (c !== 'auto') return c;
  const naoTexto = ['button','submit','reset','checkbox','radio','range','color','file','image'];
  if (e.isContentEditable || e.tagName === 'TEXTAREA'
      || (e.tagName === 'INPUT' && !naoTexto.includes(e.type))) return 'text';
  if (e.closest('a[href]')) return 'pointer';
  const r = document.caretRangeFromPoint ? document.caretRangeFromPoint(x,y) : null;
  if (r && r.startContainer.nodeType === 3) {
    const t = document.createRange(); t.selectNodeContents(r.startContainer);
    for (const b of t.getClientRects())
      if (x >= b.left && x <= b.right && y >= b.top && y <= b.bottom) return 'text';
  }
  return 'default';
}"""


def _publicar_quadro(**campos) -> None:
    with _quadro_cond:
        if "jpeg" in campos:
            _quadro["seq"] += 1
        _quadro.update(campos)
        _quadro_cond.notify_all()


def quadro_desde(seq: int, espera: float = 1.0) -> dict | None:
    """Espera um quadro mais novo que seq (long-poll do painel)."""
    global _interesse_quadro
    fim = time.monotonic() + espera
    with _quadro_cond:
        _interesse_quadro = time.monotonic()
        if seq > _quadro["seq"]:
            seq = 0
        while _quadro["seq"] <= seq or not _quadro["jpeg"]:
            restante = fim - time.monotonic()
            if restante <= 0:
                return None
            _quadro_cond.wait(restante)
        return dict(_quadro)


def _quer_quadros() -> bool:
    with _quadro_cond:
        return time.monotonic() - _interesse_quadro < 3


def _pasta_downloads() -> Path:
    try:
        import permissoes
        pasta = permissoes._pasta_downloads()
    except Exception:
        pasta = None
    return Path(pasta) if pasta else Path.home() / "Downloads"


def _destino_livre(pasta: Path, nome: str) -> Path:
    nome = Path(nome or "download").name or "download"
    destino = pasta / nome
    numero = 2
    while destino.exists():
        destino = pasta / f"{Path(nome).stem} ({numero}){Path(nome).suffix}"
        numero += 1
    return destino


def definir_usuario_ativo(ativo: bool) -> dict:
    """Pausa os comandos da Emily enquanto o usuário controla o viewport."""
    global _usuario_ativo
    with _condicao:
        _usuario_ativo = bool(ativo)
        _condicao.notify_all()
    return {"ok": True, "usuario_ativo": _usuario_ativo}


def _localizar_texto_visivel(pagina, texto: str):
    """Resolve texto composto (ex.: 'SEX\n02/10') a um alvo visível.

    Muitos sites desenham dia e data em spans separados. get_by_text com a
    frase inteira fica aguardando um nó que não existe; o fragmento final
    específico costuma ser o alvo correto e o click borbulha ao cartão.
    """
    partes = [p.strip() for p in re.split(r"[\r\n]+", texto or "") if p.strip()]
    tentativas = list(dict.fromkeys([texto.strip(), *reversed(partes)]))
    fim = time.monotonic() + 3
    while True:
        for termo in tentativas:
            for exato in (True, False):
                localizador = pagina.get_by_text(termo, exact=exato)
                for indice in range(min(localizador.count(), 12)):
                    alvo = localizador.nth(indice)
                    if alvo.is_visible():
                        return alvo
        if time.monotonic() >= fim:
            break
        pagina.wait_for_timeout(250)
    raise ValueError(f"Não achei texto visível para clicar: {texto[:100]}")


class ErroNavegador(ValueError):
    """Erro com mensagem pronta para o modelo (como os do ChatGPT: 'ref 12 está velha')."""


def _elemento_da_ref(pagina, ref: int):
    alvo = pagina.evaluate_handle(JS_REF, int(ref))
    estado = alvo.json_value() if alvo.as_element() is None else None
    if estado == "pagina_trocou":
        raise ErroNavegador(f"A ref {ref} é da página anterior; a página mudou. Faça o mapa de novo.")
    if estado in {"sumiu", "removido"}:
        raise ErroNavegador(f"A ref {ref} não existe mais nesta página (foi removida ou o mapa é antigo). "
                            "Faça o mapa de novo e use uma ref nova.")
    if alvo.as_element() is None:
        raise ErroNavegador(f"A ref {ref} não aponta para um elemento. Faça o mapa de novo.")
    return alvo.as_element()


def _preparar_clique(pagina, alvo) -> dict:
    """Rola até o elemento, espera ele parar e confere se nada está por cima."""
    acerto = {}
    for tentativa in range(3):
        acerto = alvo.evaluate(JS_ACERTA)
        if acerto.get("estado") == "livre":
            break
        pagina.wait_for_timeout(120 if tentativa == 0 else 250)
    estado = acerto.get("estado")
    if estado == "coberto":
        raise ErroNavegador(
            f"O elemento está coberto por {acerto.get('por') or 'outro elemento'} (pop-up, banner de cookies "
            "ou menu). Feche ou aceite isso primeiro (faça o mapa e clique no botão do aviso) e tente de novo.")
    if estado == "sem_posicao":
        raise ErroNavegador("O elemento não tem tamanho na tela (está escondido ou recolhido). "
                            "Abra o menu ou a seção que o contém, ou use outro elemento do mapa.")
    try:
        acerto["nome"] = alvo.evaluate(
            "e => (e.getAttribute('aria-label') || e.innerText || e.value || e.title || '').replace(/\\s+/g,' ').trim()")
    except Exception:
        acerto["nome"] = ""
    return acerto


def _clicar_acertado(pagina, alvo, acerto: dict) -> None:
    """Evento real de mouse no centro conferido; o elemento já está livre."""
    if acerto.get("x") is not None:
        pagina.mouse.click(float(acerto["x"]), float(acerto["y"]))
    else:
        alvo.click(timeout=4000)


def _campo_do_seletor(pagina, seletor: str):
    locator = pagina.locator(seletor)
    total = locator.count()
    if not total:
        raise ErroNavegador(f"Nenhum campo bate com o seletor {seletor!r}. Use o mapa e preencher_ref.")
    for i in range(min(total, 8)):
        if locator.nth(i).is_visible():
            return locator.nth(i).element_handle()
    return locator.first.element_handle()


def _preencher(pagina, campo, valor: str) -> None:
    """Preenche como o setValue do ChatGPT; se o campo estiver escondido, tenta abrir."""
    estado = campo.evaluate(JS_REVELAR_CAMPO)
    if estado == "abriu":
        pagina.wait_for_timeout(250)
        estado = campo.evaluate(JS_REVELAR_CAMPO)
    if estado != "visivel":
        raise ErroNavegador(
            "O campo existe mas está escondido nesta largura (por trás de um ícone ou menu). "
            "Clique no ícone de busca/menu que o abre, faça o mapa e use preencher_ref. "
            "Se for uma busca, abrir a URL de busca do site também funciona.")
    campo.fill(valor, timeout=4000)


def _sem_fragmento(url: str) -> str:
    return (url or "").split("#", 1)[0]


def _navegar_historico(contexto, pagina, passo: int) -> None:
    """Voltar/avançar pulando entradas que só redirecionam para a página atual."""
    sessao = contexto.new_cdp_session(pagina)
    try:
        historico = sessao.send("Page.getNavigationHistory")
        entradas, atual = historico["entries"], historico["currentIndex"]
        aqui = _sem_fragmento(entradas[atual]["url"]) if 0 <= atual < len(entradas) else _sem_fragmento(pagina.url)
        alvo = atual + passo
        # Pula vizinhos que são a mesma página ou que levaram a ela (o
        # redirecionamento por script fica no histórico como entrada própria).
        while 0 <= alvo < len(entradas):
            vizinho = entradas[alvo]
            seguinte = entradas[alvo - passo] if 0 <= alvo - passo < len(entradas) else None
            levou_aqui = (seguinte is not None and alvo - passo == atual
                          and seguinte.get("transitionType") == "link"
                          and passo < 0 and _sem_fragmento(vizinho["url"]) != aqui
                          and _so_redireciona(vizinho))
            if _sem_fragmento(vizinho["url"]) == aqui or levou_aqui:
                alvo += passo
                continue
            break
        if not 0 <= alvo < len(entradas):
            return
        sessao.send("Page.navigateToHistoryEntry", {"entryId": entradas[alvo]["id"]})
        try:
            pagina.wait_for_load_state("domcontentloaded", timeout=15000)
        except Exception:
            pass
        _esperar_estabilidade(pagina, 500)
    finally:
        try:
            sessao.detach()
        except Exception:
            pass


def _so_redireciona(entrada: dict) -> bool:
    """Entrada de busca/redirecionamento: o título fica vazio, igual à URL ou diz que redireciona."""
    titulo = (entrada.get("title") or "").strip().lower()
    url = entrada.get("url") or ""
    return (not titulo or titulo == url.lower() or titulo.startswith(("redirecionando", "redirecting", "loading"))
            or "search=" in url or "/search?" in url or "Especial%3APesquisar" in url)


def _esperar_estabilidade(pagina, teto_ms: int = 750) -> None:
    """Espera a página ficar quieta depois de uma ação (no ChatGPT: 100 ms sem mudança, teto 750 ms)."""
    try:
        pagina.evaluate("""(teto) => new Promise(ok => {
          let ultimo = performance.now();
          const obs = new MutationObserver(() => { ultimo = performance.now(); });
          obs.observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
          const inicio = performance.now();
          const ver = () => {
            const agora = performance.now();
            if (agora - ultimo >= 100 || agora - inicio >= teto) { obs.disconnect(); ok(true); }
            else setTimeout(ver, 25);
          };
          setTimeout(ver, 60);
        })""", teto_ms)
    except Exception:
        # Navegou no meio: o contexto antigo some. Espera o novo documento.
        try:
            pagina.wait_for_load_state("domcontentloaded", timeout=5000)
        except Exception:
            pass


def _alvo_do_ponto(pagina, x: float, y: float) -> dict:
    return pagina.evaluate("""([x,y]) => {
      const e = document.elementFromPoint(x,y);
      const a = e?.closest('a,button,[role="button"],[role="link"],input,label,[onclick],.cursor-pointer') || e;
      return {tag: a?.tagName?.toLowerCase() || '',
              texto: (a?.innerText || a?.getAttribute?.('aria-label') || '').trim().slice(0,120),
              html: (a?.outerHTML || '').slice(0,600),
              corpo: (document.body?.innerText || '').slice(0,14000)};
    }""", [x, y])


def _url_http(valor: str) -> str:
    url = (valor or "").strip()
    if not url:
        return "about:blank"
    if "://" not in url:
        if "." not in url or " " in url:
            # Google e Brave exibiram CAPTCHA ao Chromium isolado neste Fedora;
            # Bing carregou resultados normais no teste real.
            return "https://www.bing.com/search?q=" + quote(url)
        url = "https://" + url
    partes = urlparse(url)
    if partes.scheme not in {"http", "https"} or not partes.hostname:
        raise ValueError("Use um endereço HTTP/HTTPS ou termos para buscar.")
    return url


# Sinais que entregavam o navegador como robô (medidos no Fedora, Playwright
# 1.60): o headless shell antigo se anuncia como "HeadlessChrome" no
# User-Agent e no sec-ch-ua, expõe navigator.webdriver=true, zero plugins e
# nenhum window.chrome. Cloudflare/Google usam exatamente esses sinais. O
# Chromium completo no headless novo não tem esses defeitos; tiramos também a
# flag --enable-automation e o recurso AutomationControlled.
ARGS_DISCRETOS = ["--disable-blink-features=AutomationControlled"]
IGNORAR_ARGS = ["--enable-automation"]


def _user_agent_limpo(executavel: str) -> str | None:
    """UA do Chrome real da mesma versão, sem a palavra Headless."""
    versao = None
    if os.name != "nt":
        import subprocess
        try:
            saida = subprocess.run([executavel, "--version"], capture_output=True,
                                   text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            saida = ""
        versao = re.search(r"(\d+)\.\d+\.\d+\.\d+", saida or "")
    if not versao:
        # No Windows, chrome.exe --version pode abrir uma janela em vez de
        # imprimir a versão. Leia o manifesto ou diretório ao lado do exe.
        try:
            for item in os.listdir(os.path.dirname(executavel)):
                versao = re.fullmatch(r"(\d+)\.\d+\.\d+\.\d+(?:\.manifest)?", item)
                if versao:
                    break
        except OSError:
            versao = None
    if not versao:
        return None
    # Chrome real reduz a versão para MAJOR.0.0.0 no User-Agent.
    plataforma = ("Windows NT 10.0; Win64; x64" if os.name == "nt"
                  else "Macintosh; Intel Mac OS X 10_15_7" if sys.platform == "darwin"
                  else "X11; Linux x86_64")
    return (f"Mozilla/5.0 ({plataforma}) AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{versao.group(1)}.0.0.0 Safari/537.36")


def _chromium_completo(padrao: str) -> str | None:
    """Acha o Chromium completo: o do Playwright ou, se o pacote só trouxe o
    headless shell, a mesma revisão no cache do usuário (~/.cache/ms-playwright)."""
    if padrao and os.path.exists(padrao):
        return padrao
    revisao = re.search(r"chromium-(\d+)", padrao or "")
    if os.name == "nt":
        cache = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ms-playwright"
        relativo = ("chrome-win64/chrome.exe", "chrome-win/chrome.exe")
    else:
        cache = Path.home() / ".cache/ms-playwright"
        relativo = ("chrome-linux64/chrome", "chrome-linux/chrome")
    pastas = [cache / f"chromium-{revisao.group(1)}"] if revisao else []
    for pasta in pastas:
        for rel in relativo:
            if (pasta / rel).exists():
                return str(pasta / rel)
    return None


def _lancar_contexto(playwright, perfil: Path):
    """Abre o Chromium completo discreto; cai pro headless shell se faltar."""
    comum = dict(viewport={"width": LARGURA, "height": ALTURA}, locale="pt-BR",
                 timezone_id="America/Sao_Paulo", accept_downloads=True,
                 args=ARGS_DISCRETOS, ignore_default_args=IGNORAR_ARGS)
    try:
        executavel = _chromium_completo(playwright.chromium.executable_path)
        if not executavel:
            raise FileNotFoundError("Chromium completo não instalado")
        ua = _user_agent_limpo(executavel)
        extra = {"user_agent": ua} if ua else {}
        return playwright.chromium.launch_persistent_context(
            str(perfil), executable_path=executavel, headless=True, **comum, **extra)
    except Exception as exc:
        print(f"[NAVEGADOR] Chromium completo indisponível ({exc}); usando headless shell.")
    return playwright.chromium.launch_persistent_context(
        str(perfil), headless=True, **comum)


def configurar_chromium_empacotado() -> None:
    raiz = getattr(sys, "_MEIPASS", None)
    if raiz and (empacotado := Path(raiz) / "playwright-browsers").is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(empacotado)


def validar_empacotamento() -> None:
    from tempfile import TemporaryDirectory

    configurar_chromium_empacotado()
    from playwright.sync_api import sync_playwright

    with TemporaryDirectory(prefix="emily-chromium-") as perfil, sync_playwright() as p:
        contexto = _lancar_contexto(p, Path(perfil))
        try:
            pagina = contexto.pages[0] if contexto.pages else contexto.new_page()
            pagina.set_content("<title>Emily Chromium</title><input id='teste'>")
            pagina.locator("#teste").fill("ok")
            if pagina.locator("#teste").input_value() != "ok" or not pagina.screenshot():
                raise RuntimeError("Chromium não conseguiu renderizar e interagir com a página de teste")
        finally:
            contexto.close()


def _trabalhar() -> None:
    global _thread, _falha_inicio
    contexto = None
    pagina = None
    erro_inicio = None
    ultimo_download = ""
    downloads_pendentes = []
    try:
        configurar_chromium_empacotado()
        from playwright.sync_api import sync_playwright
        with sync_playwright() as playwright:
            # Cookies não podem morar no diretório do build/override no Fedora.
            base = Path(pasta_dados()) if os.name == "nt" else Path.home() / ".local/share/emily"
            perfil = base / "navegador-interno"
            perfil.mkdir(parents=True, mode=0o700, exist_ok=True)
            contexto = _lancar_contexto(playwright, perfil)
            contexto.set_default_timeout(8000)
            parciais = base / "navegador-downloads-parciais"
            downloads: dict = {}
            seletor_arquivo = None
            origem_seletor = "agente"
            origem_atual = "agente"
            id_upload = 0
            sessao_navegador = None
            transmissao = {"pagina": None, "sessao": None}

            def registrar_download(evento):
                guid = str(evento.get("guid") or "")
                nome = Path(str(evento.get("suggestedFilename") or "download")).name or "download"
                downloads[guid] = {"id": guid, "nome": nome, "estado": "baixando",
                                   "recebido": 0, "total": 0, "caminho": ""}
                for antigo in [k for k, v in downloads.items() if v["estado"] != "baixando"][:-5]:
                    downloads.pop(antigo, None)

            def progresso_download(evento):
                # Chromium grava o arquivo com o GUID na pasta de parciais;
                # só ao concluir ele vai para Downloads com o nome sugerido.
                nonlocal ultimo_download
                item = downloads.get(str(evento.get("guid") or ""))
                if not item:
                    return
                item["recebido"] = int(evento.get("receivedBytes") or 0)
                item["total"] = int(evento.get("totalBytes") or 0)
                estado = evento.get("state")
                if estado == "completed":
                    try:
                        pasta = _pasta_downloads()
                        pasta.mkdir(parents=True, exist_ok=True)
                        origem_arquivo = Path(evento.get("filePath") or parciais / item["id"])
                        destino = _destino_livre(pasta, item["nome"])
                        shutil.move(str(origem_arquivo), str(destino))
                        item.update(estado="concluido", caminho=str(destino))
                        ultimo_download = str(destino)
                    except Exception as exc:
                        item["estado"] = "falhou"
                        ultimo_download = "Falha ao salvar download: " + str(exc)[:200]
                elif estado == "canceled":
                    item["estado"] = "cancelado"

            try:
                parciais.mkdir(parents=True, mode=0o700, exist_ok=True)
                sessao_navegador = contexto.browser.new_browser_cdp_session()
                sessao_navegador.on("Browser.downloadWillBegin", registrar_download)
                sessao_navegador.on("Browser.downloadProgress", progresso_download)
                sessao_navegador.send("Browser.setDownloadBehavior", {
                    "behavior": "allowAndName", "downloadPath": str(parciais),
                    "eventsEnabled": True})
            except Exception as exc:
                sessao_navegador = None
                print(f"[NAVEGADOR] Downloads com progresso indisponíveis ({exc}); usando o Playwright.")

            def salvar_download(download):
                # O callback roda dentro do dispatcher do Playwright. Chamar
                # save_as() aqui reentra no mesmo loop e pode travar/cancelar
                # o download. Guardamos o objeto e salvamos após a ação.
                if sessao_navegador is None:
                    downloads_pendentes.append(download)

            def processar_downloads():
                nonlocal ultimo_download
                while downloads_pendentes:
                    download = downloads_pendentes.pop(0)
                    try:
                        pasta = _pasta_downloads()
                        pasta.mkdir(parents=True, exist_ok=True)
                        destino = _destino_livre(pasta, download.suggested_filename)
                        download.save_as(str(destino))
                        ultimo_download = str(destino)
                    except Exception as exc:
                        ultimo_download = "Falha ao salvar download: " + str(exc)[:200]

            def escolher_arquivo(chooser):
                # Com este ouvinte o Playwright intercepta o seletor nativo;
                # o arquivo vem do diálogo da Emily (usuário) ou da ferramenta.
                nonlocal seletor_arquivo, origem_seletor, id_upload
                id_upload += 1
                seletor_arquivo = chooser
                origem_seletor = origem_atual

            def conectar_pagina(nova):
                nova.on("download", salvar_download)
                nova.on("filechooser", escolher_arquivo)

            def parar_transmissao():
                sessao = transmissao["sessao"]
                transmissao.update(pagina=None, sessao=None)
                if sessao is not None:
                    for metodo in ("stop", "detach"):
                        try:
                            sessao.send("Page.stopScreencast") if metodo == "stop" else sessao.detach()
                        except Exception:
                            pass

            def ao_quadro(sessao):
                def receber(evento):
                    try:
                        sessao.send("Page.screencastFrameAck", {"sessionId": evento["sessionId"]})
                    except Exception:
                        pass
                    if transmissao["sessao"] is sessao:
                        if escala_viewport > 1.01:
                            # Não dá para capturar aqui dentro do despachante do
                            # Playwright; o laço captura na próxima volta.
                            transmissao["sujo"] = True
                        else:
                            _publicar_quadro(jpeg=base64.b64decode(evento.get("data") or ""))
                return receber

            def sincronizar_transmissao():
                """Transmite só a aba ativa e só enquanto o painel pede quadros."""
                if not _quer_quadros() or pagina is None or pagina.is_closed():
                    parar_transmissao()
                    return
                if transmissao["pagina"] is pagina:
                    return
                parar_transmissao()
                try:
                    sessao = contexto.new_cdp_session(pagina)
                    sessao.on("Page.screencastFrame", ao_quadro(sessao))
                    sessao.send("Page.startScreencast", {
                        "format": "jpeg", "quality": 72, "maxWidth": 1600,
                        "maxHeight": 1200, "everyNthFrame": 1})
                    transmissao.update(pagina=pagina, sessao=sessao)
                except Exception as exc:
                    print(f"[NAVEGADOR] Transmissão de quadros falhou: {exc}")

            def aplicar_tamanho(pg):
                """Tamanho do painel em CSS e escala de pixels, como o setZoomFactor do ChatGPT.

                A página tem o tamanho do painel dividido pelo zoom; a escala
                (densidade da tela x zoom) deixa a imagem nítida no painel.
                set_viewport_size do Playwright desfaz a emulação, então ela é
                reaplicada depois dele, por uma sessão CDP da própria aba.
                """
                pg.set_viewport_size({"width": largura_viewport, "height": altura_viewport})
                if escala_viewport <= 1.01:
                    return
                try:
                    sessao = metricas.get(pg)
                    if sessao is None:
                        sessao = metricas[pg] = contexto.new_cdp_session(pg)
                    sessao.send("Emulation.setDeviceMetricsOverride", {
                        "width": largura_viewport, "height": altura_viewport,
                        "deviceScaleFactor": escala_viewport, "mobile": False})
                except Exception as exc:
                    print(f"[NAVEGADOR] não consegui aplicar a escala do painel: {exc}")

            def capturar_quadro_nitido():
                """Com escala > 1 o screencast vem em pixels CSS (borrado); captura em pixels reais."""
                # A emulação vale para a sessão CDP que a aplicou; a captura
                # precisa sair dela, senão volta em pixels CSS.
                sessao = metricas.get(transmissao["pagina"]) if transmissao["pagina"] is not None else None
                if not transmissao.get("sujo") or sessao is None:
                    return
                if time.monotonic() - transmissao.get("ultima", 0.0) < 0.033:
                    return
                transmissao["sujo"] = False
                transmissao["ultima"] = time.monotonic()
                try:
                    dados = sessao.send("Page.captureScreenshot", {"format": "jpeg", "quality": 82})
                    _publicar_quadro(jpeg=base64.b64decode(dados.get("data") or ""))
                except Exception:
                    pass

            def lista_downloads():
                return [dict(d) for d in list(downloads.values())[-5:]]

            contexto.on("page", conectar_pagina)
            for aberta in contexto.pages:
                conectar_pagina(aberta)
            pagina = contexto.pages[0] if contexto.pages else contexto.new_page()
            pagina.set_default_timeout(8000)
            largura_viewport, altura_viewport = LARGURA, ALTURA
            escala_viewport = 1.0
            metricas: dict = {}
            ultimo_agente = 0.0
            cursor_emily = None
            sequencia_clique = 0
            abas_conhecidas = len(contexto.pages)
            def resumo_aba(indice, aba):
                try:
                    titulo = (aba.title() or "Nova aba")[:90]
                except Exception:
                    titulo = "Carregando…"
                return {"indice": indice, "url": aba.url, "titulo": titulo,
                        "ativa": aba is pagina}

            while True:
                transmitindo = transmissao["sessao"] is not None
                baixando = any(d["estado"] == "baixando" for d in downloads.values())
                try:
                    operacao, parametros, futuro, origem = _fila.get(
                        timeout=0.015 if (transmitindo or baixando) else 0.25)
                except queue.Empty:
                    # Ocioso: deixa o Playwright entregar quadros, progresso
                    # de download e abas abertas por script.
                    try:
                        abertas = [p for p in contexto.pages if not p.is_closed()]
                        if abertas and (pagina not in abertas or len(abertas) > abas_conhecidas):
                            pagina = abertas[-1]
                            aplicar_tamanho(pagina)
                        elif escala_viewport > 1.01 and pagina not in metricas:
                            aplicar_tamanho(pagina)
                        abas_conhecidas = len(abertas)
                        sincronizar_transmissao()
                        capturar_quadro_nitido()
                        if transmitindo or baixando:
                            pagina.wait_for_timeout(10)
                    except Exception:
                        pass
                    continue
                if futuro.cancelled():
                    continue
                origem_atual = origem
                try:
                    quantidade_antes = len([p for p in contexto.pages if not p.is_closed()])
                    if operacao == "fechar":
                        if not futuro.done():
                            futuro.set_result({"ok": True})
                        break
                    if operacao == "nova_aba":
                        pagina = contexto.new_page()
                        aplicar_tamanho(pagina)
                    elif operacao == "trocar_aba":
                        indice = int(parametros[0])
                        abertas = [p for p in contexto.pages if not p.is_closed()]
                        if not 0 <= indice < len(abertas):
                            raise ValueError("Aba não encontrada.")
                        pagina = abertas[indice]
                        aplicar_tamanho(pagina)
                    elif operacao == "fechar_aba":
                        indice = int(parametros[0])
                        abertas = [p for p in contexto.pages if not p.is_closed()]
                        if not 0 <= indice < len(abertas):
                            raise ValueError("Aba não encontrada.")
                        fechada = abertas[indice]
                        fechada.close()
                        abertas = [p for p in contexto.pages if not p.is_closed()]
                        pagina = abertas[min(indice, len(abertas) - 1)] if abertas else contexto.new_page()
                        aplicar_tamanho(pagina)
                    elif operacao == "dimensionar":
                        largura_viewport = max(320, min(2560, int(parametros[0])))
                        altura_viewport = max(250, min(1600, int(parametros[1])))
                        escala_viewport = max(1.0, min(4.0, float(parametros[2]) if len(parametros) > 2 else 1.0))
                        for antiga in [pg for pg in metricas if pg.is_closed()]:
                            metricas.pop(antiga, None)
                        for aberta in [pg for pg in contexto.pages if not pg.is_closed()]:
                            aplicar_tamanho(aberta)
                        transmissao["sujo"] = True
                    elif operacao == "abrir":
                        pagina.goto(_url_http(parametros[0]), wait_until="domcontentloaded", timeout=20000)
                    elif operacao in {"voltar", "avancar"}:
                        # Buscas e logins passam por páginas que redirecionam
                        # na hora (Wikipédia: index.php?search= -> resultados).
                        # Voltar uma vez cai nessa página, ela manda de novo
                        # para onde estávamos e parece que nada mudou. Como o
                        # Chrome, pula essas entradas: vai direto para a última
                        # página que não redireciona sozinha.
                        url_antes = pagina.url
                        _navegar_historico(contexto, pagina, -1 if operacao == "voltar" else 1)
                    elif operacao == "recarregar":
                        pagina.reload(wait_until="domcontentloaded", timeout=15000)
                    elif operacao == "aguardar":
                        pagina.wait_for_timeout(max(500, min(5000, int(float(parametros[0]) * 1000))))
                    elif operacao == "mover":
                        x, y = float(parametros[0]), float(parametros[1])
                        pagina.mouse.move(x, y)
                        if origem == "agente":
                            cursor_emily = {"x": x, "y": y}
                    elif operacao == "cursor":
                        x, y = float(parametros[0]), float(parametros[1])
                    elif operacao == "clicar":
                        x, y, botao = parametros
                        x, y = float(x), float(y)
                        if not 0 <= x < largura_viewport or not 0 <= y < altura_viewport:
                            raise ValueError("Clique fora da área atual; veja a página novamente.")
                        url_antes = pagina.url
                        alvo_antes = _alvo_do_ponto(pagina, x, y)
                        nova_aba = pagina.evaluate(
                            "([x,y]) => document.elementFromPoint(x,y)?.closest('a')?.target === '_blank'",
                            [x, y],
                        ) if botao == "left" else False
                        if origem == "agente":
                            cursor_emily = {"x": x, "y": y}
                            sequencia_clique += 1
                        if nova_aba:
                            with pagina.expect_popup(timeout=8000) as popup:
                                pagina.mouse.click(x, y, button=botao)
                            pagina = popup.value
                        else:
                            id_antes = id_upload
                            pagina.mouse.click(x, y, button=botao)
                            if botao == "left" and pagina.evaluate(
                                "([x,y]) => { const e = document.elementFromPoint(x,y);"
                                " const i = e && (e.closest('input[type=file]') ||"
                                " (e.closest('label') && e.closest('label').control));"
                                " return !!(i && i.type === 'file'); }",
                                [x, y],
                            ):
                                # O evento do seletor chega depois do clique; no Windows
                                # demora mais, então espera ele antes de responder.
                                limite = time.monotonic() + 2.0
                                while id_upload == id_antes and time.monotonic() < limite:
                                    pagina.wait_for_timeout(50)
                    elif operacao == "pressionar":
                        x, y, botao = parametros
                        pagina.mouse.move(float(x), float(y))
                        pagina.mouse.down(button=botao)
                    elif operacao == "soltar":
                        x, y, botao = parametros
                        pagina.mouse.move(float(x), float(y))
                        nova_aba = pagina.evaluate(
                            "([x,y]) => document.elementFromPoint(x,y)?.closest('a')?.target === '_blank'",
                            [float(x), float(y)],
                        ) if botao == "left" else False
                        if nova_aba:
                            with pagina.expect_popup(timeout=8000) as popup:
                                pagina.mouse.up(button=botao)
                            pagina = popup.value
                        else:
                            pagina.mouse.up(button=botao)
                    elif operacao == "rolar":
                        pagina.mouse.wheel(float(parametros[0]), float(parametros[1]))
                    elif operacao == "tecla":
                        pagina.keyboard.press(parametros[0])
                    elif operacao == "texto":
                        pagina.keyboard.insert_text(parametros[0])
                    elif operacao == "clicar_texto":
                        alvo = _localizar_texto_visivel(pagina, str(parametros[0]))
                        url_antes = pagina.url
                        corpo_antes = pagina.evaluate("() => (document.body?.innerText || '').slice(0,14000)")
                        assinatura_antes = alvo.evaluate(
                            "e => (e.closest('a,button,[role=button],.cursor-pointer') || e).outerHTML.slice(0,1200)")
                        acerto = _preparar_clique(pagina, alvo)
                        if origem == "agente":
                            cursor_emily = {"x": acerto["x"], "y": acerto["y"]}
                            sequencia_clique += 1
                        nova_aba = alvo.evaluate("e => e.closest('a')?.target === '_blank'")
                        if nova_aba:
                            with pagina.expect_popup(timeout=8000) as popup:
                                _clicar_acertado(pagina, alvo, acerto)
                            pagina = popup.value
                        else:
                            _clicar_acertado(pagina, alvo, acerto)
                    elif operacao == "preencher":
                        seletor, valor = parametros
                        _preencher(pagina, _campo_do_seletor(pagina, seletor), str(valor))
                    elif operacao == "snapshot":
                        mapa_elementos = pagina.evaluate(JS_SNAPSHOT, 200)
                    elif operacao == "clicar_ref":
                        alvo = _elemento_da_ref(pagina, int(parametros[0]))
                        url_antes = pagina.url
                        corpo_antes = pagina.evaluate("() => (document.body?.innerText || '').slice(0,14000)")
                        acerto = _preparar_clique(pagina, alvo)
                        if origem == "agente":
                            cursor_emily = {"x": acerto["x"], "y": acerto["y"]}
                            sequencia_clique += 1
                        nova_aba = alvo.evaluate("e => e.closest('a')?.target === '_blank'")
                        if nova_aba:
                            with pagina.expect_popup(timeout=8000) as popup:
                                _clicar_acertado(pagina, alvo, acerto)
                            pagina = popup.value
                        else:
                            _clicar_acertado(pagina, alvo, acerto)
                    elif operacao == "preencher_ref":
                        ref, valor = parametros
                        campo = _elemento_da_ref(pagina, int(ref))
                        _preencher(pagina, campo, str(valor))
                    elif operacao == "enviar_arquivos":
                        caminhos = [str(c) for c in parametros[0]]
                        seletor = str(parametros[1]) if len(parametros) > 1 and parametros[1] else ""
                        if not caminhos:
                            raise ValueError("Nenhum arquivo escolhido.")
                        if seletor_arquivo is not None and not seletor:
                            escolhido, seletor_arquivo = seletor_arquivo, None
                            escolhido.set_files(caminhos, timeout=15000)
                        elif seletor:
                            seletor_arquivo = None
                            pagina.locator(seletor).first.set_input_files(caminhos, timeout=15000)
                        else:
                            raise ValueError("A página não está pedindo arquivo. Clique primeiro no botão de enviar arquivo dela.")
                    elif operacao == "cancelar_upload":
                        seletor_arquivo = None
                    elif operacao in SOMENTE_LEITURA:
                        pass
                    else:
                        raise ValueError("Ação desconhecida no navegador interno.")
                    processar_downloads()
                    if origem == "agente" and operacao not in SOMENTE_LEITURA:
                        ultimo_agente = time.monotonic()
                    if operacao in {"clicar", "soltar", "clicar_texto", "clicar_ref"} and origem != "usuario":
                        # Sites com SPA, redirects e target=_blank trocam a
                        # página um pouco depois do evento de clique.
                        # Para o Vitor a transmissão já mostra a mudança; esperar
                        # aqui só atrasaria o próximo clique ou tecla.
                        _esperar_estabilidade(pagina)
                        processar_downloads()
                    # Um link target=_blank abre uma página no mesmo contexto.
                    abertas = [p for p in contexto.pages if not p.is_closed()]
                    if abertas and pagina not in abertas:
                        pagina = abertas[-1]
                    elif (len(abertas) > quantidade_antes
                          and operacao not in {"nova_aba", "trocar_aba", "fechar_aba"}):
                        pagina = abertas[-1]
                    if (pagina.viewport_size != {"width": largura_viewport, "height": altura_viewport}
                            or (escala_viewport > 1.01 and pagina not in metricas)):
                        aplicar_tamanho(pagina)
                    abas_conhecidas = len([p for p in contexto.pages if not p.is_closed()])
                    sincronizar_transmissao()
                    capturar_quadro_nitido()
                    resultado = {"ok": True, "url": pagina.url, "titulo": pagina.title(),
                                 "ultimo_download": ultimo_download,
                                 "largura": largura_viewport, "altura": altura_viewport}
                    if seletor_arquivo is not None:
                        try:
                            multiplo = seletor_arquivo.is_multiple()
                        except Exception:
                            multiplo = False
                        resultado["upload_pendente"] = {"id": id_upload, "multiplo": multiplo,
                                                        "origem": origem_seletor}
                    if operacao in {"mover", "cursor"} and origem == "usuario":
                        try:
                            resultado["cursor"] = pagina.evaluate(JS_CURSOR, [x, y])
                        except Exception:
                            resultado["cursor"] = "default"
                    if operacao == "clicar":
                        alvo_depois = _alvo_do_ponto(pagina, x, y)
                        resultado["alvo"] = (alvo_antes.get("texto") or alvo_antes.get("tag")
                                             or "área vazia")[:120]
                        resultado["mudou"] = bool(
                            nova_aba or url_antes != pagina.url
                            or alvo_antes.get("html") != alvo_depois.get("html")
                            or alvo_antes.get("corpo") != alvo_depois.get("corpo"))
                    elif operacao == "clicar_texto":
                        resultado["alvo"] = str(parametros[0])[:120]
                        try:
                            assinatura_depois = alvo.evaluate(
                                "e => (e.closest('a,button,[role=button],.cursor-pointer') || e).outerHTML.slice(0,1200)",
                                timeout=1000)
                        except Exception:
                            assinatura_depois = "alvo removido da página"
                        corpo_depois = pagina.evaluate("() => (document.body?.innerText || '').slice(0,14000)")
                        resultado["mudou"] = bool(
                            nova_aba or url_antes != pagina.url
                            or assinatura_antes != assinatura_depois
                            or corpo_antes != corpo_depois)
                    if operacao in {"voltar", "avancar"}:
                        resultado["mudou"] = pagina.url != url_antes
                        if not resultado["mudou"]:
                            resultado["alvo"] = ("não há página " + ("anterior" if operacao == "voltar" else "seguinte")
                                                 + " no histórico desta aba")
                    if operacao == "snapshot":
                        resultado["url"] = pagina.url
                        resultado["titulo"] = pagina.title()
                        resultado["elementos"] = mapa_elementos.get("elementos", [])
                        resultado["geracao"] = mapa_elementos.get("geracao")
                    elif operacao == "clicar_ref":
                        resultado["ref"] = int(parametros[0])
                        resultado["alvo"] = acerto.get("nome", "")[:120]
                        try:
                            corpo_depois = pagina.evaluate("() => (document.body?.innerText || '').slice(0,14000)")
                        except Exception:
                            corpo_depois = ""
                        resultado["mudou"] = bool(nova_aba or url_antes != pagina.url or corpo_antes != corpo_depois)
                    if operacao in {"estado", "abas", "info"}:
                        resultado["abas"] = [
                            resumo_aba(i, aba) for i, aba in enumerate(
                                p for p in contexto.pages if not p.is_closed())
                        ]
                    if operacao in {"estado", "info"}:
                        if operacao == "estado":
                            # Em pixels CSS: as coordenadas que a Emily lê batem com as do clique.
                            imagem = pagina.screenshot(type="jpeg", quality=80, timeout=10000, scale="css")
                            resultado["imagem"] = base64.b64encode(imagem).decode("ascii")
                        resultado["largura"] = largura_viewport
                        resultado["altura"] = altura_viewport
                        resultado["cursor_emily"] = cursor_emily
                        resultado["sequencia_clique"] = sequencia_clique
                        resultado["downloads"] = lista_downloads()
                        resultado["escala"] = escala_viewport
                        resultado["agente_ha"] = (round(time.monotonic() - ultimo_agente, 1)
                                                  if ultimo_agente else None)
                        try:
                            resultado["carregando"] = pagina.evaluate("document.readyState") != "complete"
                        except Exception:
                            resultado["carregando"] = True
                        resultado["token_fluxo"] = TOKEN_FLUXO
                        with _condicao:
                            resultado["usuario_ativo"] = _usuario_ativo
                    elif operacao == "ler":
                        if pagina.url != "about:blank":
                            try:
                                if pagina.url.startswith("https://www.bing.com/search"):
                                    pagina.wait_for_function(
                                        "() => (document.querySelector('#b_results')?.innerText || '').length > 100",
                                        timeout=5000,
                                    )
                                else:
                                    pagina.wait_for_function(
                                        "() => (document.body?.innerText || '').trim().length > 20",
                                        timeout=4500,
                                    )
                            except Exception:
                                pass
                        resultado["texto"] = pagina.locator("body").inner_text(timeout=8000)[:30000]
                    if not futuro.done():
                        futuro.set_result(resultado)
                except Exception as exc:
                    if not futuro.done():
                        futuro.set_result({"ok": False, "erro": str(exc)[:500]})
    except Exception as exc:
        erro_inicio = str(exc)[:500]
        print(f"[NAVEGADOR] Não consegui iniciar o Chromium: {str(exc)[:16000]}")
    finally:
        if erro_inicio:
            with _condicao:
                _falha_inicio = (time.monotonic(), erro_inicio)
                while True:
                    try:
                        _, _, futuro, _ = _fila.get_nowait()
                    except queue.Empty:
                        break
                    if not futuro.done():
                        futuro.set_result({"ok": False, "erro": erro_inicio})
                _thread = None
        if contexto:
            try:
                contexto.close()
            except Exception:
                pass


_url_conhecida = ""


def url_atual() -> str:
    """Última URL que o navegador interno informou (sem acordar o Chromium)."""
    return _url_conhecida


def comando(operacao: str, *parametros, timeout: float = 30,
            origem: str = "agente") -> dict:
    global _thread, _revisao_usuario
    with _condicao:
        quando_falhou, erro_inicio = _falha_inicio
        if erro_inicio and time.monotonic() - quando_falhou < 5:
            return {"ok": False, "erro": erro_inicio}
        revisao_ao_pedir = _revisao_usuario
        while origem == "agente" and _usuario_ativo and not _encerrando:
            _condicao.wait()
        if _encerrando:
            return {"ok": False, "erro": "A Emily está encerrando."}
        if _limpando:
            return {"ok": False, "erro": "Limpando os dados do navegador. Tente de novo em instantes."}
        if (origem == "agente" and revisao_ao_pedir != _revisao_usuario
                and operacao not in SOMENTE_LEITURA):
            return {"ok": False, "erro": (
                "Você mudou a página enquanto eu aguardava. Vou olhar o estado "
                "atual antes de agir, para não clicar no lugar errado.")}
        if origem == "usuario" and operacao not in SOMENTE_LEITURA | {"cursor", "cancelar_upload"}:
            _revisao_usuario += 1
        futuro: Future = Future()
        _fila.put((operacao, parametros, futuro, origem))
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_trabalhar, name="emily-browser", daemon=True)
            _thread.start()
    global _url_conhecida
    try:
        resultado = futuro.result(timeout=timeout)
    except TimeoutError:
        futuro.cancel()
        return {"ok": False, "erro": "O navegador demorou demais para responder."}
    if isinstance(resultado, dict) and resultado.get("url"):
        _url_conhecida = str(resultado["url"])
    return resultado


def ler() -> dict:
    return comando("ler")


def abrir(url: str, *, origem: str = "agente") -> dict:
    return comando("abrir", url, origem=origem)


# O que cada opção de limpeza apaga, relativo ao perfil do Chromium. Só nomes
# conhecidos do Chromium; nada fora da pasta do perfil é tocado.
DADOS_LIMPAVEIS = {
    "historico": ("Default/History", "Default/History-journal", "Default/Visited Links",
                  "Default/Top Sites", "Default/Top Sites-journal", "Default/Shortcuts",
                  "Default/Shortcuts-journal", "Default/Favicons", "Default/Favicons-journal",
                  "Default/Sessions", "Default/Sessions_Encrypted", "Default/DIPS", "Default/DIPS-wal"),
    "cookies": ("Default/Network/Cookies", "Default/Network/Cookies-journal",
                "Default/Network/Trust Tokens", "Default/Network/Trust Tokens-journal",
                "Default/Local Storage", "Default/Session Storage", "Default/IndexedDB",
                "Default/Service Worker", "Default/WebStorage", "Default/File System",
                "Default/Shared Dictionary", "Default/blob_storage"),
    "cache": ("Default/Cache", "Default/Code Cache", "Default/GPUCache",
              "Default/DawnGraphiteCache", "Default/DawnWebGPUCache",
              "ShaderCache", "GrShaderCache", "GraphiteDawnCache"),
    "senhas": ("Default/Login Data", "Default/Login Data-journal",
               "Default/Login Data For Account", "Default/Login Data For Account-journal",
               "Default/Web Data", "Default/Web Data-journal",
               "Default/Account Web Data", "Default/Account Web Data-journal"),
}


def pasta_perfil() -> Path:
    base = Path(pasta_dados()) if os.name == "nt" else Path.home() / ".local/share/emily"
    return base / "navegador-interno"


def _tamanho(caminho: Path) -> int:
    if caminho.is_file():
        return caminho.stat().st_size
    total = 0
    for raiz, _, arquivos in os.walk(caminho):
        for nome in arquivos:
            try:
                total += os.path.getsize(os.path.join(raiz, nome))
            except OSError:
                pass
    return total


def dados_estado() -> dict:
    perfil = pasta_perfil()
    tamanhos = {}
    for grupo, relativos in DADOS_LIMPAVEIS.items():
        total = 0
        for rel in relativos:
            alvo = perfil / rel
            try:
                if alvo.exists():
                    total += _tamanho(alvo)
            except OSError:
                pass
        tamanhos[grupo] = total
    with _condicao:
        aberto = bool(_thread and _thread.is_alive())
    return {"ok": True, "tamanhos": tamanhos, "aberto": aberto}


def limpar_dados(grupos) -> dict:
    """Fecha o Chromium (ele tranca esses arquivos), apaga o que foi pedido e
    deixa o navegador reabrir sozinho na próxima ação."""
    global _thread, _limpando
    grupos = [g for g in (grupos or []) if g in DADOS_LIMPAVEIS]
    if not grupos:
        return {"ok": False, "erro": "Escolha o que limpar."}
    with _condicao:
        if _encerrando or _limpando:
            return {"ok": False, "erro": "O navegador está ocupado agora."}
        _limpando = True
        thread = _thread
        futuro: Future | None = None
        if thread and thread.is_alive():
            futuro = Future()
            _fila.put(("fechar", (), futuro, "sistema"))
    try:
        if futuro is not None:
            try:
                futuro.result(timeout=8)
                thread.join(timeout=8)
            except TimeoutError:
                pass
            if thread.is_alive():
                return {"ok": False, "erro": "O navegador não fechou a tempo. Tente de novo."}
        with _condicao:
            if _thread is thread:
                _thread = None
        perfil = pasta_perfil()
        liberado, falhas = 0, []
        for grupo in grupos:
            for rel in DADOS_LIMPAVEIS[grupo]:
                alvo = perfil / rel
                if not alvo.exists():
                    continue
                try:
                    tamanho = _tamanho(alvo)
                    if alvo.is_dir():
                        shutil.rmtree(alvo)
                    else:
                        alvo.unlink()
                    liberado += tamanho
                except OSError:
                    falhas.append(rel)
        return {"ok": not falhas, "liberado": liberado, "falhas": falhas[:5],
                **({"erro": "Alguns arquivos estavam em uso e ficaram."} if falhas else {})}
    finally:
        with _condicao:
            _limpando = False
            _condicao.notify_all()


def encerrar() -> None:
    """Fecha o Chromium ao sair de verdade da Emily."""
    global _thread, _encerrando
    with _condicao:
        _encerrando = True
        _condicao.notify_all()
        thread = _thread
        if not thread or not thread.is_alive():
            return
        futuro: Future = Future()
        _fila.put(("fechar", (), futuro, "sistema"))
    try:
        futuro.result(timeout=5)
        thread.join(timeout=5)
    except TimeoutError:
        pass
    with _condicao:
        if _thread is thread and not thread.is_alive():
            _thread = None
