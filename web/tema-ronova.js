/* Tema Ronova: o olhar dela.
   Desenha os olhos (SVG) e dá vida a eles: dentro da janela eles seguem o mouse o tempo
   todo; com o mouse fora, olham rápido pra todo lado. Piscam (às vezes devagar, como no
   jogo) e abrem aos poucos quando aparecem. Tudo isso só existe com
   <html data-tema="ronova">; no tema padrão a página não recebe olho nenhum.
   As regras visuais ficam em tema-ronova-olhos.css. */
(() => {
  'use strict';

  const AMENDOA = 'M6 30C34 4 86 4 114 30 86 56 34 56 6 30Z';
  const REDONDO = 'M8 30C26 8 94 8 112 30 94 52 26 52 8 30Z';
  const reduzir = () => !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
  const rnd = (a, b) => a + Math.random() * (b - a);
  const limitar = (v, a, b) => Math.max(a, Math.min(b, v));
  const mouse = { x: 0, y: 0, dentro: false };
  const seguidores = new Set();
  let observador = null;
  let agendado = 0;
  let quadro = 0;

  /* ── Desenho ─────────────────────────────────────────────────── */

  // Gradientes, recortes e as linhas fluidas da fenda ficam num sprite único.
  function garantirSprite() {
    if (document.getElementById('ronova-sprite')) return;
    const div = document.createElement('div');
    div.innerHTML = `<svg id="ronova-sprite" xmlns="http://www.w3.org/2000/svg" width="0" height="0"
      style="position:absolute;width:0;height:0;overflow:hidden" aria-hidden="true" focusable="false"><defs>
      <radialGradient id="rn-iris" cx="50%" cy="50%" r="50%">
        <stop offset="0" stop-color="#ff5062"/><stop offset=".34" stop-color="#e0182f"/>
        <stop offset=".74" stop-color="#8a0c1f"/><stop offset="1" stop-color="#2a0309"/></radialGradient>
      <radialGradient id="rn-esclera" cx="50%" cy="38%" r="78%">
        <stop offset="0" stop-color="#fff6f6"/><stop offset=".7" stop-color="#f1d6d9"/>
        <stop offset="1" stop-color="#c590a0"/></radialGradient>
      <linearGradient id="rn-sombra" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#12020a" stop-opacity=".62"/><stop offset=".42" stop-color="#12020a" stop-opacity="0"/>
        <stop offset="1" stop-color="#12020a" stop-opacity=".4"/></linearGradient>
      <radialGradient id="rn-brilho-fenda" cx="50%" cy="50%" r="50%">
        <stop offset="0" stop-color="#d42c3b" stop-opacity=".42"/><stop offset=".6" stop-color="#8a0c1f" stop-opacity=".16"/>
        <stop offset="1" stop-color="#8a0c1f" stop-opacity="0"/></radialGradient>
      <clipPath id="rn-amendoa"><path d="${AMENDOA}"/></clipPath>
      <clipPath id="rn-redondo"><path d="${REDONDO}"/></clipPath>
      <g id="rn-lado" fill="none" stroke-linecap="round" stroke-linejoin="round">
        <path d="M52 164C32 144 14 122 -4 96" stroke="#c4182e" stroke-width="4.4" opacity=".85"/>
        <path d="M70 152C54 124 50 98 62 72" stroke="#d42c3b" stroke-width="3.2" opacity=".82"/>
        <path d="M98 138C92 110 104 88 130 70" stroke="#ef4b5a" stroke-width="1.8" opacity=".6"/>
        <path d="M30 176C16 176 4 170 -12 158" stroke="#d42c3b" stroke-width="2.2" opacity=".7"/>
        <path d="M54 190C32 214 18 240 6 272" stroke="#b3122a" stroke-width="3.6" opacity=".85"/>
        <path d="M76 204C64 232 66 256 84 284" stroke="#d42c3b" stroke-width="2.8" opacity=".8"/>
        <path d="M110 218C112 244 128 264 158 286" stroke="#ef4b5a" stroke-width="1.7" opacity=".6"/>
        <path d="M132 160C120 140 118 120 126 96" stroke="#b3122a" stroke-width="2.2" opacity=".6"/>
      </g></defs></svg>`;
    document.body.appendChild(div.firstElementChild);
  }

  // Olho de amêndoa (o grande) ou redondo (os pequenos): íris vermelha facetada, brilho em
  // estrela no centro, esclera clara com sombra de pálpebra e contorno vermelho.
  function olhoSvg(classe = '') {
    const redondo = classe.includes('redondo');
    const P = redondo ? REDONDO : AMENDOA;
    const clip = redondo ? 'rn-redondo' : 'rn-amendoa';
    const R = redondo ? 15 : 21.5;
    const k = (R / 21.5).toFixed(3);
    const facetas = Array.from({ length: 10 }, (_, i) => {
      const a = i * Math.PI / 5;
      const c = n => (n).toFixed(1);
      return `M${c(60 + Math.cos(a) * R * .4)} ${c(30 + Math.sin(a) * R * .4)}` +
             `L${c(60 + Math.cos(a) * R)} ${c(30 + Math.sin(a) * R)}`;
    }).join('');
    const cilios = redondo ? '' :
      `<path d="M114 30 126 21M114 30 128 33M6 30-6 21M6 30-8 33" stroke="#d42c3b" stroke-width="2.2"
             stroke-linecap="round" fill="none"/>`;
    return `<svg class="olho-ronova ${classe}" viewBox="-8 -2 136 64" aria-hidden="true" focusable="false">
      <g class="o-abertura">
        <path d="${P}" fill="url(#rn-esclera)"/>
        <g clip-path="url(#${clip})">
          <g class="o-iris">
            <circle cx="60" cy="30" r="${R}" fill="url(#rn-iris)"/>
            <path d="${facetas}" stroke="#2a0309" stroke-opacity=".5" stroke-width=".8" fill="none"/>
            <circle cx="60" cy="30" r="${R}" fill="none" stroke="#2a0309" stroke-width="${redondo ? 2 : 2.6}"/>
            <circle cx="60" cy="30" r="${(R * .37).toFixed(1)}" fill="#16030b"/>
            <g class="o-brilho" transform="translate(60 30) scale(${k}) translate(-60 -30)">
              <path d="M60 13 62.4 27.6 77 30 62.4 32.4 60 47 57.6 32.4 43 30 57.6 27.6Z" fill="#fff"/>
              <path d="M60 20.5 61.2 28.8 69.5 30 61.2 31.2 60 39.5 58.8 31.2 50.5 30 58.8 28.8Z"
                    transform="rotate(45 60 30)" fill="#ffd0d5" opacity=".85"/>
            </g>
          </g>
          <path d="${P}" fill="url(#rn-sombra)"/>
        </g>
        <path d="${P}" fill="none" stroke="#d42c3b" stroke-width="${redondo ? 2.4 : 2.9}" stroke-linejoin="round"/>
        ${cilios}
      </g></svg>`;
  }

  /* ── Vida: seguir o mouse, olhar, piscar, abrir ───────────────── */

  function velocidade(svg) {
    const status = svg.closest('.status');
    if (status) {
      return ({ pensando: 2.4, ocupada: 2.2, gravando: 1.9, ouvindo: 1.9, monitorando: 2, falando: 1.3,
                erro: 0.6, aguardando: 0.55 })[status.dataset.e] || 1;
    }
    if (svg.closest('.indicador-espera')) return 2.6;
    return 1.4;
  }

  function agendar(est, ms, fn) {
    const t = setTimeout(() => {
      est.timers.delete(t);
      if (!est.svg.isConnected) return desligarOlho(est);
      // Aba escondida ou olho fora de vista: espera sem gastar nada.
      if (document.hidden || !est.svg.getClientRects().length) return agendar(est, 900, fn);
      fn();
    }, ms);
    est.timers.add(t);
  }

  function desligarOlho(est) {
    est.timers.forEach(clearTimeout);
    est.timers.clear();
    seguidores.delete(est);
  }

  // Com o mouse dentro da janela, todo olho aponta pra ele: quanto mais perto, menos a íris anda.
  function seguirMouse() {
    quadro = 0;
    if (!mouse.dentro) return;
    seguidores.forEach(est => {
      const svg = est.svg;
      if (!svg.isConnected) { seguidores.delete(est); return; }
      const r = svg.getBoundingClientRect();
      if (!r.width) return;
      const dx = mouse.x - (r.left + r.width / 2);
      const dy = mouse.y - (r.top + r.height / 2);
      const alcance = Math.max(r.width * 1.7, 150);
      const s = svg.style;
      s.setProperty('--olhar', '75ms');
      s.setProperty('--gx', (limitar(dx / alcance, -1, 1) * est.ax).toFixed(1));
      s.setProperty('--gy', (limitar(dy / (alcance * .75), -1, 1) * est.ay).toFixed(1));
    });
  }

  function olhar(est) {
    if (mouse.dentro) return agendar(est, 260, () => olhar(est));      // quem manda é o mouse
    const vel = velocidade(est.svg);
    const sorte = Math.random();
    const gx = sorte < 0.2 ? 0 : rnd(-est.ax, est.ax);
    const gy = sorte < 0.2 ? 0 : rnd(-est.ay, est.ay);
    const s = est.svg.style;
    s.setProperty('--olhar', Math.round(rnd(60, 120) / Math.sqrt(vel)) + 'ms');
    s.setProperty('--gx', gx.toFixed(1));
    s.setProperty('--gy', gy.toFixed(1));
    // Às vezes duas olhadas seguidas, bem rápidas, como quem varre o lugar.
    const pausa = Math.random() < 0.22 ? rnd(70, 160) : rnd(220, 1000) / vel;
    agendar(est, pausa, () => olhar(est));
  }

  function fechar(svg, ms, ate) {
    svg.style.setProperty('--pisc-ms', ms + 'ms');
    svg.style.setProperty('--piscar', ate);
  }

  function piscar(est) {
    agendar(est, rnd(1700, 6200), () => {
      const lenta = Math.random() < 0.13;
      fechar(est.svg, lenta ? 240 : 65, lenta ? 0.03 : 0.06);
      setTimeout(() => {
        fechar(est.svg, lenta ? 380 : 110, 1);
        if (!lenta && Math.random() < 0.2) {      // piscada dupla
          setTimeout(() => fechar(est.svg, 65, 0.06), 190);
          setTimeout(() => fechar(est.svg, 110, 1), 300);
        }
      }, lenta ? 520 : 95);
      piscar(est);
    });
  }

  function vivificar(svg, { ax = 16, ay = 5, abrirEm = -1 } = {}) {
    if (!svg || svg.dataset.vivo) return;
    svg.dataset.vivo = '1';
    if (reduzir()) return;                        // parado, aberto, olhando em frente
    const est = { svg, ax, ay, timers: new Set() };
    seguidores.add(est);
    if (abrirEm >= 0) {                           // nasce fechado e abre devagar
      fechar(svg, 0, 0.03);
      setTimeout(() => { fechar(svg, 520, 1); olhar(est); piscar(est); }, abrirEm);
    } else {
      agendar(est, rnd(0, 700), () => olhar(est));
      piscar(est);
    }
  }

  /* ── A fenda da tela inicial ─────────────────────────────────── */

  // Caixa 860 x 232 (y de 60 a 292): larga e baixa, para caber no espaço que o avatar ocupava
  // sem esticar a tela. O centro da pálpebra fica em y=176, o meio exato da caixa.
  const FENDA_W = 860, FENDA_Y0 = 60, FENDA_H = 232;
  const LID = 'M40 176C140 104 300 92 430 92 560 92 720 104 820 176 720 248 560 260 430 260 300 260 140 248 40 176Z';
  const LID_DENTRO = 'M84 176C170 120 310 106 430 106 550 106 690 120 776 176 690 232 550 246 430 246 310 246 170 232 84 176Z';
  const SOQUETE = 'M296 176C346 130 514 130 564 176 514 222 346 222 296 176Z';

  function fendaSvg() {
    return `<svg class="fenda-forma" viewBox="0 ${FENDA_Y0} ${FENDA_W} ${FENDA_H}" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
      <ellipse cx="430" cy="176" rx="430" ry="118" fill="url(#rn-brilho-fenda)"/>
      <g class="fenda-fluxo"><use href="#rn-lado"/><use href="#rn-lado" transform="translate(860 0) scale(-1 1)"/></g>
      <path d="${LID}" fill="#16050c" stroke="#d42c3b" stroke-width="4.6" stroke-linejoin="round"/>
      <path d="${LID_DENTRO}" fill="none" stroke="#8f1226" stroke-width="2.4" stroke-linejoin="round"/>
      <path d="M150 176C230 134 340 124 430 124 520 124 630 134 710 176" fill="none" stroke="#5a0a18" stroke-width="1.7"/>
      <path d="M150 176C230 218 340 228 430 228 520 228 630 218 710 176" fill="none" stroke="#5a0a18" stroke-width="1.7"/>
      <g stroke="#ef4b5a" stroke-width="3.2" stroke-linecap="round" fill="none">
        <path d="M416 90 422 62"/><path d="M442 90 450 70"/><path d="M392 94 386 76"/><path d="M468 92 478 78"/></g>
      <g class="fenda-pingos" fill="#d42c3b">
        <path d="M384 253 391 282 398 254Z"/><path d="M418 258 427 289 436 258Z"/>
        <path d="M452 257 459 281 466 255Z"/><path d="M490 251 495 271 501 248Z"/><path d="M356 247 360 267 366 244Z"/></g>
      <path d="${SOQUETE}" fill="#0a0206" stroke="#3b0714" stroke-width="3" stroke-linejoin="round"/></svg>`;
  }

  // [centro x, centro y, largura da amêndoa, redondo?]: a disposição da arte de referência.
  const OLHOS_FENDA = [
    [430, 176, 208, false],
    [292, 150, 40, true], [326, 204, 34, true], [236, 184, 28, true],
    [568, 150, 40, true], [536, 204, 36, true], [606, 186, 28, true], [494, 226, 28, true],
  ];

  function montarFenda() {
    const el = document.createElement('div');
    el.className = 'ronova-fenda olho-injetado';
    el.innerHTML = fendaSvg();
    OLHOS_FENDA.forEach(([x, y, larg, pequeno], i) => {
      const wrap = document.createElement('span');
      wrap.innerHTML = olhoSvg(pequeno ? 'olho-menor redondo' : 'olho-principal');
      const svg = wrap.firstElementChild;
      Object.assign(svg.style, {
        left: (x / FENDA_W * 100).toFixed(2) + '%',
        top: ((y - FENDA_Y0) / FENDA_H * 100).toFixed(2) + '%',
        width: (larg * 1.26 / FENDA_W * 100).toFixed(2) + '%',
      });
      el.appendChild(svg);
      vivificar(svg, pequeno ? { ax: 17, ay: 6, abrirEm: 480 + i * 130 } : { ax: 17, ay: 5.5, abrirEm: 260 });
    });
    return el;
  }

  /* ── Onde os olhos aparecem ──────────────────────────────────── */

  function injetar(alvo, html, onde = 'append') {
    const caixa = document.createElement('span');
    caixa.innerHTML = html;
    const no = caixa.firstElementChild;
    no.classList.add('olho-injetado');
    onde === 'prepend' ? alvo.prepend(no) : alvo.appendChild(no);
    return no;
  }

  function povoar() {
    agendado = 0;
    if (document.documentElement.dataset.tema !== 'ronova') return;
    garantirSprite();
    document.querySelectorAll('.hero:not([data-ronova])').forEach(h => {
      h.dataset.ronova = '1';
      h.prepend(montarFenda());
    });
    document.querySelectorAll('.tela.inicio:not([data-ronova])').forEach(t => {
      t.dataset.ronova = '1';
      const no = injetar(t, controleSomHtml());
      ligarControleSom(no);
      aplicarVolume();
    });
    document.querySelectorAll('.status:not([data-ronova])').forEach(s => {
      s.dataset.ronova = '1';
      injetar(s, `<span class="status-olho">${olhoSvg()}</span>`, 'prepend');
    });
    document.querySelectorAll('.msg.de-emily .msg-autor:not([data-ronova])').forEach(h => {
      h.dataset.ronova = '1';
      injetar(h, `<span class="msg-olho">${olhoSvg()}</span>`);
    });
    document.querySelectorAll('.indicador-espera .progresso-icone-simbolo:not([data-ronova])').forEach(s => {
      s.dataset.ronova = '1';
      injetar(s, olhoSvg('olho-espera'));
    });
    document.querySelectorAll('.cfg-side-topo:not([data-ronova])').forEach(s => {
      s.dataset.ronova = '1';
      injetar(s, `<span class="cfg-side-olho">${olhoSvg()}</span>`);
    });
    document.querySelectorAll('.cfg-cab:not([data-ronova])').forEach(s => {
      s.dataset.ronova = '1';
      injetar(s, `<span class="cfg-cab-olho">${olhoSvg()}</span>`);
    });
    // Todo olho que ainda não está vivo (inclusive o emblema do seletor de tema).
    document.querySelectorAll('.olho-ronova:not([data-vivo])').forEach(svg => {
      vivificar(svg, svg.closest('.indicador-espera') ? { ax: 14, ay: 4 } : { ax: 15, ay: 5 });
    });
  }

  function agendarPovoar() {
    if (agendado) return;
    agendado = setTimeout(povoar, 120);
  }

  function limpar() {
    seguidores.forEach(desligarOlho);
    seguidores.clear();
    document.querySelectorAll('.olho-injetado').forEach(n => n.remove());
    document.querySelectorAll('[data-ronova]').forEach(n => n.removeAttribute('data-ronova'));
    document.querySelectorAll('.olho-ronova[data-vivo]').forEach(n => n.removeAttribute('data-vivo'));
  }

  function sincronizar(ativo) {
    if (ativo) {
      iniciarMusica();
      povoar();
      if (!observador) {
        observador = new MutationObserver(agendarPovoar);
        observador.observe(document.body, { childList: true, subtree: true });
      }
    } else {
      pararMusica();
      if (observador) { observador.disconnect(); observador = null; }
      clearTimeout(agendado); agendado = 0;
      limpar();
    }
  }

  /* ── Música tema: "O Mors" em loop, com mudo e volume ────────── */

  const FAIXA = { video_id: 'Q-88qnPNWPI', titulo: 'O Mors' };
  const musica = {
    audio: null, ligada: false, aguardandoGesto: false, cedeu: false,
    volume: 0.35, mudo: false, tentando: false,
  };
  try {
    const v = parseFloat(localStorage.getItem('emily_tema_vol'));
    if (v >= 0 && v <= 1) musica.volume = v;
    musica.mudo = localStorage.getItem('emily_tema_mudo') === '1';
  } catch (_) { /* sem storage */ }

  // A janela da Emily roda em modo privado: o localStorage some ao fechar.
  // Quem guarda de verdade é a preferência local do PC (tema_musica_*).
  let gravacaoAgendada = 0;
  let salvoCarregado = null;
  const guardarMusica = () => {
    try {
      localStorage.setItem('emily_tema_vol', String(musica.volume));
      localStorage.setItem('emily_tema_mudo', musica.mudo ? '1' : '0');
    } catch (_) { /* sem storage */ }
    clearTimeout(gravacaoAgendada);
    // Arrastar o slider gera muitos eventos: grava só quando ele para.
    gravacaoAgendada = setTimeout(() => {
      if (typeof tenta === 'function') tenta('tema_musica_definir', musica.volume, musica.mudo);
    }, 400);
  };

  // Lê uma vez o estado salvo no PC e aplica antes de tocar.
  function carregarMusicaSalva() {
    if (salvoCarregado) return salvoCarregado;
    salvoCarregado = (async () => {
      if (typeof tenta !== 'function') return;
      const est = await tenta('tema_musica_estado');
      if (!est || typeof est !== 'object') return;
      const v = Number(est.volume);
      if (Number.isFinite(v) && v >= 0 && v <= 1) musica.volume = v;
      musica.mudo = est.mudo === true;
      aplicarVolume();
    })();
    return salvoCarregado;
  }

  // Procura a faixa já baixada; se não estiver, pede o download (precisa de internet só uma vez).
  async function resolverFaixa() {
    if (typeof tenta !== 'function') return null;
    for (let i = 0; i < 40; i++) {
      const est = await tenta('music_offline_estado', i === 0);
      const f = est && est.faixas && est.faixas[FAIXA.video_id];
      if (f && f.estado === 'pronto' && f.url) return f.url;
      if (i === 0 && !(f && ['fila', 'baixando'].includes(f.estado))) await tenta('music_offline_baixar', [FAIXA]);
      if (f && ['erro', 'cancelado'].includes(f.estado)) return null;
      await new Promise(r => setTimeout(r, 3000));
    }
    return null;
  }

  function aplicarVolume() {
    if (musica.audio) {
      musica.audio.volume = musica.volume;
      musica.audio.muted = musica.mudo;
    }
    document.querySelectorAll('.tema-som').forEach(caixa => {
      caixa.dataset.mudo = String(musica.mudo || musica.volume === 0);
      const slider = caixa.querySelector('.tema-som-volume');
      if (slider) {
        if (document.activeElement !== slider) slider.value = String(Math.round(musica.volume * 100));
        slider.style.setProperty('--p', (musica.mudo ? 0 : musica.volume * 100) + '%');
      }
      const btn = caixa.querySelector('.tema-som-btn');
      if (btn) {
        btn.setAttribute('aria-pressed', String(musica.mudo));
        btn.setAttribute('aria-label', musica.mudo ? 'Ativar a música do tema' : 'Silenciar a música do tema');
        btn.title = musica.mudo ? 'Ativar a música do tema' : 'Silenciar a música do tema';
      }
    });
  }

  // O Emily Music tem prioridade: se algo está tocando lá, a música do tema espera.
  function playerOcupado() {
    try { return typeof Player !== 'undefined' && !!Player.tocando; } catch (_) { return false; }
  }

  function tocar() {
    const a = musica.audio;
    if (!a || !musica.ligada || playerOcupado()) return;
    const p = a.play();
    if (p && p.catch) p.catch(() => {
      if (musica.aguardandoGesto) return;
      // O navegador não deixa tocar sem um gesto seu: espera o primeiro clique ou tecla.
      musica.aguardandoGesto = true;
      const go = () => {
        musica.aguardandoGesto = false;
        document.removeEventListener('pointerdown', go, true);
        document.removeEventListener('keydown', go, true);
        tocar();
      };
      document.addEventListener('pointerdown', go, true);
      document.addEventListener('keydown', go, true);
    });
  }

  async function iniciarMusica() {
    if (musica.ligada || musica.tentando) return;
    musica.ligada = true;
    musica.tentando = true;
    try {
      await carregarMusicaSalva();
      if (!musica.ligada) return;
      if (!musica.audio) {
        const url = await (window.OlhosRonova.resolverFaixa || resolverFaixa)();
        if (!musica.ligada) return;                  // trocou de tema enquanto baixava
        if (!url) return;
        const a = new Audio(url);
        a.loop = true;
        a.preload = 'auto';
        musica.audio = a;
        a.addEventListener('ended', () => { if (musica.ligada) { a.currentTime = 0; tocar(); } });
      }
      aplicarVolume();
      tocar();
    } finally { musica.tentando = false; }
  }

  function pararMusica() {
    musica.ligada = false;
    if (!musica.audio) return;
    const a = musica.audio;
    // Sai suavemente em vez de cortar de uma vez.
    const alvo = a;
    const passo = setInterval(() => {
      if (alvo.volume > 0.04) alvo.volume = Math.max(0, alvo.volume - 0.04);
      else { clearInterval(passo); alvo.pause(); alvo.currentTime = 0; alvo.volume = musica.volume; }
    }, 40);
  }

  // Vigia o Emily Music: se você tocar algo lá, a trilha do tema pausa; ao terminar, volta.
  setInterval(() => {
    const a = musica.audio;
    if (!a || !musica.ligada) return;
    if (playerOcupado()) { if (!a.paused) { a.pause(); musica.cedeu = true; } }
    else if (musica.cedeu) { musica.cedeu = false; tocar(); }
  }, 1200);

  function controleSomHtml() {
    const pct = Math.round(musica.volume * 100);
    return `<div class="tema-som" data-mudo="${musica.mudo}">
      <button class="tema-som-btn" type="button" aria-pressed="${musica.mudo}" title="Silenciar a música do tema"
              aria-label="Silenciar a música do tema">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z"/>
          <path class="onda onda1" d="M15 9.2a4 4 0 010 5.6"/><path class="onda onda2" d="M17.6 6.8a7.4 7.4 0 010 10.4"/>
          <path class="risco" d="M15.5 9.5l5 5M20.5 9.5l-5 5"/></svg></button>
      <input class="tema-som-volume" type="range" min="0" max="100" step="1" value="${pct}"
             aria-label="Volume da música do tema"></div>`;
  }

  function ligarControleSom(caixa) {
    const btn = caixa.querySelector('.tema-som-btn');
    const slider = caixa.querySelector('.tema-som-volume');
    btn.onclick = () => {
      musica.mudo = !musica.mudo;
      if (!musica.mudo && musica.volume === 0) musica.volume = 0.35;
      guardarMusica(); aplicarVolume();
      if (!musica.mudo) tocar();
    };
    slider.oninput = () => {
      musica.volume = Number(slider.value) / 100;
      musica.mudo = musica.volume === 0;
      guardarMusica(); aplicarVolume();
    };
  }

  /* ── Troca de tema: o olho abre por cima da tela ─────────────── */

  function transicao(paraRonova, aplicar) {
    if (reduzir()) { aplicar(); return; }
    garantirSprite();
    const v = document.createElement('div');
    v.className = 'tema-vinheta';
    v.dataset.para = paraRonova ? 'ronova' : 'padrao';
    if (paraRonova) v.innerHTML = olhoSvg('vinheta-olho');
    const olho = v.querySelector('.olho-ronova');
    if (olho) fechar(olho, 0, 0.03);
    document.body.appendChild(v);
    requestAnimationFrame(() => v.classList.add('fecha'));
    setTimeout(() => {
      aplicar();
      if (olho) {
        fechar(olho, 560, 1);
        olho.style.setProperty('--olhar', '90ms');
        olho.style.setProperty('--gx', '-14');
        setTimeout(() => olho.style.setProperty('--gx', '12'), 360);
        setTimeout(() => olho.style.setProperty('--gx', '0'), 620);
      }
    }, 380);
    setTimeout(() => { v.classList.remove('fecha'); v.classList.add('abre'); }, paraRonova ? 900 : 480);
    setTimeout(() => v.remove(), paraRonova ? 1800 : 1200);
  }

  document.addEventListener('mousemove', e => {
    mouse.x = e.clientX; mouse.y = e.clientY; mouse.dentro = true;
    if (!quadro && seguidores.size) quadro = requestAnimationFrame(seguirMouse);
  }, { passive: true });
  // Mouse fora da janela: os olhos voltam a olhar sozinhos.
  document.documentElement.addEventListener('mouseleave', () => { mouse.dentro = false; });
  window.addEventListener('blur', () => { mouse.dentro = false; });

  window.OlhosRonova = { svg: olhoSvg, vivificar, sincronizar, transicao, garantirSprite, resolverFaixa, musica, carregarMusicaSalva };
  garantirSprite();
  if (document.documentElement.dataset.tema === 'ronova') sincronizar(true);
})();
