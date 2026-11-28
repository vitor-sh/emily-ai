"""Escolha de perfil antes de carregar o ambiente privado do Windows.

O perfil privado usa o caminho atual da Emily. O perfil sem senha reutiliza o
perfil público persistente: outro banco de chats, outra memória, outras
preferências e nenhuma ponte de sincronização com os dispositivos do dono.
A senha nunca é salva nem devolvida ao JavaScript.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import sys

SCHEMA = 1
ITERACOES = 310_000


class ErroAcesso(ValueError):
    pass


def _raiz() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _verificador() -> dict | None:
    try:
        dados = json.loads((_raiz() / "acesso-privado.json").read_text(encoding="utf-8"))
        if (dados.get("schema") != SCHEMA or dados.get("algoritmo") != "pbkdf2-sha256"
                or not isinstance(dados.get("sal"), str) or not isinstance(dados.get("hash"), str)
                or dados.get("criptografia") != "aes-256-gcm"
                or not isinstance(dados.get("nonce"), str) or not isinstance(dados.get("conteudo"), str)):
            return None
        sal = bytes.fromhex(dados["sal"])
        esperado = bytes.fromhex(dados["hash"])
        iteracoes = int(dados["iteracoes"])
        if len(sal) != 32 or len(esperado) != 32 or not 100_000 <= iteracoes <= 2_000_000:
            return None
        return {**dados, "sal": sal, "hash": esperado, "iteracoes": iteracoes}
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def gerar_verificador(senha: str, sal: bytes) -> dict:
    """Gera somente o verificador para o build; a senha não entra no pacote."""
    if not isinstance(senha, str) or not 8 <= len(senha) <= 256:
        raise ErroAcesso("A senha mestra precisa ter entre 8 e 256 caracteres.")
    if not isinstance(sal, bytes) or len(sal) != 32:
        raise ErroAcesso("O sal precisa ter 32 bytes.")
    derivado = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), sal, ITERACOES)
    return {"schema": SCHEMA, "algoritmo": "pbkdf2-sha256", "iteracoes": ITERACOES,
            "sal": sal.hex(), "hash": derivado.hex()}


def empacotar_privado(senha: str, segredo: bytes) -> dict:
    """Protege as credenciais com a senha; texto aberto nunca entra no build."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not segredo or len(segredo) > 128_000:
        raise ErroAcesso("O arquivo privado está vazio ou é grande demais.")
    cfg = gerar_verificador(senha, os.urandom(32))
    sal = bytes.fromhex(cfg["sal"])
    chave = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), sal, ITERACOES)
    nonce = os.urandom(12)
    cfg.update({"criptografia": "aes-256-gcm", "nonce": nonce.hex(),
                "conteudo": AESGCM(chave).encrypt(nonce, segredo, b"emily-windows-acesso-v1").hex()})
    return cfg


