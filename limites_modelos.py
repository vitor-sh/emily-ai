"""Limites por rota/modelo; catálogo do provedor antes do valor documentado."""
import json
import os
import hashlib
import re
import threading
import time
from pathlib import Path

_CACHE={}
_LOCK=threading.RLock()
CACHE_ROOT=Path(os.getenv('EMILY_DATA_DIR',str(Path.home()/'.local/share/emily')))/'catalogos-modelos'

def catalogo(provider):
    import llm
    with _LOCK:
        obj=llm.PROVEDORES.get(provider)
        if obj is None:return {}
        identity=(id(obj),getattr(obj,'base_url',None))
        cached=_CACHE.get(provider)
        if cached and cached[2]==identity and time.time()-cached[0]<3600:return cached[1]
        ident=hashlib.sha256((provider+str(getattr(obj,'base_url',''))).encode()).hexdigest()
        path=CACHE_ROOT/(ident+'.json')
        if not cached:
            try:
                saved=json.loads(path.read_text())
                limits={k:v for k,v in saved['limits'].items() if isinstance(v,int) and 1024<=v<=10000000}
                cached=(saved['updated_at'],limits,identity)
                if time.time()-cached[0]<3600:
                    _CACHE[provider]=cached
                    return limits
            except (OSError,ValueError,KeyError,TypeError):pass
    try:
        client = obj._obter_cliente().with_options(timeout=8.0, max_retries=0)
        limits = {}
        for row in client.models.list().data:
            data = row.model_dump()
            value = (data.get('context_window') or data.get('context_length')
                     or data.get('max_input_tokens') or (data.get('top_provider') or {}).get('context_length'))
            if isinstance(value, int) and 1024 <= value <= 10000000:
                limits[data['id'].lower()] = value
        agora = time.time()
        with _LOCK:
            _CACHE[provider] = (agora, limits, identity)
            try:
                CACHE_ROOT.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix('.tmp')
                tmp.write_text(json.dumps({'updated_at': agora, 'limits': limits}))
                tmp.replace(path)
            except OSError:
                pass
        return limits
    except Exception:
        # Um erro tardio não substitui o resultado de uma consulta concorrente.
        with _LOCK:
            atual = _CACHE.get(provider)
            if atual and atual[2] == identity and time.time() - atual[0] < 300:
                return atual[1]
            anterior = cached[1] if cached and cached[2] == identity else {}
            _CACHE[provider] = (time.time() - 3300, anterior, identity)
            return anterior


def catalogo_em_cache(provider):
    """Último catálogo conhecido desta rota, sem acesso à rede."""
    try:
        import llm
        obj = llm.PROVEDORES.get(provider)
        if obj is None:
            return {}
        identity = (id(obj), getattr(obj, "base_url", None))
        with _LOCK:
            cached = _CACHE.get(provider)
            if cached and cached[2] == identity:
                return dict(cached[1])
        ident = hashlib.sha256((provider + str(getattr(obj, "base_url", ""))).encode()).hexdigest()
        saved = json.loads((CACHE_ROOT / (ident + ".json")).read_text())
        return {key: value for key, value in saved["limits"].items()
                if isinstance(value, int) and 1024 <= value <= 10000000}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def provedor(model, consultar=True):
    import llm
    mid=str(model or '').lower()
    for pid,cfg in llm.PROVEDORES_CONFIG.items():
        if mid in [m.lower() for m in cfg.modelos_csv] or mid==cfg.modelo_padrao.lower():return pid
    listar = catalogo if consultar else catalogo_em_cache
    for pid,cfg in llm.PROVEDORES_CONFIG.items():
        if cfg.tipo in ('anthropic','openai_anthropic') and mid in listar(pid):return pid
    return None

# Limites conferidos no catálogo Codex do OmniRoute local. O teto de saída
# dos três modelos sem este campo em /v1/models vem das fichas da OpenAI.
_MODELOS_CODEX = frozenset({
    'cx/gpt-6.2-astra', 'cx/gpt-6.2-sol', 'cx/gpt-6.1-terra', 'cx/gpt-6.1-sol',
    'cx/gpt-6-astra', 'cx/gpt-6-sol', 'cx/gpt-6-luna',
})


def saida_codex(modelo):
    return 128_000 if modelo.lower().replace("codex/", "cx/", 1) in _MODELOS_CODEX else None


def janela_documentada(modelo):
    import llm
    if saida_codex(modelo) and llm._modelo_codex_local(modelo):
        return 872_000
    return None


def resolve(model):
    model=str(model or '').lower()
    if model.startswith(('cx/', 'codex/')):
        import llm
        if llm._modelo_codex_local(model):
            modelos = catalogo_em_cache('openai')
            nome = model.partition('/')[2]
            value = modelos.get('cx/' + nome) or modelos.get('codex/' + nome)
            if value:
                return value, 'Catálogo Codex do OmniRoute local', True
        return 272000,'Catálogo Codex da assinatura (07/10/2026)',True
    if model == 'moonshotai/kimi-k3.1-pro':
        return 1048576,'Padrão documentado pela Moonshot AI no NVIDIA NIM',False
    try:
        import llm
        pid=provedor(model, consultar=False)
        if pid:
            value=catalogo_em_cache(pid).get(model)
            if value:return value,'Catálogo do provedor '+pid,True
    except (AttributeError,ImportError):pass
    mid=model.split('/')[-1].replace('.', '-')
    # Padrão documentado; não ativar a janela beta 1M dos modelos 4.5.
    if re.fullmatch(r'claude-(?:opus|sonnet|haiku|fable|mythos)-5(?:-\d+)*(?:-\d{8})?',mid) or re.fullmatch(r'claude-(?:opus|sonnet)-4-[6-9](?:-\d{8})?',mid):
        return 1000000,'Padrão documentado pela Anthropic; a rota pode impor limite menor',False
    if mid.startswith('claude-'):
        return 200000,'Padrão documentado da família Claude; a rota pode impor limite menor',False
    return 128000,'Orçamento conservador; limite do provedor não informado',False
