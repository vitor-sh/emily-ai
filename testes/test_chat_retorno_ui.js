'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const app = fs.readFileSync('web/app.js', 'utf8');
const trecho = app.slice(app.indexOf('const EVENTOS_DO_TURNO'), app.indexOf('function mostrarTurnoPendente'));
const receber = app.slice(app.indexOf("if (evento === 'msg' && d.origem_voz"), app.indexOf("case 'xadrez_abrir'"));
const assumirTurno = app.slice(app.indexOf('function assumirTurnoAtivo'), app.indexOf('async function sincronizarTurnoAtivo'));
const montar = new Function('tenta', `
  let _navegacaoGeracao = 0, _restaurandoChat = null, _replayChat = null;
  const ESTADO = {atual:'a', tela:'config'};
  const log = [];
  const emilyFecha = () => {}, digitando = () => {}, definirOcupada = () => {};
  const desenharConversas = () => {}, recarregarConversas = () => {};
  const _atualizarBotaoEnviar = () => {};
  ${assumirTurno}
  const toast = t => log.push(t);
  const irPara = tela => { ++_navegacaoGeracao; ESTADO.tela = tela; _restaurandoChat = _replayChat = null; };
  const desenharHistorico = msgs => log.push(msgs.map(m=>m.texto).join('|'));
  const mostrarTurnoPendente = () => log.push('pendente');
  const pintarProgressoAtualizacao = () => {};
  const window = {Emily:{on(evento, d) {
    ${receber}
    case 'progresso': log.push(d.fase); break;
    case 'msg': log.push(d.texto); break;
    }
  }}};
  ${trecho}
  return {ESTADO, log, irPara, abrirConversa, voltarAoChat, voltarAoInicio, on: window.Emily.on};
`);
const msg = texto => ({texto,papel:'user',indice:0});
const ev = (fase, turno_seq) => ({cid:'a', fase, turno_seq});
const tick = () => new Promise(resolve => setImmediate(resolve));
(async () => {
  let snapshot;
  const ui = montar(async(m,cid) => {
    if (m === 'abrir_conversa') return cid === 'falha' ? null : [msg('Histórico '+cid)];
    if (m === 'turno_ao_vivo' && cid === 'a') return new Promise(resolve => {snapshot=resolve;});
    return [];
  });
  const abrir = ui.voltarAoChat();
  await tick();
  ui.on('progresso', ev('ferramenta', 1));
  ui.on('progresso', ev('resultado', 2));
  snapshot([{e:'progresso', d:ev('ferramenta', 1)}]);
  await abrir;
  ui.on('progresso', ev('ferramenta', 1));
  assert.deepEqual(ui.log, ['Histórico a','ferramenta','resultado']);
  ui.irPara('code');
  await ui.abrirConversa('b');
  assert.equal(ui.ESTADO.tela,'chat');
  assert.equal(ui.ESTADO.atual,'b');
  await ui.abrirConversa('falha');
  assert.equal(ui.ESTADO.atual,'b');
  assert.equal(ui.log.at(-2),'Histórico b');

  let responder, leituras=0;
  const terminou = montar(async m => {
    if (m === 'abrir_conversa') return ++leituras === 1 ? [msg('Pedido')] : [msg('Pedido'),msg('Resposta salva')];
    if (m === 'turno_ao_vivo') return new Promise(resolve => {responder=resolve;});
    return {};
  });
  const retorno = terminou.voltarAoChat();
  await tick();
  terminou.on('turno_ao_vivo_fim',{cid:'a'});
  responder([]);
  await retorno;
  assert.deepEqual(terminou.log, ['Pedido','Pedido|Resposta salva']);

  const corridas = {};
  const rapido = montar(async (m,cid) => m === 'abrir_conversa'
    ? new Promise(resolve => {corridas[cid]=resolve;}) : []);
  const a = rapido.abrirConversa('a');
  const b = rapido.abrirConversa('b');
  corridas.b([msg('Chat b')]);
  await b;
  corridas.a([msg('Chat a')]);
  await a;
  assert.deepEqual(rapido.log, ['Chat b']);
  let carregarAnterior;
  let ultimaRevisao;
  const home = montar(async (m,cid,revisao) => {
    if (m === 'abrir_conversa') {
      ultimaRevisao = revisao;
      return new Promise(resolve => {carregarAnterior = resolve;});
    }
    if (m === 'ir_tela_inicial') {
      assert.ok(cid > ultimaRevisao, 'a casinha recebe uma revisão mais recente');
      return true;
    }
    return [];
  });
  const abrindo = home.abrirConversa('anterior');
  home.voltarAoInicio();
  assert.equal(home.ESTADO.tela, 'inicio');
  assert.equal(home.ESTADO.atual, null, 'a seleção some sem esperar o backend');
  carregarAnterior([msg('Conversa anterior')]);
  await abrindo;
  assert.equal(home.ESTADO.tela, 'inicio');
  assert.equal(home.ESTADO.atual, null);
  assert.deepEqual(home.log, []);
  console.log('ok: retorno de menu, troca rápida, erro de carga, replay sem duplicação e fim durante a restauração');
})().catch(err => {console.error(err); process.exitCode=1;});


const voz = montar(async () => []);
voz.ESTADO.tela = 'inicio';
voz.ESTADO.atual = null;
voz.on('msg', {cid:'voz', origem_voz:true, novo_chat:true, texto:'Mensagem transcrita'});
voz.on('progresso', {cid:'voz', fase:'inicio', turno_seq:1, turno_id:'turno-voz'});
voz.on('progresso', {cid:'voz', fase:'ferramenta', turno_seq:2, turno_id:'turno-voz'});
assert.equal(voz.ESTADO.atual, 'voz');
assert.equal(voz.ESTADO.tela, 'chat');
assert.deepEqual(voz.log, ['Mensagem transcrita', 'inicio', 'ferramenta']);
voz.ESTADO.atual = 'outro-chat';
voz.on('msg', {cid:'voz', origem_voz:true, texto:'Mensagem de outro chat'});
assert.equal(voz.ESTADO.atual, 'outro-chat');
assert.equal(voz.log.length, 3);
