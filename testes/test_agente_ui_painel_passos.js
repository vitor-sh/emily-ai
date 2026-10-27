// Renderização da lista de passos do agente visual (pensamento, alvo, miniatura, corrigir).
const fs = require('fs');
const path = require('path');
const assert = require('assert');
const { JSDOM } = require('jsdom');

const raiz = path.resolve(__dirname, '..');
const app = fs.readFileSync(path.join(raiz, 'web/app.js'), 'utf8');
const inicio = app.indexOf('const AGENTE_UI_RESULTADOS');
const fim = app.indexOf('function posicionarPainelAgenteUI');
assert(inicio > 0 && fim > inicio, 'trecho do painel não encontrado');

const dom = new JSDOM(`<div id="agente-ui-backend"></div>
  <p id="agente-ui-pensamento" hidden></p><ol id="agente-ui-passos" hidden></ol>
  <input id="agente-ui-mensagem-input">`);
const { document } = dom.window;
const $ = s => document.querySelector(s);
const renderizar = new Function('$', 'document', app.slice(inicio, fim) + '\nreturn renderizarPassosAgenteUI;')($, document);

const estado = {
  pensamento: 'abrir as configurações',
  backend: { nome: 'kde' },
  percepcao: { elementos: 20 },
  passos: [
    { numero: 1, acao: 'clicar', descricao: 'Abrir Dolphin', resultado: 'sem_efeito', alvo: '[5] botão "Dolphin"', miniatura: 'QUJD' },
    { numero: 2, acao: 'clicar', descricao: '<b>Salvar</b>', resultado: 'falha', detalhe: 'não achei', pensamento: 'tentar outro' },
  ],
};
renderizar(estado, true);

assert.strictEqual($('#agente-ui-pensamento').hidden, false);
assert.strictEqual($('#agente-ui-pensamento').textContent, 'abrir as configurações');
assert.strictEqual($('#agente-ui-backend').textContent, 'kde · 20 elementos');
const itens = [...document.querySelectorAll('.agente-ui-passo-item')];
assert.strictEqual(itens.length, 2);
assert.strictEqual(itens[0].dataset.resultado, 'falha', 'mais recente primeiro');
assert.strictEqual(itens[0].querySelector('.agente-ui-passo-desc').textContent, '<b>Salvar</b>', 'texto não vira HTML');
assert.strictEqual(itens[0].querySelector('b'), null);
assert.strictEqual(itens[0].querySelector('.agente-ui-passo-detalhe').textContent, 'não achei');
assert.strictEqual(itens[1].querySelector('img').getAttribute('src'), 'data:image/jpeg;base64,QUJD');
assert.match(itens[1].querySelector('img').alt, /Dolphin/);
assert.strictEqual(itens[1].querySelector('.agente-ui-passo-status').textContent, 'sem efeito');

itens[1].querySelector('.agente-ui-corrigir').click();
assert.strictEqual($('#agente-ui-mensagem-input').value, 'Sobre o passo 1 (Abrir Dolphin): ');

renderizar({ ...estado, pensamento: 'x' }, false);
assert.strictEqual($('#agente-ui-pensamento').hidden, true, 'sem pensamento com tarefa parada');
assert.strictEqual(document.querySelectorAll('.agente-ui-corrigir').length, 0, 'sem corrigir com tarefa parada');

renderizar({ passos: [] }, false);
assert.strictEqual($('#agente-ui-passos').hidden, true);
console.log('painel de passos ok');
