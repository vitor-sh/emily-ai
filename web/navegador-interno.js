/* Chromium isolado da Emily visto no painel lateral do chat.
   Referência: painel do navegador do ChatGPT Desktop (zoom por passos com
   aviso flutuante, esconder sem fechar, barra única com endereço no meio). */
let _niMontado = false;
let _niSuprimirAuto = false;
let _niLargura = 0;
let _niLiberarControle = null;
let _niAoMostrar = null;

// Os mesmos passos de zoom do Chrome e do ChatGPT.
const NI_ZOOM_PASSOS = [25, 33, 50, 67, 75, 80, 90, 100, 110, 125, 150, 175, 200, 250, 300];
const NI_CHAT_MIN = 380;     // o chat nunca fica mais estreito que isso
const NI_PAINEL_MIN = 360;

function restaurarAberturaAutomaticaNavegador() { _niSuprimirAuto = false; }

function _niLimitarLargura(valor) {
  const corpo = document.getElementById('corpo');
  const lateral = document.getElementById('lateral');
  const disponivel = corpo.clientWidth - (lateral?.getBoundingClientRect().width || 0);
  return Math.max(NI_PAINEL_MIN, Math.min(Math.round(valor), Math.max(NI_PAINEL_MIN, disponivel - NI_CHAT_MIN)));
}

function _niAplicarLargura(valor, salvar = false) {
  _niLargura = _niLimitarLargura(valor);
  document.documentElement.style.setProperty('--navegador-w', _niLargura + 'px');
  if (salvar) try { localStorage.setItem('emily-navegador-largura', String(_niLargura)); } catch (_) {}
}

function _niLarguraPadrao() {
  // Metade da área útil, como o painel lateral do ChatGPT abre.
  const corpo = document.getElementById('corpo');
  const lateral = document.getElementById('lateral');
  const disponivel = (corpo?.clientWidth || window.innerWidth) - (lateral?.getBoundingClientRect().width || 0);
  return disponivel * .5;
}

function _niBotao(aberto) {
  const botao = document.getElementById('btn-navegador-interno');
  botao.setAttribute('aria-expanded', String(aberto));
  botao.title = aberto ? 'Esconder navegador (a página continua aberta)' : 'Mostrar navegador ao lado do chat';
  botao.setAttribute('aria-label', botao.title);
}

function abrirPainelNavegador(automatico = false) {
  if (automatico && _niSuprimirAuto) return;
  if (!['chat', 'inicio'].includes(ESTADO.tela)) {
    if (automatico) return;
    irPara(ESTADO.cid ? 'chat' : 'inicio');
  }
  const painel = document.getElementById('navegador-painel');
  const divisor = document.getElementById('navegador-divisor');
  if (!_niLargura) {
    let salva = 0;
    try { salva = Number(localStorage.getItem('emily-navegador-largura')) || 0; } catch (_) {}
    _niAplicarLargura(salva || _niLarguraPadrao());
  } else _niAplicarLargura(_niLargura);
  painel.hidden = false;
  divisor.hidden = false;
  document.body.classList.add('navegador-aberto');
  document.body.classList.remove('navegador-escondido');
  _niBotao(true);
  if (!_niMontado) { montarNavegadorInterno(painel); _niMontado = true; }
  else if (_niAoMostrar) _niAoMostrar();
}

// Esconder não fecha nada: abas, login e o trabalho da Emily continuam.
function esconderPainelNavegador(manual = true) {
  if (manual) _niSuprimirAuto = true;
  if (_niLiberarControle) _niLiberarControle();
  document.getElementById('navegador-painel').hidden = true;
  document.getElementById('navegador-divisor').hidden = true;
  document.body.classList.remove('navegador-aberto');
  document.body.classList.toggle('navegador-escondido', _niMontado);
  _niBotao(false);
}
// Nome antigo, usado pela troca de tela no app.js.
function fecharPainelNavegador(manual = true) { esconderPainelNavegador(manual); }

