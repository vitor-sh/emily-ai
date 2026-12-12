'use strict';
// Chat durante a tarefa: rótulos verbo + alvo, resumo do grupo, diff e saída,
// relógio do turno, selo de entrega, histórico recolhido e fila do composer.
const assert = require('node:assert/strict'), fs = require('node:fs');
const { JSDOM } = require('jsdom');
const app = fs.readFileSync('web/app.js', 'utf8'), css = fs.readFileSync('web/estilo.css', 'utf8');
const dom = new JSDOM('<body><style>' + css + '</style><div id="fluxo-in"></div>' +
  '<div id="composer"><div id="composer-caixa"><textarea id="entrada"></textarea>' +
  '<button id="btn-enviar"></button></div><p class="composer-dica">Enter envia</p></div>' +
  '<button id="btn-parar-tarefa"></button></body>',
  { runScripts: 'outside-only', pretendToBeVisual: true });
const w = dom.window;
w.ICO = new Proxy({}, { get: (_, n) => String(n) }); w.ICO_GITHUB = 'github';
w.svg = () => '<svg></svg>';
w.esc = x => String(x).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;');
w.$ = (s, r = w.document) => r.querySelector(s); w.$$ = (s, r = w.document) => Array.from(r.querySelectorAll(s));
w.ESTADO = { tela: 'chat', progresso: null, falasProcesso: [], anexos: [], atual: 'c1' };
for (const n of ['irPara', 'emilyFecha', 'restaurarAberturaAutomaticaNavegador', '_renderBolha', 'rolarSePerto',
  'abrirPainelNavegador', 'definirOcupada', 'acoesDaMsg', '_marcarMensagemEstruturada', 'ajustarEntrada',
  '_atualizarStatusTopo', 'toast'])
  w[n] = () => {};
w.digitando = () => {};
w._desenharMarkdown = (el, t) => { el.textContent = t; };
w.eval('let _avatarEmily="";' +
  app.slice(app.indexOf('function novaMsg('), app.indexOf('function fontesDaResposta')) +
  app.slice(app.indexOf('const _NOME_BONITO = {'), app.indexOf('/* ── Geração de imagem')));

// Rótulos: presente enquanto roda, passado ao terminar, alvo em código.
w.progresso('inicio');
w.progresso('ferramenta', { nome: 'ler_arquivo', args: { caminho: 'web/app.js' } });
let passo = w.$('.passo[data-nome="ler_arquivo"]');
assert.equal(passo.querySelector('.passo-verbo').textContent, 'Lendo');
assert.equal(passo.querySelector('code.passo-alvo').textContent, 'app.js');
assert.equal(passo.querySelector('.passo-rot').title, 'web/app.js');
w.progresso('resultado', { nome: 'ler_arquivo', ok: true, resultado: 'conteúdo' });
assert.equal(passo.querySelector('.passo-verbo').textContent, 'Leu');
w.progresso('ferramenta', { nome: 'buscar_no_projeto', args: { texto: '_nomeBonito' } });
w.progresso('resultado', { nome: 'buscar_no_projeto', ok: true, resultado: '3 ocorrências' });
w.progresso('ferramenta', { nome: 'ler_arquivos', args: { trechos: [{ caminho: 'web/app.js' }, { caminho: 'modelo.py' }] } });
w.progresso('resultado', { nome: 'ler_arquivos', ok: true, resultado: 'ok' });
let grupo = w.$('.grupo-ferramentas');
assert.equal(grupo.querySelector('.progresso-rot').textContent, 'Explorou');
assert.equal(grupo.querySelector('.grupo-resumo').textContent, '2 arquivos · 1 busca', 'arquivos repetidos contam uma vez');

// Quedas e retornos seguidos ocupam uma linha só; um erro abre linha própria.
const conexoesAntes = w.$$('.passo-conexao').length;
for (let i = 1; i <= 4; i++) {
  w.progresso('reconectando', { tentativa: i, limite: 18 });
  w.progresso('reconectado', { tentativa: 0, limite: 18 });
}
assert.equal(w.$$('.passo-conexao').length, conexoesAntes + 1, 'reconexões não empilham linhas');
w.progresso('reconectando', { tentativa: 5, limite: 18 });
assert.match(w.$$('.passo-conexao').at(-1).textContent, /tentativa 5\/18/);
w.progresso('erro_conexao', { mensagem: 'A conexão caiu' });
assert.equal(w.$$('.passo-conexao').length, conexoesAntes + 2, 'o erro fica visível em linha própria');
w.progresso('reconectando', { tentativa: 1, limite: 18 });
assert.equal(w.$$('.passo-conexao').length, conexoesAntes + 3, 'o erro não é sobrescrito');

