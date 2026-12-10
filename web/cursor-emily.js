// Cursor animado da Emily: seta escura de cantos arredondados, contorno claro e
// brilho na cor de destaque. Anda por uma curva com mola, inclina no sentido do
// movimento e pulsa ao clicar. Ideia inspirada no cursor do agente do ChatGPT
// Desktop; a implementação é própria.
//
// Uso:
//   const c = CursorEmily.criar(container, {cor: 'var(--acento)'});
//   c.ir(x, y)            // anima até (x, y), em px do container
//   c.clicar()            // pulso de clique na posição atual
//   c.mostrar(bool); c.destruir();
(function (raiz) {
  'use strict';

  // Seta larga com entalhe na base (mesma silhueta de cursor_overlay_windows.py);
  // a ponta (hotspot) fica em (3, 2.5). O stroke redondo arredonda os cantos.
  const SETA = 'M3 2.5 L9.6 20.1 L13.5 13 L19.5 9.1 Z';
  const PONTA_X = 3, PONTA_Y = 2.5;
  const INCLINACAO_REPOUSO = -8;  // graus: a seta descansa levemente inclinada
  const PASSO = 1 / 240;          // integração da mola em passos fixos

  function mola(valor, resposta, amortecimento) {
    return {valor, alvo: valor, vel: 0, resposta, amortecimento};
  }

  // Mola criticamente amortecida parametrizada como no SwiftUI: "resposta" é o
  // período em segundos e "amortecimento" a fração (1 = sem oscilar).
  function avancar(m, dt) {
    const k = Math.min((2 * Math.PI / Math.max(m.resposta, 0.001)) ** 2, 1 / (2 * PASSO * PASSO));
    const c = 2 * Math.sqrt(k) * m.amortecimento;
    for (let t = 0; t < dt; t += PASSO) {
      const forca = (m.alvo - m.valor) * k - m.vel * c;
      m.vel += forca * PASSO;
      m.valor += m.vel * PASSO;
    }
    if (Math.abs(m.alvo - m.valor) < 0.05 && Math.abs(m.vel) < 0.5) { m.valor = m.alvo; m.vel = 0; }
  }

  function parado(m) { return m.valor === m.alvo && m.vel === 0; }

  function bezier(p0, p1, p2, p3, t) {
    const u = 1 - t;
    return {
      x: u * u * u * p0.x + 3 * u * u * t * p1.x + 3 * u * t * t * p2.x + t * t * t * p3.x,
      y: u * u * u * p0.y + 3 * u * u * t * p1.y + 3 * u * t * t * p2.y + t * t * t * p3.y,
    };
  }

  // Curva de um ponto a outro: sai reta, faz um arco suave para o lado e chega
  // "de cima", como uma mão que mira antes de clicar. Distâncias curtas vão
  // quase retas para não parecer que o cursor dá voltas.
  function curva(inicio, fim) {
    const dx = fim.x - inicio.x, dy = fim.y - inicio.y;
    const dist = Math.hypot(dx, dy);
    if (dist < 1) return null;
    const nx = -dy / dist, ny = dx / dist;            // normal à reta
    const lado = (dx >= 0) === (dy >= 0) ? 1 : -1;     // arco para o lado "de fora"
    const arco = Math.min(120, dist * 0.18) * lado;
    return {
      p0: inicio,
      p1: {x: inicio.x + dx * 0.3 + nx * arco, y: inicio.y + dy * 0.3 + ny * arco},
      p2: {x: fim.x - dx * 0.12 + nx * arco * 0.25, y: fim.y - dy * 0.12 - Math.abs(arco) * 0.15},
      p3: fim,
      dist,
    };
  }

  function criar(container, opcoes = {}) {
    const cor = opcoes.cor || 'var(--acento, #c96442)';
    const camada = document.createElement('div');
    camada.className = 'cursor-emily-camada';
    camada.setAttribute('aria-hidden', 'true');
    const corpo = document.createElement('div');
    corpo.className = 'cursor-emily';
    corpo.style.setProperty('--cursor-emily-cor', cor);
    corpo.innerHTML =
      `<svg viewBox="0 0 24 24" width="26" height="26"><path d="${SETA}"/></svg>` +
      '<span class="cursor-emily-pulso"></span>';
    camada.appendChild(corpo);
    container.appendChild(camada);
    const pulso = corpo.querySelector('.cursor-emily-pulso');

    const estado = {
      x: mola(0, 0.16, 0.9), y: mola(0, 0.16, 0.9),
      giro: mola(INCLINACAO_REPOUSO, 0.12, 0.85),
      escala: mola(1, 0.1, 0.7),
      visivel: mola(0, 0.3, 1),
      caminho: null, progresso: mola(0, 0.3, 0.92),
      posicionado: false,
    };
    let quadro = 0, ultimo = 0, destruido = false;

    function desenhar() {
      const v = Math.max(0, Math.min(1, estado.visivel.valor));
      const s = estado.escala.valor * (0.6 + 0.4 * v);
      corpo.style.opacity = v.toFixed(3);
      corpo.style.transform =
        `translate3d(${(estado.x.valor - PONTA_X).toFixed(2)}px, ${(estado.y.valor - PONTA_Y).toFixed(2)}px, 0)` +
        ` rotate(${estado.giro.valor.toFixed(2)}deg) scale(${s.toFixed(3)})`;
    }

    function passo(agora) {
      quadro = 0;
      if (destruido) return;
      const dt = Math.min(0.05, ultimo ? (agora - ultimo) / 1000 : 1 / 60);
      ultimo = agora;
      if (estado.caminho) {
        avancar(estado.progresso, dt);
        const t = Math.max(0, Math.min(1, estado.progresso.valor));
        const p = bezier(estado.caminho.p0, estado.caminho.p1, estado.caminho.p2, estado.caminho.p3, t);
        const antes = {x: estado.x.alvo, y: estado.y.alvo};
        estado.x.alvo = p.x; estado.y.alvo = p.y;
        // Inclina no sentido do movimento, devolvendo a inclinação de repouso no fim.
        const vx = p.x - antes.x, vy = p.y - antes.y;
        if (Math.hypot(vx, vy) > 0.4 && t < 0.92) {
          const angulo = Math.atan2(vy, vx) * 180 / Math.PI;
          estado.giro.alvo = INCLINACAO_REPOUSO + Math.max(-28, Math.min(28, (angulo - 60) * 0.18));
          estado.escala.alvo = 1 - Math.min(0.12, Math.hypot(vx, vy) / 120);
        } else {
          estado.giro.alvo = INCLINACAO_REPOUSO;
          estado.escala.alvo = 1;
        }
        if (t >= 0.999 && parado(estado.progresso)) estado.caminho = null;
      }
      for (const m of [estado.x, estado.y, estado.giro, estado.escala, estado.visivel]) avancar(m, dt);
      desenhar();
      const ativo = estado.caminho || ![estado.x, estado.y, estado.giro, estado.escala, estado.visivel].every(parado);
      if (ativo) agendar(); else ultimo = 0;
    }

    function agendar() {
      if (!quadro && !destruido) quadro = requestAnimationFrame(passo);
    }

    return {
      ir(x, y) {
        const fim = {x: Number(x) || 0, y: Number(y) || 0};
        estado.visivel.alvo = 1;
        if (!estado.posicionado) {
          // Primeira aparição: surge no lugar, sem viajar do canto.
          estado.posicionado = true;
          for (const [m, v] of [[estado.x, fim.x], [estado.y, fim.y]]) { m.valor = m.alvo = v; m.vel = 0; }
          estado.escala.valor = 0.6;
          agendar();
          return;
        }
        const c = curva({x: estado.x.valor, y: estado.y.valor}, fim);
        if (!c) return;
        estado.caminho = c;
        // Viagens longas levam mais tempo, mas nunca ficam lentas.
        estado.progresso = mola(0, Math.min(0.55, 0.18 + c.dist / 2600), 0.92);
        estado.progresso.alvo = 1;
        estado.x.resposta = estado.y.resposta = 0.07;
        agendar();
      },
      clicar() {
        estado.escala.valor = 0.82; estado.escala.vel = 0; estado.escala.alvo = 1;
        pulso.classList.remove('ativo'); void pulso.offsetWidth; pulso.classList.add('ativo');
        agendar();
      },
      mostrar(sim) { estado.visivel.alvo = sim ? 1 : 0; agendar(); },
      destruir() {
        destruido = true;
        if (quadro) cancelAnimationFrame(quadro);
        camada.remove();
      },
      // Para testes: a posição em que o cursor está agora.
      posicao() { return {x: estado.x.valor, y: estado.y.valor}; },
    };
  }

  const api = {criar, curva, bezier};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else raiz.CursorEmily = api;
})(typeof window !== 'undefined' ? window : globalThis);
