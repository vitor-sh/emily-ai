/**
 * poderes.js — recursos avançados da extensão Emily (carregado por importScripts
 * no background.js, então divide o escopo global com ele).
 *
 * - chrome.debugger SOB DEMANDA: cliques, digitação e teclas de verdade (eventos
 *   confiáveis, que site nenhum distingue de gente), anexo em <input type=file> e
 *   gravação da rede. O Chrome mostra a barra "está depurando este navegador"
 *   enquanto fica anexado, então a Emily anexa só na hora e solta sozinha depois
 *   de DEBUGGER_OCIOSO_MS sem uso (exceto enquanto grava a rede).
 * - Elementos numerados (set-of-marks, à la browser-use): cada coisa clicável
 *   visível ganha um número e pode ser desenhada por cima da página.
 * - Análise de segurança da página, downloads em lote, status de downloads e
 *   download de blob:/data:.
 *
 * Usa de background.js: abaAlvo, paginaRestrita, mensagemPaginaRestrita,
 * downloadsDaEmily, downloadsCarregados, persistirDownloadsEmily.
 */

const DEBUGGER_VERSAO = "1.3";
const DEBUGGER_OCIOSO_MS = 15000;
const MAX_REQ_REDE = 400;
const MAX_BLOB_BYTES = 40 * 1024 * 1024;
const sessoesDebugger = new Map();   // tabId -> { timer, gravandoRede }
const redePorAba = new Map();        // tabId -> Map(requestId -> registro)

const esperarMs = (ms) => new Promise(r => setTimeout(r, ms));

// ─── chrome.debugger sob demanda ─────────────────────────────────────────────

function agendarSoltura(tabId) {
  const s = sessoesDebugger.get(tabId);
  if (!s) return;
  clearTimeout(s.timer);
  s.timer = null;
  if (s.gravandoRede) return;
  s.timer = setTimeout(() => { soltarDebugger(tabId); }, DEBUGGER_OCIOSO_MS);
}

async function anexarDebugger(tabId) {
  let s = sessoesDebugger.get(tabId);
  if (!s) {
    try {
      await chrome.debugger.attach({ tabId }, DEBUGGER_VERSAO);
    } catch (e) {
      const msg = String(e?.message || e);
      if (!/already attached/i.test(msg)) {
        throw new Error("Não consegui assumir o controle real da aba: " + msg);
      }
    }
    s = { timer: null, gravandoRede: false };
    sessoesDebugger.set(tabId, s);
  }
  agendarSoltura(tabId);
  return s;
}

async function soltarDebugger(tabId) {
  const s = sessoesDebugger.get(tabId);
  if (s) clearTimeout(s.timer);
  sessoesDebugger.delete(tabId);
  try { await chrome.debugger.detach({ tabId }); } catch (_) { /* já solto */ }
}

async function cdp(tabId, metodo, params = {}) {
  await anexarDebugger(tabId);
  return chrome.debugger.sendCommand({ tabId }, metodo, params);
}

chrome.debugger.onDetach.addListener((fonte) => {
  if (fonte?.tabId == null) return;
  const s = sessoesDebugger.get(fonte.tabId);
  if (s) clearTimeout(s.timer);
  sessoesDebugger.delete(fonte.tabId);
});

chrome.debugger.onEvent.addListener((fonte, metodo, p) => {
  const tabId = fonte?.tabId;
  const mapa = redePorAba.get(tabId);
  if (!mapa || !sessoesDebugger.get(tabId)?.gravandoRede || !p) return;
  if (metodo === "Network.requestWillBeSent") {
    if (mapa.size >= MAX_REQ_REDE && !mapa.has(p.requestId)) {
      mapa.delete(mapa.keys().next().value);
    }
    mapa.set(p.requestId, {
      id: p.requestId,
      url: String(p.request?.url || "").slice(0, 500),
      metodo: p.request?.method || "",
      tipo: p.type || "",
      status: null, mime: "", bytes: 0, erro: "",
    });
  } else if (metodo === "Network.responseReceived") {
    const r = mapa.get(p.requestId);
    if (r) { r.status = p.response?.status ?? null; r.mime = p.response?.mimeType || ""; }
  } else if (metodo === "Network.loadingFinished") {
    const r = mapa.get(p.requestId);
    if (r) r.bytes = p.encodedDataLength || 0;
  } else if (metodo === "Network.loadingFailed") {
    const r = mapa.get(p.requestId);
    if (r) r.erro = p.errorText || "falhou";
  }
});