function ligarPainelNavegador() {
  const botao = document.getElementById('btn-navegador-interno');
  botao.onclick = () => {
    if (document.body.classList.contains('navegador-aberto')) esconderPainelNavegador();
    else { _niSuprimirAuto = false; abrirPainelNavegador(); }
  };
  const divisor = document.getElementById('navegador-divisor');
  let arrastando = false;
  divisor.onpointerdown = e => {
    arrastando = true; divisor.setPointerCapture(e.pointerId);
    document.body.classList.add('navegador-redimensionando');
    e.preventDefault();
  };
  divisor.onpointermove = e => {
    if (!arrastando) return;
    _niAplicarLargura(document.getElementById('corpo').getBoundingClientRect().right - e.clientX);
  };
  const terminar = () => {
    if (!arrastando) return;
    arrastando = false; document.body.classList.remove('navegador-redimensionando');
    _niAplicarLargura(_niLargura, true);
  };
  divisor.onpointerup = terminar;
  divisor.onpointercancel = terminar;
  // Duplo clique no divisor volta para a metade da tela.
  divisor.ondblclick = () => _niAplicarLargura(_niLarguraPadrao(), true);
  window.addEventListener('resize', () => {
    if (_niLargura && document.body.classList.contains('navegador-aberto')) _niAplicarLargura(_niLargura);
  });
}

