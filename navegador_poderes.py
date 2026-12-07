"""
navegador_poderes.py — recursos grandes da extensão que dependem do PC.

- seguranca_site: junta a análise da página (extensão) com certificado TLS e
  idade do domínio (RDAP) e devolve um veredito com os motivos.
- transcrever_midia: link (yt-dlp) ou arquivo local -> ffmpeg -> Whisper do Groq,
  em pedaços, sem limite prático de duração.
- gravar_audio_sistema: grava o que está tocando no PC (monitor do PipeWire/Pulse)
  e transcreve. É o jeito de transcrever áudio da aba: o tabCapture do MV3 só
  funciona depois de um clique do Vitor no ícone, não pode ser disparado daqui.
- formularios_em_massa: lê um CSV, preenche um formulário por linha com uma
  "receita" (coluna -> seletor) gravada por domínio, com ritmo, relatório e
  parada na primeira falha.

Tudo aqui é chamado pelas ferramentas em ferramentas.py.
"""

from __future__ import annotations

import csv
import datetime as _dt
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

PASTA_DADOS = Path.home() / ".local/share/emily"
PASTA_RECEITAS = PASTA_DADOS / "receitas_formularios"
PASTA_TRANSCRICOES = PASTA_DADOS / "transcricoes"

MAX_LINHAS_MASSA = 500
PEDACO_SEGUNDOS = 20 * 60          # 20 min a 24 kbps opus ~ 3,6 MB, bem abaixo do limite do Groq
MAX_GRAVACAO_SEGUNDOS = 30 * 60


# ─── Segurança de site ───────────────────────────────────────────────────────

def _certificado(host: str, porta: int = 443, timeout: float = 6.0) -> dict:
    contexto = ssl.create_default_context()
    try:
        with socket.create_connection((host, porta), timeout=timeout) as bruto:
            with contexto.wrap_socket(bruto, server_hostname=host) as tls:
                cert = tls.getpeercert() or {}
                versao = tls.version() or ""
    except ssl.SSLCertVerificationError as exc:
        return {"valido": False, "erro": str(exc.verify_message or exc)[:200]}
    except (OSError, ssl.SSLError) as exc:
        return {"valido": False, "erro": f"{type(exc).__name__}: {exc}"[:200]}
    emissor = dict(x[0] for x in cert.get("issuer", ()) if x)
    fim = cert.get("notAfter")
    dias = None
    if fim:
        try:
            expira = _dt.datetime.utcfromtimestamp(ssl.cert_time_to_seconds(fim))
            dias = (expira - _dt.datetime.utcnow()).days
        except ValueError:
            pass
    return {"valido": True, "emissor": emissor.get("organizationName") or emissor.get("commonName") or "",
            "expira_em_dias": dias, "tls": versao}


def _dominio_registravel(host: str) -> str:
    partes = host.lower().strip(".").split(".")
    if len(partes) <= 2:
        return ".".join(partes)
    # Sufixos de dois níveis comuns (com.br, co.uk...). Não é a lista pública
    # completa, mas cobre o que aparece no dia a dia.
    if len(partes[-1]) == 2 and partes[-2] in {"com", "net", "org", "gov", "edu", "co", "ac", "art", "blog", "app"}:
        return ".".join(partes[-3:])
    return ".".join(partes[-2:])


def _idade_dominio(dominio: str, sessao=None, timeout: float = 8.0) -> dict:
    import requests
    cliente = sessao or requests
    try:
        r = cliente.get(f"https://rdap.org/domain/{dominio}", timeout=timeout,
                        headers={"Accept": "application/rdap+json"})
        if r.status_code == 404:
            return {"encontrado": False}
        dados = r.json()
    except Exception as exc:
        return {"erro": f"{type(exc).__name__}"}
    for evento in dados.get("events") or []:
        if evento.get("eventAction") == "registration" and evento.get("eventDate"):
            try:
                criado = _dt.datetime.fromisoformat(evento["eventDate"].replace("Z", "+00:00"))
            except ValueError:
                break
            dias = (_dt.datetime.now(_dt.timezone.utc) - criado).days
            return {"encontrado": True, "criado_em": criado.date().isoformat(), "idade_dias": dias}
    return {"encontrado": True}


