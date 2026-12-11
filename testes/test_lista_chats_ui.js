'use strict';
// Lista lateral: tempo relativo, estados, menu "⋯", renomear com duplo clique,
// arquivar com "Desfazer", vista de arquivadas e atalhos Ctrl+1..9.
const assert = require('node:assert/strict'), fs = require('node:fs');
const { JSDOM } = require('jsdom');
const app = fs.readFileSync('web/app.js', 'utf8'), css = fs.readFileSync('web/estilo.css', 'utf8');
const dom = new JSDOM('<body><style>' + css + '</style><nav id="conversas"></nav><div id="toasts"></div></body>',
  { runScripts: 'outside-only', pretendToBeVisual: true });
const w = dom.window;
w.ICO = new Proxy({}, { get: (_, n) => String(n) });
w.svg = () => '<svg></svg>';
w.esc = x => String(x ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;');
w.$ = (s, r = w.document) => r.querySelector(s); w.$$ = (s, r = w.document) => Array.from(r.querySelectorAll(s));
const agora = Date.now() / 1000;
w.ESTADO = { tela: 'chat', filtro: '', atual: 'b', turnoCid: 'c', conversas: [
  { id: 'a', titulo: 'Fixa um', fixada: true, ordem_fixa: 1, mexida: agora - 30 },
  { id: 'f', titulo: 'Fixa dois', fixada: true, ordem_fixa: 2, mexida: agora - 7200 },
  { id: 'b', titulo: 'Aberta', mexida: agora - 300 },
  { id: 'c', titulo: 'Rodando', mexida: agora - 600 },
  { id: 'd', titulo: 'Pausada', pendente: true, mexida: agora - 90000 },
  { id: 'e', titulo: 'Nova resposta', nao_lida: true, mexida: agora - 200000 },
  { id: 'z', titulo: 'Guardada', arquivada: true, mexida: agora - 900000 },
] };
const chamadas = [], abertas = [], toasts = [];
w.tenta = async (nome, ...args) => {
  chamadas.push([nome, ...args]);
  if (nome === 'conversa_markdown') return '# Aberta';
  if (nome === 'ramificar_conversa') return 'novo';
  return true;
};
w.toast = (m, t) => toasts.push([m, t]);
w.modal = async () => true;
w.abrirConversa = cid => abertas.push(cid);
w.voltarAoInicio = () => {};
w.recarregarConversas = async () => { w.desenharConversas(); return w.ESTADO.conversas; };
w._buscaConteudo = { termo: '', itens: [] };
w.buscarNoConteudo = () => {};
w.eval('var _naTelaCode = false, _codeConversas = [], _perguntasUsuario = new Map();' +
  app.slice(app.indexOf('function quando(ts)'), app.indexOf('let _versaoListaNormal')) +
  app.slice(app.indexOf('let _conversasDesenhadas'), app.indexOf('// Busca no conteúdo das mensagens')) +
  app.slice(app.indexOf('function linhaConversa('), app.indexOf('// Eventos que pertencem a um turno')) +
  app.slice(app.indexOf('let _popAberto = null;'), app.indexOf('function aplicarLarguraLateral')));
w.MARCAS_MODELO = {};

w.desenharConversas();
const linhas = () => w.$$('#conversas .conv');
const linha = cid => w.$(`#conversas .conv[data-cid="${cid}"]`);
assert.deepEqual(linhas().map(l => l.dataset.cid), ['a', 'f', 'b', 'c', 'd', 'e'], 'arquivada fica fora da lista');
assert.deepEqual(w.$$('#conversas .grupo-rot:not(.grupo-arquivadas)').map(g => g.textContent),
  ['Fixadas', 'Hoje', 'Ontem', 'Últimos 7 dias']);
assert.equal(linha('a').querySelector('.conv-tempo').textContent, 'agora');
assert.equal(linha('f').querySelector('.conv-tempo').textContent, '2 h');
assert.equal(linha('e').querySelector('.conv-tempo').textContent, '2 d');
assert.match(linha('c').className, /estado-rodando/);
assert.equal(linha('c').querySelector('.conv-estado').textContent, 'Trabalhando');
assert.match(linha('d').className, /estado-pausada/);
assert.match(linha('e').className, /estado-nao-lida/);
assert.equal(linha('b').querySelector('.conv-estado'), null);
assert.equal(linha('a').draggable, true);
assert.equal(linha('b').draggable, false);
assert.equal(linha('a').querySelector('.conv-atalho').textContent, 'Ctrl 1');
assert.deepEqual(w.ESTADO.ordemVisivel, ['a', 'f', 'b', 'c', 'd', 'e']);

// Cartão de pergunta aberto na conversa em execução: "Precisa de resposta".
w.eval('_perguntasUsuario.set("t1", { origem: "chat", cid: "c" })');
w.desenharConversas();
assert.match(linha('c').className, /estado-precisa/);
assert.equal(linha('c').querySelector('.conv-estado').textContent, 'Precisa de resposta');
w.eval('_perguntasUsuario.clear()');

(async () => {
  // Menu "⋯" com as ações, também pelo botão direito.
  linha('b').querySelector('[data-menu]').click();
  let rotulos = w.$$('.pop-conversa .popover-item strong').map(x => x.textContent);
  assert.deepEqual(rotulos, ['Fixar', 'Renomear', 'Marcar como não lida', 'Ramificar chat',
    'Copiar como Markdown', 'Arquivar', 'Apagar']);
  assert.ok(w.$('.pop-conversa .popover-item.perigo'));
  w.fecharPop();
  linha('b').dispatchEvent(new w.MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
  assert.ok(w.$('.pop-conversa'));
  w.$$('.pop-conversa .popover-item').find(b => b.textContent.includes('Copiar como Markdown')).click();
  await new Promise(r => setTimeout(r, 0));
  assert.deepEqual(chamadas.slice(-2), [['conversa_markdown', 'b'], ['copiar', '# Aberta']]);

  // Ramificar abre o chat novo.
  linha('b').querySelector('[data-menu]').click();
  w.$$('.pop-conversa .popover-item').find(b => b.textContent.includes('Ramificar')).click();
  await new Promise(r => setTimeout(r, 0));
  assert.deepEqual(chamadas.find(c => c[0] === 'ramificar_conversa'), ['ramificar_conversa', 'b', null]);
  assert.equal(abertas.at(-1), 'novo');

  // Duplo clique renomeia no lugar; Enter salva.
  const titulo = linha('b').querySelector('.conv-titulo');
  titulo.dispatchEvent(new w.MouseEvent('dblclick', { bubbles: true }));
  assert.equal(titulo.contentEditable, 'true');
  assert.ok(linha('b').classList.contains('editando'));
  titulo.textContent = 'Novo nome';
  titulo.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
  await new Promise(r => setTimeout(r, 0));
  assert.deepEqual(chamadas.find(c => c[0] === 'renomear_conversa'), ['renomear_conversa', 'b', 'Novo nome']);

  // Arquivar mostra "Desfazer"; desfazer restaura.
  w.ESTADO.conversas.find(c => c.id === 'd').arquivada = false;
  await linha('d')._acoes.arquivar();
  const toastAcao = w.$('#toasts .toast-acao');
  assert.match(toastAcao.textContent, /Conversa arquivada/);
  toastAcao.querySelector('button').click();
  await new Promise(r => setTimeout(r, 0));
  assert.deepEqual(chamadas.filter(c => c[0] === 'arquivar_conversa'),
    [['arquivar_conversa', 'd', true], ['arquivar_conversa', 'd', false]]);

  // Vista de arquivadas com Restaurar e voltar.
  w.$('.grupo-arquivadas').click();
  assert.deepEqual(linhas().map(l => l.dataset.cid), ['z']);
  assert.equal(w.$('.lista-arquivadas-topo strong').textContent, 'Arquivadas');
  linha('z').querySelector('[data-menu]').click();
  assert.ok(w.$$('.pop-conversa .popover-item strong').some(x => x.textContent === 'Restaurar'));
  w.fecharPop();
  w.$('.lista-arquivadas-topo [data-voltar]').click();
  assert.equal(linhas().length, 6);

  // Marcar como não lida.
  await linha('b')._acoes.lida();
  assert.deepEqual(chamadas.find(c => c[0] === 'marcar_nao_lida'), ['marcar_nao_lida', 'b', true]);
  dom.window.close();
  console.log('ok: lista de chats com estados, menu, renomear, arquivar/desfazer, arquivadas e atalhos');
})().catch(e => { console.error(e); process.exitCode = 1; dom.window.close(); });
