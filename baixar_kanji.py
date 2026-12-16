#!/usr/bin/env python3
"""Baixa um dicionário de kanji (leituras on/kun, significado, JLPT) para o
autocomplete de "kanji parecidos" e grava uma versão compacta em web/dados/kanji.json.

Fonte: github.com/davidluzgouveia/kanji-data (licença MIT; dados derivados do KANJIDIC).
Uso:  python baixar_kanji.py
"""
import json
import os
import sys
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE, "web", "dados")
OUT = os.path.join(OUT_DIR, "kanji.json")
URLS = [
    "https://raw.githubusercontent.com/davidluzgouveia/kanji-data/master/kanji.json",
    "https://cdn.jsdelivr.net/gh/davidluzgouveia/kanji-data@master/kanji.json",
]


def kata_para_hira(s):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)


def compactar(dados):
    saida = []
    for k, v in dados.items():
        if not isinstance(v, dict) or len(k) != 1:
            continue
        on = [kata_para_hira(r) for r in (v.get("readings_on") or []) if r]
        kun = [r for r in (v.get("readings_kun") or []) if r]
        if not on and not kun:
            continue
        sig = [m for m in (v.get("meanings") or []) if m][:3]
        saida.append([k, on, kun, "; ".join(sig), v.get("jlpt_new") or 0, v.get("freq") or 0])
    # mais comuns primeiro (frequência; sem frequência no fim)
    saida.sort(key=lambda e: (e[5] == 0, e[5] or 0))
    return saida


def main():
    erro = None
    for url in URLS:
        try:
            print("Baixando dicionário de kanji:", url)
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=90) as r:
                dados = json.loads(r.read().decode("utf-8"))
            lista = compactar(dados)
            if len(lista) < 1000:
                raise RuntimeError(f"só {len(lista)} kanji no arquivo")
            os.makedirs(OUT_DIR, exist_ok=True)
            with open(OUT + ".tmp", "w", encoding="utf-8") as f:
                json.dump(lista, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(OUT + ".tmp", OUT)
            print(f"ok: {len(lista)} kanji salvos em web/dados/kanji.json")
            return 0
        except Exception as e:
            erro = e
            print("  falhou:", e)
    print("Não consegui baixar o dicionário de kanji:", erro)
    print("O autocomplete vai usar só os kanji da sua lista. Rode de novo com internet: python baixar_kanji.py")
    return 1


if __name__ == "__main__":
    sys.exit(main())
