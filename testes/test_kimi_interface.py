"""Fluxo visual do Kimi incluído e troca pelo OmniRoute, sem segredo real."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from playwright.sync_api import sync_playwright
import emily_primeiro_inicio as inicio


def executar():
    raiz = Path(__file__).parents[1]
    class Assets(SimpleHTTPRequestHandler):
        def log_message(self, *_): pass
    http = ThreadingHTTPServer(('127.0.0.1',0), partial(Assets,directory=str(raiz/'web')))
    thread=Thread(target=http.serve_forever,daemon=True); thread.start()
    api = inicio.ApiPrimeiroInicio(raiz/'windows-build'/'teste-ui-kimi',
        request=lambda cfg, method, route, body=None: {'choices':[{'message':{'content':'oi'}}]} if method=='POST' else {'data':[{'id':inicio.KIMI_MODELO}]})
    capturas=raiz/'windows-build'/'capturas-kimi'; capturas.mkdir(parents=True,exist_ok=True)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True)
            page=browser.new_page(viewport={'width':1080,'height':900})
            errors=[]; page.on('pageerror',lambda e:errors.append(str(e)))
            page.expose_function('ponteTeste',lambda nome,args:getattr(api,nome)(*args))
            page.add_init_script("window.pywebview={api:new Proxy({}, {get:(_,n)=>(...a)=>window.ponteTeste(n,a)})}")
            page.goto(f'http://127.0.0.1:{http.server_port}/primeiro-inicio.html')
            page.locator('#name').fill('Pessoa de teste')
            page.locator('#next').click()
            page.locator('[data-provider="kimi"]').wait_for(state='visible')
            assert page.locator('[data-provider="kimi"]').get_attribute('aria-pressed')=='true'
            assert page.locator('#key-field').is_hidden() and page.locator('#base-field').is_hidden()
            assert page.locator('#model').input_value()==inicio.KIMI_MODELO
            assert page.locator('#model').get_attribute('readonly') is not None
            page.screenshot(path=str(capturas/'onboarding-kimi.png'),full_page=True,animations='disabled')
            page.locator('#test').click(); page.locator('#connection-message.ok').wait_for()
            page.locator('#next').click(); assert page.locator('#review-model').inner_text()=='Kimi K3.1 Pro'
            page.locator('#back').click(); page.locator('#back').click()
            assert 'não pede minha chave nem pagamento' in page.locator('#consent-text').inner_text()
            page.locator('#next').click()
            page.locator('[data-provider="omniroute"]').click()
            assert page.locator('#base-field').is_visible() and page.locator('#key-field').is_visible()
            assert 'pode cobrar' in page.locator('#consent-text').inner_text()
            page.locator('[data-provider="kimi"]').click()
            assert page.locator('#model').input_value()==inicio.KIMI_MODELO
            assert 'não pede minha chave nem pagamento' in page.locator('#consent-text').inner_text()
            page.locator('#test').click(); page.locator('#connection-message.ok').wait_for()
            page.locator('#next').click(); assert page.locator('#review-model').inner_text()=='Kimi K3.1 Pro'
            assert not errors, errors
            browser.close()
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True)
            page=browser.new_page(viewport={'width':1180,'height':850})
            estado={'disponivel':True,'nome':'Pessoa','provedor':'kimi','base':inicio.KIMI_BASE,
                    'modelo':inicio.KIMI_MODELO,'modelos':[inicio.KIMI_MODELO],'tem_chave':False,
                    'voz':{'ativa':False},'microfone':{'ativo':False},'discord':{'ativo':False}}
            ativo={'provedor':'kimi','modelo':inicio.KIMI_MODELO}
            def ponte(nome,args):
                if nome=='provedor_publico_estado':return estado
                if nome=='estado_modelo':return ativo
                if nome in {'listar_memoria','listar_pessoas_discord','tv_dispositivos','sugestoes'}:return []
                if nome=='volume_voz':return 1
                if nome=='sistema':return {'cpu':0,'ram':0}
                if nome=='definir_provedor_e_modelo':
                    ativo.update(provedor=args[0],modelo=inicio.KIMI_MODELO if args[0]=='kimi' else args[1])
                    return True
                if nome=='carregar_seletores':return True
                return {}
            page.expose_function('ponteTeste',ponte)
            page.add_init_script("window.pywebview={api:new Proxy({}, {get:(_,n)=>(...a)=>window.ponteTeste(n,a)})}")
            page.goto(f'http://127.0.0.1:{http.server_port}/index.html')
            page.wait_for_function('!!window.Emily && !!document.querySelector("#btn-config")')
            page.locator('#btn-config').click()
            page.locator('[data-cfg-abrir="provedor"]').wait_for(state='visible')
            page.locator('[data-cfg-abrir="provedor"]').click()
            page.locator('#cfg-kimi-usar').wait_for(state='visible')
            assert page.locator('#cfg-provedor-base').input_value()==''
            assert page.locator('#cfg-provedor-modelo').input_value()==''
            assert page.locator('#cfg-kimi-usar').is_disabled()
            page.screenshot(path=str(capturas/'configuracoes-kimi.png'),full_page=True,animations='disabled')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.locator('#cfg-provedor-base').fill('http://127.0.0.1:20128/v1')
            estado.update(provedor='omniroute',base='http://127.0.0.1:20128/v1',modelo='kr/claude-teste',modelos=['kr/claude-teste'],tem_chave=True)
            ativo.update(provedor='publico',modelo='kr/claude-teste')
            page.locator('#cfg-side-voltar').click()
            page.locator('#btn-config').click()
            page.locator('[data-cfg-abrir="provedor"]').wait_for(state='visible')
            page.locator('[data-cfg-abrir="provedor"]').click()
            page.locator('#cfg-kimi-usar').wait_for(state='visible')
            page.wait_for_function('!document.querySelector("#cfg-kimi-usar").disabled')
            assert page.locator('#cfg-provedor-base').input_value()=='http://127.0.0.1:20128/v1'
            assert page.locator('#cfg-provedor-modelo').input_value()=='kr/claude-teste'
            page.locator('#cfg-kimi-usar').click()
            page.locator('#cfg-kimi-usar').filter(has_text='em uso').wait_for()
            page.locator('#cfg-side-voltar').click()
            page.locator('#btn-config').click()
            page.locator('[data-cfg-abrir="provedor"]').wait_for(state='visible')
            page.locator('[data-cfg-abrir="provedor"]').click()
            assert page.locator('#cfg-kimi-usar').is_disabled()
            assert page.locator('#cfg-provedor-base').input_value()=='http://127.0.0.1:20128/v1'
            assert page.locator('#cfg-provedor-modelo').input_value()=='kr/claude-teste'
            assert not errors, errors
            browser.close()
    finally:
        http.shutdown();http.server_close();thread.join(timeout=2)

def test_fluxo_visual_kimi():
    executar()


if __name__=='__main__': executar()