_HOSPEDAGENS_GRATIS = ("blogspot.", "weebly", "wixsite", "000webhost", "netlify.app", "vercel.app",
                       "pages.dev", "github.io", "glitch.me", "firebaseapp.com", "web.app", "ngrok")
_MARCAS_ALVO = ("paypal", "itau", "bradesco", "santander", "nubank", "caixa", "bancodobrasil",
                "mercadolivre", "mercadopago", "steam", "discord", "microsoft", "apple", "google",
                "facebook", "instagram", "whatsapp", "netflix", "amazon", "binance", "gov")


def avaliar_site(url: str, analise_pagina: Optional[dict] = None, *,
                 certificado: Optional[Callable[[str], dict]] = None,
                 idade: Optional[Callable[[str], dict]] = None) -> dict:
    """Devolve {veredito, pontos, alertas, positivos, detalhes}. 0 = ok, maior = pior."""
    u = urlparse(url or "")
    host = (u.hostname or "").lower()
    if u.scheme not in {"http", "https"} or not host:
        return {"veredito": "desconhecido", "pontos": 0, "alertas": ["endereço não é um site http/https"],
                "positivos": [], "detalhes": {}}
    alertas: list[str] = []
    positivos: list[str] = []
    pontos = 0
    detalhes: dict = {"host": host}

    if u.scheme == "http":
        pontos += 25
        alertas.append("a página não usa HTTPS: tudo que você digitar vai sem criptografia")
    else:
        cert = (certificado or _certificado)(host)
        detalhes["certificado"] = cert
        if not cert.get("valido"):
            pontos += 45
            alertas.append("certificado inválido: " + str(cert.get("erro", "")))
        else:
            positivos.append(f"certificado válido ({cert.get('emissor') or 'emissor desconhecido'})")
            if isinstance(cert.get("expira_em_dias"), int) and cert["expira_em_dias"] < 0:
                pontos += 30
                alertas.append("certificado vencido")

    if re.fullmatch(r"[\d.]+|\[?[0-9a-f:]+\]?", host):
        pontos += 25
        alertas.append("o endereço é um IP cru, site sério quase nunca faz isso")
    if host.startswith("xn--") or ".xn--" in host:
        pontos += 20
        alertas.append("domínio com caracteres internacionais (punycode), pode imitar outro nome")
    if host.count("-") >= 3 or len(host) > 45:
        pontos += 10
        alertas.append("domínio comprido ou cheio de hífens, típico de golpe")
    if u.username or "@" in (u.netloc or ""):
        pontos += 30
        alertas.append("a URL tem '@', truque pra esconder o domínio real")
    if any(h in host for h in _HOSPEDAGENS_GRATIS):
        pontos += 8
        alertas.append("hospedagem gratuita, qualquer um publica ali")

    registravel = _dominio_registravel(host)
    detalhes["dominio"] = registravel
    marca = next((m for m in _MARCAS_ALVO if m in host and not registravel.startswith(m + ".")), None)
    if marca:
        pontos += 25
        alertas.append(f"o nome cita '{marca}' mas o domínio real é {registravel}")

    info_idade = (idade or _idade_dominio)(registravel)
    detalhes["registro"] = info_idade
    dias = info_idade.get("idade_dias")
    if isinstance(dias, int):
        if dias < 30:
            pontos += 30
            alertas.append(f"domínio registrado há só {dias} dias")
        elif dias < 180:
            pontos += 12
            alertas.append(f"domínio novo ({dias} dias)")
        elif dias > 3 * 365:
            positivos.append(f"domínio existe há {dias // 365} anos")

    p = analise_pagina or {}
    if p:
        detalhes["pagina"] = {k: p.get(k) for k in ("campos_senha", "iframes", "iframes_ocultos",
                                                    "conteudo_misto", "total_dominios_scripts")}
        senha_fora = [f for f in p.get("formularios") or [] if f.get("senha") and (f.get("outro_dominio") or f.get("inseguro"))]
        if senha_fora:
            pontos += 35
            alertas.append("formulário de senha manda os dados pra outro domínio ou sem HTTPS")
        if p.get("campos_senha") and u.scheme == "http":
            pontos += 20
            alertas.append("pede senha numa página sem HTTPS")
        if p.get("frases_isca"):
            pontos += 10 * min(3, len(p["frases_isca"]))
            alertas.append("texto típico de golpe: " + ", ".join(p["frases_isca"][:3]))
        if (p.get("iframes_ocultos") or 0) >= 2:
            pontos += 8
            alertas.append(f"{p['iframes_ocultos']} iframes escondidos")
        if p.get("meta_refresh"):
            pontos += 5
            alertas.append("a página se redireciona sozinha")
        if (p.get("conteudo_misto") or 0) > 0 and u.scheme == "https":
            pontos += 5
            alertas.append("carrega coisas sem HTTPS dentro de página HTTPS")
        if (p.get("total_dominios_scripts") or 0) > 25:
            pontos += 5
            alertas.append(f"carrega script de {p['total_dominios_scripts']} domínios diferentes")

    veredito = "confiável" if pontos < 15 else "atenção" if pontos < 40 else "suspeito"
    return {"veredito": veredito, "pontos": pontos, "alertas": alertas,
            "positivos": positivos, "detalhes": detalhes}


