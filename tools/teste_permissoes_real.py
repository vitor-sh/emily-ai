"""Teste real da sandbox (sem rede da Emily, sem mexer em nada do Vitor).

Roda no terminal do Vitor, fora do sandbox do Claude. Usa só /tmp e uma pasta
temporária na home, que é apagada no fim.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import permissoes  # noqa: E402
import terminal  # noqa: E402

print("sandbox disponível:", permissoes.sandbox_disponivel())
print("modo:", permissoes.modo())
fora = Path(tempfile.mkdtemp(prefix=".emily-teste-", dir=Path.home()))
try:
    texto, ok = terminal.executar(f"python3 -c \"open('/tmp/emily_sandbox_ok','w').write('x')\"")
    print("1) escrever em /tmp na sandbox:", ok, "|", texto.splitlines()[0])
    pedidos = []
    texto, ok = terminal.executar(f"python3 -c \"open('{fora}/a.txt','w').write('x')\"",
                                  aprovar=lambda p: pedidos.append(p["titulo"]) or "nao")
    print("2) escrever fora (negado):", ok, "| pediu:", pedidos, "| arquivo existe:", (fora / "a.txt").exists())
    texto, ok = terminal.executar(f"python3 -c \"open('{fora}/b.txt','w').write('x')\"",
                                  aprovar=lambda p: "sim")
    print("3) escrever fora (aprovado):", ok, "| arquivo existe:", (fora / "b.txt").exists())
    texto, ok = terminal.executar("curl -sS -m 8 -o /dev/null -w '%{http_code}' https://example.com")
    print("4) rede na sandbox:", ok, "|", texto.splitlines()[-1])
    texto, ok = terminal.executar("ls ~ | head -3")
    print("5) leitura simples:", ok)
    print("decisão 'dnf install htop':", permissoes.decidir_comando("dnf install htop"))
finally:
    for f in fora.glob("*"):
        f.unlink()
    fora.rmdir()
    Path("/tmp/emily_sandbox_ok").unlink(missing_ok=True)
