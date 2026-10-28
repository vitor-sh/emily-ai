"""Teste real da pesquisa nova: fontes usadas, chamadas pagas da Brave e tempo.

Rede de verdade (rodar pelo Terminal). Gasta chamadas da Brave, no máximo o
teto de cada profundidade; o total vai pro contador mensal (uso_brave.json).
"""
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pesquisa  # noqa: E402

CASOS = [
    ("quando o Cruzeiro joga de novo?", "rapida"),
    ("preço da RTX 5090 hoje no Brasil", "normal"),
    ("o que tá em alta no Brasil agora", "normal"),
    ("review da RTX 5090 no youtube vale a pena", "normal"),
    ("https://www.youtube.com/watch?v=Q-88qnPNWPI quem fez essa música e quando saiu", "rapida"),
    ("história do Cruzeiro Esporte Clube", "rapida"),
]

antes = pesquisa.uso_brave()["chamadas"]
for consulta, prof in CASOS:
    t0 = time.monotonic()
    texto = pesquisa.pesquisar(consulta, profundidade=prof)
    dt = time.monotonic() - t0
    foco = re.search(r"Foco: (\w+)", texto)
    pagas = re.search(r"chamadas pagas: (\d+)", texto)
    tipos = re.search(r"tipos de fonte: ([^·\n]+)", texto)
    cobertura = re.search(r"Cobertura: ([^\n]+)", texto)
    confirmados = texto.count("— em ") if "VALORES CONFIRMADOS" in texto else 0
    blocos = [b for b in ("EM ALTA NO GOOGLE", "MAIS LIDOS NA WIKIPÉDIA") if b in texto]
    print(f"\n>> {consulta[:60]} [{prof}] {dt:.1f}s")
    print(f"   foco={foco.group(1) if foco else '?'} · pagas={pagas.group(1) if pagas else '?'}"
          f" · confirmados={confirmados} · {', '.join(blocos)}")
    print(f"   {cobertura.group(1) if cobertura else texto[:160]}")
    print(f"   tipos: {tipos.group(1).strip() if tipos else '-'}")
    datas = re.findall(r"^Data: (.+)$", texto, re.M)
    print(f"   fontes com data: {len(datas)} · ex.: {', '.join(datas[:3])}")
depois = pesquisa.uso_brave()["chamadas"]
print(f"\nChamadas da Brave neste teste: {depois - antes} · no mês: {depois}/{pesquisa.BRAVE_GRATIS_MES}")