chrome.tabs.onRemoved.addListener((tabId) => {
  const s = sessoesDebugger.get(tabId);
  if (s) clearTimeout(s.timer);
  sessoesDebugger.delete(tabId);
  redePorAba.delete(tabId);
});

async function abaDoComando(comando) {
  const tabs = await abaAlvo(comando);
  if (!tabs.length) throw new Error("Nenhuma aba ativa");
  const tab = tabs[0];
  if (paginaRestrita(tab)) throw new Error(mensagemPaginaRestrita(tab));
  return tab;
}

// ─── Funções injetadas na página (precisam ser autocontidas) ─────────────────

function marcarElementosPagina(desenhar, limite) {
  const ATR = "data-emily-marca";
  const roots = [document];
  for (let i = 0; i < roots.length; i++) {
    for (const no of roots[i].querySelectorAll("*")) {
      if (no.shadowRoot && !roots.includes(no.shadowRoot)) roots.push(no.shadowRoot);
    }
  }
  for (const r of roots) r.querySelectorAll("[" + ATR + "]").forEach(e => e.removeAttribute(ATR));
  document.getElementById("__emily_marcas__")?.remove();
  const seletor = 'a[href],button,input:not([type=hidden]),select,textarea,summary,'
    + '[role=button],[role=link],[role=checkbox],[role=radio],[role=tab],[role=menuitem],'
    + '[role=option],[role=switch],[role=combobox],[role=textbox],[contenteditable=""],'
    + '[contenteditable=true],[onclick],[tabindex]:not([tabindex="-1"])';
  const vw = innerWidth, vh = innerHeight;
  const itens = [];
  const vistos = new Set();
  fora: for (const root of roots) {
    for (const el of root.querySelectorAll(seletor)) {
      if (vistos.has(el)) continue;
      vistos.add(el);
      if (el.disabled) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 3 || r.height < 3) continue;
      if (r.bottom < 0 || r.right < 0 || r.top > vh || r.left > vw) continue;
      const st = getComputedStyle(el);
      if (st.visibility === "hidden" || st.display === "none" || Number(st.opacity) === 0) continue;
      const cx = Math.min(vw - 1, Math.max(0, r.left + r.width / 2));
      const cy = Math.min(vh - 1, Math.max(0, r.top + r.height / 2));
      const raiz = el.getRootNode();
      const topo = (raiz.elementFromPoint ? raiz.elementFromPoint(cx, cy) : null) || document.elementFromPoint(cx, cy);
      if (topo && topo !== el && !el.contains(topo) && !topo.contains(el)) continue; // coberto
      const n = itens.length + 1;
      el.setAttribute(ATR, String(n));
      const texto = String(el.innerText || el.value || "").trim().replace(/\s+/g, " ").slice(0, 80);
      const rotulo = String(el.getAttribute("aria-label") || el.getAttribute("placeholder")
        || el.getAttribute("title") || el.getAttribute("alt")
        || (el.labels && el.labels[0] ? el.labels[0].innerText : "") || "").trim().slice(0, 80);
      itens.push({
        n, tag: el.tagName.toLowerCase(),
        tipo: String(el.getAttribute("type") || el.getAttribute("role") || ""),
        texto, rotulo,
        href: el.href ? String(el.href).slice(0, 200) : "",
        x: Math.round(cx), y: Math.round(cy), w: Math.round(r.width), h: Math.round(r.height),
      });
      if (itens.length >= limite) break fora;
    }
  }
  if (desenhar) {
    const camada = document.createElement("div");
    camada.id = "__emily_marcas__";
    camada.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:2147483647";
    for (const it of itens) {
      const b = document.createElement("div");
      b.style.cssText = `position:fixed;left:${it.x - it.w / 2}px;top:${it.y - it.h / 2}px;`
        + `width:${it.w}px;height:${it.h}px;outline:2px solid #e0457b;`;
      const t = document.createElement("span");
      t.textContent = String(it.n);
      t.style.cssText = "position:absolute;left:-2px;top:-16px;background:#e0457b;color:#fff;"
        + "font:bold 11px sans-serif;padding:0 3px;border-radius:3px";
      b.appendChild(t);
      camada.appendChild(b);
    }
    document.documentElement.appendChild(camada);
    setTimeout(() => camada.remove(), 20000);
  }
  return { url: location.href, titulo: document.title, largura: vw, altura: vh, itens };
}