// Comando: o rótulo mostra o comando, o detalhe traz "$ comando" e a saída.
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'pytest -q' } });
passo = w.$$('.passo[data-nome="executar_terminal"]').at(-1);
assert.equal(passo.querySelector('.passo-verbo').textContent, 'Rodando');
assert.match(passo.querySelector('.passo-detalhe').textContent, /\$ pytest -q/);
assert.doesNotMatch(passo.querySelector('.passo-detalhe').textContent, /Parâmetros/);
w.progresso('resultado', { nome: 'executar_terminal', ok: true, resultado: '12 passed', duracao: 12 });
assert.equal(passo.querySelector('.passo-verbo').textContent, 'Rodou');
assert.ok(passo.querySelector('.passo-res.passo-res-codigo'));
assert.match(passo.querySelector('.passo-resultado .passo-det-tit').textContent, /Saída/);
grupo = w.$$('.grupo-ferramentas').at(-1);
assert.equal(grupo.querySelector('.grupo-resumo').textContent, '1 comando · 12s');
assert.equal(grupo.querySelector('.progresso-rot').textContent, 'Executou comandos');

// Patch: o diff aparece com linhas adicionadas e removidas.
const patch = '*** Begin Patch\n*** Update File: web/estilo.css\n@@\n-.a { color: red; }\n+.a { color: blue; }\n*** End Patch';
w.progresso('ferramenta', { nome: 'aplicar_patch', args: { patch } });
passo = w.$('.passo[data-nome="aplicar_patch"]');
assert.equal(passo.querySelector('code.passo-alvo').textContent, 'estilo.css');
assert.equal(passo.querySelector('.passo-diff .d-add').textContent, '+.a { color: blue; }');
assert.equal(passo.querySelector('.passo-diff .d-del').textContent, '-.a { color: red; }');
w.progresso('resultado', { nome: 'aplicar_patch', ok: true, mudou: true, resultado: 'aplicado' });
assert.equal(w.$$('.grupo-ferramentas').at(-1).querySelector('.grupo-resumo').textContent, 'estilo.css');

// Ferramenta fora do mapa mantém o nome amigável.
w.progresso('ferramenta', { nome: 'pesquisar_internet', args: { consulta: 'novidades' } });
assert.equal(w.$('.passo[data-nome="pesquisar_internet"] .passo-verbo').textContent, 'Pesquisando');
w.progresso('ferramenta', { nome: 'ferramenta_nova_qualquer', args: {} });
assert.ok(!w.$('.passo[data-nome="ferramenta_nova_qualquer"] .passo-verbo'));

// Relógio do turno: "Trabalhando há" enquanto roda.
const painel = w.ESTADO.progresso;
const relogio = painel.querySelector('.progresso-relogio');
assert.equal(relogio.hidden, false);
assert.equal(relogio.querySelector('.progresso-relogio-rot').textContent, 'Trabalhando há');
assert.match(relogio.querySelector('.progresso-relogio-tempo').textContent, /^\d+s$/);

// Mensagem no meio da tarefa: enviada → recebida → sem selo no fim.
w.ESTADO.ocupada = true;
const msg = w.novaMsg('user', 'troca para azul', { complemento: true, entrega: true });
assert.equal(msg.dataset.entrega, 'enviada');
assert.ok(painel.classList.contains('trabalhando') || w.ESTADO.trechosAtividade.includes(painel));
w.progresso('instrucao', { texto: 'troca para azul' });
assert.equal(msg.dataset.entrega, 'recebida');
w.progresso('resultado', { nome: 'pesquisar_internet', ok: true, resultado: 'ok' });
w.progresso('resultado', { nome: 'ferramenta_nova_qualquer', ok: true, resultado: 'ok' });
assert.equal(w.$('.passo[data-nome="pesquisar_internet"] .passo-verbo').textContent, 'Pesquisou',
  'etapa iniciada antes da fala termina no trecho de cima');
