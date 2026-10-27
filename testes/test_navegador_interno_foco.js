// Teclas e colagens dentro do painel do navegador interno não podem ser
// puxadas pro composer do chat pelos atalhos globais do app.js.
const fs = require('fs');
const path = require('path');
const assert = require('assert');
const { JSDOM } = require('jsdom');

const fonte = fs.readFileSync(path.join(__dirname, '..', 'web', 'app.js'), 'utf8');

function extrair(inicio) {
  const i = fonte.indexOf(inicio);
  assert(i >= 0, 'trecho não encontrado: ' + inicio);
  let nivel = 0, j = fonte.indexOf('{', i);
  for (; j < fonte.length; j++) {
    if (fonte[j] === '{') nivel++;
    else if (fonte[j] === '}' && --nivel === 0) break;
  }
  return fonte.slice(i, fonte.indexOf(';', j) + 1);
}

const atalhos = extrair("/* Atalhos. Nenhum deles existia na interface antiga. */\ndocument.addEventListener('keydown'");
const colar = extrair("document.addEventListener('paste', async e => {");

const dom = new JSDOM(`<body>
  <div id="modal-player" hidden></div>
  <textarea id="entrada"></textarea>
  <aside id="navegador-painel"><div id="ni-viewport" tabindex="0"></div></aside>
  <div id="fora" tabindex="0"></div>
</body>`, { runScripts: 'outside-only' });
const w = dom.window;
w.eval(`
  var ESTADO = {tela: 'chat', demo: false};
  var _naTelaCode = false;
  var $ = s => document.querySelector(s);
  var ajustarEntrada = () => {};
  var colagensNoComposer = 0;
  var anexarArquivosWeb = async () => false;
  var anexarImagensClipboardApi = async () => false;
  var anexarImagensDoHtmlClipboard = async () => false;
  var anexarImagemClipboardNativo = async () => false;
  var adicionarAnexos = () => true;
  var tenta = async () => [];
  var toast = () => {};
  var Player = {};
  var novaConversa = () => {}, irPara = () => {};
`);
w.eval(atalhos);
w.eval(colar);

const doc = w.document;
const viewport = doc.getElementById('ni-viewport');
const entrada = doc.getElementById('entrada');
const fora = doc.getElementById('fora');

function tecla(alvo, key) {
  alvo.dispatchEvent(new w.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
}

(async () => {
  // Dentro do painel: o foco continua no navegador.
  viewport.focus();
  tecla(viewport, 'a');
  assert.strictEqual(doc.activeElement, viewport, 'tecla no navegador roubou o foco pro chat');

  // Colar dentro do painel não escreve no composer.
  const ev = new w.Event('paste', { bubbles: true, cancelable: true });
  ev.clipboardData = { items: [], files: [], types: ['text/plain'], getData: t => t === 'text/plain' ? 'vitor' : '' };
  viewport.dispatchEvent(ev);
  await new Promise(r => setTimeout(r, 20));
  assert.strictEqual(entrada.value, '', 'colagem no navegador foi parar no composer');
  assert.strictEqual(doc.activeElement, viewport);

  // Fora do painel o atalho antigo continua valendo.
  fora.focus();
  tecla(fora, 'b');
  assert.strictEqual(doc.activeElement, entrada, 'digitar fora do painel deveria focar o composer');

  console.log('ok: foco do navegador interno preservado');
})().catch(e => { console.error(e); process.exit(1); });
