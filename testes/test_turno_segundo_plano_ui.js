'use strict';
// A tela só desenha eventos do turno no chat dono da tarefa; nos outros ela
// apenas marca a conversa como "executando" e espera o replay ao voltar.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const app = fs.readFileSync('web/app.js', 'utf8');
const html = fs.readFileSync('web/index.html', 'utf8');
assert.ok(html.indexOf('id="btn-parar-tarefa"') < html.indexOf('id="palco"'));

const ini = app.indexOf('const EVENTOS_DO_TURNO');
assert.ok(ini > 0, 'EVENTOS_DO_TURNO existe');
const fimSet = app.indexOf(']);', ini) + 3;
const blocoOn = app.slice(app.indexOf('window.Emily = {'), app.indexOf("case 'xadrez_abrir'"));
assert.ok(blocoOn.includes('EVENTOS_DO_TURNO.has(evento)'), 'on() filtra eventos do turno');

const chamadas = [];
const ESTADO = { atual: 'outro', tela: 'chat', turnoCid: null, anexos: [], turnoRevisao: 0 };
const desenharConversas = () => chamadas.push('lista');
const toast = t => chamadas.push(`toast:${t}`);
const recarregarConversas = () => chamadas.push('recarregar');
const progresso = f => chamadas.push(`progresso:${f}`);
const aplicarStatus = e => chamadas.push(`status:${e}`);

const botaoParar = { hidden: true };
const entrada = { value: '' };
const botaoEnviar = { dataset: {}, setAttribute() {} };
const $ = selector => ({'#btn-parar-tarefa': botaoParar, '#entrada': entrada, '#btn-enviar': botaoEnviar}[selector]);
const document = {hidden: false};
let pendente = null;
const tenta = async (m, id) => {
  if (m === 'turno_ativo_estado') return pendente;
  chamadas.push([m, id]);
  return { ok: true, turno: true };
};
const ui = new Function('ESTADO', 'desenharConversas', 'toast',
  'recarregarConversas', 'progresso', 'aplicarStatus', '$', 'tenta', 'document', `
  ${app.slice(ini, fimSet)}
  ${app.slice(app.indexOf('const _ICO_ENVIAR'), app.indexOf('const ANEXO_MAX_QTDE'))}
  const digitando = () => {};
  let _restaurandoChat = null, _replayChat = null;
  function on(evento, dados) {
    const d = dados || {};
    ${blocoOn.slice(blocoOn.indexOf('if (d.cid && EVENTOS_DO_TURNO'), blocoOn.indexOf('switch (evento)'))}
    switch (evento) {
      ${app.slice(app.indexOf("case 'turno_ao_vivo_fim'"), app.indexOf("case 'xadrez_abrir'"))}
      case 'progresso': progresso(d.fase); break;
      case 'status': aplicarStatus(d.estado); break;
    }
  }
  const window = {Emily:{on}};
  return {on, pararEmily, definirOcupada, sincronizarTurnoAtivo, _atualizarBotaoEnviar};`)(
    ESTADO, desenharConversas, toast, recarregarConversas, progresso, aplicarStatus, $, tenta, document);
const {on} = ui;

// Vitor está em "outro": evento da tarefa não desenha, só marca a lista.
on('turno_ao_vivo_inicio', { cid: 'tarefa', turno_id: 't1' });
assert.equal(ESTADO.turnoCid, 'tarefa');
assert.deepEqual(chamadas, ['lista']);
assert.equal(botaoParar.hidden, false);

// Fora do chat (configurações), também não desenha.
chamadas.length = 0; ESTADO.tela = 'config'; ESTADO.atual = 'tarefa';
on('status', { cid: 'tarefa', estado: 'pensando' });
assert.deepEqual(chamadas, []);
ui.definirOcupada(false);
assert.equal(botaoParar.hidden, false);

// No chat da tarefa, desenha normal.
ESTADO.tela = 'chat';
on('progresso', { cid: 'tarefa', fase: 'resultado' });
assert.deepEqual(chamadas, ['progresso:resultado']);

// Fim da tarefa vista de outro chat: libera o botão e avisa.
chamadas.length = 0; ESTADO.atual = 'outro';
on('turno_ao_vivo_fim', { cid: 'tarefa', turno_id:'t1' });
assert.equal(ESTADO.turnoCid, null);
assert.equal(ESTADO.ocupada, false);
assert.equal(botaoParar.hidden, true);
assert.ok(chamadas.some(c => c.startsWith('toast:')));

(async () => {
  ESTADO.tela = 'config';
  pendente = {cid:'tarefa', turno_id:'t2', parado:false};
  document.hidden = true;
  await ui.sincronizarTurnoAtivo();
  assert.equal(botaoParar.hidden, true);
  document.hidden = false;
  await ui.sincronizarTurnoAtivo();
  assert.equal(botaoParar.hidden, false, 'restaura ao voltar de janela minimizada');
  on('turno_ao_vivo_fim', {cid:'tarefa', turno_id:'t1'});
  assert.equal(botaoParar.hidden, false, 'fim atrasado não encerra outro turno');
  entrada.value = 'Quero enviar uma instrução';
  ui._atualizarBotaoEnviar();
  assert.equal(botaoEnviar.dataset.modo, 'enviar');
  assert.equal(botaoParar.hidden, false);
  await ui.pararEmily();
  assert.deepEqual(chamadas.at(-1), ['parar_tudo', 't2']);
  ui.definirOcupada(true);
  ui.definirOcupada(false);
  assert.equal(botaoParar.disabled, true, 'navegação não perde a parada em andamento');
  on('turno_ao_vivo_fim', {cid:'tarefa', turno_id:'t2', parado:true});
  assert.equal(botaoParar.hidden, true);
  on('progresso', {cid:'tarefa', turno_id:'t2'});
  assert.equal(botaoParar.hidden, true, 'evento atrasado não recria a tarefa');
  console.log('ok parar tarefa entre chats, configurações e ao restaurar a janela');
})().catch(err => {console.error(err); process.exitCode=1;});