function centroDoAlvo(seletor, marca) {
  const roots = [document];
  for (let i = 0; i < roots.length; i++) {
    for (const no of roots[i].querySelectorAll("*")) {
      if (no.shadowRoot && !roots.includes(no.shadowRoot)) roots.push(no.shadowRoot);
    }
  }
  const q = marca != null ? `[data-emily-marca="${Number(marca)}"]` : seletor;
  if (!q) return { erro: "informe marca, seletor ou x/y" };
  let el = null;
  for (const r of roots) {
    try { el = r.querySelector(q); } catch (_) { return { erro: "seletor inválido: " + q }; }
    if (el) break;
  }
  if (!el) {
    return { erro: marca != null
      ? `a marca ${marca} não existe mais; liste os elementos de novo`
      : "elemento não encontrado: " + q };
  }
  el.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
  const r = el.getBoundingClientRect();
  return {
    x: r.left + r.width / 2, y: r.top + r.height / 2,
    tag: el.tagName.toLowerCase(),
    texto: String(el.innerText || el.value || el.getAttribute("aria-label") || "").trim().slice(0, 60),
  };
}

function limparMarcasPagina() {
  document.getElementById("__emily_marcas__")?.remove();
  return true;
}

function analisarSegurancaPagina() {
  const host = location.hostname;
  const doms = new Set();
  for (const s of document.scripts) {
    if (!s.src) continue;
    try { const u = new URL(s.src); if (u.hostname !== host) doms.add(u.hostname); } catch (_) {}
  }
  const formularios = [...document.forms].slice(0, 20).map(f => {
    let destino = "";
    try { destino = new URL(f.getAttribute("action") || location.href, location.href).href; } catch (_) {}
    let u = null;
    try { u = destino ? new URL(destino) : null; } catch (_) {}
    return {
      destino: destino.slice(0, 200),
      outro_dominio: !!u && u.hostname !== host,
      inseguro: !!u && u.protocol === "http:",
      senha: !!f.querySelector("input[type=password]"),
    };
  });
  const iframes = [...document.querySelectorAll("iframe")];
  const ocultos = iframes.filter(i => {
    const r = i.getBoundingClientRect();
    const st = getComputedStyle(i);
    return r.width < 2 || r.height < 2 || st.visibility === "hidden" || st.display === "none";
  }).length;
  const misto = document.querySelectorAll(
    "img[src^='http:'],script[src^='http:'],iframe[src^='http:'],link[href^='http:']").length;
  const texto = String(document.body?.innerText || "").slice(0, 20000).toLowerCase();
  const iscas = ["verifique sua conta", "conta suspensa", "confirme seus dados", "sua senha expirou",
    "verify your account", "account suspended", "update your payment", "seed phrase",
    "frase de recuperação", "ganhou um prêmio", "you have won", "pix premiado"]
    .filter(t => texto.includes(t));
  return {
    url: location.href, titulo: document.title, protocolo: location.protocol,
    scripts_externos: [...doms].slice(0, 40), total_dominios_scripts: doms.size,
    formularios, campos_senha: document.querySelectorAll("input[type=password]").length,
    iframes: iframes.length, iframes_ocultos: ocultos, conteudo_misto: misto,
    meta_refresh: !!document.querySelector("meta[http-equiv='refresh' i]"),
    frases_isca: iscas,
  };
}

