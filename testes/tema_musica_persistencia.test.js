// Música do tema Ronova: estado salvo no PC é aplicado ao abrir e gravado ao mexer.
const fs = require('fs');
const path = require('path');
const assert = require('assert');
const { JSDOM } = require('jsdom');

const js = fs.readFileSync(path.join(__dirname, '..', 'web', 'tema-ronova.js'), 'utf-8');

(async () => {
  const dom = new JSDOM('<!doctype html><html><body></body></html>', { runScripts: 'outside-only' });
  const w = dom.window;
  const chamadas = [];
  w.tenta = async (m, ...a) => {
    chamadas.push([m, ...a]);
    if (m === 'tema_musica_estado') return { volume: 0.72, mudo: true };
    return true;
  };
  w.eval(js);
  const { musica, carregarMusicaSalva } = w.OlhosRonova;
  assert.strictEqual(typeof carregarMusicaSalva, 'function');
  await carregarMusicaSalva();
  assert.strictEqual(musica.volume, 0.72, 'volume salvo não foi restaurado');
  assert.strictEqual(musica.mudo, true, 'mudo salvo não foi restaurado');
  // Segunda chamada não consulta de novo.
  await carregarMusicaSalva();
  assert.strictEqual(chamadas.filter(c => c[0] === 'tema_musica_estado').length, 1);

  console.log('ok: estado restaurado', JSON.stringify({ volume: musica.volume, mudo: musica.mudo }));
})().catch(e => { console.error(e); process.exit(1); });
