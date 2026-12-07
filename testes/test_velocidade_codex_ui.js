'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const src = fs.readFileSync('web/app.js', 'utf8');
let modelo = 'cx/gpt-6.2-sol';
let possivel = true;
let rapido = false;
let opcoes;
const aplicadas = [];
const ctx = vm.createContext({
  $: () => ({}), ICO: { raio: 'raio' }, ICONES_RACIOCINIO: {}, DETALHES_RACIOCINIO: {},
  pintarSeletores() {}, toast() {},
  abrirPop(_alvo, menu) { opcoes = menu; },
  async tenta(metodo, valor) {
    if (metodo === 'estado_modelo') return { modelo, provedor: 'openai', niveis: [],
      suporta_modo_rapido_codex: possivel, modo_rapido_codex: rapido };
    assert.equal(metodo, 'definir_modo_rapido_codex');
    aplicadas.push(valor);
    rapido = valor;
    return true;
  },
});
vm.runInContext(
  'let _provedorAtual, _modeloAtual, _racioAtual, _provedoresDisp, _modelosDisp, _niveisDisp;' +
  'let _codexRapidoDisponivel = false, _codexRapidoAtivo = false;' +
  src.slice(src.indexOf('async function carregarSeletores()'), src.indexOf('// Agrupa apenas na apresentação')) +
  src.slice(src.indexOf('function menuRaciocinio()'), src.indexOf('function menuAdd()')),
  ctx,
);

(async () => {
  await ctx.carregarSeletores();
  ctx.menuRaciocinio();
  assert.equal(opcoes[0].ativo, false);
  await opcoes[0].acao();
  modelo = 'cx/gpt-6.2-astra';
  await ctx.carregarSeletores();
  ctx.menuRaciocinio();
  assert.equal(opcoes[0].ativo, true, 'a mesma preferência vale para outro modelo GPT');
  await opcoes[0].acao();
  assert.deepEqual(aplicadas, [true, false]);
  modelo = 'modelo-de-outra-rota';
  possivel = false;
  await ctx.carregarSeletores();
  ctx.menuRaciocinio();
  assert.equal(opcoes.length, 0, 'o controle fica oculto fora da rota compatível');
  console.log('ok: modo rápido opt-in, compatibilidade e persistência ao trocar modelo');
})().catch(erro => { console.error(erro); process.exitCode = 1; });
