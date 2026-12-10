'use strict';
/* Complementos ficam no chat sem recriar ou fechar a trilha em execução. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { JSDOM } = require('jsdom');

const app = fs.readFileSync('web/app.js', 'utf8');
const dom = new JSDOM('<body><div id="fluxo-in"></div><textarea id="entrada"></textarea></body>', { runScripts: 'outside-only', pretendToBeVisual: true });
const w = dom.window;
w.ICO = new Proxy({}, { get: (_, n) => String(n) }); w.ICO_GITHUB = 'github';
w.svg = () => '<svg></svg>'; w.esc = x => String(x);
w.$ = (s, r = w.document) => r.querySelector(s);
w.$$ = (s, r = w.document) => Array.from(r.querySelectorAll(s));
w.ESTADO = { tela: 'chat', progresso: null, falasProcesso: [], ocupada: false };
for (const n of ['irPara', 'emilyFecha', 'restaurarAberturaAutomaticaNavegador', '_renderBolha',
  'rolarSePerto', 'abrirPainelNavegador', 'acoesDaMsg', '_marcarMensagemEstruturada'])
  w[n] = () => {};
let mostrandoEspera;
w.digitando = ativo => { mostrandoEspera = ativo; };
w.definirOcupada = v => { w.ESTADO.ocupada = !!v; };
w._desenharMarkdown = (el, t) => { el.textContent = t; };
w.eval('let _avatarEmily="";' +
  app.slice(app.indexOf('function novaMsg('), app.indexOf('function fontesDaResposta')) +
  app.slice(app.indexOf('const _NOME_BONITO = {'), app.indexOf('/* ── Geração de imagem')));

const fluxo = w.document.querySelector('#fluxo-in');
const ordem = () => [...fluxo.children].map(el =>
  el.classList.contains('de-user') ? 'user:' + el.textContent.replace('Você', '').trim()
    : el.classList.contains('progresso') ? 'atividade' : el.className);

w.novaMsg('user', 'faz a tarefa');
w.progresso('inicio');
assert.equal(mostrandoEspera, true, 'o turno começa com o indicador de pensamento');
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'ls' } });
assert.equal(mostrandoEspera, false, 'a primeira ferramenta assume o indicador');
w.progresso('resultado', { nome: 'executar_terminal', ok: true, resultado: 'ok' });
w.progresso('fala', { texto: 'Achei o arquivo.' });
const painel = w.ESTADO.progresso;
painel.classList.add('aberto');

// Resposta de cartão / mensagem durante a tarefa.
w.novaMsg('user', 'lembra de testar também');
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'pytest' } });
w.progresso('fala', { texto: 'Rodando os testes.' });

assert.deepEqual(ordem(), ['user:faz a tarefa', 'atividade', 'user:lembra de testar também', 'atividade']);
assert.notEqual(w.ESTADO.progresso, painel);
assert.ok(painel.classList.contains('aberto'));
assert.match(painel.textContent, /Achei o arquivo/);
assert.doesNotMatch(painel.textContent, /Rodando os testes/);
assert.match(w.ESTADO.progresso.textContent, /Rodando os testes/);
assert.deepEqual([...w.ESTADO.falasProcesso], ['Achei o arquivo.', 'Rodando os testes.'],
  'os comentários continuam fora da resposta final');

w.progresso('fim');
assert.deepEqual(ordem(), ['user:faz a tarefa', 'user:lembra de testar também']);
assert.equal(w.ESTADO.progresso, null);

// Fora de tarefa, mensagem normal não mexe em nada e não some.
w.definirOcupada(false);
w.novaMsg('user', 'oi');
w._recolherAtividade();
assert.deepEqual(ordem(), ['user:faz a tarefa', 'user:lembra de testar também', 'user:oi']);

// Mensagem do Vitor ENQUANTO um comando roda: o comando não pode virar
// "Interrompido"; o resultado dele fecha a etapa no painel original.
fluxo.innerHTML = '';
w.ESTADO.trechosAtividade = []; w.ESTADO.progresso = null;
w.novaMsg('user', 'tarefa longa');
w.progresso('inicio');
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'sleep 25' } });
w.novaMsg('user', 'chegou?');
const [rodando] = w.$$('.progresso', fluxo);
assert.doesNotMatch(rodando.textContent, /Interrompido/, 'fala do Vitor não interrompe a etapa');
assert.equal(w.$$('.passo.trabalhando', rodando).length, 1, 'etapa continua rodando');
w.progresso('resultado', { nome: 'executar_terminal', ok: true, resultado: 'pronto' });
assert.match(rodando.textContent, /Concluído/);
assert.doesNotMatch(rodando.textContent, /Interrompido/);
assert.deepEqual(ordem(), ['user:tarefa longa', 'atividade', 'user:chegou?']);
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'uptime' } });
assert.notEqual(w.ESTADO.progresso, rodando);
w.progresso('resultado', { nome: 'executar_terminal', ok: true, resultado: 'ok' });
w.progresso('fim');
assert.deepEqual(ordem(), ['user:tarefa longa', 'user:chegou?']);

// Resposta final chegando antes do 'fim' também preserva a fala do meio.
fluxo.innerHTML = '';
w.ESTADO.trechosAtividade = []; w.ESTADO.progresso = null; w.ESTADO.falasDuranteTarefa = [];
w.novaMsg('user', 'outra tarefa');
w.progresso('inicio');
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'ls' } });
w.novaMsg('user', 'e aí?');
w._recolherAtividade();
assert.deepEqual(ordem(), ['user:outra tarefa', 'user:e aí?']);

// Parar conserva os passos, inclusive o que estava sem resultado.
fluxo.innerHTML = '';
w.ESTADO.trechosAtividade = []; w.ESTADO.progresso = null;
w.novaMsg('user', 'Refatore o projeto');
w.progresso('inicio');
w.progresso('ferramenta', { nome: 'ler_arquivo', args: { caminho: 'app.py' } });
w.progresso('resultado', { nome: 'ler_arquivo', ok: true, resultado: 'arquivo lido' });
w.progresso('ferramenta', { nome: 'executar_terminal', args: { comando: 'pytest -q' } });
w.progresso('parada');
const parado = w.ESTADO.progresso;
assert.ok(parado.isConnected);
assert.ok(parado.classList.contains('aberto'));
assert.match(parado.textContent, /Interrompido antes do resultado/);
assert.match(parado.textContent, /Concluído/);
assert.equal(w.$$('.de-emily', fluxo).length, 0);
w.progresso('inicio');
w.progresso('ferramenta', { nome: 'ler_arquivo' });
assert.notEqual(w.ESTADO.progresso, parado);
assert.ok(parado.isConnected);
w.progresso('fim');
assert.equal(parado.isConnected, false);

async function testarEnvio() {
  const avisos = [];
  w.perguntaNoComposer = () => null;
  for (const n of ['desenharAnexos', 'ajustarEntrada', 'recarregarConversas']) w[n] = () => {};
  w.markdown = texto => texto;
  w.toast = (texto, tipo) => avisos.push(tipo);
  w.eval('let _navegacaoGeracao = 0;' +
    app.slice(app.indexOf('function mensagemComAnexos('), app.indexOf('function imagemNoChat(')) +
    app.slice(app.indexOf('async function enviar()')).split('\n/*')[0]);
  w.ESTADO.atual = w.ESTADO.turnoCid = 'chat-ativo';
  w.ESTADO.ultimoPedido = 'pedido original';
  w.ESTADO.anexos = [{ nome: 'print.png', caminho: 'print.png', previa: 'data:image/png;base64,aA==' }];
  w.progresso('inicio');
  w.progresso('ferramenta', { nome: 'executar_terminal' });
  const ativo = w.ESTADO.progresso;
  w.digitando = () => assert.fail('complemento não troca o indicador atual');
  w.definirOcupada = () => assert.fail('complemento não altera a ocupação');
  w.tenta = async (metodo, args) => {
    assert.equal(metodo, 'enviar_arquivos');
    assert.deepEqual([...args], ['print.png']);
    return 'chat-ativo';
  };
  await w.enviar();
  assert.equal(w.ESTADO.anexos.length, 0);
  assert.ok(w.$('.chat-anexo-imagem', fluxo));
  w.tenta = async () => null;
  w.$('#entrada').value = 'mais uma informação';
  await w.enviar();
  assert.equal(w.ESTADO.ultimoPedido, 'pedido original');
  assert.equal(w.ESTADO.progresso, null);
  assert.ok(w.ESTADO.trechosAtividade.includes(ativo));
  assert.deepEqual(avisos, [undefined]);
  assert.match(fluxo.textContent, /mais uma informação/);

  w.ESTADO.turnoId = 'execucao-original';
  w.tenta = async (metodo, texto, remoto, origem, pedido, cid, turno) => {
    assert.equal(turno, 'execucao-original');
    return { codigo: 'turno_expirou', erro: 'A tarefa mudou.' };
  };
  w.$('#entrada').value = 'complemento atrasado';
  await w.enviar();
  assert.equal(w.$('#entrada').value, 'complemento atrasado');
  assert.doesNotMatch(fluxo.textContent, /complemento atrasado/);

  w.eval('const _perguntasUsuario = new Map(); let _perguntaExpandida = null;' +
    app.slice(app.indexOf('function perguntaNoComposer('), app.indexOf('function emilyCodeEvento(')));
  w.mostrarPerguntaUsuario({ id: 'p', cid: 'chat-ativo', pergunta: 'Qual opção?' });
  w.$('.pergunta-minimizar').click();
  assert.equal(w.perguntaNoComposer('chat'), undefined, 'minimizar deixa o chat livre para nova instrução');
  w.$('.pergunta-atalho').click();
  w.$('.pergunta-chat').click();
  assert.equal(w.perguntaNoComposer('chat').id, 'p', 'só o botão de resposta vincula o compositor');

  fluxo.innerHTML = '';
  w.ESTADO.progresso = null;
  w.definirOcupada = () => {};
  w.novaMsg('user', 'Mantém também o total ignorado', {indice: 1});
  w.eval(app.slice(app.indexOf('function mostrarContinuarTurnoParado('), app.indexOf('async function novaConversa(')));
  w.mostrarTurnoPendente('chat-ativo', {parado: true, trilha: [
    {tipo:'fala', texto:'Estou lendo o projeto.'}, {tipo:'complemento', indice:1},
  ]});
  assert.match(fluxo.firstElementChild.textContent, /Estou lendo o projeto/);
  const retomar = w.$('.continuar-turno-parado button');
  assert.equal(retomar.textContent, 'Continuar');
  w.tenta = async (metodo, cid) => {
    assert.equal(metodo, 'continuar_turno_parado');
    assert.equal(cid, 'chat-ativo');
    return true;
  };
  await retomar.onclick();
  assert.equal(w.$('.continuar-turno-parado'), null);

  // Ao reabrir, falas da Emily e do Vitor continuam entre as mesmas ações.
  fluxo.innerHTML = '';
  w.novaMsg('user', 'corrija o CLI', {indice: 0});
  w.novaMsg('user', 'preserva os acentos', {indice: 1});
  const resposta = w.novaMsg('emily', 'Pronto, testei o CLI.', {indice: 2});
  const etapa = nome => ({tipo: 'ferramenta', nome, situacao: 'Concluída'});
  const trilha = [
    etapa('ler_arquivos'), {tipo:'fala', texto:'Achei a função.'},
    ...['aplicar_patch', 'executar_terminal', 'revisar_mudancas', 'contexto_recuperar'].map(etapa),
    {tipo:'complemento', indice:1},
    {tipo:'fala', texto:'Acrescentei um teste para os acentos.'},
    etapa('executar_terminal'),
  ];
  w.desenharTrilhaSalva(resposta, trilha);
  w.desenharTrilhaSalva(resposta, trilha);
  // Tarefa concluída: a trilha fica num "Histórico da tarefa" recolhido dentro
  // da resposta, um trecho por mensagem do Vitor, na ordem em que aconteceram.
  assert.deepEqual(ordem(), ['user:corrija o CLI', 'user:preserva os acentos', 'msg de-emily']);
  const historico = w.$('.historico-tarefa', resposta);
  assert.equal(historico.tagName, 'DETAILS');
  assert.equal(historico.open, false);
  const [antesDoComplemento, depois] = w.$$('.historico-tarefa > .trilha-salva', resposta);
  assert.equal(w.$$('.grupo-ferramentas', antesDoComplemento).length, 4);
  assert.equal(w.$$('.passo-salvo', antesDoComplemento).length, 5);
  assert.match(antesDoComplemento.textContent, /Achei a função/);
  assert.match(depois.textContent, /Acrescentei um teste/);
  assert.doesNotMatch(antesDoComplemento.textContent, /Acrescentei um teste/);
  dom.window.close();
  console.log('ok: texto, anexos e indicador durante tarefa');
}
testarEnvio().catch(erro => { console.error(erro); process.exitCode = 1; dom.window.close(); });
