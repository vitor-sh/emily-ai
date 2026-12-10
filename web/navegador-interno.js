/* Chromium isolado da Emily visto no painel lateral do chat. */
let _niMontado = false;
let _niSuprimirAuto = false;
let _niLargura = 0;
let _niLiberarControle = null;

function restaurarAberturaAutomaticaNavegador() { _niSuprimirAuto = false; }

function _niLimitarLargura(valor) {
  const corpo = document.getElementById('corpo');
  const lateral = document.getElementById('lateral');
  const disponivel = corpo.clientWidth - (lateral?.getBoundingClientRect().width || 0);
  return Math.max(300, Math.min(Math.round(valor), Math.max(300, disponivel - 340)));
}

function _niAplicarLargura(valor, salvar = false) {
  _niLargura = _niLimitarLargura(valor);
  document.documentElement.style.setProperty('--navegador-w', _niLargura + 'px');
  if (salvar) try { localStorage.setItem('emily-navegador-largura', String(_niLargura)); } catch (_) {}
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
    _niAplicarLargura(salva || window.innerWidth * .43);
  } else _niAplicarLargura(_niLargura);
  painel.hidden = false;
  divisor.hidden = false;
  document.body.classList.add('navegador-aberto');
  const botao = document.getElementById('btn-navegador-interno');
  botao.setAttribute('aria-expanded', 'true');
  botao.title = 'Recolher navegador';
  if (!_niMontado) { montarNavegadorInterno(painel); _niMontado = true; }
}

function fecharPainelNavegador(manual = true) {
  if (manual) _niSuprimirAuto = true;
  if (_niLiberarControle) _niLiberarControle();
  document.getElementById('navegador-painel').hidden = true;
  document.getElementById('navegador-divisor').hidden = true;
  document.body.classList.remove('navegador-aberto');
  const botao = document.getElementById('btn-navegador-interno');
  botao.setAttribute('aria-expanded', 'false');
  botao.title = 'Mostrar navegador ao lado do chat';
}

