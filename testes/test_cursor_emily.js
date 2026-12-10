// Cursor animado da Emily (web/cursor-emily.js): curva, chegada e pulso.
const assert = require('assert');
const path = require('path');
const C = require(path.join(__dirname, '..', 'web', 'cursor-emily.js'));

// Curva: começa e termina nos pontos pedidos e arqueia para fora da reta.
const c = C.curva({x: 0, y: 0}, {x: 400, y: 300});
const meio = C.bezier(c.p0, c.p1, c.p2, c.p3, 0.5);
assert.deepStrictEqual(C.bezier(c.p0, c.p1, c.p2, c.p3, 0), {x: 0, y: 0});
const fim = C.bezier(c.p0, c.p1, c.p2, c.p3, 1);
assert.ok(Math.abs(fim.x - 400) < 1e-9 && Math.abs(fim.y - 300) < 1e-9);
const distanciaDaReta = Math.abs(meio.x * 300 - meio.y * 400) / 500;
assert.ok(distanciaDaReta > 10, 'a curva deve arquear, não ir reta');
assert.strictEqual(C.curva({x: 5, y: 5}, {x: 5.2, y: 5}), null);

// DOM mínimo para criar o cursor e simular quadros.
let fila = [], agora = 0;
global.requestAnimationFrame = f => { fila.push(f); return fila.length; };
global.cancelAnimationFrame = () => {};
function elemento() {
  return {
    style: {setProperty() {}}, classList: {add() {}, remove() {}}, children: [],
    setAttribute() {}, appendChild(f) { this.children.push(f); }, remove() { this.removido = true; },
    set innerHTML(v) { this._html = v; }, querySelector() { return elemento(); }, offsetWidth: 0,
  };
}
global.document = {createElement: elemento};
function rodar(segundos) {
  for (let t = 0; t < segundos * 60; t++) {
    const atuais = fila; fila = [];
    agora += 1000 / 60;
    atuais.forEach(f => f(agora));
  }
}
const container = elemento();
const cursor = C.criar(container, {cor: '#c96442'});
assert.strictEqual(container.children.length, 1);
cursor.ir(100, 100);
rodar(0.5);
assert.deepStrictEqual(cursor.posicao(), {x: 100, y: 100}, 'primeira aparição é no lugar');
cursor.ir(600, 400);
rodar(0.15);
const noCaminho = cursor.posicao();
assert.ok(noCaminho.x > 100 && noCaminho.x < 600, 'no meio da viagem');
rodar(1.5);
const chegou = cursor.posicao();
assert.ok(Math.abs(chegou.x - 600) < 0.5 && Math.abs(chegou.y - 400) < 0.5, `chegou: ${JSON.stringify(chegou)}`);
assert.strictEqual(fila.length, 0, 'parado: sem quadros agendados à toa');
cursor.clicar();
assert.ok(fila.length > 0);
cursor.destruir();
assert.ok(container.children[0].removido);
console.log('test_cursor_emily: ok');
