/* ════════════════════════════════════════════════════════════════
   app.js — a lógica da interface da Emily

   O contrato com o Python é pequeno de propósito:

   Python -> JS :  Emily.on(evento, dados)     (via evaluate_js)
   JS -> Python :  pywebview.api.<metodo>(...)  (devolve Promise)

   Nada aqui sabe como a Emily pensa. Isto desenha e avisa.
   ════════════════════════════════════════════════════════════════ */

/* ════════════════════════════════════════════════════════════════
   MODO OFICINA
   Api de mentira com dados de amostra, pra dar pra mexer no CSS num
   navegador comum com DevTools.

   NÃO é ligada por protocolo. O pywebview 5 também serve por http local,
   então checar o protocolo instalava isto em cima da ponte de verdade e a
   Emily abria com conversas de amostra. Quem decide é o esperarPonte():
   ele chama isto só depois de esperar a ponte real e ela não vir.
   ════════════════════════════════════════════════════════════════ */

function oficina() {
  if (pontePronta()) return false;
  console.info('[emily] modo oficina: api de mentira, dados de amostra');
  let urlNavegadorOficina = 'about:blank';
  let larguraNavegadorOficina = 500, alturaNavegadorOficina = 650;

  const conversas = [
    { id: '1', titulo: 'Expulsar alguém do servidor', mexida: Date.now() / 1000 - 300 },
    { id: '2', titulo: 'Mods pesados do modpack', mexida: Date.now() / 1000 - 7200 },
    { id: '3', titulo: 'Erro de importação no main', mexida: Date.now() / 1000 - 100000 },
    { id: '4', titulo: 'Preço da RTX 5090', mexida: Date.now() / 1000 - 900000 },
  ];
  let demoOficina = false;
  const api = {
    editor_ai_estado: () => ({ok:true,job:null,restart_pending:false}),
    editor_ai_enviar: () => ({ok:false,error:'Esta é uma prévia. Use a Emily instalada para editar com o modelo.'}),
    editor_estado: () => ({ok:true}),
    editor_rascunho: () => ({ok:true,saved_at:Date.now()/1000}),
    editor_recuperar: () => ({ok:true,draft:null}),
    editor_limpar_rascunho: () => ({ok:true}),
    editor_fechar: () => ({ok:true}),
    editor_painel_abrir: () => ({ok:false,error:'Prévia no navegador; a Emily instalada abre uma janela separada.'}),
    editor_painel_estado: () => ({ok:true}),
    editor_painel_ocultar: () => ({ok:true}),
    editor_carregar: () => ({ok:true, document: window.EmilyEditorCore.blank(), revision:'oficina'}),
    editor_salvar: (document) => ({ok:true, document, revision:'oficina', saved:['Prévia do navegador'], publication:{ok:false,message:'Prévia: teste o salvamento na Emily instalada.'}}),
    tema_estado: () => { try { return localStorage.getItem('emily_tema') || 'padrao'; } catch (_) { return 'padrao'; } },
    tema_definir: () => true,
    tema_musica_estado: () => ({ volume: 0.35, mudo: false }),
    tema_musica_definir: () => true,
    app_ajustes_estado: () => ({ ok: true, ...(window._ajustesOficina ||= {
      ui_fonte_chat_px: 16, ui_fonte_codigo_px: 12.5, ui_fonte_chat: 'padrao', ui_acento: '',
      ui_reduzir_animacoes: false, composer_enviar: 'enter', composer_corretor: false,
      composer_durante_tarefa: 'complemento', notificar_fim_tarefa: true, notificar_aprovacao: true,
      iniciar_oculta: false, arquivar_inativas_dias: 0, atalhos: {},
      inicio_windows: { disponivel: false, ativo: false, motivo: 'Prévia no navegador.' } }) }),
    app_ajuste_definir: (chave, valor) => {
      window._ajustesOficina ||= {};
      window._ajustesOficina[chave] = valor;
      return { ok: true, estado: window._ajustesOficina };
    },
    notificar_windows: () => false,
    dados_estado: () => ({ ok: true, pasta: 'C:\\Users\\voce\\AppData\\Local\\Emily', conversas: 42, arquivadas: 5,
      itens: [{ id: 'conversas', nome: 'Conversas', bytes: 18300000, existe: true },
              { id: 'memoria', nome: 'Memória de fatos', bytes: 41000, existe: true },
              { id: 'navegador', nome: 'Navegador interno (cookies, cache e histórico)', bytes: 286000000, existe: true }] }),
    dados_abrir_pasta: () => false,
    uso_tokens: () => ({ ok: true, periodo: '7d', registro_desde: Date.now() / 1000 - 9 * 86400,
      modelos: [{ modelo: 'claude-sonnet-5.5', provedor: 'omniroute', chamadas: 318, entrada: 9120000, saida: 402000, cache: 6100000 },
                { modelo: 'kimi-k3.1-pro', provedor: 'kimi', chamadas: 41, entrada: 610000, saida: 38000, cache: 0 }],
      total: { chamadas: 359, entrada: 9730000, saida: 440000, cache: 6100000 } }),
    navegador_interno_dados: () => ({ ok: true, aberto: false,
      tamanhos: { historico: 3200000, cookies: 21000000, cache: 260000000, senhas: 180000 } }),
    estado_demo: () => ({ ativo: demoOficina, nome: demoOficina ? 'Visitante' : '', turnos_ativos: 0 }),
    iniciar_demo: () => ({ ok: true, ativo: (demoOficina = true), nome: 'Visitante' }),
    encerrar_demo: () => ({ ok: true, ativo: (demoOficina = false) }),
    perfil: () => ({ nome: 'Vitor', sub: '', avatar: '', avatar_usuario: '' }),
    sugestoes: () => ([
      { icone: 'monitor', texto: 'olha minha tela e me diz o que tá errado' },
      { icone: 'musica',  texto: 'toca uma música boa pra eu focar' },
      { icone: 'pasta',   texto: 'organiza minha pasta de downloads' },
      { icone: 'disco',   texto: 'quanto espaço eu ainda tenho no disco?' },
    ]),
    listar_conversas: () => conversas,
    abrir_conversa: () => ([
      { papel: 'user', texto: 'olha minha tela e me diz o que tá errado' },
      { papel: 'assistant', texto: 'Ó, achei. Falta o **import** na linha 12:\n\n```python\nimport ferramentas\n```\n\nDois detalhes:\n\n- o interpretador selecionado é o do sistema, não o do venv\n- o `modelo.py` tem alteração não salva\n\nQuer que eu conserte?' },
    ]),
    nova_conversa: () => 'novo',
    ir_tela_inicial: () => true,
    renomear_conversa: () => true, apagar_conversa: () => true,
    fixar_conversa: (id, v) => { const c = conversas.find(x => x.id === id); if (c) { c.fixada = !!v; if (v) c.arquivada = false; } return true; },
    arquivar_conversa: (id, v) => { const c = conversas.find(x => x.id === id); if (c) { c.arquivada = !!v; if (v) c.fixada = false; } return true; },
    marcar_nao_lida: (id, v) => { const c = conversas.find(x => x.id === id); if (c) c.nao_lida = !!v; return true; },
    ordenar_fixadas: () => true, ramificar_conversa: () => '', conversa_markdown: () => '# Conversa',
    buscar_conversas: () => [],
    enviar: () => true, regenerar: () => ({ ok: true, mensagens: [] }), copiar: () => true,
    voz_texto_estado: () => false, voz_texto_definir: ativo => ativo,
    ptt_tecla_estado: () => ({ tecla: 'mb5', rotulo: 'Botão lateral 2', padrao: 'mb5' }),
    ptt_tecla_capturar: () => new Promise(resolve => {
      const aoTeclar = e => {
        document.removeEventListener('keyup', aoTeclar, true);
        resolve({ ok: true, tecla: `scan:${e.keyCode}`, rotulo: e.key });
      };
      document.addEventListener('keyup', aoTeclar, true);
    }),
    ptt_tecla_cancelar: () => true,
    enviar_arquivos: () => 'novo',
    ptt: () => true, capturar_tela: () => true, enviar_arquivo: () => true,
    escolher_arquivos: () => [], salvar_colado: () => null,
    colar_imagem_nativa: () => ({ ok: false, erro: 'indisponivel' }),
    resolver_arrastados: () => [], salvar_imagem: () => 'demo.png',
    listar_apps: () => ([
      { nome: 'Discord', cor: '#5865F2', letra: 'D', tinta: '#fff', existe: true },
      { nome: 'Steam', cor: '#171a21', letra: 'S', tinta: '#fff', existe: true },
      { nome: 'Brave', cor: '#FB542B', letra: 'B', tinta: '#fff', existe: true },
    ]),
    abrir_app: () => true,
    uso_contexto: () => ({context:{percent:37.5, used:375000, limit:1000000, effective_limit:950000, model:'kr/claude-sonnet-5.5', source:'Catálogo do provedor omniroute'}}),
    provedor_publico_estado: () => ({ disponivel: false }),
    provedor_publico_modelos: () => ({ ok: false, mensagem: 'Prévia sem conexão com a API.' }),
    provedor_publico_testar: () => ({ ok: false, mensagem: 'Prévia sem conexão com a API.' }),
    provedor_publico_salvar: () => ({ ok: false, mensagem: 'Prévia sem conexão com a API.' }),
    provedor_publico_ajuda: () => false,
    estado_automacao: () => ({ monitor_downloads: true, monitor_discord: false,
      mudo: false, autonomia_experimental: false, discord_seguir_call: false,
      audio_preprocess_denoise: true, audio_preprocess_normalize: true,
      audio_preprocess_vad: true }),
    agente_ui_estado: () => ({ estado: 'parado', objetivo: '', passo: 0, max_passos: 50,
      mensagem: '', erro: '', ativo: false,
      backend: { nome: 'oficina', captura: true, entrada: true, janelas: true, motivo_indisponivel: '' },
      historico: [] }),
    agente_ui_iniciar: objetivo => ({ ok: true, mensagem: 'Agente iniciado.', estado: {
      estado: 'rodando', objetivo, passo: 1, max_passos: 50, mensagem: 'Analisando a tela',
      erro: '', ativo: true,
      backend: { nome: 'oficina', captura: true, entrada: true, janelas: true, motivo_indisponivel: '' },
      historico: [] } }),
    agente_ui_pausar: () => ({ ok: true, mensagem: 'Agente pausado.', estado: {
      ...(ESTADO.agenteUI || {}), estado: 'pausado', ativo: true } }),
    agente_ui_retomar: () => ({ ok: true, mensagem: 'Agente retomado.', estado: {
      ...(ESTADO.agenteUI || {}), estado: 'rodando', ativo: true } }),
    agente_ui_cancelar: () => ({ ok: true, mensagem: 'Cancelamento solicitado.', estado: {
      ...(ESTADO.agenteUI || {}), estado: 'cancelado', ativo: false } }),
    agente_ui_mensagem: () => ({ ok: true, mensagem: 'Instrução enviada.', estado: ESTADO.agenteUI || {} }),
    responder_pergunta_usuario: () => true,
    responder_aprovacao: () => true,
    turno_ativo_estado: () => ({}),
    parar_tudo: () => ({ ok: true, parou: ['turno'] }),
    permissoes_estado: () => ({ modo: 'padrao', tomada_pc_perguntar: true, sandbox: true,
      pastas_padrao: ['/home/vitor/Projeto Emily', '/home/vitor/Downloads', '/tmp'], pastas_extras: [],
      regras: [{ prefixo: ['dnf', 'install'], justificativa: "aprovado com 'sempre permitir'" }] }),
    permissoes_definir: (campo, valor) => ({ ok: true, estado: { modo: campo === 'modo' ? valor : 'padrao',
      tomada_pc_perguntar: true, sandbox: true, pastas_padrao: ['/home/vitor/Downloads'], pastas_extras: [], regras: [] } }),
    navegador_interno_acao: (acao, dados = {}) => {
      if (acao === 'abrir') urlNavegadorOficina = dados.url || 'about:blank';
      if (acao === 'dimensionar') {
        larguraNavegadorOficina = dados.largura || larguraNavegadorOficina;
        alturaNavegadorOficina = dados.altura || alturaNavegadorOficina;
      }
      return {ok: true, url: urlNavegadorOficina,
        titulo: urlNavegadorOficina === 'about:blank' ? 'Página em branco' : 'Prévia do navegador',
        imagem: '', largura: larguraNavegadorOficina, altura: alturaNavegadorOficina,
        abas: [{indice: 0, url: urlNavegadorOficina, titulo: 'Prévia', ativa: true}]};
    },
    set_toggle: () => true, organizar_downloads: () => 'Separei 23 arquivos por tipo.',
    estado_modelo: () => {
      const m = (id, nome, ctx) => ({ id, nome, sobre: ctx });
      const modelos = [
        m('kr/claude-sonnet-5.5', 'Claude Sonnet 5.5', '1M de contexto'),
        m('kr/claude-opus-5.5', 'Claude Opus 5.5', '1M de contexto'),
        m('kr/claude-opus-5', 'Claude Opus 5', '1M de contexto'),
        m('kr/claude-sonnet-5', 'Claude Sonnet 5', '1M de contexto'),
        m('kr/claude-opus-4.8', 'Claude Opus 4.8', '1M de contexto'),
        m('kr/claude-sonnet-4.6', 'Claude Sonnet 4.6', '1M de contexto'),
        m('kr/claude-sonnet-4.5', 'Claude Sonnet 4.5', '200k de contexto'),
        m('kr/claude-haiku-4.5', 'Claude Haiku 4.5', '200k de contexto'),
      ];
      return {
        provedor: 'omniroute', modelo: 'kr/claude-sonnet-5.5', raciocinio: 'medio',
        modelos, provedores: [{ id: 'omniroute', nome: 'Kiro (Oracle)', modelos }],
        niveis: [
          { id: 'desligado', nome: 'Sem raciocínio' }, { id: 'baixo', nome: 'Baixo' }, { id: 'medio', nome: 'Médio' },
          { id: 'alto', nome: 'Alto' }, { id: 'extra_alto', nome: 'Extra alto' }, { id: 'maximo', nome: 'Máximo' },
        ],
      };
    },
    visual_modelo_estado: () => ({provedor: 'omniroute', modelo: 'kr/claude-opus-5', raciocinio: 'medio',
      provedores: [{id: 'omniroute', nome: 'Kiro (Oracle)', modelos: [
        {id: 'kr/claude-opus-5', nome: 'Claude Opus 5'}, {id: 'kr/claude-sonnet-5.5', nome: 'Claude Sonnet 5.5'},
        {id: 'kr/claude-haiku-4.5', nome: 'Claude Haiku 4.5'},
      ]}]}),
    visual_modelo_niveis: () => [
      {id: 'desligado', nome: 'Sem raciocínio'}, {id: 'baixo', nome: 'Baixo'}, {id: 'medio', nome: 'Médio'},
      {id: 'alto', nome: 'Alto'}, {id: 'extra_alto', nome: 'Extra alto'}, {id: 'maximo', nome: 'Máximo'},
    ],
    visual_modelo_definir: () => true,
    definir_provedor_e_modelo: () => true,
    definir_modelo: () => true, definir_raciocinio: () => true, definir_modo_rapido_codex: () => false,
    estado_perfil: () => ({ nome: 'Vitor', avatar_usuario: '', personalidade_extra: '' }),
    definir_perfil: () => true, escolher_avatar: () => '',
    code_listar_conversas: () => ([
      { id: 'code-demo', titulo: 'Refatorar o módulo de memória', mexida: Date.now() / 1000,
        quantas: 2, ativa: true, projeto: '/projetos/emily' },
    ]),
    code_abrir_conversa: () => ([
      { papel: 'user', texto: 'revisa o módulo de memória e separa a persistência' },
      { papel: 'emily', texto: 'Achei o acoplamento. Vou separar a leitura e a gravação sem mudar o contrato público.' },
    ]),
    code_criar_conversa: () => 'code-demo', code_renomear_conversa: () => true,
    code_apagar_conversa: () => true,
    emily_code_estado: () => ({ projeto: '/projetos/emily', permitir_sempre: [] }),
    emily_code_enviar: (_texto, cid) => ({ ok: true, cid: cid || 'code-demo' }),
    emily_code_definir_projeto: caminho => `Pasta de projeto definida: ${caminho}`,
    emily_code_escolher_pasta: () => '', emily_code_cancelar_pasta: () => true,
    playlist: () => ([
      { video_id: 'dQw4w9WgXcQ', titulo: 'Rick Astley - Never Gonna Give You Up', thumb: 'https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg' },
      { video_id: '9bZkp7q19f0', titulo: 'PSY - GANGNAM STYLE', thumb: 'https://i.ytimg.com/vi/9bZkp7q19f0/mqdefault.jpg' },
    ]),
    playlist_geral: () => ({
      playlists: {
        default: { musicas: [
          { video_id: 'dQw4w9WgXcQ', titulo: 'Rick Astley - Never Gonna Give You Up', thumb: 'https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg' },
        ], quantidade: 1 },
      },
      ativa: 'default',
      favoritos: { 'dQw4w9WgXcQ': true },
    }),
    playlist_criar: () => ({ ok: true }), playlist_selecionar: () => true,
    playlist_renomear: () => ({ ok: true }), playlist_apagar: () => true,
    playlist_foto: () => ({ ok: true }),
    playlist_favoritar: () => true,
    playlist_buscar_preview: () => ({ resultados: [
      { video_id: 'dQw4w9WgXcQ', titulo: 'Rick Astley - Never Gonna Give You Up', thumb: 'https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg' },
      { video_id: '9bZkp7q19f0', titulo: 'PSY - GANGNAM STYLE', thumb: 'https://i.ytimg.com/vi/9bZkp7q19f0/mqdefault.jpg' },
    ] }),
    playlist_adicionar: () => true,
    playlist_buscar_e_add: () => ({ erro: 'Mock: backend não disponível no preview.' }),
    playlist_remover: () => true,
    player_estado: () => ({ volume: 100, loop: 1, shuffle: false, playlist: 'default', indice: -1, video_id: null, posicao: 0 }),
    player_salvar_estado: () => true,
    cloud_listar: (_parent, filtro, busca) => {
      const agora = Date.now() / 1000;
      const itens = [
        {id:'cf1',tipo:'pasta',nome:'Downloads da Emily',mime:'',tamanho:0,tamanho_legivel:'0 B',categoria:'pasta',icone:'pasta',favorito:true,criado_em:agora-90000,alterado_em:agora-200,estado_sync:'local',extensao:'',tem_preview:false,preview_url:''},
        {id:'cf2',tipo:'arquivo',nome:'Episódio 12 — 720p.mp4',mime:'video/mp4',tamanho:734003200,tamanho_legivel:'700.0 MB',categoria:'video',icone:'video',favorito:false,criado_em:agora-7000,alterado_em:agora-7000,estado_sync:'sincronizado',extensao:'.mp4',tem_preview:false,preview_url:''},
        {id:'cf3',tipo:'arquivo',nome:'broxasRPG-modpack.zip',mime:'application/zip',tamanho:188743680,tamanho_legivel:'180.0 MB',categoria:'compactado',icone:'arquivo',favorito:true,criado_em:agora-18000,alterado_em:agora-18000,estado_sync:'local',extensao:'.zip',tem_preview:false,preview_url:''},
        {id:'cf4',tipo:'arquivo',nome:'anotações-do-projeto.md',mime:'text/markdown',tamanho:12400,tamanho_legivel:'12.1 KB',categoria:'documento',icone:'documento',favorito:false,criado_em:agora-400,alterado_em:agora-400,estado_sync:'local',extensao:'.md',tem_preview:false,preview_url:''},
      ].filter(i => !busca || i.nome.toLowerCase().includes(String(busca).toLowerCase()))
       .filter(i => filtro !== 'favoritos' || i.favorito);
      return {ok:true,itens,breadcrumb:[],status:{uso_legivel:'880.0 MB',livre_legivel:'211.4 GB',arquivos:3,bytes_fisicos:922746880,bytes_livres:226989932544,s3_ativo:true,sincronizados:1}};
    },
    cloud_detalhes: id => ({ok:true,item:{id,nome:id==='cf2'?'Episódio 12 — 720p.mp4':'Arquivo da Emily',tipo:'arquivo',categoria:'video',icone:'video',tamanho_legivel:'700.0 MB',pasta_nome:'Meus arquivos',origem:'Emily',estado_sync:'sincronizado',versoes:[{}],preview_url:''}}),
    cloud_armazenamento_estado: () => ({ok:true,pasta:'D:/Emily Cloud',uso_legivel:'880 MB',livre_legivel:'211 GB'}),
    cloud_escolher_armazenamento: () => ({ok:true,cancelado:true}),
    cloud_migrar_armazenamento: destino => ({ok:true,destino}),
    cloud_criar_pasta: nome => ({ok:true,item:{nome}}), cloud_renomear: () => ({ok:true}),
    cloud_favoritar: () => ({ok:true}), cloud_lixeira: () => ({ok:true}),
    cloud_restaurar: () => ({ok:true}), cloud_excluir: () => ({ok:true}),
    cloud_exportar: () => ({ok:true,caminho:'~/Downloads/arquivo'}), cloud_abrir: () => ({ok:true}),
    cloud_visualizar: id => ({ok:true,url:'',item:{id,nome:'Arquivo de demonstração',tipo:'arquivo',mime:'text/plain',categoria:'documento',extensao:'.txt',tamanho:20,tamanho_legivel:'20 B'}}),
    cloud_ler_texto: () => ({ok:true,texto:'Visualizador interno da Emily Cloud.'}),
    cloud_compactado_listar: () => ({ok:true,formato:'zip',total_arquivos:2,bytes_extraidos:300,entradas:[{caminho:'docs/leia.txt',diretorio:false,tamanho:120},{caminho:'imagens/foto.png',diretorio:false,tamanho:180}]}),
    cloud_compactado_extrair: () => ({ok:true,extraidos:2}),
    cloud_anexar: () => ({nome:'arquivo.txt',caminho:'/tmp/arquivo.txt',previa:''}),
    cloud_sincronizar: () => ({ok:true}), cloud_compartilhar: () => ({ok:true,url:'https://exemplo.invalid/share'}),
    cloud_escolher_importar: () => ({ok:true,cancelado:true,itens:[]}),
    cloud_escolher_pasta_importar: () => ({ok:true,cancelado:true,itens:[]}),
    cloud_importar_caminhos: () => ({ok:true,itens:[]}),
    listar_memoria: () => {
      // Muitos fatos de propósito, pra dar pra ver a paginação na oficina.
      const base = [
        'Vitor gosta de Hollow Knight.',
        'O usuário se chama Vitor, tem 19 anos, é brasileiro e mora em SP.',
        'Trabalha com código (programador).',
        'Gosta do estilo antigo do canal Celbit.',
        'Costuma trabalhar até tarde, pelo menos até meia-noite.',
      ];
      return Array.from({ length: 23 }, (_, i) => base[i % base.length] + ` (#${i + 1})`);
    },
    add_fato: () => true, del_fato: () => true,
    memoria_unificada_estado: () => ({ ativa: false, flag: false }),
    memoria_unificada_listar: () => [],
    memoria_unificada_esquecer: () => true,
    memoria_unificada_reativar: () => true,
    sistema: () => ({ cpu: 34 + Math.random() * 20, ram: 61,
                      hora: new Date().toTimeString().slice(0, 5), data: 'sexta, 22/08' }),
    logs_ler: () => ({ ok: true, caminho: '~/.emily_log.txt', tamanho: 7421,
      texto: '[MAIN] Emily iniciada\n[SERVIDOR] Rodando na porta 5000\n[NGROK] URL pública: https://exemplo.ngrok.app\n',
      ngrok: { estado: 'online', url: 'https://exemplo.ngrok.app', erro: '' } }),
    logs_limpar: () => true,
    logs_reiniciar_ngrok: () => true,
    emily_atualizacao_inicio: () => ({ verificar: false, em_pacote: false }),
    casa_estado: () => ({ ok: true, configurada: true, dispositivos: [
      { id: 'luz1', nome: 'Lâmpada', tipo: 'luz', ligada: true, modo: 'cor', cor: 'laranja', brilho: 80, temperatura: 40 },
      { id: 'tom1', nome: 'Tomada', tipo: 'tomada', ligada: true, potencia_w: 142, tensao_v: 127,
        ao_voltar_energia: 'volta como estava', aparelho: 'ventilador' },
    ] }),
    voz_fish_estado: () => ({ ok: true, atual: 'emily', vozes: [
      { chave: 'emily', nome: 'Emily', detalhe: 'A voz de sempre (EmilyV2)' },
      { chave: 'voz1', nome: 'Voz 1', detalhe: 'Garota fofa' },
      { chave: 'voz2', nome: 'Voz 2', detalhe: 'Fofa' },
    ] }),
    voz_fish_definir: chave => ({ ok: true, atual: chave }),
    casa_luz: (acao, v = {}) => ({ ok: true, mensagem: `Lâmpada ${acao === 'desligar' ? 'desligada' : 'ligada'}${v.cor ? ` em ${v.cor}` : ''}.` }),
    janela: () => true,
  };
  window.pywebview = { api };
  window.dispatchEvent(new Event('pywebviewready'));
  return true;
}

const $  = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

/* ── A ponte ────────────────────────────────────────────────────────
   Duas armadilhas aqui, as duas já pagas.

   1. Esperar SÓ o evento 'pywebviewready' não serve: dependendo de quando a
      WebView2 injeta a api, o evento pode disparar ANTES do app.js carregar,
      e o listener nunca é chamado.

   2. O pywebview 5 serve o index.html por um HTTP local (é pra isso que o
      bottle entra nas dependências), então `location.protocol` é 'http:'
      TAMBÉM em produção. O modo oficina, que era ligado por protocolo,
      instalava a api de mentira em cima da real — e a Emily abria mostrando
      conversas de amostra em vez das do Vitor. Agora a de mentira só entra
      depois de esperar a real e ela não vir. */

const ESPERA_PONTE_MS = 30000;   // teto pra ponte real subir (boot frio)
const ESPERA_OFICINA_MS = 1800;  // depois disso, sem ponte real, é oficina
const TETO_CHAMADA_MS = 8000;    // teto de UMA chamada, contado depois da ponte

const pontePronta = () => typeof window.pywebview?.api?.perfil === 'function';

let _avisouPonte = false;
function esperarPonte() {
  if (pontePronta()) return Promise.resolve(true);
  return new Promise(resolve => {
    const inicio = Date.now();
    let caiuNaOficina = false;
    const olhar = () => {
      if (pontePronta()) return resolve(true);
      const gasto = Date.now() - inicio;
      // Navegador comum: a ponte real nunca vem. Depois da espera curta,
      // entra a de mentira pra dar pra mexer no design.
      if (!caiuNaOficina && gasto > ESPERA_OFICINA_MS && oficina()) {
        caiuNaOficina = true;
        return resolve(true);
      }
      if (gasto > ESPERA_PONTE_MS) {
        if (!_avisouPonte) {
          _avisouPonte = true;
          console.error('[emily] a ponte com o Python não subiu');
        }
        return resolve(false);
      }
      setTimeout(olhar, 60);
    };
    window.addEventListener('pywebviewready', () => { if (pontePronta()) resolve(true); },
                            { once: true });
    olhar();
  });
}

async function api(metodo, ...args) {
  if (!await esperarPonte()) throw new Error('ponte indisponível');
  const fn = window.pywebview.api[metodo];
  if (!fn) throw new Error(`api.${metodo} não existe`);
  // Um ÚNICO argumento {teto: ms} ajusta o teto DESTE chamada e não vai pro
  // Python. Existe por causa do botão "Atualizar agora": o ensaio dele
  // importa o pacote inteiro e leva MINUTOS — com o teto padrão de 8s o JS
  // desistia no meio, mostrava erro e reabilitava o botão enquanto o
  // preflight seguia; um segundo clique punha dois processos disputando o
  // mesmo staging. Chamadas normais não passam nada e ficam como eram.
  let teto = TETO_CHAMADA_MS;
  // Operações grandes (importar vídeo/pasta, sincronizar) precisam passar
  // argumentos E um teto. O objeto de opções é retirado antes de chamar Python.
  const ultima = args[args.length - 1];
  if (ultima && typeof ultima === 'object' && typeof ultima.__teto === 'number') {
    teto = ultima.__teto;
    args.pop();
  }
  if (args.length === 1 && args[0] && typeof args[0].teto === 'number') {
    teto = args[0].teto;
    args = [];
  }
  return await Promise.race([
    Promise.resolve(fn(...args)),
    new Promise((_, rej) => setTimeout(
      () => rej(new Error(`api.${metodo} passou de ${teto}ms`)), teto)),
  ]);
}

/* Chamada que não deve derrubar a tela. Devolve null quando falha: é melhor
   desenhar sem um dado do que não desenhar. */
const tenta = (m, ...a) => api(m, ...a).catch(e => {
  console.warn(`[emily] ${m} falhou:`, e.message || e);
  return null;
});

const ESTADO = {
  remoto: (() => { try { return localStorage.getItem('emily_remoto') === '1'; } catch (_) { return false; } })(),
  tela: 'inicio',
  conversas: [],
  atual: null,
  turnoId: null,
  turnoCid: null,
  turnoEncerrado: null,
  turnoRevisao: 0,
  filtro: '',
  anexos: [],
  ultimoPedido: '',
  vozTexto: false,
  cfgPagina: 'geral',
  emilyAberta: null,
  emilyBolhaDoTurno: null,
  ditoNoCartao: '',
  textoStream: '',
  vozPrefixoFiel: false,
  progresso: null,
  // Frases de "processo" — os comentários que ela fala ANTES de agir ("peraí,
  // deixa eu ver"). Vão pro painel de progresso, e são removidas da resposta
  // final pra não ficar tudo embolado numa bolha só.
  falasProcesso: [],
  demo: false,
  demoAlternando: false,
  agenteUI: null,
  origemEnvio: null,
};

const AGENTE_UI_ESTADOS = {
  parado: 'Parado', iniciando: 'Iniciando', rodando: 'Rodando', capturando: 'Olhando a tela',
  decidindo: 'Decidindo', executando: 'Executando', vigiando: 'Vigiando', pausado: 'Pausado',
  concluido: 'Concluído', cancelado: 'Cancelado', erro: 'Erro', limite: 'Limite atingido',
  watchdog: 'Interrompido por segurança',
};

function aplicarEstadoAgenteUI(dados = {}) {
  const anterior = ESTADO.agenteUI || {};
  const estado = { ...anterior, ...dados, backend: { ...(anterior.backend || {}), ...(dados.backend || {}) } };
  ESTADO.agenteUI = estado;
  const painel = $('#agente-ui-painel');
  if (!painel) return;

  const nomeEstado = estado.estado || 'parado';
  const ativo = Boolean(estado.ativo);
  const pausado = nomeEstado === 'pausado';
  const objetivo = String(estado.objetivo || '').trim();
  const backend = estado.backend || {};
  const backendPronto = backend.captura !== false && backend.entrada !== false;
  const motivo = String(estado.erro || backend.motivo_indisponivel || '').trim();
  const resumo = estado.mensagem || estado.ultima_acao || AGENTE_UI_ESTADOS[nomeEstado] || nomeEstado;

  painel.dataset.estado = nomeEstado;
  painel.dataset.ativo = String(ativo);
  painel.classList.toggle('tem-alerta', Boolean(motivo) || !backendPronto);
  const botao = $('#btn-tela');
  botao?.classList.toggle('agente-ativo', ativo);
  botao?.classList.toggle('agente-alerta', Boolean(motivo) || !backendPronto);
  if (botao) botao.title = ativo
    ? `Agente visual: ${resumo || AGENTE_UI_ESTADOS[nomeEstado] || nomeEstado}`
    : 'Abrir agente visual';
  $('#agente-ui-resumo').textContent = resumo || 'Pronto para controlar a tela';
  $('#agente-ui-estado').textContent = AGENTE_UI_ESTADOS[nomeEstado] || nomeEstado;
  $('#agente-ui-backend').textContent = backend.nome || 'Desktop';
  $('#agente-ui-objetivo').textContent = objetivo || 'Sem objetivo ativo.';
  $('#agente-ui-passo').textContent = estado.passo
    ? `${estado.passo}/${estado.max_passos || '—'}` : '';

  const aviso = $('#agente-ui-aviso');
  aviso.hidden = !motivo;
  aviso.textContent = motivo;
  $('#agente-ui-execucao').hidden = !objetivo;
  $('#agente-ui-pausar').hidden = !ativo || pausado;
  $('#agente-ui-retomar').hidden = !ativo || !pausado;
  $('#agente-ui-cancelar').hidden = !ativo;
  $('#agente-ui-form-mensagem').hidden = !ativo;
  $('#agente-ui-form-iniciar').hidden = ativo;

  const bloqueado = Boolean(ESTADO.demo);
  $('#agente-ui-objetivo-input').disabled = bloqueado || ativo || !backendPronto;
  $('#agente-ui-iniciar').disabled = bloqueado || ativo || !backendPronto;
  $('#agente-ui-mensagem-input').disabled = bloqueado || !ativo;
  painel.title = bloqueado ? 'Agente visual bloqueado durante o Modo Demo' : '';

  renderizarPassosAgenteUI(estado, ativo);
}

// Painel de passos: o que o agente fez, o que pensou e onde mirou, com
// miniatura dos últimos prints. "Corrigir" manda uma instrução ao vivo já
// apontando o passo, sem parar a tarefa.
const AGENTE_UI_RESULTADOS = { ok: 'feito', falha: 'falhou', sem_efeito: 'sem efeito', executando: 'executando' };

function renderizarPassosAgenteUI(estado, ativo) {
  const pensamento = $('#agente-ui-pensamento');
  const lista = $('#agente-ui-passos');
  if (!pensamento || !lista) return;
  const textoPensamento = ativo ? String(estado.pensamento || '').trim() : '';
  pensamento.hidden = !textoPensamento;
  pensamento.textContent = textoPensamento;
  const percepcao = estado.percepcao || {};
  const meta = $('#agente-ui-backend');
  if (meta && percepcao.elementos) meta.textContent = `${(estado.backend || {}).nome || 'Desktop'} · ${percepcao.elementos} elementos`;

  const passos = Array.isArray(estado.passos) ? estado.passos.slice(-12).reverse() : [];
  lista.hidden = !passos.length;
  const assinatura = JSON.stringify(passos.map(p => [p.numero, p.resultado, p.alvo, Boolean(p.miniatura), ativo]));
  if (lista.dataset.assinatura === assinatura) return;
  lista.dataset.assinatura = assinatura;
  lista.replaceChildren(...passos.map(passo => {
    const item = document.createElement('li');
    item.className = 'agente-ui-passo-item';
    item.dataset.resultado = passo.resultado || 'ok';
    if (passo.miniatura) {
      const img = document.createElement('img');
      img.className = 'agente-ui-miniatura';
      img.src = `data:image/jpeg;base64,${passo.miniatura}`;
      img.alt = `Tela no passo ${passo.numero}${passo.alvo ? `, alvo: ${passo.alvo}` : ''}`;
      img.loading = 'lazy';
      item.appendChild(img);
    }
    const corpo = document.createElement('div');
    corpo.className = 'agente-ui-passo-corpo';
    const topo = document.createElement('div');
    topo.className = 'agente-ui-passo-topo';
    const numero = document.createElement('span');
    numero.className = 'agente-ui-passo-num';
    numero.textContent = `#${passo.numero}`;
    const status = document.createElement('span');
    status.className = 'agente-ui-passo-status';
    status.textContent = AGENTE_UI_RESULTADOS[passo.resultado] || passo.resultado || '';
    topo.append(numero, status);
    const descricao = document.createElement('p');
    descricao.className = 'agente-ui-passo-desc';
    descricao.textContent = passo.descricao || passo.acao || '';
    corpo.append(topo, descricao);
    for (const [classe, texto] of [['alvo', passo.alvo], ['pensou', passo.pensamento], ['detalhe', passo.detalhe]]) {
      if (!texto) continue;
      const linha = document.createElement('p');
      linha.className = `agente-ui-passo-${classe}`;
      linha.textContent = texto;
      corpo.appendChild(linha);
    }
    if (ativo) {
      const corrigir = document.createElement('button');
      corrigir.type = 'button';
      corrigir.className = 'agente-ui-corrigir';
      corrigir.textContent = 'Corrigir';
      corrigir.setAttribute('aria-label', `Corrigir o passo ${passo.numero}`);
      corrigir.onclick = () => {
        const campo = $('#agente-ui-mensagem-input');
        campo.value = `Sobre o passo ${passo.numero} (${passo.descricao || passo.acao}): `;
        campo.focus();
      };
      corpo.appendChild(corrigir);
    }
    item.appendChild(corpo);
    return item;
  }));
}

function posicionarPainelAgenteUI() {
  const painel = $('#agente-ui-painel');
  const botao = $('#btn-tela');
  if (!painel || !botao || painel.hidden) return;
  const ancora = botao.getBoundingClientRect();
  const direita = window.innerWidth <= 680 ? 10 : Math.max(10, window.innerWidth - ancora.right);
  painel.style.setProperty('--agente-ui-right', `${direita}px`);
  painel.style.setProperty('--agente-ui-bottom', `${Math.max(10, window.innerHeight - ancora.top + 10)}px`);
}

function definirPainelAgenteUI(aberto) {
  const painel = $('#agente-ui-painel');
  const botao = $('#btn-tela');
  if (!painel || !botao) return;
  painel.hidden = !aberto;
  botao.classList.toggle('ativo', Boolean(aberto));
  botao.setAttribute('aria-expanded', String(Boolean(aberto)));
  if (aberto) {
    posicionarPainelAgenteUI();
    requestAnimationFrame(() => $('#agente-ui-objetivo-input')?.focus());
  }
}

async function comandoAgenteUI(metodo, ...args) {
  const resultado = await tenta(metodo, ...args);
  if (!resultado) { toast('Não consegui falar com o agente visual.', 'erro'); return null; }
  if (resultado.estado) aplicarEstadoAgenteUI(resultado.estado);
  if (resultado.mensagem) toast(resultado.mensagem, resultado.ok ? undefined : 'erro');
  return resultado;
}

function ligarAgenteUI() {
  definirPainelAgenteUI(false);
  $('#agente-ui-toggle').onclick = () => definirPainelAgenteUI(false);
  window.addEventListener('resize', posicionarPainelAgenteUI);
  document.addEventListener('click', e => {
    const painel = $('#agente-ui-painel');
    if (!painel || painel.hidden || painel.contains(e.target) || $('#btn-tela')?.contains(e.target)) return;
    definirPainelAgenteUI(false);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !$('#agente-ui-painel')?.hidden) definirPainelAgenteUI(false);
  });
  $('#agente-ui-form-iniciar').onsubmit = async e => {
    e.preventDefault();
    if (ESTADO.demo) { toast('Agente visual bloqueado durante a demo', 'erro'); return; }
    const campo = $('#agente-ui-objetivo-input');
    const objetivo = campo.value.trim();
    if (!objetivo) { campo.focus(); return; }
    // Como no ChatGPT, a tarefa visual vive numa conversa: abre um chat novo
    // e manda o pedido pelo fluxo normal. A Emily diz o que vai fazer, a
    // ferramenta mostra cada passo e a resposta final fica registrada.
    if (ESTADO.remoto) { toast('Desligue o modo celular para usar o agente visual.', 'erro'); return; }
    if (ESTADO.turnoCid || ESTADO.ocupada) {
      toast('A Emily ainda está trabalhando. Espere terminar ou pare a tarefa atual.', 'erro');
      return;
    }
    campo.value = '';
    definirPainelAgenteUI(false);
    await novaConversa();
    const entrada = $('#entrada');
    const rascunho = entrada.value;
    entrada.value = objetivo;
    ajustarEntrada();
    ESTADO.origemEnvio = 'agente_visual';
    try {
      await enviar();
    } finally {
      ESTADO.origemEnvio = null;
      if (rascunho && !entrada.value) { entrada.value = rascunho; ajustarEntrada(); }
    }
  };
  $('#agente-ui-pausar').onclick = () => comandoAgenteUI('agente_ui_pausar');
  $('#agente-ui-retomar').onclick = () => comandoAgenteUI('agente_ui_retomar');
  $('#agente-ui-cancelar').onclick = () => comandoAgenteUI('agente_ui_cancelar');
  $('#agente-ui-form-mensagem').onsubmit = async e => {
    e.preventDefault();
    const campo = $('#agente-ui-mensagem-input');
    const mensagem = campo.value.trim();
    if (!mensagem) return;
    const resultado = await comandoAgenteUI('agente_ui_mensagem', mensagem);
    if (resultado?.ok) campo.value = '';
  };
}

/* ════════════════════════════════════════════════════════════════
   ÍCONES  (traço, monocromáticos — nada de emoji colorido)
   ════════════════════════════════════════════════════════════════ */

const ICO = {
  copiar:  '<path d="M9 9h10v10a2 2 0 01-2 2H9a2 2 0 01-2-2V9z"/><path d="M15 5H7a2 2 0 00-2 2v8"/>',
  refazer: '<path d="M20 11a8 8 0 10-2.6 5.9"/><path d="M20 4v7h-7"/>',
  lixo:    '<path d="M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13"/>',
  codigo: '<path d="M8 6l-6 6 6 6M16 6l6 6-6 6M14 3l-4 18"/>',
  terminal: '<rect x="2" y="4" width="20" height="16" rx="3"/><path d="M6 8l4 4-4 4M13 16h5"/>',
  teste: '<path d="M9 3h6M10 3v6L4 18a2 2 0 002 3h12a2 2 0 002-3l-6-9V3M8 15h8"/>',
  lapis:   '<path d="M4 20h4l11-11a2.1 2.1 0 00-3-3L5 17v3z"/>',
  alfinete: '<path d="M9 4h6l-1 6 3 3H7l3-3-1-6zM12 13v7"/>',
  arquivar: '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v11h14V8M10 12h4"/>',
  check:   '<path d="M4 12.5l5 5L20 6.5"/>',
  x:       '<path d="M6 6l12 12M18 6L6 18"/>',
  pasta:   '<path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z"/>',
  raio:    '<path d="M13 2L4 14h6l-1 8 9-12h-6l1-8z"/>',
  cubo:    '<path d="M12 2l9 5v10l-9 5-9-5V7l9-5z"/><path d="M3 7l9 5 9-5M12 12v10"/>',
  chat:    '<path d="M21 12a8 8 0 01-8 8H8l-5 3 1.5-5A8 8 0 1121 12z"/>',
  monitor: '<rect x="2.5" y="4" width="19" height="13" rx="2"/><path d="M8 20h8"/>',
  tecla:   '<rect x="2.5" y="6" width="19" height="12" rx="2"/><path d="M7 10h.01M11 10h.01M15 10h.01M8 14h8"/>',
  seta:    '<path d="M9 6l6 6-6 6"/>',
  volta:   '<path d="M15 6l-6 6 6 6"/>',
  cerebro: '<path d="M9.5 4.5A3.5 3.5 0 006 8v.35A3.4 3.4 0 004.5 14a3.5 3.5 0 003.5 3.5h1.5V4.5zM14.5 4.5A3.5 3.5 0 0118 8v.35A3.4 3.4 0 0119.5 14a3.5 3.5 0 01-3.5 3.5h-1.5V4.5z"/><path d="M9.5 9H8a2 2 0 01-2-2M14.5 9H16a2 2 0 002-2M9.5 14H8a2 2 0 00-2 2M14.5 14H16a2 2 0 012 2M12 4.5v15"/>',
  olho:    '<path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z"/><circle cx="12" cy="12" r="2.5"/>',
  sino:    '<path d="M18 9a6 6 0 00-12 0c0 7-3 7-3 8h18c0-1-3-1-3-8M10 21h4"/>',
  voz:     '<path d="M11 5L6 9H2v6h4l5 4V5z"/><path d="M15 9a4 4 0 010 6M18 6a8 8 0 010 12"/>',
  pessoa:  '<circle cx="12" cy="8" r="3.5"/><path d="M5 21a7 7 0 0114 0"/>',
  info:    '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
  disco:   '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6"/>',
  clipe:   '<path d="M21.4 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.2-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/>',
  lupa:    '<circle cx="11" cy="11" r="7"/><path d="M16.5 16.5L21 21"/>',
  musica:  '<path d="M9 18V5l10-2v13"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/>',
  paleta:  '<path d="M12 3a9 9 0 100 18c1.4 0 2.1-.8 2.1-1.8 0-.9-.6-1.4-.6-2.2 0-1 .8-1.8 2-1.8h1.7A4.9 4.9 0 0021 12.1C21 7.1 17 3 12 3z"/><circle cx="7.6" cy="10.6" r=".9"/><circle cx="10.4" cy="7.4" r=".9"/><circle cx="14.2" cy="7.2" r=".9"/><circle cx="16.9" cy="10" r=".9"/>',
  globo:   '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.6 2.7 2.6 15.3 0 18M12 3c-2.6 2.7-2.6 15.3 0 18"/>',
  wifi:    '<path d="M2 8.5a15 15 0 0120 0M5 12a10 10 0 0114 0M8.5 15.5a5 5 0 017 0"/><circle cx="12" cy="19" r="1"/>',
  nuvem:   '<path d="M7 18h10a4 4 0 00.7-7.9A6.5 6.5 0 005.7 8.7 4.8 4.8 0 007 18z"/>',
  tv:      '<rect x="3" y="5" width="18" height="13" rx="2"/><path d="M8 21h8M12 18v3"/>',
  jogo:    '<path d="M7 9h10a4 4 0 013.8 2.7l1.1 4.1a2 2 0 01-3 2.2L16 16H8l-2.9 2a2 2 0 01-3-2.2l1.1-4.1A4 4 0 017 9z"/><path d="M7 12v4M5 14h4M16 13h.01M19 15h.01"/>',
  // Ícones das configurações: cada página e ajuste com silhueta própria.
  engrenagem: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z"/>',
  faisca:  '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z"/>',
  ondas:   '<path d="M3 12h1.5M7 8v8M11 4v16M15 7v10M19 10v4M21 12h.01"/>',
  cursor:  '<path d="M4 4l7 17 2.5-7.5L21 11 4 4z"/><path d="M13.5 13.5L19 19"/>',
  robo:    '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 4v4M9 13h.01M15 13h.01M9.5 17h5M2 13v2M22 13v2"/><circle cx="12" cy="3.5" r="1"/>',
  celular: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
  chip:    '<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
  baixar:  '<path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 17v2a2 2 0 002 2h12a2 2 0 002-2v-2"/>',
  filtro:  '<path d="M3 12c2-4 4-4 6 0s4 4 6 0 4-4 6 0"/><path d="M3 7h3M18 17h3"/>',
  nivel:   '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1.5 14h5M9.5 8h5M17.5 16h5"/>',
  corte:   '<path d="M3 12h2M8 9v6M11 6v12M14 12h7"/><path d="M17 9l3 3-3 3"/>',
  mudo:    '<path d="M11 5L6 9H2v6h4l5 4V5z"/><path d="M22 9l-6 6M16 9l6 6"/>',
  lampada: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 00-3.6 10.8c.6.5 1 1.2 1.1 2V16h5v-.2c.1-.8.5-1.5 1.1-2A6 6 0 0012 3z"/>',
  escudo:  '<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6l8-3z"/><path d="M9 12l2 2 4-4"/>',
  tomada:  '<rect x="4" y="3" width="16" height="18" rx="4"/><path d="M9.5 9v2.5M14.5 9v2.5M9.5 15.5a3.5 3.5 0 005 0"/>',
};

// Cada intensidade tem uma silhueta própria, inclusive na pílula fechada.
const ICONES_RACIOCINIO = {
  desligado: '<circle cx="12" cy="12" r="8"/><path d="M6.5 17.5l11-11"/>',
  baixo: '<path d="M12 3v3M5.6 5.6l2.1 2.1M3 12h3M5.6 18.4l2.1-2.1"/><path d="M12 9a3 3 0 100 6 3 3 0 000-6z"/>',
  medio: '<path d="M5 17v-4M10 17V9M15 17V6M20 17v-3"/><path d="M3 20h18"/>',
  alto: '<path d="M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5L12 2z"/>',
  extra_alto: '<circle cx="12" cy="12" r="3"/><ellipse cx="12" cy="12" rx="10" ry="5" transform="rotate(-35 12 12)"/><path d="M18 4h.01"/>',
  maximo: '<path d="M4 18h16l1-10-5 4-4-7-4 7-5-4 1 10zM4 21h16"/><path d="M12 2v1"/>',
};
const DETALHES_RACIOCINIO = {
  desligado: 'Resposta direta, sem análise extra',
  baixo: 'Rápido para pedidos simples',
  medio: 'Equilíbrio entre velocidade e análise',
  alto: 'Mais cuidado em tarefas difíceis',
  extra_alto: 'Análise aprofundada',
  maximo: 'Profundidade máxima disponível',
};

// Logo do GitHub (preenchido, não traço) — usado no botão do composer e no
// painel de progresso. Declarado aqui, antes do _NOME_BONITO, pra não cair
// na zona morta do const (o que derrubava o app inteiro antes do window.Emily).
const ICO_GITHUB = '<path fill="currentColor" stroke="none" d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/>';

const svg = (d, cls = '') => `<svg class="${cls}" viewBox="0 0 24 24">${d}</svg>`;

// Ícones publicados nos sites das marcas, salvos localmente para funcionar offline.
const IMAGENS_MARCA_MODELO = {
  anthropic: 'editor-assets/claude-estrela.webp',
  openai: 'editor-assets/openai-favicon.webp',
  omniroute: 'assets/omniroute.svg',
  moonshot: 'editor-assets/moonshot-ai.webp',
};
const marcaDoModelo = id => /kimi-k3(?:[.-]1)?/i.test(id || '') ? 'moonshot'
  : /^(?:[^/]+\/)?claude-/i.test(id || '') ? 'anthropic'
  : /^(?:[^/]+\/)?gpt-/i.test(id || '') ? 'openai' : '';
const MARCAS_MODELO = {
  anthropic: `<img class="pi-ico pi-marca pi-marca-anthropic" src="${IMAGENS_MARCA_MODELO.anthropic}" alt="" aria-hidden="true">`,
  openai: `<img class="pi-ico pi-marca pi-marca-openai" src="editor-assets/openai-preto.svg?v=20261008-icone" alt="" aria-hidden="true">`,
  omniroute: `<img class="pi-ico pi-marca" src="assets/omniroute.svg" alt="" aria-hidden="true">`,
  moonshot: `<img class="pi-ico pi-marca pi-marca-moonshot" src="${IMAGENS_MARCA_MODELO.moonshot}" alt="" aria-hidden="true">`,
};

/* ════════════════════════════════════════════════════════════════
   TEXTO: escape e markdown
   A interface antiga renderizava markdown com três regex e não tinha
   bloco de código nenhum. Aqui é um parser pequeno mas de verdade:
   fence, inline code, negrito, itálico, link, títulos, listas, citações,
   divisores, tabelas e parágrafos. Sem dependência externa no build.
   ════════════════════════════════════════════════════════════════ */

const esc = t => String(t ?? '')
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

/* As instruções entre colchetes pertencem ao Fish Audio, não à conversa.
   O texto cru continua intacto no backend/TTS; só a camada visual as oculta. */
const TAGS_VOZ_FISH = new Set(["angry", "breathy", "chuckling", "clear throat", "clears throat", "confident", "conversational", "crying", "curious", "embarrassed", "empathetic", "emphasis", "excited", "exhale", "friendly", "gasp", "giggle", "grateful", "groan", "in a hurry tone", "inhale", "laughing", "laughs", "long pause", "loud voice", "low voice", "nervous", "panting", "pause", "relieved", "sad", "scared", "screaming", "short pause", "shouting", "sigh", "sighing", "sobbing", "soft", "soft voice", "speaking slowly", "surprised", "tender", "tired", "whisper", "whispering"]);
const PADRAO_TAG_VOZ_LIVRE = /^(?:speaking|sighing|sighs|sigh|sobbing|chuckling|gasping|hesitating|breathing|pausing|pause|whispering|whisper|shouting|screaming|laughing|laughs|laugh|crying|smiling|nodding|tilting|exclaiming|mumbling|sniffling|stuttering|trailing|curious|cheerful|excited|sad|angry|nervous|scared|confident|surprised|calm|sarcastic|teasing|warm|cold|soft|firm|gentle|serious|playful|mocking|smooth|friendly|empathetic|relieved|grateful|embarrassed|conversational|breathy|tender|tired|dead tired|professional|low voice|loud voice|voice breaking|voice rough|pitch up|pitch down|short pause|long pause|emphasis|inhale|exhale|gasp|panting|giggle|groan|clear throat|clears throat|falando|rindo|hesitando|sussurrando|gritando|chorando|suspirando|pausa|calma|com (?:um |uma )?tom|(?:with|in) (?:a |an )?.*tone\b|(?:emotion|tone|style|mood|voice)\s*[:=])\b/i;

function textoVisivelSemTagsDeVoz(texto) {
  return String(texto ?? '')
    .replace(/\[([^\]\r\n]{1,80})\]/g, (tagCompleta, conteudo) => {
      const tag = String(conteudo || '').trim().toLowerCase();
      const livre = PADRAO_TAG_VOZ_LIVRE.test(tag);
      return TAGS_VOZ_FISH.has(tag) || livre ? '' : tagCompleta;
    })
    // O texto do modelo também passa por aqui: recuos de código e quebras de
    // tabela precisam chegar intactos ao renderizador Markdown.
    .trim();
}

/* Estado do saneamento incremental. O backend já filtra o caminho normal, mas
   esta segunda barreira protege eventos vindos de integrações/reconexões que
   chamem `delta` diretamente. Nunca renderiza "[exci" enquanto espera "ted]". */
let _tagVozPendente = '';
function deltaVisivelSemTagsDeVoz(pedaco, finalizar = false) {
  const entrada = _tagVozPendente + String(pedaco ?? '');
  _tagVozPendente = '';
  let saida = '', pos = 0;
  while (pos < entrada.length) {
    const abre = entrada.indexOf('[', pos);
    if (abre < 0) { saida += entrada.slice(pos); break; }
    saida += entrada.slice(pos, abre);
    const fecha = entrada.indexOf(']', abre + 1);
    if (fecha < 0) {
      const candidato = entrada.slice(abre);
      if (finalizar || candidato.includes('\n') || candidato.length > 82) saida += candidato;
      else _tagVozPendente = candidato;
      break;
    }
    const conteudo = entrada.slice(abre + 1, fecha);
    const tag = conteudo.trim().toLowerCase();
    const livre = PADRAO_TAG_VOZ_LIVRE.test(tag);
    if (conteudo.length <= 80 && (TAGS_VOZ_FISH.has(tag) || livre)) {
      pos = fecha + 1;
      continue;
    }
    saida += entrada.slice(abre, fecha + 1);
    pos = fecha + 1;
  }
  return saida;
}

/* ── Realce de código ──────────────────────────────────────────────
   Sem biblioteca externa (é app local, offline). Um tokenizador só, que
   colore o que dá o visual de "código de verdade" na esmagadora maioria
   das linguagens que ela manda: comentário, string, número, palavra-chave,
   constante e nome de função. Não é um parser por linguagem — é um passe
   genérico que acerta Python, JS, e a maioria das de sintaxe C-like. */

const _COD_KW = new Set((
  // controle e declaração — a união das linguagens comuns
  'def class return if elif else for while try except finally raise with as ' +
  'import from in is not and or lambda yield global nonlocal pass break continue assert del ' +
  'async await function var let const new typeof instanceof of do switch case default throw ' +
  'public private protected static void int float double char boolean string export interface ' +
  'extends implements package super this end then elsif module fn use struct impl match'
).split(' '));

const _COD_CONST = new Set(
  'True False None self __name__ true false null undefined nil NaN Infinity'.split(' '));

function destacar(codigo) {
  // Ordem importa: comentário e string primeiro, pra não colorir palavra
  // dentro deles. O último grupo ([\s\S]) garante que nada escapa sem escape.
  const re = /(#[^\n]*|\/\/[^\n]*|\/\*[\s\S]*?\*\/|"""[\s\S]*?"""|'''[\s\S]*?''')|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|(\b\d[\d_.eExXbBoOaAfF]*\b)|([A-Za-z_$][\w$]*)(\s*\()?|([\s\S])/g;
  let out = '';
  codigo.replace(re, (m, com, str, num, id, chamada, resto) => {
    if (com != null) out += `<span class="tk-com">${esc(com)}</span>`;
    else if (str != null) out += `<span class="tk-str">${esc(str)}</span>`;
    else if (num != null) out += `<span class="tk-num">${esc(num)}</span>`;
    else if (id != null) {
      const cls = _COD_KW.has(id) ? 'tk-kw'
        : _COD_CONST.has(id) ? 'tk-const'
          : chamada ? 'tk-fn' : null;
      const marcado = cls ? `<span class="${cls}">${esc(id)}</span>` : esc(id);
      out += marcado + (chamada || '');
    } else out += esc(resto);
    return '';
  });
  return out;
}

// Nome bonito da linguagem pra mostrar no topo do bloco.
const _COD_NOME = {
  py: 'Python', python: 'Python', js: 'JavaScript', javascript: 'JavaScript',
  ts: 'TypeScript', typescript: 'TypeScript', jsx: 'JSX', tsx: 'TSX',
  html: 'HTML', css: 'CSS', json: 'JSON', bash: 'Bash', sh: 'Shell',
  shell: 'Shell', sql: 'SQL', java: 'Java', c: 'C', cpp: 'C++', 'c++': 'C++',
  cs: 'C#', csharp: 'C#', go: 'Go', rust: 'Rust', rs: 'Rust', php: 'PHP',
  rb: 'Ruby', ruby: 'Ruby', yaml: 'YAML', yml: 'YAML', md: 'Markdown',
  toml: 'TOML', xml: 'XML', kt: 'Kotlin', kotlin: 'Kotlin', lua: 'Lua',
};

function inline(t) {
  return esc(t)
    .replace(/`([^`\n]+)`/g, (_, c) => `<code>${c}</code>`)
    .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(?<![*\w])\*([^*\n]+)\*(?![*\w])/g, '<em>$1</em>')
    .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank">$1</a>')
    .replace(/(^|[\s(])(https?:\/\/[^\s)<]+)/g, '$1<a href="$2" target="_blank">$2</a>');
}

function markdown(bruto) {
  const texto = String(bruto ?? '');
  const saida = [];
  // Fence primeiro: o conteúdo dele não passa por mais nenhuma regra.
  const partes = texto.split(/```/);
  partes.forEach((parte, i) => {
    if (i % 2 === 1) {
      const nl = parte.indexOf('\n');
      const rotulo = (nl >= 0 ? parte.slice(0, nl) : '').trim().toLowerCase();
      // Se não veio nome de linguagem, o "primeiro token" NÃO é linguagem —
      // é código. Só corta a primeira linha como rótulo se ela for uma
      // palavra só (nome de linguagem), senão é tudo código.
      const ehRotulo = /^[a-z0-9+#]{1,15}$/.test(rotulo);
      const cod = (ehRotulo && nl >= 0 ? parte.slice(nl + 1) : parte).replace(/^\n/, '').replace(/\n$/, '');
      const lang = ehRotulo ? rotulo : '';
      const nome = _COD_NOME[lang] || (lang ? lang : 'código');
      saida.push(
        `<div class="bloco-cod"><div class="bloco-cod-topo"><span>${esc(nome)}</span>` +
        `<button class="btn-copiar-cod" data-cod="${encodeURIComponent(cod)}">` +
        svg(ICO.copiar) + `copiar</button></div>` +
        `<pre><code>${destacar(cod)}</code></pre></div>`
      );
    } else {
      saida.push(blocos(parte));
    }
  });
  return saida.join('');
}

function _celulasTabela(linha) {
  let miolo = String(linha || '').trim();
  if (miolo.startsWith('|')) miolo = miolo.slice(1);
  if (miolo.endsWith('|')) miolo = miolo.slice(0, -1);

  const celulas = [];
  let atual = '', escapado = false, emCodigo = false;
  for (const caractere of miolo) {
    if (escapado) {
      atual += caractere;
      escapado = false;
    } else if (caractere === '\\') {
      escapado = true;
    } else if (caractere === '`') {
      emCodigo = !emCodigo;
      atual += caractere;
    } else if (caractere === '|' && !emCodigo) {
      celulas.push(atual.trim());
      atual = '';
    } else atual += caractere;
  }
  celulas.push(atual.trim());
  return celulas;
}

function _separadorTabela(linha) {
  const celulas = _celulasTabela(linha);
  return celulas.length > 0 && celulas.every(c => /^:?-{3,}:?$/.test(c));
}

function _alinhamentosTabela(linha) {
  return _celulasTabela(linha).map(c => {
    if (c.startsWith(':') && c.endsWith(':')) return 'al-centro';
    if (c.endsWith(':')) return 'al-dir';
    return 'al-esq';
  });
}

function _linhaTabela(celulas, tag, alinhamentos, total) {
  const prontas = celulas.slice(0, total);
  while (prontas.length < total) prontas.push('');
  return `<tr>${prontas.map((c, i) =>
    `<${tag} class="${alinhamentos[i] || 'al-esq'}">${inline(c)}</${tag}>`
  ).join('')}</tr>`;
}

function blocos(trecho) {
  // Alguns modelos colam um header no fim da frase mesmo quando foram
  // instruídos a deixá-lo numa linha própria. O marcador com 2+ # é específico
  // o bastante para recuperar a estrutura sem confundir conversa normal.
  const normalizado = String(trecho).replace(/([^\n])\s+(#{2,6}\s+)/g, '$1\n\n$2');
  const linhas = normalizado.split('\n');
  const out = [];
  let lista = null, para = [], citacao = [];

  const fechaPara = () => {
    if (para.length) { out.push(`<p>${inline(para.join(' '))}</p>`); para = []; }
  };
  const fechaLista = () => {
    if (lista) { out.push(`<${lista.tag}>${lista.itens.join('')}</${lista.tag}>`); lista = null; }
  };
  const fechaCitacao = () => {
    if (citacao.length) {
      out.push(`<blockquote>${inline(citacao.join(' '))}</blockquote>`);
      citacao = [];
    }
  };

  for (let i = 0; i < linhas.length; i++) {
    const linha = linhas[i];
    const l = linha.trim();
    if (!l) { fechaPara(); fechaLista(); fechaCitacao(); continue; }

    const cabecalho = l.match(/^(#{1,6})\s+(.+?)\s*#*$/);
    if (cabecalho) {
      fechaPara(); fechaLista(); fechaCitacao();
      const nivel = Math.min(6, cabecalho[1].length);
      out.push(`<h${nivel}>${inline(cabecalho[2])}</h${nivel}>`);
      continue;
    }

    if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(l)) {
      fechaPara(); fechaLista(); fechaCitacao();
      out.push('<hr>');
      continue;
    }

    const linhaSeguinte = linhas[i + 1]?.trim() || '';
    if (l.includes('|') && _separadorTabela(linhaSeguinte)) {
      fechaPara(); fechaLista(); fechaCitacao();
      const cabecalhos = _celulasTabela(l);
      const alinhamentos = _alinhamentosTabela(linhaSeguinte);
      const total = cabecalhos.length;
      const corpo = [];
      i += 2;
      while (i < linhas.length) {
        const candidata = linhas[i].trim();
        if (!candidata || !candidata.includes('|')) break;
        corpo.push(_linhaTabela(_celulasTabela(candidata), 'td', alinhamentos, total));
        i++;
      }
      i--;
      out.push(
        '<div class="md-tabela-wrap" role="region" aria-label="Tabela da resposta" tabindex="0">' +
        '<table class="md-tabela"><thead>' +
        _linhaTabela(cabecalhos, 'th', alinhamentos, total) +
        `</thead>${corpo.length ? `<tbody>${corpo.join('')}</tbody>` : ''}</table></div>`
      );
      continue;
    }

    const mCitacao = l.match(/^>\s?(.*)$/);
    if (mCitacao) {
      fechaPara(); fechaLista();
      citacao.push(mCitacao[1]);
      continue;
    }
    fechaCitacao();

    const mUl = l.match(/^[-*+•]\s+(.*)$/);
    const mOl = l.match(/^\d+[.)]\s+(.*)$/);
    if (mUl || mOl) {
      fechaPara();
      const tag = mUl ? 'ul' : 'ol';
      if (!lista || lista.tag !== tag) { fechaLista(); lista = { tag, itens: [] }; }
      lista.itens.push(`<li>${inline((mUl || mOl)[1])}</li>`);
      continue;
    }
    fechaLista();
    para.push(l);
  }
  fechaPara(); fechaLista(); fechaCitacao();
  return out.join('');
}

/* ════════════════════════════════════════════════════════════════
   TOASTS
   ════════════════════════════════════════════════════════════════ */

function toast(msg, tipo = 'ok') {
  const el = document.createElement('div');
  el.className = 'toast' + (tipo === 'erro' ? ' erro' : '');
  el.innerHTML = svg(tipo === 'erro' ? ICO.info : ICO.check) + `<span>${esc(msg)}</span>`;
  $('#toasts').appendChild(el);
  setTimeout(() => {
    el.classList.add('saindo');
    el.addEventListener('animationend', () => el.remove(), { once: true });
  }, 2200);
}

/* ════════════════════════════════════════════════════════════════
   MODAL
   ════════════════════════════════════════════════════════════════ */

function modal({ titulo, texto = '', campo = null, ok = 'Confirmar', perigo = false }) {
  return new Promise(resolve => {
    const fundo = $('#modal-fundo');
    fundo.innerHTML = `
      <div class="modal" role="dialog" aria-modal="true">
        <h3>${esc(titulo)}</h3>
        ${texto ? `<p>${esc(texto)}</p>` : ''}
        ${campo !== null ? `<input class="modal-in" id="m-campo" value="${esc(campo)}">` : ''}
        <div class="modal-acoes">
          <button class="btn-linha" id="m-nao">Cancelar</button>
          <button class="btn-linha ${perigo ? '' : 'primario'}" id="m-sim"
                  ${perigo ? 'style="background:var(--erro);color:#fff;border-color:transparent"' : ''}>${esc(ok)}</button>
        </div>
      </div>`;
    fundo.hidden = false;

    const campoEl = $('#m-campo');
    if (campoEl) { campoEl.focus(); campoEl.select(); }

    const fecha = val => {
      document.removeEventListener('keydown', tecla);
      resolve(val);
      fundo.classList.add('saindo');
      // A limpeza NÃO pode depender só do animationend. Na WebView2, trocar a
      // animação pela classe às vezes não dispara o evento, e aí o
      // #modal-fundo — um overlay `position:fixed; inset:0` — nunca recebia
      // hidden e ficava por cima de TUDO comendo os cliques. Era esse o
      // congelamento depois de apagar uma conversa. O timeout é a garantia:
      // um dos dois roda, o flag impede rodar duas vezes.
      let limpou = false;
      const limpar = () => {
        if (limpou) return;
        limpou = true;
        fundo.classList.remove('saindo');
        fundo.hidden = true;
        fundo.innerHTML = '';
      };
      fundo.addEventListener('animationend', limpar, { once: true });
      setTimeout(limpar, 220);
    };
    const confirma = () => fecha(campoEl ? campoEl.value.trim() : true);
    const tecla = e => {
      if (e.key === 'Escape') { e.preventDefault(); fecha(null); }
      if (e.key === 'Enter' && campoEl) { e.preventDefault(); confirma(); }
    };

    $('#m-sim').onclick = confirma;
    $('#m-nao').onclick = () => fecha(null);
    fundo.onclick = e => { if (e.target === fundo) fecha(null); };
    document.addEventListener('keydown', tecla);
  });
}

/* ════════════════════════════════════════════════════════════════
   MODO DEMO — a UI só sinaliza e solicita; o isolamento é do backend.
   ════════════════════════════════════════════════════════════════ */

function aplicarBloqueiosDemo() {
  const bloqueados = ['#btn-add', '#btn-remoto', '#btn-mic', '#btn-voz-texto', '#btn-tela', '#btn-github',
    '#cloud-storage', '#cloud-upload', '#sel-modelo', '#sel-racio'];
  bloqueados.forEach(seletor => {
    const el = $(seletor);
    if (!el) return;
    if (!el.dataset.demoTitulo) el.dataset.demoTitulo = el.title || '';
    el.disabled = !!ESTADO.demo;
    el.title = ESTADO.demo
      ? 'Ação real bloqueada durante o Modo Demo'
      : el.dataset.demoTitulo;
  });
}

function aplicarModoDemo(estado = {}) {
  ESTADO.demo = !!estado.ativo;
  if (ESTADO.demo) ESTADO.remoto = false;
  else {
    try { ESTADO.remoto = localStorage.getItem('emily_remoto') === '1'; }
    catch (_) { ESTADO.remoto = false; }
  }
  document.body.classList.toggle('modo-demo', ESTADO.demo);
  const botao = $('#btn-demo');
  if (botao) {
    botao.classList.toggle('ativo', ESTADO.demo);
    botao.setAttribute('aria-pressed', String(ESTADO.demo));
    botao.title = ESTADO.demo ? 'Encerrar a sessão pública isolada' : 'Iniciar uma sessão pública isolada';
  }
  const texto = $('#btn-demo-txt');
  if (texto) texto.textContent = ESTADO.demo ? 'Sair da demo' : 'Demo';
  const faixa = $('#demo-faixa');
  if (faixa) faixa.setAttribute('aria-hidden', String(!ESTADO.demo));
  const remoto = $('#btn-remoto');
  if (remoto) remoto.classList.toggle('ativo', ESTADO.remoto && !ESTADO.demo);
  const entrada = $('#entrada');
  if (entrada) entrada.placeholder = ESTADO.demo
    ? 'Converse com a Emily usando somente dados fictícios...'
    : (ESTADO.remoto ? 'Falando com a Emily do celular...' : 'Fala com a Emily...');
  aplicarBloqueiosDemo();
  if (ESTADO.agenteUI) aplicarEstadoAgenteUI(ESTADO.agenteUI);
}

function suspenderPlayerSemPersistir() {
  if (typeof Player === 'undefined') return;
  Player._pararTimer();
  Player._ignorarEventos = true;
  try { Player.player && Player.player.stopVideo(); } catch {}
  const barra = $('#player-barra'); if (barra) barra.hidden = true;
  const modalPlayer = $('#modal-player'); if (modalPlayer) modalPlayer.hidden = true;
  document.body.classList.remove('com-player');
  document.getElementById('player-resgate')?.remove();
  Player.playlist = [];
  Player.indice = -1;
  Player._faixaAtual = null;
  Player._videoEsperado = null;
  Player.tocando = false;
}

async function recarregarAposModoDemo() {
  fecharPop();
  ESTADO.atual = null;
  ESTADO.anexos = [];
  ESTADO.textoStream = '';
  ESTADO.falasProcesso = [];
  if (typeof CLOUD !== 'undefined') {
    CLOUD.parent = ''; CLOUD.filtro = 'arquivos'; CLOUD.busca = '';
    CLOUD.itens = []; CLOUD.breadcrumb = []; CLOUD.status = {};
    CLOUD.selecionado = ''; CLOUD.selecionados.clear(); CLOUD.assinaturaItens = '';
  }
  if (typeof _codePendentes !== 'undefined') {
    _codePendentes.clear();
    _codeTurnos.clear();
  }
  if (typeof _codeConversas !== 'undefined') _codeConversas = [];
  if (typeof _codeConversaAtiva !== 'undefined') _codeConversaAtiva = '';

  const perfil = await tenta('perfil') || {};
  const nome = perfil.nome || (ESTADO.demo ? 'Visitante' : 'Vitor');
  const perfilNome = $('#perfil-nome'); if (perfilNome) perfilNome.textContent = nome;
  const perfilAv = $('#perfil-av');
  if (perfilAv) {
    if (perfil.avatar_usuario) perfilAv.innerHTML = `<img src="${perfil.avatar_usuario}" alt="">`;
    else perfilAv.textContent = nome[0]?.toUpperCase() || 'V';
  }

  await Promise.all([
    recarregarConversas(), recarregarCodeConversas(), carregarSeletores(), carregarGeral(),
  ]);
  if (typeof Player !== 'undefined') {
    Player._ignorarEventos = false;
    await Player.carregarPlaylist();
    await Player.restaurar();
  }
  const destino = ESTADO.tela === 'chat' ? 'inicio' : ESTADO.tela;
  irPara(destino || 'inicio', { forcar: true });
  aplicarBloqueiosDemo();
}

async function alternarModoDemo() {
  if (ESTADO.demoAlternando) return;
  const saindo = ESTADO.demo;
  const confirmou = await modal({
    titulo: saindo ? 'Encerrar o Modo Demo?' : 'Iniciar o Modo Demo?',
    texto: saindo
      ? 'Chats, arquivos e alterações fictícias serão descartados. Seu contexto pessoal será restaurado.'
      : 'A Emily trocará para dados fictícios e um workspace temporário. Memória, arquivos e ações pessoais ficarão isolados.',
    ok: saindo ? 'Encerrar demo' : 'Iniciar demo',
    perigo: saindo,
  });
  if (!confirmou) return;
  ESTADO.demoAlternando = true;
  const botao = $('#btn-demo'); if (botao) botao.disabled = true;
  suspenderPlayerSemPersistir();
  const resultado = await tenta(saindo ? 'encerrar_demo' : 'iniciar_demo');
  ESTADO.demoAlternando = false;
  if (botao) botao.disabled = false;
  if (!resultado?.ok) {
    toast(resultado?.erro || 'Não consegui alternar o Modo Demo.', 'erro');
    if (typeof Player !== 'undefined') { Player._ignorarEventos = false; await Player.restaurar(); }
    return;
  }
  aplicarModoDemo(resultado);
  await recarregarAposModoDemo();
  toast(ESTADO.demo ? 'Modo Demo ativo: somente dados fictícios' : 'Modo Demo encerrado');
}

/* ════════════════════════════════════════════════════════════════
   NAVEGAÇÃO ENTRE TELAS
   O composer é UM só e é movido de tela em tela, pra o que estava
   digitado não se perder na transição.
   ════════════════════════════════════════════════════════════════ */

/* Monta a tela na hora, SÍNCRONO.

   A primeira versão esperava o `animationend` da tela velha pra montar a
   nova, com um setTimeout de segurança. Isso criava uma corrida: quem
   chamava irPara() e logo depois procurava um elemento da tela nova às
   vezes achava a tela velha ainda no lugar — foi assim que abrir uma
   conversa deixava o chat vazio. Agora a nova entra imediatamente e a
   animação de entrada dela é que faz a transição. */
let _navegacaoGeracao = 0;
let _restaurandoChat = null;
let _replayChat = null;
const _perguntasUsuario = new Map();
let _perguntaExpandida = '';
function irPara(tela, { forcar = false } = {}) {
  if (ESTADO.tela === tela && !forcar) return;
  ++_navegacaoGeracao;
  _restaurandoChat = null;
  _replayChat = null;
  if (tela !== 'inicio' && typeof _desligarHeroSub === 'function') _desligarHeroSub();
  const palco = $('#palco');

  /* O composer VIVE dentro da tela, então limpar o palco o destruiria
     junto — com ele o texto digitado e os anexos em espera. Antes de
     limpar, ele é posto em segurança fora do palco. */
  const composer = $('#composer');
  if (composer) { composer.hidden = false; document.body.appendChild(composer); }

  palco.innerHTML = '';
  if (tela !== 'code') ++_codeMontagem; // cancela awaits/typing do Code anterior
  _naTelaCode = false;   // Emily Code: desliga flag quando troca de tela
  // Tema global: quando a tela do Emily Code está ativa, a sidebar, a barra
  // e o fundo escurecem pra acompanhar o estilo terminal.
  document.body.classList.toggle('modo-code', tela === 'code');
  document.body.classList.toggle('modo-cloud', tela === 'cloud');
  document.body.classList.toggle('modo-config', tela === 'config');
  const novoRotulo = $('#btn-novo span');
  const busca = $('#busca');
  if (novoRotulo) novoRotulo.textContent = tela === 'code' ? 'Nova sessão' : 'Nova conversa';
  if (busca) busca.placeholder = tela === 'code' ? 'Buscar sessão de código' : 'Buscar conversa';
  if (tela === 'config') {
    palco.appendChild(telaConfig());
  } else if (tela === 'perfil') {
    palco.appendChild(telaPerfil());
  } else if (tela === 'code') {
    const tpl = $('#tpl-code');
    palco.appendChild(tpl.content.cloneNode(true));
    // Foco SÍNCRONO no campo do terminal. O template é clonado via JS, então
    // o `autofocus` do HTML não dispara (o parser não roda nele); e o
    // montarCode() é async, então o foco dentro dele só acontece depois do
    // primeiro await — nesse meio tempo o usuário digita e nada entra. Focar
    // aqui garante que a primeira tecla caia no campo.
    const campo = $('#code-campo');
    if (campo) campo.focus();
    montarCode();
  } else if (tela === 'cloud') {
    palco.appendChild(telaCloud());
    montarCloud();
  } else {
    const tpl = $(tela === 'chat' ? '#tpl-chat' : '#tpl-inicio');
    palco.appendChild(tpl.content.cloneNode(true));
    const vaga = $(tela === 'chat' ? '#composer-vaga-chat' : '#composer-vaga-inicio');
    if (vaga && composer) vaga.appendChild(composer);
    if (tela === 'chat') ligarFluxo(); else montarInicio();
    ajustarEntrada();
  }
  ESTADO.tela = tela;
  _atualizarBotaoEnviar();
  atualizarPerguntasUsuario();
  if (tela === 'config') montarNavegacaoConfig();
  aplicarBloqueiosDemo();
  $('#btn-config').classList.toggle('ativa', tela === 'config');
  $('#btn-cloud')?.classList.toggle('ativo', tela === 'cloud');
  if (!['chat', 'inicio'].includes(tela)) fecharPainelNavegador(false);
  // A sidebar é compartilhada. Sem redesenhar aqui, os cartões Code ficavam
  // visíveis no tema normal até a próxima chamada de rede.
  desenharConversas();
}

/* ── Detalhes vivos da tela inicial ────────────────────────────
   Cumprimento muda com a hora, relógio atualiza sozinho e o
   subtítulo roda entre variações. Nada de servidor: são só
   detalhes de presença pra tela não parecer um cartaz parado. */

function _periodoDoDia(h) {
  if (h >= 5 && h < 12)  return 'Bom dia';
  if (h >= 12 && h < 18) return 'Boa tarde';
  return 'Boa noite';
}

// Relógio do hero. A cada tique, PROCURA o elemento de novo: se a
// tela mudou e ele não existe mais, o timer se cancela sozinho.
function _ligarHeroHora() {
  const el = document.getElementById('hero-hora');
  if (!el) return;
  const tique = () => {
    const alvo = document.getElementById('hero-hora');
    if (!alvo) { clearInterval(_heroHoraTimer); _heroHoraTimer = null; return; }
    const agora = new Date();
    const dias = ['domingo', 'segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado'];
    alvo.textContent = `${dias[agora.getDay()]} · ` +
      `${String(agora.getHours()).padStart(2, '0')}:${String(agora.getMinutes()).padStart(2, '0')}`;
  };
  tique();
  if (_heroHoraTimer) clearInterval(_heroHoraTimer);
  _heroHoraTimer = setInterval(tique, 30_000);
}
let _heroHoraTimer = null;

// Subtítulo rotativo: troca a frase com crossfade, e para no hover
// (ninguém lê um texto que foge de baixo do mouse).
const HERO_SUBS = [
  'No que a gente mexe agora?',
  'Tô por aqui — é só falar.',
  'Me diz o que precisa hoje.',
  'Pronta quando você estiver.',
];
let _heroSubTimer = null;
let _heroSubTrocaTimer = null;
function _desligarHeroSub() {
  if (_heroSubTimer) clearInterval(_heroSubTimer);
  if (_heroSubTrocaTimer) clearTimeout(_heroSubTrocaTimer);
  _heroSubTimer = null;
  _heroSubTrocaTimer = null;
}
function _ligarHeroSub() {
  const el = document.getElementById('hero-sub');
  if (!el) return;
  _desligarHeroSub();
  let i = 0, pausado = false;
  el.addEventListener('mouseenter', () => { pausado = true; });
  el.addEventListener('mouseleave', () => { pausado = false; });
  const tique = () => {
    const alvo = document.getElementById('hero-sub');
    if (!alvo || alvo !== el) { _desligarHeroSub(); return; }
    if (pausado) return;
    i = (i + 1) % HERO_SUBS.length;
    alvo.classList.add('troca');
    if (_heroSubTrocaTimer) clearTimeout(_heroSubTrocaTimer);
    _heroSubTrocaTimer = setTimeout(() => {
      _heroSubTrocaTimer = null;
      if (!alvo.isConnected || document.getElementById('hero-sub') !== alvo) return;
      alvo.textContent = HERO_SUBS[i];
      alvo.classList.remove('troca');
    }, 260);
  };
  _heroSubTimer = setInterval(tique, 6000);
}

async function montarInicio() {
  const perfil = await tenta('perfil') || {};
  const nome = perfil.nome || 'Vitor';
  // A navegação pode ter trocado de tela enquanto a ponte carregava o perfil.
  if (!$('#hero-nome') || ESTADO.tela !== 'inicio') return;
  $('#hero-nome').textContent = nome;
  // A saudação acompanha a hora em que ele abriu a Emily.
  const oi = $('.hero-oi');
  if (oi) {
    const primeiro = oi.firstChild; // nó de texto "Bom dia, " antes do <span>
    if (primeiro && primeiro.nodeType === Node.TEXT_NODE) {
      primeiro.textContent = `${_periodoDoDia(new Date().getHours())}, `;
    }
  }
  // O hero mostra o RETRATO da Emily, não a foto do usuário.
  if (perfil.avatar) $('#hero-img').src = perfil.avatar;

  _ligarHeroHora();
  _ligarHeroSub();

  const btnLogs = $('#btn-logs');
  if (btnLogs) {
    btnLogs.onclick = abrirLogs;
    // Uma leitura leve deixa o cartão dizer se o túnel subiu antes de abrir.
    tenta('logs_ler').then(d => atualizarResumoLogs(d));
  }

  const sugs = await tenta('sugestoes') || [];
  const alvo = $('#sugestoes');
  if (!alvo) return;
  alvo.innerHTML = '';
  sugs.forEach((s, i) => {
    const b = document.createElement('button');
    b.className = 'sugestao';
    b.style.animationDelay = `${60 + i * 30}ms`;
    b.innerHTML = svg(ICO[s.icone] || ICO.raio) +
      `<span>${esc(s.texto)}</span>` + svg(ICO.seta, 'sugestao-seta');
    b.onclick = () => { $('#entrada').value = s.texto; ajustarEntrada(); enviar(); };
    alvo.appendChild(b);
  });
}

/* ════════════════════════════════════════════════════════════════
   LOGS AO VIVO
   A mesma saída vista no Konsole/VS Code é lida do arquivo unificado.
   Atualiza enquanto o painel está aberto e preserva a rolagem de quem
   subiu pra investigar uma linha antiga.
   ════════════════════════════════════════════════════════════════ */

let _logsTimer = null;
let _logsTecla = null;

function _tamLog(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function _rotuloNgrok(ngrok = {}) {
  const estado = ngrok.estado || 'parado';
  if (estado === 'online') return { classe: 'online', texto: 'ngrok online' };
  if (estado === 'erro') return { classe: 'erro', texto: 'ngrok com erro' };
  if (estado === 'iniciando' || estado === 'aguardando') {
    return { classe: 'iniciando', texto: 'ngrok iniciando' };
  }
  return { classe: 'parado', texto: 'ngrok parado' };
}

function atualizarResumoLogs(dados) {
  if (!dados) return;
  const el = $('#inicio-logs-status');
  const btn = $('#btn-logs');
  if (!el || !btn) return;
  if (dados.ngrok_disponivel === false) {
    el.textContent = 'Terminal e erros da Emily';
    btn.dataset.ngrok = 'inativo';
  } else {
    const ng = _rotuloNgrok(dados.ngrok);
    el.textContent = ng.texto;
    btn.dataset.ngrok = ng.classe;
  }
}

function fecharLogs() {
  const fundo = $('#logs-fundo');
  if (_logsTimer) { clearInterval(_logsTimer); _logsTimer = null; }
  if (_logsTecla) { document.removeEventListener('keydown', _logsTecla); _logsTecla = null; }
  if (!fundo || fundo.hidden) return;
  fundo.classList.add('saindo');
  let limpou = false;
  const limpar = () => {
    if (limpou) return;
    limpou = true;
    fundo.classList.remove('saindo');
    fundo.hidden = true;
    fundo.innerHTML = '';
  };
  fundo.addEventListener('animationend', limpar, { once: true });
  setTimeout(limpar, 220);
}

async function atualizarLogs({ forcarFim = false } = {}) {
  const saida = $('#logs-saida');
  if (!saida) return;
  const pertoDoFim = saida.scrollHeight - saida.scrollTop - saida.clientHeight < 80;
  const dados = await tenta('logs_ler');
  if (!dados || !$('#logs-saida')) return;
  atualizarResumoLogs(dados);

  const texto = dados.texto || 'O arquivo ainda está vazio. As próximas mensagens aparecem aqui.';
  if (saida.textContent !== texto) saida.textContent = texto;
  if (forcarFim || pertoDoFim) saida.scrollTop = saida.scrollHeight;

  const temNgrok = dados.ngrok_disponivel !== false;
  const ng = temNgrok ? _rotuloNgrok(dados.ngrok) : null;
  const status = $('#logs-ngrok');
  if (status) {
    status.hidden = !temNgrok;
    if (temNgrok) {
      status.className = `logs-servico ${ng.classe}`;
      status.querySelector('strong').textContent = ng.texto;
      const detalhe = dados.ngrok?.url || dados.ngrok?.erro ||
        (dados.ngrok?.executavel ? `Executável: ${dados.ngrok.executavel}` : 'Aguardando diagnóstico');
      status.querySelector('small').textContent = detalhe;
    }
  }
  const repetir = $('#logs-repetir-ngrok');
  if (repetir) {
    repetir.hidden = !temNgrok || ng.classe !== 'erro';
    if (temNgrok && ng.classe === 'erro') {
      repetir.disabled = false;
      repetir.textContent = 'Tentar novamente';
    }
  }
  const meta = $('#logs-meta');
  if (meta) meta.textContent = `${dados.caminho || 'log'} · ${_tamLog(dados.tamanho)}`;
}

async function abrirLogs() {
  const fundo = $('#logs-fundo');
  if (!fundo) return;
  if (_logsTimer) clearInterval(_logsTimer);
  fundo.innerHTML = `
    <section class="logs-modal" role="dialog" aria-modal="true" aria-label="Logs ao vivo da Emily">
      <header class="logs-topo">
        <div class="logs-semaforo" aria-hidden="true"><i></i><i></i><i></i></div>
        <div class="logs-titulo">
          <strong>Terminal da Emily</strong>
          <small id="logs-meta">Carregando o arquivo de log…</small>
        </div>
        <button class="logs-fechar" id="logs-fechar" title="Fechar">${svg(ICO.x)}</button>
      </header>
      <div class="logs-servicos">
        <div class="logs-servico iniciando" id="logs-ngrok" hidden>
          <span class="logs-servico-ponto"></span>
          <span><strong>Verificando conexão</strong><small>Aguardando diagnóstico</small></span>
        </div>
        <button class="logs-repetir" id="logs-repetir-ngrok" hidden>Tentar novamente</button>
        <span class="logs-ao-vivo"><i></i> ao vivo</span>
      </div>
      <pre class="logs-saida" id="logs-saida" tabindex="0">Carregando…</pre>
      <footer class="logs-acoes">
        <span>Credenciais são ocultadas antes de aparecer aqui.</span>
        <div>
          <button class="btn-linha" id="logs-limpar">${svg(ICO.lixo)} Limpar</button>
          <button class="btn-linha" id="logs-copiar">${svg(ICO.copiar)} Copiar</button>
          <button class="btn-linha primario" id="logs-atualizar">${svg(ICO.refazer)} Atualizar</button>
        </div>
      </footer>
    </section>`;
  fundo.hidden = false;
  fundo.classList.remove('saindo');

  $('#logs-fechar').onclick = fecharLogs;
  fundo.onclick = e => { if (e.target === fundo) fecharLogs(); };
  _logsTecla = e => {
    if (e.key === 'Escape' && $('#modal-fundo')?.hidden) {
      e.preventDefault();
      fecharLogs();
    }
  };
  document.addEventListener('keydown', _logsTecla);
  $('#logs-atualizar').onclick = () => atualizarLogs({ forcarFim: true });
  $('#logs-repetir-ngrok').onclick = async e => {
    e.currentTarget.disabled = true;
    e.currentTarget.textContent = 'Tentando…';
    const ok = await tenta('logs_reiniciar_ngrok');
    toast(ok ? 'Nova tentativa do ngrok iniciada.' : 'O ngrok já está iniciando.',
          ok ? 'ok' : 'erro');
    await atualizarLogs({ forcarFim: true });
  };
  $('#logs-copiar').onclick = async () => {
    await tenta('copiar', $('#logs-saida')?.textContent || '');
    toast('Logs copiados.');
  };
  $('#logs-limpar').onclick = async e => {
    const botao = e.currentTarget;
    if (botao.dataset.confirma !== '1') {
      botao.dataset.confirma = '1';
      botao.classList.add('perigo');
      botao.innerHTML = `${svg(ICO.lixo)} Confirmar limpeza`;
      setTimeout(() => {
        if (!botao.isConnected) return;
        delete botao.dataset.confirma;
        botao.classList.remove('perigo');
        botao.innerHTML = `${svg(ICO.lixo)} Limpar`;
      }, 3500);
      return;
    }
    const ok = await tenta('logs_limpar');
    toast(ok ? 'Histórico de logs limpo.' : 'Não consegui limpar o log.', ok ? 'ok' : 'erro');
    await atualizarLogs({ forcarFim: true });
  };
  await atualizarLogs({ forcarFim: true });
  if ($('#logs-saida')) $('#logs-saida').focus();
  _logsTimer = setInterval(() => atualizarLogs(), 1000);
}

/* ════════════════════════════════════════════════════════════════
   EMILY CODE — tela estilo terminal
   Cada mensagem vira uma linha de prompt (PS Emily:\CodeSession>),
   com boot sequence e animação char a char no estilo Windows Terminal.
   ════════════════════════════════════════════════════════════════ */

let _codeConversaAtiva = '';  // id da conversa cujo terminal está aberto
let _codeMontagem = 0;         // invalida awaits de uma tela/conversa anterior
const _codePendentes = new Set(); // cids com resposta em andamento
const _codeTurnos = new Map();
const _codeRenderizando = new Set(); // resposta final animando no terminal

function _codeEstaPendente(cid = _codeConversaAtiva) {
  return !!cid && (_codePendentes.has(cid) || _codeRenderizando.has(cid));
}

function _codeAtualizarExecucao() {
  const pendente = _codeEstaPendente();
  const estado = $('#code-run-state');
  if (estado) {
    estado.classList.toggle('rodando', pendente);
    const txt = $('span', estado);
    if (txt) txt.textContent = pendente ? 'Executando' : 'Pronta';
  }
  const campo = $('#code-campo');
  if (campo) campo.disabled = false;
}

function _codeAtualizarProjeto(caminho = '') {
  const chip = $('#code-projeto-chip');
  if (!chip) return;
  const texto = caminho ? String(caminho).replace(/\\/g, '/').split('/').filter(Boolean).pop() : 'Sem projeto';
  const alvo = $('span', chip);
  if (alvo) alvo.textContent = texto || caminho;
  chip.title = caminho || 'Nenhum projeto definido nesta conversa';
  chip.classList.toggle('vazio', !caminho);
}

function _codeAdicionarPensando(cid = _codeConversaAtiva) {
  const saida = $('#code-saida');
  if (!saida || !cid || cid !== _codeConversaAtiva
      || $(`.code-pensando[data-cid="${CSS.escape(cid)}"]`, saida)) return null;
  const pensando = document.createElement('div');
  pensando.className = 'code-pensando';
  pensando.dataset.cid = cid;
  pensando.innerHTML = `<span class="code-pensando-core"><i></i><i></i><i></i></span>` +
    `<span><strong>Emily está analisando</strong><small>mapeando contexto e preparando ações</small></span>`;
  saida.appendChild(pensando);
  codeRolarFim();
  return pensando;
}

function _codeTokenValido(token, saida = $('#code-saida')) {
  return token === _codeMontagem && _naTelaCode && saida?.isConnected;
}

async function montarCode() {
  const token = ++_codeMontagem;
  _naTelaCode = true;
  const saida = $('#code-saida');
  if (!saida) return;
  saida.innerHTML = '';
  // Reseta o estado das ações e da barra de status pra sessão nova.
  _codeAcoes = [];
  _codeInicioSessao = Date.now();
  codeAtualizarStatus();

  // Restaura a conversa ativa (com histórico) ou faz o boot numa nova.
  await recarregarCodeConversas();
  if (!_codeTokenValido(token, saida)) return;
  const ativa = _codeConversas.find(c => c.ativa);
  if (ativa && ativa.quantas > 0) {
    await montarCodeHist(ativa.id, token);
  } else {
    // Conversa nova (sem histórico): define a ativa como referência das
    // respostas que vão chegar, e faz o boot.
    if (ativa) _codeConversaAtiva = ativa.id;
    _codeAtualizarProjeto(ativa?.projeto || '');
    codeBoot(token);
  }

  const campo = $('#code-campo');
  const cursor = $('#code-cursor');
  const barra = $('#code-input');
  const atualizaCursor = () => {
    // Bloco piscante só quando o campo está vazio (no fim do prompt).
    // Com texto, o caret nativo do input (verde) acompanha a digitação.
    const vazio = !campo.value;
    if (cursor) cursor.style.display = vazio ? 'inline' : 'none';
    if (barra) barra.classList.toggle('campo-vazio', vazio);
    campo.classList.toggle('tem-texto', !vazio);
  };
  campo.value = '';
  campo.focus();
  campo.onkeydown = e => {
    if (e.key === 'Enter') { e.preventDefault(); codeEnviar(); }
  };
  campo.oninput = atualizaCursor;
  campo.addEventListener('keyup', atualizaCursor);
  atualizaCursor();
  _codeAtualizarExecucao();

  // Clicar na área de saída do terminal (ou no próprio contêiner do terminal)
  // devolve o foco pro campo — assim um clique em qualquer lugar do terminal
  // volta a permitir digitar, sem depender só do foco inicial.
  const term = $('#code-term');
  if (term) {
    term.onclick = () => { if (!campo.disabled) campo.focus(); };
    term.style.cursor = 'text';
  }
}

// Recarrega o terminal com o histórico da conversa do code que abriu.
// Recebe o id da conversa clicada (não confia no cache de metadados,
// que pode estar desatualizado quanto a qual é a ativa).
async function montarCodeHist(cid, token = ++_codeMontagem) {
  const saida = $('#code-saida');
  if (!saida) return;
  if (!cid) {
    const ativa = _codeConversas.find(c => c.ativa);
    cid = ativa && ativa.id;
  }
  if (cid) {
    _codeConversaAtiva = cid;
    atualizarPerguntasUsuario();
    const msgs = await tenta('code_abrir_conversa', cid) || [];
    if (!_codeTokenValido(token, saida) || cid !== _codeConversaAtiva) return;
    saida.innerHTML = '';
    // Prefixa a conversa com a linha "Projeto: ..." pra manter o contexto de
    // onde as ferramentas do Emily Code operam.
    const meta = _codeConversas.find(c => c.id === cid);
    _codeAtualizarProjeto(meta?.projeto || '');
    if (meta && meta.projeto) {
      saida.appendChild(codeCriarLinha(`Projeto: ${meta.projeto}`, 'term-boot-linha'));
      codeRolarFim();
    }
    for (const m of msgs) codeRenderMensagem(m.papel === 'user' ? 'user' : 'emily', m.texto || '');
    if (_codeEstaPendente(cid)) _codeAdicionarPensando(cid);
    _codeAtualizarExecucao();
  }
  codeRolarFim();
}

// Boot sequence: 3 linhas aparecendo uma a uma, estilo terminal.
async function codeBoot(token = _codeMontagem) {
  const saida = $('#code-saida');
  if (!saida) return;
  const linhas = [
    { txt: 'Inicializando Emily Code...', cls: '' },
    { txt: 'Carregando módulo Qwen 3.8...', cls: '' },
    { txt: 'Carregando módulo MiniMax-M3...', cls: '' },
  ];
  for (const l of linhas) {
    if (!_codeTokenValido(token, saida)) return;
    const el = codeCriarLinha(l.txt, 'term-boot-linha');
    saida.appendChild(el);
    codeRolarFim();
    await esperar(350);
  }
  // Linha "Pronto." com OK verde.
  const ok = codeCriarLinha('Pronto.', 'term-boot-linha');
  ok.innerHTML += ' <span class="term-boot-ok">OK</span>';
  saida.appendChild(ok);
  codeRolarFim();
  await esperar(300);
  if (!_codeTokenValido(token, saida)) return;
  // Mostra uma linha em branco + prompt pronto.
  codeCriarLinha('', 'term-linha');
  codeRolarFim();
  await codeAvisoProjeto(token);
}

/* Aviso de pasta de projeto: sem pasta definida, as ferramentas do Emily Code
   não têm onde trabalhar. A pergunta aparece com um botão "Escolher pasta…"
   na MESMA linha (abre o explorar nativo); também dá pra digitar o caminho.
   Ao definir, aviso e botão somem, vira a linha "Projeto: ..." e a Emily
   solta a mensagem de boas-vindas do sistema. */
async function codeAvisoProjeto(token = _codeMontagem) {
  const cid = _codeConversaAtiva;
  const estado = await tenta('emily_code_estado', cid);
  const saidaAtual = $('#code-saida');
  if (!_codeTokenValido(token, saidaAtual)) return;
  if (!estado || estado.projeto) {
    if (estado && estado.projeto) {
      const saida = $('#code-saida');
      if (saida) {
        _codeAtualizarProjeto(estado.projeto);
        saida.appendChild(codeCriarLinha(`Projeto: ${estado.projeto}`, 'term-boot-linha'));
        codeRolarFim();
      }
    }
    return;
  }
  await codeMostrarAvisoPasta('Nenhuma pasta de projeto definida. Onde está o seu projeto?', { boasVindas: true });
}

/* Aviso reutilizável: mostra a pergunta + campo + botão "Escolher pasta…" no
   terminal. Opções:
   - boasVindas (bool): se true, chama codeBoasVindas() após definir
   - podeCancelar (bool): se true, mostra botão Cancelar (pra troca de pasta)
   - padrao (string): valor pré-preenchido no campo
   O aviso some e vira "Projeto: ..." ao confirmar, ou é removido ao cancelar. */
async function codeMostrarAvisoPasta(mensagem, { boasVindas = true, podeCancelar = false, padrao = '' } = {}) {
  const saida = $('#code-saida');
  if (!saida) return;
  const aviso = document.createElement('div');
  aviso.className = 'term-linha term-projeto';
  aviso.innerHTML =
    `<span class="term-projeto-topo">` +
    `<span class="term-projeto-txt">${esc(mensagem || '')}</span>` +
    `<button type="button" class="term-projeto-btn" title="Escolher no explorar">` +
    `${svg(ICO.pasta)}<span>Escolher pasta…</span></button>` +
    (podeCancelar ? `<button type="button" class="term-projeto-btn term-projeto-cancelar" title="Cancelar">Cancelar</button>` : '') +
    `</span>` +
    `<span class="term-projeto-in"><span class="code-prompt">&gt;</span>` +
    `<input type="text" class="code-campo term-projeto-campo" spellcheck="false" ` +
    `placeholder="ex: C:\\Users\\conti\\projetos\\meu-app"></span>`;
  saida.appendChild(aviso);
  codeRolarFim();
  const campo = $('.term-projeto-campo', aviso);
  if (padrao) campo.value = padrao;
  campo.focus();
  const definir = async caminho => {
    if (!caminho) return false;
    campo.disabled = true;
    const cid = _codeConversaAtiva;
    const r = await tenta('emily_code_definir_projeto', caminho, cid);
    if (String(r || '').startsWith('Pasta de projeto definida')) {
      const caminhoDefinido = String(r).replace('Pasta de projeto definida: ', '');
      _codeAtualizarProjeto(caminhoDefinido);
      aviso.classList.add('saindo');
      await esperar(200);
      const el = codeCriarLinha(`Projeto: ${caminhoDefinido}`, 'term-boot-linha');
      aviso.replaceWith(el);
      codeRolarFim();
      toast('Pasta de projeto definida');
      recarregarCodeConversas();
      if (boasVindas) await codeBoasVindas();
      $('#code-campo')?.focus();
      return true;
    }
    // Falhou: mostra o motivo e deixa tentar de novo.
    const el = codeCriarLinha(String(r || 'Não consegui definir.'), 'term-sistema');
    aviso.appendChild(el);
    codeRolarFim();
    campo.disabled = false;
    campo.focus();
    return false;
  };
  const salvar = async () => {
    const caminho = campo.value.trim();
    if (!caminho) return;
    await definir(caminho);
  };
  $('.term-projeto-btn', aviso).onclick = async () => {
    const pasta = await tenta('emily_code_escolher_pasta');
    if (pasta) {
      campo.value = pasta;
      await definir(pasta);
    }
  };
  if (podeCancelar) {
    $('.term-projeto-cancelar', aviso).onclick = () => {
      tenta('emily_code_cancelar_pasta');
      aviso.classList.add('saindo');
      setTimeout(() => {
        const el = codeCriarLinha('', 'term-linha');
        aviso.replaceWith(el);
        codeRolarFim();
        $('#code-campo')?.focus();
      }, 200);
    };
  }
  campo.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); salvar(); } };
}

/* Boas-vindas do Emily Code: vibe de sistema antigo. Uma sequência curta de
   linhas "de boot" seguida do resumo (markdown bonito) do que ela sabe fazer
   ali e os atalhos. Resumida — é um hello, não um manual. */
async function codeBoasVindas() {
  const saida = $('#code-saida');
  if (!saida) return;
  const linhas = [
    { txt: 'Bem-vindo ao Emily Code v1.0', cls: 'term-boot-linha' },
    { txt: 'Sessão de código inicializada. Ambiente pronto.', cls: 'term-boot-linha' },
  ];
  for (const l of linhas) {
    const el = codeCriarLinha(l.txt, l.cls);
    saida.appendChild(el);
    codeRolarFim();
    await esperar(300);
  }
  const resumo =
    '**Sobre o que eu posso fazer aqui:**\n' +
    '- Ler, escrever, editar e apagar arquivos do seu projeto\n' +
    '- Buscar texto e arquivos, ver a estrutura de pastas\n' +
    '- Executar comandos e scripts no diretório do projeto\n\n' +
    '**Atalhos:**\n' +
    '- `Ctrl+Shift+K` — abre o Emily Code\n' +
    '- Pergunto antes de qualquer escrita ou execução; escolha "Permitir sempre" pra agilizar as próximas\n\n' +
    '*É só pedir. Manda o primeiro comando!*';
  await codeExibirResposta(resumo);
  codeRolarFim();
}

function codeCriarLinha(texto, cls = 'term-linha') {
  const el = document.createElement('div');
  el.className = cls;
  el.textContent = texto;
  return el;
}

function codeRenderMensagem(autor, texto, { animar = false, cid = _codeConversaAtiva } = {}) {
  const saida = $('#code-saida');
  if (!saida || (cid && cid !== _codeConversaAtiva)) return null;
  const emily = autor === 'emily';
  const linha = document.createElement('article');
  linha.className = `term-mensagem term-${emily ? 'emily' : 'user'}`;
  linha.innerHTML = `<header class="term-mensagem-cab">` +
    `<span class="term-identidade">${emily ? 'EM' : 'YOU'}</span>` +
    `<span>${emily ? 'Emily' : 'Você'}</span>` +
    `<span class="term-mensagem-meta">${emily ? 'assistant.core' : 'workspace.request'}</span>` +
    `</header><div class="term-mensagem-corpo"></div>`;
  const corpo = $('.term-mensagem-corpo', linha);
  if (emily) corpo.innerHTML = markdown(String(texto || '').trim());
  else corpo.textContent = String(texto || '').trim();
  if (animar) linha.classList.add('entrando');
  saida.appendChild(linha);
  codeRolarFim();
  return linha;
}

function codeRolarFim() {
  const term = $('#code-term');
  if (term) term.scrollTop = term.scrollHeight;
}

function esperar(ms) { return new Promise(r => setTimeout(r, ms)); }

async function codeEnviar() {
  const campo = $('#code-campo');
  const texto = (campo.value || '').trim();
  if (!texto) return;
  if (perguntaNoComposer('code')) return responderPerguntaNoComposer('code', campo, texto);
  let cid = _codeConversaAtiva;
  if (!cid) {
    cid = await tenta('code_criar_conversa', '');
    if (!cid) { toast('Não consegui criar a sessão de código', 'erro'); return; }
    _codeConversaAtiva = cid;
  }
  const complemento = _codePendentes.has(cid);
  _codePendentes.add(cid);
  _codeAtualizarExecucao();

  const saida = $('#code-saida');
  const bolha = codeRenderMensagem('user', texto, { animar: true, cid });
  campo.value = '';

  // Placeholder da conversa de origem. O data-cid impede uma resposta antiga
  // de remover o indicador de outra sessão.
  const pensando = complemento ? null : _codeAdicionarPensando(cid);
  const ack = await tenta('emily_code_enviar', texto, cid, _codeTurnos.get(cid) || null);
  if (!ack || ack.ok === false) {
    if (ack?.codigo === 'turno_expirou') {
      if (_codeConversaAtiva === cid && !campo.value) campo.value = texto;
      bolha?.remove();
    }
    if (!complemento) _codePendentes.delete(cid);
    pensando?.remove();
    _codeAtualizarExecucao();
    codeRenderMensagem('emily', ack?.erro || 'Deu problema no Emily Code.', { animar: true, cid });
    return;
  }
  if (ack.turno_id && _codePendentes.has(cid)) _codeTurnos.set(ack.cid || cid, ack.turno_id);
  if (ack.cid && ack.cid !== cid) {
    _codePendentes.delete(cid);
    cid = ack.cid;
    _codeConversaAtiva = cid;
    _codePendentes.add(cid);
    if (pensando) pensando.dataset.cid = cid;
  }
  recarregarCodeConversas();
}

// Detecta se o texto tem markdown que vale renderizar bonito.
function _temMarkdown(texto) {
  return /(\*\*|```|\*[^*\n]+\*|^#{1,6}\s|^\s*[-*+]\s+|^\s*>\s?|^\s*(?:-{3,}|\*{3,}|_{3,})\s*$|^\s*\|?.+\|.+\n\s*\|?\s*:?-{3,}|\d+[.)]\s)/m.test(texto);
}

// Digita uma resposta da Emily no terminal, char a char. Se tiver markdown,
// digita o texto cru e depois aplica o HTML bonito (negrito, código colorido).
async function codeExibirResposta(texto, cid = _codeConversaAtiva) {
  const limpo = String(texto || '').trim();
  const saida = $('#code-saida');
  if (!saida || (cid && cid !== _codeConversaAtiva)) return;
  const token = _codeMontagem;
  $$('.code-pensando', saida).forEach(el => {
    if (!el.dataset.cid || el.dataset.cid === cid) el.remove();
  });
  if (!limpo) return;

  const temMd = _temMarkdown(limpo);
  const linha = codeRenderMensagem('emily', '', { animar: true, cid });
  if (!linha) return;
  const alvo = $('.term-mensagem-corpo', linha);
  alvo.classList.add('term-digitando-texto');

  // Streaming rápido, cancelável ao trocar de sessão/tela.
  for (let i = 0; i < limpo.length; i += 7) {
    if (!_codeTokenValido(token, saida) || cid !== _codeConversaAtiva) return;
    alvo.textContent = limpo.slice(0, i + 7);
    codeRolarFim();
    await esperar(7);
  }

  alvo.classList.remove('term-digitando-texto');
  alvo.innerHTML = temMd ? markdown(limpo) : esc(limpo);
  codeRolarFim();
}

/* ════════════════════════════════════════════════════════════════
   AÇÕES EM TEMPO REAL (Emily Code)
   Cada ferramenta que a Emily executa vira uma linha de status:
   spinner Braille rodando → ✓/✗/⚠ + tempo ao concluir → seta que
   expande um bloco em box-drawing com o resultado (diff colorido,
   saída de comando, erro).
   ════════════════════════════════════════════════════════════════ */

// Descrição legível a partir do nome da ferramenta + argumentos.
// Não mostra o nome técnico (code_ler_arquivo) — mostra "lendo X (linhas Y-Z)".
function _codeDescricao(nome, args) {
  const a = args || {};
  const base = String(nome || '').replace(/^code_/, '');
  const arq = a.arquivo || a.pasta || a.comando || a.nome || a.padrao || '';
  const arqTxt = arq ? ` ${arq}` : '';

  // ler_arquivo / editar_arquivo / escrever_arquivo → verbo + arquivo
  if (base.startsWith('ler_arquivo')) {
    const ini = a.inicio || a.linha_inicio;
    const fim = a.fim || a.linha_fim;
    const faixa = (ini || fim) ? ` (${ini || ''}-${fim || ''})` : '';
    return `lendo${arqTxt}${faixa}`;
  }
  if (base.startsWith('editar_arquivo')) return `editando${arqTxt}`;
  if (base.startsWith('escrever_arquivo')) return `escrevendo${arqTxt}`;
  if (base.startsWith('apagar_arquivo')) return `apagando${arqTxt}`;
  if (base.startsWith('renomear_arquivo')) return `renomeando${arqTxt}`;
  if (base.startsWith('mover_arquivo')) return `movendo${arqTxt}`;
  if (base.startsWith('listar_arquivos')) return `listando${arqTxt}`;
  if (base.startsWith('ver_estrutura')) return 'vendo a estrutura do projeto';
  if (base.startsWith('ver_projeto')) return 'vendo o projeto';
  if (base.startsWith('buscar')) return `buscando "${arqTxt.trim()}"`;
  if (base.startsWith('achar_arquivo')) return `procurando arquivo "${arqTxt.trim()}"`;
  if (base.startsWith('executar_comando')) return `executando: ${arqTxt.trim()}`;
  if (base.startsWith('executar_script')) return `executando script${arqTxt}`;
  if (base.startsWith('perguntar')) return 'perguntando ao Vitor';
  if (base.startsWith('mudar_pasta')) return 'trocando pasta de projeto';

  // Fallback genérico: "ler_arquivo" → "ler arquivo"
  return base.replace(/_/g, ' ') || 'ação';
}

function _codeTipoAcao(nome) {
  const n = String(nome || '').replace(/^code_/, '');
  if (/^(ler|listar|ver_)/.test(n)) return { cls: 'leitura', sigla: 'READ' };
  if (/^(editar|escrever|apagar|renomear|mover|criar)/.test(n)) return { cls: 'edicao', sigla: 'EDIT' };
  if (/^(executar|rodar|testar)/.test(n)) return { cls: 'execucao', sigla: 'RUN' };
  if (/^(buscar|achar|procurar)/.test(n)) return { cls: 'busca', sigla: 'FIND' };
  if (/^(perguntar|mudar_pasta)/.test(n)) return { cls: 'interacao', sigla: 'ASK' };
  return { cls: 'sistema', sigla: 'SYS' };
}

// Estado das ações do terminal (pra medir tempo e atualizar a barra).
let _codeAcoes = [];        // {nome, el, inicio, ok, mudou, erro}
let _codeInicioSessao = Date.now();

// Adiciona uma linha de ação com spinner Braille rodando.
function codeAdicionarAcao(nome, args) {
  const saida = $('#code-saida');
  if (!saida) return;

  const desc = _codeDescricao(nome, args);
  const tipo = _codeTipoAcao(nome);
  const el = document.createElement('div');
  el.className = `code-acao rodando tipo-${tipo.cls}`;
  el.dataset.nome = nome || '';
  el.innerHTML =
    `<div class="code-acao-linha rodando">` +
      `<span class="code-acao-seta">▸</span>` +
      `<span class="code-acao-tipo">${tipo.sigla}</span>` +
      `<span class="code-acao-ico code-spinner"></span>` +
      `<span class="code-acao-desc">${esc(desc)}…</span>` +
    `</div>` +
    `<div class="code-acao-bloco"><div class="code-acao-bloco-in"></div></div>`;
  saida.appendChild(el);
  codeRolarFim();

  const acao = { nome: nome || '', el, inicio: performance.now(), ok: false, mudou: false, erro: '' };
  _codeAcoes.push(acao);
  return acao;
}

// Conclui uma ação: para o spinner, mostra ✓/✗/⚠ + tempo + seta expansível.
function codeConcluirAcao(nome, ok, mudou, erro, texto, duracao) {
  // Acha a ação mais recente com esse nome ainda rodando.
  let acao = null;
  for (let i = _codeAcoes.length - 1; i >= 0; i--) {
    if (_codeAcoes[i].nome === nome && _codeAcoes[i].el.classList.contains('rodando')) {
      acao = _codeAcoes[i];
      break;
    }
  }
  if (!acao) return;

  const el = acao.el;
  el.classList.remove('rodando');
  acao.ok = !!ok;
  acao.mudou = !!mudou;
  acao.erro = erro || '';

  // Ícone: ✓ (leitura/ok), ✗ (falha), ⚠ (escrita que mudou algo).
  let cls = 'ok', icone = '✓';
  if (!ok) { cls = 'erro'; icone = '✗'; }
  else if (mudou) { cls = 'perm'; icone = '⚠'; }
  el.classList.add(cls);

  const linha = el.querySelector('.code-acao-linha');
  const descEl = el.querySelector('.code-acao-desc');
  const tipo = _codeTipoAcao(nome);
  const tempo = (duracao != null) ? duracao
    : (performance.now() - acao.inicio) / 1000;
  const tempoTxt = tempo >= 1 ? `${tempo.toFixed(1)}s` : `${Math.round(tempo * 1000)}ms`;

  // Remove o "…" e o "rodando" do layout; a linha vira clicável.
  descEl.textContent = descEl.textContent.replace(/…$/, '');
  linha.classList.remove('rodando');
  linha.innerHTML =
    `<span class="code-acao-seta">▸</span>` +
    `<span class="code-acao-tipo">${tipo.sigla}</span>` +
    `<span class="code-acao-ico" aria-label="${cls}">${icone}</span>` +
    `<span class="code-acao-desc">${descEl.textContent}</span>` +
    `<span class="code-acao-tempo">${tempoTxt}</span>`;

  // Seta clicável expande/recolhe o bloco.
  const bloco = el.querySelector('.code-acao-bloco-in');
  linha.onclick = () => {
    el.classList.toggle('aberto');
    codeRolarFim();
  };

  // Conteúdo do bloco por tipo de ação.
  codeMontarBlocoAcao(el, bloco, nome, texto, ok, erro);
  codeAtualizarStatus();
}

// Monta o conteúdo do bloco expandido, por tipo de ação.
function codeMontarBlocoAcao(el, bloco, nome, texto, ok, erro) {
  const base = String(nome || '').replace(/^code_/, '');
  const txt = String(texto || '');
  const args = el.dataset.args || '';

  // Erro / permissão negada: fundo avermelhado sutil, erro completo.
  // A cor vem do `ok` do backend (fonte confiável), NÃO de regex sobre o
  // texto — o conteúdo de um arquivo lido pode conter "não achei"/"não
  // existe" no código, e pintava a leitura bem-sucedida de vermelho.
  if (!ok) {
    el.classList.add('erro');
    bloco.innerHTML = `<pre class="saida-cmd erro-cmd">${esc(txt || erro || 'Operação não concluída.')}</pre>`;
    return;
  }

  if (base.startsWith('editar_arquivo') || base.startsWith('escrever_arquivo')) {
    // Diff colorido: o texto que a Emily devolve pode conter um diff.
    // Se o backend mandou o diff (com +/-), pinta; senão mostra o texto.
    bloco.innerHTML = _codeRenderDiff(txt);
  } else if (base.startsWith('ler_arquivo')) {
    // Trecho lido com numeração de linha (estilo cat -n).
    bloco.innerHTML = _codeRenderLeitura(txt);
  } else if (base.startsWith('executar_comando') || base.startsWith('executar_script')) {
    // Saída de comando como terminal real.
    bloco.innerHTML = `<pre class="saida-cmd">${esc(txt)}</pre>`;
  } else if (base.startsWith('buscar') || base.startsWith('achar_arquivo')) {
    // Lista de resultados da busca.
    bloco.innerHTML = _codeRenderBusca(txt);
  } else if (base.startsWith('listar_arquivos') || base.startsWith('ver_estrutura')
             || base.startsWith('ver_projeto')) {
    bloco.innerHTML = `<pre class="saida-cmd">${esc(txt)}</pre>`;
  } else {
    bloco.innerHTML = `<pre class="saida-cmd">${esc(txt)}</pre>`;
  }
}

// Renderiza um diff unificado colorido: - vermelho, + verde, contexto neutro.
function _codeRenderDiff(txt) {
  if (!txt) return '<pre class="saida-cmd">(sem conteúdo)</pre>';
  const linhas = String(txt).split('\n');
  let html = '<pre class="code-diff">';
  let dentroCodigo = false;
  for (const ln of linhas) {
    const linha = ln.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    if (/^\s*```/.test(ln)) {
      dentroCodigo = !dentroCodigo;
      html += `${linha}\n`;
      continue;
    }
    if (!dentroCodigo) {
      // Fora de bloco de código: pode ser a descrição "Arquivo X (N linhas)"
      // — mostra neutro. Dentro do diff, pinta por prefixo.
      if (/^\+/.test(ln) && !/^\+\+\+/.test(ln)) html += `<span class="d-add">${linha}</span>\n`;
      else if (/^-/.test(ln) && !/^---/.test(ln)) html += `<span class="d-del">${linha}</span>\n`;
      else if (/^@@/.test(ln)) html += `<span class="d-hunk">${linha}</span>\n`;
      else html += `${linha}\n`;
    } else {
      html += `${linha}\n`;
    }
  }
  html += '</pre>';
  return html;
}

// Renderiza a leitura de arquivo com numeração de linha (estilo cat -n).
function _codeRenderLeitura(txt) {
  if (!txt) return '<pre class="saida-cmd">(sem conteúdo)</pre>';
  const linhas = String(txt).split('\n');
  let html = '<pre class="code-diff">';
  let ini = 1;
  // A primeira linha costuma ser "`arquivo` (N linhas, T):" — pula o rótulo.
  const corpoInicio = /^\s*`[^`]+`\s*\(\d+ linhas/.test(linhas[0]) ? 1 : 0;
  if (corpoInicio) {
    html += `${linhas[0].replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')}\n`;
    ini = 2;
  }
  for (let i = corpoInicio; i < linhas.length; i++) {
    if (linhas[i] === '') { html += '\n'; continue; }
    const num = String(i + (corpoInicio ? 0 : 0) + (corpoInicio ? 0 : ini - 1)).padStart(3, ' ');
    const conteudo = linhas[i].replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    html += `<span class="code-num">${num}</span>${conteudo}\n`;
  }
  html += '</pre>';
  return html;
}

// Renderiza resultados de busca como lista.
function _codeRenderBusca(txt) {
  if (!txt) return '<pre class="saida-cmd">(sem resultados)</pre>';
  const linhas = String(txt).split('\n');
  let html = '<pre class="code-diff">';
  let dentroCodigo = false;
  for (const ln of linhas) {
    const linha = ln.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    if (/^\s*```/.test(ln)) { dentroCodigo = !dentroCodigo; html += `${linha}\n`; continue; }
    if (dentroCodigo) { html += `${linha}\n`; continue; }
    // Linha de resultado "arquivo:linha: trecho" — destaca arquivo:linha.
    const m = /^([^:]+):(\d+):\s*(.*)$/.exec(ln);
    if (m) html += `<span class="d-add">${m[1]}:${m[2]}:</span> ${m[3]}\n`;
    else html += `${linha}\n`;
  }
  html += '</pre>';
  return html;
}

// Atualiza a barra de status do rodapé (contadores da sessão).
function codeAtualizarStatus() {
  const bar = $('#code-status-bar');
  if (!bar) return;
  const csArq = $('#cs-arquivos');
  const csErr = $('#cs-erros');
  const csTmp = $('#cs-tempo');
  if (!csArq || !csErr || !csTmp) return;

  let alterados = 0, erros = 0;
  for (const a of _codeAcoes) {
    if (a.mudou && a.ok) alterados++;
    else if (!a.ok) erros++;
  }

  const partes = [];
  if (alterados) partes.push(`${alterados} arquivo${alterados > 1 ? 's' : ''} alterado${alterados > 1 ? 's' : ''}`);
  if (erros) partes.push(`${erros} erro${erros > 1 ? 's' : ''} pendente${erros > 1 ? 's' : ''}`);

  const tempo = Math.floor((Date.now() - _codeInicioSessao) / 1000);
  const min = Math.floor(tempo / 60);
  const seg = tempo % 60;
  const tempoTxt = `${min}m${String(seg).padStart(2, '0')}s`;
  partes.push(tempoTxt);

  csArq.textContent = alterados ? `${alterados} arquivo${alterados > 1 ? 's' : ''} alterado${alterados > 1 ? 's' : ''}` : '';
  csErr.textContent = erros ? `${erros} erro${erros > 1 ? 's' : ''} pendente${erros > 1 ? 's' : ''}` : '';
  csTmp.textContent = tempoTxt;
}

function ligarFluxo() {
  const fluxo = $('#fluxo');
  if (!fluxo) return;
  fluxo.addEventListener('scroll', () => {
    const longe = fluxo.scrollHeight - fluxo.scrollTop - fluxo.clientHeight > 220;
    const btn = $('#ir-fim');
    if (btn) btn.hidden = !longe;
  });
  const btn = $('#ir-fim');
  if (btn) btn.onclick = () => rolarFim(true);
  const conteudo = $('#fluxo-in');
  if (conteudo && typeof ResizeObserver !== 'undefined') {
    // Imagens e blocos formatados podem crescer depois do evento da mensagem.
    const observador = new ResizeObserver(() => {
      if (ESTADO.tela === 'chat') rolarSePerto();
    });
    observador.observe(conteudo);
  }
}

function rolarFim(suave = false) {
  const fluxo = $('#fluxo');
  if (!fluxo) return;
  fluxo.scrollTo({ top: fluxo.scrollHeight, behavior: suave ? 'smooth' : 'auto' });
}

/* Cada mensagem e trecho da resposta acompanha o fim do chat, inclusive
   quando chegou por voz e a tela estava mostrando mensagens antigas. */
function rolarSePerto() {
  rolarFim();
  // Repete após o layout e agrupa os deltas que chegaram no mesmo frame.
  if (rolarSePerto.frame) return;
  rolarSePerto.frame = requestAnimationFrame(() => {
    rolarSePerto.frame = null;
    if (ESTADO.tela === 'chat') rolarFim();
  });
}

/* ════════════════════════════════════════════════════════════════
   MENSAGENS
   ════════════════════════════════════════════════════════════════ */

let _avatarEmily = '';

function novaMsg(autor, html, { escrevendo = false, indice = null, complemento = false, requisicaoId = '', entrega = false } = {}) {
  if (ESTADO.tela !== 'chat') irPara('chat');
  const alvo = $('#fluxo-in');
  if (!alvo) return null;

  const el = document.createElement('article');
  el.className = `msg de-${autor}` + (escrevendo ? ' escrevendo' : '');
  if (Number.isInteger(indice) && indice >= 0) el.dataset.indice = String(indice);
  if (requisicaoId) el.dataset.requisicao = requisicaoId;
  const av = autor === 'emily' && _avatarEmily
    ? `<span class="av"><img src="${_avatarEmily}" alt=""></span>` : '';
  el.innerHTML =
    `<header class="msg-autor">${av}<span>${autor === 'emily' ? 'Emily' : 'Você'}</span></header>` +
    `<div class="msg-corpo">${html}</div>`;
  _marcarMensagemEstruturada(el.querySelector('.msg-corpo'));
  alvo.appendChild(el);
  if (autor === 'user') {
    if (complemento || (indice === null && ESTADO.ocupada && ESTADO.progresso?.isConnected)) {
      // O próximo comentário vai para outro trecho, abaixo da mensagem.
      // Resultados pendentes ainda encontram a ferramenta no trecho original.
      if (ESTADO.progresso?.isConnected) {
        if (!ESTADO.progresso.querySelector('.passo.trabalhando:not(.fala)')) _finalizarProgresso(ESTADO.progresso);
        (ESTADO.trechosAtividade ||= []).push(ESTADO.progresso);
        ESTADO.progresso = null;
      }
      const digitando = $('#digitando');
      if (digitando?.parentNode === alvo) alvo.insertBefore(el, digitando);
      // Selo discreto (CSS) até o modelo ler a mensagem: enviada → recebida.
      if (entrega) el.dataset.entrega = 'enviada';
    } else {
      ESTADO.emilyBolhaDoTurno = null; ESTADO.respostaFinalTexto = '';
    }
  }
  acoesDaMsg(el, autor);
  rolarSePerto();
  return el;
}

function fontesDaResposta(el, fontes) {
  if (!el || !Array.isArray(fontes)) return;
  el.querySelector('.msg-fontes')?.remove();
  const vistas = new Set();
  const validas = fontes.map(fonte => {
    try {
      const url = new URL(String(fonte?.url || ''));
      if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || vistas.has(url.href)) return null;
      vistas.add(url.href);
      return { url: url.href, dominio: url.hostname.replace(/^www\./, ''),
        titulo: String(fonte?.titulo || url.hostname).trim().slice(0, 160),
        favicon: `${url.origin}/favicon.ico` };
    } catch { return null; }
  }).filter(Boolean).slice(0, 16);
  if (!validas.length) return;
  const icone = fonte => `<span class="fonte-icone"><img src="${esc(fonte.favicon)}" alt="" loading="lazy"></span>`;
  const bloco = document.createElement('details');
  bloco.className = 'msg-fontes';
  bloco.innerHTML = `
    <summary><span class="msg-fontes-mini">${validas.slice(0, 3).map(icone).join('')}</span>
      <span>Fontes · ${validas.length}</span>${svg(ICO.seta, 'msg-fontes-seta')}</summary>
    <div class="msg-fontes-lista">${validas.map(fonte => `
      <a href="${esc(fonte.url)}" target="_blank" rel="noopener noreferrer">
        ${icone(fonte)}<span class="msg-fonte-texto"><strong>${esc(fonte.titulo)}</strong>
        <small>${esc(fonte.dominio)}</small></span>${svg(ICO.seta)}</a>`).join('')}</div>`;
  bloco.querySelectorAll('.fonte-icone img').forEach(img => {
    img.onerror = () => { if (img.parentElement) img.parentElement.innerHTML = svg(ICO.globo); };
  });
  el.insertBefore(bloco, el.querySelector('.msg-acoes'));
}

function _marcarMensagemEstruturada(corpo) {
  if (!corpo) return;
  const seletor = 'h1,h2,h3,h4,h5,h6,table,blockquote,.bloco-cod';
  corpo.classList.toggle('md-estruturado', Boolean(corpo.querySelector(seletor)));
}

function _desenharMarkdown(corpo, texto) {
  if (!corpo) return;
  corpo.innerHTML = markdown(texto);
  _marcarMensagemEstruturada(corpo);
}

// One queue per bubble, including the final response; final persistence does
// not flush pending characters. Removed history elements cancel their timer.
function _apresentarTexto(corpo,texto) {
  if(!corpo) return;
  if(!corpo._escritaProgressiva) {
    corpo._escritaProgressiva = EmilyProgressiveReply.create(parcial => {
      if(!corpo.isConnected) { corpo._escritaProgressiva.stop(); return; }
      _desenharMarkdown(corpo,parcial);
      rolarSePerto();
    });
  }
  corpo._escritaProgressiva.set(texto);
}

function acoesDaMsg(el, autor) {
  const barra = document.createElement('div');
  barra.className = 'msg-acoes';

  const botao = (ico, rot, fn, cls = '') => {
    const b = document.createElement('button');
    b.className = 'msg-acao ' + cls;
    b.innerHTML = svg(ico) + `<span>${rot}</span>`;
    b.onclick = () => fn(b);
    barra.appendChild(b);
    return b;
  };

  botao(ICO.copiar, 'Copiar', async b => {
    const txt = el.querySelector('.msg-corpo')?.innerText || '';
    await tenta('copiar', txt);
    b.classList.add('feito');
    b.innerHTML = svg(ICO.check) + '<span>Copiado</span>';
    setTimeout(() => {
      b.classList.remove('feito');
      b.innerHTML = svg(ICO.copiar) + '<span>Copiar</span>';
    }, 1600);
  });

  if (autor === 'emily') {
    botao(ICO.refazer, 'Regenerar', async () => {
      const indice = Number(el.dataset.indice);
      if (!ESTADO.atual || !el.dataset.indice || !Number.isInteger(indice)) {
        return toast('Aguarde a resposta ser salva antes de regenerar.', 'erro');
      }
      const abaixo = $$('.msg[data-indice]', $('#fluxo-in'))
        .some(msg => Number(msg.dataset.indice) > indice);
      if (abaixo) {
        const confirmou = await modal({ titulo: 'Regenerar a partir daqui?',
          texto: 'A resposta atual e as mensagens abaixo dela ficam guardadas como uma versão. Dá pra voltar nelas pelas setinhas.',
          ok: 'Regenerar' });
        if (!confirmou) return;
      }
      const resultado = await tenta('regenerar', ESTADO.atual, indice);
      if (!resultado?.ok) return toast(resultado?.erro || 'Não consegui regenerar.', 'erro');
      emilyFecha();
      ESTADO.progresso = null;
      desenharHistorico(resultado.mensagens || []);
      digitando(true);
      setTimeout(recarregarConversas, 1000);
    });
  }

  botao(ICO.lixo, '', async () => {
    el.style.transition = 'opacity 160ms, transform 160ms';
    el.style.opacity = '0';
    el.style.transform = 'translateX(10px)';
    setTimeout(() => el.remove(), 170);
  }, 'perigo');

  el.appendChild(barra);
}

/* ── A fala dela: chega frase por frase pelo status ──────────────
   O caminho normal é atualizar_status('falando', frase). Cada frase é
   acrescentada à MESMA mensagem enquanto o estado continua 'falando'.

   Mas ela também fala COMENTÁRIOS de processo antes de agir ("peraí, deixa
   eu carregar as ferramentas"). Esses chegam pelo canal de progresso E, como
   são falados, de novo pelo status — e antes ficavam colados na resposta
   final ("...aquiTá ligada sim"). Agora eles são REMOVIDOS da bolha: o texto
   cru de tudo que foi falado fica em ditoNoCartao, e o que aparece é isso
   menos as frases de processo. Order-independent: não importa se o comentário
   chega antes ou depois. */

function _textoLimpoDaBolha() {
  let t = ESTADO.ditoNoCartao || '';
  for (const p of ESTADO.falasProcesso || []) {
    if (p) t = t.split(p).join(' ');
  }
  // Quando a tela acompanha a voz, `t` é um prefixo do stream cru: preserve
  // quebras de parágrafo, listas e markdown desde o primeiro trecho falado.
  // No fallback antigo, montado de frases do TTS, não existem quebras úteis e
  // a compactação continua evitando espaços duplicados entre unidades.
  if (ESTADO.vozPrefixoFiel || ESTADO.textoStream) return textoVisivelSemTagsDeVoz(t);
  return textoVisivelSemTagsDeVoz(t.replace(/\s+/g, ' ').trim());
}

function _renderBolha() {
  const t = _textoLimpoDaBolha();
  if (!t) {
    if (ESTADO.progresso && ESTADO.emilyAberta) {
      if (ESTADO.emilyBolhaDoTurno === ESTADO.emilyAberta) ESTADO.emilyBolhaDoTurno = null;
      ESTADO.emilyAberta.remove(); ESTADO.emilyAberta = null;
    }
    return;
  }
  if (!ESTADO.emilyAberta || !ESTADO.emilyAberta.isConnected) {
    const anterior = ESTADO.emilyBolhaDoTurno;
    ESTADO.emilyAberta = anterior?.isConnected
      ? anterior : novaMsg('emily', '', { escrevendo: true });
    ESTADO.emilyAberta?.classList.add('escrevendo');
  }
  ESTADO.emilyBolhaDoTurno = ESTADO.emilyAberta;
  digitando(false);
  const corpo = ESTADO.emilyAberta.querySelector('.msg-corpo');
  if (corpo) _apresentarTexto(corpo, t);
  rolarSePerto();
}

function emilyEscreve(frase, prefixoFiel = '') {
  const limpa = String(frase || '').trim();
  if (!limpa && !prefixoFiel) return;
  if (ESTADO.respostaFinalTexto && (prefixoFiel || ESTADO.respostaFinalTexto.includes(limpa))) return;
  if (prefixoFiel) {
    ESTADO.vozPrefixoFiel = true;
    ESTADO.ditoNoCartao = String(prefixoFiel);
    ESTADO.textoStream = String(prefixoFiel);
    _renderBolha();
    return;
  }
  // No chat escrito, o stream já foi desenhado token a token. O callback do TTS
  // (quando texto digitado foi configurado para também falar) não pode duplicar.
  if (ESTADO.textoStream) return;
  // Acumula tudo que foi falado (cru). Dedup: o TTS às vezes reenvia a frase
  // inteira em vez do pedaço novo.
  const antes = ESTADO.ditoNoCartao;
  if (!antes) ESTADO.ditoNoCartao = limpa;
  else if (antes === limpa || antes.endsWith(limpa)) { /* repetição */ }
  else ESTADO.ditoNoCartao = limpa.startsWith(antes) ? limpa : `${antes} ${limpa}`;
  _renderBolha();
}

/* Texto do modelo chega token por token, independente do TTS. A voz continua
   usando emilyEscreve(frases completas); este caminho só reduz a espera visual. */
function emilyDelta(pedaco) {
  const delta = deltaVisivelSemTagsDeVoz(pedaco);
  if (!delta) return;
  ESTADO.textoStream += delta;
  ESTADO.ditoNoCartao = ESTADO.textoStream;
  digitando(false);
  _renderBolha();
}

function emilyFecha() {
  if (ESTADO.emilyAberta) ESTADO.emilyAberta.classList.remove('escrevendo');
  ESTADO.emilyAberta = null;
  ESTADO.ditoNoCartao = '';
  ESTADO.textoStream = '';
  ESTADO.vozPrefixoFiel = false;
  ESTADO.falasProcesso = [];
  _tagVozPendente = '';
}

/* O texto CRU e final da resposta, mandado pelo Python no fim do turno.
   Por que ele existe: a bolha ao vivo é remontada das frases faladas, e a
   fala PERDE as quebras de linha e as cercas de código (```), então bloco de
   código chegava numa linha só e sem realce. O cru preserva tudo — aqui a
   bolha é reescrita com ele, com markdown e código colorido de verdade. */
function _botaoTestarMudanca(sessao) {
  const button = document.createElement('button');
  button.type = 'button'; button.className = 'btn pequeno';
  button.textContent = 'Testar esta mudança';
  button.onclick = async event => {
    event.stopPropagation();
    if (button.disabled) return;
    button.disabled = true; button.textContent = 'Testando…';
    try {
      let r = await api('programacao_teste_botao', sessao, { __teto: 30000 });
      while (button.isConnected && r?.trabalho && ['iniciando', 'executando'].includes(r.estado)) {
        r = await api('programacao_teste_botao', sessao, r.trabalho, { __teto: 15000 });
      }
      const t = r?.teste_focado;
      const cobertura = t?.sem_cobertura?.length ? ` Sem teste associado para ${t.sem_cobertura.length} alteração(ões).` : '';
      const mensagem = !t ? (r?.mensagem || 'Não consegui iniciar os testes.')
        : !t.revisao_atual ? 'O resultado é de uma revisão anterior.'
        : r.estado === 'concluido' ? `Passou: ${t.arquivos.length} arquivo(s) de teste selecionado(s).${cobertura}`
        : (t.primeira_falha || `Teste ${r.estado}.`);
      if (button.isConnected) {
        button.parentElement.querySelector('.teste-focado-resultado')?.remove();
        const status = document.createElement('small');
        status.className = 'teste-focado-resultado';
        status.setAttribute('role', 'status');
        status.textContent = mensagem;
        button.after(status);
      }
    } catch (_) {
      toast('Perdi a conexão com o teste; confira a sessão antes de repetir.', 'erro');
    } finally {
      button.disabled = false; button.textContent = 'Testar esta mudança';
    }
  };
  return button;
}

function emilyRespostaFinal(texto, fontes = []) {
  digitando(false);
  _recolherAtividade();
  _tagVozPendente = '';
  const t = textoVisivelSemTagsDeVoz(texto);
  if (!t) return;
  // Só reutiliza a bolha aberta DESTE turno. Procurar "a última da Emily"
  // sobrescrevia a resposta anterior quando o turno teve apenas notas/processo.
  let bolha = ESTADO.emilyAberta || ESTADO.emilyBolhaDoTurno;
  if (!bolha || !bolha.isConnected) bolha = null;
  const corpo = bolha && bolha.querySelector('.msg-corpo');
  if (corpo) {
    bolha.parentElement.appendChild(bolha);
    _apresentarTexto(corpo, t);
  }
  else { bolha = novaMsg('emily', ''); _apresentarTexto(bolha?.querySelector('.msg-corpo'),t); }
  fontesDaResposta(bolha, fontes);
  if (ESTADO.acoesFimTarefa?.length) {
    const actions = document.createElement('div'); actions.className = 'task-result-actions';
    ESTADO.acoesFimTarefa.forEach(button => actions.appendChild(button));
    bolha.appendChild(actions); ESTADO.acoesFimTarefa = [];
  }
  if (bolha && /^[a-f0-9]{32}$/.test(ESTADO.sessaoTesteFocado || '') && !ESTADO.remoto) {
    const barra = document.createElement('div'); barra.className = 'task-result-actions';
    barra.appendChild(_botaoTestarMudanca(ESTADO.sessaoTesteFocado));
    bolha.appendChild(barra);
  }
  digitando(false);
  ESTADO.respostaFinalTexto = t;
  // Depois do texto final, nenhum status atrasado do TTS pode reabrir esta
  // bolha e colar outra frase nela. O próximo turno começa com estado limpo.
  if (bolha) bolha.classList.remove('escrevendo');
  ESTADO.emilyAberta = null;
  ESTADO.emilyBolhaDoTurno = null;
  ESTADO.ditoNoCartao = '';
  ESTADO.textoStream = '';   // streaming do turno encerrado: não vaza pro próximo
  ESTADO.vozPrefixoFiel = false;
  ESTADO.falasProcesso = [];
  rolarSePerto();
}

/* Espera de resposta: mesma linha animada das atividades, mas sem histórico
   nem etapas de ferramenta. O intervalo pertence só a este indicador. */
const _FRASES_ESPERA = ['Pensando', 'Calculando', 'Processando', 'Organizando as ideias'];
let _timerEspera = null;
let _fraseEspera = 0;
function digitando(ligado) {
  const existente = $('#digitando');
  if (!ligado) {
    if (_timerEspera !== null) { clearInterval(_timerEspera); _timerEspera = null; }
    existente?.remove();
    return;
  }
  if (existente || ESTADO.tela !== 'chat') return;
  const alvo = $('#fluxo-in');
  if (!alvo) return;
  const el = document.createElement('div');
  el.id = 'digitando';
  el.className = 'progresso trabalhando indicador-espera';
  el.setAttribute('role', 'status');
  el.innerHTML = `<div class="progresso-topo"><span class="progresso-historico">` +
    `<span class="progresso-icone-simbolo" aria-hidden="true">${svg(ICO.cubo, 'ico')}</span>` +
    `<span class="progresso-rot"></span></span></div>`;
  _fraseEspera = Math.floor(Math.random() * _FRASES_ESPERA.length);
  const rotulo = el.querySelector('.progresso-rot');
  rotulo.textContent = _FRASES_ESPERA[_fraseEspera];
  alvo.appendChild(el);
  _timerEspera = setInterval(() => {
    if (!el.isConnected) { digitando(false); return; }
    _fraseEspera = (_fraseEspera + 1) % _FRASES_ESPERA.length;
    rotulo.textContent = _FRASES_ESPERA[_fraseEspera];
  }, 2600);
  rolarSePerto();
}

/* ── Atividade das ferramentas ────────────────────────────────────
   A frase acompanha o evento atual. A seta revela ações e comentários
   em ordem cronológica, com entrada e resultado de cada ferramenta. */

// Nome bonito + ícone pra cada ferramenta que a Emily usa. O nome cru que
// chega do Python (ex: "analisar_disco") vira algo legível ("Analisando
// disco") com um ícone que combina. Cai no fallback genérico se não achar.
const _NOME_BONITO = {
  apelidar_membro_discord:  { rotulo: 'Trocando o apelido de um membro', ico: ICO.pessoa },
  atribuir_cargo_discord:   { rotulo: 'Dando um cargo no Discord',    ico: ICO.pessoa },
  banir_membro_discord:     { rotulo: 'Banindo um membro',            ico: ICO.pessoa },
  desbanir_membro_discord:  { rotulo: 'Desbanindo um membro',         ico: ICO.pessoa },
  castigar_membro_discord:  { rotulo: 'Aplicando castigo a um membro', ico: ICO.pessoa },
  liberar_castigo_discord:  { rotulo: 'Liberando o castigo',          ico: ICO.pessoa },
  expulsar_membro_discord:  { rotulo: 'Expulsando um membro',         ico: ICO.pessoa },
  reordenar_cargo_discord:  { rotulo: 'Reordenando cargos',           ico: ICO.pessoa },
  clonar_canal_discord:     { rotulo: 'Clonando um canal',            ico: ICO.chat },
  fixar_mensagem_discord:   { rotulo: 'Fixando uma mensagem',         ico: ICO.chat },
  mandar_painel_discord:    { rotulo: 'Montando um painel no Discord', ico: ICO.chat },
  publicar_regras_discord:  { rotulo: 'Publicando as regras',         ico: ICO.chat },
  marcar_lembrete_discord:  { rotulo: 'Marcando um lembrete',         ico: ICO.sino },
  desfazer_acao_discord:    { rotulo: 'Desfazendo a ação no Discord', ico: ICO.refazer },
  info_servidor_discord:    { rotulo: 'Vendo o servidor',             ico: ICO.info },
  meu_estado_discord:       { rotulo: 'Vendo meu estado no Discord',  ico: ICO.info },
  o_que_notei_no_servidor_discord: { rotulo: 'Lembrando o que notei no servidor', ico: ICO.cerebro },
  o_que_sei_do_membro_discord:     { rotulo: 'Lembrando o que sei do membro',     ico: ICO.cerebro },
  quem_sumiu_discord:       { rotulo: 'Vendo quem sumiu do servidor', ico: ICO.lupa },
  buscar_no_projeto:        { rotulo: 'Buscando no projeto',          ico: ICO.olho },
  ler_arquivos:             { rotulo: 'Lendo arquivos do projeto',   ico: ICO.codigo },
  inspecionar_projeto:      { rotulo: 'Inspecionando o projeto',      ico: ICO.pasta },
  programacao_finalizar_emily: { rotulo: 'Validando a atualização da Emily', ico: ICO.check },
  contexto_ler_mensagem:    { rotulo: 'Consultando contexto',         ico: ICO.cerebro },
  comando_do_pc:            { rotulo: 'Rodando um comando no PC',     ico: ICO.terminal },
  trocar_monitor:           { rotulo: 'Trocando de monitor',          ico: ICO.monitor },
  controlar_luz:            { rotulo: 'Mexendo na luz',                 ico: ICO.lampada },
  controlar_tomada:         { rotulo: 'Mexendo na tomada',              ico: ICO.tomada },
  casa_estado:              { rotulo: 'Olhando a lâmpada e a tomada',   ico: ICO.lampada },
  agendar_casa:             { rotulo: 'Mexendo na agenda da casa',      ico: ICO.lampada },
  contexto_recuperar:       { rotulo: 'Consultando contexto',         ico: ICO.cerebro },
  compactacao_contexto:    { rotulo: 'Otimizando a conversa',        ico: ICO.arquivo || ICO.cubo },
  desfazer_ultima_acao:     { rotulo: 'Desfazendo a última ação',       ico: ICO.refazer },
  definir_modo:             { rotulo: 'Trocando o modo',                ico: ICO.engrenagem },
  modo_bastidor:            { rotulo: 'Ajustando o modo bastidor',      ico: ICO.engrenagem },
  maximizar_app:            { rotulo: 'Maximizando a janela',           ico: ICO.monitor },
  minimizar_app:            { rotulo: 'Minimizando a janela',           ico: ICO.monitor },
  perguntar_usuario_tarefa: { rotulo: 'Pedindo uma resposta',          ico: ICO.chat },
  regras_do_servidor:       { rotulo: 'Lendo as regras do servidor',    ico: ICO.chat },
  estado_da_escuta_de_call: { rotulo: 'Vendo a escuta da call',         ico: ICO.voz },
  o_que_ouvi_na_call:       { rotulo: 'Lembrando o que ouvi na call',   ico: ICO.voz },
  ficar_quieta_na_call:     { rotulo: 'Ficando quieta na call',         ico: ICO.mudo },
  voltar_a_falar_na_call:   { rotulo: 'Voltando a falar na call',       ico: ICO.voz },
  programacao_ambiente:     { rotulo: 'Conferindo o ambiente de código', ico: ICO.codigo },
  programacao_atualizar:    { rotulo: 'Atualizando a cópia de trabalho', ico: ICO.codigo },
  programacao_comparar:     { rotulo: 'Comparando as mudanças',         ico: ICO.codigo },
  programacao_previa:       { rotulo: 'Montando a prévia',              ico: ICO.codigo },
  programacao_resolver:     { rotulo: 'Resolvendo conflitos do código', ico: ICO.codigo },
  programacao_publicar: { rotulo: "Publicando atualização", ico: ICO.globo },
  'programacao_android': { rotulo: 'Testando Android pelo USB', ico: ICO.monitor },
  'programacao_ver_imagem': { rotulo: 'Conferindo interface', ico: ICO.monitor },
  'programacao_iniciar': { rotulo: "Preparando ambiente de programação", ico: ICO.codigo },
  'programacao_listar': { rotulo: "Recuperando trabalhos de programação", ico: ICO.pasta },
  'programacao_arquivos': { rotulo: "Consultando arquivos do projeto", ico: ICO.pasta },
  'programacao_ler': { rotulo: "Lendo código", ico: ICO.codigo },
  'programacao_buscar': { rotulo: "Buscando no projeto", ico: ICO.lupa },
  'programacao_editar': { rotulo: "Editando código", ico: ICO.lapis },
  'programacao_criar': { rotulo: "Criando arquivo", ico: ICO.lapis },
  'programacao_executar': { rotulo: "Executando no ambiente de testes", ico: ICO.terminal },
  'programacao_testar_mudanca': { rotulo: 'Rodando testes focados', ico: ICO.terminal },
  'programacao_replay': { rotulo: 'Reproduzindo na prévia', ico: ICO.codigo },
  'programacao_simular': { rotulo: 'Simulando sem efeitos reais', ico: ICO.codigo },
  'programacao_status': { rotulo: "Conferindo execução", ico: ICO.teste },
  'programacao_cancelar': { rotulo: "Encerrando processo de teste", ico: ICO.x },
  'programacao_diff': { rotulo: "Revisando alterações", ico: ICO.codigo },
  'programacao_aplicar': { rotulo: "Aplicando código testado", ico: ICO.check },
  'programacao_desfazer': { rotulo: "Restaurando código", ico: ICO.lapis },
  'programacao_comentar': { rotulo: "Atualizando progresso", ico: ICO.codigo },
  'programacao_diario': { rotulo: "Consultando o diário da tarefa", ico: ICO.codigo },
  'programacao_historico': { rotulo: "Consultando o histórico de mudanças", ico: ICO.codigo },
  'programacao_rascunho': { rotulo: "Usando o rascunho de código", ico: ICO.codigo },
  'programacao_adb_sem_fio': { rotulo: "Conectando ao celular por Wi-Fi", ico: ICO.codigo },

  // ── Arquivos e pastas ──
  'abrir_pasta':        { rotulo: 'Abrindo pasta',         ico: ICO.pasta },
  'abrir_arquivo':      { rotulo: 'Abrindo arquivo',       ico: ICO.pasta },
  'abrir_app':          { rotulo: 'Abrindo aplicativo',    ico: ICO.monitor },
  'xadrez_abrir':       { rotulo: 'Abrindo xadrez com a Emily', ico: ICO.jogo },
  estado_agente_visual:     { rotulo: 'Conferindo o agente visual',     ico: ICO.robo },
  parar_agente_visual:      { rotulo: 'Parando o agente visual',        ico: ICO.robo },
  formularios_em_massa:     { rotulo: 'Preenchendo formulários em lote', ico: ICO.lapis },
  lore_genshin:             { rotulo: 'Consultando a lore de Genshin',  ico: ICO.jogo },
  novidades:                { rotulo: 'Vendo as novidades',             ico: ICO.sino },
  programacao_caixa_de_areia: { rotulo: 'Rodando na caixa de areia',    ico: ICO.escudo },
  rotina_vitor:             { rotulo: 'Olhando a rotina do Vitor',      ico: ICO.pessoa },
  sessao_longa_iniciar:     { rotulo: 'Começando a sessão longa',       ico: ICO.raio },
  sessao_longa_registrar:   { rotulo: 'Anotando a rodada',              ico: ICO.alfinete },
  sessao_longa_encerrar:    { rotulo: 'Encerrando a sessão longa',      ico: ICO.check },
  sessao_longa_retomar:     { rotulo: 'Retomando a sessão longa',       ico: ICO.volta },
  ver_imagem_arquivo:       { rotulo: 'Olhando uma imagem',             ico: ICO.olho },
  falar_na_tv:              { rotulo: 'Falando pela TV',                ico: ICO.tv },
  midia_tv:                 { rotulo: 'Mexendo na mídia da TV',         ico: ICO.tv },
  mostrar_na_tv:            { rotulo: 'Mostrando na TV',                ico: ICO.tv },
  ouvir_pela_tv:            { rotulo: 'Ouvindo pela TV',                ico: ICO.tv },
  protetor_tela_tv:         { rotulo: 'Mexendo no protetor da TV',      ico: ICO.tv },
  tela_tv:                  { rotulo: 'Olhando a tela da TV',           ico: ICO.tv },
  pedir_permissoes_chat:    { rotulo: 'Pedindo permissões pra tarefa',  ico: ICO.escudo },
  verificar_seguranca_site: { rotulo: 'Checando se o site é seguro',    ico: ICO.escudo },
  'abrir_jogo':         { rotulo: 'Abrindo jogo',           ico: ICO.jogo },
  'fechar_app':         { rotulo: 'Fechando aplicativo',   ico: ICO.monitor },
  'procurar_no_pc':     { rotulo: 'Procurando no PC',      ico: ICO.lupa },
  'criar_pasta':        { rotulo: 'Criando pasta',         ico: ICO.pasta },
  'criar_arquivo_txt':  { rotulo: 'Criando arquivo de texto', ico: ICO.pasta },
  'mover_arquivo':      { rotulo: 'Movendo arquivo',       ico: ICO.pasta },
  'copiar_arquivo':     { rotulo: 'Copiando arquivo',      ico: ICO.pasta },
  'renomear_arquivo':  { rotulo: 'Renomeando arquivo',    ico: ICO.pasta },
  'deletar_arquivo':   { rotulo: 'Apagando arquivo',      ico: ICO.lixo },
  'abrir_site':         { rotulo: 'Abrindo site',          ico: ICO.globo },
  'navegar_para':       { rotulo: 'Navegando até',         ico: ICO.globo },
  'organizar_downloads':{ rotulo: 'Organizando downloads', ico: ICO.pasta },
  // ── Disco e sistema ──
  'analisar_disco':     { rotulo: 'Analisando disco',      ico: ICO.disco },
  'limpar_disco':       { rotulo: 'Limpando disco',        ico: ICO.disco },
  'executar_terminal': { rotulo: 'Executando comando',   ico: ICO.tecla },
  'cancelar_terminal': { rotulo: 'Cancelando comando',   ico: ICO.tecla },
  'ver_sistema':        { rotulo: 'Vendo o sistema',       ico: ICO.monitor },
  // ── Música ──
  'tocar_musica':       { rotulo: 'Tocando música',        ico: ICO.musica },
  'player_tocar':       { rotulo: 'Tocando no player',     ico: ICO.musica },
  'controle_musica':    { rotulo: 'Mexendo na música',     ico: ICO.musica },
  // ── Pesquisa e internet ──
  'pesquisar_internet': { rotulo: 'Pesquisando na internet', ico: ICO.lupa },
  'pesquisar':          { rotulo: 'Pesquisando',           ico: ICO.lupa },
  'ler_pagina_navegador': { rotulo: 'Lendo página',       ico: ICO.globo },
  'navegador_interno_abrir': { rotulo: 'Abrindo no navegador da Emily', ico: ICO.globo },
  'navegador_interno_ler': { rotulo: 'Lendo o navegador da Emily', ico: ICO.globo },
  'navegador_interno_ver': { rotulo: 'Olhando o navegador da Emily', ico: ICO.olho },
  'navegador_interno_interagir': { rotulo: 'Usando o navegador da Emily', ico: ICO.globo },
  'baixar_midia_da_aba': { rotulo: 'Baixando mídia',      ico: ICO.globo },
  'listar_abas_navegador': { rotulo: 'Vendo abas do navegador', ico: ICO.globo },
  // ── Tela e visão ──
  'capturar_tela':      { rotulo: 'Olhando a tela',        ico: ICO.monitor },
  'ver_tela':           { rotulo: 'Olhando a tela',        ico: ICO.monitor },
  'traduzir_tela':      { rotulo: 'Traduzindo a tela',    ico: ICO.olho },
  'executar_na_tela':   { rotulo: 'Usando a tela',         ico: ICO.olho },
  // ── Memória ──
  'guardar_fato':       { rotulo: 'Guardando na memória',  ico: ICO.cerebro },
  'lembrar_fatos':      { rotulo: 'Consultando a memória', ico: ICO.cerebro },
  'esquecer_fato':      { rotulo: 'Atualizando a memória', ico: ICO.cerebro },
  'mandar_mensagem_discord': { rotulo: 'Enviando mensagem no Discord', ico: ICO.chat },
  'mandar_dm_discord': { rotulo: 'Enviando mensagem no Discord', ico: ICO.chat },
  'ler_chat_discord':  { rotulo: 'Lendo conversa no Discord', ico: ICO.chat },
  'ver_canais_discord': { rotulo: 'Vendo canais do Discord', ico: ICO.chat },
  'compartilhar_tela_pc_tv': { rotulo: 'Compartilhando tela na TV', ico: ICO.monitor },
  'ver_tvs':            { rotulo: 'Procurando TVs',         ico: ICO.tv },
  'conectar_tv':        { rotulo: 'Conectando à TV',        ico: ICO.tv },
  'comando_tv':         { rotulo: 'Controlando a TV',       ico: ICO.tv },
  'abrir_app_tv':       { rotulo: 'Abrindo aplicativo na TV', ico: ICO.tv },
  'status_da_tv':       { rotulo: 'Verificando a TV',       ico: ICO.tv },
  'buscar_na_tv':       { rotulo: 'Buscando na TV',         ico: ICO.tv },
  'apps_instalados_tv': { rotulo: 'Vendo aplicativos da TV', ico: ICO.tv },
  'nuvem_buscar':       { rotulo: 'Buscando na nuvem',     ico: ICO.nuvem },
  'nuvem_guardar_arquivo': { rotulo: 'Salvando na nuvem', ico: ICO.nuvem },
  'nuvem_listar':       { rotulo: 'Vendo arquivos na nuvem', ico: ICO.nuvem },
  'nuvem_status':       { rotulo: 'Verificando o disco de arquivos', ico: ICO.nuvem },
  'oracle_status':      { rotulo: 'Verificando a Oracle',  ico: ICO.nuvem },
  'oracle_logs':        { rotulo: 'Lendo logs da Oracle',  ico: ICO.nuvem },
  'oracle_eventos_android': { rotulo: 'Lendo eventos do celular', ico: ICO.nuvem },
  'oracle_reiniciar':   { rotulo: 'Reiniciando serviço na Oracle', ico: ICO.nuvem },
  'hora_atual':         { rotulo: 'Consultando a hora',    ico: ICO.cubo },
  'assistir_tela':      { rotulo: 'Acompanhando a tela',  ico: ICO.olho },
  'player_volume':      { rotulo: 'Ajustando o volume',   ico: ICO.musica },
  'player_proxima':     { rotulo: 'Mudando de música',    ico: ICO.musica },
  'player_anterior':    { rotulo: 'Voltando a música',    ico: ICO.musica },
  'playlist_criar':     { rotulo: 'Criando playlist',     ico: ICO.musica },
  'code_git_status':    { rotulo: 'Verificando alterações no código', ico: ICO.tecla },
  'code_git_diff':      { rotulo: 'Comparando alterações no código', ico: ICO.tecla },
  'code_git_log':       { rotulo: 'Lendo histórico do código', ico: ICO.tecla },
  'code_git_commit':    { rotulo: 'Salvando alterações no código', ico: ICO.tecla },
  // ── GitHub ──
  'github_listar_repos':      { rotulo: 'Vendo repositórios', ico: ICO_GITHUB },
  'github_criar_repo':        { rotulo: 'Criando repositório', ico: ICO_GITHUB },
  'github_apagar_repo':       { rotulo: 'Apagando repositório', ico: ICO_GITHUB },
  'github_ler_arquivo':       { rotulo: 'Lendo arquivo',        ico: ICO_GITHUB },
  'github_escrever_arquivo':  { rotulo: 'Salvando arquivo',     ico: ICO_GITHUB },
  'github_apagar_arquivo':    { rotulo: 'Apagando arquivo',     ico: ICO_GITHUB },
  'github_criar_pr':          { rotulo: 'Abrindo pull request', ico: ICO_GITHUB },
  'github_criar_issue':       { rotulo: 'Abrindo issue',        ico: ICO_GITHUB },
  'abrir_ferramentas':        { rotulo: 'Preparando ferramentas', ico: ICO.cubo },
  'buscar_ferramentas':       { rotulo: 'Procurando ferramentas', ico: ICO.cubo },
  'processo_ler':             { rotulo: 'Acompanhando o comando', ico: ICO.terminal },
  'ler_arquivo':              { rotulo: 'Lendo o arquivo', ico: ICO.pasta },
  'editar_arquivo':           { rotulo: 'Editando o arquivo', ico: ICO.lapis },
  'aplicar_patch':            { rotulo: 'Aplicando mudanças', ico: ICO.lapis },
  'atualizar_plano':          { rotulo: 'Atualizando o plano', ico: ICO.check },
  'revisar_mudancas':         { rotulo: 'Revisando as mudanças', ico: ICO.olho },
  'restaurar_ponto':          { rotulo: 'Restaurando o projeto', ico: ICO.refazer },
  'processos_listar':         { rotulo: 'Vendo os comandos', ico: ICO.terminal },
  // ── Imagem ──
  'criar_imagem':       { rotulo: 'Gerando imagem',        ico: ICO.paleta },
};

function _nomeBonito(nome) {
  if (!nome) return { rotulo: 'Preparando ação', ico: ICO.cubo };
  const m = _NOME_BONITO[nome];
  if (m) return m;
  const partes = String(nome).toLowerCase().split('_').filter(Boolean);
  const prefixo = ['github', 'nuvem', 'code', 'player', 'playlist'].includes(partes[0]) ? partes.shift() : '';
  const verbos = {
    abrir: 'Abrindo', fechar: 'Fechando', listar: 'Listando', ver: 'Verificando',
    pesquisar: 'Pesquisando', buscar: 'Buscando', procurar: 'Procurando',
    criar: 'Criando', copiar: 'Copiando', mover: 'Movendo', renomear: 'Renomeando',
    deletar: 'Apagando', apagar: 'Apagando', extrair: 'Extraindo',
    analisar: 'Analisando', limpar: 'Limpando', executar: 'Executando',
    instalar: 'Instalando', guardar: 'Guardando', esquecer: 'Atualizando',
    lembrar: 'Consultando', ler: 'Lendo', preencher: 'Preenchendo',
    submeter: 'Enviando', baixar: 'Baixando', compartilhar: 'Compartilhando',
    conectar: 'Conectando', configurar: 'Configurando', cancelar: 'Cancelando',
    salvar: 'Salvando', tocar: 'Tocando', status: 'Verificando',
    enviar: 'Enviando', responder: 'Respondendo', traduzir: 'Traduzindo',
    sincronizar: 'Sincronizando', restaurar: 'Restaurando', favoritar: 'Favoritando',
    exportar: 'Exportando', revogar: 'Revogando', descobrir: 'Descobrindo',
    achar: 'Procurando', editar: 'Editando', escrever: 'Escrevendo',
    revisar: 'Revisando', mudar: 'Mudando', perguntar: 'Perguntando',
    encerrar: 'Encerrando', rodar: 'Executando', mesclar: 'Mesclando',
    comentar: 'Comentando', pausar: 'Pausando', adicionar: 'Adicionando',
    remover: 'Removendo', excluir: 'Excluindo', transferir: 'Transferindo',
    monitorar: 'Monitorando', gerar: 'Gerando', organizar: 'Organizando',
    parar: 'Parando', maximizar: 'Maximizando', minimizar: 'Minimizando',
    definir: 'Definindo', assistir: 'Acompanhando',
  };
  const verbo = partes.shift() || 'Usando';
  const resto = partes.join(' ')
    .replace(/\bmidia\b/g, 'mídia').replace(/\bpagina\b/g, 'página')
    .replace(/\bvideo\b/g, 'vídeo').replace(/\bmusica\b/g, 'música')
    .replace(/\bmemoria\b/g, 'memória').replace(/\btv\b/g, 'TV')
    .replace(/\bpc\b/g, 'PC').replace(/\bpr\b/g, 'PR')
    .replace(/\bdm\b/g, 'DM').replace(/\burl\b/g, 'URL');
  let rotulo = `${verbos[verbo] || verbo.charAt(0).toUpperCase() + verbo.slice(1)}${resto ? ` ${resto}` : ''}`;
  if (prefixo === 'github') rotulo += ' no GitHub';
  if (prefixo === 'nuvem') rotulo += ' na nuvem';
  if (prefixo === 'code') rotulo += ' no código';
  if (prefixo === 'player') rotulo += ' no player';
  if (prefixo === 'playlist') rotulo += ' na playlist';
  const n = String(nome).toLowerCase();
  const ico = prefixo === 'github' ? ICO_GITHUB
    : prefixo === 'nuvem' ? ICO.nuvem
    : prefixo === 'code' ? ICO.tecla
    : prefixo === 'player' || prefixo === 'playlist' ? ICO.musica
    : /imagem|foto/.test(n) ? ICO.paleta
    : /jogo|_mc$|modpack/.test(n) ? ICO.jogo
    : /tv|televisao/.test(n) ? ICO.tv
    : /discord|mensagem|chat|dm/.test(n) ? ICO.chat
    : /musica|player|playlist|audio|volume|midia/.test(n) ? ICO.musica
    : /tela|monitor|visao/.test(n) ? ICO.olho
    : /memoria|fato/.test(n) ? ICO.cerebro
    : /terminal|comando|script|javascript/.test(n) ? ICO.tecla
    : /arquivo|pasta|download|disco|backup/.test(n) ? ICO.pasta
    : /pesquis|busca|procur/.test(n) ? ICO.lupa
    : /site|pagina|aba|navegador|web|link/.test(n) ? ICO.globo
    : ICO.cubo;
  return { rotulo, ico };
}

function _detalheArgumentos(args) {
  if (!args || typeof args !== 'object') return '';
  const limpos = Object.entries(args)
    .filter(([, valor]) => valor !== '' && valor !== null && valor !== undefined)
    .slice(0, 8);
  if (!limpos.length) return '';
  return limpos.map(([chave, valor]) => {
    const texto = typeof valor === 'object' ? JSON.stringify(valor) : String(valor);
    return `<div class="passo-arg"><span>${esc(chave.replace(/_/g, ' '))}</span><code>${esc(texto.slice(0, 180))}</code></div>`;
  }).join('');
}

function _contextoFerramenta(args) {
  if (!args || typeof args !== 'object') return '';
  for (const chave of ['consulta', 'query', 'termo', 'pergunta', 'busca', 'prompt',
                       'site', 'url', 'endereco', 'nome_app', 'app', 'aplicativo',
                       'arquivo', 'pasta', 'caminho', 'nome', 'comando']) {
    const valor = args[chave];
    if (typeof valor !== 'string') continue;
    const texto = valor.replace(/\s+/g, ' ').trim();
    if (texto) return texto.slice(0, 100);
  }
  return '';
}

const _ACAO_CONCLUIDA = {
  abrir_site: 'Abriu site', abrir_pasta: 'Abriu pasta', abrir_arquivo: 'Abriu arquivo',
  navegador_interno_abrir: 'Abriu página no navegador da Emily',
  navegador_interno_interagir: 'Interagiu com a página',
  navegador_interno_ler: 'Leu a página', navegador_interno_ver: 'Viu a página',
  abrir_app: 'Abriu aplicativo', criar_pasta: 'Criou pasta',
  criar_arquivo_txt: 'Criou arquivo de texto', executar_terminal: 'Executou comando',
};

function _resumoResultadoFerramenta(nome, ok) {
  const acao = ok ? (_ACAO_CONCLUIDA[nome] || _nomeBonito(nome).rotulo)
    : `${_nomeBonito(nome).rotulo} · não concluído`;
  return acao;
}

function _tempoProgresso(inicio) {
  const segundos = Math.max(0, Math.round((Date.now() - Number(inicio || Date.now())) / 1000));
  if (segundos < 1) return 'menos de 1 s';
  if (segundos < 60) return `${segundos} s`;
  return `${Math.floor(segundos / 60)} min ${segundos % 60} s`;
}

/* Duração compacta para o relógio do turno e o resumo final: 8s, 1m 20s, 1h 5m. */
function _duracaoCurta(ms) {
  const s = Math.max(0, Math.floor(Number(ms || 0) / 1000));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m${s % 60 ? ` ${s % 60}s` : ''}`;
  const m = Math.floor((s % 3600) / 60);
  return `${Math.floor(s / 3600)}h${m ? ` ${m}m` : ''}`;
}

/* Etapas de código e pesquisa ganham rótulo "verbo + alvo": presente
   enquanto rodam ("Lendo app.js"), passado quando terminam ("Leu app.js").
   As demais ferramentas mantêm o nome amigável de _nomeBonito. */
const _PASSOS_DE_CODIGO = {
  ler_arquivo:          { v: ['Lendo', 'Leu'], alvo: 'arquivo', conta: 'arquivo', explora: true, padrao: 'um arquivo' },
  ler_arquivos:         { v: ['Lendo', 'Leu'], alvo: 'arquivo', conta: 'arquivo', explora: true, padrao: 'arquivos' },
  programacao_ler:      { v: ['Lendo', 'Leu'], alvo: 'arquivo', conta: 'arquivo', explora: true, padrao: 'código' },
  code_ler_arquivo:     { v: ['Lendo', 'Leu'], alvo: 'arquivo', conta: 'arquivo', explora: true, padrao: 'um arquivo' },
  github_ler_arquivo:   { v: ['Lendo', 'Leu'], alvo: 'arquivo', conta: 'arquivo', padrao: 'um arquivo do GitHub' },
  buscar_no_projeto:    { v: ['Buscando', 'Buscou'], alvo: 'busca', conta: 'busca', explora: true, padrao: 'no projeto' },
  programacao_buscar:   { v: ['Buscando', 'Buscou'], alvo: 'busca', conta: 'busca', explora: true, padrao: 'no projeto' },
  code_buscar:          { v: ['Buscando', 'Buscou'], alvo: 'busca', conta: 'busca', explora: true, padrao: 'no projeto' },
  inspecionar_projeto:  { v: ['Explorando', 'Explorou'], alvo: 'pasta', conta: 'pasta', explora: true, padrao: 'o projeto' },
  programacao_arquivos: { v: ['Listando', 'Listou'], alvo: 'pasta', conta: 'pasta', explora: true, padrao: 'os arquivos do projeto' },
  editar_arquivo:       { v: ['Editando', 'Editou'], alvo: 'arquivo', conta: 'edicao', padrao: 'um arquivo' },
  programacao_editar:   { v: ['Editando', 'Editou'], alvo: 'arquivo', conta: 'edicao', padrao: 'código' },
  code_editar_arquivo:  { v: ['Editando', 'Editou'], alvo: 'arquivo', conta: 'edicao', padrao: 'um arquivo' },
  aplicar_patch:        { v: ['Editando', 'Editou'], alvo: 'patch', conta: 'edicao', padrao: 'arquivos' },
  programacao_criar:    { v: ['Criando', 'Criou'], alvo: 'arquivo', conta: 'edicao', padrao: 'um arquivo' },
  code_criar_arquivo:   { v: ['Criando', 'Criou'], alvo: 'arquivo', conta: 'edicao', padrao: 'um arquivo' },
  executar_terminal:    { v: ['Rodando', 'Rodou'], alvo: 'comando', conta: 'comando', padrao: 'um comando' },
  programacao_executar: { v: ['Rodando', 'Rodou'], alvo: 'comando', conta: 'comando', padrao: 'um comando' },
  code_executar_terminal: { v: ['Rodando', 'Rodou'], alvo: 'comando', conta: 'comando', padrao: 'um comando' },
  processo_ler:         { v: ['Acompanhando', 'Acompanhou'], conta: 'comando', padrao: 'o comando' },
  programacao_testar_mudanca: { v: ['Testando', 'Testou'], alvo: 'arquivo', padrao: 'a mudança' },
  revisar_mudancas:     { v: ['Revisando', 'Revisou'], padrao: 'as alterações' },
  programacao_diff:     { v: ['Revisando', 'Revisou'], padrao: 'as alterações' },
  code_git_diff:        { v: ['Revisando', 'Revisou'], padrao: 'as alterações' },
  pesquisar_internet:   { v: ['Pesquisando', 'Pesquisou'], alvo: 'busca', simples: true, padrao: 'na internet' },
  buscar_na_web:        { v: ['Pesquisando', 'Pesquisou'], alvo: 'busca', simples: true, padrao: 'na internet' },
  navegador_interno_abrir: { v: ['Abrindo', 'Abriu'], alvo: 'site', simples: true, padrao: 'uma página' },
  navegador_interno_ler:   { v: ['Lendo', 'Leu'], padrao: 'a página' },
};

function _nomeCurtoArquivo(caminho) {
  const limpo = String(caminho || '').trim().replace(/[\\/]+$/, '');
  return limpo.split(/[\\/]/).pop() || limpo;
}

function _alvoDeArquivos(lista) {
  const todos = [...new Set(lista.filter(x => typeof x === 'string' && x.trim()).map(x => x.trim()))];
  if (!todos.length) return null;
  return { alvo: _nomeCurtoArquivo(todos[0]) + (todos.length > 1 ? ` +${todos.length - 1}` : ''),
           titulo: todos.join('\n'), chaves: todos };
}

function _alvoPasso(nome, args) {
  const def = _PASSOS_DE_CODIGO[nome];
  const a = args && typeof args === 'object' ? args : {};
  if (!def?.alvo) return null;
  const texto = (...valores) => valores.find(v => typeof v === 'string' && v.trim())?.replace(/\s+/g, ' ').trim() || '';
  if (def.alvo === 'arquivo') {
    const unico = texto(a.caminho, a.arquivo);
    if (unico) return _alvoDeArquivos([unico]);
    if (Array.isArray(a.trechos)) return _alvoDeArquivos(a.trechos.map(t => t?.caminho));
    if (Array.isArray(a.arquivos)) return _alvoDeArquivos(a.arquivos);
    return null;
  }
  if (def.alvo === 'patch') {
    const nomes = [...String(a.patch || '').matchAll(/^\*\*\* (?:Update|Add|Delete) File: (.+)$|^\+\+\+ (?:b\/)?(.+)$/gm)]
      .map(m => (m[1] || m[2] || '').trim()).filter(n => n && n !== '/dev/null');
    return _alvoDeArquivos(nomes);
  }
  if (def.alvo === 'busca') {
    const t = texto(a.texto, a.padrao, a.consulta, a.termo, a.query);
    return t ? { alvo: t.length > 60 ? `${t.slice(0, 59)}…` : t, titulo: t, chaves: [t] } : null;
  }
  if (def.alvo === 'comando') {
    const c = texto(a.comando);
    return c ? { alvo: c.length > 70 ? `${c.slice(0, 69)}…` : c, titulo: c } : null;
  }
  if (def.alvo === 'pasta') {
    const p = texto(a.caminho, a.pasta);
    return p ? { alvo: _nomeCurtoArquivo(p), titulo: p, chaves: [p] } : null;
  }
  if (def.alvo === 'site') {
    const endereco = texto(a.endereco, a.url);
    if (!endereco) return null;
    try { return { alvo: new URL(endereco).hostname.replace(/^www\./, ''), titulo: endereco }; }
    catch { return { alvo: endereco.slice(0, 60), titulo: endereco }; }
  }
  return null;
}

function _rotuloPasso(nome, args, estado) {
  const def = _PASSOS_DE_CODIGO[nome];
  if (!def) {
    const base = estado === 'feito' ? (_ACAO_CONCLUIDA[nome] || _nomeBonito(nome).rotulo) : _nomeBonito(nome).rotulo;
    const ctx = _contextoFerramenta(args);
    const texto = base + (ctx ? ` · ${ctx}` : '');
    return { html: esc(texto), texto };
  }
  const verbo = def.v[estado === 'feito' ? 1 : 0];
  const alvo = _alvoPasso(nome, args);
  const html = `<b class="passo-verbo">${esc(verbo)}</b> ` + (alvo
    ? (def.simples ? `<span class="passo-alvo">${esc(alvo.alvo)}</span>` : `<code class="passo-alvo">${esc(alvo.alvo)}</code>`)
    : esc(def.padrao));
  return { html, texto: `${verbo} ${alvo ? alvo.alvo : def.padrao}`, titulo: alvo?.titulo || '' };
}

function _pintarRotuloPasso(el) {
  const rot = el?.querySelector?.('.passo-rot');
  if (!rot || !el.dataset?.nome) return;
  if (!rot.classList || el.classList?.contains?.('fala')) return;
  const estado = el.classList.contains('trabalhando') ? 'rodando'
    : el.dataset.interrompido === '1' ? 'interrompido' : 'feito';
  const r = _rotuloPasso(el.dataset.nome, el._args, estado);
  rot.innerHTML = r.html;
  rot.title = r.titulo || r.texto;
}

/* Comando e alterações aparecem como código ao abrir a etapa; o resto
   continua na lista de parâmetros. */
function _htmlDiff(linhas) {
  const limite = 80;
  const corpo = linhas.slice(0, limite).map(l => {
    const tipo = /^\+(?!\+\+ )/.test(l) ? 'add' : /^-(?!-- )/.test(l) ? 'del' : /^(@@|\*\*\*|\+\+\+ |--- )/.test(l) ? 'meta' : '';
    return `<span${tipo ? ` class="d-${tipo}"` : ''}>${esc(l)}</span>`;
  }).join('\n');
  const resto = linhas.length > limite ? `\n<span class="d-meta">… mais ${linhas.length - limite} linhas</span>` : '';
  return `<pre class="passo-codigo passo-diff">${corpo}${resto}</pre>`;
}

function _detalheRicoPasso(nome, args) {
  if (!args || typeof args !== 'object') return '';
  const def = _PASSOS_DE_CODIGO[nome];
  if (def?.alvo === 'comando' && typeof args.comando === 'string' && args.comando.trim()) {
    return `<div class="passo-detalhe-bloco passo-entrada"><span class="passo-det-tit">Comando</span>` +
      `<pre class="passo-codigo">$ ${esc(args.comando.trim().slice(0, 4000))}</pre></div>`;
  }
  let linhas = null;
  if (nome === 'aplicar_patch' && typeof args.patch === 'string' && args.patch.trim()) {
    linhas = args.patch.replace(/\r\n/g, '\n').replace(/\n+$/, '').split('\n')
      .filter(l => !/^\*\*\* (Begin|End) Patch/.test(l));
  } else if (nome === 'editar_arquivo' && typeof args.buscar === 'string') {
    const tira = t => String(t || '').replace(/\r\n/g, '\n').replace(/\n+$/, '').split('\n');
    linhas = [`*** ${String(args.caminho || '')}`.trim(), ...tira(args.buscar).map(l => `-${l}`),
      ...(String(args.substituir || '') ? tira(args.substituir).map(l => `+${l}`) : [])];
  }
  if (!linhas?.length) return '';
  return `<div class="passo-detalhe-bloco passo-entrada"><span class="passo-det-tit">Alterações</span>${_htmlDiff(linhas)}</div>`;
}

function _htmlResultadoPasso(nome, resultado) {
  const res = String(resultado || '').slice(0, 500);
  if (!res) return '';
  const codigo = _PASSOS_DE_CODIGO[nome]?.conta === 'comando' ? ' passo-res-codigo' : '';
  return `<div class="passo-detalhe-bloco passo-resultado"><span class="passo-det-tit">${codigo ? 'Saída' : 'Resultado'}</span>` +
    `<div class="passo-res${codigo}">${esc(res)}</div></div>`;
}

/* Linha recolhida de um grupo: contagem real do que foi feito, sem expor
   comandos (eles ficam no detalhe da etapa). */
function _resumoGrupo(etapas) {
  const unicos = {}, soltos = {};
  let segundos = 0;
  for (const e of etapas) {
    const tipo = _PASSOS_DE_CODIGO[e.dataset.nome]?.conta;
    if (!tipo) continue;
    const chaves = String(e.dataset.chaves || '').split('\n').filter(Boolean);
    if (chaves.length) chaves.forEach(c => (unicos[tipo] ||= new Set()).add(c));
    else soltos[tipo] = (soltos[tipo] || 0) + 1;
    if (tipo === 'comando' && Number(e.dataset.duracao) > 0) segundos += Number(e.dataset.duracao);
  }
  const n = tipo => (unicos[tipo]?.size || 0) + (soltos[tipo] || 0);
  const plural = (q, um, varios) => `${q} ${q === 1 ? um : varios}`;
  const partes = [];
  if (n('edicao')) {
    const nomes = [...(unicos.edicao || [])].map(_nomeCurtoArquivo);
    partes.push(!soltos.edicao && nomes.length <= 2 ? nomes.join(', ')
      : plural(n('edicao'), unicos.edicao ? 'arquivo' : 'edição', unicos.edicao ? 'arquivos' : 'edições'));
  }
  if (n('arquivo')) partes.push(plural(n('arquivo'), 'arquivo', 'arquivos'));
  if (n('pasta')) partes.push(plural(n('pasta'), 'pasta', 'pastas'));
  if (n('busca')) partes.push(plural(n('busca'), 'busca', 'buscas'));
  if (n('comando')) partes.push(plural(n('comando'), 'comando', 'comandos') +
    (segundos >= 1 ? ` · ${_duracaoCurta(segundos * 1000)}` : ''));
  if (!partes.length && etapas.length > 1) partes.push(`${etapas.length} ações`);
  return partes.join(' · ');
}

function _atualizarResumoProgresso(p) {
  if (!p) return;
  _atualizarGruposProgresso(p);
  const total = Number(p.dataset.total || 0);
  const concluidas = Number(p.dataset.concluidas || 0);
  const notas = Number(p.dataset.notas || 0);
  const atual = $$('.passo.trabalhando:not(.fala)', p).at(-1);
  const nota = $$('.passo.fala .passo-nota', p).at(-1);
  const controle = $('.progresso-historico', p);
  const frase = $('.progresso-rot', p);
  const icone = $('.progresso-icone-simbolo', p);
  if (controle) {
    const temHistorico = total + notas > 0;
    controle.disabled = !temHistorico;
    $('.progresso-seta', controle).hidden = !temHistorico;
  }
  let estado;
  if (p.dataset.ultimaFase === 'erro_conexao') {
    estado = { frase: p.dataset.servico === 'voz'
      ? 'Fala interrompida · resposta escrita preservada'
      : p.dataset.servico === 'ferramenta' ? 'Consulta interrompida · abra para ver o erro'
      : 'Conexão interrompida · abra para ver o erro', ico: ICO.wifi };
  } else if (p.dataset.ultimaFase === 'erro_modelo') {
    estado = { frase: 'Tarefa interrompida · abra para ver o erro', ico: ICO.x };
  } else if (p.dataset.ultimaFase === 'reconectando') {
    estado = { frase: `Reconectando ${p.dataset.servico === 'voz' ? 'a voz' : p.dataset.servico === 'ferramenta' ? 'a consulta' : 'ao serviço de IA'} · tentativa ${p.dataset.tentativa || 1}/${p.dataset.limite || 3}`, ico: ICO.wifi };
  } else if (!p.classList.contains('trabalhando')) {
    const falhas = Number(p.dataset.falhas || 0);
    estado = {
      frase: `${falhas ? 'Concluiu com atenção' : 'Trabalhou'} por ${_tempoProgresso(p.dataset.inicio)}`,
      ico: falhas ? ICO.x : ICO.check,
    };
  } else if (p.dataset.ultimaFase === 'fala' && nota?.textContent) {
    estado = { frase: nota.textContent, ico: nota.closest?.('.passo-contexto') ? (ICO.arquivo || ICO.cubo) : ICO.chat };
  } else if (atual) {
    const bonito = _nomeBonito(atual.dataset.nome);
    estado = { frase: bonito.rotulo + (atual.dataset.contexto
      ? ` · ${atual.dataset.contexto}` : ''), ico: bonito.ico };
  } else if (total > concluidas) {
    estado = { frase: 'Aguardando resultado das ferramentas', ico: ICO.cubo };
  } else if (p.dataset.ultimoNome) {
    const nome = p.dataset.ultimoNome;
    estado = {
      frase: _resumoResultadoFerramenta(nome, p.dataset.ultimoOk === '1') +
        (p.dataset.ultimoContexto ? ` · ${p.dataset.ultimoContexto}` : ''),
      ico: _nomeBonito(nome).ico,
    };
  } else if (total) {
    estado = { frase: 'Preparando a resposta', ico: ICO.chat };
  } else {
    estado = { frase: 'Escolhendo o próximo passo', ico: ICO.cubo };
  }
  if (frase) {
    frase.textContent = estado.frase;
    frase.title = estado.frase;
  }
  if (icone) icone.innerHTML = svg(estado.ico, 'ico');
  if (controle) controle.setAttribute('aria-label', total + notas
    ? `${estado.frase}. ${p.classList.contains('aberto') ? 'Ocultar' : 'Mostrar'} detalhes`
    : estado.frase);
}

function _trocarDetalhePasso(el, classe, html) {
  const detalhe = $('.passo-detalhe', el);
  if (!detalhe) return;
  $(`.${classe}`, detalhe)?.remove();
  if (html) detalhe.insertAdjacentHTML('beforeend', html);
}

function _rolarProgressoPara(passos, el) {
  requestAnimationFrame(() => {
    if (!passos?.isConnected || !el?.isConnected) return;
    if (!passos.closest('.progresso.aberto')) return;
    passos.scrollTop = Math.max(0, el.offsetTop - passos.clientHeight + el.offsetHeight + 8);
  });
}

/* Cada bloco entre falas tem até três linhas, com os passos abertos sob demanda. */
const _CATEGORIAS_PROGRESSO = {
  leitura: ['ler_arquivo', 'ler_arquivos', 'inspecionar_projeto', 'buscar_no_projeto',
            'procurar_no_pc', 'programacao_ler', 'programacao_buscar',
            'programacao_arquivos', 'programacao_diff', 'programacao_comparar',
            'programacao_listar', 'code_ler_arquivo', 'code_buscar',
            'lembrar_fatos',
            'github_ler_arquivo', 'github_listar_arquivos', 'github_ver_repo',
            'nuvem_listar', 'nuvem_buscar', 'nuvem_ler', 'oracle_status', 'oracle_logs', 'oracle_eventos_android',
            'processos_listar', 'analisar_disco', 'casa_estado'],
  contexto: ['contexto_recuperar', 'contexto_ler_mensagem'],
  ferramentas: ['buscar_ferramentas', 'abrir_ferramentas'],
  revisao: ['revisar_mudancas', 'code_git_diff'],
  testes: ['programacao_testar_mudanca', 'programacao_android'],
  edicao: ['editar_arquivo', 'aplicar_patch', 'restaurar_ponto', 'criar_arquivo_txt', 'criar_pasta', 'mover_arquivo',
           'copiar_arquivo', 'renomear_arquivo', 'extrair_arquivo', 'programacao_editar',
           'programacao_criar', 'programacao_atualizar', 'programacao_resolver',
           'code_editar_arquivo', 'code_criar_arquivo', 'github_escrever_arquivo'],
  terminal: ['executar_terminal', 'processo_ler', 'cancelar_terminal', 'descobrir_comando',
             'programacao_executar', 'programacao_status', 'programacao_cancelar',
             'programacao_ambiente', 'code_executar_terminal'],
  pesquisa: ['pesquisar_internet', 'buscar_na_web'],
  tela: ['ver_tela', 'programacao_ver_imagem', 'programacao_previa', 'programacao_replay', 'capturar_tela',
         'traduzir_tela', 'ler_instrucoes_da_tela'],
  aplicacao: ['programacao_aplicar', 'programacao_publicar'],
};
const _ROTULOS_PROGRESSO = {
  navegador: ['Usando o navegador', 'Usou o navegador'],
  tela: ['Conferindo a tela', 'Conferiu a tela'],
  edicao: ['Editando arquivos', 'Editou arquivos'],
  terminal: ['Executando comandos', 'Executou comandos'],
  leitura: ['Explorando', 'Explorou'],
  revisao: ['Revisando alterações', 'Revisou alterações'],
  testes: ['Rodando testes', 'Rodou testes'],
  contexto: ['Consultando contexto', 'Consultou contexto'],
  ferramentas: ['Buscando ferramentas', 'Preparou ferramentas'],
  compactacao_contexto: ['Otimizando a conversa', 'Conversa otimizada'],
  atualizar_plano: ['Atualizando o plano', 'Atualizou o plano'],
  perguntar_usuario_tarefa: ['Aguardando resposta', 'Resposta recebida'],
  pesquisa: ['Pesquisando na web', 'Pesquisou na web'],
  aplicacao: ['Aplicando alterações', 'Aplicou alterações'],
  musica: ['Ajustando a música', 'Ajustou a música'],
  discord: ['Usando o Discord', 'Usou o Discord'],
  github: ['Usando o GitHub', 'Usou o GitHub'],
  nuvem: ['Consultando a nuvem', 'Consultou a nuvem'],
};
const _CATEGORIA_DE = Object.fromEntries(Object.entries(_CATEGORIAS_PROGRESSO)
  .flatMap(([cat, nomes]) => nomes.map(n => [n, cat])));

function _categoriaProgresso(nome) {
  if (_CATEGORIA_DE[nome]) return _CATEGORIA_DE[nome];
  if (nome.startsWith('navegador_interno_') || nome.endsWith('_navegador') ||
      ['pc_navegador_status','pc_listar_abas','pc_aba_ativa','pc_ler_pagina','pc_navegar',
       'pc_fechar_outras_abas','pc_youtube','pc_historico_youtube','pc_download_navegador'].includes(nome))
    return 'navegador';
  if (nome.startsWith('player_') || nome.startsWith('playlist_')) return 'musica';
  if (nome.endsWith('_discord')) return 'discord';
  if (nome.startsWith('github_')) return 'github';
  if (nome.startsWith('nuvem_')) return 'nuvem';
  return nome;
}

function _grupoProgresso(passos, nome) {
  const categoria = _categoriaProgresso(nome);
  const grupos = [];
  for (let el = passos.lastElementChild; el; el = el.previousElementSibling) {
    if (el.classList.contains('comentario-progresso')) break;
    if (el.classList.contains('grupo-ferramentas')) grupos.push(el);
  }
  const ultimo = grupos[0];
  const mesmoGrupo = passos.lastElementChild === ultimo && ultimo?.dataset.categoria === categoria;
  let grupo = grupos.length >= 3 || mesmoGrupo ? ultimo : null;
  if (!grupo) {
    grupo = document.createElement('section'); grupo.className = 'grupo-ferramentas';
    grupo.dataset.categoria = categoria;
    grupo.innerHTML = `<button class="grupo-linha" type="button" aria-expanded="false"><span class="progresso-icone-simbolo" aria-hidden="true"></span><span class="progresso-rot"></span><span class="grupo-resumo"></span><span class="grupo-seta" aria-hidden="true">⌄</span></button><div class="grupo-detalhes" hidden></div>`;
    grupo.querySelector('button').onclick = () => {
      const detalhe = grupo.querySelector('.grupo-detalhes'); detalhe.hidden = !detalhe.hidden;
      grupo.querySelector('button').setAttribute('aria-expanded', String(!detalhe.hidden));
    };
    passos.appendChild(grupo);
  }
  return grupo;
}

function _atualizarGruposProgresso(painel) {
  if (!painel?.querySelectorAll) return;
  painel.querySelectorAll('.grupo-ferramentas').forEach(grupo => {
    const etapas = [...grupo.querySelectorAll('.passo[data-nome]')];
    const ativa = etapas.filter(e => e.classList.contains('trabalhando')).at(-1);
    const ultima = ativa || etapas.at(-1); if (!ultima) return;
    grupo.classList.toggle('trabalhando', Boolean(ativa));
    grupo.classList.toggle('falhou', etapas.some(e => e.classList.contains('falhou')));
    const bonito = _nomeBonito(ultima.dataset.nome);
    const par = _ROTULOS_PROGRESSO[_categoriaProgresso(ultima.dataset.nome)];
    const falhou = ultima.classList.contains('falhou');
    const texto = (par?.[ativa || falhou ? 0 : 1] || bonito.rotulo)
      + (falhou ? ' · com atenção' : !ativa && !par ? ' · concluído' : '');
    // Verbo em negrito, como nas linhas de etapa; o texto continua o mesmo.
    const [verbo, ...resto] = texto.split(' ');
    grupo.querySelector('.progresso-rot').innerHTML =
      `<b>${esc(verbo)}</b>${resto.length ? ` ${esc(resto.join(' '))}` : ''}`;
    const resumo = _resumoGrupo(etapas);
    const resumoEl = grupo.querySelector('.grupo-resumo');
    if (resumoEl) resumoEl.textContent = resumo;
    grupo.querySelector('.grupo-linha').setAttribute('aria-label',
      `${texto}${resumo ? `, ${resumo}` : ''}. ${etapas.length} ${etapas.length === 1 ? 'ação' : 'ações'}.`);
    grupo.querySelector('.progresso-icone-simbolo').innerHTML = svg(bonito.ico,'ico');
  });
}

function _comentarioProgresso(texto) {
  const el = document.createElement('article');
  el.className = 'msg de-emily comentario-progresso';
  const avatar = typeof _avatarEmily !== 'undefined' ? _avatarEmily : '';
  const av = avatar ? `<span class="av"><img src="${esc(avatar)}" alt=""></span>` : `<span class="av av-progresso">${svg(ICO.chat)}</span>`;
  el.innerHTML = `<header class="msg-autor">${av}<span>Emily</span></header><div class="msg-corpo"></div>`;
  _desenharMarkdown($('.msg-corpo', el), texto);
  return el;
}

function _criarProgresso() {
  if (ESTADO.tela !== 'chat') irPara('chat');
  const alvo = $('#fluxo-in');
  if (!alvo) return null;
  const p = document.createElement('div');
  p.className = 'progresso trabalhando aberto';
  p.dataset.total = '0';
  p.dataset.concluidas = '0';
  p.dataset.falhas = '0';
  p.dataset.mudancas = '0';
  p.dataset.notas = '0';
  p.dataset.ultimaFase = '';
  p.dataset.inicio = String(Date.now());
  p.setAttribute('role', 'group');
  p.setAttribute('aria-label', 'Atividade da Emily');
  p.innerHTML = `
    <div class="progresso-topo">
      <button class="progresso-historico" type="button" aria-expanded="true" disabled>
        <span class="progresso-icone-simbolo" aria-hidden="true">${svg(ICO.cubo, 'ico')}</span>
        <span class="progresso-rot" aria-live="polite" aria-atomic="true">Escolhendo o próximo passo</span>
        <svg class="progresso-seta" viewBox="0 0 24 24" aria-hidden="true" hidden><path d="M6 9l6 6 6-6"/></svg>
      </button>
    </div>
    <div class="progresso-corpo"><div class="progresso-passos"></div></div>
    <div class="progresso-relogio" aria-hidden="true"><span class="progresso-relogio-rot">Trabalhando</span> <span class="progresso-relogio-tempo"></span></div>`;
  p.querySelector('.progresso-historico').onclick = () => {
    const aberto = p.classList.toggle('aberto');
    p.querySelector('.progresso-historico').setAttribute('aria-expanded', String(aberto));
    _atualizarResumoProgresso(p);
  };
  alvo.appendChild(p);
  ESTADO.progresso = p;
  _ligarRelogioProgresso(p);
  // Novo turno, novo processo. Um trecho novo depois de uma fala do Vitor
  // continua o mesmo turno: os comentários anteriores seguem fora da bolha.
  if (!(ESTADO.trechosAtividade || []).length) ESTADO.falasProcesso = [];
  return p;
}

function _limparEntregas() {
  $$('#fluxo-in .de-user[data-entrega]').forEach(m => { delete m.dataset.entrega; });
}

/* Relógio do turno ("Trabalhando há 1m 20s"). Conta desde o início do
   turno, não do trecho, para não zerar quando o Vitor fala no meio. */
function _pintarRelogioProgresso(p) {
  const relogio = p?.querySelector?.('.progresso-relogio');
  if (!relogio) return false;
  const ativo = p.isConnected && p.classList.contains('trabalhando');
  const inicio = Number(ESTADO.inicioTurno || p.dataset.inicio || Date.now());
  const tempo = _duracaoCurta(Date.now() - inicio);
  relogio.classList.toggle('ativo', ativo);
  relogio.querySelector('.progresso-relogio-rot').textContent = ativo ? 'Trabalhando há' : 'Trabalhou por';
  relogio.querySelector('.progresso-relogio-tempo').textContent = tempo;
  relogio.hidden = !ativo || p !== ESTADO.progresso;
  return ativo;
}

function _ligarRelogioProgresso(p) {
  if (!_pintarRelogioProgresso(p) || typeof setInterval !== 'function') return;
  clearInterval(p._relogio);
  p._relogio = setInterval(() => {
    if (!_pintarRelogioProgresso(p)) { clearInterval(p._relogio); p._relogio = null; }
  }, 1000);
}

function _recolherAtividade() {
  // Reinício continua sendo decisão do usuário mesmo depois de recolher a trilha.
  ESTADO.acoesFimTarefa = ESTADO.acoesFimTarefa || [];
  const paineis = [...(ESTADO.trechosAtividade || []), ESTADO.progresso]
    .filter(painel => painel?.isConnected);
  ESTADO.trechosAtividade = [];
  paineis.forEach(painel => {
    $$('.passo-detalhe button.btn', painel).forEach(button => ESTADO.acoesFimTarefa.push(button));
    painel.remove();
  });
  ESTADO.progresso = null;
}

/* Etapa ainda rodando com esse nome: primeiro no trecho atual, depois nos
   trechos que ficaram acima de uma fala do Vitor durante a tarefa. */
function _passoPendente(passos, nome) {
  const atuais = passos ? $$('.passo.trabalhando:not(.fala)', passos) : [];
  const anteriores = (ESTADO.trechosAtividade || [])
    .filter(t => t?.isConnected)
    .flatMap(t => $$('.passo.trabalhando:not(.fala)', t));
  return [...anteriores, ...atuais].find(p => p.dataset.nome === nome) || null;
}

function _concluirPassoEmTrechoAnterior(el, dono, dados) {
  const ok = typeof dados.ok === 'boolean'
    ? dados.ok : !/falhou|não existe|inválid|faltou/i.test(dados.resultado || '');
  const mudou = ok && dados.mudou === true;
  el.dataset.pendentes = '0';
  if (!ok) { el.dataset.falhas = String(Number(el.dataset.falhas || 0) + 1);
    dono.dataset.falhas = String(Number(dono.dataset.falhas || 0) + 1); }
  if (mudou) { el.dataset.mudancas = String(Number(el.dataset.mudancas || 0) + 1);
    dono.dataset.mudancas = String(Number(dono.dataset.mudancas || 0) + 1); }
  dono.dataset.concluidas = String(Number(dono.dataset.concluidas || 0) + 1);
  el.classList.remove('trabalhando');
  el.classList.add(!ok ? 'falhou' : mudou ? 'mudou' : 'ok');
  const status = el.querySelector('.passo-status');
  if (status) status.textContent = !ok ? 'Com atenção' : mudou ? 'Alteração aplicada' : 'Concluído';
  const tempo = el.querySelector('.passo-tempo');
  const duracao = Number.isFinite(Number(dados.duracao))
    ? Number(dados.duracao) : (performance.now() - (el._inicioFerramenta || performance.now())) / 1000;
  if (tempo) tempo.textContent = duracao < 1 ? `${Math.max(1, Math.round(duracao * 1000))}ms` : `${duracao.toFixed(1)}s`;
  el.dataset.duracao = String(Math.max(0, duracao));
  _pintarRotuloPasso(el);
  _trocarDetalhePasso(el, 'passo-resultado', _htmlResultadoPasso(el.dataset.nome, dados.resultado));
  if (!$$('.passo.trabalhando:not(.fala)', dono).length) _finalizarProgresso(dono);
  else _atualizarResumoProgresso(dono);
}

function _finalizarProgresso(p) {
  const ferramentas = Number(p.dataset.total || 0);
  const mudancas = Number(p.dataset.mudancas || 0);
  let interrompidas = 0;
  $$('.passo.trabalhando', p).forEach(el => {
    const pendentes = Number(el.dataset.pendentes || 0);
    interrompidas += pendentes;
    const falhasDoPasso = Number(el.dataset.falhas || 0) + pendentes;
    const mudancasDoPasso = Number(el.dataset.mudancas || 0);
    el.classList.remove('trabalhando', 'ok', 'falhou', 'mudou');
    el.classList.add(falhasDoPasso ? 'falhou' : mudancasDoPasso ? 'mudou' : 'ok');
    el.dataset.falhas = String(falhasDoPasso);
    el.dataset.pendentes = '0';
    if (pendentes) el.dataset.interrompido = '1';
    _pintarRotuloPasso(el);
    const status = $('.passo-status', el);
    if (status) status.textContent = pendentes ? 'Interrompido antes do resultado'
      : falhasDoPasso ? 'Concluído com atenção'
      : mudancasDoPasso ? 'Alteração aplicada' : 'Concluído';
  });
  const falhas = Number(p.dataset.falhas || 0) + interrompidas;
  if (p.dataset.ultimaFase === 'erro_conexao' || p.dataset.ultimaFase === 'erro_modelo') {
    p.dataset.falhas = String(Math.max(1, falhas));
  }
  if (!String(p.dataset.ultimaFase || '').startsWith('erro_')) p.dataset.falhas = String(falhas);
  p.dataset.concluidas = String(ferramentas);
  p.classList.remove('trabalhando');
  p.classList.add(Number(p.dataset.falhas) ? 'com-falha' : mudancas ? 'com-mudanca' : 'concluido');
  if (p._relogio) { clearInterval(p._relogio); p._relogio = null; }
  if (typeof _pintarRelogioProgresso === 'function') _pintarRelogioProgresso(p);
  _atualizarResumoProgresso(p);
}

function progresso(fase, dados = {}) {
  if (fase === 'contexto') { window.EmilyUsage?.setContext(dados); return; }
  if (fase === 'voz_local') { toast(dados.mensagem); return; }
  if (fase === 'descartar_rascunho') {
    // O texto ao vivo era preâmbulo de ferramenta, não resposta: a bolha some
    // e a resposta definitiva começa limpa, sempre DEPOIS das ferramentas.
    if (ESTADO.emilyAberta?.isConnected) ESTADO.emilyAberta.remove();
    ESTADO.emilyAberta = null;
    ESTADO.emilyBolhaDoTurno = null;
    ESTADO.textoStream = '';
    ESTADO.ditoNoCartao = '';
    ESTADO.vozPrefixoFiel = false;
    return;
  }

  if (fase === 'inicio') {
    $('#fluxo-in .continuar-turno-parado')?.remove();
    if (ESTADO.progresso?.dataset.parado === '1') {
      (ESTADO.trechosAtividade ||= []).push(ESTADO.progresso);
      ESTADO.progresso = null;
    }
    definirOcupada(true);
    ESTADO.inicioTurno = Date.now();
    ESTADO.duracaoTurnoMs = 0;
    ESTADO.acoesFimTarefa = [];
    ESTADO.sessaoTesteFocado = '';
    ESTADO.respostaFinalTexto = '';
    emilyFecha();
    ESTADO.emilyBolhaDoTurno = null;
    restaurarAberturaAutomaticaNavegador();
    digitando(true);
    return;
  }
  if (fase === 'instrucao') {
    // O motor leu uma mensagem enviada no meio da tarefa.
    const esperando = $$('#fluxo-in .de-user[data-entrega="enviada"]');
    const alvoTexto = String(dados.texto || '').trim().slice(0, 40);
    const lida = esperando.find(m => alvoTexto && (m.querySelector('.msg-corpo')?.textContent || '').trim().startsWith(alvoTexto))
      || esperando[0];
    if (lida) lida.dataset.entrega = 'recebida';
    return;
  }
  if (fase === 'parada') {
    digitando(false);
    _limparEntregas();
    const paineis = [...(ESTADO.trechosAtividade || []), ESTADO.progresso].filter(p => p?.isConnected);
    paineis.forEach(p => {
      if (p.dataset.parado === '1') return;
      _finalizarProgresso(p);
      p.dataset.parado = '1';
      p.classList.add('aberto');
    });
    emilyFecha();
    return;
  }
  if (fase === 'fim') {
    digitando(false);
    _limparEntregas();
    // Duração do turno vira o título do histórico recolhido na resposta.
    if (ESTADO.inicioTurno && (ESTADO.progresso || (ESTADO.trechosAtividade || []).length))
      ESTADO.duracaoTurnoMs = Date.now() - ESTADO.inicioTurno;
    if (ESTADO.progresso) _finalizarProgresso(ESTADO.progresso);
    // Trechos acima de uma fala do Vitor também somem no fim, mesmo quando
    // não sobrou painel atual (ex.: a última etapa acabou num trecho anterior).
    if (ESTADO.progresso || (ESTADO.trechosAtividade || []).length) _recolherAtividade();
    return;
  }
  // Resultado de uma ferramenta que começou antes da fala do Vitor: fecha a
  // etapa lá em cima, sem abrir um painel vazio embaixo da mensagem dele.
  if (fase === 'resultado' && !(ESTADO.progresso?.isConnected)) {
    const anterior = _passoPendente(null, dados.nome || '');
    if (anterior) { _concluirPassoEmTrechoAnterior(anterior, anterior.closest('.progresso'), dados); return; }
  }
  if (fase === 'resultado' && dados.ok) {
    const sid = dados.teste_focado_sessao;
    if (/^[a-f0-9]{32}$/.test(sid || '')) ESTADO.sessaoTesteFocado = sid;
    if (dados.teste_focado_ocultar === ESTADO.sessaoTesteFocado || dados.nome === 'programacao_aplicar') ESTADO.sessaoTesteFocado = '';
  }
  if (!ESTADO.progresso || !ESTADO.progresso.isConnected) {
    if (!_criarProgresso()) return;
  }
  const painel = ESTADO.progresso;
  const passos = painel.querySelector('.progresso-passos');
  if (fase === 'fala' || fase === 'ferramenta') digitando(false);

  if (fase === 'compactacao') {
    let el = passos.querySelector('.passo-contexto.trabalhando');
    if (!el) {
      el = document.createElement('div');
      el.className = 'passo passo-contexto passo-salvo';
      el.dataset.nome = 'compactacao_contexto';
      _grupoProgresso(passos, el.dataset.nome).querySelector('.grupo-detalhes').appendChild(el);
      painel.dataset.notas = String(Number(painel.dataset.notas || 0) + 1);
    }
    el.classList.toggle('trabalhando', !['concluido','erro','cancelada'].includes(dados.estado));
    el.classList.toggle('falhou', ['erro','cancelada'].includes(dados.estado));
    el.textContent = dados.texto || _nomeBonito(el.dataset.nome).rotulo;
    painel.dataset.ultimaFase = 'ferramenta';
    if (dados.estado === 'erro') painel.dataset.falhas=String(Number(painel.dataset.falhas||0)+1);
    _atualizarResumoProgresso(painel); _rolarProgressoPara(passos,el);
  } else if (fase === 'tarefa_pausada' && dados.motivo) {
    const el = document.createElement('div');
    el.className = 'passo fala passo-conexao';
    el.innerHTML = '<div class="passo-txt"><small>Tarefa pausada</small><span class="passo-nota"></span></div>';
    $('.passo-nota', el).textContent = dados.motivo;
    passos.appendChild(el);
    painel.dataset.notas = String(Number(painel.dataset.notas || 0) + 1);
    _atualizarResumoProgresso(painel);
    _rolarProgressoPara(passos, el);
  } else if (['reconectando', 'reconectado', 'erro_conexao', 'erro_modelo'].includes(fase)) {
    painel.dataset.ultimaFase = fase === 'reconectado' ? 'resultado' : fase;
    painel.dataset.servico = dados.servico || 'ia';
    if (fase.startsWith('erro_'))
      painel.dataset.falhas = String(Number(painel.dataset.falhas || 0) + 1);
    if (fase === 'reconectando') {
      painel.dataset.tentativa = String(dados.tentativa || 1);
      painel.dataset.limite = String(dados.limite || 3);
    }
    const msg = fase === 'reconectando'
      ? `Reconectando ${dados.servico === 'voz' ? 'a voz' : dados.servico === 'ferramenta' ? 'a consulta' : 'ao serviço de IA'} · tentativa ${dados.tentativa || 1}/${dados.limite || 3}`
      : fase === 'reconectado' ? 'Conexão restabelecida; continuando'
      : (dados.mensagem || 'A tarefa foi interrompida');
    // Uma série de quedas e retornos seguidos ocupa uma linha só, atualizada no
    // lugar. Antes, cada tentativa empilhava duas linhas no chat.
    const ultimo = passos.lastElementChild;
    const reaproveitar = !fase.startsWith('erro_') && ultimo?.classList?.contains?.('passo-conexao')
      && !ultimo.classList.contains('passo-conexao-erro') && ultimo.dataset?.servico === (dados.servico || 'ia');
    const el = reaproveitar ? ultimo : document.createElement('div');
    el.className = 'passo fala passo-conexao' + (fase.startsWith('erro_') ? ' passo-conexao-erro' : '');
    el.dataset.servico = dados.servico || 'ia';
    el.innerHTML = `<span class="passo-fala-marca">${svg(fase === 'erro_modelo' ? ICO.x : ICO.wifi)}</span>` +
      `<div class="passo-txt"><small>${dados.servico === 'voz' ? 'Voz' : dados.servico === 'ferramenta' ? 'Ferramenta' : 'Conexão'}</small><span class="passo-nota"></span></div>`;
    $('.passo-nota', el).textContent = msg;
    if (!reaproveitar) {
      passos.appendChild(el);
      painel.dataset.notas = String(Number(painel.dataset.notas || 0) + 1);
    }
    _atualizarResumoProgresso(painel);
    _rolarProgressoPara(passos, el);
  } else if (fase === 'ferramenta') {
    const nome = dados.nome || '';
    if (nome.startsWith('navegador_interno_')) abrirPainelNavegador(true);
    const bonito = _nomeBonito(nome);
    const el = document.createElement('div');
    el.className = 'passo trabalhando';
    el.dataset.nome = nome;
    el.dataset.programmingSession = dados.args?.sessao || '';
    el.dataset.contexto = _contextoFerramenta(dados.args);
    el.dataset.pendentes = '1';
    el.dataset.falhas = '0';
    el.dataset.mudancas = '0';
    el._inicioFerramenta = performance.now();
    el._args = dados.args && typeof dados.args === 'object' ? dados.args : {};
    const alvoPasso = _alvoPasso(nome, el._args);
    if (alvoPasso?.chaves?.length) el.dataset.chaves = alvoPasso.chaves.join('\n');
    el.innerHTML =
      `<button class="passo-linha" type="button" aria-expanded="false">` +
        `<span class="passo-ico">${svg(bonito.ico, 'ico')}<i class="passo-ativo"></i></span>` +
        `<span class="passo-info"><strong class="passo-rot">${esc(bonito.rotulo)}` +
          `${el.dataset.contexto ? ` · ${esc(el.dataset.contexto)}` : ''}</strong>` +
          `<small class="passo-status">Executando</small></span>` +
        `<span class="passo-tempo"></span>` +
        `<svg class="passo-seta" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>` +
      `</button><div class="passo-detalhe"></div>`;
    el.querySelector('.passo-linha').onclick = e => {
      e.stopPropagation();
      const aberto = el.classList.toggle('aberto');
      e.currentTarget.setAttribute('aria-expanded', String(aberto));
    };
    _pintarRotuloPasso(el);
    _grupoProgresso(passos, nome).querySelector('.grupo-detalhes').appendChild(el);
    painel.dataset.total = String(Number(painel.dataset.total || 0) + 1);
    painel.dataset.ultimaFase = 'ferramenta';
    // Comando e alterações aparecem como código; o resto, como parâmetros.
    const rico = _detalheRicoPasso(nome, dados.args);
    const args = !rico && dados.args && Object.keys(dados.args).length
      ? _detalheArgumentos(dados.args) : '';
    _trocarDetalhePasso(el, 'passo-entrada', rico || (args
      ? `<div class="passo-detalhe-bloco passo-entrada"><span class="passo-det-tit">Parâmetros</span>${args}</div>` : ''));
    _atualizarResumoProgresso(painel);
    _rolarProgressoPara(passos, el);
  } else if (fase === 'resultado') {
    // O motor envia resultados na ordem das chamadas, inclusive nos lotes
    // paralelos. Assim cada execução repetida mantém sua própria etapa.
    const el = _passoPendente(passos, dados.nome || '');
    if (el) {
      // A ferramenta pode ter começado num trecho anterior à fala do Vitor:
      // a contagem vai para o painel dono dela.
      const dono = el.closest('.progresso');
      if (dono && dono !== painel) {
        _concluirPassoEmTrechoAnterior(el, dono, dados);
        return;
      }
      const ok = typeof dados.ok === 'boolean'
        ? dados.ok : !/falhou|não existe|inválid|faltou/i.test(dados.resultado || '');
      const mudou = ok && dados.mudou === true;
      el.dataset.pendentes = '0';
      if (!ok) el.dataset.falhas = String(Number(el.dataset.falhas || 0) + 1);
      if (mudou) el.dataset.mudancas = String(Number(el.dataset.mudancas || 0) + 1);
      painel.dataset.concluidas = String(Number(painel.dataset.concluidas || 0) + 1);
      painel.dataset.ultimaFase = 'resultado';
      painel.dataset.ultimoNome = el.dataset.nome;
      painel.dataset.ultimoContexto = el.dataset.contexto || '';
      painel.dataset.ultimoOk = ok ? '1' : '0';
      if (!ok) painel.dataset.falhas = String(Number(painel.dataset.falhas || 0) + 1);
      if (mudou) painel.dataset.mudancas = String(Number(painel.dataset.mudancas || 0) + 1);
      const falhas = Number(el.dataset.falhas || 0);
      const mudancas = Number(el.dataset.mudancas || 0);
      el.classList.remove('trabalhando');
      el.classList.add(falhas ? 'falhou' : mudancas ? 'mudou' : 'ok');
      // O ícone da tarefa permanece no histórico; o ponto indica o resultado.
      const status = el.querySelector('.passo-status');
      if (status) status.textContent = dados.erro === 'resultado_incerto'
        ? 'Resultado incerto · confira antes de repetir'
        : falhas ? 'Com atenção'
        : mudancas ? 'Alteração aplicada' : 'Concluído';
      const tempo = el.querySelector('.passo-tempo');
      const duracao = Number.isFinite(Number(dados.duracao))
        ? Number(dados.duracao) : (performance.now() - el._inicioFerramenta) / 1000;
      if (tempo) tempo.textContent = duracao < 1 ? `${Math.max(1, Math.round(duracao * 1000))}ms` : `${duracao.toFixed(1)}s`;
      el.dataset.duracao = String(Math.max(0, duracao));
      _pintarRotuloPasso(el);
      _trocarDetalhePasso(el, 'passo-resultado', _htmlResultadoPasso(el.dataset.nome, dados.resultado));
      if (['programacao_aplicar', 'programacao_finalizar_emily'].includes(dados.nome) && ok && el.dataset.programmingSession) {
        try {
          const result = dados.programacao || JSON.parse(dados.resultado || '{}');
          if (result.reiniciar_pc) {
            const restart = document.createElement('button');
            restart.type = 'button'; restart.className = 'btn pequeno';
            restart.textContent = 'Reiniciar Emily';
            restart.onclick = async event => {
              event.stopPropagation();
              const r = await api('programacao_reiniciar', el.dataset.programmingSession);
              if (!r?.ok) toast(r?.error || 'Não consegui reiniciar agora.', 'erro');
            };
            $('.passo-detalhe', el).appendChild(restart);
            el.classList.add('aberto');
          }
        } catch (_) { /* Resultados antigos/textuais continuam legíveis. */ }
      }
      _atualizarResumoProgresso(painel);
      _rolarProgressoPara(passos, el);
    }
  } else if (fase === 'plano' && Array.isArray(dados.passos)) {
    // O plano permanece acessível na linha da ferramenta que o atualizou.
    let el = passos.querySelector('.passo-plano');
    if (!el) {
      el = document.createElement('div');
      el.className = 'passo fala passo-plano';
      painel.dataset.notas = String(Number(painel.dataset.notas || 0) + 1);
    }
    const passo = $$('.passo[data-nome="atualizar_plano"]', passos).at(-1);
    if (!passo) el.dataset.nome = 'atualizar_plano';
    else if (passo !== el) delete el.dataset.nome;
    (passo?.closest('.grupo-detalhes')
      || _grupoProgresso(passos, 'atualizar_plano').querySelector('.grupo-detalhes')).appendChild(el);
    const marca = { concluido: '✓', em_andamento: '▸', pendente: '○' };
    el.innerHTML = `<span class="passo-fala-marca">${svg(ICO.check)}</span><div class="passo-txt">` +
      `<strong>Plano</strong>${dados.explicacao ? `<small>${esc(dados.explicacao)}</small>` : ''}` +
      `<ul class="plano-lista">${dados.passos.map(p => `<li class="plano-${esc(p.estado)}">` +
        `<span aria-hidden="true">${marca[p.estado] || '○'}</span> ${esc(p.passo)}</li>`).join('')}</ul></div>`;
    painel.dataset.ultimaFase = 'ferramenta';
    _atualizarResumoProgresso(painel);
  } else if (fase === 'etapa' && dados.texto) {
    // Etapa interna de uma ferramenta longa (pesquisa a fundo): vira o
    // status da linha da ferramenta em execução, sem criar linha nova.
    const el = $$('.passo.trabalhando:not(.fala)', passos)
      .filter(p => !dados.ferramenta || p.dataset.nome === dados.ferramenta).at(-1);
    if (el) {
      const status = el.querySelector('.passo-status');
      if (status) status.textContent = String(dados.texto).slice(0, 120);
      el.dataset.contexto = String(dados.texto).slice(0, 100);
    }
    painel.dataset.ultimaFase = 'ferramenta';
    _atualizarResumoProgresso(painel);
  } else if (fase === 'fala'  && dados.texto) {
    // Cada comentário fica no histórico em ordem, além de ser removido da
    // resposta final quando o texto definitivo da Emily chegar.
    const txt = String(dados.texto).trim();
    if (txt) {
      ESTADO.falasProcesso.push(txt);
      painel.dataset.notas = String(Number(painel.dataset.notas || 0) + 1);
      painel.dataset.ultimaFase = 'fala';
      const el = _comentarioProgresso(txt);
      passos.appendChild(el);
      _atualizarResumoProgresso(painel);
      _rolarProgressoPara(passos, el);
      _renderBolha();   // se o comentário já tinha entrado na bolha, limpa
    }
  }
  rolarSePerto();
}

/* ── Geração de imagem ───────────────────────────────────────────
   A API não expõe progresso real. Mostramos só o tempo decorrido e o
   pedido, sem porcentagem nem etapas simuladas. */

function _imagemProgresso() {
  return document.querySelector('.img-progresso');
}

function _removerImagemProgresso(card) {
  const mensagem = card?.closest('.msg');
  if (!mensagem) return;
  clearInterval(mensagem._imgTimer);
  mensagem.remove();
}

function imagemProgresso(d = {}) {
  if (ESTADO.tela !== 'chat') irPara('chat');
  const alvo = $('#fluxo-in');
  if (!alvo) return;
  rolarSePerto();

  // Erro: mantém a mensagem legível por alguns segundos.
  if (d.fase === 'erro') {
    const card = _imagemProgresso();
    if (card) {
      card.classList.add('img-erro');
      const rot = card.querySelector('.img-prog-desc');
      if (rot) rot.textContent = d.erro || 'Não consegui gerar a imagem.';
      setTimeout(() => _removerImagemProgresso(card), 6000);
    }
    return;
  }
  // Pronta: o card final (mostrar_opcao_salvar) já está chegando.
  if (d.fase === 'pronta') {
    const card = _imagemProgresso();
    if (card) {
      card.classList.add('img-pronta');
      setTimeout(() => _removerImagemProgresso(card), 900);
    }
    return;
  }
  if (d.fase !== 'inicio') return;

  // Reinício inesperado sem o anterior: tira o velho antes de criar.
  _removerImagemProgresso(_imagemProgresso());

  const el = document.createElement('article');
  el.className = 'msg de-emily';
  el.innerHTML = `
    <header class="msg-autor"><span>Emily</span></header>
    <div class="img-progresso">
      <div class="img-prog-topo">
        <span class="img-prog-ico" aria-hidden="true"></span>
        <div class="img-prog-txt">
          <strong>Gerando imagem</strong>
          <span class="img-prog-desc">${esc(d.prompt || 'gerando sua imagem')}</span>
        </div>
        <span class="img-prog-tempo">0s</span>
      </div>
    </div>`;
  alvo.appendChild(el);

  // Cronômetro real, sem inventar porcentagem ou fases.
  const tempoEl = el.querySelector('.img-prog-tempo');
  const inicio = Date.now();
  const timer = setInterval(() => {
    if (!el.isConnected) { clearInterval(timer); return; }
    const t = (Date.now() - inicio) / 1000;
    if (tempoEl) tempoEl.textContent = `${Math.floor(t)}s`;
  }, 1000);
  el._imgTimer = timer;
}

/* ── Imagem no chat ─────────────────────────────────────────── */
function ampliarAnexo(url) {
  const dialog = document.createElement('dialog');
  dialog.className = 'chat-imagem-ampliada';
  dialog.innerHTML = `<button type="button" aria-label="Fechar imagem">×</button><img src="${esc(url)}" alt="Imagem ampliada">`;
  document.body.appendChild(dialog);
  dialog.querySelector('button').onclick = () => dialog.close();
  dialog.onclick = e => { if (e.target === dialog) dialog.close(); };
  dialog.addEventListener('close', () => dialog.remove(), { once: true });
  dialog.showModal();
}

function mensagemComAnexos(texto, anexos, opcoes = {}) {
  const html = anexos.map(a => a.previa || a.url
    ? `<button class="chat-anexo-imagem" type="button" aria-label="Ampliar ${esc(a.nome || 'imagem')}"><img src="${esc(a.previa || a.url)}" alt="${esc(a.nome || 'Imagem anexada')}"></button>`
    : `<span class="chat-anexo-arquivo">📎 ${esc(a.nome || 'Arquivo')}</span>`).join('');
  const el = novaMsg('user', `<div class="chat-anexos">${html}</div>${texto ? markdown(texto) : ''}`, opcoes);
  const imagens = anexos.filter(a => a.previa || a.url);
  el?.querySelectorAll('.chat-anexo-imagem').forEach((btn, i) => {
    btn.addEventListener('click', () => ampliarAnexo(imagens[i].previa || imagens[i].url));
  });
  return el;
}

function imagemNoChat(url, autor = 'user') {
  const el = novaMsg(autor, `<button class="chat-anexo-imagem" type="button" aria-label="Ampliar imagem"><img src="${esc(url)}" alt="Imagem anexada"></button>`);
  el?.querySelector('button')?.addEventListener('click', () => ampliarAnexo(url));
}

function ofertaSalvar(caminho, url) {
  const el = novaMsg('emily', `<div class="img-card"><img src="${url}" alt="">
    <div class="img-acoes">
      <button class="btn-linha primario" data-salvar>Salvar imagem</button>
      <button class="btn-linha" data-descartar>Descartar</button>
    </div></div>`);
  if (!el) return;
  el.querySelector('[data-salvar]').onclick = async e => {
    const r = await tenta('salvar_imagem', caminho);
    e.target.closest('.img-acoes').innerHTML =
      `<span style="font-size:12.5px;color:var(--ok)">${r ? 'Salvo em ' + esc(r) : 'Não salvei'}</span>`;
  };
  el.querySelector('[data-descartar]').onclick = () =>
    el.querySelector('.img-acoes').remove();
}

/* ════════════════════════════════════════════════════════════════
   STATUS
   ════════════════════════════════════════════════════════════════ */

const ROTULO = {
  aguardando: 'Aguardando', ouvindo: 'Ouvindo', gravando: 'Gravando',
  pensando: 'Pensando', falando: 'Falando', ocupada: 'Trabalhando',
  monitorando: 'Olhando a tela', erro: 'Deu problema',
};

function aplicarStatus(estado, texto = '', textoPrefixo = '') {
  const box = $('#status');
  const e = String(estado || 'aguardando').toLowerCase();
  if (['pensando', 'ocupada', 'falando'].includes(e)) definirOcupada(true);
  else if (e === 'aguardando' || e === 'erro') definirOcupada(false);
  box.dataset.estadoOriginal = e;
  box.dataset.rotuloOriginal = e === 'falando' ? ROTULO.falando : (texto || ROTULO[e] || e);
  _atualizarStatusTopo();

  if (e === 'falando') {
    digitando(false);
    if (texto) emilyEscreve(texto, textoPrefixo);
  } else {
    emilyFecha();
    digitando(e === 'pensando' || e === 'ocupada');
  }
}

/* ════════════════════════════════════════════════════════════════
   SIDEBAR: lista, busca, renomear, apagar
   ════════════════════════════════════════════════════════════════ */

function quando(ts) {
  const d = (Date.now() / 1000) - (ts || 0);
  if (d < 86400) return 'Hoje';
  if (d < 172800) return 'Ontem';
  if (d < 604800) return 'Últimos 7 dias';
  if (d < 2592000) return 'Últimos 30 dias';
  return 'Mais antigas';
}

function _tempoRelativo(ts) {
  const d = Math.max(0, (Date.now() / 1000) - (Number(ts) || 0));
  if (d < 60) return 'agora';
  if (d < 3600) return `${Math.floor(d / 60)} min`;
  if (d < 86400) return `${Math.floor(d / 3600)} h`;
  if (d < 604800) return `${Math.floor(d / 86400)} d`;
  if (d < 2592000) return `${Math.floor(d / 604800)} sem`;
  const data = new Date((Number(ts) || 0) * 1000);
  return data.toLocaleDateString('pt-BR', { day: 'numeric', month: 'short' }).replace('.', '');
}

let _versaoListaNormal = 0;
let _versaoListaCode = 0;
const _unicasPorId = lista => {
  const vistos = new Set();
  return (Array.isArray(lista) ? lista : []).filter(c => {
    if (!c?.id || vistos.has(c.id)) return false;
    vistos.add(c.id);
    return true;
  });
};

async function recarregarConversas() {
  const versao = ++_versaoListaNormal;
  const lista = await tenta('listar_conversas');
  if (versao !== _versaoListaNormal) return ESTADO.conversas;
  ESTADO.conversas = _unicasPorId(lista);
  if (!_naTelaCode) desenharConversas();
  return ESTADO.conversas;
}

let _codeConversas = [];

async function recarregarCodeConversas() {
  const versao = ++_versaoListaCode;
  const lista = await tenta('code_listar_conversas');
  if (versao !== _versaoListaCode) return _codeConversas;
  _codeConversas = _unicasPorId(lista);
  if (_naTelaCode) desenharConversas();
  return _codeConversas;
}

let _conversasDesenhadas = '';
function desenharConversas() {
  const alvo = $('#conversas');
  if (!alvo) return;
  alvo.innerHTML = '';
  // Toda troca de tela redesenha a sidebar. Só anima a entrada quando a lista
  // mudou de fato; senão a coluna inteira "pisca" a cada clique.
  const chave = (_naTelaCode ? 'code:' + _codeConversas.map(c => c.id).join()
    : 'chat:' + ESTADO.conversas.map(c => c.id).join()) + '|' + ESTADO.filtro;
  alvo.classList.toggle('sem-entrada', chave === _conversasDesenhadas);
  _conversasDesenhadas = chave;

  // No Emily Code, a sidebar mostra as conversas do code (separadas).
  if (_naTelaCode) {
    const filtroCode = ESTADO.filtro.toLowerCase();
    const sessoes = filtroCode
      ? _codeConversas.filter(c => (c.titulo || '').toLowerCase().includes(filtroCode)
          || (c.projeto || '').toLowerCase().includes(filtroCode))
      : _codeConversas;
    if (!sessoes.length) {
      const sub = document.createElement('p');
      sub.className = 'vazio-lista';
      sub.innerHTML = filtroCode
        ? '<strong>Nenhuma sessão encontrada</strong><span>Tente outro nome ou projeto.</span>'
        : '<strong>Nenhuma sessão ainda</strong><span>Crie uma conversa e mande a primeira tarefa.</span>';
      alvo.appendChild(sub);
      return;
    }
    sessoes.forEach((c, i) => {
      const el = document.createElement('div');
      el.className = 'conv conv-code' + (c.ativa ? ' ativa' : '')
        + (_codeEstaPendente(c.id) ? ' executando' : '');
      el.dataset.cid = c.id;
      el.style.animationDelay = `${Math.min(i, 8) * 10}ms`;
      el.innerHTML = `
        <span class="conv-code-rail" aria-hidden="true"></span>
        <span class="conv-code-main"><span class="conv-titulo">${esc(c.titulo || 'Conversa de código')}</span>` +
          `<small>${_codeEstaPendente(c.id) ? 'executando · ' : ''}${c.projeto ? esc(String(c.projeto).replace(/\\/g, '/').split('/').filter(Boolean).pop()) : 'workspace sem projeto'} · ${c.quantas || 0} msg</small></span>
        <span class="conv-acoes">
          <button class="icone-btn mini" data-ren title="Renomear">${svg(ICO.lapis)}</button>
          <button class="icone-btn mini" data-del title="Apagar">${svg(ICO.lixo)}</button>
        </span>`;

      const titulo = $('.conv-titulo', el);
      el.onclick = e => {
        if (e.target.closest('.conv-acoes')) return;
        _codeConversas.forEach(x => { x.ativa = x.id === c.id; });
        _codeConversaAtiva = c.id;
        desenharConversas();
        _codeAtualizarExecucao();
        montarCodeHist(c.id);
      };

      $('[data-ren]', el).onclick = () => {
        el.classList.add('editando');
        titulo.contentEditable = 'true';
        titulo.focus();
        document.getSelection().selectAllChildren(titulo);
        const fim = async salvar => {
          titulo.contentEditable = 'false';
          el.classList.remove('editando');
          const novo = titulo.textContent.trim();
          if (salvar && novo && novo !== c.titulo) {
            await tenta('code_renomear_conversa', c.id, novo);
            c.titulo = novo;
            toast('Renomeada');
          }
          titulo.textContent = c.titulo || 'Conversa de código';
        };
        titulo.onkeydown = ev => {
          if (ev.key === 'Enter') { ev.preventDefault(); fim(true); }
          if (ev.key === 'Escape') { ev.preventDefault(); fim(false); }
        };
        titulo.onblur = () => fim(true);
      };

      $('[data-del]', el).onclick = async () => {
        if (_codeEstaPendente(c.id)) {
          toast('Espera essa execução terminar antes de apagar a sessão', 'erro');
          return;
        }
        const r = await modal({
          titulo: 'Apagar esta conversa de código?',
          texto: `"${c.titulo || 'Conversa de código'}" sai da lista e não volta.`,
          ok: 'Apagar', perigo: true,
        });
        if (!r) return;
        el.style.transition = 'opacity 160ms, transform 160ms';
        el.style.opacity = '0'; el.style.transform = 'translateX(-14px)';
        const apagou = await tenta('code_apagar_conversa', c.id);
        if (!apagou) { toast('Não consegui apagar esta sessão', 'erro'); return; }
        _codePendentes.delete(c.id);
        _codeTurnos.delete(c.id);
        setTimeout(async () => {
          await recarregarCodeConversas();
          if (c.ativa) {
            const proxima = _codeConversas.find(x => x.ativa) || _codeConversas[0];
            if (proxima) await montarCodeHist(proxima.id);
            else irPara('code', { forcar: true });
          }
        }, 170);
      };

      alvo.appendChild(el);
    });
    return;
  }

  const f = ESTADO.filtro.toLowerCase();
  let lista;
  if (f) {
    // Título primeiro (instantâneo); depois os achados no conteúdo, que o
    // Python devolve em buscarNoConteudo e entram aqui com o trecho.
    const porTitulo = ESTADO.conversas.filter(c => (c.titulo || '').toLowerCase().includes(f));
    const ids = new Set(porTitulo.map(c => c.id));
    const porConteudo = (_buscaConteudo.termo === f ? _buscaConteudo.itens : [])
      .filter(c => !ids.has(c.id));
    lista = porTitulo.concat(porConteudo);
    if (_buscaConteudo.termo !== f) buscarNoConteudo(f);
  } else if (ESTADO.verArquivadas) {
    lista = ESTADO.conversas.filter(c => c.arquivada);
  } else {
    lista = ESTADO.conversas.filter(c => !c.arquivada);
  }
  const arquivadas = f || ESTADO.verArquivadas ? [] : ESTADO.conversas.filter(c => c.arquivada);
  ESTADO.ordemVisivel = lista.map(c => c.id);

  if (!f && ESTADO.verArquivadas) {
    const cab = document.createElement('div');
    cab.className = 'lista-arquivadas-topo';
    cab.innerHTML = `<button type="button" class="icone-btn mini" data-voltar title="Voltar às conversas" aria-label="Voltar às conversas">${svg(ICO.volta)}</button>` +
      `<strong>Arquivadas</strong><small>${lista.length}</small>`;
    $('[data-voltar]', cab).onclick = () => { ESTADO.verArquivadas = false; desenharConversas(); };
    alvo.appendChild(cab);
    if (!lista.length) {
      const vazio = document.createElement('p');
      vazio.className = 'vazio-lista';
      vazio.textContent = 'Nada arquivado.';
      alvo.appendChild(vazio);
      return;
    }
  }

  if (!lista.length && !arquivadas.length) {
    alvo.innerHTML = `<p class="vazio-lista">${f
      ? (_buscaConteudo.termo === f ? 'Nada encontrado nas conversas.' : 'Procurando nas mensagens…')
      : 'Nenhuma conversa ainda.<br>Manda a primeira mensagem.'}</p>`;
    return;
  }

  let grupoAtual = null;
  lista.forEach((c, i) => {
    const g = f || ESTADO.verArquivadas ? null : (c.fixada ? 'Fixadas' : quando(c.mexida));
    if (g && g !== grupoAtual) {
      grupoAtual = g;
      const r = document.createElement('div');
      r.className = 'grupo-rot';
      r.textContent = g;
      alvo.appendChild(r);
    }
    alvo.appendChild(linhaConversa(c, i));
  });

  // Arquivadas ficam guardadas numa vista própria, como no ChatGPT.
  if (arquivadas.length) {
    const cab = document.createElement('button');
    cab.type = 'button';
    cab.className = 'grupo-rot grupo-arquivadas';
    cab.setAttribute('aria-expanded', 'false');
    cab.innerHTML = `${svg(ICO.arquivar)}<span>Arquivadas</span><small>${arquivadas.length}</small>`;
    cab.onclick = () => { ESTADO.verArquivadas = true; desenharConversas(); $('#conversas')?.scrollTo?.(0, 0); };
    alvo.appendChild(cab);
  }
  _ligarArrasteFixadas(alvo);
}

/* Estado da linha: tarefa rodando, esperando resposta a um cartão,
   tarefa pausada ou resposta nova ainda não vista. */
function _estadoConversa(c) {
  if (c.id === ESTADO.turnoCid) {
    const pergunta = typeof _perguntasUsuario !== 'undefined'
      && [..._perguntasUsuario.values()].some(p => p.origem !== 'code' && p.cid === c.id);
    return pergunta ? { cls: 'precisa', rot: 'Precisa de resposta' } : { cls: 'rodando', rot: 'Trabalhando' };
  }
  if (c.pendente) return { cls: 'pausada', rot: 'Pausada' };
  if (c.nao_lida && c.id !== ESTADO.atual) return { cls: 'nao-lida', rot: 'Não lida' };
  return null;
}

function _menuConversa(c, ancora, linha) {
  const itens = [
    { rotulo: c.fixada ? 'Desafixar' : 'Fixar', icone: ICO.alfinete, acao: () => linha._acoes.fixar() },
    { rotulo: 'Renomear', icone: ICO.lapis, acao: () => linha._acoes.renomear() },
    { rotulo: c.nao_lida ? 'Marcar como lida' : 'Marcar como não lida', icone: ICO.olho,
      acao: () => linha._acoes.lida() },
    { rotulo: 'Ramificar chat', sub: 'Cópia para seguir outro caminho', icone: ICO.refazer,
      acao: () => linha._acoes.ramificar() },
    { rotulo: 'Copiar como Markdown', icone: ICO.copiar, acao: () => linha._acoes.copiar() },
    { rotulo: c.arquivada ? 'Restaurar' : 'Arquivar', icone: ICO.arquivar, acao: () => linha._acoes.arquivar() },
    { rotulo: 'Apagar', icone: ICO.lixo, classe: 'perigo', acao: () => linha._acoes.apagar() },
  ];
  return abrirPop(ancora, itens, { classe: 'pop-conversa' });
}

/* Fixadas podem ser reordenadas arrastando (só elas, só entre elas). */
function _ligarArrasteFixadas(alvo) {
  const linhas = $$('.conv.fixada[draggable="true"]', alvo);
  if (linhas.length < 2) return;
  let arrastada = null;
  linhas.forEach(el => {
    el.addEventListener('dragstart', e => {
      arrastada = el; el.classList.add('arrastando');
      try { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', el.dataset.cid); } catch (_) {}
    });
    el.addEventListener('dragover', e => {
      if (!arrastada || arrastada === el) return;
      e.preventDefault();
      const r = el.getBoundingClientRect();
      el.parentNode.insertBefore(arrastada, e.clientY > r.top + r.height / 2 ? el.nextSibling : el);
    });
    el.addEventListener('dragend', async () => {
      if (!arrastada) return;
      arrastada.classList.remove('arrastando');
      arrastada = null;
      const ids = $$('.conv.fixada', alvo).map(x => x.dataset.cid);
      const ok = await tenta('ordenar_fixadas', ids);
      if (!ok) toast('Não consegui salvar a ordem', 'erro');
      ids.forEach((id, i) => { const c = ESTADO.conversas.find(x => x.id === id); if (c) c.ordem_fixa = i + 1; });
      await recarregarConversas();
    });
  });
}

/* Toast com "Desfazer" (arquivar). O toast comum some em 2,2 s; este fica 5 s. */
function toastDesfazer(msg, desfazer) {
  const caixa = $('#toasts');
  if (!caixa) return;
  const el = document.createElement('div');
  el.className = 'toast toast-acao';
  el.innerHTML = svg(ICO.check) + `<span>${esc(msg)}</span><button type="button">Desfazer</button>`;
  let feito = false;
  const sair = () => {
    if (!el.isConnected) return;
    el.classList.add('saindo');
    el.addEventListener('animationend', () => el.remove(), { once: true });
    setTimeout(() => el.remove(), 400);
  };
  el.querySelector('button').onclick = () => { if (feito) return; feito = true; sair(); desfazer(); };
  caixa.appendChild(el);
  setTimeout(sair, 5000);
}

// Busca no conteúdo das mensagens: atrasa um pouco pra não consultar a
// cada tecla, e descarta resposta velha se o termo já mudou.
const _buscaConteudo = { termo: '', itens: [], timer: null, pedido: '' };
function buscarNoConteudo(termo) {
  if (_buscaConteudo.pedido === termo) return;
  _buscaConteudo.pedido = termo;
  clearTimeout(_buscaConteudo.timer);
  _buscaConteudo.timer = setTimeout(async () => {
    const itens = await tenta('buscar_conversas', termo) || [];
    if (_buscaConteudo.pedido !== termo) return;
    _buscaConteudo.termo = termo;
    _buscaConteudo.itens = Array.isArray(itens) ? itens : [];
    if (!_naTelaCode && ESTADO.filtro.toLowerCase() === termo) desenharConversas();
  }, 220);
}

function linhaConversa(c, i) {
  const el = document.createElement('div');
  const estado = _estadoConversa(c);
  el.className = 'conv' + (c.id === ESTADO.atual ? ' ativa' : '')
    + (c.id === ESTADO.turnoCid ? ' executando' : '')
    + (estado ? ` estado-${estado.cls}` : '');
  el.dataset.cid = c.id;
  el.tabIndex = 0;
  el.setAttribute('role', 'button');
  if (c.id === ESTADO.turnoCid) el.title = 'A Emily está trabalhando nesta conversa';
  el.style.animationDelay = `${Math.min(i, 8) * 10}ms`;
  const posicao = (ESTADO.ordemVisivel || []).indexOf(c.id);
  el.innerHTML =
    `<span class="conv-titulo">${esc(c.titulo || 'Conversa nova')}</span>` +
    (c.pendente ? `<span class="conv-pendente" title="Tarefa interrompida; abra para decidir">${svg(ICO.wifi, 'ico')}</span>` : '') +
    `<span class="conv-meta">` +
      (estado ? `<span class="conv-estado conv-estado-${estado.cls}" title="${esc(estado.rot)}">` +
        `<i aria-hidden="true"></i><span>${estado.cls === 'nao-lida' ? '' : esc(estado.rot)}</span></span>` : '') +
      `<time class="conv-tempo" title="${esc(new Date((c.mexida || 0) * 1000).toLocaleString('pt-BR'))}">${esc(_tempoRelativo(c.mexida))}</time>` +
      (posicao >= 0 && posicao < 9 ? `<kbd class="conv-atalho" aria-hidden="true">Ctrl ${posicao + 1}</kbd>` : '') +
    `</span>
     <span class="conv-acoes">
       <button class="icone-btn mini" data-menu title="Mais opções" aria-label="Mais opções" aria-haspopup="menu">⋯</button>
       <button class="icone-btn mini${c.fixada ? ' ligado' : ''}" data-fix
         title="${c.fixada ? 'Desafixar' : 'Fixar no topo'}" aria-pressed="${c.fixada ? 'true' : 'false'}">${svg(ICO.alfinete)}</button>
       <button class="icone-btn mini" data-arq
         title="${c.arquivada ? 'Tirar do arquivo' : 'Arquivar'}">${svg(ICO.arquivar)}</button>
       <button class="icone-btn mini" data-ren title="Renomear">${svg(ICO.lapis)}</button>
       <button class="icone-btn mini" data-del title="Apagar">${svg(ICO.lixo)}</button>
     </span>`;
  if (c.fixada) { el.classList.add('fixada'); if (!ESTADO.filtro) el.draggable = true; }
  if (estado) el.setAttribute('aria-label', `${c.titulo || 'Conversa nova'}, ${estado.rot}`);
  if (c.trecho) {
    const t = document.createElement('span');
    t.className = 'conv-trecho';
    t.textContent = c.trecho;
    el.appendChild(t);
    el.classList.add('com-trecho');
  }

  const titulo = $('.conv-titulo', el);
  el.onclick = e => { if (!e.target.closest('.conv-acoes') && !el.classList.contains('editando')) abrirConversa(c.id); };
  el.onkeydown = e => {
    if (e.target !== el) return;
    if (e.key === 'Enter') { e.preventDefault(); abrirConversa(c.id); }
    if (e.key === 'F2') { e.preventDefault(); acoes.renomear(); }
    if (e.key === 'Delete') { e.preventDefault(); acoes.apagar(); }
    if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) { e.preventDefault(); _menuConversa(c, $('[data-menu]', el), el); }
  };
  el.oncontextmenu = e => {
    if (el.classList.contains('editando')) return;
    e.preventDefault();
    _menuConversa(c, $('[data-menu]', el), el);
  };
  titulo.ondblclick = e => { e.stopPropagation(); acoes.renomear(); };
  $('[data-menu]', el).onclick = e => { e.stopPropagation(); _menuConversa(c, e.currentTarget, el); };

  const acoes = el._acoes = {};
  acoes.fixar = async () => {
    const ok = await tenta('fixar_conversa', c.id, !c.fixada);
    if (!ok) return toast('Não consegui fixar', 'erro');
    toast(c.fixada ? 'Desafixada' : 'Fixada no topo');
    await recarregarConversas();
  };
  acoes.arquivar = async () => {
    const arquivar = !c.arquivada;
    const ok = await tenta('arquivar_conversa', c.id, arquivar);
    if (!ok) return toast('Não consegui arquivar', 'erro');
    if (arquivar) {
      toastDesfazer('Conversa arquivada', async () => {
        if (await tenta('arquivar_conversa', c.id, false)) await recarregarConversas();
        else toast('Não consegui desfazer', 'erro');
      });
      if (ESTADO.atual === c.id && !ESTADO.turnoId) voltarAoInicio();
    } else toast('Restaurada');
    await recarregarConversas();
  };
  acoes.lida = async () => {
    const ok = await tenta('marcar_nao_lida', c.id, !c.nao_lida);
    if (!ok) return toast('Não consegui marcar', 'erro');
    c.nao_lida = !c.nao_lida;
    await recarregarConversas();
  };
  acoes.ramificar = async () => {
    const novo = await tenta('ramificar_conversa', c.id, null);
    if (!novo) return toast('Não consegui ramificar este chat', 'erro');
    await recarregarConversas();
    toast('Chat ramificado');
    abrirConversa(novo);
  };
  acoes.copiar = async () => {
    const md = await tenta('conversa_markdown', c.id);
    if (!md) return toast('Nada para copiar', 'erro');
    const ok = await tenta('copiar', md);
    toast(ok ? 'Conversa copiada em Markdown' : 'Não consegui copiar', ok ? 'ok' : 'erro');
  };
  $('[data-fix]', el).onclick = acoes.fixar;
  $('[data-arq]', el).onclick = acoes.arquivar;

  /* Renomear é edição no lugar, não caixa de diálogo: renomear é ação
     leve e abrir modal pra isso é mais cliques do que a coisa vale.
     conversas.renomear() já existia no Python e nunca tinha sido ligada. */
  $('[data-ren]', el).onclick = acoes.renomear = () => {
    if (el.classList.contains('editando')) return;
    el.classList.add('editando');
    el.draggable = false;
    titulo.contentEditable = 'true';
    titulo.focus();
    document.getSelection().selectAllChildren(titulo);

    let terminou = false;
    const fim = async salvar => {
      if (terminou) return;
      terminou = true;
      titulo.contentEditable = 'false';
      el.classList.remove('editando');
      if (c.fixada && !ESTADO.filtro) el.draggable = true;
      const novo = titulo.textContent.trim();
      if (salvar && novo && novo !== c.titulo) {
        await tenta('renomear_conversa', c.id, novo);
        c.titulo = novo;
        toast('Renomeada');
      }
      titulo.textContent = c.titulo || 'Conversa nova';
    };
    titulo.onkeydown = ev => {
      if (ev.key === 'Enter') { ev.preventDefault(); fim(true); }
      if (ev.key === 'Escape') { ev.preventDefault(); fim(false); }
    };
    titulo.onblur = () => fim(true);
  };

  $('[data-del]', el).onclick = acoes.apagar = async () => {
    const r = await modal({
      titulo: 'Apagar esta conversa?',
      texto: `"${c.titulo || 'Conversa nova'}" sai da lista e não volta.`,
      ok: 'Apagar', perigo: true,
    });
    if (!r) return;
    el.style.transition = 'opacity 160ms, transform 160ms';
    el.style.opacity = '0'; el.style.transform = 'translateX(-14px)';
    await tenta('apagar_conversa', c.id);
    setTimeout(async () => {
      if (ESTADO.atual === c.id) { ESTADO.atual = null; irPara('inicio'); }
      await recarregarConversas();
    }, 170);
  };

  return el;
}

// Eventos que pertencem a um turno: o backend os marca com o cid do chat dono.
const EVENTOS_DO_TURNO = new Set([
  'status', 'msg', 'resposta', 'progresso', 'delta', 'imagem',
  'imagem_progresso', 'salvar', 'mensagem_persistida',
  'aprovacao', 'aprovacao_fim', 'turno_ao_vivo_inicio']);

let _revisaoNavegacaoChat = Date.now() * 1000;
let _sincronizandoInicio = null;

function voltarAoInicio() {
  const revisao = ++_revisaoNavegacaoChat;
  ESTADO.atual = null;
  emilyFecha();
  digitando(false);
  definirOcupada(false);
  irPara('inicio', { forcar: true });
  _sincronizandoInicio = tenta('ir_tela_inicial', revisao);
}

function voltarAoChat() {
  if (ESTADO.atual) return abrirConversa(ESTADO.atual);
  irPara('inicio');
}

async function abrirConversa(cid) {
  if (ESTADO.atual === cid && ESTADO.tela === 'chat' && !_restaurandoChat) return;
  const pedido = ++_navegacaoGeracao;
  const revisao = ++_revisaoNavegacaoChat;
  let msgs = await tenta('abrir_conversa', cid, revisao);
  if (pedido !== _navegacaoGeracao || msgs?.bloqueada) return;
  if (!Array.isArray(msgs)) return toast('Não consegui carregar o histórico. Tente abrir o chat novamente.', 'erro');
  ESTADO.atual = cid;
  const lida = (ESTADO.conversas || []).find(c => c.id === cid);
  if (lida?.nao_lida) { lida.nao_lida = false; tenta('marcar_nao_lida', cid, false); }
  emilyFecha();
  digitando(false);
  ESTADO.progresso = null;
  ESTADO.trechosAtividade = [];
  ESTADO.emilyBolhaDoTurno = null;
  ESTADO.respostaFinalTexto = '';
  ESTADO.acoesFimTarefa = [];
  ESTADO.sessaoTesteFocado = '';
  // O estado "ocupada" é do chat da tarefa; outro chat começa livre e o
  // replay abaixo o restaura se a tarefa for deste chat.
  definirOcupada(false);
  irPara('chat', { forcar: true });
  const carga = { cid, fila: [], terminou: false };
  _restaurandoChat = carga;

  desenharHistorico(msgs);
  const eventos = await tenta('turno_ao_vivo', cid);
  if (_restaurandoChat !== carga) return;
  // Se a resposta terminou entre as duas leituras, o primeiro histórico
  // pode ainda não contê-la. A leitura final também traz a trilha salva.
  if (carga.terminou || (!eventos?.length && ESTADO.turnoCid === cid)) {
    const atualizadas = await tenta('abrir_conversa', cid, revisao);
    if (_restaurandoChat !== carga) return;
    if (Array.isArray(atualizadas)) {
      msgs = atualizadas;
      desenharHistorico(msgs);
    }
  }
  _restaurandoChat = null;
  if (!carga.terminou) {
    const seq = Math.max(0, ...(eventos || []).map(ev => ev.d?.turno_seq || 0));
    const ultima = msgs.at(-1);
    const temRespostaSalva = [...(eventos || []), ...carga.fila].some(ev =>
      ev.e === 'mensagem_persistida' && ev.d.indice === ultima?.indice);
    if (!temRespostaSalva) {
      for (const { e, d } of [...(eventos || []), ...carga.fila]) {
        if (e === 'msg' && d.complemento && Number.isInteger(d.indice)) {
          $(`#fluxo-in .de-user[data-indice="${d.indice}"]`)?.remove();
        }
      }
    }
    const aplicar = ({ e, d }) => {
      if (temRespostaSalva && ['resposta', 'delta', 'mensagem_persistida'].includes(e)) return;
      if (e === 'msg' && d.complemento && Number.isInteger(d.indice)) {
        if (temRespostaSalva) return;
      } else if (e === 'msg' && (d.complemento || d.origem_voz) &&
          msgs.some(m => m.papel === 'user' && m.texto === d.texto)) return;
      window.Emily.on(e, d);
    };
    (eventos || []).forEach(aplicar);
    _replayChat = { cid, seq };
    carga.fila.filter(ev => !ev.d.turno_seq || ev.d.turno_seq > seq).forEach(aplicar);
    if (eventos?.length || carga.fila.length) return;
  }
  const geracao = _navegacaoGeracao;
  const pendencia = await tenta('turno_pendente', cid);
  if (geracao === _navegacaoGeracao && ESTADO.atual === cid && ESTADO.tela === 'chat' && pendencia?.pedido) {
    mostrarTurnoPendente(cid, pendencia);
  }
}

function mostrarContinuarTurnoParado(cid) {
  const fluxo = $('#fluxo-in');
  if (!fluxo || fluxo.querySelector('.continuar-turno-parado')) return;
  const linha = document.createElement('div');
  linha.className = 'continuar-turno-parado';
  const botao = document.createElement('button');
  botao.type = 'button';
  botao.className = 'btn pequeno';
  botao.textContent = 'Continuar';
  linha.appendChild(botao);
  fluxo.appendChild(linha);
  botao.onclick = async () => {
    botao.disabled = true;
    if (await tenta('continuar_turno_parado', cid)) linha.remove();
    else botao.disabled = false;
  };
}

function mostrarTurnoPendente(cid, pendencia) {
  if (pendencia.parado) {
    const fluxo = $('#fluxo-in');
    if (!fluxo || fluxo.querySelector('.continuar-turno-parado')) return;
    if (pendencia.trilha?.length) {
      const atividade = document.createElement('section');
      desenharTrilhaSalva(atividade, pendencia.trilha, ESTADO.trechosAtividade ||= []);
      if (atividade.childElementCount) {
        fluxo.appendChild(atividade);
        (ESTADO.trechosAtividade ||= []).push(atividade);
      }
    }
    mostrarContinuarTurnoParado(cid);
    return;
  }
  const fluxo = $('#fluxo-in');
  if (!fluxo || fluxo.querySelector('.turno-pendente')) return;
  const card = document.createElement('aside');
  card.className = 'turno-pendente';
  card.setAttribute('role', 'status');
  card.innerHTML = `<span class="turno-pendente-ico">${svg(ICO.wifi, 'ico')}</span>` +
    `<div class="turno-pendente-corpo"><strong>Tarefa interrompida</strong>` +
    `<span class="turno-pendente-passo"></span>` +
    `<small class="turno-pendente-aviso"></small>` +
    `<div class="turno-pendente-acoes"><button type="button" class="continuar">Continuar</button>` +
    `<button type="button" class="dispensar">Dispensar aviso</button></div></div>`;
  $('.turno-pendente-passo', card).textContent =
    `${pendencia.passo || 'Preparando resposta'} · ${pendencia.situacao || 'sem conclusão'}`;
  $('.turno-pendente-aviso', card).textContent = pendencia.conferir_acao
    ? 'Uma ação pode ter ocorrido. A Emily deve conferir o estado antes de repetir.'
    : 'A Emily aguardará sua decisão para continuar.';
  $('.continuar', card).onclick = () => {
    const entrada = $('#entrada');
    if (!entrada) return;
    entrada.value = 'Continue a tarefa anterior. Confira o estado atual antes de repetir qualquer ação.';
    ajustarEntrada();
    entrada.focus();
    card.remove();
  };
  $('.dispensar', card).onclick = async () => {
    if (await tenta('dispensar_turno_pendente', cid)) card.remove();
  };
  fluxo.appendChild(card);
  rolarFim();
}

// Árvore de mensagens: < 2/3 > em cima da resposta que tem outras versões.
function seletorVersoes(el, v) {
  const caixa = document.createElement('div');
  caixa.className = 'msg-versoes';
  caixa.setAttribute('role', 'group');
  caixa.setAttribute('aria-label', 'Versões desta resposta');
  const ir = async alvo => {
    if (alvo < 1 || alvo > v.total || alvo === v.atual) return;
    const r = await tenta('trocar_versao', ESTADO.atual, v.pedido, alvo);
    if (!r?.ok) return toast(r?.erro || 'Não consegui trocar de versão.', 'erro');
    desenharHistorico(r.mensagens || []);
    setTimeout(recarregarConversas, 300);
  };
  const seta = (txt, rot, alvo) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'icone-btn mini';
    b.textContent = txt;
    b.title = rot;
    b.setAttribute('aria-label', rot);
    b.disabled = alvo < 1 || alvo > v.total;
    b.onclick = () => ir(alvo);
    return b;
  };
  const rotulo = document.createElement('span');
  rotulo.className = 'msg-versoes-rot';
  rotulo.textContent = `${v.atual}/${v.total}`;
  caixa.append(seta('‹', 'Versão anterior', v.atual - 1), rotulo,
               seta('›', 'Próxima versão', v.atual + 1));
  el.prepend(caixa);
}

function desenharHistorico(msgs) {
  // A fila do composer é por chat: ao trocar de conversa, mostra a desta.
  if (typeof desenharFilaMensagens === 'function') desenharFilaMensagens();
  const alvo = $('#fluxo-in');
  if (alvo) {
    alvo.innerHTML = '';
    msgs.forEach(m => {
      const autor = (m.papel === 'assistant' || m.papel === 'emily') ? 'emily' : 'user';
      const bruto = m.texto || '';
      const texto = autor === 'emily'
        ? bruto.replace(/(?:^|\n\n)_Parei aqui, como você pediu\._\s*$/, '') : bruto;
      if (!texto && bruto && autor === 'emily') {
        if (m.trilha?.length) {
          const atividade = document.createElement('section');
          desenharTrilhaSalva(atividade, m.trilha);
          if (atividade.childElementCount) alvo.appendChild(atividade);
        }
        return;
      }
      const el = autor === 'user' && m.cartao?.perguntas?.length
        ? cartaoRespondidoNoChat(m.cartao, { indice: m.indice })
        : autor === 'user' && m.anexos?.length
        ? mensagemComAnexos(m.texto || '', m.anexos, { indice: m.indice })
        : novaMsg(autor, markdown(texto), { indice: m.indice });
      if (autor === 'emily') {
        fontesDaResposta(el, m.fontes);
        desenharTrilhaSalva(el, m.trilha);
      }
      if (autor === 'emily' && el && m.versoes?.total > 1) seletorVersoes(el, m.versoes);
      // Histórico não entra animado uma por uma: com 40 mensagens isso
      // vira uma cascata de dois segundos antes de dar pra ler.
      if (el) el.style.animation = 'none';
    });
    rolarFim();
  }
}

function desenharTrilhaSalva(el, trilha, trechosAtivos) {
  if (!el || !Array.isArray(trilha) || !trilha.length || el.dataset.trilhaRenderizada) return;
  el.dataset.trilhaRenderizada = '1';
  const concluida = el.classList.contains('msg');
  const historico = concluida ? document.createElement('details') : null;
  if (historico) {
    historico.className = 'historico-tarefa';
    const titulo = document.createElement('summary');
    const duracao = Number(el.dataset.duracaoTurno || 0);
    titulo.textContent = duracao >= 1000 ? `Trabalhou por ${_duracaoCurta(duracao)}` : 'Histórico da tarefa';
    historico.appendChild(titulo);
  }
  let trecho = [];
  for (const etapa of trilha) {
    if (etapa.tipo !== 'complemento') { trecho.push(etapa); continue; }
    if (!trecho.length || !Number.isInteger(etapa.indice)) continue;
    if (historico) {
      historico.appendChild(_painelTrilhaSalva(trecho));
      trecho = [];
      continue;
    }
    const mensagem = $(`#fluxo-in .de-user[data-indice="${etapa.indice}"]`);
    if (!mensagem) continue;
    if (mensagem.previousElementSibling?.dataset.antesDe === String(etapa.indice)) { trecho = []; continue; }
    const atividade = document.createElement('section');
    atividade.dataset.antesDe = String(etapa.indice);
    atividade.appendChild(_painelTrilhaSalva(trecho));
    mensagem.before(atividade);
    trechosAtivos?.push(atividade);
    trecho = [];
  }
  if (trecho.length) (historico || el).appendChild(_painelTrilhaSalva(trecho));
  // Como no Codex: o trabalho recolhido fica acima da resposta final.
  const corpo = el.querySelector(':scope > .msg-corpo');
  if (historico?.childElementCount > 1) corpo ? corpo.before(historico) : el.appendChild(historico);
}

function _painelTrilhaSalva(trecho) {
  const painel = document.createElement('section');
  painel.className = 'trilha-salva';
  for (const etapa of trecho) {
    if (etapa.tipo === 'fala') {
      if (etapa.texto) painel.appendChild(_comentarioProgresso(etapa.texto));
      continue;
    }
    const item = document.createElement('div');
    const nome = etapa.nome || 'ferramenta';
    item.className = 'passo passo-salvo';
    item.dataset.nome = nome;
    item.classList.toggle('falhou', !['Concluída', 'Concluído'].includes(etapa.situacao));
    item.textContent = `${_nomeBonito(nome).rotulo} · ${etapa.situacao || 'Sem resultado confirmado'}`;
    _grupoProgresso(painel, nome).querySelector('.grupo-detalhes').appendChild(item);
  }
  _atualizarGruposProgresso(painel);
  return painel;
}

async function novaConversa() {
  // No Emily Code, "novo" abre uma sessão de código limpa (fluxo separado).
  if (_naTelaCode) {
    const cid = await tenta('code_criar_conversa', '');
    if (!cid) { toast('Não consegui criar a sessão', 'erro'); return; }
    _codeConversaAtiva = cid;
    await recarregarCodeConversas();
    _codeConversas.forEach(c => { c.ativa = c.id === cid; });
    irPara('code', { forcar: true });
    $('#code-campo')?.focus();
    return;
  }
  const cid = await tenta('nova_conversa');
  if (cid?.bloqueada) return;
  ESTADO.atual = cid || null;
  emilyFecha();
  digitando(false);
  definirOcupada(false);
  irPara('inicio', { forcar: true });
  await recarregarConversas();
  $('#entrada')?.focus();
}

/* ════════════════════════════════════════════════════════════════
   COMPOSER
   ════════════════════════════════════════════════════════════════ */

function ajustarEntrada() {
  const t = $('#entrada');
  if (!t) return;
  t.style.height = 'auto';
  t.style.height = Math.min(t.scrollHeight, 200) + 'px';
  _atualizarBotaoEnviar();
}

/* Botão de enviar vira PARAR enquanto a Emily trabalha (como o Esc do Codex
   interrompe o turno). Com texto digitado ele volta a ser enviar: a mensagem
   entra no próximo passo da tarefa em andamento. */
const _ICO_ENVIAR = '<svg viewBox="0 0 24 24"><path d="M12 19V5M5 12l7-7 7 7"/></svg>';
const _ICO_PARAR = '<svg viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" stroke="none"/></svg>';

function _atualizarStatusTopo() {
  const box = $('#status');
  if (!box) return;
  const original = box.dataset.estadoOriginal || 'aguardando';
  const ativo = ESTADO.turnoId && original === 'aguardando';
  box.dataset.e = ativo || ESTADO.parando ? 'ocupada' : original;
  $('.status-txt', box).textContent = ESTADO.parando ? 'Parando'
    : ativo ? 'Trabalhando' : box.dataset.rotuloOriginal || 'Aguardando';
}

function _atualizarBotaoEnviar() {
  _atualizarStatusTopo();
  const botaoParar = $('#btn-parar-tarefa');
  if (botaoParar) {
    botaoParar.hidden = !ESTADO.turnoId;
    botaoParar.disabled = !!ESTADO.parando;
  }
  const b = $('#btn-enviar'), t = $('#entrada');
  if (!b || !t) return;
  const temTexto = !!t.value.trim() || ESTADO.anexos.length > 0;
  const nesteChat = ESTADO.turnoId && ESTADO.turnoCid === ESTADO.atual && ESTADO.tela === 'chat';
  const parar = (ESTADO.ocupada || nesteChat) && !temTexto;
  if (b.dataset.modo !== (parar ? 'parar' : 'enviar')) {
    b.dataset.modo = parar ? 'parar' : 'enviar';
    b.innerHTML = parar ? _ICO_PARAR : _ICO_ENVIAR;
    b.title = parar ? 'Parar (Esc duas vezes)' : 'Enviar (Enter)';
    b.setAttribute('aria-label', parar ? 'Parar a Emily' : 'Enviar mensagem');
  }
  const dica = typeof document !== 'undefined' ? document.querySelector?.('#composer .composer-dica') : null;
  if (dica) {
    const ctrl = ESTADO.app?.composer_enviar === 'ctrl_enter';
    const fila = ESTADO.app?.composer_durante_tarefa === 'fila';
    const ocupadaAqui = (ESTADO.ocupada || nesteChat) && !ESTADO.remoto;
    const env = ctrl ? 'Ctrl+Enter' : 'Enter';
    dica.textContent = ocupadaAqui
      ? (fila ? `${env} deixa na fila · Alt+${env} manda agora · Esc duas vezes para`
              : `${env} manda agora · ${ctrl ? 'Ctrl+Shift+Enter' : 'Ctrl+Enter'} deixa na fila · Esc duas vezes para`)
      : `${env} envia · ${ctrl ? 'Enter' : 'Shift+Enter'} quebra linha · Ctrl+V cola texto, imagens e arquivos`;
  }
  b.disabled = ESTADO.parando || (!parar && !temTexto);
}

function definirOcupada(ocupada) {
  ocupada = !!ocupada;
  if (ESTADO.ocupada === ocupada) return;
  ESTADO.ocupada = ocupada;
  if (!ocupada && !ESTADO.turnoId) ESTADO.parando = false;
  _atualizarBotaoEnviar();
}

function assumirTurnoAtivo(d) {
  if (d.turno_id && d.turno_id === ESTADO.turnoEncerrado) return false;
  const identificouTurno = d.turno_id && d.turno_id !== ESTADO.turnoId;
  const mudouChat = ESTADO.turnoCid !== d.cid;
  const solicitouParada = d.parado && !ESTADO.parando;
  if (identificouTurno) {
    ESTADO.turnoId = d.turno_id;
    ESTADO.turnoRevisao = (ESTADO.turnoRevisao || 0) + 1;
    ESTADO.parando = false;
  }
  if (d.parado) ESTADO.parando = true;
  if (mudouChat) { ESTADO.turnoCid = d.cid; desenharConversas(); }
  if (identificouTurno || mudouChat || solicitouParada) _atualizarBotaoEnviar();
  return true;
}

async function sincronizarTurnoAtivo() {
  if (document.hidden) return;
  const revisao = ESTADO.turnoRevisao;
  const ativo = await tenta('turno_ativo_estado');
  if (!ativo || revisao !== ESTADO.turnoRevisao) return;
  if (ativo.turno_id) assumirTurnoAtivo(ativo);
  else if (ESTADO.turnoId) window.Emily.on('turno_ao_vivo_fim', {
    cid: ESTADO.turnoCid, turno_id: ESTADO.turnoId, parado: !!ESTADO.parando, sincronizado: true,
  });
}

async function pararEmily() {
  if ((!ESTADO.ocupada && !ESTADO.turnoId) || ESTADO.parando) return;
  const turno = ESTADO.turnoId;
  const nesteChat = ESTADO.tela === 'chat' && (!turno || ESTADO.turnoCid === ESTADO.atual);
  ESTADO.parando = true;
  _atualizarBotaoEnviar();
  if (nesteChat) digitando(false);
  const rascunho = nesteChat ? ESTADO.emilyAberta : null;
  const r = await tenta('parar_tudo', turno || null);
  if (turno && ESTADO.turnoId !== turno) return;
  if (!r?.ok) {
    ESTADO.parando = false;
    _atualizarBotaoEnviar();
    if (ESTADO.ocupada || turno) toast('Não consegui parar agora.', 'erro');
    return;
  }
  if (rascunho?.isConnected && !rascunho.dataset.indice) rascunho.remove();
  if (!r.turno) { progresso('parada'); definirOcupada(false); }
}

/* Fila do composer (Ctrl+Enter durante uma tarefa): a mensagem espera o
   turno acabar e então sai sozinha. Fica só nesta janela e neste chat. */
function _emTarefaAqui() {
  return !ESTADO.remoto && (ESTADO.ocupada ||
    (ESTADO.turnoId && ESTADO.turnoCid === ESTADO.atual && ESTADO.tela === 'chat'));
}

function enfileirarMensagem(texto) {
  texto = String(texto || '').trim();
  if (!texto) return false;
  (ESTADO.filaMensagens ||= []).push({
    id: `${Date.now()}-${Math.random().toString(36).slice(2)}`, cid: ESTADO.atual || '', texto,
  });
  desenharFilaMensagens();
  return true;
}

function _enviarTextoDaFila(texto) {
  const t = $('#entrada');
  if (!t || ESTADO.parando) return false;
  // enviar() lê a caixa e os anexos antes do primeiro await; o rascunho
  // do Vitor volta logo depois, intacto.
  const rascunho = t.value, anexos = ESTADO.anexos;
  t.value = texto; ESTADO.anexos = [];
  const envio = enviar();
  ESTADO.anexos = anexos;
  if (!t.value) t.value = rascunho;
  ajustarEntrada();
  return envio;
}

function enviarDaFila(id) {
  const fila = ESTADO.filaMensagens || [];
  const item = fila.find(i => i.id === id);
  if (!item || item.cid !== (ESTADO.atual || '') || ESTADO.tela !== 'chat') return false;
  ESTADO.filaMensagens = fila.filter(i => i !== item);
  desenharFilaMensagens();
  return _enviarTextoDaFila(item.texto);
}

function _seguirFilaMensagens(cid) {
  const proxima = (ESTADO.filaMensagens || []).find(i => i.cid === cid);
  if (!proxima) return;
  setTimeout(() => {
    if (ESTADO.ocupada || ESTADO.turnoId || ESTADO.atual !== cid || ESTADO.tela !== 'chat') return;
    enviarDaFila(proxima.id);
  }, 500);
}

function desenharFilaMensagens() {
  const caixa = $('#composer-caixa');
  if (!caixa) return;
  let lista = $('#fila-mensagens');
  const itens = (ESTADO.filaMensagens || []).filter(i => i.cid === (ESTADO.atual || ''));
  if (!itens.length) { if (lista) lista.hidden = true; return; }
  if (!lista) {
    lista = document.createElement('div');
    lista.id = 'fila-mensagens';
    lista.className = 'fila-mensagens';
    lista.setAttribute('role', 'list');
    lista.setAttribute('aria-label', 'Mensagens na fila');
    caixa.before(lista);
  }
  lista.hidden = false;
  lista.innerHTML = itens.map(i =>
    `<div class="fila-item" role="listitem" data-id="${esc(i.id)}">` +
      `<span class="fila-marca" aria-hidden="true">↳</span>` +
      `<span class="fila-texto" title="${esc(i.texto)}">${esc(i.texto)}</span>` +
      `<button type="button" class="fila-btn fila-agora" data-acao="agora" title="Enviar agora">Enviar agora</button>` +
      `<button type="button" class="fila-btn" data-acao="editar" title="Editar">Editar</button>` +
      `<button type="button" class="fila-btn fila-tirar" data-acao="tirar" title="Tirar da fila" aria-label="Tirar da fila">×</button>` +
    `</div>`).join('');
  lista.querySelectorAll('.fila-item').forEach(linha => {
    const id = linha.dataset.id;
    linha.querySelectorAll('.fila-btn').forEach(btn => { btn.onclick = () => {
      const acao = btn.dataset.acao;
      if (acao === 'agora') { enviarDaFila(id); return; }
      const item = (ESTADO.filaMensagens || []).find(i => i.id === id);
      ESTADO.filaMensagens = (ESTADO.filaMensagens || []).filter(i => i.id !== id);
      if (acao === 'editar' && item) {
        const t = $('#entrada');
        if (t) { t.value = t.value.trim() ? `${item.texto}\n${t.value}` : item.texto; ajustarEntrada(); t.focus(); }
      }
      desenharFilaMensagens();
    }; });
  });
}


const ANEXO_MAX_QTDE = 12;
const ANEXO_MAX_BYTES = 25 * 1024 * 1024;

function tamanhoLegivel(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function adicionarAnexos(novos) {
  let adicionados = 0;
  for (const anexo of (novos || [])) {
    if (anexo?.erro === 'arquivo_grande') {
      toast(`${anexo.nome || 'Arquivo'} passa do limite de 25 MB`, 'erro');
      continue;
    }
    if (!anexo?.caminho) continue;
    if (Number(anexo.tamanho || 0) > ANEXO_MAX_BYTES) {
      toast(`${anexo.nome || 'Arquivo'} passa do limite de 25 MB`, 'erro');
      continue;
    }
    const repetido = ESTADO.anexos.some(a => a.caminho === anexo.caminho);
    if (repetido) continue;
    if (ESTADO.anexos.length >= ANEXO_MAX_QTDE) {
      toast(`Dá pra enviar no máximo ${ANEXO_MAX_QTDE} anexos por vez`, 'erro');
      break;
    }
    ESTADO.anexos.push(anexo);
    adicionados++;
  }
  if (adicionados) {
    desenharAnexos();
    ajustarEntrada();
  }
  return adicionados;
}

function arquivoEmBase64(arquivo) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(String(fr.result || '').split(',', 2)[1] || '');
    fr.onerror = () => reject(fr.error || new Error('Falha ao ler o arquivo'));
    fr.readAsDataURL(arquivo);
  });
}

async function anexarArquivosWeb(arquivos, origem = 'selecionados', silencioso = false) {
  const lista = [...(arquivos || [])].filter(Boolean);
  if (!lista.length) return 0;
  let adicionados = 0;
  for (const arquivo of lista) {
    if (ESTADO.anexos.length >= ANEXO_MAX_QTDE) {
      toast(`Dá pra enviar no máximo ${ANEXO_MAX_QTDE} anexos por vez`, 'erro');
      break;
    }
    if (Number(arquivo.size || 0) > ANEXO_MAX_BYTES) {
      toast(`${arquivo.name || 'Arquivo'} passa do limite de 25 MB`, 'erro');
      continue;
    }
    try {
      const b64 = await arquivoEmBase64(arquivo);
      const salvo = await tenta(
        'salvar_colado', b64, arquivo.name || '', arquivo.type || '', { __teto: 30000 });
      if (salvo?.caminho) adicionados += adicionarAnexos([salvo]);
      else if (!silencioso) toast(`Não consegui anexar ${arquivo.name || 'o arquivo'}`, 'erro');
    } catch (erro) {
      console.error(`[emily] falha ao anexar arquivo ${origem}`, erro);
      if (!silencioso) toast(`Não consegui ler ${arquivo.name || 'o arquivo'}`, 'erro');
    }
  }
  return adicionados;
}

async function anexarImagemClipboardNativo() {
  const resultado = await tenta('colar_imagem_nativa', { __teto: 15000 });
  if (resultado?.anexo?.caminho) return adicionarAnexos([resultado.anexo]) > 0;
  if (resultado?.erro === 'arquivo_grande') {
    toast('A imagem do clipboard passa do limite de 25 MB', 'erro');
    return true;
  }
  return false;
}

function extensaoImagemMime(mime) {
  const mapa = {
    'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp',
    'image/gif': 'gif', 'image/bmp': 'bmp', 'image/svg+xml': 'svg',
  };
  return mapa[String(mime || '').toLowerCase()] || 'png';
}

/* Chromium/WebView2 às vezes omite a imagem de clipboardData, mas ainda a
   disponibiliza pela Clipboard API moderna. A chamada precisa nascer do gesto
   de Ctrl+V; por isso este fallback é iniciado dentro do próprio handler. */
async function anexarImagensClipboardApi() {
  if (!navigator.clipboard?.read) return false;
  try {
    const itens = await navigator.clipboard.read();
    const arquivos = [];
    for (const item of itens) {
      const mime = (item.types || []).find(t => String(t).toLowerCase().startsWith('image/'));
      if (!mime) continue;
      const blob = await item.getType(mime);
      arquivos.push(new File(
        [blob], `imagem-colada.${extensaoImagemMime(mime)}`, { type: mime }));
      if (arquivos.length >= ANEXO_MAX_QTDE) break;
    }
    return arquivos.length
      ? (await anexarArquivosWeb(arquivos, 'da API do clipboard', true)) > 0
      : false;
  } catch (erro) {
    console.debug('[emily] Clipboard API não expôs a imagem', erro);
    return false;
  }
}

/* WhatsApp Web/Desktop pode copiar somente text/html com uma tag <img>, sem
   FileList nem item image/*. Data URLs e blob URLs acessíveis pela WebView são
   convertidos de volta em File. URLs http(s) não são baixadas aqui para não
   disparar imagens remotas/rastreadores presentes em qualquer HTML copiado. */
async function anexarImagensDoHtmlClipboard(html) {
  if (!html || !/<img\b/i.test(html)) return false;
  try {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const fontes = [...doc.querySelectorAll('img[src]')]
      .map(img => img.getAttribute('src') || '')
      .filter(src => /^data:image\//i.test(src) || /^blob:/i.test(src))
      .slice(0, ANEXO_MAX_QTDE);
    const arquivos = [];
    for (const src of fontes) {
      try {
        const resposta = await fetch(src);
        const blob = await resposta.blob();
        if (!blob.type?.toLowerCase().startsWith('image/')) continue;
        arquivos.push(new File(
          [blob], `imagem-colada.${extensaoImagemMime(blob.type)}`, { type: blob.type }));
      } catch (erro) {
        console.debug('[emily] imagem do HTML do clipboard inacessível', erro);
      }
    }
    return arquivos.length
      ? (await anexarArquivosWeb(arquivos, 'do HTML do clipboard', true)) > 0
      : false;
  } catch (erro) {
    console.debug('[emily] não consegui interpretar o HTML do clipboard', erro);
    return false;
  }
}

function desenharAnexos() {
  const box = $('#anexos');
  box.innerHTML = '';
  box.hidden = !ESTADO.anexos.length;
  ESTADO.anexos.forEach((a, i) => {
    const el = document.createElement('div');
    el.className = 'anexo';
    el.innerHTML = (a.previa
      ? `<img src="${a.previa}" alt="">`
      : svg(ICO.pasta, 'anexo-ico')) +
      `<span class="anexo-nome" title="${esc(a.nome)}">${esc(a.nome)}</span>
       ${a.tamanho ? `<small class="anexo-tamanho">${tamanhoLegivel(a.tamanho)}</small>` : ''}
       <button class="icone-btn mini">${svg(ICO.x)}</button>`;
    el.querySelector('button').onclick = () => {
      ESTADO.anexos.splice(i, 1); desenharAnexos(); ajustarEntrada();
    };
    box.appendChild(el);
  });
}

async function enviar() {
  // O painel do agente visual marca a origem do próximo envio (uma vez só).
  const origem = ESTADO.origemEnvio || 'digitado';
  ESTADO.origemEnvio = null;
  if (ESTADO.tela === 'inicio' && _sincronizandoInicio) {
    const geracao = _navegacaoGeracao;
    const sincronizacao = _sincronizandoInicio;
    const ok = await sincronizacao;
    if (geracao !== _navegacaoGeracao) return;
    if (!ok) {
      toast('Não consegui abrir um chat novo. Clique na casinha para tentar novamente.', 'erro');
      return;
    }
    if (_sincronizandoInicio === sincronizacao) _sincronizandoInicio = null;
  }
  const t = $('#entrada');
  const texto = t.value.trim();
  if (ESTADO.parando || (!texto && !(origem === 'digitado' && ESTADO.anexos.length))) return;
  if (perguntaNoComposer('chat')) return responderPerguntaNoComposer('chat', t, texto);
  // A primeira bolha pode montar o chat; depois disso, só o envio ainda
  // visível pode adotar o ID devolvido pela ponte.
  const aindaAqui = geracao => geracao === _navegacaoGeracao && ESTADO.tela === 'chat';
  const complemento = !ESTADO.remoto && (ESTADO.turnoCid
    ? ESTADO.turnoCid === ESTADO.atual : ESTADO.ocupada && ESTADO.tela === 'chat');
  if (!ESTADO.remoto && ESTADO.turnoCid && ESTADO.turnoCid !== ESTADO.atual) {
    toast('Tem uma tarefa rodando em outro chat. Volta lá pra mandar um complemento.');
    return;
  }

  const cidOrigem = ESTADO.atual || '';
  const turnoEsperado = complemento ? ESTADO.turnoId : null;
  const requisicaoId = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const anexos = origem === 'digitado' ? ESTADO.anexos.slice() : [];
  if (anexos.length) {
    if (ESTADO.enviandoAnexos) return;
    if (!complemento) ESTADO.ultimoPedido = texto;
    const bolha = mensagemComAnexos(texto, anexos, { complemento, requisicaoId, entrega: complemento });
    const geracao = _navegacaoGeracao;
    if (!complemento) digitando(true);
    ESTADO.enviandoAnexos = true;
    let cid;
    try {
      cid = await tenta('enviar_arquivos', anexos.map(a => a.caminho), texto, cidOrigem, turnoEsperado, requisicaoId);
    } finally {
      ESTADO.enviandoAnexos = false;
    }
    if (!aindaAqui(geracao)) { recarregarConversas(); return; }
    if (cid?.codigo === 'turno_expirou') {
      bolha?.remove();
      toast(cid.erro, 'erro');
      return;
    }
    if (cid) {
      ESTADO.atual = cid;
      if (t.value.trim() === texto) { t.value = ''; ajustarEntrada(); }
      ESTADO.anexos = ESTADO.anexos.filter(a => !anexos.includes(a));
      desenharAnexos();
    } else {
      bolha?.remove();
      if (!complemento) digitando(false);
      toast('Não consegui confirmar os anexos. Confere o arquivo e o chat antes de reenviar.');
    }
    setTimeout(recarregarConversas, 1400);
    return;
  }

  if (texto) {
    if (!complemento) ESTADO.ultimoPedido = texto;
    const bolha = novaMsg('user', markdown(texto), { complemento, requisicaoId, entrega: complemento && !ESTADO.remoto });
    const geracao = _navegacaoGeracao;
    t.value = ''; ajustarEntrada();
    if (ESTADO.remoto) {
      // MODO REMOTO: o comando é executado pela Emily do CELULAR. A resposta
      // chega pelo evento “msg” (autor emily) que o backend empurra quando
      // o app responde. Teto de 150s (a Emily do celular pode demorar).
      digitando(true);
      let r = null;
      try { r = await tenta('enviar', texto, true, 'digitado', requisicaoId); }
      catch (e) { r = { ok: false, erro: String(e.message || e) }; }
      if (!r) r = await tenta('enviar', texto, true, 'digitado', requisicaoId,
                              { __teto: 30000 });
      if (!aindaAqui(geracao)) { recarregarConversas(); return; }
      if (typeof r === 'string') ESTADO.atual = r;
      else if (r && r.cid) ESTADO.atual = r.cid;
      if (!r) {
        digitando(false);
        toast('Não consegui confirmar o envio ao celular. Confira a conversa antes de reenviar.', 'erro');
      }
      if (r && r.erro) {
        digitando(false);
        novaMsg('emily', markdown(r.erro));
      }
      // Sem erro: digitando continua até a resposta chegar por push.
      setTimeout(recarregarConversas, 1400);
      return;
    }
    if (!complemento) { digitando(true); definirOcupada(true); }
    // O enviar() agora devolve o cid da conversa (criado na primeira mensagem)
    // — é ele que ata esta sessão à conversa, pra o ESTADO.atual saber qual é.
    let cid = await tenta('enviar', texto, false, origem, requisicaoId, cidOrigem, turnoEsperado);
    if (!cid) cid = await tenta('enviar', texto, false, origem, requisicaoId, cidOrigem, turnoEsperado,
                                 { __teto: 30000 });
    if (!aindaAqui(geracao)) { recarregarConversas(); return; }
    if (cid?.codigo === 'turno_expirou') {
      if (!t.value) { t.value = texto; ajustarEntrada(); }
      bolha?.remove();
      toast(cid.erro, 'erro');
      return;
    }
    if (cid) ESTADO.atual = cid;
    else {
      // A ponte pode perder somente o ACK depois de salvar o pedido.
      // Não apagar a bolha nem reenviar com outro ID: isso duplicaria ações.
      toast('Não consegui confirmar o envio. Reabra a conversa para conferir antes de reenviar.', complemento ? undefined : 'erro');
      if (!complemento) { digitando(false); definirOcupada(false); }
      return;
    }
    // O título vem do Python (LLM) e leva um instante; recarrega depois.
    setTimeout(recarregarConversas, 1400);
  } else {
    t.value = ''; ajustarEntrada();
  }
}

/* ════════════════════════════════════════════════════════════════
   EMILY CODE — modais de pergunta e permissão
   O Python manda 'emily_code' com {tipo: 'pergunta'|'permissao'}. Aqui
   monta um modal bonito; a resposta volta pro Python.
   ════════════════════════════════════════════════════════════════ */

// True quando a tela do Emily Code está visível (respostas vão pro terminal).
let _naTelaCode = false;

/* Cartão de aprovação (permissoes.py): Permitir, Sempre, Negar.
   Mesmo lugar e estilo da pergunta da tarefa; a ação fica parada até responder. */
function mostrarAprovacao(d) {
  if (!d?.id) return;
  document.getElementById('aprovacao-emily')?.remove();
  const cartao = document.createElement('aside');
  cartao.id = 'aprovacao-emily';
  cartao.className = 'pergunta-usuario aprovacao-emily';
  cartao.dataset.ticket = d.id;
  cartao.setAttribute('role', 'alertdialog');
  cartao.setAttribute('aria-modal', 'false');
  cartao.setAttribute('aria-label', d.titulo || 'Permitir esta ação?');
  cartao.innerHTML = `
    <div class="pergunta-usuario-topo"><span class="pergunta-usuario-icone">${svg(ICO.escudo)}</span>
      <span>Emily pede permissão</span></div>
    <h3>${esc(d.titulo || 'Permitir esta ação?')}</h3>
    ${d.motivo ? `<p>${esc(d.motivo)}</p>` : ''}
    <pre class="aprovacao-detalhe">${esc(d.detalhe || '')}</pre>
    <div class="pergunta-usuario-acoes">
      <button type="button" class="aprovacao-nao">Negar</button>
      ${d.sempre ? `<button type="button" class="aprovacao-sempre" title="${esc(d.sempre)}">Sempre permitir</button>` : ''}
      ${d.chat ? `<button type="button" class="aprovacao-chat" title="${esc(d.chat)}">Liberar neste chat</button>` : ''}
      <button type="button" class="pergunta-enviar aprovacao-sim">Permitir</button>
    </div>`;
  document.body.appendChild(cartao);
  const responder = async resposta => {
    cartao.querySelectorAll('button').forEach(b => { b.disabled = true; });
    const ok = await tenta('responder_aprovacao', d.id, resposta);
    cartao.remove();
    if (!ok) toast('Esse pedido já expirou.', 'erro');
  };
  cartao.querySelector('.aprovacao-sim').onclick = () => responder('sim');
  cartao.querySelector('.aprovacao-nao').onclick = () => responder('nao');
  cartao.querySelector('.aprovacao-sempre')?.addEventListener('click', () => responder('sempre'));
  cartao.querySelector('.aprovacao-chat')?.addEventListener('click', () => responder('chat'));
  cartao.onkeydown = e => { if (e.key === 'Escape') { e.preventDefault(); responder('nao'); } };
  cartao.querySelector('.aprovacao-sim').focus();
}

function perguntaNoComposer(origem) {
  return [..._perguntasUsuario.values()].find(p => p.responderNoChat && p.origem === origem && perguntaNestaConversa(p));
}

function perguntaNestaConversa(p) {
  return p.origem === 'code' ? ESTADO.tela === 'code' && p.cid === (_codeConversaAtiva || '')
    : ['chat', 'inicio'].includes(ESTADO.tela) && p.cid === (ESTADO.atual || '');
}

function atualizarPerguntasUsuario() {
  const candidatas = [..._perguntasUsuario.values()].filter(p => !p.minimizada && perguntaNestaConversa(p));
  const expandida = candidatas.find(p => p.id === _perguntaExpandida) || candidatas.at(-1);
  for (const p of _perguntasUsuario.values()) {
    const aqui = perguntaNestaConversa(p);
    p.painel.hidden = expandida !== p;
    p.atalho.hidden = !p.painel.hidden;
    p.atalho.querySelector('small').textContent = !aqui ? 'Voltar à conversa da tarefa'
      : p.responderNoChat ? 'Enviar no chat responde à pergunta' : 'Abrir cartão';
  }
  // No chat, o cartão aberto toma o lugar da caixa de texto (como no Codex):
  // a conversa acima continua visível e não há dois campos competindo.
  const composer = document.getElementById('composer');
  const caixa = document.getElementById('composer-caixa');
  let noComposer = false;
  for (const p of _perguntasUsuario.values()) {
    const vai = !!(composer && caixa && p.origem === 'chat' && !p.painel.hidden && perguntaNestaConversa(p));
    if (vai) {
      if (p.painel.parentNode !== composer) composer.insertBefore(p.painel, caixa);
      noComposer = true;
    } else if (p.painel.parentNode !== p.el) p.el.prepend(p.painel);
    p.painel.classList.toggle('no-composer', vai);
  }
  composer?.classList.toggle('com-pergunta', noComposer);
  if (ESTADO.tela === 'code') _codeAtualizarExecucao();
}

// A linha do chat mostra "Precisa de resposta" enquanto o cartão está aberto.
function _repintarListaPorPergunta() {
  if (typeof desenharConversas !== 'function' || typeof _naTelaCode === 'undefined' || _naTelaCode) return;
  try { desenharConversas(); } catch (_) { /* lista é enfeite aqui */ }
}

function fecharPerguntaUsuario(id) {
  const p = _perguntasUsuario.get(id);
  if (!p) return;
  const focoDentro = p.el.contains(document.activeElement) || p.painel.contains(document.activeElement);
  p.painel.remove();
  p.el.remove();
  _perguntasUsuario.delete(id);
  atualizarPerguntasUsuario();
  _repintarListaPorPergunta();
  if (focoDentro && perguntaNestaConversa(p)) $(p.origem === 'code' ? '#code-campo' : '#entrada')?.focus();
}

async function enviarRespostaPergunta(p, resposta) {
  if (p.enviando || !_perguntasUsuario.has(p.id)) return false;
  p.enviando = true;
  const controles = [...p.el.querySelectorAll('button, textarea, input'), ...p.painel.querySelectorAll('button, textarea, input')];
  controles.forEach(el => { el.disabled = true; });
  try {
    const ok = await tenta('responder_pergunta_usuario', p.id, resposta, p.origem, p.cid);
    if (ok) fecharPerguntaUsuario(p.id);
    else toast('Não consegui confirmar essa resposta. Seu texto não foi apagado.', 'erro');
    return !!ok;
  } finally {
    p.enviando = false;
    controles.forEach(el => { el.disabled = false; });
  }
}

async function responderPerguntaNoComposer(origem, campo, texto) {
  const p = perguntaNoComposer(origem);
  if (!p) return false;
  if (!texto || (origem === 'chat' && ESTADO.anexos.length)) {
    toast('A resposta à pergunta precisa ser texto. Tire os anexos do envio antes de responder.');
    return true;
  }
  if (texto.length > 2000) {
    toast('A resposta à pergunta pode ter até 2.000 caracteres.');
    return true;
  }
  if (await enviarRespostaPergunta(p, texto) && campo.value.trim() === texto) {
    campo.value = '';
    if (origem === 'chat') ajustarEntrada();
  }
  return true;
}

// Perguntas do cartão: o formato novo (1 a 3, opções com descrição) e o
// antigo (uma pergunta, opções em texto) viram a mesma lista.
function _perguntasDoCartao(d) {
  const opcao = o => typeof o === 'string' ? { rotulo: o, descricao: '' }
    : { rotulo: String(o?.rotulo || ''), descricao: String(o?.descricao || '') };
  if (Array.isArray(d.perguntas) && d.perguntas.length) {
    return d.perguntas.slice(0, 3).map((q, i) => ({
      id: String(q?.id || `p${i + 1}`), titulo: String(q?.titulo || ''),
      pergunta: String(q?.pergunta || ''), secreta: !!q?.secreta,
      opcoes: (Array.isArray(q?.opcoes) ? q.opcoes : []).slice(0, 4).map(opcao).filter(o => o.rotulo),
      recomendar: !!q?.recomendar_primeira,
    }));
  }
  return [{ id: 'p1', titulo: '', pergunta: String(d.pergunta || ''), secreta: false,
    opcoes: (Array.isArray(d.opcoes) ? d.opcoes : []).slice(0, 4).map(opcao).filter(o => o.rotulo),
    recomendar: !!d.recomendar_primeira }];
}

// Cartão já respondido, no histórico: uma linha que abre as perguntas e respostas.
function htmlCartaoRespondido(c) {
  const lista = Array.isArray(c?.perguntas) ? c.perguntas : [];
  const n = lista.length;
  const titulo = c?.pulada ? (n > 1 ? `Pulou ${n} perguntas` : 'Pulou a pergunta')
    : c?.tipo === 'login' ? 'Pediu sua ajuda no navegador'
    : n > 1 ? `Perguntou ${n} coisas` : 'Perguntou 1 coisa';
  const itens = lista.map(q => `<li><span class="cr-pergunta">${q.titulo ? `<b>${esc(q.titulo)}</b>` : ''}${esc(q.pergunta || '')}</span>
    <span class="cr-resposta${q.resposta ? '' : ' vazia'}">${esc(q.resposta || 'Sem resposta')}</span></li>`).join('');
  return `<details class="cartao-respondido"><summary>${svg(ICO.chat)}<span>${esc(titulo)}</span>${svg(ICO.seta, 'cr-seta')}</summary>
    <ul>${itens}</ul>${c?.livre ? `<p class="cr-livre">${esc(c.livre)}</p>` : ''}</details>`;
}

function cartaoRespondidoNoChat(cartao, opcoes) {
  const el = novaMsg('user', htmlCartaoRespondido(cartao), opcoes);
  el?.classList.add('msg-cartao');
  return el;
}

function mostrarPerguntaUsuario(d) {
  if (!d?.id || _perguntasUsuario.has(d.id)) return;
  const area = $('#perguntas-usuario') || document.body.appendChild(Object.assign(document.createElement('div'), { id: 'perguntas-usuario' }));
  const el = document.createElement('div');
  el.className = 'pergunta-item';
  const cartao = document.createElement('aside');
  cartao.className = 'pergunta-usuario';
  cartao.dataset.ticket = d.id;
  cartao.setAttribute('role', 'dialog');
  cartao.setAttribute('aria-modal', 'false');
  cartao.setAttribute('aria-labelledby', `pergunta-titulo-${d.id}`);
  const login = d.tipo === 'login';
  const origem = d.origem === 'code' ? 'code' : 'chat';
  const perguntas = _perguntasDoCartao(d);
  const estruturada = Array.isArray(d.perguntas) && d.perguntas.length > 0;
  const n = perguntas.length;
  const idc = esc(d.id);
  const subtitulo = (origem === 'code' ? 'Emily Code · ' : '') + 'Tarefa aguardando' + (n > 1 ? ` · ${n} perguntas` : '');
  cartao.innerHTML = `
    <header class="pergunta-usuario-topo">
      <span class="pergunta-usuario-icone" aria-hidden="true">${svg(login ? ICO.globo : ICO.chat)}</span>
      <div><strong id="pergunta-titulo-${idc}">${login ? 'Preciso que você faça login' : 'Preciso da sua resposta'}</strong>
        <small>${esc(subtitulo)}</small></div>
      <div class="pergunta-pager"${n > 1 ? '' : ' hidden'}>
        <button type="button" class="pergunta-ant" aria-label="Pergunta anterior">‹</button>
        <span class="pergunta-pos" aria-live="polite">1 de ${n}</span>
        <button type="button" class="pergunta-prox" aria-label="Próxima pergunta">›</button>
      </div>
      <button type="button" class="pergunta-minimizar" title="Minimizar pergunta" aria-label="Minimizar pergunta">−</button>
    </header>
    <div class="pergunta-corpo" tabindex="0" aria-label="Pergunta e opções">
      ${perguntas.map((q, i) => `
      <section class="pergunta-pagina" data-pagina="${i}"${i ? ' hidden' : ''}>
        ${q.titulo ? `<span class="pergunta-chip">${esc(q.titulo)}</span>` : ''}
        <div class="pergunta-texto">${esc(q.pergunta || 'Como devo continuar?')}</div>
        ${login && i === 0 ? '<p>Faça o login no navegador interno. Não envie senha ou código por aqui.</p>' : ''}
        ${q.opcoes.length ? `<div class="pergunta-opcoes" role="group" aria-label="Respostas sugeridas">${q.opcoes.map((o, j) =>
          `<button type="button" data-opcao="${j}" class="pergunta-opcao" style="--i:${j}" aria-pressed="false"><span class="pergunta-num" aria-hidden="true">${j + 1}</span><span class="pergunta-rotulo">${esc(o.rotulo)}${j === 0 && q.recomendar ? '<small>Recomendada</small>' : ''}${o.descricao ? `<span class="pergunta-desc"> ${esc(o.descricao)}</span>` : ''}</span></button>`).join('')}</div>` : ''}
      </section>`).join('')}
    </div>
    <form class="pergunta-rodape">
      ${perguntas.map((q, i) => `
      <div class="pergunta-outra" data-pagina="${i}"${i ? ' hidden' : ''}>
        <label for="pergunta-resposta-${idc}-${i}">${q.opcoes.length ? 'Outra resposta' : login ? 'Algo que eu precise saber? (opcional)' : 'Sua resposta'}</label>
        ${q.secreta
          ? `<input type="password" id="pergunta-resposta-${idc}-${i}" maxlength="2000" autocomplete="off" placeholder="Fica escondida no histórico">`
          : `<textarea id="pergunta-resposta-${idc}-${i}" rows="2" maxlength="2000" placeholder="${q.opcoes.length ? 'Escreva se nenhuma opção servir…' : 'Digite aqui…'}"></textarea>`}
      </div>`).join('')}
      <div class="pergunta-usuario-acoes">
        ${login ? '<button type="button" class="pergunta-ver-nav">Assumir o navegador</button>' : ''}
        <button type="button" class="pergunta-chat">Responder no chat</button>
        <span class="pergunta-espaco"></span>
        ${estruturada ? '<button type="button" class="pergunta-pular" title="A Emily segue com o melhor julgamento dela">Pular</button>' : ''}
        <button type="button" class="pergunta-voltar" hidden>Voltar</button>
        <button type="submit" class="pergunta-enviar">${login ? 'Pronto, pode continuar' : n > 1 ? 'Continuar' : 'Enviar resposta'}</button>
      </div>
    </form>`;
  const atalho = document.createElement('button');
  atalho.type = 'button';
  atalho.className = 'pergunta-atalho';
  atalho.innerHTML = `${svg(ICO.chat)}<span><strong>Retomar pergunta</strong><small></small></span>`;
  const p = { ...d, cid: d.cid || '', origem, el, painel: cartao, atalho, minimizada: false,
    pagina: 0, escolhas: {}, estruturada };
  _perguntasUsuario.set(d.id, p);
  _repintarListaPorPergunta();
  if (perguntaNestaConversa(p) && !perguntaNoComposer(origem)) _perguntaExpandida = d.id;
  el.append(cartao, atalho);
  area.appendChild(el);
  const form = cartao.querySelector('form');
  const enviarBtn = cartao.querySelector('.pergunta-enviar');
  const voltarBtn = cartao.querySelector('.pergunta-voltar');
  const campoDa = i => cartao.querySelector(`.pergunta-outra[data-pagina="${i}"] textarea, .pergunta-outra[data-pagina="${i}"] input`);
  const paginaEl = i => cartao.querySelector(`.pergunta-pagina[data-pagina="${i}"]`);
  const irPagina = i => {
    p.pagina = Math.max(0, Math.min(n - 1, i));
    cartao.querySelectorAll('[data-pagina]').forEach(x => { x.hidden = Number(x.dataset.pagina) !== p.pagina; });
    cartao.querySelector('.pergunta-pos').textContent = `${p.pagina + 1} de ${n}`;
    const ultima = p.pagina === n - 1;
    if (!login) enviarBtn.textContent = n === 1 ? 'Enviar resposta' : ultima ? 'Enviar respostas' : 'Continuar';
    voltarBtn.hidden = p.pagina === 0;
    const escolhida = paginaEl(p.pagina)?.querySelector('[aria-pressed="true"]');
    (escolhida || paginaEl(p.pagina)?.querySelector('[data-opcao]') || campoDa(p.pagina))?.focus({ preventScroll: true });
  };
  const respostaDaPagina = i => {
    const q = perguntas[i];
    const livre = campoDa(i)?.value.trim() || '';
    if (livre) return { resposta: livre, opcao: null };
    const j = p.escolhas[q.id];
    return Number.isInteger(j) ? { resposta: q.opcoes[j].rotulo, opcao: j } : null;
  };
  const enviarTudo = () => {
    const respostas = {};
    perguntas.forEach((q, i) => { const r = respostaDaPagina(i); if (r) respostas[q.id] = r; });
    if (!Object.keys(respostas).length) {
      if (!login) { campoDa(p.pagina)?.focus(); return; }
      respostas[perguntas[0].id] = { resposta: 'Pronto, fiz o que você pediu no navegador.', opcao: null };
    }
    if (!estruturada) return enviarRespostaPergunta(p, respostas[perguntas[0].id].resposta);
    return enviarRespostaPergunta(p, { respostas });
  };
  const minimizar = (responderNoChat = false) => {
    for (const outra of _perguntasUsuario.values()) {
      if (outra.origem === p.origem && outra.cid === p.cid) {
        outra.minimizada = outra === p;
        outra.responderNoChat = outra === p && responderNoChat;
      }
    }
    atualizarPerguntasUsuario();
    $(origem === 'code' ? '#code-campo' : '#entrada')?.focus();
  };
  atalho.onclick = async () => {
    if (!perguntaNestaConversa(p)) {
      if (origem === 'code') {
        _codeConversaAtiva = p.cid;
        irPara('code', { forcar: true });
      } else if (p.cid) await abrirConversa(p.cid);
      else irPara('inicio');
    }
    if (!_perguntasUsuario.has(p.id)) return;
    for (const outra of _perguntasUsuario.values()) {
      if (outra.origem === p.origem && outra.cid === p.cid) {
        outra.minimizada = false;
        outra.responderNoChat = false;
      }
    }
    _perguntaExpandida = p.id;
    p.minimizada = false;
    atualizarPerguntasUsuario();
    if (!cartao.hidden) cartao.querySelector('.pergunta-corpo').focus();
  };
  cartao.querySelector('.pergunta-minimizar').onclick = () => minimizar();
  cartao.querySelector('.pergunta-chat').onclick = () => minimizar(true);
  cartao.querySelector('.pergunta-ant').onclick = () => irPagina(p.pagina - 1);
  cartao.querySelector('.pergunta-prox').onclick = () => irPagina(p.pagina + 1);
  voltarBtn.onclick = () => irPagina(p.pagina - 1);
  cartao.querySelector('.pergunta-pular')?.addEventListener('click', () => enviarRespostaPergunta(p, { pulada: true }));
  cartao.querySelectorAll('.pergunta-pagina').forEach(pag => {
    const i = Number(pag.dataset.pagina);
    const q = perguntas[i];
    pag.querySelectorAll('[data-opcao]').forEach(btn => {
      btn.onclick = () => {
        const j = Number(btn.dataset.opcao);
        p.escolhas[q.id] = j;
        pag.querySelectorAll('[data-opcao]').forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
        const campo = campoDa(i);
        if (campo) campo.value = '';
        // Uma pergunta só: a escolha já é a resposta. Com várias, avança
        // sozinho para a próxima e, na última, deixa o envio a um Enter.
        if (n === 1) enviarTudo();
        else if (i < n - 1) setTimeout(() => { if (p.pagina === i) irPagina(i + 1); }, 180);
        else enviarBtn.focus();
      };
    });
  });
  form.onsubmit = e => {
    e.preventDefault();
    if (p.pagina < n - 1) irPagina(p.pagina + 1);
    else enviarTudo();
  };
  cartao.querySelector('.pergunta-ver-nav')?.addEventListener('click', () => {
    // Abre o painel e entrega o controle: o foco na página liga o modo
    // "Vitor no comando" do navegador interno, e a Emily espera.
    abrirPainelNavegador();
    setTimeout(() => document.getElementById('ni-viewport')?.focus(), 60);
  });
  cartao.onkeydown = e => {
    if (e.isComposing) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); minimizar(); return; }
    if (e.target.matches?.('textarea, input')) {
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
      return;
    }
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    const opcoes = [...(paginaEl(p.pagina)?.querySelectorAll('[data-opcao]') || [])];
    if (/^[1-9]$/.test(e.key)) {
      const btn = opcoes[Number(e.key) - 1];
      if (btn) { e.preventDefault(); btn.click(); }
    } else if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && opcoes.length) {
      e.preventDefault();
      const atual = opcoes.indexOf(document.activeElement);
      const prox = e.key === 'ArrowDown' ? (atual + 1) % opcoes.length
        : (atual <= 0 ? opcoes.length - 1 : atual - 1);
      opcoes[prox].focus();
    } else if ((e.key === 'ArrowRight' || e.key === 'ArrowLeft') && n > 1) {
      e.preventDefault();
      irPagina(p.pagina + (e.key === 'ArrowRight' ? 1 : -1));
    }
  };
  const focoLivre = !document.activeElement || document.activeElement === document.body
    || document.activeElement?.id === 'entrada';
  atualizarPerguntasUsuario();
  if (focoLivre && !cartao.hidden && cartao.classList.contains('no-composer')) {
    (cartao.querySelector('[data-opcao]') || campoDa(0))?.focus({ preventScroll: true });
  }
}

function emilyCodeEvento(d) {
  if (d.tipo === 'comentario') {
    if (_naTelaCode && d.cid === _codeConversaAtiva) {
      codeRenderMensagem('emily', d.texto, { animar: true, cid: d.cid });
    }
    return;
  }
  if (d.tipo === 'resposta_pergunta') {
    if (_naTelaCode && d.cid === _codeConversaAtiva) codeRenderMensagem('user', d.texto, { animar: true, cid: d.cid });
    return;
  }
  if (d.tipo === 'fechar_modal') {
    // Respondido pelo celular: some com o modal sem mandar outra resposta.
    const fundo = $('#modal-fundo');
    if (fundo && fundo.querySelector('.ec-modal')) { fundo.hidden = true; fundo.innerHTML = ''; }
    return;
  }
  if (d.tipo === 'acao') {
    // Ação de ferramenta em tempo real: spinner → status → expandir.
    if (!_naTelaCode || (d.cid && d.cid !== _codeConversaAtiva)) return;
    if (d.fase === 'iniciou') {
      codeAdicionarAcao(d.nome || '', d.args || {});
    } else if (d.fase === 'concluiu') {
      codeConcluirAcao(d.nome || '', d.ok, d.mudou, d.erro, d.texto, d.duracao);
    } else if (d.fase === 'fim') {
      codeAtualizarStatus();
    }
    return;
  }
  if (d.tipo === 'resposta') {
    // Só conclui o estado pendente da conversa que originou este evento.
    const eraPendente = !d.cid || _codePendentes.has(d.cid);
    const identidade = _codeTurnos.get(d.cid);
    if (d.turno_id && identidade && d.turno_id !== identidade) return;
    if (d.cid && !d.continua) {
      _codePendentes.delete(d.cid);
      _codeTurnos.delete(d.cid);
    }
    if (!_naTelaCode) {
      if (d.conversas) recarregarCodeConversas();
      return;
    }
    // Se o Vitor já trocou de conversa, a resposta da anterior não vai pro
    // terminal da atual (o backend já salvou na conversa certa).
    if (d.cid && _codeConversaAtiva && d.cid !== _codeConversaAtiva) {
      if (d.conversas) recarregarCodeConversas();
      _codeAtualizarExecucao();
      return;
    }
    // A ponte pode reenviar evento após reconexão. O backend já salvou uma
    // única mensagem; sem esta guarda, a UI desenhava a resposta duas vezes.
    if (!eraPendente) {
      if (d.conversas) recarregarCodeConversas();
      // Após reconexão o Set local pode ter sido perdido, mas a resposta já
      // está salva. Reabre o histórico estático em vez de duplicar o evento.
      if (d.cid && d.cid === _codeConversaAtiva) montarCodeHist(d.cid);
      return;
    }
    const cidResposta = d.cid || _codeConversaAtiva;
    if (cidResposta) _codeRenderizando.add(cidResposta);
    _codeAtualizarExecucao();
    codeExibirResposta(d.texto || '', cidResposta).then(() => {
      // Após a Emily terminar de responder, devolve o foco pro campo do
      // terminal (o aviso de pasta pode tê-lo roubado ou o replace tê-lo perdido).
      const c = $('#code-campo');
      if (cidResposta) _codeRenderizando.delete(cidResposta);
      _codeAtualizarExecucao();
      if (c && !c.disabled) c.focus();
    });
    if (d.conversas) recarregarCodeConversas();
    return;
  }
  if (d.tipo === 'mudar_pasta') {
    // A Emily pediu pra trocar a pasta de projeto: reabre o aviso com a pasta
    // atual pré-preenchida e botão Cancelar. Ela espera a escolha.
    if (d.cid && d.cid !== _codeConversaAtiva) {
      _codeConversas.forEach(c => { c.ativa = c.id === d.cid; });
      _codeConversaAtiva = d.cid;
      irPara('code', { forcar: true });
    }
    if (!_naTelaCode) irPara('code', { forcar: true });
    codeMostrarAvisoPasta(d.mensagem || 'Quer trocar a pasta do projeto?', {
      boasVindas: false, podeCancelar: true, padrao: d.projeto || '',
    });
    return;
  }
  if (d.tipo === 'permissao') {
    // code_* pede permissão: mostra o preview (diff/conteúdo) do que vai mudar,
    // e dá as opções Permitir / Permitir sempre / Negar.
    const fundo = $('#modal-fundo');
    const preview = String(d.preview || '').trim();
    const temPreview = preview.length > 0 && preview !== '(sem alterações)';
    const previewHtml = temPreview
      ? `<details class="ec-preview" open>
          <summary>O que vai mudar</summary>
          <pre class="ec-preview-pre">${esc(preview)}</pre>
        </details>`
      : '';
    fundo.innerHTML = `
      <div class="modal ec-modal" role="dialog" aria-modal="true">
        <div class="ec-modal-topo">
            <span class="ec-modal-chip ec-chip-perm">Permissão · ${esc(d.cid ? d.cid.slice(0, 6) : 'sessão')}</span>
        </div>
        <h3>${esc(d.acao || 'Ação')}</h3>
        <p class="ec-perm-caminho">${esc(d.caminho || '')}</p>
        ${previewHtml}
        <div class="modal-acoes">
          <button class="btn-linha ec-perm-nao" data-p="nao">Negar</button>
          <button class="btn-linha ec-perm-sim" data-p="sim">Permitir</button>
          <button class="btn-linha primario ec-perm-sempre" data-p="sempre">Permitir sempre</button>
        </div>
      </div>`;
    fundo.hidden = false;
    const fecha = p => { fundo.hidden = true; fundo.innerHTML = '';
      tenta('emily_code_permissao', p, d.acao || '', d.caminho || ''); };
    $$('[data-p]', fundo).forEach(b => { b.onclick = () => fecha(b.dataset.p); });
  }
}

/* ════════════════════════════════════════════════════════════════
   PONTE: o que o Python chama
   ════════════════════════════════════════════════════════════════ */

async function atualizarPreferenciasSincronizadas() {
  const perfil = await tenta('perfil') || {};
  const nome = perfil.nome || 'Vitor';
  const nomeLateral = $('#perfil-nome');
  if (nomeLateral) nomeLateral.textContent = nome;
  const nomeInicio = $('#hero-nome');
  if (nomeInicio) nomeInicio.textContent = nome;
  const fotoLateral = $('#perfil-av');
  if (fotoLateral) {
    if (perfil.avatar_usuario) fotoLateral.innerHTML = `<img src="${perfil.avatar_usuario}" alt="">`;
    else fotoLateral.textContent = nome[0]?.toUpperCase() || 'V';
  }
  const retrato = $('#hero-img');
  if (retrato && perfil.avatar) retrato.src = perfil.avatar;
  const fotoPerfil = $('#perf-av');
  if (fotoPerfil) {
    if (perfil.avatar_usuario) fotoPerfil.innerHTML = `<img src="${perfil.avatar_usuario}" alt="">`;
    else fotoPerfil.textContent = nome[0]?.toUpperCase() || 'V';
  }
  if ($('#perf-corpo')) {
    const dados = await tenta('estado_perfil') || {};
    const nomeCampo = $('#perf-nome');
    const persCampo = $('#perf-pers');
    if (nomeCampo && document.activeElement !== nomeCampo) nomeCampo.value = dados.nome || '';
    if (persCampo && document.activeElement !== persCampo) persCampo.value = dados.personalidade_extra || '';
  }
  if (ESTADO.tela === 'config') {
    const autom = await tenta('estado_automacao') || {};
    $$('.config .chave[data-chave]').forEach(ch => {
      const chave = ch.dataset.chave;
      if (Object.prototype.hasOwnProperty.call(autom, chave))
        ch.setAttribute('aria-checked', String(Boolean(autom[chave])));
    });
    const novoVolume = await tenta('volume_voz');
    const slider = $('#cfg-volume');
    if (slider && novoVolume != null && document.activeElement !== slider) {
      const pct = Math.round(Math.max(0, Math.min(150, Number(novoVolume) * 100)));
      slider.value = String(pct);
      const rotulo = $('#cfg-volume-valor');
      if (rotulo) rotulo.textContent = `${pct}%`;
    }
  }
  await carregarSeletores();
}

window.Emily = {
  on(evento, dados) {
    try {
      const d = dados || {};
      // Eventos de um turno trazem o cid do chat dono da tarefa. Se o Vitor
      // está em outro chat (ou fora do chat), a tela não desenha: o backend
      // guarda tudo e abrirConversa remonta ao voltar.
      if (evento === 'msg' && d.origem_voz && d.novo_chat && d.cid &&
          !ESTADO.atual && ['inicio', 'chat'].includes(ESTADO.tela)) {
        ESTADO.atual = d.cid;
        irPara('chat', { forcar: true });
      }
      if (d.cid && EVENTOS_DO_TURNO.has(evento)) {
        if (_replayChat?.cid === d.cid && d.turno_seq && d.turno_seq <= _replayChat.seq) return;
        if (d.turno_id && ESTADO.turnoId && d.turno_id !== ESTADO.turnoId && evento !== 'turno_ao_vivo_inicio') return;
        if (!assumirTurnoAtivo(d) || evento === 'turno_ao_vivo_inicio') return;
        if (d.cid !== ESTADO.atual || ESTADO.tela !== 'chat') return;
        if (_restaurandoChat?.cid === d.cid) { _restaurandoChat.fila.push({ e: evento, d }); return; }
      }
      switch (evento) {
        case 'atualizacao_progresso': pintarProgressoAtualizacao(d); break;
        case 'turno_ao_vivo_fim': {
          if (d.turno_id && ESTADO.turnoId && d.turno_id !== ESTADO.turnoId) break;
          const eraAqui = d.cid === ESTADO.atual && ESTADO.tela === 'chat';
          if (_restaurandoChat?.cid === d.cid) _restaurandoChat.terminou = true;
          ESTADO.turnoEncerrado = d.turno_id || ESTADO.turnoId;
          ESTADO.turnoRevisao = (ESTADO.turnoRevisao || 0) + 1;
          ESTADO.turnoCid = null;
          ESTADO.turnoId = null;
          ESTADO.parando = false;
          definirOcupada(false);
          _atualizarBotaoEnviar();
          if (eraAqui && d.parado) {
            progresso('parada');
            aplicarStatus('aguardando');
            mostrarContinuarTurnoParado(d.cid);
          } else if (!eraAqui && !d.parado && !d.sincronizado) {
            toast('A Emily terminou a tarefa da outra conversa.', 'ok');
            if (d.cid) tenta('marcar_nao_lida', d.cid, true);
          }
          // Helpers vivem perto do progresso e do composer; o evento pode
          // rodar isolado (testes de restauração) sem eles.
          if (typeof _limparEntregas === 'function') _limparEntregas();
          if (eraAqui && !d.parado && typeof _seguirFilaMensagens === 'function') _seguirFilaMensagens(d.cid);
          recarregarConversas();
          break;
        }
        case 'xadrez_abrir': window.EmilyXadrez?.abrir(); break;
        case 'status':    if (!ESTADO.parando) aplicarStatus(d.estado, d.texto, d.texto_prefixo); break;
        case 'msg': {
          const autor = d.autor === 'emily' ? 'emily' : 'user';
          if (autor === 'user' && d.complemento && Number.isInteger(d.indice)) {
            const fluxo = $('#fluxo-in');
            if (fluxo) {
              const existente = $$('.de-user', fluxo).find(el =>
                el.dataset.indice === String(d.indice) || (d.requisicao_id && el.dataset.requisicao === d.requisicao_id));
              if (existente) { existente.dataset.indice = String(d.indice); break; }
            }
            const opcoes = { complemento: true, indice: d.indice, entrega: true };
            if (d.cartao?.perguntas?.length) cartaoRespondidoNoChat(d.cartao, opcoes);
            else if (d.anexos?.length) mensagemComAnexos(d.texto || '', d.anexos, opcoes);
            else novaMsg(autor, markdown(d.texto), opcoes);
            break;
          }
          // Histórico também é camada visual: tags Fish ficam armazenadas para
          // preservar o texto original, mas nunca reaparecem ao reabrir o chat.
          const texto = autor === 'emily' ? textoVisivelSemTagsDeVoz(d.texto) : d.texto;
          if (autor === 'emily' && texto) digitando(false);
          novaMsg(autor, markdown(texto), { complemento: !!d.complemento });
          break;
        }
        case 'resposta':
          if (!ESTADO.parando) emilyRespostaFinal(d.texto, d.fontes);
          avisarSemFoco('fim_tarefa', 'A Emily respondeu', d.texto);
          break;
        case 'imagem':    imagemNoChat(d.url, d.autor || 'user'); break;
        case 'salvar':    ofertaSalvar(d.caminho, d.url); break;
        case 'progresso': progresso(d.fase, d.dados || {}); break;
        // Streaming de tokens: o texto chega token a token (modelo ->
        // interface_web -> aqui) pra bolha aparecer crescendo. A resposta crua
        // final ainda chega pelo 'resposta' e reescreve a bolha com markdown e
        // código colorido — sem duplicar.
        case 'delta':      if (!ESTADO.parando) emilyDelta(d.texto); break;
        // Criação de imagem (ferramenta criar_imagem): cartão com barra
        // de progresso própria — inicio, pronta e erro.
        case 'imagem_progresso': imagemProgresso(d); break;
        case 'conversas': recarregarConversas(); break;
        case 'mensagem_persistida': {
          if (d.cid !== ESTADO.atual) break;
          const pendentes = $$('.msg.de-emily:not([data-indice]):not(.comentario-progresso)', $('#fluxo-in'));
          const mensagem = pendentes[pendentes.length - 1];
          if (mensagem && Number.isInteger(d.indice)) {
            mensagem.dataset.indice = String(d.indice);
            if (ESTADO.duracaoTurnoMs) { mensagem.dataset.duracaoTurno = String(ESTADO.duracaoTurnoMs); ESTADO.duracaoTurnoMs = 0; }
            desenharTrilhaSalva(mensagem, d.trilha);
          }
          break;
        }
        case 'regeneracao_falhou': {
          if (d.cid !== ESTADO.atual) break;
          emilyFecha();
          digitando(false);
          desenharHistorico(d.mensagens || []);
          toast('A nova resposta falhou. A conversa anterior foi preservada.', 'erro');
          break;
        }
        case 'conversa_sincronizada': {
          if (d.cid !== ESTADO.atual || ESTADO.tela !== 'chat' || _restaurandoChat || ESTADO.ocupada) break;
          desenharHistorico(d.mensagens || []);
          recarregarConversas();
          break;
        }
        case 'avatar':    _avatarEmily = d.url || ''; break;
        case 'preferencias_sync': atualizarPreferenciasSincronizadas(); break;
        case 'gateway_endpoint': atualizarGatewayEndpoint(d); break;
        case 'toast':     toast(d.texto, d.tipo); break;
        // Comando pro Emily Music da interface, vindo das ferramentas player_*.
        // O áudio vive no objeto Player (JS); aqui só repasso a ação.
        case 'player_comando': playerComando(d.acao, d.dados || {}); break;
        // Emily Code: pergunta ou pedido de permissão (modal bonito).
        case 'emily_code': emilyCodeEvento(d); break;
        case 'pergunta_usuario':
          mostrarPerguntaUsuario(d);
          avisarSemFoco('aprovacao', 'A Emily tem uma pergunta', d.perguntas?.[0]?.pergunta || d.pergunta || '');
          break;
        case 'aprovacao':
          mostrarAprovacao(d);
          avisarSemFoco('aprovacao', 'A Emily pede permissão', d.titulo || '');
          break;
        case 'aprovacao_fim': {
          const cartao = document.getElementById('aprovacao-emily');
          if (cartao?.dataset.ticket === d.id) cartao.remove();
          break;
        }
        case 'pergunta_usuario_fim': fecharPerguntaUsuario(d.id); break;
        case 'editor_panel_action': window.EmilyEditor?.command(d); break;
        case 'editor_pedir_saida': window.EmilyEditor?.requestClose(!!d.encerrar); break;
        case 'modo_demo':  aplicarModoDemo(d); recarregarAposModoDemo(); break;
        case 'agente_ui':  aplicarEstadoAgenteUI(d); break;
        // TV: desfecho de conectar/parear (roda em thread no Python).
        case 'tv': tvEvento(d); break;
        default: console.warn('[emily] evento desconhecido:', evento);
      }
    } catch (e) { console.error('[emily] on(' + evento + ')', e); }
  },
};

/* ════════════════════════════════════════════════════════════════
   CONFIGURAÇÕES — a barra lateral vira o índice dos ajustes
   ════════════════════════════════════════════════════════════════ */

const CONFIG_GRUPOS = [
  { nome: 'Aplicativo', paginas: [
    { id: 'geral', titulo: 'Geral', ico: 'engrenagem', tom: 'oliva', sobre: 'Inicialização, janela e conversas paradas', busca: 'windows iniciar abrir inicialização bandeja arquivar fechar' },
    { id: 'personalizacao', titulo: 'Personalização', ico: 'pessoa', tom: 'rosa', sobre: 'Seu nome, sua foto e o jeito dela', busca: 'perfil nome foto avatar personalidade instruções estilo' },
    { id: 'aparencia', titulo: 'Aparência', ico: 'paleta', tom: 'rosa', sobre: 'Tema, cor de destaque e tamanho do texto', busca: 'tema cores visual ronova laranja fonte letra tamanho animações destaque' },
    { id: 'caixa', titulo: 'Caixa de texto', ico: 'lapis', tom: 'areia', sobre: 'Como enviar e o que acontece durante uma tarefa', busca: 'enter ctrl enviar fila corretor ortográfico contexto composer' },
    { id: 'notificacoes', titulo: 'Notificações', ico: 'sino', tom: 'ambar', sobre: 'Avisos do Windows quando ela precisa de você', busca: 'aviso notificação windows toast terminou aprovação' },
    { id: 'atalhos', titulo: 'Atalhos de teclado', ico: 'tecla', tom: 'coral', sobre: 'Todas as combinações, com troca e restauração', busca: 'teclado tecla combinação ctrl' },
    { id: 'voz', titulo: 'Voz e áudio', ico: 'ondas', tom: 'coral', sobre: 'Fala, microfone e limpeza do áudio', busca: 'volume microfone ruído silero delegação muda' },
  ] },
  { nome: 'Agente', paginas: [
    { id: 'comportamento', titulo: 'Iniciativa', ico: 'faisca', tom: 'ambar', sobre: 'O que ela faz sem você pedir', busca: 'autonomia espiadinha sozinha iniciativa' },
    { id: 'permissoes', titulo: 'Permissões', ico: 'escudo', tom: 'oliva', sobre: 'Quando ela pergunta antes de agir', busca: 'sandbox terminal aprovação irrestrito perguntar pastas regras tomada segurança' },
    { id: 'visual', titulo: 'Agente visual', ico: 'cursor', tom: 'areia', sobre: 'Modelo que vê e controla a tela', busca: 'modelo thinking raciocínio tela teclado' },
    { id: 'discord', titulo: 'Discord', ico: 'robo', tom: 'rosa', sobre: 'Servidor, call e o modelo das respostas', busca: 'respostas cérebro modelo acompanhar call servidor' },
  ] },
  { nome: 'Conexão', paginas: [
    { id: 'provedor', titulo: 'Conexão de IA', ico: 'cerebro', tom: 'coral', sobre: 'Kimi gratuito, OmniRoute e seus modelos', busca: 'kimi moonshot gratuito omniroute api endpoint provedor modelos chave openai kiro' },
    { id: 'extensao', titulo: 'Extensão do navegador', ico: 'cubo', tom: 'oliva', sobre: 'Conexão local com Chrome e Brave', busca: 'parear token aba integração' },
  ] },
  { nome: 'Dados', paginas: [
    { id: 'memoria', titulo: 'Memória', ico: 'cerebro', tom: 'coral', sobre: 'O que ela lembra de você e dos outros', busca: 'você pessoas discord unificada fatos' },
    { id: 'dados', titulo: 'Dados e armazenamento', ico: 'disco', tom: 'areia', sobre: 'Espaço usado, arquivadas e limpeza', busca: 'disco espaço pasta arquivadas apagar limpar backup downloads' },
    { id: 'uso', titulo: 'Uso de tokens', ico: 'nivel', tom: 'oliva', sobre: 'Quanto cada modelo gastou', busca: 'tokens gasto consumo modelo entrada saída cache' },
    { id: 'navegador', titulo: 'Navegador interno', ico: 'globo', tom: 'coral', sobre: 'Histórico, cookies, cache e senhas', busca: 'limpar histórico cookies cache senhas login navegador' },
  ] },
  { nome: 'Dispositivos', paginas: [
    { id: 'tv', titulo: 'TV', ico: 'tv', tom: 'areia', sobre: 'Android TV pela rede de casa', busca: 'parear conectar dispositivo' },
    { id: 'sistema', titulo: 'Este computador', ico: 'chip', tom: 'oliva', sobre: 'Uso do processador e da memória', busca: 'processador memória uso sistema' },
    { id: 'casa', titulo: 'Casa', ico: 'lampada', tom: 'ambar', sobre: 'Lâmpada e tomada inteligentes', busca: 'luz lampada cor brilho tomada energia tuya smart life', desativada: true },
    { id: 'gateway', titulo: 'Conexão do celular', ico: 'celular', tom: 'ambar', sobre: 'Ponte entre o PC e o Android', busca: 'gateway ngrok endpoint android url túnel', desativada: true },
  ] },
  { nome: 'Sobre', paginas: [
    { id: 'atualizacao', titulo: 'Atualização', ico: 'baixar', tom: 'oliva', sobre: 'Versão e atualizações da Emily', busca: 'versão instalar recursos' },
  ] },
];

/* ── Tema visual ─────────────────────────────────────────────────
   O tema vive em <html data-tema>. O localStorage só existe pra a página
   já nascer com o tema certo (script no <head>); quem manda é a preferência. */
const TEMAS = [
  { id: 'padrao', nome: 'Emily', sobre: 'Escuro e quente, com acento laranja.', arte: 'assets/tema-emily.webp' },
  { id: 'ronova', nome: 'Ronova', sobre: 'Vermelho e preto, com o olhar da deusa da morte.', arte: 'assets/tema-ronova.webp' },
];

function aplicarTema(id) {
  const tema = TEMAS.some(t => t.id === id) ? id : 'padrao';
  if (tema === 'padrao') delete document.documentElement.dataset.tema;
  else document.documentElement.dataset.tema = tema;
  try { localStorage.setItem('emily_tema', tema === 'padrao' ? '' : tema); } catch (_) { /* sem storage */ }
  window.OlhosRonova?.sincronizar(tema === 'ronova');
  $$('.tema-opcao').forEach(b => {
    const ativa = b.dataset.tema === tema;
    b.classList.toggle('ativa', ativa);
    b.setAttribute('aria-checked', String(ativa));
  });
  return tema;
}

function htmlTemas(atual) {
  return `<div class="tema-lista" role="radiogroup" aria-label="Tema da interface">${TEMAS.map(t => `
    <button class="tema-opcao${t.id === atual ? ' ativa' : ''}" type="button" role="radio"
            aria-checked="${t.id === atual}" data-tema="${t.id}">
      <span class="tema-arte" aria-hidden="true"><img src="${t.arte}" alt="" width="64" height="64" draggable="false"></span>
      <span class="tema-txt"><strong>${esc(t.nome)}</strong><small>${esc(t.sobre)}</small></span>
      ${t.id === 'ronova' && window.OlhosRonova ? `<span class="tema-olho">${OlhosRonova.svg()}</span>` : ''}
    </button>`).join('')}</div>`;
}

function ligarTemas() {
  $$('.tema-opcao .olho-ronova').forEach(s => window.OlhosRonova?.vivificar(s, { ax: 14, ay: 4, seguir: true }));
  $$('.tema-opcao').forEach(b => b.onclick = async () => {
    const id = b.dataset.tema;
    if (id === ESTADO.tema) return;
    ESTADO.tema = id;
    if (window.OlhosRonova) window.OlhosRonova.transicao(id === 'ronova', () => aplicarTema(id));
    else aplicarTema(id);
    const ok = await tenta('tema_definir', id);
    if (ok === false) toast('Não consegui guardar o tema. Ele volta ao anterior quando você reabrir.', 'erro');
  });
}

function _paginaConfig(id) {
  return CONFIG_GRUPOS.flatMap(grupo => grupo.paginas).find(p => p.id === id)
    || CONFIG_GRUPOS[0].paginas[0];
}

function selecionarConfig(id, { rolar = true } = {}) {
  const pagina = _paginaConfig(id);
  ESTADO.cfgPagina = pagina.id;
  let itemAtivo = null;
  $$('.cfg-nav-item').forEach(b => {
    const ativa = b.dataset.cfgAbrir === pagina.id;
    b.classList.toggle('ativa', ativa);
    if (ativa) { b.setAttribute('aria-current', 'page'); itemAtivo = b; }
    else b.removeAttribute('aria-current');
  });
  if (itemAtivo && !itemAtivo.hidden) itemAtivo.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  $$('.config .secao[data-cfg-secao]').forEach(sec => {
    sec.hidden = sec.dataset.cfgSecao !== pagina.id;
  });
  const titulo = $('#cfg-pagina-titulo');
  if (titulo) titulo.textContent = pagina.titulo;
  const trilha = $('#cfg-trilha');
  if (trilha) trilha.textContent = CONFIG_GRUPOS.find(g => g.paginas.includes(pagina))?.nome || 'Emily';
  if (rolar) $('.config')?.scrollTo({ top: 0, behavior: 'auto' });
  // Dados, uso e navegador medem disco: só quando a página abre.
  CARREGAR_PAGINA_CFG[pagina.id]?.();
}

const _normCfg = s => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

/* A busca olha o nome da página, as palavras-chave E o texto de todos os
   ajustes dela (ESTADO.cfgTextos, montado no fim do montarConfig). */
function filtrarNavegacaoConfig() {
  const termo = _normCfg($('#cfg-busca')?.value).trim();
  let encontrados = 0;
  $$('.cfg-nav-grupo').forEach(grupo => {
    let visiveis = 0;
    $$('.cfg-nav-item', grupo).forEach(b => {
      const texto = `${b.dataset.cfgBusca || ''} ${ESTADO.cfgTextos?.[b.dataset.cfgAbrir] || ''}`;
      b.hidden = b.dataset.oculta === '1' || (!!termo && !texto.includes(termo));
      if (!b.hidden) visiveis++;
    });
    grupo.hidden = visiveis === 0;
    encontrados += visiveis;
  });
  const vazio = $('#cfg-nav-vazio');
  if (vazio) vazio.hidden = encontrados > 0;
  marcarAchadosConfig(termo);
}

function marcarAchadosConfig(termo) {
  const alvos = '.config .secao[data-cfg-secao] :is(.item, .campo, .cfg-perm-modo, .tema-opcao)';
  $$(alvos).forEach(el => el.classList.toggle('cfg-achado',
    termo.length >= 2 && _normCfg(el.textContent).includes(termo)));
}

function montarNavegacaoConfig() {
  const nav = $('#cfg-nav');
  if (!nav) return;
  nav.innerHTML = CONFIG_GRUPOS.map(grupo => `
    <div class="cfg-nav-grupo">
      <p class="cfg-nav-grupo-titulo">${esc(grupo.nome)}</p>
      ${grupo.paginas.map(p => `<button class="cfg-nav-item${p.desativada ? ' desativada' : ''}" type="button" data-tom="${p.tom || 'coral'}"
        data-cfg-abrir="${p.id}" data-cfg-busca="${esc((p.titulo + ' ' + p.busca)
          .normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase())}">
        <span class="cfg-nav-tile" aria-hidden="true">${svg(ICO[p.ico], 'cfg-nav-ico')}</span>
        <span class="cfg-nav-txt">${esc(p.titulo)}</span>${p.desativada ? '<span class="cfg-nav-tag">Off</span>' : ''}</button>`).join('')}
    </div>`).join('');
  $$('.cfg-nav-item', nav).forEach(b => b.onclick = () => selecionarConfig(b.dataset.cfgAbrir));
  const busca = $('#cfg-busca');
  if (busca) {
    busca.value = '';
    busca.oninput = filtrarNavegacaoConfig;
    busca.onkeydown = e => {
      if (e.key === 'Enter') {
        const primeiro = $('.cfg-nav-item:not([hidden])', nav);
        if (primeiro) {
          e.preventDefault(); primeiro.click(); busca.blur();
          $('.config .secao:not([hidden]) .cfg-achado')?.scrollIntoView({ block: 'center' });
        }
      }
    };
  }
  const voltar = $('#cfg-side-voltar');
  if (voltar) {
    voltar.innerHTML = svg(ICO.volta);
    voltar.onclick = voltarAoChat;
  }
  const lupa = $('.cfg-side-busca-ico');
  if (lupa) lupa.innerHTML = svg(ICO.lupa);
  selecionarConfig(ESTADO.cfgPagina, { rolar: false });
}

function telaConfig() {
  const sec = document.createElement('section');
  sec.className = 'tela config';
  sec.innerHTML = `
    <div class="config-in">
      <div class="config-topo">
        <span class="cfg-local"><span id="cfg-trilha">Emily</span><span aria-hidden="true">/</span><span id="cfg-pagina-titulo">Automação</span></span>
      </div>
      <div id="cfg-corpo" class="cfg-corpo"><p class="cfg-carregando">Carregando ajustes…</p></div>
    </div>`;
  setTimeout(() => {
    if (!sec.isConnected) return;
    montarConfig();
  }, 0);
  return sec;
}

function secao(titulo, corpoHtml, nota = '', extra = '', id = '') {
  // Páginas das configurações ganham cabeçalho com o ícone e a cor da página.
  const pagina = id && CONFIG_GRUPOS.flatMap(g => g.paginas).find(p => p.id === id);
  const cab = pagina
    ? `<div class="secao-cab cfg-cab" data-tom="${pagina.tom || 'coral'}">
        <span class="cfg-cab-tile" aria-hidden="true">${svg(ICO[pagina.ico])}</span>
        <div class="cfg-cab-txt"><h2>${esc(titulo)}</h2><small>${esc(pagina.sobre || '')}</small></div>${extra}</div>`
    : `<div class="secao-cab"><h2>${esc(titulo)}</h2>${extra}</div>`;
  return `<section class="secao"${id ? ` data-cfg-secao="${esc(id)}"` : ''}${pagina ? ` data-tom="${pagina.tom || 'coral'}"` : ''}>
    ${cab}
    ${nota ? `<p class="secao-nota">${esc(nota)}</p>` : ''}
    ${corpoHtml}
  </section>`;
}

/* ── Tela de perfil (nome, foto, personalidade) ──────────────────
   Reusa a moldura da tela de configurações (config-in / config-topo). */

function telaPerfil() {
  const sec = document.createElement('section');
  sec.className = 'tela config';
  sec.innerHTML = `
    <div class="config-in">
      <div class="config-topo">
        <button class="btn-voltar" id="perf-voltar">${svg(ICO.volta)}<span>Voltar</span></button>
        <h1>Seu perfil</h1>
      </div>
      <div id="perf-corpo"></div>
    </div>`;
  setTimeout(() => {
    $('#perf-voltar').onclick = voltarAoChat;
    montarPerfil();
  }, 0);
  return sec;
}

async function montarPerfil() {
  const corpo = $('#perf-corpo');
  if (!corpo) return;
  const p = await tenta('estado_perfil') || {};
  const inicial = ((p.nome || 'V')[0] || 'V').toUpperCase();

  corpo.innerHTML =
    secao('Identidade', `
      <div class="perf-foto">
        <div class="perf-av" id="perf-av">${p.avatar_usuario ? `<img src="${p.avatar_usuario}" alt="">` : esc(inicial)}</div>
        <div class="perf-foto-txt">
          <button class="btn-linha" id="perf-trocar-foto">Trocar foto</button>
          <small>Sua foto aparece só no seu canto — o retrato da Emily não muda.</small>
        </div>
      </div>
      <label class="campo"><span>Seu nome</span>
        <input id="perf-nome" value="${esc(p.nome || '')}" placeholder="Como a Emily te chama" spellcheck="false">
      </label>`) +
    secao('Personalidade da Emily', `
      <label class="campo"><span>Instruções extras</span>
        <textarea id="perf-pers" rows="5" placeholder="Ex: fala mais curto, me chama de chefe, segura os palavrões quando eu tô no trabalho..." spellcheck="false">${esc(p.personalidade_extra || '')}</textarea>
      </label>`,
      'Isso entra por cima do jeitão dela, sem substituir a base tsundere.') +
    `<div class="perf-salvar"><button class="btn-linha destaque" id="perf-salvar">Salvar</button></div>`;

  $('#perf-trocar-foto').onclick = async () => {
    const uri = await tenta('escolher_avatar');
    if (!uri) { toast('Não troquei a foto', 'erro'); return; }
    $('#perf-av').innerHTML = `<img src="${uri}" alt="">`;
    const pav = $('#perfil-av'); if (pav) pav.innerHTML = `<img src="${uri}" alt="">`;
    // NÃO mexe em _avatarEmily nem no hero: a foto do usuário é do canto só.
    toast('Foto atualizada');
  };
  $('#perf-salvar').onclick = async () => {
    const nome = $('#perf-nome').value.trim();
    const pers = $('#perf-pers').value;
    const ok = await tenta('definir_perfil', nome, pers);
    if (!ok) { toast('Não consegui salvar', 'erro'); return; }
    if (nome) {
      const pn = $('#perfil-nome'); if (pn) pn.textContent = nome;
    }
    toast('Perfil salvo');
  };
}

const MODOS_PERMISSAO = [
  { id: 'sempre_perguntar', titulo: 'Sempre perguntar',
    sobre: 'Pergunta antes de qualquer ação que mude algo. Só leitura roda direto.' },
  { id: 'padrao', titulo: 'Padrão (recomendado)',
    sobre: 'Age sozinha nas pastas da Emily, Downloads e temporárias; pergunta fora delas e antes de instalar, apagar ou mexer em serviço. O terminal roda na sandbox.' },
  { id: 'irrestrito', titulo: 'Irrestrito',
    sobre: 'Faz tudo direto, sem sandbox e sem perguntar. Formatar disco e mexer no boot continuam bloqueados.' },
];

function secaoPermissoes(p) {
  const modo = p.modo || 'padrao';
  const pastas = [...(p.pastas_padrao || []).map(c => ({ c, fixa: true })),
                  ...(p.pastas_extras || []).map(c => ({ c, fixa: false }))];
  const casa = c => esc(String(c).replace(/^\/home\/[^/]+/, '~'));
  return secao('Permissões', `
    <div class="cfg-perm-modos" role="radiogroup" aria-label="Modo de permissão">
      ${MODOS_PERMISSAO.map(m => `
        <button type="button" class="cfg-perm-modo${m.id === modo ? ' ativa' : ''}" role="radio"
                aria-checked="${m.id === modo}" data-perm-modo="${m.id}">
          <strong>${esc(m.titulo)}</strong><small>${esc(m.sobre)}</small>
        </button>`).join('')}
    </div>
    <div class="lista">
      <div class="item">
        ${svg(ICO.tomada, 'item-ico')}
        <div class="item-txt"><strong>Cortar a energia do PC sempre pergunta</strong>
          <small>Vale em qualquer modo, inclusive no irrestrito e nos agendamentos</small></div>
        <button class="chave" role="switch" data-perm-chave="tomada_pc_perguntar"
                aria-label="Cortar a energia do PC sempre pergunta" aria-checked="${p.tomada_pc_perguntar !== false}"></button>
      </div>
      <div class="item">
        ${svg(ICO.terminal, 'item-ico')}
        <div class="item-txt"><strong>Sandbox do terminal</strong>
          <small>${p.sandbox ? 'Ativa: comandos só escrevem nas pastas liberadas; a rede fica liberada' : 'Indisponível neste computador (bwrap não encontrado)'}</small></div>
      </div>
    </div>
    <h3 class="cfg-sub">Pastas liberadas</h3>
    <div class="lista cfg-perm-pastas">
      ${pastas.map(({ c, fixa }) => `
        <div class="item">${svg(ICO.pasta, 'item-ico')}
          <div class="item-txt"><strong>${casa(c)}</strong><small>${fixa ? 'Padrão' : 'Adicionada por você'}</small></div>
          ${fixa ? '' : `<button type="button" class="btn-linha" data-perm-pasta-remover="${esc(c)}" aria-label="Remover ${casa(c)}">Remover</button>`}
        </div>`).join('')}
      <div class="item cfg-perm-add">
        <input type="text" id="cfg-perm-pasta" placeholder="/home/... ou ~/..." aria-label="Pasta para liberar">
        <button type="button" class="btn-linha primario" id="cfg-perm-pasta-add">Liberar pasta</button>
      </div>
    </div>
    <h3 class="cfg-sub">Comandos sempre permitidos</h3>
    <div class="lista">
      ${(p.regras || []).length ? p.regras.map(r => `
        <div class="item">${svg(ICO.terminal, 'item-ico')}
          <div class="item-txt"><strong><code>${esc(r.prefixo.join(' '))}</code></strong><small>${esc(r.justificativa || '')}</small></div>
          <button type="button" class="btn-linha" data-perm-regra="${esc(JSON.stringify(r.prefixo))}">Remover</button>
        </div>`).join('')
        : '<p class="secao-nota">Nenhum ainda. Ao aprovar um comando com "Sempre permitir", ele aparece aqui.</p>'}
    </div>`, '', '', 'permissoes');
}

function ligarPermissoes() {
  const aplicar = async (campo, valor, sucesso) => {
    const r = await tenta('permissoes_definir', campo, valor);
    if (!r?.ok) { toast(r?.mensagem || 'Não consegui salvar', 'erro'); return false; }
    if (sucesso) toast(sucesso);
    const sec = $('.config .secao[data-cfg-secao="permissoes"]');
    if (sec && r.estado) {
      const novo = document.createElement('div');
      novo.innerHTML = secaoPermissoes(r.estado);
      const el = novo.firstElementChild;
      el.hidden = sec.hidden;
      sec.replaceWith(el);
      ligarPermissoes();
    }
    return true;
  };
  $$('[data-perm-modo]').forEach(b => b.onclick = () => {
    const m = MODOS_PERMISSAO.find(x => x.id === b.dataset.permModo);
    aplicar('modo', b.dataset.permModo, m ? `Permissões: ${m.titulo}` : '');
  });
  $$('[data-perm-chave]').forEach(ch => ch.onclick = () => {
    const ligado = ch.getAttribute('aria-checked') !== 'true';
    aplicar(ch.dataset.permChave, ligado);
  });
  $$('[data-perm-pasta-remover]').forEach(b => b.onclick = () => aplicar('pasta_remover', b.dataset.permPastaRemover, 'Pasta removida'));
  $$('[data-perm-regra]').forEach(b => b.onclick = () => aplicar('regra_remover', JSON.parse(b.dataset.permRegra), 'Regra removida'));
  const campo = $('#cfg-perm-pasta'), add = $('#cfg-perm-pasta-add');
  if (campo && add) {
    const enviar = () => campo.value.trim() && aplicar('pasta_adicionar', campo.value.trim(), 'Pasta liberada');
    add.onclick = enviar;
    campo.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); enviar(); } };
  }
}

function ligarPersonalizacaoPublica(estado) {
  const box = $('#cfg-personalizacao');
  if (!box) return;
  if (!estado.disponivel) { box.closest('.secao').hidden = true; return; }
  const escolhas = { ...(estado.experiencia || {}) };
  const estilos = { emily: 'Eu, do meu jeito', direta: 'Direta', acolhedora: 'Acolhedora', animada: 'Animada' };
  const estilo = $('#cfg-exp-estilo'), tamanho = $('#cfg-exp-tamanho');
  estilo.replaceChildren();
  for (const [id, nome] of Object.entries(estilos)) {
    const opcao = document.createElement('option'); opcao.value = id; opcao.textContent = nome; estilo.append(opcao);
  }
  estilo.value = escolhas.estilo || 'emily';
  tamanho.value = escolhas.tamanho_respostas || 'natural';
  $('#cfg-exp-instrucoes').value = escolhas.instrucoes || '';
  for (const [id, chave] of [['memoria', 'memoria_ativa'], ['iniciativa', 'autonomia_experimental'], ['tela', 'permitir_tela'], ['programas', 'permitir_programas'], ['arquivos', 'permitir_arquivos']]) {
    const botao = $(`#cfg-exp-${id}`);
    botao.setAttribute('aria-checked', String(escolhas[chave] ?? (id === 'memoria')));
    botao.onclick = () => { botao.setAttribute('aria-checked', String(botao.getAttribute('aria-checked') !== 'true')); salvar(); };
  }
  estilo.onchange = () => salvar();
  tamanho.onchange = () => salvar();
  $('#cfg-exp-instrucoes').onchange = () => salvar();
  // Salva na hora: cada mudança grava tudo de uma vez.
  async function salvar() {
    const dados = { estilo: estilo.value, tamanho_respostas: tamanho.value,
      instrucoes: $('#cfg-exp-instrucoes').value };
    for (const [id, chave] of [['memoria', 'memoria_ativa'], ['iniciativa', 'autonomia_experimental'], ['tela', 'permitir_tela'], ['programas', 'permitir_programas'], ['arquivos', 'permitir_arquivos']]) {
      dados[chave] = $(`#cfg-exp-${id}`).getAttribute('aria-checked') === 'true';
    }
    const r = await tenta('personalizacao_publica_salvar', dados);
    const aviso = $('#cfg-exp-status'); aviso.textContent = r?.mensagem || 'Não consegui salvar.';
    aviso.style.color = r?.ok ? 'var(--ok)' : 'var(--erro)';
    if (r?.ok) { Object.assign(escolhas, r.experiencia); estado.experiencia = r.experiencia; }
  }
}

function ligarProvedorPublico(estado) {
  const box = $('#cfg-provedor');
  if (!box) return;
  if (!estado.disponivel) { box.closest('.secao').hidden = true; return; }
  // O Kimi não pode virar um OmniRoute com endpoint público pré-preenchido.
  let conexaoPropria = estado.provedor !== 'kimi';
  let modelos = conexaoPropria ? [...new Set([...(estado.modelos || []), estado.modelo].filter(Boolean))] : [];
  let recibo = '', ocupado = false;
  let kimiAtivo = estado.provedor === 'kimi' && estado.modelo === 'moonshotai/kimi-k3.1-pro';
  const botaoKimi = $('#cfg-kimi-usar');
  if (kimiAtivo) botaoKimi.textContent = 'Kimi K3.1 Pro em uso';
  const base = $('#cfg-provedor-base'), chave = $('#cfg-provedor-chave'), modelo = $('#cfg-provedor-modelo');
  const consentimento = $('#cfg-provedor-consentimento'), testar = $('#cfg-provedor-testar');
  base.value = conexaoPropria ? (estado.base || '') : '';
  chave.placeholder = conexaoPropria && estado.tem_chave ? 'Deixe vazio para manter a chave salva' : 'Cole a chave do OmniRoute';
  const aviso = (texto, erro = false) => {
    const el = $('#cfg-provedor-status'); el.textContent = texto;
    el.style.color = erro ? 'var(--erro)' : 'var(--ok)';
  };
  const payload = () => ({ nome: estado.nome, provedor: 'omniroute', base: base.value,
    modelo: modelo.value, chave: chave.value, manter_chave: conexaoPropria && !!estado.tem_chave,
    modelos, experiencia: estado.experiencia || {},
    discord: { ...(estado.discord || { ativo: false }), manter_token: true },
    voz: { ...estado.voz, manter_chave: true }, microfone: { ...estado.microfone, manter_chave: true } });
  const atualizar = () => {
    const testePronto = consentimento.checked && base.value.trim() && modelo.value;
    $$('input, select, button', box).forEach(el => {
      el.disabled = ocupado || (el === testar && !testePronto) || (el === botaoKimi && kimiAtivo);
    });
  };
  const desenharModelos = () => {
    const escolhido = modelo.value || (conexaoPropria ? estado.modelo : '') || modelos[0] || '';
    modelo.replaceChildren();
    for (const id of modelos) { const option = document.createElement('option'); option.value = id; option.textContent = id; modelo.append(option); }
    modelo.value = modelos.includes(escolhido) ? escolhido : (modelos[0] || '');
    $('#cfg-provedor-contagem').textContent = `${modelos.length} modelos disponíveis para o chat.`;
  };
  const invalidar = () => { recibo = ''; aviso(''); atualizar(); };
  [base, chave].forEach(el => el.addEventListener('input', invalidar));
  modelo.addEventListener('change', invalidar);
  consentimento.addEventListener('change', atualizar);
  $('#cfg-provedor-ajuda').onclick = () => tenta('provedor_publico_ajuda');
  $('#cfg-provedor-modelos').onclick = async () => {
    ocupado = true; aviso('Buscando os modelos disponíveis…'); atualizar();
    const r = await tenta('provedor_publico_modelos', payload());
    if (r?.ok) {
      const atual = modelo.value || estado.modelo;
      modelos = [...new Set([...r.modelos, atual].filter(Boolean))];
      desenharModelos(); modelo.value = modelos.includes(atual) ? atual : modelos[0];
      aviso('Lista carregada. Escolha o modelo e teste para salvar.');
    } else aviso(r?.mensagem || 'Não consegui carregar os modelos.', true);
    ocupado = false; atualizar();
  };
  testar.onclick = async () => {
    ocupado = true; aviso('Conferindo uma resposta curta do modelo…'); atualizar();
    const dados = payload();
    const teste = await tenta('provedor_publico_testar', dados);
    recibo = teste?.recibo || '';
    const r = recibo ? await tenta('provedor_publico_salvar', dados, recibo) : teste;
    aviso(r?.mensagem || 'Não consegui salvar a conexão.', !r?.ok);
    if (r?.ok) {
      chave.value = '';
      // O seletor de modelos continua exigindo uma reabertura para importar
      // o novo arquivo de provedor; o botão Kimi continua independente.
      estado.provedor = 'omniroute'; estado.base = base.value;
      estado.modelo = modelo.value; estado.modelos = [...modelos];
      estado.tem_chave = true;
      conexaoPropria = true;
      tenta('definir_provedor_e_modelo', 'publico', modelo.value).then(aplicado => {
        if (aplicado) { carregarSeletores(); toast('OmniRoute conectado e selecionado.'); }
      });
    }
    ocupado = false; atualizar();
  };
  botaoKimi.onclick = async () => {
    ocupado = true; aviso(''); atualizar();
    const r = await tenta('definir_provedor_e_modelo', 'kimi', 'moonshotai/kimi-k3.1-pro');
    if (r) {
      // A escolha ativa muda nas preferências; a conexão OmniRoute continua
      // salva no perfil e seus campos não podem ser apagados desta tela.
      kimiAtivo = true;
      botaoKimi.textContent = 'Kimi K3.1 Pro em uso';
      $('#cfg-kimi-status').textContent = 'Pronto. A escolha fica salva neste perfil; o OmniRoute continua disponível no seletor.';
      await carregarSeletores();
      toast('Modelo: Moonshot AI · Kimi K3.1 Pro');
    } else $('#cfg-kimi-status').textContent = 'Reabra a Emily uma vez para ativar o Kimi neste perfil.';
    ocupado = false; atualizar();
  };
  tenta('estado_modelo').then(atual => {
    kimiAtivo = atual?.provedor === 'kimi' && atual?.modelo === 'moonshotai/kimi-k3.1-pro';
    if (kimiAtivo) {
      botaoKimi.textContent = 'Kimi K3.1 Pro em uso';
      $('#cfg-kimi-status').textContent = 'Este é o modelo gratuito selecionado para conversar.';
    }
    atualizar();
  });
  desenharModelos(); atualizar();
}

/* ── Ajustes do aplicativo (config_app.py) ────────────────────────
   Tudo salva na hora: cada controle chama app_ajuste_definir e a tela
   repinta com o estado que o backend devolveu. */

const ACENTOS_COR = {
  '': ['Laranja', '#c96442', '#d9795a', 'rgba(201,100,66,.14)'],
  rosa: ['Rosa', '#d4699a', '#e083ad', 'rgba(212,105,154,.14)'],
  vermelho: ['Vermelho', '#d0524a', '#dc6c64', 'rgba(208,82,74,.14)'],
  roxo: ['Roxo', '#9a7ad8', '#ae93e2', 'rgba(154,122,216,.14)'],
  azul: ['Azul', '#5b9bd5', '#78afe0', 'rgba(91,155,213,.14)'],
  verde: ['Verde', '#6fae7a', '#88c092', 'rgba(111,174,122,.14)'],
  ambar: ['Âmbar', '#d3a35c', '#ddb578', 'rgba(211,163,92,.14)'],
};

function aplicarAjustesApp() {
  const ap = ESTADO.app || {};
  const raiz = document.documentElement;
  raiz.style.setProperty('--fonte-chat-px', `${Number(ap.ui_fonte_chat_px) || 16}px`);
  raiz.style.setProperty('--fonte-codigo-px', `${Number(ap.ui_fonte_codigo_px) || 12.5}px`);
  if (ap.ui_acento) raiz.dataset.acento = ap.ui_acento; else delete raiz.dataset.acento;
  if (ap.ui_fonte_chat && ap.ui_fonte_chat !== 'padrao') raiz.dataset.fonteChat = ap.ui_fonte_chat;
  else delete raiz.dataset.fonteChat;
  raiz.classList.toggle('reduzir-animacoes', !!ap.ui_reduzir_animacoes);
  const entrada = $('#entrada');
  if (entrada) entrada.spellcheck = !!ap.composer_corretor;
  try { _atualizarBotaoEnviar(); } catch (_) { /* composer ainda não existe */ }
}

/* Aviso do Windows só quando a janela não está em foco; o backend confere
   se o tipo de aviso está ligado. */
let _ultimoAvisoSemFoco = 0;
function avisarSemFoco(tipo, titulo, texto) {
  if (document.hasFocus() || ESTADO.demo) return;
  const agora = Date.now();
  if (tipo === 'fim_tarefa' && agora - _ultimoAvisoSemFoco < 4000) return;
  _ultimoAvisoSemFoco = agora;
  const limpo = String(texto || '').replace(/```[\s\S]*?```/g, ' [código] ')
    .replace(/[*_`#>\[\]]/g, '').replace(/\s+/g, ' ').trim();
  tenta('notificar_windows', tipo, titulo, limpo.slice(0, 220));
}

/* ── Atalhos trocáveis ── */
const ATALHOS = [
  { id: 'nova_conversa', nome: 'Nova conversa', padrao: 'Ctrl+N', fazer: () => novaConversa() },
  { id: 'inicio', nome: 'Voltar ao início', padrao: 'Ctrl+Shift+H', fazer: () => voltarAoInicio() },
  { id: 'barra_lateral', nome: 'Recolher a barra lateral', padrao: 'Ctrl+B',
    fazer: () => { if (ESTADO.tela !== 'config') $('#btn-sidebar')?.click(); } },
  { id: 'buscar', nome: 'Buscar conversas (ou ajustes)', padrao: 'Ctrl+K',
    fazer: () => $(ESTADO.tela === 'config' ? '#cfg-busca' : '#busca')?.focus() },
  { id: 'code', nome: 'Abrir o Emily Code', padrao: 'Ctrl+Shift+K', fazer: () => irPara('code', { forcar: true }) },
  { id: 'config', nome: 'Abrir as configurações', padrao: 'Ctrl+,', fazer: () => irPara('config') },
  { id: 'cloud', nome: 'Abrir a nuvem', padrao: 'Ctrl+Shift+D', fazer: () => irPara('cloud', { forcar: true }) },
  { id: 'musica_play', nome: 'Música: tocar ou pausar', padrao: 'Ctrl+Alt+Espaço', fazer: () => Player.playPause() },
  { id: 'musica_proxima', nome: 'Música: próxima', padrao: 'Ctrl+Alt+ArrowRight', fazer: () => Player.proxima({ manual: true }) },
  { id: 'musica_anterior', nome: 'Música: anterior', padrao: 'Ctrl+Alt+ArrowLeft', fazer: () => Player.anterior(true) },
];
const ATALHOS_FIXOS = [
  ['Ctrl+Shift+O', 'Nova conversa (alternativo)'], ['Ctrl+1 … Ctrl+9', 'Abrir a conversa daquela posição'],
  ['Esc', 'Sair das configurações'], ['Esc duas vezes', 'Parar a Emily'], ['Segurar Ctrl', 'Mostrar os atalhos da barra lateral'],
];

function atalhoAtual(id) {
  const a = ATALHOS.find(x => x.id === id);
  return (ESTADO.app?.atalhos || {})[id] || a?.padrao || '';
}

function comboDoEvento(e) {
  let tecla = '';
  if (/^Key[A-Z]$/.test(e.code)) tecla = e.code.slice(3);
  else if (/^Digit\d$/.test(e.code)) tecla = e.code.slice(5);
  else if (e.code === 'Space') tecla = 'Espaço';
  else if (/^F([1-9]|1[0-2])$/.test(e.key)) tecla = e.key;
  else if (/^Arrow(Up|Down|Left|Right)$/.test(e.key)) tecla = e.key;
  else if (/^[,.;/\\\[\]'`=-]$/.test(e.key)) tecla = e.key;
  if (!tecla) return '';
  const combo = `${e.ctrlKey ? 'Ctrl+' : ''}${e.altKey ? 'Alt+' : ''}${e.shiftKey ? 'Shift+' : ''}${tecla}`;
  // Sem Ctrl/Alt só vale tecla F: senão digitar no chat dispararia atalho.
  return (e.ctrlKey || e.altKey || /^(Shift\+)?F\d/.test(combo)) ? combo : '';
}

const rotuloCombo = c => String(c || '').replace('ArrowRight', '→').replace('ArrowLeft', '←')
  .replace('ArrowUp', '↑').replace('ArrowDown', '↓');
const kbdCombo = c => rotuloCombo(c).split('+').map(p => `<kbd>${esc(p)}</kbd>`).join('<span class="cfg-kbd-mais">+</span>');

function cfgDesativada(texto) {
  return `<div class="cfg-desativada">${svg(ICO.info, 'item-ico')}<div><strong>Desativada por enquanto</strong><p>${esc(texto)}</p></div></div>`;
}

const _bytes = n => {
  n = Number(n) || 0;
  if (n < 1024) return `${n} B`;
  const u = ['KB', 'MB', 'GB', 'TB']; let i = -1;
  do { n /= 1024; i++; } while (n >= 1024 && i < u.length - 1);
  return `${n.toLocaleString('pt-BR', { maximumFractionDigits: n < 10 ? 1 : 0 })} ${u[i]}`;
};
const _tokens = n => {
  n = Number(n) || 0;
  if (n >= 1e6) return `${(n / 1e6).toLocaleString('pt-BR', { maximumFractionDigits: 1 })} mi`;
  if (n >= 1e3) return `${(n / 1e3).toLocaleString('pt-BR', { maximumFractionDigits: 1 })} mil`;
  return String(n);
};

function _segAjuste(chave, atual, opcoes) {
  return `<div class="cfg-seg" role="radiogroup">${opcoes.map(([v, r]) => `
    <button type="button" role="radio" class="cfg-seg-op${v === atual ? ' ativa' : ''}" aria-checked="${v === atual}"
            data-ajuste-opcao="${chave}" data-valor="${esc(JSON.stringify(v))}">${esc(r)}</button>`).join('')}</div>`;
}
const _linhaAjuste = (ico, tit, sub, controle, extra = '') => `
  <div class="item${extra}">${svg(ico, 'item-ico')}
    <div class="item-txt"><strong>${esc(tit)}</strong><small>${esc(sub)}</small></div>${controle}</div>`;
const _chaveAjuste = (chave, tit, ligado, desligada = false) =>
  `<button class="chave" role="switch" data-ajuste="${chave}" aria-label="${esc(tit)}" aria-checked="${!!ligado}"${desligada ? ' disabled' : ''}></button>`;
const _faixaAjuste = (chave, min, max, passo, valor, rot) => `
  <input type="range" class="vol-slider" data-ajuste-faixa="${chave}" min="${min}" max="${max}" step="${passo}" value="${valor}" aria-label="${esc(rot)}">
  <span class="vol-valor" data-faixa-valor="${chave}">${String(valor).replace('.', ',')} px</span>`;

function PAGINAS_NOVAS_CFG({ a, ap, pf, linhaChave, publico }) {
  const iw = ap.inicio_windows || {};
  const inicial = ((pf.nome || 'V')[0] || 'V').toUpperCase();
  const ronova = ESTADO.tema === 'ronova';
  const geral = secao('Geral', `
    <div class="lista">
      ${_linhaAjuste(ICO.raio, 'Abrir com o Windows', iw.disponivel ? 'A Emily abre sozinha quando você entra no Windows' : (iw.motivo || 'Indisponível neste PC'),
        _chaveAjuste('abrir_com_windows', 'Abrir com o Windows', iw.ativo, !iw.disponivel))}
      ${_linhaAjuste(ICO.olho, 'Abrir escondida', 'Ao abrir com o Windows, fica na bandeja em vez de mostrar a janela',
        _chaveAjuste('iniciar_oculta', 'Abrir escondida', ap.iniciar_oculta))}
    </div>
    <h3 class="cfg-sub">Conversas</h3>
    <div class="lista">
      ${_linhaAjuste(ICO.arquivar, 'Arquivar conversas paradas', 'Fixadas, com tarefa pendente e a conversa aberta nunca saem da lista', '', ' cfg-item-col')}
      <div class="item cfg-item-ctrl">${_segAjuste('arquivar_inativas_dias', Number(ap.arquivar_inativas_dias) || 0,
        [[0, 'Nunca'], [7, '7 dias'], [14, '14 dias'], [30, '30 dias'], [90, '90 dias']])}</div>
    </div>
    <h3 class="cfg-sub">Perfil e entrada</h3>
    <div class="lista"><div class="item">${svg(ICO.pessoa, 'item-ico')}<div class="item-txt"><strong>Trocar de perfil</strong><small>Volta à escolha entre perfil privado e espaço sem senha. Nada é apagado.</small></div><button class="btn-linha" id="cfg-sair-perfil" type="button">Sair</button></div><p class="secao-nota" id="cfg-sair-status" role="status" hidden></p></div>`,
    '', '', 'geral');

  const personalizacao = secao('Personalização', `
    <div class="perf-foto">
      <div class="perf-av" id="perf-av">${pf.avatar_usuario ? `<img src="${pf.avatar_usuario}" alt="">` : esc(inicial)}</div>
      <div class="perf-foto-txt"><button class="btn-linha" id="perf-trocar-foto" type="button">Trocar foto</button>
        <small>Sua foto aparece só no seu canto. O retrato da Emily não muda.</small></div>
    </div>
    <label class="campo"><span>Seu nome</span>
      <input id="perf-nome" value="${esc(pf.nome || '')}" placeholder="Como a Emily te chama" spellcheck="false"></label>
    <label class="campo"><span>Instruções personalizadas</span>
      <textarea id="perf-pers" rows="5" placeholder="Ex.: fala mais curto, me chama de chefe, segura os palavrões quando eu tô no trabalho..." spellcheck="false">${esc(pf.personalidade_extra || '')}</textarea>
      <small>Entra por cima do jeito dela, sem substituir a base. Salva quando você sai do campo.</small></label>
    <p class="secao-nota" id="perf-status" role="status" aria-live="polite"></p>
    ${publico ? `<div id="cfg-personalizacao">
      <h3 class="cfg-sub">Estilo e consentimentos</h3>
      <div class="cfg-exp-linhas"><label class="campo"><span>Estilo da Emily</span><select id="cfg-exp-estilo"></select></label><label class="campo"><span>Tamanho das respostas</span><select id="cfg-exp-tamanho"><option value="curtas">Mais curtas</option><option value="natural">Natural</option><option value="detalhadas">Mais detalhadas</option></select></label></div>
      <label class="campo"><span>Instruções deste espaço</span><textarea id="cfg-exp-instrucoes" rows="4" maxlength="4000" placeholder="Como a Emily deve conversar com você"></textarea></label>
      <div class="lista">
        <div class="item">${svg(ICO.chat, 'item-ico')}<div class="item-txt"><strong>Memória comum e unificada</strong><small>Lembrar fatos e preferências somente deste perfil local</small></div><button class="chave" id="cfg-exp-memoria" role="switch" aria-label="Memória comum e unificada" aria-checked="true"></button></div>
        <div class="item">${svg(ICO.raio, 'item-ico')}<div class="item-txt"><strong>Iniciativa experimental</strong><small>Pequenas ações úteis por conta própria, dentro dos consentimentos</small></div><button class="chave" id="cfg-exp-iniciativa" role="switch" aria-label="Iniciativa experimental" aria-checked="false"></button></div>
        <div class="item">${svg(ICO.olho, 'item-ico')}<div class="item-txt"><strong>Ver e controlar a tela</strong><small>Capturas, mouse e teclado</small></div><button class="chave" id="cfg-exp-tela" role="switch" aria-label="Ver e controlar a tela" aria-checked="false"></button></div>
        <div class="item">${svg(ICO.terminal, 'item-ico')}<div class="item-txt"><strong>Abrir e controlar programas</strong><small>Aplicativos e comandos autorizados</small></div><button class="chave" id="cfg-exp-programas" role="switch" aria-label="Abrir e controlar programas" aria-checked="false"></button></div>
        <div class="item">${svg(ICO.pasta, 'item-ico')}<div class="item-txt"><strong>Acessar arquivos</strong><small>Dentro dos limites de segurança do programa</small></div><button class="chave" id="cfg-exp-arquivos" role="switch" aria-label="Acessar arquivos" aria-checked="false"></button></div>
      </div>
      <p class="secao-nota" id="cfg-exp-status" role="status" aria-live="polite"></p>
    </div>` : ''}`, '', '', 'personalizacao');

  const aparencia = secao('Aparência', `
    <h3 class="cfg-sub cfg-sub-topo">Tema</h3>
    ${htmlTemas(ESTADO.tema || 'padrao')}
    <h3 class="cfg-sub">Cor de destaque</h3>
    <div class="cfg-acentos" role="radiogroup" aria-label="Cor de destaque">${Object.entries(ACENTOS_COR).map(([id, [nome, cor]]) => `
      <button type="button" role="radio" class="cfg-acento${(ap.ui_acento || '') === id ? ' ativa' : ''}" aria-checked="${(ap.ui_acento || '') === id}"
              data-ajuste-opcao="ui_acento" data-valor="${esc(JSON.stringify(id))}" title="${esc(nome)}" style="--cor:${cor}"><span>${esc(nome)}</span></button>`).join('')}</div>
    <p class="secao-nota" id="cfg-acento-nota"${ronova ? '' : ' hidden'}>O tema Ronova tem as cores dele. A cor de destaque vale no tema Emily.</p>
    <h3 class="cfg-sub">Texto</h3>
    <div class="lista">
      ${_linhaAjuste(ICO.lapis, 'Fonte das conversas', 'A letra das mensagens no chat', _segAjuste('ui_fonte_chat', ap.ui_fonte_chat || 'padrao', [['padrao', 'Padrão'], ['serifa', 'Serifa'], ['mono', 'Mono']]))}
      ${_linhaAjuste(ICO.chat, 'Tamanho do texto do chat', 'Padrão: 16 px', _faixaAjuste('ui_fonte_chat_px', 13, 21, 0.5, ap.ui_fonte_chat_px ?? 16, 'Tamanho do texto do chat'))}
      ${_linhaAjuste(ICO.codigo, 'Tamanho do código', 'Padrão: 12,5 px', _faixaAjuste('ui_fonte_codigo_px', 11, 17, 0.5, ap.ui_fonte_codigo_px ?? 12.5, 'Tamanho do código'))}
    </div>
    <h3 class="cfg-sub">Movimento</h3>
    <div class="lista">
      ${_linhaAjuste(ICO.ondas, 'Reduzir animações', 'Tira transições e efeitos de movimento da interface', _chaveAjuste('ui_reduzir_animacoes', 'Reduzir animações', ap.ui_reduzir_animacoes))}
    </div>`, '', '', 'aparencia');

  const caixa = secao('Caixa de texto', `
    <div class="lista">
      ${_linhaAjuste(ICO.tecla, 'Enviar mensagem com', 'Com Ctrl+Enter, o Enter sozinho quebra a linha', _segAjuste('composer_enviar', ap.composer_enviar || 'enter', [['enter', 'Enter'], ['ctrl_enter', 'Ctrl+Enter']]))}
      ${_linhaAjuste(ICO.raio, 'Mensagem durante uma tarefa', 'Complementar entra na tarefa atual. Fila espera ela terminar', _segAjuste('composer_durante_tarefa', ap.composer_durante_tarefa || 'complemento', [['complemento', 'Complementar'], ['fila', 'Fila']]))}
      ${_linhaAjuste(ICO.check, 'Corretor ortográfico', 'Sublinha palavras erradas enquanto você digita', _chaveAjuste('composer_corretor', 'Corretor ortográfico', ap.composer_corretor))}
    </div>`, 'A dica embaixo da caixa de texto muda junto com esses ajustes.', '', 'caixa');

  const notificacoes = secao('Notificações', `
    <div class="lista">
      ${_linhaAjuste(ICO.check, 'Quando ela terminar de responder', 'Aviso do Windows com o começo da resposta', _chaveAjuste('notificar_fim_tarefa', 'Avisar quando terminar', ap.notificar_fim_tarefa))}
      ${_linhaAjuste(ICO.escudo, 'Quando ela pedir permissão ou fizer uma pergunta', 'Pra você não deixar uma tarefa parada esperando', _chaveAjuste('notificar_aprovacao', 'Avisar aprovações', ap.notificar_aprovacao))}
      ${_linhaAjuste(ICO.sino, 'Testar aviso', 'Manda um aviso de exemplo agora', '<button class="btn-linha" id="cfg-notif-teste" type="button">Testar</button>')}
    </div>`, 'Os avisos só aparecem quando a janela da Emily não está em foco.', '', 'notificacoes');

  const atalhos = secao('Atalhos de teclado', `
    <div class="lista" id="cfg-atalhos"></div>
    <div class="cfg-acoes-fim"><button class="btn-linha" id="cfg-atalhos-reset" type="button">Restaurar todos</button></div>
    <h3 class="cfg-sub">Fixos</h3>
    <div class="lista">${ATALHOS_FIXOS.map(([c, n]) => `<div class="item cfg-atalho"><div class="item-txt"><strong>${esc(n)}</strong></div><span class="cfg-kbd">${c.includes('+') && !c.includes('…') ? kbdCombo(c) : `<kbd>${esc(c)}</kbd>`}</span></div>`).join('')}</div>`,
    'Clique em Trocar e aperte a combinação nova. Use Ctrl, Alt ou uma tecla F. Esc cancela.', '', 'atalhos');

  const iniciativa = secao('Iniciativa', `
    <div class="lista">
      ${linhaChave('autonomia_experimental', ICO.raio, 'Autonomia experimental',
        'Age por conta própria em coisas simples. Ordens explícitas suas dispensam confirmação repetida', a.autonomia_experimental)}
      ${linhaChave('espiadinha', ICO.olho, 'Espiadinha', 'De vez em quando ela dá uma olhada na sua aba e comenta algo', a.espiadinha)}
      ${a.pet_desktop_disponivel ? linhaChave('pet_desktop_ativo', ICO.pessoa, 'Emily na área de trabalho',
        'Mostra a Emily animada; arraste para mover e clique com o botão direito para abrir o chat', a.pet_desktop_ativo) : ''}
    </div>`, '', '', 'comportamento');

  const dados = secao('Dados e armazenamento', `<div id="cfg-dados"><p class="secao-nota">Medindo o espaço…</p></div>`,
    'Tudo fica neste computador. Apagar aqui não tem volta.', '', 'dados');
  const uso = secao('Uso de tokens', `
    ${_segAjuste('_uso_periodo', ESTADO.usoPeriodo || '7d', [['hoje', 'Hoje'], ['7d', '7 dias'], ['30d', '30 dias'], ['tudo', 'Tudo']])}
    <div id="cfg-uso"><p class="secao-nota">Somando…</p></div>`,
    'Conta só números de cada chamada ao modelo, nada do texto das conversas.', '', 'uso');
  const navegador = secao('Navegador interno', `<div id="cfg-navdados"><p class="secao-nota">Medindo…</p></div>`,
    'Limpar fecha o navegador interno. Ele reabre sozinho na próxima vez que a Emily precisar.', '', 'navegador');

  return geral + personalizacao + aparencia + caixa + notificacoes + atalhos + iniciativa + dados + uso + navegador;
}

function _pintarAjustes() {
  const ap = ESTADO.app || {};
  $$('.config [data-ajuste]').forEach(ch => {
    const v = ch.dataset.ajuste === 'abrir_com_windows' ? ap.inicio_windows?.ativo : ap[ch.dataset.ajuste];
    ch.setAttribute('aria-checked', String(!!v));
  });
  $$('.config [data-ajuste-opcao]').forEach(b => {
    if (b.dataset.ajusteOpcao.startsWith('_')) return;
    const atual = ap[b.dataset.ajusteOpcao] ?? '';
    const ativa = JSON.stringify(atual) === b.dataset.valor;
    b.classList.toggle('ativa', ativa); b.setAttribute('aria-checked', String(ativa));
  });
  $$('.config [data-ajuste-faixa]').forEach(r => {
    const chave = r.dataset.ajusteFaixa;
    if (document.activeElement !== r && ap[chave] != null) r.value = ap[chave];
    r.style.setProperty('--pct', `${(r.value - r.min) / (r.max - r.min) * 100}%`);
    const rot = $(`[data-faixa-valor="${chave}"]`);
    if (rot) rot.textContent = `${String(r.value).replace('.', ',')} px`;
  });
  const nota = $('#cfg-acento-nota');
  if (nota) nota.hidden = ESTADO.tema !== 'ronova';
}

async function definirAjusteApp(chave, valor) {
  const r = await tenta('app_ajuste_definir', chave, valor);
  if (r?.estado) ESTADO.app = { ...ESTADO.app, ...r.estado };
  if (!r?.ok) toast(r?.mensagem || 'Não consegui salvar esse ajuste', 'erro');
  aplicarAjustesApp();
  _pintarAjustes();
  return !!r?.ok;
}

function desenharAtalhos() {
  const box = $('#cfg-atalhos');
  if (!box) return;
  const proprios = ESTADO.app?.atalhos || {};
  box.innerHTML = ATALHOS.map(a => `
    <div class="item cfg-atalho" data-atalho="${a.id}">
      <div class="item-txt"><strong>${esc(a.nome)}</strong>${proprios[a.id] ? `<small>Padrão: ${esc(rotuloCombo(a.padrao))}</small>` : ''}</div>
      <span class="cfg-kbd">${kbdCombo(atalhoAtual(a.id))}</span>
      <button class="btn-linha" type="button" data-atalho-trocar="${a.id}">Trocar</button>
      ${proprios[a.id] ? `<button class="btn-linha" type="button" data-atalho-padrao="${a.id}">Padrão</button>` : ''}
    </div>`).join('');
  const salvar = async mapa => { if (await definirAjusteApp('atalhos', mapa)) desenharAtalhos(); };
  $$('[data-atalho-padrao]', box).forEach(b => b.onclick = () => {
    const mapa = { ...(ESTADO.app?.atalhos || {}) }; delete mapa[b.dataset.atalhoPadrao]; salvar(mapa);
  });
  $$('[data-atalho-trocar]', box).forEach(b => b.onclick = () => {
    const id = b.dataset.atalhoTrocar;
    const kbd = $(`[data-atalho="${id}"] .cfg-kbd`, box);
    kbd.innerHTML = '<span class="cfg-kbd-ouvindo">Aperte a combinação…</span>';
    ESTADO.gravandoAtalho = true;
    const terminar = () => { ESTADO.gravandoAtalho = false; window.removeEventListener('keydown', ouvir, true); };
    const ouvir = e => {
      if (['Control', 'Alt', 'Shift', 'Meta'].includes(e.key)) return;
      e.preventDefault(); e.stopPropagation();
      if (e.key === 'Escape') { terminar(); desenharAtalhos(); return; }
      const combo = comboDoEvento(e);
      if (!combo) { kbd.innerHTML = '<span class="cfg-kbd-ouvindo">Use Ctrl, Alt ou uma tecla F</span>'; return; }
      const outro = ATALHOS.find(x => x.id !== id && atalhoAtual(x.id) === combo);
      if (outro) { kbd.innerHTML = `<span class="cfg-kbd-ouvindo">Já é de "${esc(outro.nome)}"</span>`; return; }
      terminar();
      const mapa = { ...(ESTADO.app?.atalhos || {}) };
      if (combo === ATALHOS.find(x => x.id === id).padrao) delete mapa[id]; else mapa[id] = combo;
      salvar(mapa);
    };
    window.addEventListener('keydown', ouvir, true);
  });
}

async function carregarDadosCfg() {
  const box = $('#cfg-dados');
  if (!box) return;
  const d = await tenta('dados_estado');
  if (!box.isConnected) return;
  if (!d?.ok) { box.innerHTML = '<p class="secao-nota">Não consegui medir agora.</p>'; return; }
  const total = (d.itens || []).reduce((s, i) => s + (i.bytes || 0), 0);
  box.innerHTML = `
    <div class="cfg-numeros">
      <div><strong>${_bytes(total)}</strong><small>no total</small></div>
      <div><strong>${d.conversas}</strong><small>conversas</small></div>
      <div><strong>${d.arquivadas}</strong><small>arquivadas</small></div>
    </div>
    <div class="lista">${(d.itens || []).map(i => `
      <div class="item">${svg(ICO.disco, 'item-ico')}<div class="item-txt"><strong>${esc(i.nome)}</strong><small>${i.existe ? _bytes(i.bytes) : 'Vazio'}</small></div>
        <span class="cfg-barra"><span style="width:${total ? Math.max(2, i.bytes / total * 100) : 0}%"></span></span></div>`).join('')}</div>
    <h3 class="cfg-sub">Ações</h3>
    <div class="lista">
      ${_linhaAjuste(ICO.pasta, 'Abrir a pasta de dados', d.pasta || '', '<button class="btn-linha" type="button" data-dados="abrir">Abrir</button>')}
      ${_linhaAjuste(ICO.baixar, 'Limpar downloads que não terminaram', 'Só arquivos parados há mais de 10 minutos', '<button class="btn-linha" type="button" data-dados="parciais">Limpar</button>')}
      ${_linhaAjuste(ICO.arquivar, 'Apagar as conversas arquivadas', `${d.arquivadas} conversa(s). Uma tarefa em andamento fica`, `<button class="btn-linha perigo" type="button" data-dados="arquivadas"${d.arquivadas ? '' : ' disabled'}>Apagar</button>`)}
      ${_linhaAjuste(ICO.cerebro, 'Apagar a memória sobre você', 'Esquece todos os fatos. As pessoas do Discord ficam', '<button class="btn-linha perigo" type="button" data-dados="memoria">Apagar</button>')}
    </div>`;
  $$('[data-dados]', box).forEach(b => b.onclick = async () => {
    const acao = b.dataset.dados;
    if (acao === 'abrir') { if (!await tenta('dados_abrir_pasta')) toast('Não consegui abrir a pasta', 'erro'); return; }
    if (acao === 'arquivadas' && !confirm(`Apagar ${d.arquivadas} conversa(s) arquivada(s)? Não tem volta.`)) return;
    if (acao === 'memoria' && !confirm('Apagar tudo que a Emily lembra sobre você? Não tem volta.')) return;
    b.disabled = true;
    const metodo = { parciais: 'dados_limpar_parciais', arquivadas: 'dados_apagar_arquivadas', memoria: 'dados_apagar_memoria' }[acao];
    const r = await tenta(metodo);
    if (!r?.ok) toast(r?.mensagem || 'Não consegui fazer isso', 'erro');
    else toast({ parciais: `${r.removidos} arquivo(s) removido(s)`, arquivadas: `${r.apagadas} conversa(s) apagada(s)`,
                 memoria: `${r.apagados} fato(s) esquecido(s)` }[acao]);
    carregarDadosCfg();
  });
}

async function carregarUsoCfg() {
  const box = $('#cfg-uso');
  if (!box) return;
  const r = await tenta('uso_tokens', ESTADO.usoPeriodo || '7d');
  if (!box.isConnected) return;
  if (!r?.ok) { box.innerHTML = '<p class="secao-nota">Não consegui ler o registro agora.</p>'; return; }
  const t = r.total || {};
  const desde = r.registro_desde ? new Date(r.registro_desde * 1000).toLocaleDateString('pt-BR') : '';
  box.innerHTML = `
    <div class="cfg-numeros">
      <div><strong>${_tokens(t.entrada)}</strong><small>tokens de entrada</small></div>
      <div><strong>${_tokens(t.saida)}</strong><small>tokens de saída</small></div>
      <div><strong>${_tokens(t.cache)}</strong><small>do cache</small></div>
      <div><strong>${t.chamadas || 0}</strong><small>chamadas</small></div>
    </div>
    ${(r.modelos || []).length ? `<div class="cfg-tabela" role="table">
      <div class="cfg-tabela-cab" role="row"><span>Modelo</span><span>Chamadas</span><span>Entrada</span><span>Saída</span><span>Cache</span></div>
      ${r.modelos.map(m => `<div role="row"><span title="${esc(m.provedor)}">${esc(m.modelo)}</span><span>${m.chamadas}</span><span>${_tokens(m.entrada)}</span><span>${_tokens(m.saida)}</span><span>${_tokens(m.cache)}</span></div>`).join('')}
    </div>` : '<p class="secao-nota">Nenhuma chamada nesse período.</p>'}
    ${desde ? `<p class="secao-nota">O registro mais antigo é de ${esc(desde)}. Antes disso não há números guardados.</p>` : ''}`;
}

async function carregarNavegadorCfg() {
  const box = $('#cfg-navdados');
  if (!box) return;
  const r = await tenta('navegador_interno_dados');
  if (!box.isConnected) return;
  const tam = r?.tamanhos || {};
  const grupos = [['historico', 'Histórico', 'Páginas visitadas, sessões e favicons', ICO.volta],
    ['cookies', 'Cookies e dados de sites', 'Desconecta das contas abertas no navegador interno', ICO.globo],
    ['cache', 'Cache', 'Imagens e arquivos guardados pra abrir mais rápido', ICO.disco],
    ['senhas', 'Senhas e preenchimento automático', 'Logins e formulários lembrados', ICO.escudo]];
  box.innerHTML = `<div class="lista">${grupos.map(([id, nome, sub, ico]) => `
      <label class="item clicavel">${svg(ico, 'item-ico')}<div class="item-txt"><strong>${esc(nome)}</strong><small>${esc(sub)} · ${_bytes(tam[id])}</small></div>
        <input type="checkbox" class="cfg-check" data-nav-grupo="${id}"${id === 'cache' ? ' checked' : ''}></label>`).join('')}</div>
    <div class="cfg-acoes-fim"><button class="btn-linha perigo" id="cfg-nav-limpar" type="button">Limpar selecionados</button></div>`;
  $('#cfg-nav-limpar').onclick = async () => {
    const escolhidos = $$('[data-nav-grupo]:checked', box).map(c => c.dataset.navGrupo);
    if (!escolhidos.length) { toast('Escolha o que limpar', 'erro'); return; }
    if (!confirm('Limpar os dados escolhidos do navegador interno? Não tem volta.')) return;
    $('#cfg-nav-limpar').disabled = true;
    const res = await tenta('navegador_interno_limpar', escolhidos);
    if (res?.ok) toast(`Limpo. ${_bytes(res.liberado)} liberados`);
    else toast(res?.erro || 'Não consegui limpar o navegador', 'erro');
    carregarNavegadorCfg();
  };
}

const CARREGAR_PAGINA_CFG = { dados: carregarDadosCfg, uso: carregarUsoCfg, navegador: carregarNavegadorCfg };

function ligarPaginasNovas() {
  $$('.config [data-ajuste]').forEach(ch => ch.onclick = () => {
    if (ch.disabled) return;
    definirAjusteApp(ch.dataset.ajuste, ch.getAttribute('aria-checked') !== 'true');
  });
  $$('.config [data-ajuste-opcao]').forEach(b => b.onclick = () => {
    const valor = JSON.parse(b.dataset.valor);
    if (b.dataset.ajusteOpcao === '_uso_periodo') {
      ESTADO.usoPeriodo = valor;
      $$('[data-ajuste-opcao="_uso_periodo"]').forEach(x => {
        const ativa = x === b; x.classList.toggle('ativa', ativa); x.setAttribute('aria-checked', String(ativa));
      });
      carregarUsoCfg();
      return;
    }
    definirAjusteApp(b.dataset.ajusteOpcao, valor);
  });
  $$('.config [data-ajuste-faixa]').forEach(r => {
    const chave = r.dataset.ajusteFaixa;
    r.oninput = () => {
      // Prévia ao vivo; grava quando solta.
      ESTADO.app = { ...ESTADO.app, [chave]: Number(r.value) };
      aplicarAjustesApp(); _pintarAjustes();
    };
    r.onchange = () => definirAjusteApp(chave, Number(r.value));
  });
  // O tema também muda a nota da cor de destaque.
  $$('.tema-opcao').forEach(b => b.addEventListener('click', () => setTimeout(_pintarAjustes, 0)));
  _pintarAjustes();
  desenharAtalhos();
  const reset = $('#cfg-atalhos-reset');
  if (reset) reset.onclick = async () => { if (await definirAjusteApp('atalhos', {})) desenharAtalhos(); };
  const teste = $('#cfg-notif-teste');
  if (teste) teste.onclick = async () => {
    const ok = await tenta('notificar_windows', 'teste', 'Emily', 'Assim aparecem os avisos quando eu terminar ou precisar de você.');
    toast(ok ? 'Aviso enviado' : 'O Windows não mostrou o aviso', ok ? 'ok' : 'erro');
  };

  // Perfil: salva ao sair do campo.
  const nome = $('#perf-nome'), pers = $('#perf-pers');
  const salvarPerfil = async () => {
    const ok = await tenta('definir_perfil', nome.value.trim(), pers.value);
    const st = $('#perf-status');
    if (st) { st.textContent = ok ? 'Salvo.' : 'Não consegui salvar.'; st.style.color = ok ? 'var(--ok)' : 'var(--erro)'; }
    if (ok && nome.value.trim()) { const pn = $('#perfil-nome'); if (pn) pn.textContent = nome.value.trim(); }
  };
  if (nome && pers) { nome.onchange = salvarPerfil; pers.onchange = salvarPerfil; }
  const foto = $('#perf-trocar-foto');
  if (foto) foto.onclick = async () => {
    const uri = await tenta('escolher_avatar');
    if (!uri) { toast('Não troquei a foto', 'erro'); return; }
    $('#perf-av').innerHTML = `<img src="${uri}" alt="">`;
    const pav = $('#perfil-av'); if (pav) pav.innerHTML = `<img src="${uri}" alt="">`;
    toast('Foto atualizada');
  };
  CARREGAR_PAGINA_CFG[ESTADO.cfgPagina]?.();
}

async function montarConfig() {
  const corpo = $('#cfg-corpo');
  if (!corpo) return;
  const geracao = _navegacaoGeracao;

  /* Tudo que a tela mostra vem numa tacada só. Não há mais a seção "Modos"
     (que puxava listar_modos, lento por importar o catálogo inteiro): o único
     controle de Discord agora é "Acompanhar o Discord", na Automação.
     "Abrir rápido" e as opções de downloads saíram a pedido do Vitor —
     desatualizadas; as ferramentas de download continuam no chat. */
  const [autom, fatos, sis, pessoas, vol, discordMod, pttTecla, gateway, visualMod, perms, provedor, extensao] = await Promise.all([
    tenta('estado_automacao'),
    tenta('listar_memoria'), tenta('sistema'),
    tenta('listar_pessoas_discord'),
    tenta('volume_voz'), tenta('discord_modelo'), tenta('ptt_tecla_estado'),
    // Conexão do celular está desativada (gateway antigo fora do ar): não consulta.
    null, tenta('visual_modelo_estado'),
    tenta('permissoes_estado'), tenta('provedor_publico_estado'), tenta('navegador_extensao_pareamento'),
  ]);
  const [perfilCfg, appCfg] = await Promise.all([tenta('estado_perfil'), tenta('app_ajustes_estado')]);
  if (appCfg?.ok) { ESTADO.app = appCfg; aplicarAjustesApp(); }
  const ap = ESTADO.app || {};
  const pf = perfilCfg || {};
  /* As TVs são leitura de arquivo local (tvs_salvas.json): barata e não
     depende de rede. Vai em chamada separada pra a tela não esperar nada. */
  const tvs = await tenta('tv_dispositivos');
  if (geracao !== _navegacaoGeracao || ESTADO.tela !== 'config' || !corpo.isConnected) return;

  const linhaChave = (id, ico, tit, sub, ligado) => `
    <div class="item">
      ${svg(ico, 'item-ico')}
      <div class="item-txt"><strong>${esc(tit)}</strong><small>${esc(sub)}</small></div>
      <button class="chave" role="switch" data-chave="${id}" aria-label="${esc(tit)}" aria-checked="${!!ligado}"></button>
    </div>`;

  const a = autom || {};
  const volumeCarregado = vol == null ? 1 : Number(vol);
  const volPct = Math.round(Math.max(0, Math.min(150,
    Number.isFinite(volumeCarregado) ? volumeCarregado * 100 : 100)));
  const dm = discordMod || {};
  ESTADO.visualMod = visualMod || {};
  ESTADO.discordMod = dm;   // ligarConfig() lê daqui (fora do escopo desta fn)
  corpo.innerHTML =
    secao('Conexão de IA', `<div id="cfg-provedor" class="cfg-provedor">
      <div class="cfg-provedor-marca"><img src="editor-assets/moonshot-ai.webp" alt="" width="48" height="48"><div><strong>Kimi K3.1 Pro</strong><small>Gratuito, sem chave de API · até 1M de contexto</small></div></div>
      <p class="secao-nota">Comece sem criar uma conta. As mensagens passam pela ponte limitada da Emily e chegam à NVIDIA para gerar a resposta. Sua chave de API não é necessária e nenhuma credencial do criador entra neste aplicativo.</p>
      <div class="cfg-provedor-acoes"><button class="btn-linha destaque" id="cfg-kimi-usar" type="button">Usar Kimi K3.1 Pro</button></div>
      <p class="secao-nota" id="cfg-kimi-status" role="status" aria-live="polite"></p>
      <div class="cfg-provedor-marca"><img src="assets/omniroute.svg" alt="" width="48" height="48"><div><strong>OmniRoute</strong><small>Um endereço para os modelos que você conectou</small></div></div>
      <p class="secao-nota">A conexão usa a API compatível com OpenAI. O endpoint é o endereço do seu OmniRoute, não o do Kiro ou da Anthropic.</p>
      <label class="campo"><span>Endereço da API</span><input id="cfg-provedor-base" type="url" autocomplete="off" spellcheck="false" placeholder="http://localhost:20128/v1"></label>
      <label class="campo"><span>Chave de acesso</span><input id="cfg-provedor-chave" type="password" autocomplete="off" spellcheck="false" placeholder="Cole a chave do OmniRoute"><small>A chave salva não é exibida. Deixe vazio para mantê-la.</small></label>
      <div class="cfg-provedor-acoes"><button class="btn-linha" id="cfg-provedor-modelos" type="button">Buscar modelos</button><button class="btn-linha" id="cfg-provedor-ajuda" type="button">Guia do OmniRoute</button></div>
      <label class="campo"><span>Modelo para conversar</span><select id="cfg-provedor-modelo"></select></label>
      <p class="secao-nota" id="cfg-provedor-contagem"></p>
      <label class="cfg-provedor-consentimento"><input id="cfg-provedor-consentimento" type="checkbox"><span>Entendo que as mensagens são enviadas ao serviço escolhido e que o uso pode ter custos.</span></label>
      <button class="btn-linha destaque" id="cfg-provedor-testar" type="button" disabled>Testar e salvar conexão</button>
      <p class="secao-nota" id="cfg-provedor-status" role="status" aria-live="polite"></p>
    </div>`, 'Os modelos disponíveis aparecem no seletor do chat depois que você salvar e reabrir a Emily. O Kimi continua disponível junto do provedor configurado. Chats e memórias deste espaço não mudam.', '', 'provedor') +
    PAGINAS_NOVAS_CFG({ a, ap, pf, linhaChave, publico: !!provedor?.disponivel }) +
    secaoPermissoes(perms || {}) +
    secao('Voz',
      `<div id="cfg-voz-fish" class="voz-fish" aria-live="polite"></div>
       <div class="lista">
         <div class="item">
           ${svg(ICO.tecla, 'item-ico')}
           <div class="item-txt"><strong>Tecla para falar</strong><small>Segure para falar com a Emily neste computador</small></div>
           <button class="cfg-ptt-botao" id="cfg-ptt-tecla" type="button" aria-label="Alterar tecla para falar">
             <kbd id="cfg-ptt-rotulo">${esc(pttTecla?.rotulo || 'Botão lateral 2')}</kbd>${svg(ICO.seta, 'ico')}
           </button>
         </div>
         ${linhaChave('audio_preprocess_denoise', ICO.filtro, 'Redução de ruído (RNNoise)',
           'Limpa ruído de fundo antes de enviar o áudio ao Whisper', a.audio_preprocess_denoise)}
         ${linhaChave('audio_preprocess_normalize', ICO.nivel, 'Normalizar volume',
           'Equilibra falantes baixos e altos com loudnorm', a.audio_preprocess_normalize)}
         ${linhaChave('audio_preprocess_vad', ICO.corte, 'Cortar silêncio (Silero VAD)',
           'Remove trechos sem fala e reduz alucinações do Whisper', a.audio_preprocess_vad)}
         ${linhaChave('mudo', ICO.mudo, 'Voz muda',
           'Ela continua respondendo por texto, sem falar', a.mudo)}
         <div class="item">
           ${svg(ICO.voz, 'item-ico')}
           <div class="item-txt"><strong>Volume da voz</strong><small>Quão alta a Emily fala (afeta o Discord também)</small></div>
           <input type="range" class="vol-slider" id="cfg-volume" min="0" max="150" step="5"
                  value="${volPct}" aria-label="Volume da voz">
           <span class="vol-valor" id="cfg-volume-valor">${volPct}%</span>
         </div>
       </div>`, '', '', 'voz') +
    secao('Agente visual', `
      <div class="campo"><span>Modelo para ver e controlar a tela</span>
        <button class="sel-discord-modelo cfg-visual-selector" id="cfg-visual-modelo" type="button" aria-label="Modelo do agente visual">
          <span class="sel-rot"></span>${svg(ICO.seta, 'sel-chev')}
        </button>
      </div>
      <div class="campo"><span>Nível de raciocínio (thinking)</span>
        <button class="sel-discord-modelo cfg-visual-selector" id="cfg-visual-raciocinio" type="button" aria-label="Raciocínio do agente visual">
          <span class="sel-rot"></span>${svg(ICO.seta, 'sel-chev')}
        </button>
      </div>
      <button class="btn-linha destaque" id="cfg-visual-salvar" hidden>Salvar agente visual</button>`,
      'Escolha independente do chat. Vale para as decisões e a verificação do resultado. O modelo precisa aceitar imagens. Salva assim que você escolhe e vale na próxima decisão.', '', 'visual') +
    secao('Discord',
      `<div class="lista">
         ${linhaChave('monitor_discord', ICO.chat, (a.discord_cloud ? 'Acompanhar o Discord na nuvem' : 'Acompanhar o Discord neste PC'),
           'Escuta e responde no servidor; ao ligar aqui, desliga no outro computador', a.monitor_discord)}
         <div class="item">
           ${svg(ICO.chat, 'item-ico')}
           <div class="item-txt"><strong>Modelo das respostas no Discord</strong><small>Independente do cérebro do chat — troca sem mexer em código</small></div>
         </div>
         <button class="sel-discord-modelo" id="cfg-discord-modelo" type="button"
                 aria-haspopup="menu">
           <span class="sel-rot" id="cfg-discord-modelo-rot"></span>
           ${svg(ICO.seta, 'sel-chev')}
         </button>
         ${linhaChave('discord_seguir_call', ICO.voz, 'Entrar na call junto com você',
           'Quando você entra numa call, ela entra sozinha. Mutar ou desmutar nunca faz ela entrar',
           a.discord_seguir_call)}
       </div>`, '', '', 'discord') +
    secao('Memória',
      `<div class="mem-abas">
        <button class="mem-aba ativa" data-mem="voce" role="tab" aria-selected="true">
          ${svg(ICO.cerebro)}<span>Você</span><span class="mem-conta">${(fatos || []).length}</span>
        </button>
        <button class="mem-aba" data-mem="pessoas" role="tab" aria-selected="false">
          ${svg(ICO.pessoa)}<span>Pessoas do Discord</span><span class="mem-conta">${(pessoas || []).length}</span>
        </button>
        <button class="mem-aba" data-mem="unificada" role="tab" aria-selected="false">
          ${svg(ICO.raio)}<span>Unificada</span><span class="mem-conta" id="memu-conta">…</span>
        </button>
      </div>
      <div id="cfg-mem"></div>
      <div id="cfg-mem-pessoas" hidden></div>
      <div id="cfg-mem-unificada" hidden></div>`,
      'O que ela lembra de você e de quem fala com ela no Discord.', '', 'memoria') +
    secao('Este computador', medidores(sis || {}), '', '', 'sistema') +
    secao('TV',
      `<div id="cfg-tv"></div>
       <p class="secao-nota" id="cfg-tv-status" hidden></p>`,
      'A Emily controla Android TV pelo mesmo protocolo do celular — clique numa TV pra conectar. "Parear" é só na primeira vez: a TV mostra um código e você digita aqui.',
      `<button class="btn-linha tv-add" id="cfg-tv-add" type="button" aria-label="Adicionar TV">${svg('<path d="M12 5v14M5 12h14"/>')}<span>Adicionar</span></button>`, 'tv') +
    secao('Casa', cfgDesativada('A lâmpada e a tomada dependiam do servidor da Oracle, que saiu do ar junto com o Fedora. O código continua aqui; a página volta quando a casa tiver um caminho novo.'), '', '', 'casa') +
    secao('Conexão do celular', cfgDesativada('O gateway do Fedora e o servidor da Oracle foram desligados, então o celular não tem por onde chegar neste PC. A página volta quando houver uma ponte nova.'), '', '', 'gateway') +
    secao('Extensão do navegador', `<button class="btn-linha destaque" id="cfg-extensao-copiar" type="button">Copiar token da extensão</button>
      <p class="secao-nota" id="cfg-extensao-status" role="status"></p>`,
      'Cole o token no painel da extensão e clique em Salvar e reconectar. Ele é o mesmo a cada abertura neste PC.', '', 'extensao') +
    secao('Atualização',
      `<div id="cfg-atualizacao"><p class="secao-nota">Verificando…</p></div>`,
      'O código e os recursos da Emily são atualizados direto da pasta do projeto. Bibliotecas nativas novas ainda podem exigir recompilação.', '', 'atualizacao');

  for (const [id, visivel] of [['provedor', !!provedor?.disponivel], ['extensao', !!extensao?.ok]]) {
    const item = $(`[data-cfg-abrir="${id}"]`);
    if (item) { item.hidden = !visivel; item.dataset.oculta = visivel ? '' : '1'; }
    if (ESTADO.cfgPagina === id && !visivel) ESTADO.cfgPagina = 'geral';
  }
  ESTADO.cfgTextos = Object.fromEntries($$('.config .secao[data-cfg-secao]', corpo)
    .map(sec => [sec.dataset.cfgSecao, _normCfg(sec.textContent)]));
  selecionarConfig(ESTADO.cfgPagina, { rolar: false });
  filtrarNavegacaoConfig();
  ligarProvedorPublico(provedor || {});
  if (provedor?.disponivel) ligarPersonalizacaoPublica(provedor);
  ligarPaginasNovas();
  window.EmilyUsage?.render();
  ligarConfig();
  desenharTv(tvs || []);
  desenharVozFish();
  desenharAtualizacao();
  ESTADO.pessoas = pessoas || [];
  ESTADO.pessoaPag = 0;
  ligarMemAbas();
  desenharFatos(fatos || []);
  montarMemUnificada();
}

/* ── TV: dispositivos salvos, conectar, parear ─────────────────────
   Mesma lógica da aba TV do celular: lista com nome, IP embaixo e tipo;
   clicar conecta; tudo editável. O desfecho de conectar/parear volta por
   evento 'tv' (as chamadas passam do teto do api() de propósito). */

const _tvStatusEl = () => $('#cfg-tv-status');

function tvAvisar(texto, tipo = '') {
  const el = _tvStatusEl();
  if (!el) { toast(texto, tipo); return; }
  el.hidden = false;
  el.textContent = texto;
  el.style.color = tipo === 'erro' ? 'var(--erro)' : (tipo === 'ok' ? 'var(--ok)' : '');
}

async function redesenharTv() {
  const box = $('#cfg-tv');
  if (!box) return;
  const lista = await tenta('tv_dispositivos');
  desenharTv(lista || []);
}

function desenharTv(dispositivos) {
  const box = $('#cfg-tv');
  if (!box) return;
  if (!dispositivos.length) {
    box.innerHTML = '<p class="secao-nota">Nenhuma TV salva. Adicione o IP dela — o nome e o tipo você escolhe.</p>';
    return;
  }
  box.innerHTML = `<div class="tv-lista">${dispositivos.map(d => `
    <div class="item clicavel tv-card ${d.ativa ? 'tv-ativa' : ''}" data-tv="${esc(d.id)}">
      ${svg(ICO.monitor, 'item-ico')}
      <div class="item-txt">
        <strong>${esc(d.nome || 'TV')}</strong>
        <small>${esc(d.ip)}${d.tipo ? ` · ${esc(d.tipo)}` : ''}${d.pareada ? '' : ' · não pareada'}</small>
      </div>
      <div class="tv-acoes">
        <button class="btn-linha tv-btn" data-tv-acao="parear" data-tv="${esc(d.id)}"
                type="button" aria-label="Parear ${esc(d.nome || 'TV')}"
                title="Parear (primeira vez): a TV mostra o código">${svg(ICO.raio)}</button>
        <button class="btn-linha tv-btn" data-tv-acao="editar" data-tv="${esc(d.id)}"
                type="button" aria-label="Editar ${esc(d.nome || 'TV')}"
                title="Editar nome, IP e tipo">${svg(ICO.lapis)}</button>
        <button class="btn-linha tv-btn perigo" data-tv-acao="remover" data-tv="${esc(d.id)}"
                type="button" aria-label="Remover ${esc(d.nome || 'TV')}"
                title="Remover da lista">${svg(ICO.lixo)}</button>
      </div>
    </div>`).join('')}</div>`;

  $$('.tv-card', box).forEach(card => {
    card.onclick = e => {
      if (e.target.closest('[data-tv-acao]')) return;   // só o corpo conecta
      const id = card.dataset.tv;
      tvAvisar('Conectando…');
      tenta('tv_conectar', id);
    };
  });
  $$('[data-tv-acao]', box).forEach(b => {
    b.onclick = async e => {
      e.stopPropagation();
      const id = b.dataset.tv, acao = b.dataset.tvAcao;
      const d = dispositivos.find(x => x.id === id);
      if (acao === 'parear') {
        tvAvisar('Pedindo código à TV…');
        tenta('tv_parear', id);
      } else if (acao === 'editar') {
        const campos = await tvModalCampos(d || null);
        if (!campos) return;
        if (!campos.ip) { tvAvisar('Informe o IP da TV.', 'erro'); return; }
        const r = await tenta('tv_editar', id, campos.nome, campos.ip, campos.tipo);
        if (r && r.ok === false) { tvAvisar(r.mensagem || 'Falhou', 'erro'); return; }
        tvAvisar('TV atualizada ✓', 'ok');
        redesenharTv();
      } else if (acao === 'remover') {
        const ok = await modal({ titulo: 'Remover TV',
                                 texto: 'Tira este dispositivo da lista (o pareamento na TV continua lá, sem problema).',
                                 ok: 'Remover', perigo: true });
        if (!ok) return;
        await tenta('tv_remover', id);
        tvAvisar('TV removida da lista.', 'ok');
        redesenharTv();
      }
    };
  });
}

/* ── Voz do Fish: Emily / Voz 1 / Voz 2 ─────────────────────────────
   Três cartões de escolha única. A troca vale na próxima fala: o voz.py lê a
   preferência a cada síntese, sem reiniciar. O catálogo vem do Python
   (vozes_fish.py), então a tela nunca mostra uma voz que o PC não conhece. */

async function desenharVozFish() {
  const box = $('#cfg-voz-fish');
  if (!box) return;
  const dados = await tenta('voz_fish_estado') || {};
  if (!box.isConnected) return;
  const vozes = dados.vozes || [];
  if (!vozes.length) {
    box.innerHTML = `<p class="secao-nota">${esc(dados.mensagem || 'Não consegui ler as vozes agora.')}</p>`;
    return;
  }
  box.innerHTML = `<div class="voz-fish-cab"><strong>Voz da Emily</strong>
      <small>Vale na próxima fala, sem reiniciar.</small></div>
    <div class="voz-fish-opcoes" role="radiogroup" aria-label="Voz da Emily">
      ${vozes.map(v => `<button class="voz-fish-op${v.chave === dados.atual ? ' ativa' : ''}" type="button"
        role="radio" aria-checked="${v.chave === dados.atual}" data-voz="${esc(v.chave)}">
        <span class="voz-fish-ico" aria-hidden="true">${svg(ICO.voz)}</span>
        <span class="voz-fish-txt"><strong>${esc(v.nome)}</strong><small>${esc(v.detalhe)}</small></span>
        <span class="voz-fish-marca" aria-hidden="true">${svg(ICO.check)}</span>
      </button>`).join('')}
    </div>
    <p class="secao-nota voz-fish-aviso" id="cfg-voz-fish-aviso" role="status" hidden></p>`;
  const opcoes = $$('.voz-fish-op', box);
  opcoes.forEach(b => b.onclick = async () => {
    if (b.classList.contains('ativa') || box.classList.contains('salvando')) return;
    const anterior = opcoes.find(x => x.classList.contains('ativa'));
    const marcar = alvo => opcoes.forEach(x => {
      x.classList.toggle('ativa', x === alvo);
      x.setAttribute('aria-checked', String(x === alvo));
    });
    marcar(b);                       // otimista: responde na hora
    box.classList.add('salvando');
    const r = await tenta('voz_fish_definir', b.dataset.voz);
    box.classList.remove('salvando');
    const aviso = $('#cfg-voz-fish-aviso', box);
    if (!r?.ok) {
      marcar(anterior);
      if (aviso) { aviso.hidden = false; aviso.textContent = r?.mensagem || 'Não consegui trocar a voz.'; }
      toast('Não consegui trocar a voz', 'erro');
      return;
    }
    if (aviso) aviso.hidden = true;
    toast(`Voz: ${b.querySelector('strong').textContent}`);
  });
}

/* ── Casa: lâmpada e tomada Tuya ───────────────────────────────────
   A lâmpada tem controle completo aqui. A tomada só mostra o estado:
   ela alimenta este PC, e cortar a energia daqui seria cortar a própria
   Emily — esse controle mora no celular. */

const CASA_CORES = [
  ['vermelho', '#ff2a1a'], ['laranja', '#ff7a1a'], ['amarelo', '#ffc21a'],
  ['verde', '#2fd26a'], ['ciano', '#1ad6e0'], ['azul', '#2f6bff'],
  ['roxo', '#8a3dff'], ['rosa', '#ff4f9a'],
];

async function desenharCasa() {
  const box = $('#cfg-casa');
  if (!box) return;
  const atualizar = $('#cfg-casa-atualizar');
  if (atualizar) atualizar.onclick = () => { box.innerHTML = '<p class="secao-nota">Lendo a casa…</p>'; desenharCasa(); };
  const dados = await tenta('casa_estado', { __teto: 15000 }) || {};
  if (!box.isConnected) return;
  if (dados.configurada === false) {
    box.innerHTML = '<p class="secao-nota">Nenhum aparelho configurado neste PC. Os aparelhos ficam em ~/.config/emily-casa.</p>';
    return;
  }
  const lista = dados.dispositivos || [];
  if (!lista.length) {
    box.innerHTML = `<p class="secao-nota">${esc(dados.mensagem || 'Não consegui ler a casa agora.')}</p>`;
    return;
  }
  box.innerHTML = lista.map(d => d.tipo === 'luz' ? cartaoLuz(d) : cartaoTomada(d)).join('')
    + '<p class="secao-nota" id="cfg-casa-aviso" role="status" aria-live="polite" hidden></p>';
  ligarCasa(lista);
}

function cartaoLuz(d) {
  if (d.erro) return `<div class="lista casa-cartao"><div class="item">${svg(ICO.lampada, 'item-ico')}
    <div class="item-txt"><strong>${esc(d.nome)}</strong><small>${esc(d.erro)}</small></div></div></div>`;
  const estado = !d.ligada ? 'Desligada' : d.modo === 'cor'
    ? `Cor ${esc(d.cor)} · brilho ${d.brilho}%` : `Luz branca · brilho ${d.brilho}%`;
  return `<div class="lista casa-cartao" data-casa="${esc(d.id)}" data-ligada="${d.ligada}">
    <div class="item">
      ${svg(ICO.lampada, 'item-ico')}
      <div class="item-txt"><strong>${esc(d.nome)}</strong><small class="casa-estado-txt">${estado}</small></div>
      <button class="chave casa-chave" role="switch" aria-label="Ligar ${esc(d.nome)}" aria-checked="${!!d.ligada}"></button>
    </div>
    <div class="item casa-controles">
      <div class="casa-cores" role="group" aria-label="Cores">
        ${CASA_CORES.map(([nome, hex]) => `<button class="casa-cor${d.ligada && d.modo === 'cor' && d.cor === nome ? ' ativa' : ''}"
          type="button" data-cor="${nome}" style="--cor:${hex}" aria-label="${nome}" title="${nome}"></button>`).join('')}
        <button class="casa-cor branca${d.ligada && d.modo !== 'cor' ? ' ativa' : ''}" type="button" data-cor="branca"
          aria-label="Luz branca" title="Luz branca"></button>
      </div>
      <label class="casa-faixa"><span>Brilho</span>
        <input type="range" class="vol-slider" data-casa-brilho min="1" max="100" step="1" value="${d.brilho || 100}" aria-label="Brilho">
        <span class="vol-valor">${d.brilho || 100}%</span></label>
      <label class="casa-faixa"><span>Quente · fria</span>
        <input type="range" class="vol-slider casa-temp" data-casa-temp min="0" max="100" step="1" value="${d.temperatura ?? 50}" aria-label="Temperatura da luz branca">
        <span class="vol-valor">${d.temperatura ?? 50}%</span></label>
    </div>
  </div>`;
}

function cartaoTomada(d) {
  const sub = d.erro ? esc(d.erro) : [
    d.ligada ? 'Ligada' : 'Desligada',
    d.potencia_w != null ? `${Math.round(d.potencia_w)} W agora` : '',
    d.tensao_v != null ? `${Math.round(d.tensao_v)} V` : '',
    d.palpite ? `pelo consumo parece ser ${esc(d.palpite)}` : '',
    d.ao_voltar_energia ? `após queda de luz ${esc(d.ao_voltar_energia)}` : '',
  ].filter(Boolean).join(' · ');
  return `<div class="lista casa-cartao"><div class="item">
    ${svg(ICO.tomada, 'item-ico')}
    <div class="item-txt"><strong>${esc(d.nome)}${d.aparelho ? ' · ' + esc(d.aparelho) : ''}</strong><small>${sub}</small></div>
    ${d.erro ? '' : `<span class="casa-selo${d.ligada ? ' ligada' : ''}">${d.ligada ? 'Ligada' : 'Desligada'}</span>`}
  </div></div>`;
}

function ligarCasa(lista) {
  const aviso = texto => {
    const el = $('#cfg-casa-aviso');
    if (!el) return;
    el.hidden = !texto; el.textContent = texto || '';
  };
  const mandar = async (cartao, acao, valores = {}) => {
    const alvo = lista.find(d => d.id === cartao.dataset.casa)?.nome || '';
    cartao.classList.add('enviando');
    const r = await tenta('casa_luz', acao, { ...valores, alvo }, { __teto: 15000 });
    cartao.classList.remove('enviando');
    if (!r?.ok) { aviso(r?.mensagem || 'A lâmpada não respondeu.'); return false; }
    aviso('');
    // "Lâmpada ligada em azul, brilho 80%." vira "Ligada em azul, brilho 80%".
    const sub = $('.casa-estado-txt', cartao);
    const texto = String(r.mensagem || '').replace(alvo, '').trim().replace(/\.$/, '');
    if (sub && texto) sub.textContent = texto[0].toUpperCase() + texto.slice(1);
    return true;
  };
  $$('.casa-cartao[data-casa]').forEach(cartao => {
    const chave = $('.casa-chave', cartao);
    chave.onclick = async () => {
      const ligar = chave.getAttribute('aria-checked') !== 'true';
      chave.setAttribute('aria-checked', String(ligar));
      if (!await mandar(cartao, ligar ? 'ligar' : 'desligar')) chave.setAttribute('aria-checked', String(!ligar));
    };
    $$('.casa-cor', cartao).forEach(b => b.onclick = async () => {
      const cor = b.dataset.cor;
      if (await mandar(cartao, cor === 'branca' ? 'branco' : 'cor', cor === 'branca' ? {} : { cor })) {
        $$('.casa-cor', cartao).forEach(x => x.classList.toggle('ativa', x === b));
        chave.setAttribute('aria-checked', 'true');
      }
    });
    const faixa = (input, acao, chaveValor) => {
      const valor = input.nextElementSibling;
      const pintar = () => {
        input.style.setProperty('--pct', `${input.value}%`);
        if (valor) valor.textContent = `${input.value}%`;
      };
      pintar();
      input.oninput = pintar;
      input.onchange = async () => {
        if (await mandar(cartao, acao, { [chaveValor]: Number(input.value) })) chave.setAttribute('aria-checked', 'true');
      };
    };
    faixa($('[data-casa-brilho]', cartao), 'brilho', 'brilho');
    faixa($('[data-casa-temp]', cartao), 'temperatura', 'temperatura');
  });
}

/* Diálogo de 3 campos (nome / IP / tipo) — o modal() padrão aceita um campo
   só, e aqui os três são editáveis de propósito (a detecção nem sempre acerta). */
function tvModalCampos(d = null) {
  return new Promise(resolve => {
    const fundo = $('#modal-fundo');
    fundo.innerHTML = `
      <div class="modal" role="dialog" aria-modal="true">
        <h3>${d ? 'Editar TV' : 'Adicionar TV'}</h3>
        <label class="campo"><span>Nome</span>
          <input id="tv-nome" value="${esc(d?.nome || '')}" placeholder="ex: TV da Sala" spellcheck="false">
        </label>
        <label class="campo"><span>IP</span>
          <input id="tv-ip" value="${esc(d?.ip || '')}" placeholder="ex: 192.168.0.15" spellcheck="false">
        </label>
        <label class="campo"><span>Tipo <small>(opcional — você sabe melhor)</small></span>
          <input id="tv-tipo" value="${esc(d?.tipo || '')}" placeholder="ex: TCL Android TV" spellcheck="false">
        </label>
        <div class="modal-acoes">
          <button class="btn-linha" id="tv-cancel">Cancelar</button>
          <button class="btn-linha primario" id="tv-ok">Salvar</button>
        </div>
      </div>`;
    fundo.hidden = false;
    $('#tv-nome').focus();
    const fecha = val => {
      resolve(val);
      fundo.classList.add('saindo');
      let limpou = false;
      const limpar = () => {
        if (limpou) return;
        limpou = true;
        fundo.classList.remove('saindo');
        fundo.hidden = true;
        fundo.innerHTML = '';
      };
      fundo.addEventListener('animationend', limpar, { once: true });
      setTimeout(limpar, 220);
    };
    $('#tv-ok').onclick = () => fecha({
      nome: $('#tv-nome').value.trim(), ip: $('#tv-ip').value.trim(),
      tipo: $('#tv-tipo').value.trim(),
    });
    $('#tv-cancel').onclick = () => fecha(null);
    fundo.onclick = e => { if (e.target === fundo) fecha(null); };
  });
}

async function tvEvento(d) {
  switch (d.tipo) {
    case 'conectado':
      tvAvisar(d.mensagem || 'Conectada ✓', 'ok');
      toast(d.mensagem || 'TV conectada');
      redesenharTv();
      break;
    case 'precisa_parear':
      tvAvisar('Esta TV não pareou com a Emily do PC ainda. Toque no raio ⚡ pra parear.');
      break;
    case 'codigo_pedindo': {
      const codigo = await modal({
        titulo: 'Código da TV',
        texto: 'Digite o código que aparece na tela da TV:',
        campo: '', ok: 'Confirmar',
      });
      if (codigo === null || codigo === '') { tvAvisar('Pareamento cancelado'); break; }
      tvAvisar('Concluindo pareamento…');
      tenta('tv_codigo', codigo);
      break;
    }
    case 'pareado':
      tvAvisar(d.mensagem || 'Pareada ✓ — conectando…', 'ok');
      toast(d.mensagem || 'TV pareada!');
      setTimeout(redesenharTv, 800);
      break;
    case 'erro':
      tvAvisar(d.mensagem || 'Algo falhou com a TV.', 'erro');
      break;
    default:
      console.warn('[emily] tv: evento desconhecido', d);
  }
}

/* ── Atualização: estado + aplicar/desfazer ─────────────────────────
   O exe tem o motor embutido (bibliotecas) e o código por cima (que é
   atualizável, inclusive main.py nos builds com bootstrap). O botão sincroniza
   com a pasta do projeto, ensaia tudo
   num preflight e só então aplica e reinicia. No modo fonte, a seção
   mostra que as mudanças já valem ao reiniciar. */

let versaoWindowsAvisada = '';

function pintarProgressoAtualizacao(estado) {
  const barra = $('#atualizacao-barra');
  if (!barra || $('#atualizacao-fundo').hidden) return;
  const texto = $('#atualizacao-texto');
  const total = Number(estado.total || 0);
  if (estado.etapa === 'baixando' && total > 0) {
    const pct = Math.max(0, Math.min(100, Math.floor(estado.baixado * 100 / total)));
    barra.classList.add('conhecido');
    barra.style.setProperty('--percentual', `${pct}%`);
    barra.setAttribute('aria-valuenow', pct);
    const mib = n => (n / 1048576).toFixed(1).replace('.', ',');
    texto.textContent = `Baixando • ${pct}% · ${mib(estado.baixado)} de ${mib(total)} MiB`;
    return;
  }
  barra.classList.remove('conhecido');
  barra.removeAttribute('aria-valuenow');
  const rotulos = {
    verificando_cache: 'Conferindo o instalador já baixado…',
    verificando: 'Verificando o tamanho e a integridade do download…',
    comparando: 'Conferindo quais arquivos precisam ser atualizados…',
    fechando: 'Arquivos verificados. A Emily vai fechar para atualizar e reabrir em seguida…',
  };
  if (rotulos[estado.etapa]) texto.textContent = rotulos[estado.etapa];
}

function mostrarAtualizacaoWindows(estado) {
  const fundo = $('#atualizacao-fundo');
  if (!fundo || !fundo.hidden) return;
  versaoWindowsAvisada = estado.versao_publicada;
  const titulo = $('#atualizacao-titulo');
  const texto = $('#atualizacao-texto');
  const aplicar = $('#atualizacao-aplicar');
  const fechar = $('#atualizacao-fechar');
  fundo.classList.remove('falha');
  fundo.classList.add('aguardando');
  titulo.textContent = `Emily ${estado.versao_publicada} disponível`;
  texto.textContent = 'Atualize agora ou volte depois em Configurações → Atualização.';
  aplicar.hidden = false;
  fechar.hidden = false;
  fechar.textContent = 'Mais tarde';
  fechar.onclick = () => {
    fundo.hidden = true;
    aplicar.hidden = true;
  };
  aplicar.onclick = async () => {
    aplicar.hidden = true;
    fechar.hidden = true;
    fundo.classList.remove('aguardando');
    titulo.textContent = 'Atualizando a Emily';
    pintarProgressoAtualizacao({ etapa: 'preparando' });
    texto.textContent = 'Baixando e verificando o instalador. Depois, a Emily vai fechar e reabrir.';
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const resposta = await api('emily_atualizar_aplicar', { teto: 1800000 })
      .catch(e => `Falha ao atualizar: ${e.message || e}`);
    if (String(resposta || '').startsWith('OK')) {
      titulo.textContent = 'Instalador verificado';
      texto.textContent = 'Fechando a Emily para instalar a atualização…';
      return;
    }
    fundo.classList.add('falha');
    titulo.textContent = 'Atualização adiada';
    texto.textContent = String(resposta || 'Não consegui atualizar.').slice(0, 400);
    fechar.textContent = 'Continuar usando a Emily';
    fechar.hidden = false;
  };
  fundo.hidden = false;
  aplicar.focus();
}

async function checarAtualizacaoAoAbrir() {
  // A API reserva esta checagem ao primeiro carregamento completo do processo.
  // Reabrir pela bandeja ou recarregar a WebView não deve repetir o ensaio.
  let estado;
  try {
    estado = await api('emily_atualizacao_inicio', { teto: 30000 });
  } catch (e) {
    console.warn('[emily] checagem de atualização indisponível:', e);
    return;
  }
  if (estado?.modo_windows) {
    if (estado.atualizacao_concluida) toast(`Emily ${estado.versao} atualizada.`, 'ok');
    if (estado.verificar) mostrarAtualizacaoWindows(estado);
    // Cada instalação consulta o mesmo feed também enquanto fica na bandeja.
    setInterval(async () => {
      const atual = await tenta('emily_atualizacao_aviso_windows');
      if (atual?.quantos && atual.versao_publicada !== versaoWindowsAvisada) {
        mostrarAtualizacaoWindows(atual);
      }
    }, 30 * 60 * 1000);
    return;
  }
  if (!estado?.verificar) return;

  const fundo = $('#atualizacao-fundo');
  if (!fundo) return;
  const titulo = $('#atualizacao-titulo');
  const texto = $('#atualizacao-texto');
  const fechar = $('#atualizacao-fechar');
  fundo.classList.remove('falha');
  titulo.textContent = 'Atualizando a Emily';
  texto.textContent = `${estado.quantos} mudança(s) encontrada(s). Validando antes de reiniciar…`;
  fechar.hidden = true;
  fundo.hidden = false;
  // A WebView precisa pintar o primeiro frame antes do preflight pesado começar.
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  let resultado;
  try {
    resultado = await api('emily_atualizar_aplicar', { teto: 240000 });
  } catch (e) {
    resultado = `Falha ao atualizar: ${e.message || e}`;
  }
  if (String(resultado || '').startsWith('OK Atualização aplicada:')) {
    titulo.textContent = 'Tudo pronto';
    texto.textContent = 'Reiniciando a Emily…';
    // O backend já agenda o reinício; não reiniciar/recarregar aqui.
    return;
  }
  fundo.classList.add('falha');
  titulo.textContent = 'Não consegui atualizar';
  texto.textContent = String(resultado || 'Falha desconhecida.').slice(0, 400);
  fechar.hidden = false;
  fechar.onclick = () => { fundo.hidden = true; };
  // Sem reinício em caso de erro: a versão anterior segue disponível.
}

async function desenharAtualizacao() {
  const box = $('#cfg-atualizacao');
  if (!box) return;
  const st = await tenta('emily_atualizacao_estado') || {};

  if (st.modo_windows) {
    const publicada = st.versao_publicada ? ` · publicada: ${esc(st.versao_publicada)}` : '';
    box.innerHTML = `<p class="secao-nota">Versão instalada: ${esc(st.versao || 'desconhecida')}${publicada}. A Emily verifica novas versões ao abrir.</p>` +
      (st.erro ? `<p class="secao-nota">${esc(st.erro)}</p>` : '') +
      (st.quantos ? '<button class="btn-linha destaque" id="att-windows">Ver atualização</button>' : '');
    const instalar = $('#att-windows');
    if (instalar) instalar.onclick = () => mostrarAtualizacaoWindows(st);
    return;
  }

  if (!st.em_pacote) {
    box.innerHTML = `<p class="secao-nota">Rodando do código-fonte: as mudanças que você fizer valem ao reiniciar a Emily.</p>`;
    return;
  }
  if (!st.origem_ok) {
    box.innerHTML = `<p class="secao-nota">Não achei a pasta do projeto (${esc(st.origem || 'origem não registrada')}). Se ela foi movida, selecione a pasta que contém main.py.</p>` +
      `<button class="btn-linha destaque" id="att-origem">Escolher pasta do projeto</button>` +
      (st.pode_desfazer ? `<button class="btn-linha" id="att-desfazer">Desfazer última atualização</button>` : '');
  } else if (!st.quantos) {
    box.innerHTML = `<p class="secao-nota">Tudo em dia — o pacote está igual ao código do projeto.${st.ultima ? ` Última atualização: ${esc(st.ultima)}.` : ''}</p>` +
      (st.pode_desfazer ? `<button class="btn-linha" id="att-desfazer">Desfazer última atualização</button>` : '');
  } else {
    box.innerHTML = `
      <p class="secao-nota"><strong>${st.quantos} mudança(s)</strong> esperando: ${esc(st.resumo || '')}</p>
      ${st.main_mudou ? `<p class="secao-nota" style="color:var(--txt-2)">⚠ Este executável é de antes do bootstrap: faça uma última recompilação para liberar atualizações futuras do main.py. O resto atualiza normal.</p>` : ''}
      <button class="btn-linha destaque" id="att-aplicar">Atualizar agora e reiniciar</button>
      ${st.pode_desfazer ? `<button class="btn-linha" id="att-desfazer">Desfazer última atualização</button>` : ''}`;
  }

  const ap = $('#att-aplicar');
  if (ap) ap.onclick = async () => {
    if (ap.dataset.rodando === '1') return;   // 2º clique: já está rodando
    ap.dataset.rodando = '1';
    ap.disabled = true;
    ap.textContent = 'Validando e aplicando…';
    // O ensaio importa o pacote inteiro e leva MINUTOS: a espera aqui é
    // longa DE PROPÓSITO e independe do teto padrão de chamada.
    const r = await api('emily_atualizar_aplicar', { teto: 240000 })
      .catch(e => `Falhou: ${e.message || e}`);
    if (r && String(r).startsWith('OK')) {
      toast('Atualizado! Reiniciando a Emily…');
      setTimeout(() => location.reload(), 3500);
    } else {
      toast(String(r || 'Falhou').slice(0, 120), 'erro');
      ap.disabled = false;
      delete ap.dataset.rodando;
      ap.textContent = 'Atualizar agora e reiniciar';
      desenharAtualizacao();   // re-render: pendências mudaram (ensaio/erro)
    }
  };
  const origem = $('#att-origem');
  if (origem) origem.onclick = async () => {
    origem.disabled = true;
    origem.textContent = 'Escolhendo…';
    const r = await api('emily_atualizacao_escolher_origem', { teto: 120000 })
      .catch(e => `Falhou: ${e.message || e}`);
    if (r && String(r).startsWith('OK')) {
      toast('Pasta do projeto registrada.');
    } else if (r !== 'Cancelado.') {
      toast(String(r || 'Falhou').slice(0, 160), 'erro');
    }
    desenharAtualizacao();
  };
  const df = $('#att-desfazer');
  if (df) df.onclick = async () => {
    df.disabled = true;
    const r = await tenta('emily_atualizar_desfazer');
    if (r && String(r).startsWith('OK')) {
      toast('Revertido! Reiniciando a Emily…');
      setTimeout(() => location.reload(), 3500);
    } else {
      toast(String(r || 'Falhou').slice(0, 120), 'erro');
      df.disabled = false;
    }
  };
}

/* ── Memória: abas "Você" / "Pessoas do Discord" ───────────────────
   A memória da Emily não é só sobre o Vitor: no Discord ela guarda fatos
   por pessoa (perfil_discord → memoria_discord.json). As abas separam os
   dois mundos sem virar duas telas. */

function ligarMemAbas() {
  $$('.mem-aba').forEach(aba => aba.onclick = () => {
    $$('.mem-aba').forEach(a => {
      a.classList.toggle('ativa', a === aba);
      a.setAttribute('aria-selected', String(a === aba));
    });
    const alvo = aba.dataset.mem;
    const vo = $('#cfg-mem'), px = $('#cfg-mem-pessoas'), uf = $('#cfg-mem-unificada');
    if (vo) vo.hidden = alvo !== 'voce';
    if (px) px.hidden = alvo !== 'pessoas';
    if (uf) uf.hidden = alvo !== 'unificada';
    if (alvo === 'pessoas') desenharPessoas();
    if (alvo === 'unificada') desenharMemUnificada();
  });
}

/* ── Memória, paginada ─────────────────────────────────────────────
   Eram 140 fatos numa lista só — um scroll interminável. Agora vão de
   POR_PAGINA em POR_PAGINA, cada um compacto (duas linhas, expande no
   clique), com um contador e setas. */

const FATOS_POR_PAGINA = 8;

function desenharFatos(lista) {
  if (lista !== undefined) { ESTADO.fatos = lista; ESTADO.fatoPag = 0; }
  const box = $('#cfg-mem');
  if (!box) return;

  const fatos = ESTADO.fatos || [];
  const paginas = Math.max(1, Math.ceil(fatos.length / FATOS_POR_PAGINA));
  ESTADO.fatoPag = Math.min(Math.max(0, ESTADO.fatoPag || 0), paginas - 1);
  const ini = ESTADO.fatoPag * FATOS_POR_PAGINA;
  const pagina = fatos.slice(ini, ini + FATOS_POR_PAGINA);

  const linhas = pagina.map(f => `
    <div class="fato">
      ${svg(ICO.cerebro, 'item-ico')}
      <span class="fato-txt" title="clique pra ler inteiro">${esc(f)}</span>
      <button class="icone-btn mini fato-x" data-fato="${encodeURIComponent(f)}" aria-label="Esquecer este fato" title="Esquecer">${svg(ICO.x)}</button>
    </div>`).join('') ||
    `<div class="fato"><span class="fato-txt" style="color:var(--txt-3)">Nada guardado ainda.</span></div>`;

  const controles = paginas > 1 ? `
    <div class="paginacao">
      <button class="pg-btn" id="pg-ant" ${ESTADO.fatoPag === 0 ? 'disabled' : ''}>${svg(ICO.volta)}</button>
      <span class="pg-cont">${ESTADO.fatoPag + 1} / ${paginas} · ${fatos.length} fatos</span>
      <button class="pg-btn" id="pg-prox" ${ESTADO.fatoPag >= paginas - 1 ? 'disabled' : ''}>${svg(ICO.seta)}</button>
    </div>` : (fatos.length
      ? `<p class="secao-nota" style="text-align:center;margin-top:var(--r2)">${fatos.length} fato${fatos.length > 1 ? 's' : ''}</p>`
      : '');

  box.innerHTML = `
    <div class="lista fatos">${linhas}
      <div class="add-fato">
        ${svg(ICO.raio, 'item-ico')}
        <input id="cfg-novo-fato" placeholder="Ensinar um fato novo sobre você" spellcheck="false">
        <button class="btn-linha" id="cfg-add-fato">Guardar</button>
      </div>
    </div>${controles}`;

  ligarFatos();
}

function ligarFatos() {
  const box = $('#cfg-mem');
  if (!box) return;

  // Clicar no texto expande/recolhe o fato longo.
  $$('.fato-txt', box).forEach(t => t.onclick = () => t.classList.toggle('aberto'));

  $$('[data-fato]', box).forEach(b => b.onclick = async () => {
    const fato = decodeURIComponent(b.dataset.fato);
    const linha = b.closest('.fato');
    linha.classList.add('saindo');
    await tenta('del_fato', fato);
    ESTADO.fatos = (ESTADO.fatos || []).filter(f => f !== fato);
    setTimeout(() => desenharFatos(), 200);   // sem argumento = mantém a página
  });

  const addFato = async () => {
    const inp = $('#cfg-novo-fato', box);
    const txt = inp.value.trim();
    if (!txt) return;
    await tenta('add_fato', txt);
    ESTADO.fatos = [txt, ...(ESTADO.fatos || [])];
    ESTADO.fatoPag = 0;
    toast('Guardado na memória');
    desenharFatos();
  };
  const addBtn = $('#cfg-add-fato', box);
  const addInp = $('#cfg-novo-fato', box);
  if (addBtn) addBtn.onclick = addFato;
  if (addInp) addInp.onkeydown = e => { if (e.key === 'Enter') addFato(); };

  const ant = $('#pg-ant', box), prox = $('#pg-prox', box);
  if (ant) ant.onclick = () => { ESTADO.fatoPag--; desenharFatos(); };
  if (prox) prox.onclick = () => { ESTADO.fatoPag++; desenharFatos(); };
}

/* ── Memória unificada (sistema novo) ─────────────────────────────
   Terceira aba da seção Memória. Mostra o estado do sistema (flag,
   circuit breaker, contadores), busca com filtros e cards por fato com
   origem/importância/tópico e ações esquecer/reativar. Desabilitada com
   uma explicação honesta quando a flag está desligada. */

const MEMU_POR_PAGINA = 8;

async function montarMemUnificada() {
  const estado = await tenta('memoria_unificada_estado') || {};
  ESTADO.memu = { estado, fatos: [], pag: 0, busca: '', status: 'active', pool: 'todos' };
  const conta = $('#memu-conta');
  if (conta) conta.textContent = estado.ativa ? '…' : 'off';
  desenharMemUnificada();
  if (estado.ativa) await recarregarMemUnificada();
}

function _memuData(bruto) {
  const d = new Date((bruto || 0) * 1000);
  if (isNaN(d.getTime())) return '—';
  const p = n => String(n).padStart(2, '0');
  return `${p(d.getDate())}/${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function _memuEtiqueta(fato) {
  const mapa = {
    biography: 'biografia', strong_preference: 'preferência',
    assistant_preference: 'como ela deve agir', health: 'saúde',
    project_context: 'projeto', decision: 'decisão',
    commitment: 'compromisso', relationship: 'relação',
    architecture_decision: 'decisão técnica', bug_resolution: 'bug resolvido',
    technical_preference: 'preferência técnica', migration: 'migração',
    completed_work: 'trabalho concluído',
  };
  return mapa[fato.topico] || (fato.topico || 'fato');
}

function desenharMemUnificada() {
  const box = $('#cfg-mem-unificada');
  if (!box) return;
  const { estado, busca, status, pool } = ESTADO.memu;

  if (!estado.ativa) {
    const motivo = estado.desativada_por_erro
      ? `pausada após erros — nova tentativa automática em ${esc(estado.reativar_em_segundos ?? 0)}s`
      : estado.flag === false
        ? 'desligada no .env (defina EMILY_MEMORIA_UNIFICADA=1)'
        : 'indisponível porque a configuração não pôde ser carregada';
    box.innerHTML = `
      <div class="lista fatos">
        <div class="fato">
          ${svg(ICO.cerebro, 'item-ico')}
          <span class="fato-txt" style="color:var(--txt-3)">
            Memória unificada ${esc(motivo)}.
            A memória antiga da aba "Você" continua valendo normalmente.
          </span>
        </div>
      </div>
      ${estado.erro ? `<p class="secao-nota" style="margin-top:var(--r2);color:var(--erro)">Detalhe: ${esc(estado.erro)}</p>` : ''}
      ${estado.pasta_dados ? `<p class="secao-nota" style="margin-top:var(--r2)">Pasta de dados: <code>${esc(estado.pasta_dados)}</code></p>` : ''}`;
    return;
  }

  const sel = (valor, atual, rotulo) =>
    `<option value="${esc(valor)}" ${valor === atual ? 'selected' : ''}>${esc(rotulo)}</option>`;

  box.innerHTML = `
    <div class="memu-status ${estado.modo_degradado ? 'parcial' : ''}">
      <span class="memu-ponto"></span>
      <strong>${estado.modo_degradado ? 'Modo parcial' : 'Ativa'}</strong>
      <small>${esc(estado.eventos_total ?? 0)} eventos · embeddings: ${esc(estado.provedor_embeddings || '?')}/${esc(estado.modelo_embeddings || '?')}</small>
      ${estado.modo_degradado ? `<small class="memu-aviso">journal e contexto recente ativos · ${esc(estado.lotes_pendentes ?? 0)} lote(s) aguardando</small>` : ''}
    </div>
    ${estado.modo_degradado && estado.erro ? `<p class="secao-nota memu-aviso">Camada de longo prazo indisponível: ${esc(estado.erro)}</p>` : ''}
    <div class="memu-filtros">
      <input id="memu-busca" placeholder="Buscar na memória" value="${esc(busca)}" spellcheck="false">
      <select id="memu-status" aria-label="Estado">
        ${sel('active', status, 'Ativos')}${sel('superseded', status, 'Desatualizados')}${sel('forgotten', status, 'Esquecidos')}${sel('todos', status, 'Todos')}
      </select>
      <select id="memu-pool" aria-label="Pool">
        ${sel('todos', pool, 'Tudo')}${sel('general', pool, 'Geral')}${sel('code', pool, 'Code')}
      </select>
    </div>
    <div class="lista fatos" id="memu-lista"></div>
    <div id="memu-controles"></div>`;

  $('#memu-busca').onkeydown = e => {
    if (e.key === 'Enter') {
      ESTADO.memu.busca = e.target.value.trim();
      ESTADO.memu.pag = 0;
      recarregarMemUnificada();
    }
  };
  $('#memu-status').onchange = e => {
    ESTADO.memu.status = e.target.value; ESTADO.memu.pag = 0; recarregarMemUnificada();
  };
  $('#memu-pool').onchange = e => {
    ESTADO.memu.pool = e.target.value; ESTADO.memu.pag = 0; recarregarMemUnificada();
  };

  desenharMemUnificadaLista();
}

function desenharMemUnificadaLista() {
  const lista = $('#memu-lista'), controles = $('#memu-controles');
  if (!lista) return;
  const fatos = ESTADO.memu.fatos || [];
  const paginas = Math.max(1, Math.ceil(fatos.length / MEMU_POR_PAGINA));
  ESTADO.memu.pag = Math.min(Math.max(0, ESTADO.memu.pag || 0), paginas - 1);
  const ini = ESTADO.memu.pag * MEMU_POR_PAGINA;
  const pagina = fatos.slice(ini, ini + MEMU_POR_PAGINA);
  const conta = $('#memu-conta');
  if (conta) conta.textContent = String(fatos.length);

  const barra = n => `<span class="memu-imp" title="importância ${n}/10">${'●'.repeat(n)}${'○'.repeat(10 - n)}</span>`;

  const linhas = pagina.map(f => `
    <div class="fato memu-fato ${f.status !== 'active' ? 'memu-inativo' : ''}">
      ${svg(ICO.cerebro, 'item-ico')}
      <div class="memu-corpo">
        <span class="fato-txt" title="clique pra ler inteiro">${esc(f.texto)}</span>
        <small class="memu-meta">
          ${esc(_memuEtiqueta(f))} · ${esc(f.canal || '?')} · ${barra(Math.max(1, Math.min(10, f.importancia || 1)))} · ${_memuData(f.atualizado_em)}${f.status !== 'active' ? ` · ${f.status === 'superseded' ? 'desatualizado' : 'esquecido'}` : ''}
        </small>
      </div>
      ${f.status === 'active'
        ? `<button class="icone-btn mini fato-x" data-memu-esquecer="${esc(f.id)}" aria-label="Esquecer" title="Esquecer">${svg(ICO.x)}</button>`
        : `<button class="icone-btn mini" data-memu-reativar="${esc(f.id)}" aria-label="Reativar" title="Reativar">${svg(ICO.volta)}</button>`}
    </div>`).join('') ||
    `<div class="fato"><span class="fato-txt" style="color:var(--txt-3)">Nada aqui${ESTADO.memu.busca ? ' pra essa busca' : ''}.</span></div>`;

  lista.innerHTML = linhas;

  controles.innerHTML = paginas > 1 ? `
    <div class="paginacao">
      <button class="pg-btn" id="memu-ant" ${ESTADO.memu.pag === 0 ? 'disabled' : ''}>${svg(ICO.volta)}</button>
      <span class="pg-cont">${ESTADO.memu.pag + 1} / ${paginas} · ${fatos.length} memórias</span>
      <button class="pg-btn" id="memu-prox" ${ESTADO.memu.pag >= paginas - 1 ? 'disabled' : ''}>${svg(ICO.seta)}</button>
    </div>` : '';

  $$('.fato-txt', lista).forEach(t => t.onclick = () => t.classList.toggle('aberto'));
  $$('[data-memu-esquecer]', lista).forEach(b => b.onclick = async () => {
    b.disabled = true;
    if (await tenta('memoria_unificada_esquecer', b.dataset.memuEsquecer)) {
      toast('Esquecido (pode ser reativado)');
      await recarregarMemUnificada('forgotten');
    } else toast('Não consegui esquecer', 'erro');
  });
  $$('[data-memu-reativar]', lista).forEach(b => b.onclick = async () => {
    b.disabled = true;
    if (await tenta('memoria_unificada_reativar', b.dataset.memuReativar)) {
      toast('Reativado');
      await recarregarMemUnificada('active');
    } else toast('Não consegui reativar', 'erro');
  });
  const ant = $('#memu-ant', controles), prox = $('#memu-prox', controles);
  if (ant) ant.onclick = () => { ESTADO.memu.pag--; desenharMemUnificadaLista(); };
  if (prox) prox.onclick = () => { ESTADO.memu.pag++; desenharMemUnificadaLista(); };
}

async function recarregarMemUnificada(statusOpcional) {
  if (statusOpcional) ESTADO.memu.status = statusOpcional;
  const fatos = await tenta(
    'memoria_unificada_listar', ESTADO.memu.busca,
    ESTADO.memu.status, ESTADO.memu.pool) || [];
  ESTADO.memu.fatos = fatos;
  ESTADO.memu.pag = 0;
  desenharMemUnificadaLista();
}

/* ── Memória das pessoas do Discord, paginada igual aos fatos ──────
   Cartão por pessoa: cabeçalho com avatar, contadores, e o corpo que abre
   no clique com os fatos (add/remove) e campo pra ensinar fato novo. */

const PESSOAS_POR_PAGINA = 6;

function desenharPessoas(lista) {
  if (lista !== undefined) { ESTADO.pessoas = lista; ESTADO.pessoaPag = 0; }
  const box = $('#cfg-mem-pessoas');
  if (!box) return;

  const pessoas = ESTADO.pessoas || [];
  const paginas = Math.max(1, Math.ceil(pessoas.length / PESSOAS_POR_PAGINA));
  ESTADO.pessoaPag = Math.min(Math.max(0, ESTADO.pessoaPag || 0), paginas - 1);
  const ini = ESTADO.pessoaPag * PESSOAS_POR_PAGINA;
  const pagina = pessoas.slice(ini, ini + PESSOAS_POR_PAGINA);

  const fichaFatos = p => (p.fatos || []).map(f => `
      <div class="fato">
        ${svg(ICO.cerebro, 'item-ico')}
        <span class="fato-txt" title="clique pra ler inteiro">${esc(f)}</span>
        <button class="icone-btn mini fato-x" data-fato="${encodeURIComponent(f)}"
                title="Esquecer esse fato">${svg(ICO.x)}</button>
      </div>`).join('') ||
    `<div class="fato"><span class="fato-txt" style="color:var(--txt-3)">Nada guardado sobre essa pessoa ainda.</span></div>`;

  const cartoes = pagina.map(p => {
    const n = (p.fatos || []).length;
    return `
    <div class="pessoa" data-uid="${esc(p.id)}">
      <div class="pessoa-cab" title="clique pra abrir a memória">
        <span class="pessoa-av">${esc((p.nome || '?')[0].toUpperCase())}</span>
        <div class="pessoa-txt">
          <strong>${esc(p.nome)}</strong>
          <small>${p.mensagens} mensagem${p.mensagens === 1 ? '' : 's'} ·
                 ${p.interacoes} conversa${p.interacoes === 1 ? '' : 's'} ·
                 ${n} fato${n === 1 ? '' : 's'}</small>
        </div>
        ${svg(ICO.seta, 'item-seta')}
      </div>
      <div class="pessoa-corpo" hidden>
        <div class="lista fatos">${fichaFatos(p)}
          <div class="add-fato">
            ${svg(ICO.raio, 'item-ico')}
            <input placeholder="Ensinar um fato sobre ${esc(p.nome)}" spellcheck="false">
            <button class="btn-linha">Guardar</button>
          </div>
        </div>
      </div>
    </div>`;
  }).join('') ||
    `<div class="fato"><span class="fato-txt" style="color:var(--txt-3)">
       Ninguém na memória ainda — ela guarda fatos das conversas no Discord
       quando está acompanhando o servidor.</span></div>`;

  const controles = paginas > 1 ? `
    <div class="paginacao">
      <button class="pg-btn" id="px-ant" ${ESTADO.pessoaPag === 0 ? 'disabled' : ''}>${svg(ICO.volta)}</button>
      <span class="pg-cont">${ESTADO.pessoaPag + 1} / ${paginas} · ${pessoas.length} pessoa${pessoas.length > 1 ? 's' : ''}</span>
      <button class="pg-btn" id="px-prox" ${ESTADO.pessoaPag >= paginas - 1 ? 'disabled' : ''}>${svg(ICO.seta)}</button>
    </div>` : (pessoas.length
      ? `<p class="secao-nota" style="text-align:center;margin-top:var(--r2)">${pessoas.length} pessoa${pessoas.length > 1 ? 's' : ''} na memória</p>`
      : '');

  box.innerHTML = cartoes + controles;
  ligarPessoas();
}

function ligarPessoas() {
  const box = $('#cfg-mem-pessoas');
  if (!box) return;

  const uidDe = el => el.closest('.pessoa')?.dataset.uid;

  // Abrir/fechar o cartão.
  $$('.pessoa-cab', box).forEach(cab => cab.onclick = () => {
    const corpo = cab.nextElementSibling;
    if (corpo) corpo.hidden = !corpo.hidden;
    cab.classList.toggle('aberto');
  });

  // Fato longo expande no clique (mesmo gesto dos fatos do Vitor).
  $$('.fato-txt', box).forEach(t => t.onclick = () => t.classList.toggle('aberto'));

  // Esquecer um fato.
  $$('[data-fato]', box).forEach(b => b.onclick = async () => {
    const uid = uidDe(b);
    const fato = decodeURIComponent(b.dataset.fato);
    const linha = b.closest('.fato');
    linha.classList.add('saindo');
    await tenta('del_fato_pessoa', uid, fato);
    const p = (ESTADO.pessoas || []).find(x => x.id === uid);
    if (p) p.fatos = (p.fatos || []).filter(f => f !== fato);
    setTimeout(() => desenharPessoas(), 200);
    toast('Fato esquecido');
    atualizarContaPessoas();
  });

  // Ensinar um fato novo (Enter ou botão).
  $$('.add-fato', box).forEach(add => {
    const inp = $('input', add);
    const guardar = async () => {
      const txt = (inp.value || '').trim();
      if (!txt) return;
      const uid = uidDe(add);
      const p = (ESTADO.pessoas || []).find(x => x.id === uid);
      if (!p) return;
      const resp = await tenta('add_fato_pessoa', uid, p.nome, txt);
      if (resp) toast(resp.length > 90 ? 'Guardado na memória' : resp);
      else toast('Não consegui guardar', 'erro');
      inp.value = '';
      const atual = await tenta('listar_pessoas_discord');
      if (atual) ESTADO.pessoas = atual;
      desenharPessoas();
      atualizarContaPessoas();
      // Reabre o cartão que estava aberto (a lista foi redesenhada).
      const novo = $(`.pessoa[data-uid="${CSS.escape(uid)}"] .pessoa-cab`, box);
      if (novo) novo.click();
    };
    $('.btn-linha', add).onclick = guardar;
    inp.onkeydown = e => { if (e.key === 'Enter') guardar(); };
  });

  const ant = $('#px-ant', box), prox = $('#px-prox', box);
  if (ant) ant.onclick = () => { ESTADO.pessoaPag--; desenharPessoas(); };
  if (prox) prox.onclick = () => { ESTADO.pessoaPag++; desenharPessoas(); };
}

function atualizarContaPessoas() {
  const aba = $('[data-mem="pessoas"]');
  if (!aba) return;
  const conta = $('.mem-conta', aba);
  if (conta) conta.textContent = (ESTADO.pessoas || []).length;
}

function medidores(s) {
  const barra = v => {
    const cls = v > 88 ? 'critico' : v > 68 ? 'alto' : '';
    return `<div class="barra-med"><i class="${cls}" style="width:${Math.max(2, Math.min(100, v))}%"></i></div>`;
  };
  const cpu = Math.round(s.cpu || 0), ram = Math.round(s.ram || 0);
  return `<div class="medidores">
    <div class="medidor"><div class="medidor-rot">${svg(ICO.chip, 'medidor-ico')}Processador</div>
      <div class="medidor-val" id="med-cpu">${cpu}%</div>${barra(cpu)}</div>
    <div class="medidor"><div class="medidor-rot">${svg(ICO.disco, 'medidor-ico')}Memória</div>
      <div class="medidor-val" id="med-ram">${ram}%</div>${barra(ram)}</div>
    <div class="medidor"><div class="medidor-rot">${svg('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>', 'medidor-ico')}Agora</div>
      <div class="medidor-val" id="med-hora">${esc(s.hora || '--:--')}</div>
      <div style="font-size:11.5px;color:var(--txt-3)">${esc(s.data || '')}</div></div>
  </div>`;
}

function capturarTeclaPtt() {
  return new Promise(resolve => {
    const fundo = $('#modal-fundo');
    fundo.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-labelledby="ptt-captura-titulo">
      <h3 id="ptt-captura-titulo">Tecla para falar</h3>
      <p class="ptt-captura-aviso" id="ptt-captura-aviso">Pressione e solte uma tecla ou botão do mouse. A tecla física será salva neste PC.</p>
      <div class="modal-acoes"><button class="btn-linha" id="ptt-captura-cancelar" type="button">Cancelar</button></div>
    </div>`;
    fundo.hidden = false;
    let fechado = false;
    let cancelando = false;
    const requisicao = `ptt-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    const fechar = resultado => {
      if (fechado) return;
      fechado = true;
      document.removeEventListener('keydown', aoTeclar, true);
      document.removeEventListener('pointerup', terminarCancelamento, true);
      document.removeEventListener('pointercancel', terminarCancelamento, true);
      fundo.onpointerdown = null;
      fundo.oncontextmenu = null;
      fundo.onauxclick = null;
      fundo.hidden = true;
      fundo.innerHTML = '';
      resolve(resultado);
    };
    const aoTeclar = e => {
      e.preventDefault();
      e.stopImmediatePropagation();
    };
    document.addEventListener('keydown', aoTeclar, true);
    const iniciarCancelamento = () => {
      if (fechado || cancelando) return;
      cancelando = true;
      tenta('ptt_tecla_cancelar', requisicao);
    };
    function terminarCancelamento() {
      if (cancelando) setTimeout(() => fechar({ cancelado: true }), 0);
    }
    const btnCancelar = $('#ptt-captura-cancelar');
    btnCancelar.onpointerdown = iniciarCancelamento;
    btnCancelar.onclick = () => { iniciarCancelamento(); terminarCancelamento(); };
    fundo.onpointerdown = e => { if (e.target === fundo) iniciarCancelamento(); };
    document.addEventListener('pointerup', terminarCancelamento, true);
    document.addEventListener('pointercancel', terminarCancelamento, true);
    fundo.oncontextmenu = e => e.preventDefault();
    fundo.onauxclick = e => e.preventDefault();
    requestAnimationFrame(async () => {
      if (fechado || cancelando) return;
      const resultado = await tenta('ptt_tecla_capturar', requisicao, { __teto: 30000 });
      if (!cancelando) fechar(resultado);
    });
  });
}

function atualizarGatewayEndpoint(dados) {
  if (!dados?.disponivel && !dados?.url) return;
  const status = $('#cfg-gateway-status');
  if (status) {
    const conexao = dados.tunel_online ? 'Conectado e acessível pela internet'
      : dados.servico === 'active' ? 'Túnel ativo; endereço público sem conexão' : 'Desconectado';
    const push = dados.firebase_configurado && dados.celular_registrado ? 'chave e celular registrados'
      : !dados.firebase_configurado ? 'aguardando chave Firebase' : 'aguardando registro do celular';
    status.textContent = dados.modo === "oracle" ? conexao : `${conexao} · ${push}`;
  }
  const aviso = $('#cfg-gateway-aviso');
  if (aviso && dados.mensagem) aviso.textContent = [dados.mensagem, dados.push, dados.windows].filter(Boolean).join(' ');
  const salvar = $('#cfg-gateway-salvar');
  if (salvar) salvar.disabled = false;
  const input = $('#cfg-gateway-url');
  if (input && dados.url && document.activeElement !== input) input.value = dados.url;
}

function ligarConfig() {
  ligarTemas();
  ligarPermissoes();
  const copiarExtensao = $('#cfg-extensao-copiar');
  if (copiarExtensao) copiarExtensao.onclick = async () => {
    copiarExtensao.disabled = true;
    const r = await tenta('navegador_extensao_pareamento', true);
    $('#cfg-extensao-status').textContent = r?.ok ? 'Token copiado. Cole-o no painel da extensão.'
      : (r?.erro || 'Não consegui copiar o token.');
    copiarExtensao.disabled = false;
  };
  const sairPerfil = $('#cfg-sair-perfil');
  if (sairPerfil) sairPerfil.onclick = async () => {
    if (!confirm('Sair para escolher outro perfil? Suas conversas e memórias serão preservadas.')) return;
    sairPerfil.disabled = true;
    const r = await tenta('sair_para_perfis', true);
    if (!r?.ok) {
      const aviso = $('#cfg-sair-status'); aviso.hidden = false;
      aviso.textContent = r?.mensagem || 'Não consegui trocar de perfil.';
      sairPerfil.disabled = false;
    }
  };
  const visual = ESTADO.visualMod || {};
  const vm = $('#cfg-visual-modelo'), vr = $('#cfg-visual-raciocinio');
  if (vm && vr) {
    const grupos = provedoresChat(visual.provedores || []);
    const modelos = grupos.flatMap(p => p.modelos.map(m => ({...m, provedor: m.provedorReal, grupo: p})));
    let escolhido = modelos.find(m => m.provedor === visual.provedor && m.id === visual.modelo);
    let raciocinio = visual.raciocinio || '', niveis = [], geracaoNiveis = 0;
    const salvarVisual = $('#cfg-visual-salvar');
    const pintar = () => {
      const rot = vm.querySelector('.sel-rot');
      rot.textContent = escolhido ? `${escolhido.grupo.nome} · ${escolhido.nome}` : 'Escolha um modelo';
      let imagem = vm.querySelector('.sel-marca');
      const marca = escolhido && (marcaDoModelo(escolhido.id) || escolhido.grupo.marca);
      if (marca && IMAGENS_MARCA_MODELO[marca]) {
        if (!imagem) {
          imagem = document.createElement('img');
          imagem.className = 'sel-marca';
          imagem.alt = '';
          imagem.setAttribute('aria-hidden', 'true');
          vm.insertBefore(imagem, rot);
        }
        imagem.src = marca === 'openai' ? 'editor-assets/openai-preto.svg?v=20261008-icone' : IMAGENS_MARCA_MODELO[marca];
        imagem.classList.toggle('marca-openai-preta', marca === 'openai');
      } else imagem?.remove();
      const nivel = niveis.find(n => n.id === raciocinio);
      vr.querySelector('.sel-rot').textContent = nivel?.nome || 'Escolha o raciocínio';
      let icon = vr.querySelector('.cfg-visual-racio-ico');
      if (!icon) {
        icon = document.createElement('span');
        icon.className = 'cfg-visual-racio-ico';
        icon.setAttribute('aria-hidden', 'true');
        vr.insertBefore(icon, vr.querySelector('.sel-rot'));
      }
      icon.innerHTML = svg(ICONES_RACIOCINIO[nivel?.id] || ICO.cerebro);
      vm.disabled = !modelos.length;
      vr.disabled = !niveis.length;
      salvarVisual.disabled = !escolhido || !niveis.some(n => n.id === raciocinio);
    };
    const atualizarNiveis = async () => {
      const geracao = ++geracaoNiveis;
      niveis = [];
      pintar();
      if (!escolhido) return;
      vr.querySelector('.sel-rot').textContent = 'Carregando níveis…';
      const novos = await tenta('visual_modelo_niveis', escolhido.id) || [];
      if (geracao !== geracaoNiveis || !vr.isConnected) return;
      niveis = novos;
      raciocinio = niveis.some(n => n.id === raciocinio) ? raciocinio : (niveis.find(n => n.id === 'medio') || niveis[0])?.id || '';
      pintar();
    };
    const menuGruposVisual = () => abrirPop(vm, grupos.map(p => ({
      icone: ICO.cerebro, marca: p.marca, rotulo: p.nome,
      sub: p.modelos.length ? `${p.modelos.length} modelo(s)` : 'sem modelos',
      ativo: p.modelos.some(m => m.provedorReal === escolhido?.provedor && m.id === escolhido?.id),
      acao: () => menuModelosVisual(p),
    })), { classe: 'popover-modelos-chat' });
    const menuModelosVisual = (p, comVoltar = true) => abrirPop(vm, [
      ...(comVoltar ? [{ rotulo: `← ${p.nome}`, classe: 'cabecalho', acao: menuGruposVisual }] : []),
      ...p.modelos.map(m => ({
        icone: ICO.cerebro, marca: marcaDoModelo(m.id) || p.marca,
        rotulo: m.nome, sub: m.sobre, selecionavel: true,
        ativo: m.provedorReal === escolhido?.provedor && m.id === escolhido?.id,
        acao: () => {
          escolhido = modelos.find(x => x.provedor === m.provedorReal && x.id === m.id);
          atualizarNiveis().then(() => salvarVisual.click());
        },
      })),
    ], { classe: 'popover-modelos-chat' });
    vm.onclick = () => (grupos.length === 1 ? menuModelosVisual(grupos[0], false) : menuGruposVisual());
    vr.onclick = () => abrirPop(vr, niveis.map(n => ({
      icone: ICONES_RACIOCINIO[n.id] || ICO.cerebro,
      rotulo: n.nome, sub: DETALHES_RACIOCINIO[n.id] || '', selecionavel: true,
      ativo: n.id === raciocinio,
      acao: () => { raciocinio = n.id; pintar(); salvarVisual.click(); },
    })), { classe: 'popover-modelos-chat' });
    atualizarNiveis();
    salvarVisual.onclick = async () => {
      if (salvarVisual.disabled || !escolhido || !raciocinio) return;
      const ok = await tenta('visual_modelo_definir', escolhido.provedor, escolhido.id, raciocinio);
      toast(ok ? 'Agente visual salvo' : 'Não consegui salvar o agente visual', ok ? 'ok' : 'erro');
    };
  }

  const parear = $('#cfg-gateway-parear');
  if (parear) parear.onclick = async () => {
    parear.disabled = true;
    const resultado = await tenta('gateway_parear_dispositivo');
    const texto = $('#cfg-gateway-pair-code');
    if (texto) texto.textContent = resultado?.ok ? `Código: ${resultado.code} · válido por 10 minutos` : resultado?.mensagem || 'Não foi possível gerar o código';
    parear.disabled = false;
  };

  const gatewaySalvar = $('#cfg-gateway-salvar');
  if (gatewaySalvar) gatewaySalvar.onclick = async () => {
    const input = $('#cfg-gateway-url');
    if (!input?.value.trim()) { toast('Informe o endereço do ngrok.', 'erro'); return; }
    gatewaySalvar.disabled = true;
    const aviso = $('#cfg-gateway-aviso');
    if (aviso) aviso.textContent = 'Conectando ao gateway…';
    const resultado = await tenta('gateway_endpoint_alterar', input.value.trim());
    if (!resultado?.ok) {
      gatewaySalvar.disabled = false;
      if (aviso) aviso.textContent = resultado?.mensagem || 'Não consegui iniciar a troca.';
      toast(resultado?.mensagem || 'Não consegui trocar o endereço.', 'erro');
    }
  };
  const gatewayReiniciar = $('#cfg-gateway-reiniciar');
  if (gatewayReiniciar) gatewayReiniciar.onclick = async () => {
    gatewayReiniciar.disabled = true;
    const resultado = await tenta('gateway_reiniciar');
    gatewayReiniciar.disabled = false;
    toast(resultado?.mensagem || 'Não consegui reiniciar o gateway.', resultado?.ok ? 'ok' : 'erro');
  };
  const botaoPtt = $('#cfg-ptt-tecla');
  if (botaoPtt) botaoPtt.onclick = async () => {
    const resultado = await capturarTeclaPtt();
    if (resultado?.cancelado) return;
    if (!resultado) { toast('Não consegui iniciar a captura de tecla.', 'erro'); return; }
    if (!resultado?.ok) { toast(resultado?.erro || 'Não consegui trocar a tecla', 'erro'); return; }
    const rotulo = $('#cfg-ptt-rotulo');
    if (rotulo) rotulo.textContent = resultado.rotulo;
    toast(`Press to talk: ${resultado.rotulo}`);
  };
  // TV: o botão "Adicionar" da seção. O editar/remover/parear ligam dentro
  // do desenharTv, junto dos cards.
  const tvAdd = $('#cfg-tv-add');
  if (tvAdd) tvAdd.onclick = async () => {
    const campos = await tvModalCampos(null);
    if (!campos) return;
    if (!campos.ip) { tvAvisar('Informe o IP da TV.', 'erro'); return; }
    const r = await tenta('tv_salvar', campos.nome || 'TV da Sala', campos.ip, campos.tipo);
    if (r && r.ok === false) { tvAvisar(r.mensagem || 'Falhou', 'erro'); return; }
    tvAvisar(r?.mensagem || 'TV salva', 'ok');
    const id = r?.dispositivo?.id;
    if (id && campos.parear) { tenta('tv_parear', id); return; }
    redesenharTv();
  };

  // Volume da voz: feedback na hora (o label %), persiste no onchange.
  const vol = $('#cfg-volume');
  if (vol) {
    const rotulo = $('#cfg-volume-valor');
    const pintarVolume = () => {
      if (rotulo) rotulo.textContent = `${vol.value}%`;
      vol.style.setProperty('--pct', `${Number(vol.value) / 1.5}%`);
    };
    pintarVolume();
    vol.oninput = pintarVolume;
    vol.onchange = async () => {
      const ok = await tenta('definir_volume_voz', Number(vol.value) / 100);
      if (!ok) { toast('Não consegui mudar o volume', 'erro'); return; }
      toast(`Volume da voz: ${vol.value}%`);
    };
  }

  // Modelo do Discord: botão com popover no mesmo estilo dos seletores do
  // composer (um <select> nativo aparecia com a barra BRANCA do tema GTK —
  // contrastava com a interface toda escura). Vazio = padrão da rota.
  const _rotDiscord = () => {
    const rot = $('#cfg-discord-modelo-rot');
    if (!rot) return;
    const dm = ESTADO.discordMod || {};
    const atual = dm.atual || '';
    const m = (dm.modelos || []).find(x => x.id === atual);
    const identity=atual?(m?.id||atual):'Padrão (afinação da rota)';let h=2166136261;for(const c of identity)h=Math.imul(h^c.charCodeAt(0),16777619);
    const edited=window.EmilyEditor?.labelFor?.(`id:cfg-discord-modelo|option.${(h>>>0).toString(16)}`);
    rot.textContent = typeof edited==='string'?edited:(atual ? (m ? m.nome : atual) : 'Padrão (afinação da rota)');
    const botao = $('#cfg-discord-modelo');
    if (botao) {
      const marca = marcaDoModelo(atual);
      let imagem = botao.querySelector('.sel-marca');
      if (marca && IMAGENS_MARCA_MODELO[marca]) {
        if (!imagem) {
          imagem = document.createElement('img');
          imagem.className = 'sel-marca';
          imagem.alt = '';
          imagem.setAttribute('aria-hidden', 'true');
          botao.insertBefore(imagem, rot);
        }
        imagem.src = IMAGENS_MARCA_MODELO[marca];
      } else if (imagem) imagem.remove();
    }
  };
  ESTADO.discordMod = ESTADO.discordMod || {};
  _rotDiscord();
  const selD = $('#cfg-discord-modelo');
  if (selD) selD.onclick = () => {
    const dm = ESTADO.discordMod || {};
    abrirPop(selD, [
      { icone: ICO.cerebro, rotulo: 'Padrão (afinação da rota)',
        selecionavel: true, ativo: !dm.atual,
        acao: async () => {
          const ok = await tenta('discord_definir_modelo', '');
          if (!ok) { toast('Não consegui trocar o modelo', 'erro'); return; }
          ESTADO.discordMod = { ...dm, atual: '' };
          _rotDiscord();
          toast('Discord voltou ao modelo padrão');
        } },
      ...[...(dm.modelos || [])].sort((a, b) => ordemModeloChat(a) - ordemModeloChat(b)).map(m => ({
        icone: ICO.cerebro,
        // A família do modelo, não a rota (cx/kr), determina a marca.
        marca: marcaDoModelo(m.id),
        rotulo: m.nome || m.id, sub: m.id !== m.nome ? m.id : '',
        selecionavel: true, ativo: m.id === dm.atual,
        acao: async () => {
          const ok = await tenta('discord_definir_modelo', m.id);
          if (!ok) { toast('Não consegui trocar o modelo', 'erro'); return; }
          ESTADO.discordMod = { ...dm, atual: m.id };
          _rotDiscord();
          toast(`Discord: ${m.nome || m.id}`);
        } })),
    ], { classe: 'popover-modelos-chat' });
  };

  // Só as chaves de preferência: a da lâmpada (Casa) tem ligação própria.
  $$('.chave[data-chave]').forEach(ch => ch.onclick = async () => {
    const ligado = ch.getAttribute('aria-checked') !== 'true';
    ch.setAttribute('aria-checked', String(ligado));   // otimista: o toggle responde na hora
    const ok = await tenta('set_toggle', ch.dataset.chave, ligado);
    // Reverte se o backend recusou (retorno false) OU se a chamada caiu (null).
    // Antes só revertia em null, então uma falha silenciosa (false) deixava o
    // toggle mentindo que estava ligado.
    if (!ok) {
      ch.setAttribute('aria-checked', String(!ligado));
      toast('Não consegui mudar isso agora', 'erro');
    }
  });
  const petTamanho = $('#cfg-pet-tamanho');
  if (petTamanho) {
    const valor = $('#cfg-pet-tamanho-valor');
    petTamanho.oninput = () => { if (valor) valor.textContent = `${petTamanho.value}%`; };
    petTamanho.onchange = async () => {
      const ok = await tenta('pet_tamanho_definir', Number(petTamanho.value));
      if (!ok) toast('Não consegui salvar o tamanho da Emily', 'erro');
    };
  }
  // Os fatos da memória têm ligação própria (ligarFatos), porque são
  // paginados e redesenhados sem refazer a tela inteira.
}

/* ════════════════════════════════════════════════════════════════
   POPOVER — menu flutuante ancorado (menu do +, seletor de modelo/raciocínio)
   Abre acima da âncora (o composer vive no rodapé), fecha no clique fora ou Esc.
   ════════════════════════════════════════════════════════════════ */

let _popAberto = null;

function fecharPop() {
  if (_popAberto) { _popAberto.remove(); _popAberto = null; }
  document.removeEventListener('click', _popForaClick, true);
  document.removeEventListener('keydown', _popEsc, true);
}
function _popForaClick(e) {
  if (_popAberto && !_popAberto.contains(e.target) && !_popAberto._ancora.contains(e.target))
    fecharPop();
}
function _popEsc(e) { if (e.key === 'Escape') fecharPop(); }

function abrirPop(ancora, itens, opcoes = {}) {
  const jaAberto = _popAberto && _popAberto._ancora === ancora;
  fecharPop();
  if (jaAberto) return;   // segundo clique na mesma âncora fecha

  const pop = document.createElement('div');
  pop.className = 'popover' + (opcoes.classe ? ' ' + opcoes.classe : '');
  pop._ancora = ancora;
  if (opcoes.titulo) {
    const cabecalho = document.createElement('div');
    cabecalho.className = 'popover-cabecalho';
    const titulo = document.createElement('strong');
    titulo.textContent = opcoes.titulo;
    cabecalho.appendChild(titulo);
    if (opcoes.descricao) {
      const descricao = document.createElement('small');
      descricao.textContent = opcoes.descricao;
      cabecalho.appendChild(descricao);
    }
    pop.appendChild(cabecalho);
  }
  itens.forEach(it => {
    const b = document.createElement('button');
    b.className = 'popover-item'
      + (it.ativo ? ' ativo' : '')
      + (it.desabilitado ? ' desabilitado' : '')
      + (it.classe ? ' ' + it.classe : '');
    const identity=String(it.editorKey || it.sub || it.rotulo || 'opcao');
    let hash=2166136261;for(const c of identity)hash=Math.imul(hash^c.charCodeAt(0),16777619);
    if(ancora.id)b.dataset.emilyEditorKey=`id:${ancora.id}|option.${(hash>>>0).toString(16)}`;
    b.disabled = !!it.desabilitado;
    if (it.selecionavel) b.setAttribute('aria-pressed', it.ativo ? 'true' : 'false');
    if (it.desabilitado) {
      b.setAttribute('aria-disabled', 'true');
      b.title = it.motivo || 'Ação indisponível';
    }
    b.innerHTML =
      (MARCAS_MODELO[it.marca] || (it.icone ? svg(it.icone, 'pi-ico') : '')) +
      `<span class="pi-txt"><strong>${esc(it.rotulo)}</strong>${it.sub ? `<small>${esc(it.sub)}</small>` : ''}${it.intensidade ? `<span class="pi-intensidade" aria-hidden="true">${Array.from({length: 6}, (_, i) => `<i${i < it.intensidade ? ' class="aceso"' : ''}></i>`).join('')}</span>` : ''}</span>` +
      (it.selecionavel ? svg(ICO.check, 'pi-check') : '');
    b.onclick = (e) => {
      e.stopPropagation();
      if (it.desabilitado) return;
      fecharPop();
      it.acao && it.acao();
    };
    pop.appendChild(b);
  });
  document.body.appendChild(pop);

  const r = ancora.getBoundingClientRect();
  const pr = pop.getBoundingClientRect();
  let left = Math.max(8, Math.min(r.left, window.innerWidth - pr.width - 8));
  let top = r.top - pr.height - 8;
  if (top < 8 && window.innerHeight - r.bottom >= r.top)
    top = r.bottom + 8;
  // Em janelas baixas, mantém o menu inteiro dentro da área visível.
  top = Math.max(8, Math.min(top, window.innerHeight - pr.height - 8));
  pop.style.left = left + 'px';
  pop.style.top = top + 'px';
  _popAberto = pop;
  setTimeout(() => {
    document.addEventListener('click', _popForaClick, true);
    document.addEventListener('keydown', _popEsc, true);
  }, 0);
  return pop;
}

/* ── Seletores de modelo e raciocínio do composer ─────────────── */

let _provedorAtual = '', _modeloAtual = '', _racioAtual = '',
    _provedoresDisp = [], _modelosDisp = [], _niveisDisp = [];
let _codexRapidoDisponivel = false, _codexRapidoAtivo = false;

async function carregarSeletores() {
  const est = await tenta('estado_modelo');
  if (!est) return;
  _provedoresDisp = est.provedores || [];
  _modelosDisp = est.modelos || [];
  _niveisDisp = est.niveis || [];
  _provedorAtual = est.provedor
    || (_provedoresDisp[0] && _provedoresDisp[0].id)
    || '';
  _modeloAtual = est.modelo
    || (_modelosDisp[0] && _modelosDisp[0].id)
    || '';
  _racioAtual = est.raciocinio || 'baixo';
  _codexRapidoDisponivel = est.suporta_modo_rapido_codex === true;
  _codexRapidoAtivo = _codexRapidoDisponivel && est.modo_rapido_codex === true;
  pintarSeletores();
}
// Agrupa apenas na apresentação: a escolha continua enviando o provedor real.
const marcaProvedorChat = p => p && (p.modelos || []).some(m => marcaDoModelo(m.id) === 'moonshot') ? 'moonshot'
  : p && (p.id === 'omniroute' || p.id === 'anthropic' || p.id === 'claude') ? 'anthropic'
  : p && p.id === 'publico' ? 'omniroute' : p && p.id === 'openai' ? 'openai' : '';
const ehClaudeChat = m => /(?:^|\/)claude-/i.test(m.id || '');
// Versão mais nova primeiro (5.5 > 5 > 4.8...). O sort é estável, então
// empates de versão mantêm a ordem do .env (EMILY_PROVEDOR_*_MODELOS).
const ordemModeloChat = m => {
  const texto = `${m.id || ''} ${m.nome || ''}`.toLowerCase();
  const versao = texto.match(/(?:claude[-\s]*(?:opus|sonnet|haiku|fable)?[-\s]*)(\d+)(?:[.\-](\d+))?/);
  if (!versao) return 20000;
  const porte = /opus|fable/.test(texto) ? 0 : /sonnet/.test(texto) ? 1 : 2;
  return (10000 - (Number(versao[1]) * 100 + Number(versao[2] || 0))) * 10 + porte;
};
function provedoresChat(provedores = _provedoresDisp) {
  const grupos = [];
  for (const p of provedores) {
    if (p.id === 'omniroute' && (p.modelos || []).length && p.modelos.every(ehClaudeChat)) {
      let destino = grupos.find(x => x.marca === 'anthropic');
      if (!destino) {
        destino = { id: p.id, nome: 'Anthropic', marca: 'anthropic', modelos: [] };
        grupos.push(destino);
      }
      destino.modelos.push(...p.modelos.map(m => ({ ...m, provedorReal: p.id })));
    } else {
      const marca = marcaProvedorChat(p);
      if (marca === 'anthropic') {
        let destino = grupos.find(x => x.marca === 'anthropic');
        if (!destino) {
          destino = { id: p.id, nome: 'Anthropic', marca, modelos: [] };
          grupos.push(destino);
        }
        destino.modelos.push(...(p.modelos || []).map(m => ({ ...m, provedorReal: p.id })));
      } else grupos.push({ ...p, marca, modelos: (p.modelos || []).map(m => ({ ...m, provedorReal: p.id })) });
    }
  }
  for (const p of grupos) if (p.marca === 'anthropic' || p.marca === 'openai')
    p.modelos.sort((a, b) => ordemModeloChat(a) - ordemModeloChat(b));
  return grupos;
}
function pintarSeletores() {
  const p = _provedoresDisp.find(x => x.id === _provedorAtual);
  const m = (p?.modelos || _modelosDisp).find(x => x.id === _modeloAtual)
    || _modelosDisp.find(x => x.id === _modeloAtual);
  const n = _niveisDisp.find(x => x.id === _racioAtual);
  const em = $('#sel-modelo-nome');
  if (em) {
    const grupo = provedoresChat().find(x => x.modelos.some(item => item.id === _modeloAtual && item.provedorReal === _provedorAtual));
    if (p && _provedoresDisp.length > 1) em.textContent = `${grupo?.nome || p.nome} · ${m ? m.nome : _modeloAtual}`;
    else em.textContent = m ? m.nome : (_modeloAtual || 'Modelo');
    const botao = $('#sel-modelo');
    let imagem = botao?.querySelector('.sel-modelo-marca');
    const marca = grupo?.marca || marcaProvedorChat(p);
    if (marca && IMAGENS_MARCA_MODELO[marca]) {
      if (!imagem) {
        imagem = document.createElement('img');
        imagem.className = 'sel-modelo-marca';
        imagem.alt = '';
        imagem.setAttribute('aria-hidden', 'true');
        botao.insertBefore(imagem, em);
      }
      imagem.src = marca === 'openai' ? 'editor-assets/openai-preto.svg?v=20261008-icone' : IMAGENS_MARCA_MODELO[marca];
      imagem.classList.toggle('marca-openai-preta', marca === 'openai');
    } else imagem?.remove();
  }
  const en = $('#sel-racio-nome');
  if (en) en.textContent = (n ? n.nome : 'Raciocínio') + (_codexRapidoAtivo ? ' · Rápido' : '');
  const ei = $('#sel-racio-icone');
  if (ei) ei.innerHTML = svg(_codexRapidoAtivo ? ICO.raio : (ICONES_RACIOCINIO[_racioAtual] || ICO.cerebro));
}
function menuModelo() {
  const grupos = provedoresChat();
  // Um grupo só (ex.: todos os Claude do Kiro): abre direto a lista de modelos,
  // com o ícone da marca e o mais novo em cima.
  if (grupos.length === 1) { menuModelosProvedor(grupos[0], false); return; }
  // Sem provedores (modo legado), cai na lista plana de uma página só.
  if (!grupos.length) {
    abrirPop($('#sel-modelo'), _modelosDisp.map(m => ({
      icone: ICO.cerebro, marca: marcaDoModelo(m.id),
      rotulo: m.nome, sub: m.sobre, selecionavel: true,
      ativo: m.id === _modeloAtual,
      acao: async () => {
        const ok = await tenta('definir_modelo', m.id);
        if (ok) { await carregarSeletores(); window.EmilyUsage?.refresh(); toast(`Modelo: ${m.nome}`); }
        else toast('Não consegui trocar o modelo', 'erro');
      },
    })), { classe: 'popover-modelos-chat' });
    return;
  }
  menuProvedores();
}
function menuProvedores() {
  // Agrupamento visual: os IDs dos provedores e modelos permanecem intactos.
  abrirPop($('#sel-modelo'), provedoresChat().map(p => ({
    icone: ICO.cerebro, marca: p.marca, rotulo: p.nome,
    sub: p.modelos.length ? `${p.modelos.length} modelo(s)` : 'sem modelos',
    ativo: p.modelos.some(m => m.provedorReal === _provedorAtual && m.id === _modeloAtual),
    acao: () => menuModelosProvedor(p),
  })), { classe: 'popover-modelos-chat' });
}
function menuModelosProvedor(provedor, comVoltar = true) {
  abrirPop($('#sel-modelo'), [
    ...(comVoltar ? [{ rotulo: `← ${provedor.nome}`,
      classe: 'cabecalho',
      acao: () => menuProvedores(),
    }] : []),
    ...provedor.modelos.map(m => ({
      icone: ICO.cerebro, marca: marcaDoModelo(m.id) || provedor.marca,
      rotulo: m.nome, sub: m.sobre, selecionavel: true,
      ativo: m.id === _modeloAtual && m.provedorReal === _provedorAtual,
      acao: async () => {
        const ok = await tenta('definir_provedor_e_modelo', m.provedorReal, m.id);
        if (ok) {
          await carregarSeletores();
          window.EmilyUsage?.refresh();
          toast(`Modelo: ${provedor.nome} · ${m.nome}`);
        } else toast('Não consegui trocar o provedor/modelo', 'erro');
      },
    })),
  ], { classe: 'popover-modelos-chat' });
}
function menuRaciocinio() {
  const opcoes = _niveisDisp.map(n => ({
    icone: ICONES_RACIOCINIO[n.id] || ICO.cerebro,
    rotulo: n.nome, sub: DETALHES_RACIOCINIO[n.id] || '',
    intensidade: {desligado: 0, baixo: 1, medio: 2, alto: 3, extra_alto: 4, maximo: 6}[n.id] || 0,
    classe: 'raciocinio-opcao', selecionavel: true,
    ativo: n.id === _racioAtual,
    acao: async () => {
      const ok = await tenta('definir_raciocinio', n.id);
      if (ok) { _racioAtual = n.id; pintarSeletores(); toast(`Raciocínio: ${n.nome}`); }
      else toast('Não consegui mudar o raciocínio', 'erro');
    },
  }));
  if (_codexRapidoDisponivel) {
    opcoes.push({
      icone: ICO.raio,
      rotulo: 'Modo rápido no OmniRoute',
      sub: _codexRapidoAtivo ? 'Ativo para os GPT compatíveis. Clique para voltar ao padrão.'
        : 'Vale para os GPT compatíveis. O consumo depende do plano do Codex.',
      selecionavel: true,
      ativo: _codexRapidoAtivo,
      acao: async () => {
        const ativo = !_codexRapidoAtivo;
        if (await tenta('definir_modo_rapido_codex', ativo)) {
          await carregarSeletores();
          toast(ativo ? 'Modo rápido ativado' : 'Velocidade padrão ativada');
        } else toast('Não consegui mudar a velocidade', 'erro');
      },
    });
  }
  abrirPop($('#sel-racio'), opcoes, {
    classe: 'popover-raciocinio',
    titulo: _codexRapidoDisponivel ? 'Raciocínio e velocidade' : 'Raciocínio',
    descricao: 'Escolha a profundidade para este modelo',
  });
}
function menuAdd() {
  const prefill = txt => { const t = $('#entrada'); if (!t) return; t.value = txt; ajustarEntrada(); t.focus(); };
  const mandar  = txt => { const t = $('#entrada'); if (!t) return; t.value = txt; ajustarEntrada(); enviar(); };
  abrirPop($('#btn-add'), [
    { icone: ICO.clipe, rotulo: 'Anexar arquivo', sub: 'Imagem ou documento do PC', acao: async () => {
        const arqs = await tenta('escolher_arquivos') || [];
        adicionarAnexos(arqs);
    }},
    { icone: ICO.disco, rotulo: 'Analisar o disco', sub: 'Ver o que tá enchendo o espaço', acao: () => mandar('analisa meu disco C e me diz o que tá ocupando espaço') },
    { icone: ICO.pasta, rotulo: 'Organizar downloads', sub: 'Separa a pasta por tipo, agora', acao: async () => {
        toast('Organizando os downloads…'); const r = await tenta('organizar_downloads'); if (r) toast(String(r).slice(0, 70));
    }},
    { icone: ICO.lupa, rotulo: 'Buscar no PC', sub: 'Achar uma pasta ou arquivo', acao: () => prefill('procura no meu PC ') },
    { icone: ICO.musica, rotulo: 'Tocar música', sub: 'No player padrão', acao: () => prefill('toca ') },
    { icone: ICO.globo, rotulo: 'Pesquisar na web', sub: 'Buscar na internet', acao: () => prefill('pesquisa na internet sobre ') },
  ]);
}

/* ════════════════════════════════════════════════════════════════
   MENU GITHUB — popover com repositórios do Vitor
   ════════════════════════════════════════════════════════════════ */

async function menuGithub() {
  const prefill = txt => { const t = $('#entrada'); if (!t) return; t.value = txt; ajustarEntrada(); t.focus(); };
  const mandar  = txt => { const t = $('#entrada'); if (!t) return; t.value = txt; ajustarEntrada(); enviar(); };

  // Tenta carregar os repositórios reais; se falhar, pede pra configurar.
  const repos = await tenta('listar_repos_github') || [];
  const itens = [];

  if (!repos.length) {
    itens.push(
      { icone: ICO_GITHUB, rotulo: 'GitHub não configurado', sub: 'Adicione GITHUB_TOKEN no .env', acao: () => {} },
      { icone: ICO.lupa, rotulo: 'Ver repositórios de outro', sub: 'Buscar usuário no GitHub', acao: () => prefill('mostra os repos do ') },
    );
  } else {
    // Mostra até 10 repos mais recentes
    repos.slice(0, 10).forEach(r => {
      const nome = r.titulo || r.id || '?';
      const desc = r.sub || '';
      itens.push({
        icone: ICO_GITHUB,
        rotulo: nome,
        sub: desc || 'Repositório no GitHub',
        acao: () => mandar(`analisa o repositório ${nome} no GitHub pra mim`),
      });
    });
    itens.push({
      icone: ICO.lupa,
      rotulo: 'Ver todos os repos',
      sub: 'Lista completa no popup',
      acao: () => mandar('lista meus repositórios do GitHub'),
    });
  }

  abrirPop($('#btn-github'), itens);
}

/* ════════════════════════════════════════════════════════════════
   LIGAÇÕES GERAIS
   ════════════════════════════════════════════════════════════════ */

function ligarTudo() {
  // Mover, redimensionar, minimizar/maximizar/fechar são da moldura NATIVA
  // do Windows agora — não há mais botões de janela pra ligar aqui.
  $('#btn-inicio').onclick = voltarAoInicio;
  $('#btn-sidebar').onclick = () => {
    if (ESTADO.tela !== 'config') document.body.classList.toggle('sem-lateral');
  };
  ligarResizeLateral();
  $('#btn-novo').onclick   = novaConversa;
  $('#btn-code').onclick   = () => irPara('code', { forcar: true });
  $('#btn-cloud').onclick  = () => irPara('cloud', { forcar: true });
  ligarPainelNavegador();
  $('#btn-config').onclick = () => ESTADO.tela === 'config' ? voltarAoChat() : irPara('config');
  // O botão público agora abre o editor visual; demo legado mantém sua API.
  ligarAgenteUI();

  const busca = $('#busca');
  busca.oninput = () => {
    ESTADO.filtro = busca.value.trim();
    $('#busca-limpar').hidden = !ESTADO.filtro;
    desenharConversas();
  };
  $('#busca-limpar').onclick = () => {
    busca.value = ''; ESTADO.filtro = '';
    $('#busca-limpar').hidden = true; desenharConversas(); busca.focus();
  };

  const t = $('#entrada');
  t.oninput = ajustarEntrada;
  t.onkeydown = e => {
    if (e.key === 'Enter' && !e.isComposing) {
      // Configurações > Caixa de texto: qual combinação envia e o que a
      // mensagem faz durante uma tarefa (complemento na hora ou fila).
      const ctrlEnvia = ESTADO.app?.composer_enviar === 'ctrl_enter';
      const envia = ctrlEnvia ? e.ctrlKey : (!e.shiftKey && !e.ctrlKey);
      const filaAlt = ctrlEnvia ? (e.ctrlKey && e.shiftKey) : (e.ctrlKey && !e.shiftKey);
      const padraoFila = ESTADO.app?.composer_durante_tarefa === 'fila';
      const podeFila = _emTarefaAqui() && !ESTADO.anexos.length && t.value.trim();
      const querFila = padraoFila ? (envia && !e.altKey) : filaAlt;
      if (podeFila && querFila) {
        e.preventDefault();
        if (enfileirarMensagem(t.value)) { t.value = ''; ajustarEntrada(); _atualizarBotaoEnviar(); }
        return;
      }
      // Fora de tarefa, a combinação da fila também envia (como antes).
      if (envia || filaAlt) { e.preventDefault(); enviar(); return; }
      return;   // Shift+Enter (ou Enter puro no modo Ctrl+Enter) quebra a linha
    }
    // Esc duas vezes para: um toque solto não derruba a tarefa por engano.
    if (e.key === 'Escape' && ESTADO.ocupada && !$('#entrada').value.trim()) {
      e.preventDefault();
      if (Date.now() - (ESTADO.escParar || 0) < 1500) { ESTADO.escParar = 0; pararEmily(); }
      else { ESTADO.escParar = Date.now(); toast('Aperte Esc de novo para parar a Emily.'); }
    }
  };
  $('#btn-enviar').onclick = () => ($('#btn-enviar').dataset.modo === 'parar' ? pararEmily() : enviar());
  $('#btn-parar-tarefa').onclick = pararEmily;

  // Modo remoto: alterna se os comandos do chat executam no celular.
  const btnRemoto = $('#btn-remoto');
  const pintarRemoto = () => btnRemoto.classList.toggle('ativo', ESTADO.remoto);
  pintarRemoto();
  btnRemoto.onclick = () => {
    if (ESTADO.demo) { toast('Modo remoto bloqueado durante a demo', 'erro'); return; }
    ESTADO.remoto = !ESTADO.remoto;
    try { localStorage.setItem('emily_remoto', ESTADO.remoto ? '1' : '0'); } catch (_) { /* sem localStorage, tudo bem */ }
    pintarRemoto();
    const e = $('#entrada');
    if (e) e.placeholder = ESTADO.remoto
      ? 'Falando com a Emily do celular...'
      : 'Fala com a Emily...';
  };
  const btnVozTexto = $('#btn-voz-texto');
  const pintarVozTexto = () => {
    btnVozTexto.classList.toggle('ativo', ESTADO.vozTexto);
    btnVozTexto.setAttribute('aria-pressed', String(ESTADO.vozTexto));
    btnVozTexto.title = ESTADO.vozTexto
      ? 'Narração das respostas digitadas ligada' : 'Narrar respostas das mensagens digitadas';
  };
  pintarVozTexto();
  btnVozTexto.onclick = async () => {
    const novo = !ESTADO.vozTexto;
    const salvo = await tenta('voz_texto_definir', novo);
    if (salvo === null) return toast('Não consegui mudar a narração.', 'erro');
    ESTADO.vozTexto = Boolean(salvo);
    pintarVozTexto();
    toast(ESTADO.vozTexto ? 'Emily vai narrar as respostas.' : 'Narração desligada.');
  };
  $('#btn-mic').onclick    = () => ESTADO.demo ? toast('Microfone bloqueado durante a demo', 'erro') : tenta('ptt');
  $('#btn-tela').onclick   = e => {
    e.stopPropagation();
    const painel = $('#agente-ui-painel');
    definirPainelAgenteUI(Boolean(painel?.hidden));
  };
  $('#btn-github').onclick = (e) => { e.stopPropagation(); ESTADO.demo ? toast('GitHub bloqueado durante a demo', 'erro') : menuGithub(); };
  $('#btn-add').onclick    = (e) => { e.stopPropagation(); ESTADO.demo ? toast('Atalhos e anexos reais bloqueados durante a demo', 'erro') : menuAdd(); };
  $('#sel-modelo').onclick = (e) => { e.stopPropagation(); menuModelo(); };
  $('#sel-racio').onclick  = (e) => { e.stopPropagation(); menuRaciocinio(); };
  const perf = $('#perfil');
  // O perfil mora nas configurações (Personalização), junto do jeito dela.
  if (perf) perf.onclick = () => {
    if (ESTADO.tela === 'config' && ESTADO.cfgPagina === 'personalizacao') { voltarAoChat(); return; }
    ESTADO.cfgPagina = 'personalizacao';
    if (ESTADO.tela === 'config') selecionarConfig('personalizacao'); else irPara('config');
  };
}

/* ── Redimensionar a barra lateral ────────────────────────────────
   Arrastar a alça muda --lateral-w; o chat reflui sozinho (coluna de leitura
   centrada com largura máxima). Abaixo de um mínimo, recolhe inteira. A
   largura fica salva no localStorage e volta na próxima abertura. */

const LAT_MIN = 190, LAT_MAX = 460, LAT_COLAPSA = 150;

function aplicarLarguraLateral(px) {
  document.documentElement.style.setProperty('--lateral-w', px + 'px');
}

function ligarResizeLateral() {
  // Restaura a largura salva.
  try {
    const salvo = localStorage.getItem('emily_lateral');
    if (salvo === 'colapsada') document.body.classList.add('sem-lateral');
    else if (salvo) aplicarLarguraLateral(Math.min(LAT_MAX, Math.max(LAT_MIN, parseInt(salvo, 10))));
  } catch (_) { /* localStorage pode faltar; segue no default */ }

  const alca = $('#lateral-resize');
  if (!alca) return;

  const arrastar = e => {
    e.preventDefault();
    document.body.classList.add('redimensionando');
    // Se estava recolhida, arrastar a traz de volta.
    document.body.classList.remove('sem-lateral');

    const mover = ev => {
      const x = (ev.touches ? ev.touches[0].clientX : ev.clientX);
      if (x < LAT_COLAPSA) {                 // puxou pra bem perto da borda: recolhe
        document.body.classList.add('sem-lateral');
        return;
      }
      document.body.classList.remove('sem-lateral');
      aplicarLarguraLateral(Math.min(LAT_MAX, Math.max(LAT_MIN, x)));
    };
    const soltar = () => {
      document.body.classList.remove('redimensionando');
      window.removeEventListener('mousemove', mover);
      window.removeEventListener('mouseup', soltar);
      window.removeEventListener('touchmove', mover);
      window.removeEventListener('touchend', soltar);
      try {
        if (document.body.classList.contains('sem-lateral'))
          localStorage.setItem('emily_lateral', 'colapsada');
        else
          localStorage.setItem('emily_lateral',
            String(parseInt(getComputedStyle(document.documentElement).getPropertyValue('--lateral-w'), 10)));
      } catch (_) { /* sem localStorage, tudo bem */ }
    };
    window.addEventListener('mousemove', mover);
    window.addEventListener('mouseup', soltar);
    window.addEventListener('touchmove', mover, { passive: false });
    window.addEventListener('touchend', soltar);
  };

  alca.addEventListener('mousedown', arrastar);
  alca.addEventListener('touchstart', arrastar, { passive: false });
  // Duplo-clique na alça: recolhe/reabre.
  alca.addEventListener('dblclick', () => {
    document.body.classList.toggle('sem-lateral');
    try {
      localStorage.setItem('emily_lateral',
        document.body.classList.contains('sem-lateral') ? 'colapsada'
          : String(parseInt(getComputedStyle(document.documentElement).getPropertyValue('--lateral-w'), 10)));
    } catch (_) {}
  });
}

/* Copiar bloco de código: delegação, porque os blocos nascem depois. */
document.addEventListener('click', async e => {
  const b = e.target.closest('.btn-copiar-cod');
  if (!b) return;
  await tenta('copiar', decodeURIComponent(b.dataset.cod));
  const antes = b.innerHTML;
  b.innerHTML = svg(ICO.check) + 'copiado';
  setTimeout(() => { b.innerHTML = antes; }, 1500);
});

/* Clipboard: texto puro fica 100% a cargo do navegador — assim Ctrl+V dentro
   do textarea nunca é sequestrado. Só impedimos o comportamento nativo quando
   há arquivos reais, imagens ou uma lista explícita de URIs de arquivo. */
document.addEventListener('paste', async e => {
  if(e.target.closest?.('#editor-ai-chat'))return;
  // Colar no navegador interno vai pra página, não pro composer.
  if (e.target?.closest?.('#navegador-painel')) return;
  if (ESTADO.demo || _naTelaCode || !['inicio', 'chat'].includes(ESTADO.tela)) return;
  const itens = [...(e.clipboardData?.items || [])];
  const arquivosLista = [...(e.clipboardData?.files || [])];
  const arquivosItens = itens.filter(i => i.kind === 'file').map(i => i.getAsFile()).filter(Boolean);
  const arquivos = arquivosLista.length ? arquivosLista : arquivosItens;
  const tipos = [...(e.clipboardData?.types || [])];
  const htmlClipboard = tipos.some(t => String(t).toLowerCase() === 'text/html')
    ? (e.clipboardData?.getData('text/html') || '') : '';
  const htmlTemImagem = /<img\b/i.test(htmlClipboard);
  const anunciaImagem = tipos.some(t => String(t).toLowerCase().startsWith('image/'))
    || itens.some(i => String(i.type || '').toLowerCase().startsWith('image/'))
    || htmlTemImagem;
  if (arquivos.length) {
    e.preventDefault();
    if (await anexarArquivosWeb(arquivos, 'do clipboard', anunciaImagem)) return;
    // Há WebViews que expõem um File fantasma (nome, mas bytes inacessíveis).
    // Tenta a compatibilidade por caminho/nome antes de desistir.
    const resolvidosPorNome = await tenta(
      'resolver_arrastados', arquivos.map(a => a.name).filter(Boolean), { __teto: 15000 }) || [];
    if (adicionarAnexos(resolvidosPorNome)) return;
    if (anunciaImagem && await anexarImagensClipboardApi()) return;
    if (htmlTemImagem && await anexarImagensDoHtmlClipboard(htmlClipboard)) return;
    if (anunciaImagem && await anexarImagemClipboardNativo()) return;
    if (anunciaImagem) {
      toast('Não consegui ler a imagem do clipboard', 'erro');
      return;
    }
  } else if (anunciaImagem) {
    // GTK/WebKit2 no KDE Wayland pode anunciar image/png, mas devolver null em
    // getAsFile(). WhatsApp/WebView2 também pode anunciar só text/html com <img>.
    // Primeiro tenta as APIs web enquanto o gesto de Ctrl+V ainda está ativo;
    // depois cai no clipboard nativo do Windows/Linux.
    e.preventDefault();
    if (await anexarImagensClipboardApi()) return;
    if (htmlTemImagem && await anexarImagensDoHtmlClipboard(htmlClipboard)) return;
    if (await anexarImagemClipboardNativo()) return;
    toast('Não consegui ler a imagem do clipboard', 'erro');
    return;
  }

  if (!arquivos.length && !itens.length && !tipos.length) {
    // Algumas versões do WebKitGTK esvaziam todo o DataTransfer da imagem.
    // Consulta o compositor sem preventDefault: se o WebKit ainda souber fazer
    // alguma colagem nativa residual, ela não será bloqueada por este fallback.
    if (await anexarImagemClipboardNativo()) return;
  }

  const tipoUris = tipos.find(t => t === 'text/uri-list' || t === 'x-special/gnome-copied-files');
  if (!tipoUris) {
    const texto = e.clipboardData?.getData('text/plain') || '';
    const linhas = texto.split(/\r?\n/).map(x => x.trim()).filter(Boolean);
    const parecemCaminhos = linhas.length > 0 && linhas.every(x =>
      /^file:/i.test(x) || /^[A-Za-z]:[\\/]/.test(x) || /^\\\\[^\\]+\\/.test(x) || /^\//.test(x));
    if (parecemCaminhos) {
      e.preventDefault();
      const resolvidos = await tenta('resolver_arrastados', linhas, { __teto: 15000 }) || [];
      if (adicionarAnexos(resolvidos)) return;
      // Se o caminho parecia arquivo mas não existe mais, não engole o texto:
      // ele cai no composer como qualquer outra colagem.
    }
    // Dentro de um campo editável, o navegador sabe preservar seleção/cursor e
    // faz a colagem nativa. Fora dele, direciona o texto ao composer para Ctrl+V
    // funcionar em qualquer ponto do chat.
    const alvoEditavel = /^(INPUT|TEXTAREA)$/.test(e.target?.tagName) || e.target?.isContentEditable;
    if ((!alvoEditavel || parecemCaminhos) && texto) {
      const entrada = $('#entrada');
      if (!entrada) return;
      e.preventDefault();
      const colarNoCampoAtual = e.target === entrada;
      const inicio = colarNoCampoAtual ? (entrada.selectionStart ?? entrada.value.length) : entrada.value.length;
      const fim = colarNoCampoAtual ? (entrada.selectionEnd ?? inicio) : inicio;
      entrada.setRangeText(texto, inicio, fim, 'end');
      entrada.focus();
      ajustarEntrada();
    }
    return;
  }
  const bruto = e.clipboardData.getData(tipoUris) || '';
  const caminhos = bruto.split(/\r?\n/).map(x => x.trim())
    .filter(x => x && x !== 'copy' && x !== 'cut' && !x.startsWith('#'));
  if (!caminhos.length) return;
  e.preventDefault();
  const resolvidos = await tenta('resolver_arrastados', caminhos) || [];
  if (!adicionarAnexos(resolvidos)) toast('Não consegui localizar os arquivos copiados', 'erro');
});

/* Arrastar arquivos: usa os bytes do File em vez de tentar adivinhar o caminho
   pelo nome. Funciona vindo de qualquer pasta e também em Linux/WebKit. */
document.addEventListener('dragover', e => {
  if(e.target.closest?.('#editor-ai-chat'))return;
  if (ESTADO.demo || _naTelaCode || ESTADO.tela === 'cloud') return;
  const tipos=[...(e.dataTransfer?.types||[])];
  if (!tipos.includes('Files')&&!tipos.includes('text/uri-list')&&!tipos.includes('x-special/gnome-copied-files')) return;
  e.preventDefault();
  document.body.classList.add('anexo-arrastando');
});
document.addEventListener('dragleave', e => {
  if (!e.relatedTarget) document.body.classList.remove('anexo-arrastando');
});
document.addEventListener('drop', async e => {
  if(e.target.closest?.('#editor-ai-chat'))return;
  document.body.classList.remove('anexo-arrastando');
  if (ESTADO.demo || _naTelaCode || ESTADO.tela === 'cloud') return;
  const arquivos = [...(e.dataTransfer?.files || [])];
  const tipos=[...(e.dataTransfer?.types||[])];
  const uris=(e.dataTransfer?.getData('text/uri-list')||e.dataTransfer?.getData('x-special/gnome-copied-files')||'').split(/\r?\n/).map(s=>s.trim()).filter(s=>s&&s!=='copy'&&s!=='cut'&&!s.startsWith('#'));
  if (!arquivos.length&&!uris.length&&!tipos.includes('Files')) return;
  e.preventDefault();
  if(arquivos.length&&await anexarArquivosWeb(arquivos,'arrastado',true))return;
  const resolvidos=await tenta('resolver_arrastados',uris.length?uris:arquivos.map(f=>f.name),{__teto:15000})||[];
  if(!adicionarAnexos(resolvidos))toast('Não consegui ler o arquivo arrastado; use o botão de anexos','erro');
});

/* Segurar Ctrl mostra o número de cada chat (Ctrl+1..9), como no ChatGPT. */
let _timerAtalhosLista = null;
document.addEventListener('keydown', e => {
  if (e.key !== 'Control' || e.repeat) return;
  clearTimeout(_timerAtalhosLista);
  _timerAtalhosLista = setTimeout(() => document.body.classList.add('atalhos-visiveis'), 450);
});
const _esconderAtalhosLista = () => { clearTimeout(_timerAtalhosLista); document.body.classList.remove('atalhos-visiveis'); };
document.addEventListener('keyup', e => { if (e.key === 'Control') _esconderAtalhosLista(); });
window.addEventListener('blur', _esconderAtalhosLista);
document.addEventListener('keydown', e => { if (e.key !== 'Control') _esconderAtalhosLista(); }, true);

/* Atalhos. Nenhum deles existia na interface antiga. */
document.addEventListener('keydown', e => {
  if (!$('#modal-player')?.hidden) return;
  // Teclas dentro do navegador interno pertencem à página remota: nenhum
  // atalho do chat pode puxar o foco pro composer nem agir sobre elas.
  if (e.target?.closest?.('#navegador-painel')
      || document.activeElement?.closest?.('#navegador-painel')) return;
  const digitando = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName)
    || document.activeElement?.isContentEditable;

  if (ESTADO.gravandoAtalho) return;   // a tela de atalhos está ouvindo uma combinação
  if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'o') { e.preventDefault(); novaConversa(); return; }
  if (e.ctrlKey && !e.shiftKey && !e.altKey && /^[1-9]$/.test(e.key) && !_naTelaCode
      && !['config', 'cloud'].includes(ESTADO.tela)) {
    const cid = (ESTADO.ordemVisivel || [])[Number(e.key) - 1];
    if (cid) { e.preventDefault(); abrirConversa(cid); }
    return;
  }
  // Atalhos trocáveis (Configurações > Atalhos de teclado).
  const combo = comboDoEvento(e);
  const acao = combo && ATALHOS.find(x => atalhoAtual(x.id) === combo);
  if (acao) { e.preventDefault(); acao.fazer(); return; }
  if (e.key === 'Escape' && !digitando) {
    if (ESTADO.tela === 'config') irPara(ESTADO.atual ? 'chat' : 'inicio');
    return;
  }
  // Digitar em qualquer lugar cai na caixa de texto.
  // No Emily Code NÃO: o foco é do terminal (#code-campo); puxar pra #entrada
  // (chat normal) roubaria a digitação quando o foco do terminal se perde.
  if (!digitando && !e.ctrlKey && !e.altKey && e.key.length === 1 &&
      !_naTelaCode && !['cloud', 'config', 'perfil'].includes(ESTADO.tela)) {
    const t = $('#entrada');
    if (t) { t.focus(); }
  }
});

/* ════════════════════════════════════════════════════════════════
   PARTIDA
   ════════════════════════════════════════════════════════════════ */

/* ════════════════════════════════════════════════════════════════
   COMANDOS DO PLAYER VINDOS DAS FERRAMENTAS (player_*)
   O Python manda 'player_comando' via _push; aqui a ação vira chamada
   ao objeto Player, que é quem realmente controla o áudio no iframe.
   ════════════════════════════════════════════════════════════════ */

async function playerComando(acao, dados) {
  try {
    switch (acao) {
      case 'identificacao_control': {
        if (dados.acao === 'alternar') Player.playPause();
        if (dados.acao === 'parar') Player.fechar();
        break;
      }
      case 'descoberta': {
        if (!/^[A-Za-z0-9_-]{11}$/.test(dados.video_id || '')) break;
        Player.playlist.push(dados);
        Player.tocar(Player.playlist.length - 1);
        break;
      }
      case 'tocar': {
        // A música já foi adicionada à playlist pelo Python (music_player).
        // Recarrega a playlist local e toca a mais nova.
        await Player.carregarPlaylist();
        const alvo = dados.video_id
          ? Player.playlist.findIndex(m => m.video_id === dados.video_id)
          : -1;
        Player.tocar(alvo >= 0 ? alvo : Player.playlist.length - 1);
        break;
      }
      case 'play_pause': Player.playPause(); break;
      case 'pausar':     Player.pausar(); break;
      case 'proxima':    Player.proxima({ manual: true }); break;
      case 'anterior':   Player.anterior(true); break;
      case 'volume':     Player.definirVolume(Number(dados.valor)); break;
      case 'loop':       Player.alternarLoop(); break;
      case 'aleatorio':  Player.alternarShuffle(); break;
      default: console.warn('[emily] player_comando desconhecido:', acao);
    }
  } catch (e) {
    console.error('[emily] playerComando falhou:', e);
  }
}

async function iniciar() {
  ligarTudo();
  ESTADO.vozTexto = Boolean(await tenta('voz_texto_estado'));
  const btnVozTexto = $('#btn-voz-texto');
  btnVozTexto?.classList.toggle('ativo', ESTADO.vozTexto);
  btnVozTexto?.setAttribute('aria-pressed', String(ESTADO.vozTexto));
  if (btnVozTexto) btnVozTexto.title = ESTADO.vozTexto
    ? 'Narração das respostas digitadas ligada' : 'Narrar respostas das mensagens digitadas';
  const demo = await tenta('estado_demo') || { ativo: false };
  aplicarModoDemo(demo);
  if (window.EmilyEditor) await window.EmilyEditor.initialize();
  aplicarEstadoAgenteUI(await tenta('agente_ui_estado') || {});
  ESTADO.tema = aplicarTema(await tenta('tema_estado') || 'padrao');
  const ajustesApp = await tenta('app_ajustes_estado');
  if (ajustesApp?.ok) { ESTADO.app = ajustesApp; aplicarAjustesApp(); }
  irPara('inicio', { forcar: true });
  document.body.classList.remove('carregando');
  window.addEventListener('focus', sincronizarTurnoAtivo);
  document.addEventListener('visibilitychange', sincronizarTurnoAtivo);
  void sincronizarTurnoAtivo();

  const perfil = await tenta('perfil') || {};
  $('#perfil-nome').textContent = perfil.nome || 'Vitor';
  // O retrato da Emily vai pro chat e pro hero; a foto do usuário fica só
  // no canto da sidebar (perfil-av). Uma não contamina a outra.
  if (perfil.avatar) {
    _avatarEmily = perfil.avatar;
    const h = $('#hero-img'); if (h) h.src = perfil.avatar;
  }
  if (perfil.avatar_usuario) {
    $('#perfil-av').innerHTML = `<img src="${perfil.avatar_usuario}" alt="">`;
  } else {
    $('#perfil-av').textContent = (perfil.nome || 'V')[0].toUpperCase();
  }

  await recarregarConversas();
  carregarSeletores();
  // Restaura volume/loop/shuffle e a música pausada do boot anterior.
  Player.restaurar();
  $('#entrada')?.focus();

  // Relógio e medidores da tela de configurações, só quando ela está aberta.
  setInterval(async () => {
    if (ESTADO.tela !== 'config') return;
    const s = await tenta('sistema');
    if (!s) return;
    const cpu = $('#med-cpu'), ram = $('#med-ram'), hora = $('#med-hora');
    if (cpu) cpu.textContent = Math.round(s.cpu || 0) + '%';
    if (ram) ram.textContent = Math.round(s.ram || 0) + '%';
    if (hora) hora.textContent = s.hora || '--:--';
    const barras = $$('.barra-med i');
    if (barras[0]) barras[0].style.width = Math.max(2, s.cpu || 0) + '%';
    if (barras[1]) barras[1].style.width = Math.max(2, s.ram || 0) + '%';
  }, 3000);

  // Push é o caminho normal. Esta leitura leve recupera estado depois de reload,
  // suspensão da WebView ou algum evento perdido sem criar tráfego durante passos.
  setInterval(async () => {
    if (document.hidden) return;
    const estado = await tenta('agente_ui_estado');
    if (estado) aplicarEstadoAgenteUI(estado);
  }, 2500);

  // Só depois da janela montada e do perfil/conversas carregados.
  checarAtualizacaoAoAbrir();
}

if (document.readyState !== 'loading') iniciar();
else document.addEventListener('DOMContentLoaded', iniciar);











/* ════════════════════════════════════════════════════════════════
   MUSIC PLAYER
   Áudio via iframe embedado do YouTube (API IFrame oficial). O Python
   só fornece playlist e busca; o estado de reprodução vive aqui.
   ════════════════════════════════════════════════════════════════ */

const Player = {
  playlist: [],
  indice: -1,
  tocando: false,
  // loop: 0 = desligado · 1 = repete a playlist · 2 = repete a música atual
  loop: 1,
  shuffle: false,
  player: null,       // objeto YT.Player
  pronto: false,
  _historico: [],
  // Fila do shuffle: ordem embaralhada que se percorre até o fim antes de
  // reembaralhar. Garante que não repita música até passar a playlist toda.
  _filaShuffle: [],
  _posShuffle: -1,
  _timer: null,       // intervalo que atualiza seek/tempo
  _duracao: 0,
  _buscando: false,   // true enquanto o usuário arrasta o seek (não atualiza)
  _playlistAtivaSalva: 'default',
  _faixaAtual: null,
  _filaFavoritas: false,
  _videoEsperado: null,
  _minimizada: false,
  _mutado: false,
  _falhasTentadas: new Set(),
  _faixaConfirmada: false,
  _ignorarEventos: false,
  _trocaEm: 0,

  async carregarPlaylist() {
    const videoAtual = this._faixaAtual?.video_id || this._videoEsperado;
    this._filaFavoritas = false;
    const geral = await carregarGeral();
    this._playlistAtivaSalva = geral.ativa || 'default';
    this.playlist = (geral.playlists[this._playlistAtivaSalva]?.musicas) || [];
    this.indice = videoAtual
      ? this.playlist.findIndex(m => m.video_id === videoAtual)
      : Math.min(this.indice, this.playlist.length - 1);
    if (videoAtual && this.indice < 0) this._historico = [];
    if (!this.playlist.length) this.indice = -1;
    if (this.shuffle) this._embaralhar();
  },

  // Restaura volume, loop, shuffle e a música/posição salvas do boot anterior.
  async restaurar() {
    const est = await tenta('player_estado');
    await window.EmilyMusic?.pollOffline();
    if (!est) return;
    if (typeof est.volume === 'number') {
      const s = $('#player-vol');
      if (s) s.value = est.volume;
      this.definirVolume(est.volume, { persistir: false });
    }
    if (typeof est.loop === 'number') this.loop = est.loop;
    if (typeof est.shuffle === 'boolean') this.shuffle = est.shuffle;
    if (est.playlist) this._playlistAtivaSalva = est.playlist;
    this._pintaControles();

    // Se tinha uma música tocando antes, carrega o player pausado nela, no
    // exato segundo salvo (o onReady do _criarPlayer trata o _resumoRestaurado).
    if (est.video_id && est.posicao >= 0) {
      const g = await carregarGeral();
      if (g && g.playlists) {
        const alvo = (g.playlists[est.playlist] || g.playlists['default'] || {}).musicas || [];
        const idx = alvo.findIndex(m => m.video_id === est.video_id);
        if (idx >= 0) {
          this.playlist = alvo;
          this.indice = idx;
           this._faixaAtual = alvo[idx];
           this._videoEsperado = est.video_id;
          _playlistsGeral.ativa = est.playlist || 'default';
          this._resumoRestaurado = { video_id: est.video_id, posicao: est.posicao };
          this._pintaBarra();
          // Sobe o iframe (que estava ocioso) pra posicionar a música salva.
          if(window.EmilyMusicAudio?.restaurarLocal(est.video_id,est.posicao))return;
          this._carregarIframe();
        }
      }
    }
  },

  // Retoma o volume do slider — o bug antigo era hardcode 100 aqui, que
  // ignorava o volume escolhido a cada troca de música.
  _volumeAtual() {
    const s = $('#player-vol');
    return s ? Number(s.value) || 0 : 100;
  },

  _carregarIframe() {
    if (this.pronto || this._carregando) return;
    this._carregando = true;
    if (window.YT && YT.Player) {
      // API já carregada (reload, segunda chamada): cria direto, sem recarregar.
      this._criarPlayer();
      return;
    }
    const tag = document.createElement('script');
    tag.src = 'https://www.youtube.com/iframe_api';
    document.head.appendChild(tag);
    window.onYouTubeIframeAPIReady = () => this._criarPlayer();
  },

  _criarPlayer() {
    this.player = new YT.Player('yt-host', {
      height: '180', width: '320',
      playerVars: { autoplay: 1, controls: 0, playsinline: 1, rel: 0 },
      events: {
        onReady: () => {
          if(window.EmilyMusicAudio?.localActive){window.EmilyMusicAudio.ytReady=true;return;}
          this.pronto = true;
          this._carregando = false;
          try {
            this.player.setVolume(this._volumeAtual());
            if (this._mutado || this._volumeAtual() === 0) this.player.mute();
            else this.player.unMute();
          } catch {}
          // Restaura a música que tocava antes do boot: carrega, posiciona no
          // exato segundo salvo e fica PAUSADA (não sai tocando sozinha).
          if (this._resumoRestaurado) {
            const r = this._resumoRestaurado;
            this._resumoRestaurado = null;
            try {
              this.player.loadVideoById(r.video_id);
              this.player.pauseVideo();
              setTimeout(() => {
                try {
                  this.player.seekTo(r.posicao, true);
                  this.player.pauseVideo();
                } catch {}
              }, 350);
              this.tocando = false;
              this._pintaControles();
            } catch {}
          }
          if (this._fila) { const f = this._fila; this._fila = null; f(); }
        },
        onStateChange: (e) => {
          // Reafirma audível ao entrar em playing/buffering.
          if (e.data === 1 || e.data === 3) {
            try {
              this.player.setVolume(this._volumeAtual());
              if (this._mutado || this._volumeAtual() === 0) this.player.mute();
              else if (this.player.isMuted()) this.player.unMute();
            } catch {}
          }
          this._estado(e.data);
        },
        onError: (e) => {
          if (this._ignorarEventos || window.EmilyMusicAudio?.localActive) return;
          console.warn('[PLAYER] erro do YouTube:', e.data);
          const video = this._videoCarregado();
          if (video && this._videoEsperado && video !== this._videoEsperado) return;
          this._marcarEstadoVisual('erro');
          this.proxima({ erro: true });
        },
      },
    });
  },

  // Toca com som garantido: unmute + volume do slider + play, na ordem.
  _darPlay() {
    try {
      this.player.unMute();
      this.player.setVolume(this._volumeAtual());
      this.player.playVideo();
    } catch {}
  },

  _videoCarregado() {
    try { return this.player?.getVideoData?.().video_id || ''; } catch { return ''; }
  },

  _estado(estado) {
    if (this._ignorarEventos) return;
    // 1 = tocando, 2 = pausado, 0 = terminou, 3 = buffering, 5 = parado (cued)
    const carregado = this._videoCarregado();
    // A API pode entregar ENDED/PAUSED da faixa antiga depois de loadVideoById.
    // Sem validar o id, esse callback tardio avançava duas músicas de uma vez.
    if (carregado && this._videoEsperado && carregado !== this._videoEsperado) return;
    if (estado === 0) {
      const desdeTroca = performance.now() - this._trocaEm;
      let terminouMesmo = false;
      try {
        const duracao = Number(this.player?.getDuration?.() || 0);
        const posicao = Number(this.player?.getCurrentTime?.() || 0);
        terminouMesmo = duracao > 0 && posicao >= duracao - Math.max(1.25, duracao * .01);
      } catch {}
      // Alguns embeds zeram a duração logo após ENDED. Nesse caso a faixa
      // confirmada + janela temporal é o fallback; posição conhecida vence.
      if (this._faixaConfirmada && (terminouMesmo || (this._duracao <= 0 && desdeTroca > 900))) {
        this.proxima({ natural: true });
      }
      return;
    }
    // Buffering (3) conta como "tocando" pro ícone: não faz sentido o botão
    // mostrar play enquanto a música está carregando pra tocar.
    this.tocando = estado === 1 || estado === 3;
    if (estado === 1) {
      this._faixaConfirmada = true;
      this._falhasTentadas.clear();
      this._iniciarTimer();
      this._marcarEstadoVisual('tocando');
    } else if (estado === 2 || estado === 3 || estado === 5) {
      this._pararTimer();
      this._marcarEstadoVisual(estado === 3 ? 'carregando' : 'pausado');
      if (estado === 2) this._persistir();
    }
    this._pintaControles();
    this._atualizarMediaSession();
  },

  // ── Seek bar / tempo ──────────────────────────────────────────
  _fmt(t) {
    if (!isFinite(t) || t < 0) t = 0;
    const m = Math.floor(t / 60), s = Math.floor(t % 60);
    return `${m}:${String(s).padStart(2, '0')}`;
  },
  _atualizarTempo() {
    if (!this.player || !this.pronto || this.indice < 0) return;
    try {
      const dur = this.player.getDuration();
      const cur = this.player.getCurrentTime();
      if (dur > 0 && isFinite(dur)) {
        this._duracao = dur;
        const seek = $('#player-seek');
        if (seek && !this._buscando) {
          const pct = Math.min(100, (cur / dur) * 100);
          seek.value = pct;
          seek.style.setProperty('--seek', pct + '%');
        }
        const tCur = $('#player-time-cur');
        if (tCur) tCur.textContent = this._fmt(cur);
        const tDur = $('#player-time-dur');
        if (tDur) tDur.textContent = this._fmt(dur);
      }
    } catch {}
  },
  _iniciarTimer() {
    this._pararTimer();
    this._timer = setInterval(() => this._atualizarTempo(), 500);
    this._atualizarTempo();
  },
  _pararTimer() {
    if (this._timer) { clearInterval(this._timer); this._timer = null; }
  },

  // ── Shuffle: fila embaralhada de verdade ──────────────────────
  _embaralhar() {
    const fila = this.playlist.map((_, i) => i).filter(i => i !== this.indice);
    for (let i = fila.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [fila[i], fila[j]] = [fila[j], fila[i]];
    }
    this._filaShuffle = fila;
    this._posShuffle = -1;
  },
  _proximoShuffle() {
    if (this.playlist.length === 1) return 0;
    if (!this._filaShuffle.length) this._embaralhar();
    this._posShuffle += 1;
    if (this._posShuffle >= this._filaShuffle.length) {
      // Acabou a fila: reembaralha sem repetir a última faixa na emenda.
      const atual = this._filaShuffle[this._filaShuffle.length - 1];
      this._embaralhar();
      if (this._filaShuffle.length > 1 && this._filaShuffle[0] === atual) {
        [this._filaShuffle[0], this._filaShuffle[1]] = [this._filaShuffle[1], this._filaShuffle[0]];
      }
      this._posShuffle = 0;
    }
    return this._filaShuffle[this._posShuffle];
  },

  _zerarSeek() {
    const seek = $('#player-seek');
    if (seek) { seek.value = 0; seek.style.setProperty('--seek', '0%'); }
    const tCur = $('#player-time-cur');
    if (tCur) tCur.textContent = '0:00';
    const tDur = $('#player-time-dur');
    if (tDur) tDur.textContent = '0:00';
    this._duracao = 0;
  },

  tocar(indice, { registrarHistorico = true } = {}) {
    if (!this.playlist.length) return;
    if (indice == null) {
      indice = this.shuffle ? this._proximoShuffle() : 0;
    }
    indice = ((indice % this.playlist.length) + this.playlist.length) % this.playlist.length;
    if (registrarHistorico && this.indice >= 0 && this.indice !== indice) {
      this._historico.push(this.indice);
      if (this._historico.length > 100) this._historico.shift();
    }
    this.indice = indice;
    const m = this.playlist[this.indice];
    if (!m?.video_id) return;
    this._faixaAtual = m;
    if(m.origem)this._playlistAtivaSalva=m.origem;
    this._videoEsperado = m.video_id;
    this._faixaConfirmada = false;
    this._ignorarEventos = false;
    this._trocaEm = performance.now();
    this._carregarIframe();
    const iniciar = () => {
      // A fila de inicialização pode ter sido substituída antes da API ficar
      // pronta. Só a seleção mais recente tem autorização pra tocar.
      if (this._videoEsperado !== m.video_id) return;
      this.player.loadVideoById(m.video_id);
      this.player.setVolume(this._volumeAtual());
      if (this._mutado || this._volumeAtual() === 0) this.player.mute();
      else this.player.unMute();
      this.player.playVideo();
      this.tocando = true;
      this._zerarSeek();
      this._pintaBarra();
      this._pintaControles();
      this._pintaModal();
      this._marcarEstadoVisual('carregando');
      this._atualizarMediaSession();
      this._persistir();
    };
    if (this.pronto) iniciar();
    else this._fila = iniciar;
  },

  _repetirAtual() {
    // Preserva a fonte e o buffer: loadVideoById/audio.load descartam a
    // reprodução anterior e podem exigir outra requisição de mídia.
    const id = this.playlist[this.indice]?.video_id;
    if (!id) return;
    try {
      if (!this.pronto || !this.player || this._ignorarEventos ||
          this.player.getVideoData?.().video_id !== id) {
        this.tocar(this.indice, { registrarHistorico: false });
        return;
      }
      this._faixaConfirmada = false;
      this._trocaEm = performance.now();
      this.player.seekTo(0, true);
      this.player.playVideo();
      this.tocando = true;
      this._iniciarTimer();
      this._pintaControles();
      this._marcarEstadoVisual('tocando');
      this._atualizarMediaSession();
      this._persistir();
    } catch {
      this.tocar(this.indice, { registrarHistorico: false });
    }
  },

  proxima({ manual = false, natural = false, erro = false } = {}) {
    if (!this.playlist.length) return;
    this._pararTimer();
    if (natural && !erro && (this.loop === 2 || this.loop === 1 && this.playlist.length === 1)) {
      this._repetirAtual();
      return;
    }
    if (erro && this._videoEsperado) {
      this._falhasTentadas.add(this._videoEsperado);
      if (this._falhasTentadas.size >= this.playlist.length) {
        this.pausar();
        this._marcarEstadoVisual('erro');
        toast('Nenhuma faixa desta playlist pôde ser reproduzida', 'erro');
        return;
      }
    }
    let i;
    if (this.shuffle) {
      i = this._proximoShuffle();
    } else {
      i = this.indice + 1;
      if (i >= this.playlist.length) {
        if (natural && this.loop === 0 && !erro) { this.pausar(); return; }
        i = 0;
      }
    }
    this.tocar(i);
  },

  anterior(forcarFaixa = false) {
    if (!this.playlist.length) return;
    // Com mais de 3s, "anterior" reinicia a faixa — comportamento esperado
    // de players reais. Um segundo clique volta de fato no histórico.
    try {
      if (!forcarFaixa && (this.player?.getCurrentTime?.() || 0) > 3) {
        this.player.seekTo(0, true);
        return;
      }
    } catch {}
    if (this._historico.length) {
      return this.tocar(this._historico.pop(), { registrarHistorico: false });
    }
    this.tocar((this.indice - 1 + this.playlist.length) % this.playlist.length,
      { registrarHistorico: false });
  },

  playPause() {
    if (!this.player || !this.pronto || this.indice < 0) return;
    this.tocando ? this.player.pauseVideo() : this.player.playVideo();
  },

  pausar() {
    this._pararTimer();
    try { this.player && this.player.pauseVideo(); } catch {}
    this.tocando = false;
    this._marcarEstadoVisual('pausado');
    this._pintaControles();
    this._atualizarMediaSession();
  },

  alternarLoop() {
    // 0 → 1 (playlist) → 2 (música única) → 0
    this.loop = (this.loop + 1) % 3;
    this._pintaControles();
    this._persistir();
  },
  alternarShuffle() {
    this.shuffle = !this.shuffle;
    if (this.shuffle) this._embaralhar();
    this._pintaControles();
    this._persistir();
  },

  _marcarEstadoVisual(estado) {
    const barra = $('#player-barra');
    if (barra) barra.dataset.estado = estado;
    const sub = $('#player-sub');
    if (!sub) return;
    const base = this.playlist.length
      ? `${this.indice + 1} de ${this.playlist.length} · ${this._playlistAtivaSalva === 'default' ? 'Minha seleção' : this._playlistAtivaSalva === '__avulsa__' ? 'Reprodução avulsa' : this._playlistAtivaSalva}`
      : 'Emily Music';
    sub.textContent = estado === 'carregando' ? `Carregando · ${base}`
      : estado === 'erro' ? `Não foi possível tocar · ${base}`
        : estado === 'pausado' ? `Pausada · ${base}` : base;
  },

  _atualizarMediaSession() {
    if (!('mediaSession' in navigator)) return;
    const m = this._faixaAtual || this.playlist[this.indice];
    if (!m) return;
    try {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: m.titulo || 'Sem título', artist: 'Emily Music',
        album: this._playlistAtivaSalva || 'Playlist',
        artwork: m.thumb ? [{ src: m.thumb, sizes: '320x180' }] : [],
      });
      navigator.mediaSession.playbackState = this.tocando ? 'playing' : 'paused';
    } catch {}
  },

  // Persiste o estado atual no backend (volume, loop, shuffle, posição).
  _persistir() {
    const playlistNome = this._playlistAtivaSalva || _playlistsGeral.ativa || 'default';
    tenta('player_salvar_estado', {
      volume: this._mutado ? 0 : this._volumeAtual(),
      loop: this.loop,
      shuffle: this.shuffle,
      playlist: playlistNome,
      indice: this.indice,
      video_id: this.playlist[this.indice]?.video_id || null,
      posicao: this.player && this.pronto ? (this.player.getCurrentTime() || 0) : 0,
    });
  },

  fechar() {
    this._pararTimer();
    this._persistir();
    this._ignorarEventos = true;
    try { this.player && this.player.stopVideo(); } catch {}
    $('#player-barra').hidden = true;
    document.body.classList.remove('com-player');
    document.getElementById('player-resgate')?.remove();
    this._minimizada = false;
    this.tocando = false;
    this._pintaControles();
  },

  _pintaBarra() {
    const m = this.playlist[this.indice];
    if (!m) return;
    const capa = window.EmilyMusic?.offline.faixas[m.video_id]?.thumb || m.thumb;
    $('#player-thumb').src = capa;
    $('#player-thumb').alt = `Capa de ${m.titulo}`;
    const ambiente = $('#player-ambiente');
    if (ambiente) ambiente.src = capa;
    $('#player-titulo').textContent = m.titulo;
    this._marcarEstadoVisual(this.tocando ? 'tocando' : 'pausado');
    if (!this._minimizada) {
      $('#player-barra').hidden = false;
      document.body.classList.add('com-player');
      document.getElementById('player-resgate')?.remove();
    } else this._atualizarResgate();
  },

  _pintaControles() {
    const play = $('#player-play');
    if (!play) return;
    play.classList.toggle('tocando', this.tocando);
    play.classList.toggle('pausado', !this.tocando);
    play.setAttribute('aria-label', this.tocando ? 'Pausar' : 'Tocar');
    // Loop 3 estados: 0=off, 1=playlist (ativa+pontinho), 2=música (ativa+badge "1")
    const btnLoop = $('#player-loop');
    const badge = $('#loop-badge');
    if (this.loop === 0) {
      btnLoop.classList.remove('ativa');
      btnLoop.setAttribute('aria-pressed', 'false');
      btnLoop.title = 'Sem repetir';
      if (badge) badge.hidden = true;
    } else if (this.loop === 1) {
      btnLoop.classList.add('ativa');
      btnLoop.setAttribute('aria-pressed', 'true');
      btnLoop.title = 'Repetir playlist';
      if (badge) badge.hidden = true;
    } else {
      btnLoop.classList.add('ativa');
      btnLoop.setAttribute('aria-pressed', 'true');
      btnLoop.title = 'Repetir esta música';
      if (badge) badge.hidden = false;
    }
    // Shuffle on/off
    const btnShuf = $('#player-shuffle');
    btnShuf.classList.toggle('ativa', this.shuffle);
    btnShuf.setAttribute('aria-pressed', String(this.shuffle));
    btnShuf.title = this.shuffle ? 'Aleatório ligado' : 'Aleatório';
  },

  definirVolume(valor, { persistir = true } = {}) {
    try {
      valor = Math.max(0, Math.min(100, Math.round(Number(valor) || 0)));
      if (this.player && this.pronto) {
        this.player.setVolume(valor);
        if (valor > 0) { this.player.unMute(); this._mutado = false; }
        if (valor === 0) { this.player.mute(); this._mutado = true; }
      }
      const alto = $('#vol-ico-alto'), mudo = $('#vol-ico-mudo');
      if (alto && mudo) { alto.hidden = valor === 0; mudo.hidden = valor !== 0; }
      const s = $('#player-vol');
      if (s) { s.value = valor; s.style.setProperty('--vol', valor + '%'); }
      this._mutado = valor === 0;
      const pct = $('#player-vol-pct');
      if (pct) pct.textContent = valor + '%';
      if (persistir) this._persistir();
    } catch {}
  },

  minimizar() {
    $('#player-barra').hidden = true;
    document.body.classList.remove('com-player');
    this._minimizada = true;
    this._atualizarResgate();
  },

  _atualizarResgate() {
    if (!this._minimizada || !this._faixaAtual) return;
    let resgate = document.getElementById('player-resgate');
    if (!resgate) {
      resgate = document.createElement('button');
      resgate.id = 'player-resgate';
      resgate.type = 'button';
      resgate.onclick = () => {
        this._minimizada = false;
        $('#player-barra').hidden = false;
        document.body.classList.add('com-player');
        resgate.remove();
      };
      document.body.appendChild(resgate);
    }
    const m = this._faixaAtual;
    resgate.title = `Expandir player · ${m.titulo}`;
    resgate.setAttribute('aria-label', resgate.title);
    resgate.innerHTML = `<img src="${esc(m.thumb)}" alt=""><span class="player-resgate-eq" aria-hidden="true"><i></i><i></i><i></i></span>`;
  },

  _pintaModal() {
    if ($('#modal-player').hidden) return;
    desenharPlaylist();
  },
};

// Dados do modal de playlists (carregados do backend)
let _playlistsGeral = { playlists: {}, ativa: 'default', favoritos: {} };
let _somenteFavoritas = false;

async function carregarGeral() {
  const g = await tenta('playlist_geral');
  if (g) _playlistsGeral = g;
  return _playlistsGeral;
}

function desenharSidebar() {
  if(window.EmilyMusic){window.EmilyMusic.sidebar();return;}
  const nav = $('#pl-sidebar-lista');
  if (!nav) return;
  nav.innerHTML = '';
  for (const nome of Object.keys(_playlistsGeral.playlists)) {
    const dados = _playlistsGeral.playlists[nome];
    const qtd = dados.quantidade || (dados.musicas || []).length;
    const foto = dados.foto || '';
    const item = document.createElement('button');
    item.className = 'pl-sb-item' + (nome === _playlistsGeral.ativa ? ' ativa' : '');
    // Foto/icone
    const fotoEl = document.createElement('span');
    fotoEl.className = 'pl-sb-foto';
    if (foto) fotoEl.innerHTML = `<img src="${esc(foto)}" alt="">`;
    else fotoEl.innerHTML = '<svg viewBox="0 0 24 24" style="width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.8"><path d="M21 19V5a2 2 0 00-2-2H5a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2z"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/></svg>';
    item.appendChild(fotoEl);
    // Nome
    const nomeEl = document.createElement('span');
    nomeEl.className = 'pl-sb-nome';
    nomeEl.textContent = nome;
    item.appendChild(nomeEl);
    // Quantidade
    const count = document.createElement('span');
    count.className = 'pl-sb-count';
    count.textContent = qtd;
    item.appendChild(count);
    // Ações (renomear, foto, excluir)
    const acoes = document.createElement('span');
    acoes.className = 'pl-sb-acoes';
      // Renomear
      const ren = document.createElement('button');
      ren.title = 'Renomear';
      ren.innerHTML = '<svg viewBox="0 0 24 24" style="width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.8" class="pbtn-mini"><path d="M17 3a2.85 2.85 0 114 4L7.5 20.5 2 22l1.5-5.5L17 3z"/></svg>';
      ren.onclick = (ev) => { ev.stopPropagation(); abrirModalPlaylist(nome, dados); };
      acoes.appendChild(ren);
      // Foto (câmera)
      const fotoBtn = document.createElement('button');
      fotoBtn.title = 'Foto';
      fotoBtn.innerHTML = '<svg viewBox="0 0 24 24" style="width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.8"><path d="M23 19a2 2 0 01-2 2H3a2 2 0 01-2-2V8a2 2 0 012-2h4l2-3h6l2 3h4a2 2 0 012 2z"/><circle cx="12" cy="13" r="4"/></svg>';
      fotoBtn.onclick = (ev) => { ev.stopPropagation(); abrirModalPlaylist(nome, dados); };
      acoes.appendChild(fotoBtn);
      // Excluir (só pra não-default — a padrão não se apaga)
      if (nome !== 'default') {
        const del = document.createElement('button');
        del.className = 'pl-sb-del';
        del.title = 'Apagar playlist';
        del.innerHTML = '<svg viewBox="0 0 24 24" style="width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.8"><path d="M3 6h18M8 6V4a2 2 0 012-2h4a2 2 0 012 2v2"/><path d="M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/></svg>';
        del.onclick = async (ev) => {
          ev.stopPropagation();
          if (!confirm(`Apagar a playlist "${nome}"?`)) return;
          const ok = await tenta('playlist_apagar', nome);
          if (ok) {
            _playlistsGeral.ativa = 'default';
            await carregarGeral();
            await Player.carregarPlaylist();
            desenharSidebar();
            desenharPlaylist();
          }
        };
        acoes.appendChild(del);
      }
      item.appendChild(acoes);
    item.onclick = async () => {
      const ok = await tenta('playlist_selecionar', nome);
      if (ok) {
        _playlistsGeral.ativa = nome;
        await Player.carregarPlaylist();
        desenharSidebar();
        desenharPlaylist();
      }
    };
    nav.appendChild(item);
  }
}

// ── Modal de criar/editar playlist ──────────────────────────────
let _editandoPlaylist = null;
function abrirModalPlaylist(nome, dados) {
  _editandoPlaylist = nome ? { nome, foto: dados?.foto || '' } : null;
  const overlay = $('#pl-modal-overlay');
  if (!overlay) return;
  overlay.hidden = false;
  const titulo = $('#pl-modal-titulo');
  titulo.textContent = nome ? 'Editar playlist' : 'Nova playlist';
  const input = $('#pl-modal-nome');
  input.readOnly = nome === 'default';
  input.value = nome === 'default' ? 'Minha seleção' : (nome || '');
  input.focus();
  input.select();
  const confirmar = $('#pl-modal-confirmar');
  confirmar.textContent = nome ? 'Salvar' : 'Criar';
  const fotoImg = $('#pl-modal-foto-img');
  if (dados?.foto) fotoImg.innerHTML = `<img src="${esc(dados.foto)}" alt="">`;
  else fotoImg.innerHTML = '<svg viewBox="0 0 24 24"><path d="M21 19V5a2 2 0 00-2-2H5a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2z"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/></svg>';
  const fotoInput = $('#pl-modal-foto-input');
  if (fotoInput) fotoInput.value = '';
  overlay.classList.remove('fechando');
  overlay.classList.add('abrindo');
  setTimeout(() => overlay.classList.remove('abrindo'), 50);
}

function fecharModalPlaylist() {
  const overlay = $('#pl-modal-overlay');
  if (!overlay) return;
  overlay.classList.add('fechando');
  setTimeout(() => {
    overlay.hidden = true;
    overlay.classList.remove('fechando');
    _editandoPlaylist = null;
  }, 200);
}

function desenharPlaylist() {
  if(window.EmilyMusic){window.EmilyMusic.render();return;}
  const lista = $('#pl-lista');
  if (!lista) return;
  lista.innerHTML = '';
  const info = $('#pl-info');
  const exibidas = Player.playlist
    .map((m, indice) => ({ m, indice }))
    .filter(({ m }) => !_somenteFavoritas || !!_playlistsGeral.favoritos?.[m.video_id]);
  if (info) info.innerHTML = `<strong>${esc(_playlistsGeral.ativa)}</strong><span>${exibidas.length} faixa${exibidas.length === 1 ? '' : 's'}${_somenteFavoritas ? ' favorita' + (exibidas.length === 1 ? '' : 's') : ''}</span>`;
  if (!exibidas.length) {
    lista.innerHTML = `<div class="pl-vazia">${svg(_somenteFavoritas ? ICO.cerebro : ICO.musica)}<strong>${_somenteFavoritas ? 'Nenhuma favorita aqui' : 'Sua playlist está vazia'}</strong><span>${_somenteFavoritas ? 'Marque o coração de uma faixa para ela aparecer aqui.' : 'Busque uma música acima para começar.'}</span></div>`;
    return;
  }
  exibidas.forEach(({ m, indice: i }, posicao) => {
    const div = document.createElement('div');
    const atual = i === Player.indice;
    div.className = 'pl-item' + (atual ? ' tocando' : '');
    const marca = atual
      ? '<span class="pl-eq"><i></i><i></i><i></i></span>'
      : `<small>${posicao + 1}</small>`;
    div.innerHTML =
      `<img src="${esc(m.thumb)}" alt="">` +
      `<div class="pl-item-txt"><strong>${esc(m.titulo)}</strong>${marca}</div>`;
    div.onclick = () => { Player.tocar(i); };

    // Coração de favorito
    const fav = document.createElement('button');
    const ehFav = !!(_playlistsGeral.favoritos && _playlistsGeral.favoritos[m.video_id]);
    fav.className = 'pl-item-fav' + (ehFav ? ' ativo' : '');
    fav.title = ehFav ? 'Desfavoritar' : 'Favoritar';
    fav.innerHTML = '<svg viewBox="0 0 24 24"><path d="M12 21s-6.7-4.35-9.33-8.11C.9 10.2 1.9 6.5 4.9 5.3a5 5 0 017.1 1.9 5 5 0 017.1-1.9c3 1.2 4 4.9 2.23 7.59C18.7 16.65 12 21 12 21z"/></svg>';
    fav.onclick = async (ev) => {
      ev.stopPropagation();
      const novo = !ehFav;
      await tenta('playlist_favoritar', m.video_id, novo);
      if (_playlistsGeral.favoritos) {
        if (novo) _playlistsGeral.favoritos[m.video_id] = true;
        else delete _playlistsGeral.favoritos[m.video_id];
      }
      desenharPlaylist();
    };
    div.appendChild(fav);

    const del = document.createElement('button');
    del.className = 'icone-btn mini pl-item-del';
    del.title = 'Remover da playlist';
    del.innerHTML = '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>';
    del.onclick = async (ev) => {
      ev.stopPropagation();
      await tenta('playlist_remover', m.video_id);
      await carregarGeral();
      await Player.carregarPlaylist();
      desenharSidebar();
      desenharPlaylist();
    };
    div.appendChild(del);
    lista.appendChild(div);
  });
}

// ── Busca com prévia (resultados antes de adicionar) ────────────
let _debounceBusca = null;
async function buscarPreview(q) {
  if(window.EmilyMusic){return window.EmilyMusic.search(q);}
  const preview = $('#pl-preview');
  if (!preview) return;
  if (!q) { preview.hidden = true; preview.innerHTML = ''; return; }
  const erro = $('#pl-erro');
  if (erro) erro.hidden = true;
  preview.hidden = false;
  preview.innerHTML = '<p class="pl-prev-titulo">Buscando…</p>';
  const r = await tenta('playlist_buscar_preview', q);
  if (!r || r.erro) {
    preview.innerHTML = `<p class="pl-prev-titulo">${esc(r && r.erro ? r.erro : 'Sem resultados')}</p>`;
    return;
  }
  const res = r.resultados || [];
  preview.innerHTML = `<p class="pl-prev-titulo">${res.length} resultado${res.length > 1 ? 's' : ''} — clique pra adicionar</p>`;
  res.forEach(m => {
    const div = document.createElement('div');
    div.className = 'pl-prev-item';
    div.innerHTML =
      `<img src="${esc(m.thumb)}" alt="">` +
      `<div class="pl-prev-item-txt"><strong>${esc(m.titulo)}</strong></div>` +
      '<button class="pl-prev-add" title="Adicionar"><svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg></button>';
    div.onclick = async () => {
      await tenta('playlist_adicionar', m.video_id, m.titulo, m.thumb);
      await carregarGeral();
      await Player.carregarPlaylist();
      desenharSidebar();
      desenharPlaylist();
      preview.hidden = true;
      preview.innerHTML = '';
    };
    preview.appendChild(div);
  });
}

function ligarPlayer() {
  // Instancia o modal de criar/editar playlist (template único, fora do palco)
  const tplModal = $('#tpl-modal-playlist');
  if (tplModal && !$('#pl-modal-overlay')) {
    document.body.appendChild(tplModal.content.cloneNode(true));
  }
  // Preenchimento do slider no boot (gradiente via CSS var --vol).
  const volSlider = $('#player-vol');
  if (volSlider) {
    volSlider.style.setProperty('--vol', volSlider.value + '%');
    const pct = $('#player-vol-pct');
    if (pct) pct.textContent = volSlider.value + '%';
  }
  const seekInit = $('#player-seek');
  if (seekInit) seekInit.style.setProperty('--seek', '0%');
  $('#btn-music').onclick = async () => {
    await carregarGeral();
    await Player.carregarPlaylist();
    $('#modal-player').hidden = false;
    desenharSidebar();
    desenharPlaylist();
    $('#pl-query').focus();
  };

  $('#pl-tocar-tudo').onclick = () => {
    const primeiro = Player.playlist.findIndex(m =>
      !_somenteFavoritas || !!_playlistsGeral.favoritos?.[m.video_id]);
    if (primeiro >= 0) Player.tocar(primeiro);
  };
  $('#pl-filtro-fav').onclick = (e) => {
    _somenteFavoritas = !_somenteFavoritas;
    e.currentTarget.classList.toggle('ativo', _somenteFavoritas);
    e.currentTarget.setAttribute('aria-pressed', String(_somenteFavoritas));
    desenharPlaylist();
  };

  $('#modal-player-fechar').onclick = () => { $('#modal-player').hidden = true; };
  $('#modal-player').onclick = (e) => {
    if (e.target.id === 'modal-player') $('#modal-player').hidden = true;
  };

  // Nova playlist — abre o modal bonito
  $('#pl-nova').onclick = () => abrirModalPlaylist('', {});

  // ── Modal de criar/editar playlist ──────────────────────────────
  // Foto: clique abre o seletor de arquivos
  const fotoModal = $('#pl-modal-foto');
  const fotoInput = $('#pl-modal-foto-input');
  if (fotoModal && fotoInput) {
    fotoModal.onclick = () => fotoInput.click();
    fotoInput.onchange = () => {
      const file = fotoInput.files && fotoInput.files[0];
      if (!file) return;
      if(!file.type.startsWith('image/') || file.size>5*1024*1024){toast('Escolha uma imagem de até 5 MB','erro');return;}
      const reader = new FileReader();
      reader.onload = (e) => {
        const dataUri = e.target.result;
        const img = $('#pl-modal-foto-img');
        if (img) img.innerHTML = `<img src="${dataUri}" alt="">`;
      };
      reader.readAsDataURL(file);
    };
  }
  // Fechar
  const fecharModal = () => fecharModalPlaylist();
  for (const el of $$('.pl-modal-fechar, #pl-modal-cancelar')) {
    if (el) el.onclick = fecharModal;
  }
  // Confirmar (criar ou salvar)
  $('#pl-modal-confirmar').onclick = async () => {
    const input = $('#pl-modal-nome');
    const nome = _editandoPlaylist?.nome === 'default' ? 'default' : (input.value || '').trim();
    if (!nome) return;
    // Pega a foto do data-uri que foi carregada
    const fotoImg = $('#pl-modal-foto-img');
    let foto = '';
    const img = fotoImg && fotoImg.querySelector('img');
    if (img) foto = img.src;
    if (_editandoPlaylist) {
      // Editar: renomear se mudou
      if (nome !== _editandoPlaylist.nome) {
        const r = await tenta('playlist_renomear', _editandoPlaylist.nome, nome);
        if (!r || r.erro) { alert(r?.erro || 'Não foi possível salvar. Tente novamente.'); return; }
      }
      // Foto se mudou
      if (foto !== _editandoPlaylist.foto) {
        await tenta('playlist_foto', nome, foto);
      }
    } else {
      // Criar nova
      const r = await tenta('playlist_criar', nome, foto);
      if (!r || r.erro) { alert(r?.erro || 'Não foi possível salvar. Tente novamente.'); return; }
    }
    if(window.EmilyMusic){
      if(_editandoPlaylist){if(Player._playlistAtivaSalva===_editandoPlaylist.nome)Player._playlistAtivaSalva=nome;for(const m of Player.playlist){if(m.origem===_editandoPlaylist.nome)m.origem=nome;}}
      window.EmilyMusic.view=nome;
      fecharModal();
      await window.EmilyMusic.refresh();
      window.EmilyMusic.go('playlist');
      return;
    }
    fecharModal();
    await carregarGeral();
    await Player.carregarPlaylist();
    desenharSidebar();
    desenharPlaylist();
  };
  // Enter no input confirma
  $('#pl-modal-nome').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') $('#pl-modal-confirmar').click();
  });

  // Busca com prévia — o Enter busca, não adiciona direto.
  $('#pl-form').onsubmit = async (e) => {
    e.preventDefault();
    clearTimeout(_debounceBusca);
    const q = $('#pl-query').value.trim();
    if (!q) return;
    buscarPreview(q);
  };
  // Prévia enquanto digita (debounce pra não bater no YouTube a cada tecla).
  $('#pl-query').addEventListener('input', (e) => {
    const q = e.target.value.trim();
    if (_debounceBusca) clearTimeout(_debounceBusca);
    if (!q) {
      if(window.EmilyMusic){window.EmilyMusic.searchSerial++;window.EmilyMusic.go('inicio');}
      const preview = $('#pl-preview');
      if (preview) { preview.hidden = true; preview.innerHTML = ''; }
      return;
    }
    _debounceBusca = setTimeout(() => buscarPreview(q), 450);
  });

  // ── Seek bar ───────────────────────────────────────────────
  const seek = $('#player-seek');
  if (seek) {
    seek.addEventListener('input', () => {
      Player._buscando = true;
      const pct = Number(seek.value) || 0;
      seek.style.setProperty('--seek', pct + '%');
      if (Player._duracao > 0) {
        const tCur = $('#player-time-cur');
        if (tCur) tCur.textContent = Player._fmt(Player._duracao * pct / 100);
      }
    });
    seek.addEventListener('change', () => {
      Player._buscando = false;
      if (Player.player && Player.pronto) {
        const pct = Number(seek.value) || 0;
        const alvo = Player._duracao * pct / 100;
        try { Player.player.seekTo(alvo, true); } catch {}
      }
    });
  }

  $('#player-play').onclick = () => {
    // playVideo/pauseVideo direto aqui: o clique É o gesto que o Chromium
    // exige pra áudio — chamar via objeto indireto às vezes perde a janela
    // de ativação (medido: autoplay bloqueado sem isso).
    const p = Player.player;
    if (!p || !Player.pronto || Player.indice < 0) return;
    if (Player.tocando) { p.pauseVideo(); Player.tocando = false; }
    else {
      p.setVolume(Player._volumeAtual());
      if (Player._mutado) p.mute(); else p.unMute();
      p.playVideo(); Player.tocando = true;
    }
    Player._pintaControles();
  };
  $('#player-next').onclick = () => Player.proxima({ manual: true });
  $('#player-prev').onclick = () => Player.anterior();
  $('#player-loop').onclick = () => Player.alternarLoop();
  $('#player-shuffle').onclick = () => Player.alternarShuffle();
  $('#player-fechar').onclick = () => Player.fechar();
  $('#player-vol').oninput = (e) => Player.definirVolume(Number(e.target.value));
  $('#player-minimizar').onclick = () => Player.minimizar();
  $('#player-mute').onclick = () => {
    const slider = $('#player-vol');
    try {
      if (Player.player && Player.pronto) {
        if (Player.player.isMuted()) { Player.definirVolume(Number(slider.value) || 100); }
        else Player.player.mute();
        const mudo = Player.player.isMuted();
        Player._mutado = mudo;
        $('#vol-ico-alto').hidden = mudo;
        $('#vol-ico-mudo').hidden = !mudo;
        Player._persistir();
      } else {
        // sem player ainda: alterna só o ícone
        Player._mutado = !Player._mutado;
        const alto = $('#vol-ico-alto');
        alto.hidden = !alto.hidden;
        $('#vol-ico-mudo').hidden = !alto.hidden;
      }
    } catch {}
  };

  // Clique no bloco de faixa abre a biblioteca.
  $('#player-faixa').onclick = async () => {
    await Player.carregarPlaylist();
    $('#modal-player').hidden = false;
    desenharPlaylist();
  };

  window.EmilyMusic?.init();

  // Teclas de mídia e controles da tela bloqueada do Windows, quando a
  // WebView expõe Media Session.
  if ('mediaSession' in navigator) {
    const acoes = {
      play: () => Player.player?.playVideo?.(),
      pause: () => Player.pausar(),
      nexttrack: () => Player.proxima({ manual: true }),
      previoustrack: () => Player.anterior(true),
      seekto: d => { if (Number.isFinite(d.seekTime)) Player.player?.seekTo?.(d.seekTime, true); },
      seekforward: d => Player.player?.seekTo?.((Player.player?.getCurrentTime?.() || 0) + (d.seekOffset || 10), true),
      seekbackward: d => Player.player?.seekTo?.(Math.max(0, (Player.player?.getCurrentTime?.() || 0) - (d.seekOffset || 10)), true),
    };
    Object.entries(acoes).forEach(([nome, fn]) => {
      try { navigator.mediaSession.setActionHandler(nome, fn); } catch {}
    });
  }
}

// Liga junto com os outros botões no boot.
const _iniciarBase = typeof iniciar === 'function' ? iniciar : null;
document.addEventListener('DOMContentLoaded', () => {
  // ligarPlayer roda depois do boot principal; pequeno atraso garante DOM pronto.
  setTimeout(ligarPlayer, 50);
});

// Cotas são da conta, contexto é da requisição: nunca confundir as duas medidas.
window.EmilyUsage = (() => {
  let data = {}, pending = false;
  function acceptContext(c) {
    if(!c)return;
    const old=data.context;
    if(old && old.conversation_key===c.conversation_key && Number(old.updated_at)>Number(c.updated_at))return;
    data.context=c;
  }
  const panel=()=>document.getElementById('painel-uso-contexto');
  // 61800 -> "61,8k"; 1000000 -> "1M". Uma casa decimal só quando ajuda.
  const fmtTokens=n=>{
    n=Number(n);if(!Number.isFinite(n)||n<0)n=0;
    const f=v=>v.toLocaleString('pt-BR',{maximumFractionDigits:v>=100?0:1});
    if(n>=1e6)return f(n/1e6)+'M';
    if(n>=1e3)return f(n/1e3)+'k';
    return String(Math.round(n));
  };
  function render() {
    const button=document.getElementById('btn-uso-contexto'), root=panel(); if(!button||!root)return;
    const context=data.context || {}, usage=data.usage || {};
    // A posição do painel é atualizada após renderizar seu conteúdo.
    const percent=Number(context.percent);
    const valid=context.percent != null && Number.isFinite(percent);
    const clamped=valid ? Math.max(0,Math.min(100,percent)) : 0;
    button.style.setProperty('--contexto-progresso', String(clamped));
    button.setAttribute('aria-label',valid ? `Uso do contexto: aproximadamente ${percent.toFixed(1)}%` : 'Uso do contexto: aguardando medição');
    root.replaceChildren();
    // Cartão compacto: título à esquerda, "usado / janela (%)" à direita e a barra embaixo.
    const head=document.createElement('div');head.className='contexto-cab';
    const title=document.createElement('span');title.className='contexto-titulo';title.textContent='Janela de contexto';head.appendChild(title);
    const value=document.createElement('span');value.className='contexto-valor';
    const pct=valid ? (percent>0 && percent<1 ? '<1%' : `${Math.round(percent)}%`) : '';
    value.textContent=!valid ? 'Aguardando medição'
      : context.limit ? `${fmtTokens(context.used)} / ${fmtTokens(context.limit)} (${pct})` : pct;
    head.appendChild(value);root.appendChild(head);
    const track=document.createElement('div');track.className='contexto-barra';
    track.setAttribute('role','progressbar');track.setAttribute('aria-label','Janela de contexto');
    track.setAttribute('aria-valuemin','0');track.setAttribute('aria-valuemax','100');
    track.setAttribute('aria-valuenow',String(Math.round(clamped)));
    const fill=document.createElement('i');fill.style.width=clamped+'%';track.appendChild(fill);root.appendChild(track);
    if(!root.hidden){
      const rect=button.getBoundingClientRect();
      root.style.left=`${Math.max(8,Math.min(rect.left,innerWidth-root.offsetWidth-8))}px`;
      root.style.top=`${Math.max(8,rect.top-root.offsetHeight-10)}px`;
    }
  }
  async function refresh(){if(pending||document.hidden||!pontePronta())return;pending=true;const cid=ESTADO.atual;try{const result=await api('uso_contexto');if(result && cid===ESTADO.atual){acceptContext(result.context);data.usage=result.usage;render();}}catch(_){if(data.usage){data.usage.stale=true;render();}}finally{pending=false;}}
  function init(){const button=document.getElementById('btn-uso-contexto');if(!button||button.dataset.ready)return;button.dataset.ready='1';button.onclick=()=>{const p=panel();p.hidden=!p.hidden;button.setAttribute('aria-expanded',String(!p.hidden));render();refresh();};
    document.addEventListener('keydown',e=>{if(e.key==='Escape'&&panel()){panel().hidden=true;button.setAttribute('aria-expanded','false');}});
    document.addEventListener('click',e=>{if(panel()&&!panel().hidden&&!panel().contains(e.target)&&!button.contains(e.target)){panel().hidden=true;button.setAttribute('aria-expanded','false');}});
    refresh();setInterval(refresh,30000);
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
  return {setContext:c=>{acceptContext(c);render();},setUsage:u=>{data.usage=u;render();},refresh,render};
})();