w.ESTADO.inicioTurno = Date.now() - 80000;
w.progresso('fim');
assert.equal(msg.dataset.entrega, undefined);
assert.ok(w.ESTADO.duracaoTurnoMs >= 80000);
assert.equal(relogio.querySelector('.progresso-relogio-rot').textContent, 'Trabalhou por');
assert.equal(relogio.hidden, true);
assert.equal(w.$('.progresso'), null);

// Histórico recolhido: "Trabalhou por 1m 20s", acima da resposta.
w.eval(app.slice(app.indexOf('function desenharTrilhaSalva('), app.indexOf('async function novaConversa(')));
const resposta = w.novaMsg('emily', 'Pronto.');
resposta.dataset.duracaoTurno = '80000';
w.desenharTrilhaSalva(resposta, [{ tipo: 'ferramenta', nome: 'ler_arquivo', situacao: 'Concluída' }]);
const historico = resposta.querySelector('.historico-tarefa');
assert.equal(historico.open, false);
assert.equal(historico.querySelector('summary').textContent, 'Trabalhou por 1m 20s');
assert.equal(historico.nextElementSibling, resposta.querySelector('.msg-corpo'));
const antiga = w.novaMsg('emily', 'Velha.');
w.desenharTrilhaSalva(antiga, [{ tipo: 'ferramenta', nome: 'ler_arquivo', situacao: 'Concluída' }]);
assert.equal(antiga.querySelector('.historico-tarefa summary').textContent, 'Histórico da tarefa');

// Fila do composer: editar, tirar e enviar agora (como complemento).
const enviados = [];
w.eval(app.slice(app.indexOf('const _ICO_ENVIAR'), app.indexOf('const ANEXO_MAX_QTDE')));
w.enviar = () => { enviados.push(w.$('#entrada').value); w.$('#entrada').value = ''; return Promise.resolve(); };
w.ESTADO.ocupada = true; w.ESTADO.turnoId = 't1'; w.ESTADO.turnoCid = 'c1';
w._atualizarBotaoEnviar();
assert.match(w.$('.composer-dica').textContent, /Ctrl\+Enter deixa na fila/);
assert.equal(w.$('#btn-enviar').title, 'Parar (Esc duas vezes)');
assert.equal(w._emTarefaAqui(), true);
w.enfileirarMensagem('primeira');
w.enfileirarMensagem('segunda');
w.enfileirarMensagem('terceira');
assert.equal(w.$('#fila-mensagens').nextElementSibling, w.$('#composer-caixa'));
assert.equal(w.$$('.fila-item').length, 3);
w.$('#entrada').value = 'rascunho';
w.$$('.fila-item')[1].querySelector('[data-acao="agora"]').click();
assert.deepEqual(enviados, ['segunda']);
assert.equal(w.$('#entrada').value, 'rascunho', 'o rascunho do Vitor volta');
w.$('#entrada').value = '';
w.$$('.fila-item')[1].querySelector('[data-acao="editar"]').click();
assert.equal(w.$('#entrada').value, 'terceira');
w.$('.fila-item [data-acao="tirar"]').click();
assert.equal(w.$('#fila-mensagens').hidden, true);
assert.equal(w.ESTADO.filaMensagens.length, 0);
// Ao terminar o turno, a próxima da fila sai sozinha; em outro chat, não.
w.enfileirarMensagem('depois');
w.ESTADO.ocupada = false; w.ESTADO.turnoId = null;
w.ESTADO.atual = 'c2'; w.desenharFilaMensagens();
assert.equal(w.$('#fila-mensagens').hidden, true, 'a fila é por chat');
assert.equal(w.enviarDaFila(w.ESTADO.filaMensagens[0].id), false);
w.ESTADO.atual = 'c1'; w.desenharFilaMensagens();
assert.equal(w.$('#fila-mensagens').hidden, false);
w._seguirFilaMensagens('c1');
setTimeout(() => {
  assert.deepEqual(enviados, ['segunda', 'depois']);
  assert.equal(w.ESTADO.filaMensagens.length, 0);
  dom.window.close();
  console.log('ok: rótulos, resumo, diff, relógio, entrega, histórico e fila');
}, 700);
