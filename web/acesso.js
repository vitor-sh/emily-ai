/* A senha existe somente no campo durante a verificação; nada vai ao storage. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  let api = null, ocupado = false;
  function mensagem(texto, tipo = '') {
    $('access-message').textContent = texto;
    $('access-message').className = `notice ${tipo}`;
    $('access-message').hidden = !texto;
  }
  function atualizar() {
    $('master-password').disabled = ocupado || !api;
    $('private-submit').disabled = ocupado || !api;
    $('guest-submit').disabled = ocupado || !api;
    $('private-submit').setAttribute('aria-busy', String(ocupado));
  }
  async function chamar(metodo, ...args) {
    if (!api || ocupado) return;
    ocupado = true; mensagem(''); atualizar();
    try { return await api[metodo](...args); }
    catch (_) { return {ok: false, mensagem: 'Não consegui abrir esse perfil. Tente novamente.'}; }
    finally { ocupado = false; $('master-password').value = ''; atualizar(); }
  }
  $('private-form').addEventListener('submit', async event => {
    event.preventDefault();
    const senha = $('master-password').value;
    if (!senha) { mensagem('Digite a senha mestra ou escolha continuar sem senha.', 'error'); return; }
    const resultado = await chamar('entrar_privado', senha);
    if (!resultado?.ok) { mensagem(resultado?.mensagem || 'Não consegui conferir a senha.', 'error'); $('master-password').focus(); }
  });
  $('guest-submit').addEventListener('click', async () => {
    const resultado = await chamar('entrar_visitante');
    if (!resultado?.ok) mensagem(resultado?.mensagem || 'Não consegui abrir esse perfil.', 'error');
  });
  async function conectar() {
    if (api || !window.pywebview?.api) return;
    api = window.pywebview.api;
    try {
      const estado = await api.estado();
      $('guest-submit').querySelector('span').textContent = estado.texto_visitante;
      if (!estado.privado_disponivel) $('private-form').hidden = true;
    } catch (_) { api = null; mensagem('Não consegui carregar os perfis. Feche e abra a Emily novamente.', 'error'); }
    atualizar();
  }
  window.addEventListener('pywebviewready', conectar);
  conectar(); atualizar();
  setTimeout(() => { if (!api) mensagem('Abra esta tela pelo aplicativo Emily.'); }, 8000);
})();
