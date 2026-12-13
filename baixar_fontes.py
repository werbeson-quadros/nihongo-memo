#!/usr/bin/env python3
"""Baixa 20 fontes japonesas (Google Fonts, licenca OFL) para web/fonts/
e gera web/fonts/fonts.css apontando para os arquivos locais.

Uso:  python baixar_fontes.py          (pula o que ja foi baixado)
      python baixar_fontes.py --forcar (baixa tudo de novo)
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "web", "fonts")

FONTS = [
    "Noto Sans JP", "Noto Serif JP", "M PLUS Rounded 1c", "Kosugi Maru",
    "Sawarabi Mincho", "Zen Maru Gothic", "Kiwi Maru", "Klee One",
    "Yomogi", "Hachi Maru Pop", "Yusei Magic", "Dela Gothic One",
    "RocknRoll One", "Reggae One", "Shippori Mincho", "Zen Kurenaido",
    "Kaisei Decol", "DotGothic16", "Yuji Syuku", "Rampart One",
]

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
MARCA = "completo-v2.txt"


def get(url):
    # User-Agent de navegador: o Google entrega a fonte COMPLETA (com kanji e kana),
    # dividida em ~100 pedacos woff2 por faixa de caracteres. O navegador so baixa
    # os pedacos dos caracteres que aparecem na tela.
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for tentativa in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception:
            if tentativa == 3:
                raise
            time.sleep(1 + tentativa)


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def baixar_fonte(nome, forcar, pool):
    s = slug(nome)
    css = get("https://fonts.googleapis.com/css2?family="
              + urllib.parse.quote_plus(nome) + "&display=swap").decode("utf-8")
    urls = list(dict.fromkeys(re.findall(r"url\((https?://[^)]+)\)", css)))
    if not urls:
        raise RuntimeError("nenhum arquivo no CSS")
    pasta = os.path.join(OUT, s)
    os.makedirs(pasta, exist_ok=True)
    locais = {}
    tarefas = []
    for j, u in enumerate(urls):
        ext = os.path.splitext(urllib.parse.urlparse(u).path)[1] or ".woff2"
        arq = f"{j:03d}{ext}"
        locais[u] = f"{s}/{arq}"
        destino = os.path.join(pasta, arq)
        if forcar or not os.path.exists(destino) or os.path.getsize(destino) == 0:
            tarefas.append((u, destino))

    def um(t):
        dados = get(t[0])
        with open(t[1] + ".tmp", "wb") as f:
            f.write(dados)
        os.replace(t[1] + ".tmp", t[1])

    list(pool.map(um, tarefas))
    for u, local in locais.items():
        css = css.replace(u, local)
    total = sum(os.path.getsize(os.path.join(OUT, l)) for l in locais.values())
    return css, len(urls), total


def main():
    forcar = "--forcar" in sys.argv
    os.makedirs(OUT, exist_ok=True)
    partes, falhas = [], []
    with ThreadPoolExecutor(max_workers=12) as pool:
        for i, nome in enumerate(FONTS, 1):
            print(f"[{i:2}/{len(FONTS)}] {nome} ... ", end="", flush=True)
            try:
                css, n, total = baixar_fonte(nome, forcar, pool)
                partes.append(f"/* {nome} */\n{css.strip()}\n")
                print(f"ok ({n} arquivos, {total / 1048576:.1f} MB)")
            except Exception as e:
                falhas.append(nome)
                print(f"FALHOU: {e}")
    ok = [n for n in FONTS if n not in falhas]
    if ok:
        with open(os.path.join(OUT, "fonts.css"), "w", encoding="utf-8") as f:
            f.write("\n".join(partes))
        with open(os.path.join(OUT, "locais-v2.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps(ok, ensure_ascii=False))
        with open(os.path.join(OUT, MARCA), "w", encoding="utf-8") as f:
            f.write("\n".join(ok))
    print()
    print(f"{len(ok)} de {len(FONTS)} fontes salvas em web/fonts/")
    if falhas:
        print("Falharam:", ", ".join(falhas))
        print("Essas continuam funcionando pela internet. Rode de novo para tentar baixar.")


if __name__ == "__main__":
    main()
