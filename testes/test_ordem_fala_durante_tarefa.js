'use strict';
/* Fala do Vitor no meio da tarefa (resposta de cartão ou mensagem nova):
   a atividade seguinte precisa aparecer ABAIXO dela, e tudo some no fim. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { JSDOM } = require('jsdom');

const app = fs.readFileSync('web/app.js', 'utf8');
const dom = new JSDOM('<body><div id="fluxo-in"></div></body>', { runScripts: 'outside-only', pretendToBeVisual: true });
const w = dom.window;
w.ICO = new Proxy({}, { get: (_, n) => String(n) }); w.ICO_GITHUB = 'github';
w.svg = () => '<svg></svg>'; w.esc = x => String(x);
w.$ = (s, r = w.document) => r.querySelector(s);
w.$$ = (s, r = w.document) => Array.from(r.querySelectorAll(s));
w.ESTADO = { tela: 'chat', progresso: null, falasProcesso: [], ocupada: false };
for (const n of ['irPara', 'emilyFecha', 'restaurarAberturaAutomaticaNavegador', '_renderBolha',
  'rolarSePerto', 'abrirPainelNavegador', 'acoesDaMsg', '_marcarMensagemEstruturada'])
  w[n] = () => {};
w.digitando = () => {};
w.definirOcupada = v => { w.ESTADO.ocupada = !!v; };
w._desenharMarkdown = (el, t) => { el.textContent = t; };
w.eval('let _avatarEmily="";' +
  app.slice(app.indexOf('function novaMsg('), app.indexOf('function fontesDaResposta')) +
  app.slice(app.indexOf('const _NOME_BONITO = {'), app.indexOf('/* ── Geração de imagem')));

const fluxo = w.document.querySelector('#fluxo-in');
const ordem = () => [...fluxo.children].map(el =>
  el.classList.contains('de-user') ? 'user:' + el.textContent.replace('Você', '').trim()
    : el.classList.contains('progresso') ? 'atividade' : el.className);

w.novaMsg('user', 'faz a tarefa');
w.progresso('inicio');
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'ls' } });
w.progresso('resultado', { nome: 'executar_terminal', ok: true, resultado: 'ok' });
w.progresso('fala', { texto: 'Achei o arquivo.' });

// Resposta de cartão / mensagem durante a tarefa.
w.novaMsg('user', 'lembra de testar também');
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'pytest' } });
w.progresso('fala', { texto: 'Rodando os testes.' });

assert.deepEqual(ordem(), ['user:faz a tarefa', 'atividade', 'user:lembra de testar também', 'atividade'],
  'atividade nova vem abaixo da fala do Vitor');
const [antes, depois] = w.$$('.progresso', fluxo);
assert.ok(antes.classList.contains('trecho-anterior'));
assert.ok(!antes.classList.contains('trabalhando'), 'trecho anterior não fica girando');
assert.match(antes.textContent, /Achei o arquivo/);
assert.match(depois.textContent, /Rodando os testes/);
assert.doesNotMatch(depois.textContent, /Achei o arquivo/);
assert.deepEqual([...w.ESTADO.falasProcesso], ['Achei o arquivo.', 'Rodando os testes.'],
  'comentários dos dois trechos continuam fora da resposta final');

// Fim da tarefa: as duas trilhas e a fala do meio somem; o pedido fica.
w.progresso('fim');
assert.deepEqual(ordem(), ['user:faz a tarefa'], 'fala do meio some junto com a trilha');
assert.equal(w.ESTADO.progresso, null);

// Fora de tarefa, mensagem normal não mexe em nada e não some.
w.definirOcupada(false);
w.novaMsg('user', 'oi');
w._recolherAtividade();
assert.deepEqual(ordem(), ['user:faz a tarefa', 'user:oi']);

// Mensagem do Vitor ENQUANTO um comando roda: o comando não pode virar
// "Interrompido"; o resultado dele fecha a etapa no trecho de cima.
fluxo.innerHTML = '';
w.ESTADO.trechosAtividade = []; w.ESTADO.progresso = null;
w.novaMsg('user', 'tarefa longa');
w.progresso('inicio');
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'sleep 25' } });
w.novaMsg('user', 'chegou?');
const [rodando] = w.$$('.progresso', fluxo);
assert.doesNotMatch(rodando.textContent, /Interrompido/, 'fala do Vitor não interrompe a etapa');
assert.equal(w.$$('.passo.trabalhando', rodando).length, 1, 'etapa continua rodando');
w.progresso('resultado', { nome: 'executar_terminal', ok: true, resultado: 'pronto' });
assert.match(rodando.textContent, /Concluído/);
assert.doesNotMatch(rodando.textContent, /Interrompido/);
assert.ok(!rodando.classList.contains('trabalhando'), 'trecho fecha quando a etapa termina');
assert.deepEqual(ordem(), ['user:tarefa longa', 'atividade', 'user:chegou?'],
  'resultado atrasado não abre painel vazio embaixo');
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'uptime' } });
assert.deepEqual(ordem(), ['user:tarefa longa', 'atividade', 'user:chegou?', 'atividade']);
w.progresso('resultado', { nome: 'executar_terminal', ok: true, resultado: 'ok' });
w.progresso('fim');
assert.deepEqual(ordem(), ['user:tarefa longa'], 'mensagem do meio some no fim da tarefa');

// Resposta final chegando antes do 'fim' também recolhe a fala do meio.
fluxo.innerHTML = '';
w.ESTADO.trechosAtividade = []; w.ESTADO.progresso = null; w.ESTADO.falasDuranteTarefa = [];
w.novaMsg('user', 'outra tarefa');
w.progresso('inicio');
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'ls' } });
w.novaMsg('user', 'e aí?');
assert.equal(w.$$('.fala-durante-tarefa', fluxo).length, 1);
w._recolherAtividade();
assert.deepEqual(ordem(), ['user:outra tarefa']);
console.log('ok ordem fala durante tarefa');
