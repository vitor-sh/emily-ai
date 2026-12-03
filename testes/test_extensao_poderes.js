'use strict';
// Poderes da extensão (poderes.js) com chrome simulado: debugger sob demanda,
// soltura automática, teclas, clique real, anexo, rede e downloads em lote.

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const raiz = path.resolve(__dirname, '..', 'extensao_emily');
const fonte = fs.readFileSync(path.join(raiz, 'poderes.js'), 'utf8');
const manifest = JSON.parse(fs.readFileSync(path.join(raiz, 'manifest.json'), 'utf8'));
const background = fs.readFileSync(path.join(raiz, 'background.js'), 'utf8');

assert.ok(manifest.permissions.includes('debugger'), 'manifest sem permissão debugger');
assert.ok(background.includes('importScripts("poderes.js")'), 'background não carrega poderes.js');
assert.ok(background.indexOf('importScripts("poderes.js")') < background.lastIndexOf('conectar();'),
  'poderes.js precisa carregar antes de conectar');
assert.ok(background.includes('EMILY_PODERES'), 'executor não encaminha para os poderes');

function evento() {
  const fns = [];
  return { addListener: f => fns.push(f), fire: (...a) => fns.forEach(f => f(...a)) };
}

function criar({ resultadoScript = {} } = {}) {
  const log = [];
  const timers = [];
  const ev = { detach: evento(), event: evento(), removed: evento() };
  let anexado = false;
  let proxId = 100;
  const chrome = {
    debugger: {
      onDetach: ev.detach, onEvent: ev.event,
      async attach({ tabId }, v) { log.push(['attach', tabId, v]); anexado = true; },
      async detach({ tabId }) { log.push(['detach', tabId]); anexado = false; },
      async sendCommand({ tabId }, metodo, params) {
        if (!anexado) throw new Error('not attached');
        log.push([metodo, params]);
        if (metodo === 'DOM.getDocument') return { root: { nodeId: 1 } };
        if (metodo === 'DOM.querySelector') return { nodeId: params.selector === 'input[type=file]' ? 7 : 0 };
        if (metodo === 'DOM.describeNode') return { node: { nodeName: 'INPUT', attributes: ['type', 'file'] } };
        if (metodo === 'Network.getResponseBody') return { body: '{"a":1}', base64Encoded: false };
        return {};
      },
    },
    tabs: { onRemoved: ev.removed, async reload(id) { log.push(['reload', id]); } },
    scripting: { async executeScript() { return [{ frameId: 0, result: resultadoScript }]; } },
    downloads: {
      async download(o) { log.push(['download', o.url]); return proxId++; },
      async search({ id }) { return id === 100 ? [{ id, state: 'complete', filename: '/d/a.zip' }] : []; },
    },
  };
  const registrados = new Map();
  const contexto = {
    chrome, console, Map, Set, Promise, Object, Number, String, Math, JSON, Array, Error, RegExp,
    // Só o timer de soltura do debugger fica guardado pra o teste disparar;
    // pausas curtas (esperarMs) rodam na hora.
    setTimeout: (fn, ms) => {
      if (ms !== 15000) { setImmediate(fn); return { vivo: false }; }
      const t = { fn, ms, vivo: true }; timers.push(t); return t;
    },
    clearTimeout: (t) => { if (t) t.vivo = false; },
    abaAlvo: async () => [{ id: 5, url: 'https://site.com' }],
    paginaRestrita: () => false,
    mensagemPaginaRestrita: () => 'restrita',
    downloadsDaEmily: registrados,
    downloadsCarregados: Promise.resolve(),
    persistirDownloadsEmily: async () => {},
  };
  vm.createContext(contexto);
  vm.runInContext(fonte, contexto, { filename: 'poderes.js' });
  return { P: contexto.EMILY_PODERES, I: contexto.__emilyPoderesInterno, log, timers, ev, registrados };
}