function ligarPainelNavegador() {
  const botao = document.getElementById('btn-navegador-interno');
  botao.onclick = () => {
    if (document.body.classList.contains('navegador-aberto')) fecharPainelNavegador();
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
  window.addEventListener('resize', () => {
    if (_niLargura && document.body.classList.contains('navegador-aberto')) _niAplicarLargura(_niLargura);
  });
}

function montarNavegadorInterno(palco) {
  palco.innerHTML = `
    <section class="ni" aria-label="Navegador da Emily">
      <header class="ni-topo">
        <span class="ni-marca" aria-label="Navegador da Emily">E</span>
        <div class="ni-abas" id="ni-abas" aria-label="Abas do navegador da Emily"></div>
        <button class="ni-fechar" id="ni-fechar" type="button" title="Recolher navegador" aria-label="Recolher navegador">×</button>
      </header>
      <div class="ni-barra">
        <button type="button" id="ni-voltar" title="Voltar" aria-label="Voltar">←</button>
        <button type="button" id="ni-avancar" title="Avançar" aria-label="Avançar">→</button>
        <button type="button" id="ni-recarregar" title="Recarregar" aria-label="Recarregar">↻</button>
        <form id="ni-form" autocomplete="off"><span class="ni-url-icone" aria-hidden="true">⌕</span>
          <input id="ni-url" aria-label="Endereço ou busca" placeholder="Pesquisar ou inserir endereço" spellcheck="false">
        </form>
        <button type="button" id="ni-ir" title="Ir para o endereço" aria-label="Ir para o endereço">↵</button>
      </div>
      <div class="ni-informacao"><span id="ni-titulo">Página em branco</span><span class="ni-estado" id="ni-estado">Iniciando…</span></div>
      <div class="ni-palco"><div class="ni-viewport" id="ni-viewport" tabindex="0" aria-label="Página do navegador interno. Clique e digite para interagir.">
        <img id="ni-imagem" alt="Página atual do navegador da Emily" draggable="false">
        <span class="ni-cursor" id="ni-cursor" aria-hidden="true" hidden><svg viewBox="0 0 24 24"><path d="M2 2v18l5-4 4 6 3-2-4-6 7-1z"/></svg><i>E</i></span>
        <div class="ni-carregando" id="ni-carregando">Preparando navegador…</div>
        <div class="ni-vazio" id="ni-vazio" hidden><span class="ni-vazio-marca">E</span><strong>Um espaço só nosso para explorar</strong><p>Pesquise, abra um endereço ou peça para eu investigar um site por aqui.</p><form class="ni-vazio-busca" id="ni-vazio-busca" autocomplete="off"><span aria-hidden="true">⌕</span><input id="ni-vazio-url" aria-label="Pesquisar ou inserir endereço" placeholder="Pesquisar ou inserir endereço" spellcheck="false"></form></div>
      </div></div>
      <footer class="ni-rodape"><span>O cursor E é da Emily. Clique na página para assumir o controle; clique fora para ela continuar.</span><span class="ni-downloads" id="ni-downloads" hidden></span></footer>
    </section>`;
  const $ni = sel => palco.querySelector(sel);
  const viewport = $ni('#ni-viewport');
  const imagem = $ni('#ni-imagem');
  const cursor = $ni('#ni-cursor');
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
  $ni('#ni-fechar').onclick = () => fecharPainelNavegador();
  let ativo = true, consultando = false, movendo = false, ultimoMove = 0, botaoPressionado = null;
  let controleUsuario = false, ultimoCliqueEmily = 0;
  let filaEntrada = Promise.resolve();
  let ultimoPonto = {x: 0, y: 0};
  let larguraRemota = 1280, alturaRemota = 800;
  let ultimaUrl = '', tocouUrl = false;
  let tokenFluxo = '', rotaQuadro = '', seqQuadro = 0, urlQuadro = '', fluxoRodando = false;
  let uploadTratado = 0, escolhendoArquivo = false;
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
  const status = (mensagem, erro = false) => {
    if (!existe()) return;
    $ni('#ni-estado').textContent = mensagem;
    $ni('#ni-estado').classList.toggle('erro', erro);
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
    const assinatura = JSON.stringify(lista.map(aba => [aba.indice, !!aba.ativa, aba.titulo, aba.url]));
    // As consultas de estado não precisam recriar os botões se nada mudou.
    if (estadoRenderAbas.get(barra) === assinatura) return;
    estadoRenderAbas.set(barra, assinatura);
    barra.replaceChildren();
    for (const aba of lista) {
      const item = document.createElement('div');
      item.className = 'ni-aba' + (aba.ativa ? ' ativa' : '');
      const abrir = document.createElement('button');
      abrir.type = 'button'; abrir.className = 'ni-aba-abrir';
      const icone = document.createElement('span');
      icone.className = 'ni-aba-icone';
      icone.setAttribute('aria-hidden', 'true');
      icone.textContent = aba.url && aba.url !== 'about:blank' ? '◉' : '○';
      const titulo = document.createElement('span');
      titulo.className = 'ni-aba-titulo';
      titulo.textContent = aba.titulo || 'Nova aba';
      abrir.append(icone, titulo);
      abrir.title = aba.url || 'Nova aba';
      abrir.onclick = () => acao('trocar_aba', {indice: aba.indice});
      const fechar = document.createElement('button');
      fechar.type = 'button'; fechar.className = 'ni-aba-fechar';
      fechar.textContent = '×'; fechar.title = 'Fechar aba';
      fechar.setAttribute('aria-label', 'Fechar ' + (aba.titulo || 'aba'));
      fechar.onclick = () => acao('fechar_aba', {indice: aba.indice});
      item.append(abrir, fechar); barra.appendChild(item);
    }
    const nova = document.createElement('button');
    nova.type = 'button'; nova.className = 'ni-aba-nova';
    nova.textContent = '+'; nova.title = 'Nova aba'; nova.setAttribute('aria-label', 'Nova aba');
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
        cursor.hidden = false;
        cursor.style.left = (inicioX + r.cursor_emily.x * escala) + 'px';
        cursor.style.top = (inicioY + r.cursor_emily.y * escala) + 'px';
        if (r.sequencia_clique !== ultimoCliqueEmily) {
          ultimoCliqueEmily = r.sequencia_clique;
          cursor.classList.remove('clicou'); void cursor.offsetWidth; cursor.classList.add('clicou');
        }
      } else cursor.hidden = true;
      if (r.imagem) {
        imagem.src = 'data:image/jpeg;base64,' + r.imagem;
        $ni('#ni-carregando').hidden = true;
      }
      $ni('#ni-titulo').textContent = r.titulo || 'Página em branco';
      renderAbas(r.abas);
      renderDownloads(r.downloads);
      verUpload(r);
      $ni('#ni-vazio').hidden = r.url !== 'about:blank';
      if (!tocouUrl && ultimaUrl !== r.url) { url.value = r.url === 'about:blank' ? '' : r.url; ultimaUrl = r.url; }
      if (!escolhendoArquivo) status(r.usuario_ativo ? 'Emily pausada enquanto você usa a página' : 'Pronto');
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
  $ni('#ni-ir').onclick = ir;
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
  // O viewport remoto acompanha a proporção do painel (sem faixas vazias) e
  // a largura real dele, com piso de 960px pra não cair em layout de
  // celular; abaixo disso a imagem só escala. O pedido só sai quando o
  // painel para de mudar, então a Emily não perde coordenadas no meio de um
  // arraste, e cada leitura de estado devolve o tamanho vigente.
  let timerTamanho = 0, ultimoTamanho = '';
  const ajustarTamanho = () => {
    clearTimeout(timerTamanho);
    timerTamanho = setTimeout(() => {
      if (!visivel()) return;
      const caixa = viewport.getBoundingClientRect();
      if (caixa.width < 50 || caixa.height < 50) return;
      const largura = Math.max(960, Math.min(1600, Math.round(caixa.width)));
      const altura = Math.max(250, Math.min(1200, Math.round(largura * caixa.height / caixa.width)));
      const chave = largura + 'x' + altura;
      if (chave === ultimoTamanho) return;
      ultimoTamanho = chave;
      enviarEntrada('dimensionar', {largura, altura})
        .then(r => { if (r?.ok) { larguraRemota = largura; alturaRemota = altura; atualizar(); } })
        .catch(() => { ultimoTamanho = ''; });
    }, 350);
  };
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(ajustarTamanho).observe(viewport);
  ajustarTamanho();
  atualizar();
  const timer = setInterval(() => { if (!existe()) { ativo = false; clearInterval(timer); } else if (visivel()) atualizar(); }, 600);
}
