'use strict';
/* Cartão de perguntas: várias perguntas com páginas, opções numeradas,
   "Outra resposta", pular, teclado, lugar da caixa de texto e histórico. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { JSDOM } = require('jsdom');

const app = fs.readFileSync('web/app.js', 'utf8');
const dom = new JSDOM(`<body><div id="fluxo-in"></div>
  <div class="composer" id="composer"><div id="anexos" hidden></div>
  <div id="composer-caixa"><textarea id="entrada"></textarea></div></div></body>`,
{ runScripts: 'outside-only', pretendToBeVisual: true });
const w = dom.window;
w.ICO = new Proxy({}, { get: (_, n) => String(n) });
w.svg = () => '<svg></svg>';
w.esc = x => String(x).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
w.$ = (s, r = w.document) => r.querySelector(s);
w.ESTADO = { tela: 'chat', atual: 'c1', progresso: null, anexos: [] };
let navegadorAberto = 0;
for (const n of ['irPara', 'toast', 'ajustarEntrada', '_codeAtualizarExecucao', '_marcarMensagemEstruturada', 'acoesDaMsg', 'rolarSePerto', '_renderBolha'])
  w[n] = () => {};
w.abrirPainelNavegador = () => { navegadorAberto++; };
w.abrirConversa = async () => {};
const enviados = [];
w.tenta = async (metodo, id, resposta, origem, cid) => { enviados.push({ metodo, id, resposta, origem, cid }); return true; };
w.eval('let _avatarEmily=""; const _perguntasUsuario = new Map(); let _perguntaExpandida = null;' +
  app.slice(app.indexOf('function novaMsg('), app.indexOf('function fontesDaResposta')) +
  app.slice(app.indexOf('function perguntaNoComposer('), app.indexOf('function emilyCodeEvento(')));

const espera = () => new Promise(r => setTimeout(r, 0));
const tecla = (alvo, key) => alvo.dispatchEvent(new w.KeyboardEvent('keydown', { key, bubbles: true }));
const composer = w.document.getElementById('composer');

(async () => {
  // 1. Três perguntas: o cartão entra no lugar da caixa de texto.
  w.mostrarPerguntaUsuario({
    id: 't1', cid: 'c1', origem: 'chat', tipo: 'duvida', pergunta: 'resumo',
    perguntas: [
      { id: 'banco', titulo: 'Banco', pergunta: 'Qual banco usar?', recomendar_primeira: true,
        opcoes: [{ rotulo: 'SQLite', descricao: 'Arquivo local, zero configuração.' },
          { rotulo: 'Postgres', descricao: 'Servidor, mais recursos.' }] },
      { id: 'testes', titulo: 'Testes', pergunta: 'Escrevo testes?', opcoes: [{ rotulo: 'Sim', descricao: '' }, { rotulo: 'Não', descricao: '' }] },
      { id: 'token', titulo: 'Token', pergunta: 'Qual token de teste?', secreta: true, opcoes: [] },
    ],
  });
  const cartao = w.document.querySelector('.pergunta-usuario');
  assert.equal(cartao.parentNode, composer, 'no chat o cartão fica dentro do composer');
  assert.ok(cartao.classList.contains('no-composer'));
  assert.ok(composer.classList.contains('com-pergunta'), 'a caixa de texto sai de cena');
  assert.equal(cartao.querySelector('.pergunta-pos').textContent, '1 de 3');
  assert.equal(cartao.querySelector('.pergunta-pager').hidden, false);
  const primeira = cartao.querySelector('.pergunta-pagina[data-pagina="0"] .pergunta-opcao');
  assert.match(primeira.textContent, /^1SQLiteRecomendada Arquivo local/);
  assert.equal(w.document.activeElement, primeira, 'foco vai para a primeira opção');

  // Tecla 1 escolhe e avança sozinho para a próxima pergunta.
  tecla(cartao, '1');
  assert.equal(primeira.getAttribute('aria-pressed'), 'true');
  await new Promise(r => setTimeout(r, 220));
  assert.equal(cartao.querySelector('.pergunta-pos').textContent, '2 de 3');
  assert.equal(cartao.querySelector('.pergunta-pagina[data-pagina="1"]').hidden, false);
  assert.equal(cartao.querySelector('.pergunta-voltar').hidden, false);

  // Setas: ↓ move o foco entre opções; ← volta de página.
  tecla(cartao, 'ArrowDown');
  tecla(cartao, 'ArrowLeft');
  assert.equal(cartao.querySelector('.pergunta-pos').textContent, '1 de 3');
  assert.equal(w.document.activeElement, primeira, 'ao voltar, o foco fica na opção escolhida');
  tecla(cartao, 'ArrowRight');

  // "Outra resposta" escrita vence a opção; a pergunta secreta usa senha.
  const outra2 = cartao.querySelector('.pergunta-outra[data-pagina="1"] textarea');
  outra2.value = 'Só os de unidade';
  cartao.querySelector('form').requestSubmit();
  assert.equal(cartao.querySelector('.pergunta-pos').textContent, '3 de 3');
  assert.equal(cartao.querySelector('.pergunta-enviar').textContent, 'Enviar respostas');
  const segredo = cartao.querySelector('.pergunta-outra[data-pagina="2"] input[type="password"]');
  assert.ok(segredo, 'pergunta secreta não mostra o texto');
  segredo.value = 'abc123';
  tecla(segredo, 'Enter');
  await espera();
  assert.equal(enviados.length, 1);
  assert.deepEqual(JSON.parse(JSON.stringify(enviados[0].resposta)), { respostas: {
    banco: { resposta: 'SQLite', opcao: 0 },
    testes: { resposta: 'Só os de unidade', opcao: null },
    token: { resposta: 'abc123', opcao: null },
  } });
  assert.equal(w.document.querySelector('.pergunta-usuario'), null, 'cartão some após a resposta');
  assert.ok(!composer.classList.contains('com-pergunta'), 'a caixa de texto volta');

  // 2. Pular manda só o sinal; a Emily segue com o melhor julgamento.
  w.mostrarPerguntaUsuario({ id: 't2', cid: 'c1', origem: 'chat', perguntas: [
    { id: 'p1', pergunta: 'Cor do botão?', opcoes: [{ rotulo: 'Azul' }, { rotulo: 'Verde' }] }] });
  const c2 = w.document.querySelector('.pergunta-usuario');
  assert.equal(c2.querySelector('.pergunta-pager').hidden, true, 'uma pergunta não mostra paginação');
  c2.querySelector('.pergunta-pular').click();
  await espera();
  assert.deepEqual(JSON.parse(JSON.stringify(enviados[1].resposta)), { pulada: true });

  // 3. Formato antigo: uma opção clicada responde com o texto, sem botão Pular.
  w.mostrarPerguntaUsuario({ id: 't3', cid: 'c1', origem: 'chat', pergunta: 'Qual opção?', opcoes: ['A', 'B'] });
  const c3 = w.document.querySelector('.pergunta-usuario');
  assert.equal(c3.querySelector('.pergunta-pular'), null);
  tecla(c3, 'Escape');
  assert.equal(c3.parentNode.className, 'pergunta-item', 'Esc minimiza e devolve a caixa de texto');
  assert.ok(!composer.classList.contains('com-pergunta'));
  w.document.querySelector('.pergunta-atalho').click();
  await espera();
  assert.equal(c3.parentNode, composer, 'retomar põe o cartão de volta no composer');
  c3.querySelector('[data-opcao="1"]').click();
  await espera();
  assert.equal(enviados[2].resposta, 'B');

  // 4. Login: assumir o navegador abre o painel; "Pronto" sem texto confirma.
  w.document.body.insertAdjacentHTML('beforeend', '<div id="ni-viewport" tabindex="0"></div>');
  w.mostrarPerguntaUsuario({ id: 't4', cid: 'c1', origem: 'chat', tipo: 'login', pergunta: 'Entre na sua conta do GitHub.' });
  const c4 = w.document.querySelector('.pergunta-usuario');
  assert.equal(w.document.getElementById(c4.getAttribute('aria-labelledby')).textContent, 'Preciso que você faça login');
  c4.querySelector('.pergunta-ver-nav').click();
  await new Promise(r => setTimeout(r, 80));
  assert.equal(navegadorAberto, 1);
  assert.equal(w.document.activeElement.id, 'ni-viewport', 'o foco entrega o controle do navegador');
  assert.equal(c4.querySelector('.pergunta-enviar').textContent, 'Pronto, pode continuar');
  c4.querySelector('form').requestSubmit();
  await espera();
  assert.equal(enviados[3].resposta, 'Pronto, fiz o que você pediu no navegador.');

  // 5. Outra conversa: o cartão não ocupa o composer de outro chat.
  w.ESTADO.atual = 'c2';
  w.mostrarPerguntaUsuario({ id: 't5', cid: 'c1', origem: 'chat', pergunta: 'Algo?' });
  assert.ok(!composer.classList.contains('com-pergunta'));
  w.ESTADO.atual = 'c1';

  // 6. Histórico: o cartão respondido vira uma linha que se abre.
  const msg = w.cartaoRespondidoNoChat({ tipo: 'duvida', perguntas: [
    { titulo: 'Banco', pergunta: 'Qual banco usar?', resposta: 'SQLite' },
    { titulo: 'Token', pergunta: 'Qual token?', resposta: '••••••' }] }, { indice: 4 });
  assert.ok(msg.classList.contains('msg-cartao'));
  assert.equal(msg.dataset.indice, '4');
  assert.equal(msg.querySelector('summary').textContent, 'Perguntou 2 coisas');
  assert.equal(msg.querySelectorAll('.cr-resposta')[1].textContent, '••••••');
  assert.match(w.htmlCartaoRespondido({ pulada: true, perguntas: [{ pergunta: 'x' }] }), /Pulou a pergunta/);
  assert.match(w.htmlCartaoRespondido({ perguntas: [{ pergunta: '<b>' }] }), /&lt;b&gt;/, 'texto é escapado');

  console.log('ok: cartão de perguntas com páginas, teclado, pular, login, composer e histórico');
})().catch(e => { console.error(e); process.exit(1); });
