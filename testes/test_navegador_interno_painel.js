// Painel do navegador interno: esconder sem fechar, largura padrão e zoom por
// passos com o tamanho da página e a escala certos (referência: ChatGPT Desktop).
const fs = require('fs');
const path = require('path');
const assert = require('assert');
const { JSDOM } = require('jsdom');

const fonte = fs.readFileSync(path.join(__dirname, '..', 'web', 'navegador-interno.js'), 'utf8');
const dom = new JSDOM(`<body>
  <button id="btn-navegador-interno"></button>
  <div id="corpo"><nav id="lateral"></nav><main id="palco"></main>
  <div id="navegador-divisor" hidden></div><aside id="navegador-painel" hidden></aside></div>
</body>`, { runScripts: 'outside-only', pretendToBeVisual: true, url: 'http://localhost/' });
const w = dom.window;
w.devicePixelRatio = 1.25;
Object.defineProperty(w.HTMLElement.prototype, 'clientWidth', { get() { return this.id === 'corpo' ? 1600 : 0; } });
w.HTMLElement.prototype.getBoundingClientRect = function () {
  if (this.id === 'lateral') return { width: 240, height: 900, left: 0, top: 0, right: 240, bottom: 900 };
  if (this.id === 'ni-viewport') return { width: 680, height: 788, left: 920, top: 76, right: 1600, bottom: 864 };
  return { width: 1600, height: 900, left: 0, top: 0, right: 1600, bottom: 900 };
};
w.eval(`
  var ESTADO = {tela: 'chat'}; var irPara = () => {};
  var chamadas = [];
  var api = async (nome, acao, dados) => { chamadas.push([acao, dados]);
    return acao === 'info' ? {ok: true, url: 'https://exemplo.org', titulo: 'Exemplo', largura: 544, altura: 630, abas: []} : {ok: true}; };
`);
w.eval(fonte);
const doc = w.document;
const espera = ms => new Promise(r => setTimeout(r, ms));
const dimensionar = () => JSON.parse(JSON.stringify(w.eval('chamadas').filter(c => c[0] === 'dimensionar').map(c => c[1])));

(async () => {
  w.eval('ligarPainelNavegador(); abrirPainelNavegador();');
  await espera(30);
  // Largura padrão: metade da área útil (1600 - 240 da barra lateral).
  assert.strictEqual(w.document.documentElement.style.getPropertyValue('--navegador-w'), '680px');

  // O tamanho da página segue o painel, com a escala da tela.
  await espera(300);
  assert.deepStrictEqual(dimensionar().at(-1), { largura: 680, altura: 788, escala: 1.25 });

  // Zoom: 100 -> 110 -> 125. A página fica menor em CSS e a escala sobe.
  doc.getElementById('ni-zoom-mais').click();
  doc.getElementById('ni-zoom-mais').click();
  await espera(60);
  assert.deepStrictEqual(dimensionar().at(-1), { largura: 544, altura: 630, escala: 1.56 });
  assert.strictEqual(doc.getElementById('ni-zoom-valor').textContent, '125%');
  assert.strictEqual(doc.getElementById('ni-zoom-selo').hidden, false);
  assert.strictEqual(w.localStorage.getItem('emily-navegador-zoom'), '125');
  doc.getElementById('ni-zoom-redefinir').click();
  await espera(60);
  assert.deepStrictEqual(dimensionar().at(-1), { largura: 680, altura: 788, escala: 1.25 });
  assert.strictEqual(doc.getElementById('ni-zoom-selo').hidden, true);

  // Esconder: o painel some, a sessão continua montada e o botão mostra o ponto.
  doc.getElementById('ni-fechar').click();
  assert.strictEqual(doc.getElementById('navegador-painel').hidden, true);
  assert.ok(doc.body.classList.contains('navegador-escondido'));
  assert.ok(doc.querySelector('#navegador-painel .ni'), 'esconder não pode desmontar o navegador');
  assert.ok(!w.eval('chamadas').some(c => c[0] === 'fechar' || c[0] === 'fechar_aba'), 'esconder não fecha abas');
  doc.getElementById('btn-navegador-interno').click();
  assert.strictEqual(doc.getElementById('navegador-painel').hidden, false);
  assert.ok(!doc.body.classList.contains('navegador-escondido'));

  console.log('ok: painel do navegador esconde, dimensiona e dá zoom');
  process.exit(0);
})().catch(e => { console.error(e && (e.stack || e.name + ": " + e.message)); process.exit(1); });