# ─── Transcrição ─────────────────────────────────────────────────────────────

def _executar(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _ferramenta(nome: str) -> str:
    caminho = shutil.which(nome) or str(Path.home() / ".local/bin" / nome)
    if not Path(caminho).exists():
        raise RuntimeError(f"{nome} não está instalado")
    return caminho


def baixar_audio(url: str, pasta: Path, timeout: float = 1800) -> Path:
    yt = _ferramenta("yt-dlp")
    modelo = str(pasta / "origem.%(ext)s")
    r = _executar([yt, "--no-playlist", "--no-progress", "-f", "bestaudio/best",
                   "-o", modelo, "--", url], timeout)
    if r.returncode != 0:
        raise RuntimeError("o yt-dlp não conseguiu baixar: " + (r.stderr or r.stdout).strip()[-300:])
    achados = sorted(pasta.glob("origem.*"))
    if not achados:
        raise RuntimeError("o yt-dlp terminou mas não deixou arquivo")
    return achados[0]


def preparar_pedacos(origem: Path, pasta: Path, segundos: int = PEDACO_SEGUNDOS) -> list[Path]:
    ff = _ferramenta("ffmpeg")
    padrao = str(pasta / "pedaco_%03d.ogg")
    r = _executar([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(origem),
                   "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libopus", "-b:a", "24k",
                   "-f", "segment", "-segment_time", str(segundos), "-reset_timestamps", "1",
                   padrao], 1800)
    if r.returncode != 0:
        raise RuntimeError("o ffmpeg não conseguiu converter o áudio: " + r.stderr.strip()[-300:])
    pedacos = sorted(pasta.glob("pedaco_*.ogg"))
    if not pedacos:
        raise RuntimeError("o arquivo não tem trilha de áudio")
    return pedacos


def _whisper_groq(caminho: Path, idioma: str) -> dict:
    from groq import Groq
    from transcricao_groq import MODELO
    chave = os.getenv("GROQ_API_KEY", "").strip()
    if not chave:
        try:
            from dotenv import dotenv_values
            for env in (Path(__file__).resolve().parent / ".env",):
                chave = str(dotenv_values(env).get("GROQ_API_KEY") or "").strip()
                if chave:
                    break
        except ImportError:
            pass
    if not chave:
        raise RuntimeError("GROQ_API_KEY não configurada")
    with open(caminho, "rb") as arquivo:
        r = Groq(api_key=chave).audio.transcriptions.create(
            file=(caminho.name, arquivo.read()),
            model=MODELO,
            response_format="verbose_json",
            temperature=0.0,
            **({"language": idioma} if idioma else {}),
        )
    segs = getattr(r, "segments", None) or (r.get("segments") if isinstance(r, dict) else None) or []
    texto = getattr(r, "text", None) or (r.get("text") if isinstance(r, dict) else "") or ""
    lang = getattr(r, "language", None) or (r.get("language") if isinstance(r, dict) else "") or ""
    return {"texto": texto, "segmentos": segs, "idioma": lang}


def _hms(s: float) -> str:
    s = int(max(0, s))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def transcrever_pedacos(pedacos: list[Path], idioma: str = "",
                        whisper: Optional[Callable[[Path, str], dict]] = None,
                        segundos: int = PEDACO_SEGUNDOS) -> dict:
    whisper = whisper or _whisper_groq
    linhas: list[str] = []
    textos: list[str] = []
    detectado = ""
    for i, pedaco in enumerate(pedacos):
        r = whisper(pedaco, idioma)
        detectado = detectado or str(r.get("idioma") or "")
        textos.append(str(r.get("texto") or "").strip())
        for s in r.get("segmentos") or []:
            get = s.get if isinstance(s, dict) else (lambda k, d=None, _s=s: getattr(_s, k, d))
            inicio = float(get("start", 0) or 0) + i * segundos
            trecho = str(get("text", "") or "").strip()
            if trecho:
                linhas.append(f"[{_hms(inicio)}] {trecho}")
    return {"texto": "\n".join(t for t in textos if t), "com_tempo": "\n".join(linhas),
            "idioma": detectado, "pedacos": len(pedacos)}


def _salvar_transcricao(nome_base: str, resultado: dict) -> Path:
    PASTA_TRANSCRICOES.mkdir(parents=True, exist_ok=True)
    limpo = re.sub(r"[^\w.-]+", "_", nome_base).strip("_")[:60] or "transcricao"
    destino = PASTA_TRANSCRICOES / f"{time.strftime('%Y%m%d-%H%M%S')}_{limpo}.txt"
    destino.write_text((resultado.get("com_tempo") or resultado.get("texto") or "") + "\n", encoding="utf-8")
    return destino


def transcrever_midia(fonte: str, idioma: str = "") -> dict:
    fonte = (fonte or "").strip()
    with tempfile.TemporaryDirectory(prefix="emily-transcricao-") as tmp:
        pasta = Path(tmp)
        if re.match(r"^https?://", fonte, re.I):
            origem = baixar_audio(fonte, pasta)
            nome = urlparse(fonte).netloc + "_" + (urlparse(fonte).path.strip("/").split("/")[-1] or "")
        else:
            origem = Path(os.path.expanduser(fonte))
            if not origem.is_file():
                raise RuntimeError("arquivo não encontrado: " + fonte)
            nome = origem.stem
        resultado = transcrever_pedacos(preparar_pedacos(origem, pasta), idioma)
    resultado["arquivo"] = str(_salvar_transcricao(nome, resultado))
    return resultado


def _fonte_monitor() -> str:
    r = _executar(["pactl", "get-default-sink"], 5)
    sink = r.stdout.strip()
    if r.returncode != 0 or not sink:
        raise RuntimeError("não achei a saída de som padrão")
    return sink + ".monitor"


def gravar_audio_sistema(segundos: int, idioma: str = "") -> dict:
    segundos = max(5, min(MAX_GRAVACAO_SEGUNDOS, int(segundos)))
    ff = _ferramenta("ffmpeg")
    with tempfile.TemporaryDirectory(prefix="emily-gravacao-") as tmp:
        pasta = Path(tmp)
        bruto = pasta / "gravado.ogg"
        r = _executar([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "pulse",
                       "-i", _fonte_monitor(), "-t", str(segundos), "-ac", "1", "-ar", "16000",
                       "-c:a", "libopus", "-b:a", "24k", str(bruto)], segundos + 30)
        if r.returncode != 0 or not bruto.exists():
            raise RuntimeError("não consegui gravar o som do PC: " + r.stderr.strip()[-300:])
        resultado = transcrever_pedacos(preparar_pedacos(bruto, pasta), idioma)
    resultado["arquivo"] = str(_salvar_transcricao("audio_do_pc", resultado))
    return resultado


# ─── Formulários em massa ────────────────────────────────────────────────────

def ler_planilha(caminho: str, limite: int = MAX_LINHAS_MASSA) -> list[dict]:
    p = Path(os.path.expanduser(caminho))
    if not p.is_file():
        raise RuntimeError("planilha não encontrada: " + caminho)
    if p.suffix.lower() not in {".csv", ".tsv", ".txt"}:
        raise RuntimeError("por enquanto só leio CSV/TSV (exporte a planilha como CSV)")
    bruto = p.read_bytes()
    texto = None
    for codificacao in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            texto = bruto.decode(codificacao)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialeto = csv.Sniffer().sniff(texto[:4096], delimiters=",;\t")
    except csv.Error:
        dialeto = csv.excel
    linhas = [
        {str(k).strip(): (v or "").strip() for k, v in linha.items() if k is not None}
        for linha in csv.DictReader(texto.splitlines(), dialect=dialeto)
    ]
    linhas = [l for l in linhas if any(l.values())]
    return linhas[:limite]


def _arquivo_receita(dominio: str) -> Path:
    return PASTA_RECEITAS / (re.sub(r"[^\w.-]+", "_", dominio) + ".json")


def salvar_receita(dominio: str, receita: dict) -> Path:
    PASTA_RECEITAS.mkdir(parents=True, exist_ok=True)
    destino = _arquivo_receita(dominio)
    temporario = destino.with_suffix(".tmp")
    temporario.write_text(json.dumps(receita, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporario, destino)
    return destino


def carregar_receita(dominio: str) -> Optional[dict]:
    try:
        return json.loads(_arquivo_receita(dominio).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def montar_campos(linha: dict, mapeamento: dict) -> tuple[list[dict], list[str]]:
    """mapeamento: {coluna: {"seletor":..., "frame_id":...}} ou {coluna: "seletor"}."""
    campos, faltando = [], []
    for coluna, alvo in mapeamento.items():
        if coluna not in linha:
            faltando.append(coluna)
            continue
        alvo = {"seletor": alvo} if isinstance(alvo, str) else dict(alvo or {})
        if not alvo.get("seletor"):
            continue
        campo = {"seletor": alvo["seletor"], "valor": linha[coluna]}
        if alvo.get("frame_id") not in (None, ""):
            campo["frame_id"] = alvo["frame_id"]
        campos.append(campo)
    return campos, faltando


def executar_em_massa(linhas: list[dict], receita: dict, nav, *, enviar: bool,
                      intervalo: float = 3.0, inicio: int = 0, limite: int = MAX_LINHAS_MASSA,
                      dormir: Callable[[float], None] = time.sleep) -> dict:
    """Preenche (e opcionalmente envia) uma linha por vez. Para na primeira falha."""
    url = receita.get("url") or ""
    mapeamento = receita.get("mapeamento") or {}
    relatorio: list[dict] = []
    parou = ""
    for numero, linha in enumerate(linhas[inicio:inicio + limite], start=inicio + 1):
        if url:
            r = nav.enviar_comando_com_id("abrir_url", timeout=20, url=url)
            if not r or r.get("tipo") == "erro":
                parou = f"linha {numero}: não consegui abrir o formulário"
                break
            dormir(2.0)
        campos, faltando = montar_campos(linha, mapeamento)
        if faltando:
            parou = f"linha {numero}: a planilha não tem a coluna {', '.join(faltando)}"
            break
        r = nav.preencher_formulario(campos)
        resultados = (r or {}).get("resultados") or []
        falhos = [x.get("seletor") for x in resultados if not x.get("ok")]
        if not r or r.get("tipo") == "erro" or falhos or len(resultados) < len(campos):
            parou = (f"linha {numero}: não preenchi "
                     + (", ".join(str(f) for f in falhos) if falhos else "o formulário")
                     + ". A página pode ter mudado; leia de novo antes de continuar")
            break
        item = {"linha": numero, "preenchido": True, "enviado": False}
        if enviar:
            botao = receita.get("botao_enviar") or ""
            if botao:
                e = nav.enviar_comando_com_id("cdp_clicar", timeout=20, seletor=botao)
            else:
                indice = receita.get("indice_formulario")
                e = nav.submeter_formulario(indice if isinstance(indice, int) else None)
            if not e or e.get("tipo") == "erro":
                parou = f"linha {numero}: preenchi mas o envio falhou ({(e or {}).get('mensagem', 'sem resposta')})"
                relatorio.append(item)
                break
            item["enviado"] = True
            dormir(1.5)
            depois = nav.enviar_comando_com_id("obter_url_atual", timeout=8) or {}
            item["url_depois"] = depois.get("url", "")
        relatorio.append(item)
        if not enviar:
            # Ensaio: preenche só uma linha pra o Vitor conferir antes do lote.
            break
        dormir(max(1.0, float(intervalo)))
    return {"processadas": len(relatorio), "enviadas": sum(1 for i in relatorio if i.get("enviado")),
            "relatorio": relatorio, "parou": parou, "total_linhas": len(linhas)}