function montarNavegadorInterno(palco) {
  const ico = {
    voltar: '<path d="M15 6l-6 6 6 6"/>', avancar: '<path d="M9 6l6 6-6 6"/>',
    recarregar: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/>',
    parar: '<path d="M6 6l12 12M18 6L6 18"/>',
    cadeado: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    aviso: '<path d="M12 4l9 16H3z"/><path d="M12 10v4M12 17v.5"/>',
    busca: '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
    menos: '<path d="M6 12h12"/>', mais: '<path d="M12 6v12M6 12h12"/>',
    externo: '<path d="M14 5h5v5"/><path d="M19 5l-8 8"/><path d="M18 14v4a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h4"/>',
    esconder: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M14 4v16"/><path d="M9 10l-2 2 2 2"/>',
    globo: '<circle cx="12" cy="12" r="8"/><path d="M4 12h16M12 4c2.5 2.5 2.5 13.5 0 16M12 4c-2.5 2.5-2.5 13.5 0 16"/>',
  };
  const svg = nome => `<svg viewBox="0 0 24 24" aria-hidden="true">${ico[nome]}</svg>`;
  palco.innerHTML = `
    <section class="ni" aria-label="Navegador da Emily">
      <header class="ni-topo">
        <div class="ni-abas" id="ni-abas" aria-label="Abas do navegador da Emily"></div>
      </header>
      <div class="ni-barra" role="toolbar" aria-label="Navegação">
        <div class="ni-grupo">
          <button class="ni-botao" type="button" id="ni-voltar" title="Voltar" aria-label="Voltar">${svg('voltar')}</button>
          <button class="ni-botao" type="button" id="ni-avancar" title="Avançar" aria-label="Avançar">${svg('avancar')}</button>
          <button class="ni-botao" type="button" id="ni-recarregar" title="Recarregar" aria-label="Recarregar">${svg('recarregar')}</button>
        </div>
        <form class="ni-endereco" id="ni-form" autocomplete="off">
          <span class="ni-seguranca" id="ni-seguranca" aria-hidden="true">${svg('busca')}</span>
          <input id="ni-url" aria-label="Endereço ou busca" placeholder="Pesquisar ou inserir endereço" spellcheck="false">
          <button class="ni-zoom-selo" type="button" id="ni-zoom-selo" title="Zoom da página" hidden>100%</button>
        </form>
        <div class="ni-grupo">
          <button class="ni-botao" type="button" id="ni-externo" title="Abrir no navegador do PC" aria-label="Abrir no navegador do PC">${svg('externo')}</button>
          <button class="ni-botao" type="button" id="ni-fechar" title="Esconder navegador (a página continua aberta)" aria-label="Esconder navegador">${svg('esconder')}</button>
        </div>
        <div class="ni-progresso" aria-hidden="true"></div>
      </div>
      <div class="ni-palco"><div class="ni-viewport" id="ni-viewport" tabindex="0" aria-label="Página do navegador interno. Clique e digite para interagir.">
        <img id="ni-imagem" alt="Página atual do navegador da Emily" draggable="false">
        <div class="ni-carregando" id="ni-carregando">Preparando navegador…</div>
        <div class="ni-vazio" id="ni-vazio" hidden><span class="ni-vazio-marca">E</span><strong>Um espaço só nosso para explorar</strong><p>Pesquise, abra um endereço ou peça para eu investigar um site por aqui.</p><form class="ni-vazio-busca" id="ni-vazio-busca" autocomplete="off">${svg('busca')}<input id="ni-vazio-url" aria-label="Pesquisar ou inserir endereço" placeholder="Pesquisar ou inserir endereço" spellcheck="false"></form></div>
      </div>
      <div class="ni-zoom oculto" id="ni-zoom" role="group" aria-label="Zoom">
        <button class="ni-botao" type="button" id="ni-zoom-menos" title="Diminuir zoom (Ctrl -)" aria-label="Diminuir zoom">${svg('menos')}</button>
        <span class="ni-zoom-valor" id="ni-zoom-valor" aria-live="polite">100%</span>
        <button class="ni-botao" type="button" id="ni-zoom-mais" title="Aumentar zoom (Ctrl +)" aria-label="Aumentar zoom">${svg('mais')}</button>
        <button class="ni-zoom-redefinir" type="button" id="ni-zoom-redefinir">Redefinir</button>
      </div>
      <div class="ni-faixa oculta" id="ni-faixa" aria-live="polite"><span class="ni-faixa-ponto"></span><span class="ni-faixa-texto" id="ni-faixa-texto"></span></div>
      <div class="ni-erro" id="ni-erro" role="alert" hidden></div>
      <div class="ni-downloads" id="ni-downloads" hidden></div>
    </section>`;
  const $ni = sel => palco.querySelector(sel);
  const viewport = $ni('#ni-viewport');
  const imagem = $ni('#ni-imagem');
  const cursor = window.CursorEmily ? window.CursorEmily.criar(viewport, {cor: 'var(--acento)'}) : null;
  const url = $ni('#ni-url');
  // Busca da página de nova aba: não deixa os eventos irem para a página remota
  // e reaproveita o envio da barra de endereço.
  const buscaVazia = $ni('#ni-vazio-busca');
  for (const tipo of ['pointerdown', 'pointerup', 'mousedown', 'mouseup', 'click',
                      'dblclick', 'keydown', 'keyup', 'keypress', 'wheel', 'contextmenu'])
    buscaVazia.addEventListener(tipo, e => e.stopPropagation());
  buscaVazia.onsubmit = e => {
    e.preventDefault();
    const campo = $ni('#ni-vazio-url');
    const termo = campo.value.trim();
    if (!termo) return;
    url.value = termo;
    campo.value = '';
    $ni('#ni-form').requestSubmit();
  };
  $ni('#ni-fechar').onclick = () => esconderPainelNavegador();
  $ni('#ni-externo').onclick = () => {
    const atual = ultimaUrl && ultimaUrl !== 'about:blank' ? ultimaUrl : '';
    if (atual) api('navegador_interno_acao', 'abrir_externo', {}).catch(() => {});
  };
  const secao = $ni('.ni');
  let ativo = true, consultando = false, movendo = false, ultimoMove = 0, botaoPressionado = null;
  let controleUsuario = false, ultimoCliqueEmily;
  let filaEntrada = Promise.resolve();
  let ultimoPonto = {x: 0, y: 0};
  let larguraRemota = 1280, alturaRemota = 800;
  let ultimaUrl = '', tocouUrl = false;
  let tokenFluxo = '', rotaQuadro = '', seqQuadro = 0, urlQuadro = '', fluxoRodando = false;
  let uploadTratado = 0, escolhendoArquivo = false;
  let carregandoAgora = false;
  let zoom = 100;
  try { zoom = Number(localStorage.getItem('emily-navegador-zoom')) || 100; } catch (_) {}
  if (!NI_ZOOM_PASSOS.includes(zoom)) zoom = 100;
  const existe = () => ativo && viewport.isConnected;
  const visivel = () => existe() && !palco.hidden;
  const enviarEntrada = (nome, dados = {}) => {
    const proxima = filaEntrada.catch(() => {}).then(() =>
      api('navegador_interno_acao', nome, dados, {__teto: 30000}));
    filaEntrada = proxima;
    return proxima;
  };
  const controlar = ligado => {
    if (controleUsuario === ligado) return;
    controleUsuario = ligado;
    enviarEntrada('usuario_ativo', {ativo: ligado}).catch(() => {});
  };
  _niLiberarControle = () => controlar(false);
  const liberarSeSaiu = () => {
    if (!palco.contains(document.activeElement)) controlar(false);
  };
  palco.addEventListener('focusin', () => controlar(true));
  palco.addEventListener('focusout', () => setTimeout(liberarSeSaiu, 0));
  palco.addEventListener('pointerdown', () => controlar(true));
  palco.addEventListener('pointerleave', liberarSeSaiu);
  let timerErro = 0;
  const status = (mensagem, erro = false) => {
    if (!existe()) return;
    const caixa = $ni('#ni-erro');
    if (erro && mensagem) {
      caixa.textContent = mensagem; caixa.hidden = false;
      clearTimeout(timerErro);
      timerErro = setTimeout(() => { caixa.hidden = true; }, 6000);
    } else if (!erro) {
      secao.classList.toggle('carregando', mensagem === 'Navegando…');
    }
  };
  // Quem está mexendo na página (no ChatGPT, isAgentControllingBrowser muda a UI).
  const faixa = (texto, usuario = false) => {
    const f = $ni('#ni-faixa');
    f.classList.toggle('oculta', !texto);
    f.classList.toggle('usuario', usuario);
    if (texto) $ni('#ni-faixa-texto').textContent = texto;
  };
  // Quadros chegam por long-poll no HTTP local, só quando a página muda.
  const fluxo = async () => {
    if (fluxoRodando) return;
    fluxoRodando = true;
    try {
      while (existe() && tokenFluxo) {
        if (!visivel()) { await new Promise(r => setTimeout(r, 400)); continue; }
        let resposta;
        try {
          resposta = await fetch(`${rotaQuadro}?t=${encodeURIComponent(tokenFluxo)}&desde=${seqQuadro}`, {cache: 'no-store'});
        } catch (_) { await new Promise(r => setTimeout(r, 500)); continue; }
        if (resposta.status === 204) continue;
        if (!resposta.ok) { await new Promise(r => setTimeout(r, 800)); continue; }
        seqQuadro = Number(resposta.headers.get('X-Quadro')) || seqQuadro + 1;
        const blob = await resposta.blob();
        const nova = URL.createObjectURL(blob);
        const antiga = urlQuadro;
        urlQuadro = nova;
        imagem.src = nova;
        if (antiga) setTimeout(() => URL.revokeObjectURL(antiga), 1000);
        $ni('#ni-carregando').hidden = true;
      }
    } finally { fluxoRodando = false; }
  };
  const tamanho = bytes => bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + ' MB'
    : bytes >= 1024 ? Math.round(bytes / 1024) + ' KB' : bytes + ' B';
  const renderDownloads = lista => {
    const caixa = $ni('#ni-downloads');
    if (!lista?.length) return;
    caixa.hidden = false;
    caixa.replaceChildren(...lista.slice(-3).map(d => {
      const item = document.createElement('button');
      item.type = 'button'; item.className = 'ni-download ' + d.estado;
      const pct = d.total ? Math.round(100 * d.recebido / d.total) : 0;
      item.textContent = d.estado === 'baixando'
        ? `↓ ${d.nome} ${d.total ? pct + '%' : tamanho(d.recebido)}`
        : d.estado === 'concluido' ? `✓ ${d.nome}` : `✕ ${d.nome}`;
      if (d.estado === 'baixando' && d.total) item.style.setProperty('--ni-pct', pct + '%');
      item.title = d.estado === 'concluido' ? 'Abrir a pasta de ' + d.caminho
        : d.estado === 'baixando' ? 'Baixando…' : 'Download não concluído';
      item.disabled = d.estado !== 'concluido';
      item.onclick = () => api('navegador_interno_acao', 'abrir_download', {caminho: d.caminho, pasta: true}).catch(() => {});
      return item;
    }));
  };
  // A página pediu um arquivo (input type=file): abre a janela do PC.
  const verUpload = async r => {
    const pedido = r?.upload_pendente;
    if (!pedido || pedido.origem !== 'usuario' || pedido.id === uploadTratado || escolhendoArquivo) return;
    uploadTratado = pedido.id; escolhendoArquivo = true;
    status('Escolha o arquivo para enviar…');
    try {
      const res = await api('navegador_interno_acao', 'escolher_arquivos', {multiplo: !!pedido.multiplo}, {__teto: 600000});
      if (!res?.ok) throw new Error(res?.erro || 'Não consegui enviar o arquivo.');
      status(res.cancelado ? 'Envio cancelado' : 'Arquivo enviado para a página');
    } catch (e) { status(e.message, true); }
    finally { escolhendoArquivo = false; }
  };
  const estadoRenderAbas = new WeakMap();
  const renderAbas = abas => {
    const barra = $ni('#ni-abas');
    if (!barra) return;
    const lista = abas || [];
    const assinatura = JSON.stringify([carregandoAgora, lista.map(aba => [aba.indice, !!aba.ativa, aba.titulo, aba.url])]);
    // As consultas de estado não precisam recriar os botões se nada mudou.
    if (estadoRenderAbas.get(barra) === assinatura) return;
    estadoRenderAbas.set(barra, assinatura);
    barra.replaceChildren();
    for (const aba of lista) {
      const item = document.createElement('div');
      item.className = 'ni-aba' + (aba.ativa ? ' ativa' : '') + (aba.ativa && carregandoAgora ? ' carregando' : '');
      const abrir = document.createElement('button');
      abrir.type = 'button'; abrir.className = 'ni-aba-abrir';
      const icone = document.createElement('span');
      icone.className = 'ni-aba-icone';
      icone.setAttribute('aria-hidden', 'true');
      icone.innerHTML = svg('globo');
      const titulo = document.createElement('span');
      titulo.className = 'ni-aba-titulo';
      titulo.textContent = aba.titulo || 'Nova aba';
      abrir.append(icone, titulo);
      abrir.title = aba.url || 'Nova aba';
      abrir.onclick = () => acao('trocar_aba', {indice: aba.indice});
      const fechar = document.createElement('button');
      fechar.type = 'button'; fechar.className = 'ni-aba-fechar';
      fechar.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
      fechar.title = 'Fechar aba';
      fechar.setAttribute('aria-label', 'Fechar ' + (aba.titulo || 'aba'));
      fechar.onclick = () => acao('fechar_aba', {indice: aba.indice});
      item.append(abrir, fechar); barra.appendChild(item);
    }
    const nova = document.createElement('button');
    nova.type = 'button'; nova.className = 'ni-aba-nova';
    nova.innerHTML = svg('mais'); nova.title = 'Nova aba'; nova.setAttribute('aria-label', 'Nova aba');
    nova.onclick = () => acao('nova_aba');
    barra.appendChild(nova);
  };
  const atualizar = async () => {
    if (!visivel() || consultando) return;
    consultando = true;
    try {
      const r = await api('navegador_interno_acao', 'info', {}, {__teto: 20000});
      if (!existe()) return;
      if (!r.ok) throw new Error(r.erro || 'Não consegui abrir o navegador.');
      if (r.token_fluxo && r.rota_quadro) {
        tokenFluxo = r.token_fluxo; rotaQuadro = r.rota_quadro;
        fluxo();
      }
      larguraRemota = r.largura || larguraRemota;
      alturaRemota = r.altura || alturaRemota;
      if (r.cursor_emily) {
        const caixa = viewport.getBoundingClientRect();
        const escala = Math.min(caixa.width / larguraRemota, caixa.height / alturaRemota);
        const inicioX = (caixa.width - larguraRemota * escala) / 2;
        const inicioY = (caixa.height - alturaRemota * escala) / 2;
        if (cursor) {
          cursor.ir(inicioX + r.cursor_emily.x * escala, inicioY + r.cursor_emily.y * escala);
          if (r.sequencia_clique !== ultimoCliqueEmily) {
            // O clique pulsa quando o cursor chega, não no meio da viagem.
            const primeiro = ultimoCliqueEmily === undefined;
            ultimoCliqueEmily = r.sequencia_clique;
            if (!primeiro) setTimeout(() => cursor.clicar(), 260);
          }
        }
      } else if (cursor) cursor.mostrar(false);
      if (r.imagem) {
        imagem.src = 'data:image/jpeg;base64,' + r.imagem;
        $ni('#ni-carregando').hidden = true;
      }
      carregandoAgora = !!r.carregando;
      secao.classList.toggle('carregando', carregandoAgora);
      renderAbas(r.abas);
      renderDownloads(r.downloads);
      verUpload(r);
      const vazia = r.url === 'about:blank';
      $ni('#ni-vazio').hidden = !vazia;
      secao.classList.toggle('pagina-vazia', vazia);
      if (!tocouUrl && ultimaUrl !== r.url) { url.value = vazia ? '' : r.url; ultimaUrl = r.url; }
      const segura = /^https:/.test(r.url || '') || /^http:\/\/(127\.0\.0\.1|localhost)/.test(r.url || '');
      const icone = $ni('#ni-seguranca');
      icone.innerHTML = svg(vazia ? 'busca' : segura ? 'cadeado' : 'aviso');
      icone.classList.toggle('inseguro', !vazia && !segura);
      icone.title = vazia ? '' : segura ? 'Conexão segura' : 'Conexão não segura';
      $ni('#ni-voltar').disabled = vazia && !(r.abas || []).length;
      if (r.usuario_ativo) faixa('Você está usando a página. A Emily espera você terminar.', true);
      else if (r.agente_ha != null && r.agente_ha < 4) faixa('Emily está usando esta página');
      else faixa('');
    } catch (e) { status(e.message, true); }
    finally { consultando = false; }
  };
  const acao = async (nome, dados = {}) => {
    if (['trocar_aba', 'nova_aba', 'fechar_aba', 'voltar', 'avancar', 'recarregar'].includes(nome)) tocouUrl = false;
    if (!['soltar', 'rolar'].includes(nome)) status('Navegando…');
    try {
      const r = await enviarEntrada(nome, dados);
      if (!r.ok) throw new Error(r.erro || 'Ação não concluída.');
      verUpload(r);
      await atualizar();
    } catch (e) { status(e.message, true); }
  };
  const ir = () => { tocouUrl = false; acao('abrir', {url: url.value}); };
  $ni('#ni-form').onsubmit = e => { e.preventDefault(); ir(); };
  url.oninput = () => { tocouUrl = true; };
  for (const nome of ['voltar', 'avancar', 'recarregar']) $ni('#ni-' + nome).onclick = () => acao(nome);
  const ponto = evento => {
    const caixa = viewport.getBoundingClientRect();
    const escala = Math.min(caixa.width / larguraRemota, caixa.height / alturaRemota);
    const largura = larguraRemota * escala, altura = alturaRemota * escala;
    const inicioX = caixa.left + (caixa.width - largura) / 2;
    const inicioY = caixa.top + (caixa.height - altura) / 2;
    const x = (evento.clientX - inicioX) / escala;
    const y = (evento.clientY - inicioY) / escala;
    if (x < 0 || y < 0 || x >= larguraRemota || y >= alturaRemota) return null;
    return {x: Math.round(x), y: Math.round(y)};
  };
  // Só o ponto mais recente vai pro Chromium: sem fila de movimentos velhos.
  // Sem controle, 'cursor' só consulta o formato do ponteiro, sem mover nada.
  let pontoPendente = null;
  const enviarMovimento = () => {
    if (movendo || !pontoPendente) return;
    const p = pontoPendente; pontoPendente = null;
    movendo = true; ultimoMove = Date.now();
    const nome = controleUsuario ? 'mover' : 'cursor';
    const envio = nome === 'mover' ? enviarEntrada(nome, p) : api('navegador_interno_acao', nome, p, {__teto: 5000});
    envio.then(r => { if (r?.cursor) viewport.style.cursor = r.cursor; })
      .catch(() => {})
      .finally(() => {
        movendo = false;
        if (pontoPendente) setTimeout(enviarMovimento, Math.max(0, 16 - (Date.now() - ultimoMove)));
      });
  };
  viewport.onpointermove = e => {
    const p = ponto(e);
    if (!p) return;
    ultimoPonto = p;
    pontoPendente = p;
    enviarMovimento();
  };
  viewport.onpointerleave = liberarSeSaiu;
  viewport.onpointerdown = e => {
    const p = ponto(e);
    if (!p) return;
    ultimoPonto = p;
    e.preventDefault(); viewport.focus();
    botaoPressionado = e.button === 2 ? 'right' : e.button === 1 ? 'middle' : 'left';
    viewport.setPointerCapture(e.pointerId);
    enviarEntrada('pressionar', {...p, botao: botaoPressionado}).catch(e => status(e.message, true));
  };
  viewport.onpointerup = e => {
    if (!botaoPressionado) return;
    const p = ponto(e) || ultimoPonto;
    const botao = botaoPressionado;
    botaoPressionado = null;
    acao('soltar', {...p, botao});
  };
  viewport.onpointercancel = e => {
    if (!botaoPressionado) return;
    const p = ponto(e) || ultimoPonto;
    enviarEntrada('soltar', {...p, botao: botaoPressionado}).catch(() => {});
    botaoPressionado = null;
  };
  viewport.oncontextmenu = e => e.preventDefault();
  // Rolagem acumulada: um envio por vez com a soma, em vez de uma ação por evento.
  const rolagem = {dx: 0, dy: 0, enviando: false};
  const enviarRolagem = () => {
    if (rolagem.enviando || (!rolagem.dx && !rolagem.dy)) return;
    const dx = Math.round(rolagem.dx), dy = Math.round(rolagem.dy);
    rolagem.dx = 0; rolagem.dy = 0; rolagem.enviando = true;
    enviarEntrada('rolar', {dx, dy})
      .then(r => { if (r && !r.ok) status(r.erro || 'Não consegui rolar.', true); })
      .catch(() => {})
      .finally(() => { rolagem.enviando = false; enviarRolagem(); });
  };
  viewport.addEventListener('wheel', e => {
    e.preventDefault();
    controlar(true); viewport.focus();
    rolagem.dx += e.deltaMode === 1 ? e.deltaX * 40 : e.deltaX;
    rolagem.dy += e.deltaMode === 1 ? e.deltaY * 40 : e.deltaY;
    enviarRolagem();
  }, {passive: false});
  viewport.onkeydown = e => {
    e.preventDefault();
    controlar(true);
    if (e.key === 'Dead') return;
    const modificadores = [e.ctrlKey && 'Control', e.altKey && 'Alt', e.metaKey && 'Meta', e.shiftKey && 'Shift'].filter(Boolean);
    if (e.key.length === 1 && !e.ctrlKey && !e.altKey && !e.metaKey) {
      enviarEntrada('texto', {valor: e.key}).catch(err => status(err.message, true));
    } else {
      const especiais = { ' ': 'Space', Esc: 'Escape', Del: 'Delete', ArrowUp: 'ArrowUp', ArrowDown: 'ArrowDown', ArrowLeft: 'ArrowLeft', ArrowRight: 'ArrowRight' };
      const tecla = especiais[e.key] || e.key;
      if (!['Control', 'Alt', 'Meta', 'Shift'].includes(tecla))
        enviarEntrada('tecla', {valor: [...modificadores, tecla].join('+')}).catch(err => status(err.message, true));
    }
  };
  viewport.onpaste = e => {
    e.preventDefault();
    controlar(true);
    const texto = e.clipboardData?.getData('text/plain');
    if (texto) enviarEntrada('texto', {valor: texto}).catch(err => status(err.message, true));
  };
  // A página tem o tamanho exato do painel dividido pelo zoom, sem faixas
  // vazias nem layout de celular forçado. A escala (densidade da tela x zoom)
  // vai para o Chromium, então o texto fica nítido com qualquer zoom: é o
  // setZoomFactor do painel do ChatGPT. O pedido só sai quando o painel para
  // de mudar, para a Emily não perder coordenadas no meio de um arraste.
  let timerTamanho = 0, ultimoTamanho = '';
  const ajustarTamanho = (imediato = false) => {
    clearTimeout(timerTamanho);
    timerTamanho = setTimeout(() => {
      if (!visivel()) return;
      const caixa = viewport.getBoundingClientRect();
      if (caixa.width < 50 || caixa.height < 50) return;
      const fator = zoom / 100;
      const largura = Math.max(320, Math.min(2560, Math.round(caixa.width / fator)));
      const altura = Math.max(250, Math.min(1600, Math.round(caixa.height / fator)));
      const escala = Math.max(1, Math.min(4, Math.round((window.devicePixelRatio || 1) * fator * 100) / 100));
      const chave = largura + 'x' + altura + '@' + escala;
      if (chave === ultimoTamanho) return;
      ultimoTamanho = chave;
      enviarEntrada('dimensionar', {largura, altura, escala})
        .then(r => { if (r?.ok) { larguraRemota = largura; alturaRemota = altura; atualizar(); } })
        .catch(() => { ultimoTamanho = ''; });
    }, imediato ? 0 : 250);
  };
  // Zoom por passos, com o aviso "- 100% + Redefinir" que some sozinho em 2 s.
  let timerZoom = 0;
  const mostrarZoom = () => {
    const caixa = $ni('#ni-zoom');
    $ni('#ni-zoom-valor').textContent = zoom + '%';
    const selo = $ni('#ni-zoom-selo');
    selo.textContent = zoom + '%'; selo.hidden = zoom === 100;
    caixa.classList.remove('oculto');
    clearTimeout(timerZoom);
    timerZoom = setTimeout(() => { if (!caixa.matches(':hover')) caixa.classList.add('oculto'); }, 2000);
  };
  $ni('#ni-zoom').addEventListener('mouseleave', () => {
    clearTimeout(timerZoom);
    timerZoom = setTimeout(() => $ni('#ni-zoom').classList.add('oculto'), 800);
  });
  const definirZoom = (valor, avisar = true) => {
    zoom = valor;
    try { localStorage.setItem('emily-navegador-zoom', String(zoom)); } catch (_) {}
    if (avisar) mostrarZoom();
    else { const selo = $ni('#ni-zoom-selo'); selo.textContent = zoom + '%'; selo.hidden = zoom === 100; }
    ajustarTamanho(true);
  };
  const passoZoom = delta => {
    const i = NI_ZOOM_PASSOS.indexOf(zoom);
    const j = Math.max(0, Math.min(NI_ZOOM_PASSOS.length - 1, (i < 0 ? NI_ZOOM_PASSOS.indexOf(100) : i) + delta));
    definirZoom(NI_ZOOM_PASSOS[j]);
  };
  $ni('#ni-zoom-menos').onclick = () => passoZoom(-1);
  $ni('#ni-zoom-mais').onclick = () => passoZoom(1);
  $ni('#ni-zoom-redefinir').onclick = () => definirZoom(100);
  $ni('#ni-zoom-selo').onclick = e => { e.preventDefault(); mostrarZoom(); };
  // Ctrl + roda e Ctrl +/-/0 dentro do painel mudam o zoom da página.
  palco.addEventListener('wheel', e => {
    if (!e.ctrlKey) return;
    e.preventDefault(); e.stopImmediatePropagation();
    passoZoom(e.deltaY < 0 ? 1 : -1);
  }, {passive: false, capture: true});
  palco.addEventListener('keydown', e => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    const tecla = e.key;
    if (tecla === '+' || tecla === '=') passoZoom(1);
    else if (tecla === '-') passoZoom(-1);
    else if (tecla === '0') definirZoom(100);
    else return;
    e.preventDefault(); e.stopImmediatePropagation();
  }, true);
  // Mudou de monitor (outra densidade de tela): refaz a escala.
  const vigiarDensidade = () => {
    if (!window.matchMedia) return;
    const consulta = window.matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`);
    const mudou = () => { consulta.removeEventListener?.('change', mudou); ajustarTamanho(true); vigiarDensidade(); };
    consulta.addEventListener?.('change', mudou);
  };
  vigiarDensidade();
  _niAoMostrar = () => { ultimoTamanho = ''; ajustarTamanho(true); atualizar(); };
  definirZoom(zoom, false);
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(() => ajustarTamanho()).observe(viewport);
  atualizar();
  const timer = setInterval(() => { if (!existe()) { ativo = false; clearInterval(timer); } else if (visivel()) atualizar(); }, 600);
}