// ─── Teclas ──────────────────────────────────────────────────────────────────

const TECLAS_ESPECIAIS = {
  enter: ["Enter", "Enter", 13, "\r"], tab: ["Tab", "Tab", 9], escape: ["Escape", "Escape", 27],
  esc: ["Escape", "Escape", 27], backspace: ["Backspace", "Backspace", 8],
  delete: ["Delete", "Delete", 46], space: [" ", "Space", 32, " "], espaco: [" ", "Space", 32, " "],
  arrowup: ["ArrowUp", "ArrowUp", 38], arrowdown: ["ArrowDown", "ArrowDown", 40],
  arrowleft: ["ArrowLeft", "ArrowLeft", 37], arrowright: ["ArrowRight", "ArrowRight", 39],
  cima: ["ArrowUp", "ArrowUp", 38], baixo: ["ArrowDown", "ArrowDown", 40],
  esquerda: ["ArrowLeft", "ArrowLeft", 37], direita: ["ArrowRight", "ArrowRight", 39],
  home: ["Home", "Home", 36], end: ["End", "End", 35],
  pageup: ["PageUp", "PageUp", 33], pagedown: ["PageDown", "PageDown", 34],
};
const MODIFICADORES = { alt: 1, ctrl: 2, control: 2, meta: 4, super: 4, shift: 8 };

function interpretarTecla(texto) {
  const partes = String(texto || "").split("+").map(p => p.trim()).filter(Boolean);
  if (!partes.length) return null;
  let modificadores = 0;
  for (const p of partes.slice(0, -1)) {
    const m = MODIFICADORES[p.toLowerCase()];
    if (!m) return null;
    modificadores |= m;
  }
  const base = partes[partes.length - 1];
  const especial = TECLAS_ESPECIAIS[base.toLowerCase()];
  if (especial) {
    const [key, code, vk, text] = especial;
    return { key, code, vk, text: modificadores ? "" : (text || ""), modificadores };
  }
  if (/^f([1-9]|1[0-2])$/i.test(base)) {
    const n = Number(base.slice(1));
    return { key: "F" + n, code: "F" + n, vk: 111 + n, text: "", modificadores };
  }
  if (base.length === 1) {
    const ch = base;
    const up = ch.toUpperCase();
    const code = /[a-z]/i.test(ch) ? "Key" + up : /[0-9]/.test(ch) ? "Digit" + ch : "";
    const vk = /[a-z0-9]/i.test(ch) ? up.charCodeAt(0) : 0;
    const key = (modificadores & 8) ? up : ch;
    return { key, code, vk, text: (modificadores & ~8) ? "" : key, modificadores };
  }
  return null;
}

async function enviarTecla(tabId, t) {
  const comum = { modifiers: t.modificadores, key: t.key, code: t.code,
    windowsVirtualKeyCode: t.vk, nativeVirtualKeyCode: t.vk };
  await cdp(tabId, "Input.dispatchKeyEvent",
    { type: t.text ? "keyDown" : "rawKeyDown", ...comum, ...(t.text ? { text: t.text, unmodifiedText: t.text } : {}) });
  await cdp(tabId, "Input.dispatchKeyEvent", { type: "keyUp", ...comum });
}

// ─── Ações ───────────────────────────────────────────────────────────────────

