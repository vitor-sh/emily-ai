import os
import pytest
from playwright.sync_api import expect, sync_playwright


@pytest.mark.skipif(not os.environ.get('EMILY_PREVIEW_URL'), reason='Requer prévia isolada')
@pytest.mark.parametrize('viewport', [(350, 420), (1250, 780)])
def test_cartao_pergunta_longa_e_resposta_no_chat(viewport):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport=dict(zip(('width', 'height'), viewport)))
        page.goto(os.environ['EMILY_PREVIEW_URL'], wait_until='networkidle')
        page.wait_for_function("window.Emily && window.pywebview?.api && !document.body.classList.contains('carregando')")
        page.evaluate('''() => {
          ESTADO.atual = 'origem'; irPara('chat', {forcar: true});
          window.respostas = [];
          window.pywebview.api.responder_pergunta_usuario = (...args) => {
            window.respostas.push(args); return true;
          };
          window.Emily.on('pergunta_usuario', {id:'teste', cid:'origem', tipo:'duvida',
            pergunta:'Qual abordagem você prefere?\\n\\n' + 'Contexto da tarefa com várias linhas. '.repeat(180),
            opcoes:['Preservar o histórico', 'Refazer a partir de uma cópia', 'Aderir ao padrão do projeto'],
            recomendar_primeira:true});
        }''')
        card = page.get_by_role('dialog', name='Preciso da sua resposta')
        expect(card).to_be_visible()
        corpo = card.locator('.pergunta-corpo')
        assert corpo.evaluate('e => e.scrollHeight > e.clientHeight')
        rect = card.bounding_box()
        assert rect['x'] >= 0 and rect['y'] >= 0
        assert rect['x'] + rect['width'] <= viewport[0] + 1
        assert rect['y'] + rect['height'] <= viewport[1] + 1
        expect(card.get_by_role('button', name='Enviar resposta')).to_be_in_viewport()
        expect(card.get_by_role('button', name='Preservar o histórico Recomendada')).to_have_count(1)
        card.locator('textarea').fill('Rascunho meu')
        card.get_by_role('button', name='Responder no chat', exact=True).click()
        expect(card).not_to_be_visible()
        atalho = page.get_by_role('button', name='Retomar pergunta', exact=False)
        page.evaluate("ESTADO.atual = 'outra'; irPara('chat', {forcar: true})")
        expect(atalho).to_contain_text('Voltar à conversa')
        assert not page.evaluate("!!perguntaNoComposer('chat')")
        atalho.click()
        expect(card.locator('textarea')).to_have_value('Rascunho meu')
        card.get_by_role('button', name='Responder no chat', exact=True).click()
        page.locator('#entrada').fill('Pode preservar o histórico')
        page.locator('#entrada').press('Enter')
        expect(atalho).not_to_be_visible()
        assert page.evaluate('window.respostas') == [['teste', 'Pode preservar o histórico', 'chat', 'origem']]
        browser.close()