def abrir_privado(senha: str, cfg: dict | None = None) -> bytes | None:
    """Só devolve as credenciais após senha e autenticação do conteúdo."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
    cfg = cfg or _verificador()
    if not cfg or not senha_valida(senha, cfg):
        return None
    try:
        if cfg.get("criptografia") != "aes-256-gcm":
            return None
        sal = cfg["sal"] if isinstance(cfg["sal"], bytes) else bytes.fromhex(cfg["sal"])
        chave = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), sal, int(cfg["iteracoes"]))
        return AESGCM(chave).decrypt(bytes.fromhex(cfg["nonce"]), bytes.fromhex(cfg["conteudo"]),
                                    b"emily-windows-acesso-v1")
    except (InvalidTag, ValueError, TypeError, KeyError):
        return None


def senha_valida(senha: str, verificador: dict | None = None) -> bool:
    cfg = verificador or _verificador()
    if not cfg or not isinstance(senha, str) or not 1 <= len(senha) <= 256:
        return False
    sal = cfg["sal"] if isinstance(cfg["sal"], bytes) else bytes.fromhex(cfg["sal"])
    esperado = cfg["hash"] if isinstance(cfg["hash"], bytes) else bytes.fromhex(cfg["hash"])
    derivado = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), sal, int(cfg["iteracoes"]))
    return hmac.compare_digest(derivado, esperado)


class ApiAcesso:
    def __init__(self, perfil: Path, verificador: dict | None):
        self._perfil = perfil
        self._verificador = verificador
        self._window = None
        self._segredo: bytes | None = None
        self.escolha = ""

    def estado(self) -> dict:
        from emily_primeiro_inicio import carregar
        configurado = carregar(self._perfil) is not None
        return {"privado_disponivel": self._verificador is not None,
                "visitante_configurado": configurado,
                # O nome e todos os dados do perfil privado ficam fora desta tela.
                "texto_visitante": "Continuar sem senha" if configurado else "Criar meu espaço sem senha"}

    def entrar_privado(self, senha: str) -> dict:
        segredo = abrir_privado(senha, self._verificador)
        if segredo is None:
            return {"ok": False, "mensagem": "Senha incorreta ou perfil privado indisponível. Tente novamente ou entre sem senha."}
        try:
            # Só escondemos a tela depois de conseguir preservar o desbloqueio.
            # Assim a próxima abertura entra direto, sem pedir a senha de novo.
            from acesso_memoria_windows import guardar as guardar_protegido
            guardar_protegido(segredo)
            lembrar_escolha("privado")
        except OSError:
            return {"ok": False, "mensagem": "Não consegui salvar a entrada automática nesta conta do Windows. Verifique o acesso à pasta local da Emily e tente novamente."}
        self._segredo = segredo
        self.escolha = "privado"
        if self._window:
            self._window.destroy()
        return {"ok": True}

    def entrar_visitante(self) -> dict:
        from emily_primeiro_inicio import carregar
        self.escolha = "visitante" if carregar(self._perfil) else "configurar_visitante"
        lembrar_escolha("visitante")
        if self._window:
            self._window.destroy()
        return {"ok": True}


def _escolher(perfil: Path, verificador: dict) -> tuple[str, bytes | None]:
    import webview
    api = ApiAcesso(perfil, verificador)
    api._window = webview.create_window(
        "Emily · Escolha como entrar", str(_raiz() / "web" / "acesso.html"),
        js_api=api, width=1080, height=760, min_size=(520, 620),
        background_color="#111210", text_select=True)
    webview.start(private_mode=True)
    return api.escolha, api._segredo


def _reabrir() -> None:
    """Não reutiliza módulos nem a WebView da seleção no perfil escolhido."""
    argumentos = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(Path(sys.argv[0]).resolve())]
    os.execv(sys.executable, argumentos)


def _arquivo_ultimo_perfil() -> Path:
    return Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "Emily" / "ultimo-perfil.txt"


def lembrar_escolha(perfil: str) -> None:
    """Só o nome do perfil; nunca senha, chave ou conteúdo privado."""
    if perfil not in {"privado", "visitante"}:
        raise ErroAcesso("Perfil de entrada inválido.")
    caminho = _arquivo_ultimo_perfil()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(".tmp")
    temporario.write_text(perfil, encoding="ascii")
    os.replace(temporario, caminho)


def ultima_escolha() -> str:
    try:
        escolha = _arquivo_ultimo_perfil().read_text(encoding="ascii").strip()
        return escolha if escolha in {"privado", "visitante"} else ""
    except OSError:
        return ""


def esquecer_escolha() -> None:
    """Sair só esquece a entrada automática; os dados continuam intactos."""
    from acesso_memoria_windows import apagar as apagar_protegido
    apagar_protegido()
    for caminho in (_arquivo_ultimo_perfil(), _arquivo_ultimo_perfil().with_name("trocar-perfil.txt")):
        try:
            caminho.unlink()
        except FileNotFoundError:
            pass


def trocar_perfil() -> None:
    """Volta à seleção sem reutilizar dados nem escolher outro perfil sozinho."""
    esquecer_escolha()
    _reabrir()


def _destino_troca() -> str:
    marcador = Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "Emily" / "trocar-perfil.txt"
    try:
        destino = marcador.read_text(encoding="ascii").strip()
        marcador.unlink()
        return destino if destino in {"privado", "visitante"} else ""
    except OSError:
        return ""


def garantir_acesso() -> None:
    """Chamada única pelo bootstrap congelado, antes de ler o .env privado.

    Instalações antigas sem verificador mantêm o comportamento anterior até o
    próximo instalador completo. O novo pacote guarda somente as credenciais
    cifradas; o modo sem senha nunca lê nem descriptografa esse conteúdo.
    """
    if os.name != "nt" or not getattr(sys, "frozen", False) or os.getenv("EMILY_PUBLIC_MODE") == "1":
        return
    if os.getenv("EMILY_ACESSO_PRIVADO") == "1":
        return
    destino = _destino_troca()
    if not destino:
        destino = ultima_escolha()
        if destino == "privado":
            from acesso_memoria_windows import carregar as carregar_protegido
            segredo_automatico = carregar_protegido()
            if segredo_automatico is not None and _verificador() is not None:
                from dotenv import dotenv_values
                import io
                for chave, valor in dotenv_values(stream=io.StringIO(segredo_automatico.decode("utf-8"))).items():
                    if chave and valor is not None:
                        os.environ[chave] = valor
                os.environ["EMILY_ACESSO_PRIVADO"] = "1"
                os.environ["PYTHON_DOTENV_DISABLED"] = "1"
                return
            # Cópia inválida/ausente: volta à tela sem marcar desbloqueio.
            esquecer_escolha()
            destino = ""
    if destino == "visitante":
        os.environ["EMILY_PUBLIC_MODE"] = "1"
    elif destino == "privado":
        for chave in ("EMILY_PUBLIC_MODE", "EMILY_PUBLIC_CONFIG", "EMILY_CONFIG_FILE",
                      "EMILY_DATA_DIR", "EMILY_PUBLIC_LLM_KEY", "EMILY_PONTE_TOKEN",
                      "EMILY_ORACLE_URL", "EMILY_SYNC_URL"):
            os.environ.pop(chave, None)
    verificador = _verificador()
    if verificador is None:
        return
    from emily_primeiro_inicio import aplicar, carregar, configurar, pasta_perfil
    perfil = pasta_perfil()
    while True:
        escolha, segredo = _escolher(perfil, verificador)
        if escolha == "privado" and segredo is not None:
            # As variáveis privadas só existem no processo após o desbloqueio.
            from dotenv import dotenv_values
            import io
            valores = dotenv_values(stream=io.StringIO(segredo.decode("utf-8")))
            for chave, valor in valores.items():
                if chave and valor is not None:
                    os.environ[chave] = valor
            os.environ["EMILY_ACESSO_PRIVADO"] = "1"
            os.environ["PYTHON_DOTENV_DISABLED"] = "1"
            from acesso_memoria_windows import guardar as guardar_protegido
            guardar_protegido(segredo)
            lembrar_escolha("privado")
            return
        if escolha == "configurar_visitante":
            if not configurar(perfil):
                continue
        if escolha in {"visitante", "configurar_visitante"}:
            cfg = carregar(perfil)
            if cfg is None:
                continue
            aplicar(perfil, cfg)
            _reabrir()
            return
        raise SystemExit(0)