async function resolverPonto(tab, comando) {
  if (typeof comando.x === "number" && typeof comando.y === "number") {
    return { x: comando.x, y: comando.y, tag: "", texto: "" };
  }
  const [res] = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: centroDoAlvo,
    args: [comando.seletor || null, comando.marca ?? null],
  });
  const info = res?.result || { erro: "sem resposta da página" };
  if (info.erro) throw new Error(info.erro);
  return info;
}

async function cliqueReal(tabId, x, y, botao = "left", cliques = 1) {
  const mascara = { left: 1, right: 2, middle: 4 }[botao] || 1;
  await cdp(tabId, "Input.dispatchMouseEvent", { type: "mouseMoved", x, y });
  for (let i = 1; i <= cliques; i++) {
    await cdp(tabId, "Input.dispatchMouseEvent",
      { type: "mousePressed", x, y, button: botao, buttons: mascara, clickCount: i });
    await cdp(tabId, "Input.dispatchMouseEvent",
      { type: "mouseReleased", x, y, button: botao, buttons: 0, clickCount: i });
  }
}

const PODERES = {
  async elementos_numerados(comando) {
    const tab = await abaDoComando(comando);
    const limite = Math.max(5, Math.min(300, Number(comando.limite) || 120));
    const [res] = await chrome.scripting.executeScript({
      target: { tabId: tab.id }, func: marcarElementosPagina,
      args: [comando.desenhar !== false, limite],
    });
    if (!res?.result) return { tipo: "erro", mensagem: "a página não respondeu" };
    return { tipo: "ok", tab_id: tab.id, ...res.result };
  },

  async limpar_marcas(comando) {
    const tab = await abaDoComando(comando);
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: limparMarcasPagina });
    return { tipo: "ok" };
  },

  async cdp_clicar(comando) {
    const tab = await abaDoComando(comando);
    const alvo = await resolverPonto(tab, comando);
    const botao = comando.botao === "direito" ? "right" : comando.botao === "meio" ? "middle" : "left";
    const cliques = Math.max(1, Math.min(3, Number(comando.cliques) || 1));
    await cliqueReal(tab.id, alvo.x, alvo.y, botao, cliques);
    return { tipo: "ok", x: Math.round(alvo.x), y: Math.round(alvo.y), alvo: alvo.texto || "", tag: alvo.tag || "" };
  },

  async cdp_digitar(comando) {
    const tab = await abaDoComando(comando);
    const texto = String(comando.texto ?? "");
    if (texto.length > 20000) return { tipo: "erro", mensagem: "texto grande demais (máx. 20000)" };
    let alvo = null;
    if (comando.marca != null || comando.seletor || typeof comando.x === "number") {
      alvo = await resolverPonto(tab, comando);
      await cliqueReal(tab.id, alvo.x, alvo.y);
      await esperarMs(80);
    }
    if (comando.limpar) {
      await enviarTecla(tab.id, interpretarTecla("Ctrl+a"));
      await enviarTecla(tab.id, interpretarTecla("Backspace"));
    }
    if (texto) await cdp(tab.id, "Input.insertText", { text: texto });
    if (comando.enviar) await enviarTecla(tab.id, interpretarTecla("Enter"));
    return { tipo: "ok", caracteres: texto.length, alvo: alvo?.texto || "" };
  },

  async cdp_tecla(comando) {
    const tab = await abaDoComando(comando);
    const t = interpretarTecla(comando.tecla);
    if (!t) return { tipo: "erro", mensagem: "tecla não reconhecida: " + comando.tecla };
    const vezes = Math.max(1, Math.min(20, Number(comando.vezes) || 1));
    for (let i = 0; i < vezes; i++) await enviarTecla(tab.id, t);
    return { tipo: "ok", tecla: comando.tecla, vezes };
  },

  async cdp_anexar_arquivo(comando) {
    const tab = await abaDoComando(comando);
    const caminhos = (Array.isArray(comando.caminhos) ? comando.caminhos : [])
      .filter(c => typeof c === "string" && c.startsWith("/"));
    if (!caminhos.length) return { tipo: "erro", mensagem: "nenhum caminho absoluto de arquivo" };
    const candidatos = [];
    if (comando.marca != null) candidatos.push(`[data-emily-marca="${Number(comando.marca)}"]`);
    if (comando.seletor) candidatos.push(String(comando.seletor));
    candidatos.push("input[type=file]");
    const { root } = await cdp(tab.id, "DOM.getDocument", { depth: 0 });
    for (const seletor of candidatos) {
      let nodeId = 0;
      try { ({ nodeId } = await cdp(tab.id, "DOM.querySelector", { nodeId: root.nodeId, selector: seletor })); }
      catch (_) { continue; }
      if (!nodeId) continue;
      const { node } = await cdp(tab.id, "DOM.describeNode", { nodeId });
      const attrs = node?.attributes || [];
      const ehArquivo = node?.nodeName === "INPUT"
        && attrs.some((v, i) => i % 2 === 1 && attrs[i - 1] === "type" && String(v).toLowerCase() === "file");
      if (!ehArquivo) continue;
      await cdp(tab.id, "DOM.setFileInputFiles", { nodeId, files: caminhos });
      return { tipo: "ok", seletor, arquivos: caminhos.length };
    }
    return { tipo: "erro", mensagem: "não achei campo de arquivo (input type=file) na página" };
  },

  async rede(comando) {
    const tab = await abaDoComando(comando);
    const op = comando.operacao || "ler";
    if (op === "gravar") {
      const s = await anexarDebugger(tab.id);
      redePorAba.set(tab.id, new Map());
      s.gravandoRede = true;
      clearTimeout(s.timer);
      await chrome.debugger.sendCommand({ tabId: tab.id }, "Network.enable", {});
      if (comando.recarregar) await chrome.tabs.reload(tab.id);
      return { tipo: "ok", gravando: true };
    }
    if (op === "parar") {
      const s = sessoesDebugger.get(tab.id);
      if (s) {
        s.gravandoRede = false;
        try { await chrome.debugger.sendCommand({ tabId: tab.id }, "Network.disable", {}); } catch (_) {}
        agendarSoltura(tab.id);
      }
      return { tipo: "ok", gravando: false, total: redePorAba.get(tab.id)?.size || 0 };
    }
    if (op === "corpo") {
      if (!sessoesDebugger.get(tab.id)?.gravandoRede) {
        return { tipo: "erro", mensagem: "a rede não está sendo gravada nesta aba" };
      }
      const r = await cdp(tab.id, "Network.getResponseBody", { requestId: String(comando.id_requisicao || "") });
      const bruto = String(r?.body || "");
      const corpo = r?.base64Encoded ? `[conteúdo binário, ${bruto.length} caracteres em base64]` : bruto.slice(0, 20000);
      return { tipo: "ok", corpo, cortado: !r?.base64Encoded && bruto.length > 20000 };
    }
    const filtro = String(comando.filtro || "").toLowerCase();
    const limite = Math.max(1, Math.min(200, Number(comando.limite) || 60));
    const todos = [...(redePorAba.get(tab.id)?.values() || [])];
    const lista = todos.filter(r => !filtro
      || r.url.toLowerCase().includes(filtro) || r.mime.toLowerCase().includes(filtro)
      || r.tipo.toLowerCase().includes(filtro));
    return {
      tipo: "ok", gravando: !!sessoesDebugger.get(tab.id)?.gravandoRede,
      total: todos.length, filtrados: lista.length, itens: lista.slice(-limite),
    };
  },

  async seguranca_pagina(comando) {
    const tab = await abaDoComando(comando);
    const [res] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: analisarSegurancaPagina });
    if (!res?.result) return { tipo: "erro", mensagem: "a página não respondeu" };
    return { tipo: "ok", ...res.result };
  },

  async baixar_lista(comando) {
    const urls = (Array.isArray(comando.urls) ? comando.urls : [])
      .filter(u => typeof u === "string" && /^https?:\/\//i.test(u)).slice(0, 50);
    if (!urls.length) return { tipo: "erro", mensagem: "nenhuma URL http/https válida" };
    const intervalo = Math.max(300, Math.min(10000, Number(comando.intervalo_ms) || 800));
    const itens = [];
    for (const [i, url] of urls.entries()) {
      try {
        const id = await chrome.downloads.download({ url, conflictAction: "uniquify" });
        await registrarDownloadEmily(id, url);
        itens.push({ url, download_id: id, ok: true });
      } catch (e) {
        itens.push({ url, ok: false, motivo: String(e?.message || e) });
      }
      if (i < urls.length - 1) await esperarMs(intervalo);
    }
    return { tipo: "ok", itens };
  },

  async status_downloads(comando) {
    const ids = (Array.isArray(comando.ids) ? comando.ids : []).map(Number).filter(Number.isFinite).slice(0, 100);
    const itens = [];
    for (const id of ids) {
      const [d] = await chrome.downloads.search({ id });
      if (!d) { itens.push({ download_id: id, estado: "sumiu" }); continue; }
      itens.push({
        download_id: id, estado: d.state, arquivo: d.filename || "",
        recebidos: d.bytesReceived || 0, total: d.totalBytes || 0, erro: d.error || "",
      });
    }
    return { tipo: "ok", itens };
  },

  async baixar_blob(comando) {
    const tab = await abaDoComando(comando);
    const url = String(comando.url || "");
    if (!/^(blob|data):/i.test(url)) return { tipo: "erro", mensagem: "use isto só para endereços blob: ou data:" };
    const resultados = await chrome.scripting.executeScript({
      target: { tabId: tab.id, allFrames: true },
      func: async (u, max) => {
        try {
          const b = await (await fetch(u)).blob();
          if (b.size > max) return { erro: `arquivo grande demais (${Math.round(b.size / 1e6)} MB)` };
          return await new Promise(ok => {
            const fr = new FileReader();
            fr.onload = () => ok({ data: fr.result, tipo: b.type, tamanho: b.size });
            fr.onerror = () => ok({ erro: "falha lendo o blob" });
            fr.readAsDataURL(b);
          });
        } catch (e) { return { erro: String(e) }; }
      },
      args: [url, MAX_BLOB_BYTES],
    });
    const achados = resultados.map(r => r?.result).filter(Boolean);
    const bom = achados.find(r => r.data);
    if (!bom) return { tipo: "erro", mensagem: achados.find(r => r.erro)?.erro || "nenhum frame conseguiu ler esse blob" };
    const nome = String(comando.nome || "").replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_").slice(0, 120);
    const id = await chrome.downloads.download({ url: bom.data, ...(nome ? { filename: nome } : {}), conflictAction: "uniquify" });
    await registrarDownloadEmily(id, url.slice(0, 200));
    return { tipo: "ok", download_id: id, tamanho: bom.tamanho, mime: bom.tipo };
  },

  async soltar_debugger(comando) {
    const tab = await abaDoComando(comando);
    await soltarDebugger(tab.id);
    redePorAba.delete(tab.id);
    return { tipo: "ok" };
  },
};

async function registrarDownloadEmily(downloadId, url) {
  await downloadsCarregados;
  const iniciadoEm = Date.now();
  downloadsDaEmily.set(downloadId, { url, iniciadoEm, evento_id: `ext-${downloadId}-${iniciadoEm}` });
  await persistirDownloadsEmily();
}

globalThis.EMILY_PODERES = PODERES;
globalThis.__emilyPoderesInterno = { interpretarTecla, sessoesDebugger, redePorAba, agendarSoltura, DEBUGGER_OCIOSO_MS };
