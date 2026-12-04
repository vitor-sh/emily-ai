'use strict';
// A tela só desenha eventos do turno no chat dono da tarefa; nos outros ela
// apenas marca a conversa como "executando" e espera o replay ao voltar.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const app = fs.readFileSync('web/app.js', 'utf8');

const ini = app.indexOf('const EVENTOS_DO_TURNO');
assert.ok(ini > 0, 'EVENTOS_DO_TURNO existe');
const fimSet = app.indexOf(']);', ini) + 3;
const blocoOn = app.slice(app.indexOf('window.Emily = {'), app.indexOf("case 'xadrez_abrir'"));
assert.ok(blocoOn.includes('EVENTOS_DO_TURNO.has(evento)'), 'on() filtra eventos do turno');

const chamadas = [];
const ESTADO = { atual: 'outro', tela: 'chat', turnoCid: null };
const desenharConversas = () => chamadas.push('lista');
const definirOcupada = v => chamadas.push(`ocupada:${v}`);
const toast = t => chamadas.push(`toast:${t}`);
const recarregarConversas = () => chamadas.push('recarregar');
const progresso = f => chamadas.push(`progresso:${f}`);
const aplicarStatus = e => chamadas.push(`status:${e}`);

const on = new Function('ESTADO', 'desenharConversas', 'definirOcupada', 'toast',
  'recarregarConversas', 'progresso', 'aplicarStatus', `
  ${app.slice(ini, fimSet)}
  let _restaurandoChat = null, _replayChat = null;
  return function on(evento, dados) {
    const d = dados || {};
    ${blocoOn.slice(blocoOn.indexOf('if (d.cid && EVENTOS_DO_TURNO'), blocoOn.indexOf('switch (evento)'))}
    switch (evento) {
      ${app.slice(app.indexOf("case 'turno_ao_vivo_fim'"), app.indexOf("case 'xadrez_abrir'"))}
      case 'progresso': progresso(d.fase); break;
      case 'status': aplicarStatus(d.estado); break;
    }
  };`)(ESTADO, desenharConversas, definirOcupada, toast, recarregarConversas, progresso, aplicarStatus);

// Vitor está em "outro": evento da tarefa não desenha, só marca a lista.
on('progresso', { cid: 'tarefa', fase: 'ferramenta' });
assert.equal(ESTADO.turnoCid, 'tarefa');
assert.deepEqual(chamadas, ['lista']);

// Fora do chat (configurações), também não desenha.
chamadas.length = 0; ESTADO.tela = 'config'; ESTADO.atual = 'tarefa';
on('status', { cid: 'tarefa', estado: 'pensando' });
assert.deepEqual(chamadas, []);

// No chat da tarefa, desenha normal.
ESTADO.tela = 'chat';
on('progresso', { cid: 'tarefa', fase: 'resultado' });
assert.deepEqual(chamadas, ['progresso:resultado']);

// Fim da tarefa vista de outro chat: libera o botão e avisa.
chamadas.length = 0; ESTADO.atual = 'outro';
on('turno_ao_vivo_fim', { cid: 'tarefa' });
assert.equal(ESTADO.turnoCid, null);
assert.ok(chamadas.includes('ocupada:false'));
assert.ok(chamadas.some(c => c.startsWith('toast:')));
console.log('ok turno em segundo plano (UI)');