(async () => {
  // Teclas
  {
    const { I } = criar();
    const ctrlA = I.interpretarTecla('Ctrl+a');
    assert.equal(ctrlA.modificadores, 2); assert.equal(ctrlA.code, 'KeyA'); assert.equal(ctrlA.text, '');
    const enter = I.interpretarTecla('enter');
    assert.equal(enter.key, 'Enter'); assert.equal(enter.text, '\r');
    assert.equal(I.interpretarTecla('Shift+Tab').modificadores, 8);
    assert.equal(I.interpretarTecla('F5').vk, 116);
    assert.equal(I.interpretarTecla('Hyper+x'), null);
    assert.equal(I.interpretarTecla(''), null);
  }

  // Clique real por marca: anexa uma vez, manda press/release e agenda soltura
  {
    const { P, I, log, timers } = criar({ resultadoScript: { x: 50, y: 60, tag: 'button', texto: 'Salvar' } });
    const r = await P.cdp_clicar({ marca: 3 });
    assert.equal(r.tipo, 'ok'); assert.equal(r.alvo, 'Salvar');
    assert.equal(log.filter(l => l[0] === 'attach').length, 1);
    const mouse = log.filter(l => l[0] === 'Input.dispatchMouseEvent').map(l => l[1].type);
    assert.deepEqual(mouse, ['mouseMoved', 'mousePressed', 'mouseReleased']);
    await P.cdp_clicar({ marca: 3 });
    assert.equal(log.filter(l => l[0] === 'attach').length, 1, 'reanexou à toa');
    const vivo = timers.filter(t => t.vivo);
    assert.equal(vivo.length, 1); assert.equal(vivo[0].ms, I.DEBUGGER_OCIOSO_MS);
    await vivo[0].fn();
    assert.ok(log.some(l => l[0] === 'detach'), 'não soltou o debugger depois de ocioso');
    assert.equal(I.sessoesDebugger.size, 0);
  }

  // Marca que sumiu vira erro claro, sem anexar debugger
  {
    const { P, log } = criar({ resultadoScript: { erro: 'a marca 9 não existe mais; liste os elementos de novo' } });
    await assert.rejects(P.cdp_clicar({ marca: 9 }), /liste os elementos/);
    assert.equal(log.filter(l => l[0] === 'attach').length, 0);
  }

  // Digitar com limpar e enviar
  {
    const { P, log } = criar({ resultadoScript: { x: 1, y: 1 } });
    const r = await P.cdp_digitar({ seletor: '#q', texto: 'olá', limpar: true, enviar: true });
    assert.equal(r.caracteres, 3);
    assert.ok(log.some(l => l[0] === 'Input.insertText' && l[1].text === 'olá'));
    const teclas = log.filter(l => l[0] === 'Input.dispatchKeyEvent' && l[1].type !== 'keyUp').map(l => l[1].key);
    assert.deepEqual(teclas, ['a', 'Backspace', 'Enter']);
  }

  // Anexo de arquivo pelo DOM.setFileInputFiles
  {
    const { P, log } = criar();
    const r = await P.cdp_anexar_arquivo({ caminhos: ['/home/v/a.pdf', 'relativo.txt'] });
    assert.equal(r.tipo, 'ok'); assert.equal(r.arquivos, 1);
    const set = log.find(l => l[0] === 'DOM.setFileInputFiles');
    // Objetos criados dentro do vm têm outro protótipo: compara pelo conteúdo.
    assert.deepEqual(JSON.parse(JSON.stringify(set[1])), { nodeId: 7, files: ['/home/v/a.pdf'] });
    assert.equal((await P.cdp_anexar_arquivo({ caminhos: [] })).tipo, 'erro');
  }

  // Rede: grava, mantém o debugger enquanto grava, lista com filtro e solta ao parar
  {
    const { P, log, ev, timers } = criar();
    await P.rede({ operacao: 'gravar', recarregar: true });
    assert.ok(log.some(l => l[0] === 'Network.enable'));
    assert.ok(log.some(l => l[0] === 'reload'));
    assert.equal(timers.filter(t => t.vivo).length, 0, 'não pode soltar enquanto grava');
    ev.event.fire({ tabId: 5 }, 'Network.requestWillBeSent', { requestId: 'r1', request: { url: 'https://cdn/x.mp4', method: 'GET' }, type: 'Media' });
    ev.event.fire({ tabId: 5 }, 'Network.responseReceived', { requestId: 'r1', response: { status: 206, mimeType: 'video/mp4' } });
    ev.event.fire({ tabId: 5 }, 'Network.requestWillBeSent', { requestId: 'r2', request: { url: 'https://api/y', method: 'POST' }, type: 'XHR' });
    const lido = await P.rede({ operacao: 'ler', filtro: 'video' });
    assert.equal(lido.total, 2); assert.equal(lido.filtrados, 1); assert.equal(lido.itens[0].status, 206);
    const corpo = await P.rede({ operacao: 'corpo', id_requisicao: 'r2' });
    assert.equal(corpo.corpo, '{"a":1}');
    await P.rede({ operacao: 'parar' });
    assert.equal(timers.filter(t => t.vivo).length, 1, 'não agendou soltura depois de parar');
  }

  // Aba fechada ou debugger solto pelo usuário limpa o estado
  {
    const { P, I, ev } = criar({ resultadoScript: { x: 1, y: 1 } });
    await P.cdp_clicar({ seletor: 'a' });
    ev.detach.fire({ tabId: 5 }, 'canceled_by_user');
    assert.equal(I.sessoesDebugger.size, 0);
  }

  // Downloads em lote registram como downloads da Emily e status traduz o estado
  {
    const { P, registrados } = criar();
    const r = await P.baixar_lista({ urls: ['https://a/1.zip', 'javascript:alert(1)', 'https://a/2.zip'], intervalo_ms: 300 });
    assert.equal(r.itens.length, 2);
    assert.equal(registrados.size, 2);
    const st = await P.status_downloads({ ids: [100, 999] });
    assert.equal(st.itens[0].estado, 'complete'); assert.equal(st.itens[1].estado, 'sumiu');
    assert.equal((await P.baixar_blob({ url: 'https://x' })).tipo, 'erro');
  }

  // Formulários usam a aba e o frame selecionados e reportam falhas reais.
  {
    const enviados = [];
    const alvos = [];
    let resultado = [{ frameId: 3, result: [{ seletor: '#nome', ok: true }] }];
    const contexto = vm.createContext({
      console, enviados, paginaRestrita: () => false,
      abaAlvo: async comando => [{ id: comando.tab_id }],
      enviarParaEmily: resposta => enviados.push(resposta),
      chrome: { scripting: { async executeScript({ target }) {
        alvos.push(target);
        return resultado;
      } } },
    });
    vm.runInContext(background.slice(background.indexOf('async function executarComando('),
      background.indexOf('// ─── Inicialização ─')), contexto);
    const comando = { acao: 'preencher_formulario', tab_id: 42, request_id: 'teste',
      campos_json: JSON.stringify([{ seletor: '#nome', valor: 'Emily', frame_id: 3 }]) };
    await contexto.executarComando(comando);
    assert.equal(alvos[0].tabId, 42);
    assert.equal(alvos[0].frameIds[0], 3);
    assert.equal(enviados[0].request_id, 'teste');
    assert.equal(enviados[0].preenchidos, 1);
    resultado = [];
    await contexto.executarComando(comando);
    assert.equal(enviados[1].tipo, 'erro');
    assert.equal(enviados[1].mensagem, 'sem resultado');
  }

  // Uma captura direcionada nunca consulta nem altera a aba ativa.
  {
    const enviados = [];
    const contexto = vm.createContext({
      console, abaAlvo: async c => [{ id: c.tab_id }], paginaRestrita: () => false,
      async cdp(id, metodo, opcoes) {
        assert.equal(id, 42);
        assert.equal(metodo, 'Page.captureScreenshot');
        assert.equal(opcoes.format, 'jpeg');
        return { data: 'imagem' };
      },
      enviarParaEmily: resposta => enviados.push(resposta),
    });
    vm.runInContext(background.slice(background.indexOf('async function executarComando('),
      background.indexOf('// ─── Inicialização ─')), contexto);
    await contexto.executarComando({ acao: 'screenshot_aba', tab_id: 42, bastidor: true });
    assert.equal(enviados[0].tipo, 'ok');
    assert.equal(enviados[0].tab_id, 42);
  }

  // Alterar apenas a URL preserva o token da extensão já pareada.
  {
    let salvo;
    const contexto = vm.createContext({
      WS_URL_PADRAO: 'ws://127.0.0.1:8765', CHAVE_CONFIG_PONTE: 'config', ws: null,
      conectado: false, autenticado: false, reconectando: false, wsUrlAtual: '', wsTokenAtual: '',
      pararKeepalive() {}, conectar() {},
      chrome: { storage: { local: {
        async get() { return { config: { token: 'ja-pareado' } }; },
        async set(dados) { salvo = dados; },
      } } },
    });
    vm.runInContext(background.slice(background.indexOf('async function carregarConfigPonte('),
      background.indexOf('async function conectar()')), contexto);
    await contexto.salvarConfigPonte('ws://localhost:8765', '');
    assert.equal(salvo.config.token, 'ja-pareado');
    assert.equal(salvo.config.url, 'ws://localhost:8765');
  }

  console.log('test_extensao_poderes.js: ok');
})().catch(e => { console.error(e); process.exit(1); });
