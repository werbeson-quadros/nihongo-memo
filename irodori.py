# -*- coding: utf-8 -*-
"""Ponte entre o servidor do Nihongo MEMO e o Irodori-TTS (vozes japonesas de alta qualidade).

O Irodori fica em irodori/Irodori-TTS (instalado pelo instalar_irodori.bat) e roda num processo
separado (irodori_worker.py), iniciado aqui na primeira vez que alguém pede uma fala.
Os áudios gerados ficam guardados em audio_cache/ e não são gerados de novo.
"""
import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(BASE, "irodori")
REPO = os.path.join(DIR, "Irodori-TTS")
VOZES_DIR = os.path.join(DIR, "vozes")
PRONTO = os.path.join(DIR, "pronto.json")
CACHE = os.path.join(BASE, "audio_cache")
WORKER = os.path.join(BASE, "irodori_worker.py")
LOG = os.path.join(DIR, "worker.log")
PORTA = int(os.environ.get("IRODORI_PORTA", "8766"))

# precisa bater com irodori_worker.py
VOZES = [
    ("m1", "Haruto", "M", "30 anos, grave e calmo"), ("m2", "Sora", "M", "20 e poucos, alegre"),
    ("m3", "Kenji", "M", "40 anos, gentil"), ("m4", "Ren", "M", "jovem, um pouco rouco"),
    ("m5", "Daichi", "M", "universitário, animado"), ("m6", "Masao", "M", "50 anos, voz profunda"),
    ("f1", "Yui", "F", "20 anos, clara"), ("f2", "Aoi", "F", "30 anos, calma e gentil"),
    ("f3", "Hina", "F", "universitária, animada"), ("f4", "Sakura", "F", "40 anos, suave"),
    ("f5", "Mio", "F", "grave e articulada"), ("f6", "Nanako", "F", "20 e tantos, profissional"),
    ("n1", "Narrador", "N", "locutora neutra (enunciados)"),
]
IDS = {v[0] for v in VOZES}
HOMENS = [v[0] for v in VOZES if v[2] == "M"]
MULHERES = [v[0] for v in VOZES if v[2] == "F"]

_proc = None
_trava_proc = threading.Lock()
_em_andamento = {}            # arquivo -> threading.Event
_trava_and = threading.Lock()
_fila = queue.Queue()
_erro = {"msg": ""}


def python_irodori():
    for p in (os.path.join(REPO, ".venv", "Scripts", "python.exe"), os.path.join(REPO, ".venv", "bin", "python")):
        if os.path.isfile(p):
            return p
    return None


def instalado():
    return bool(python_irodori()) and os.path.isfile(PRONTO)


def _pedir(caminho, dados=None, timeout=10):
    url = f"http://127.0.0.1:{PORTA}{caminho}"
    if dados is None:
        req = urllib.request.Request(url)
    else:
        req = urllib.request.Request(url, data=json.dumps(dados).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _worker_vivo():
    try:
        return _pedir("/status", timeout=3)
    except Exception:
        return None


def iniciar_worker():
    """Garante que o processo do Irodori está rodando. Devolve o status dele."""
    global _proc
    with _trava_proc:
        st = _worker_vivo()
        if st:
            return st
        py = python_irodori()
        if not py or not instalado():
            raise RuntimeError("Irodori-TTS não está instalado (rode instalar_irodori.bat no PC servidor)")
        if _proc is None or _proc.poll() is not None:
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", HF_HUB_DISABLE_TELEMETRY="1")
            log = open(LOG, "a", encoding="utf-8")
            flags = 0x08000000 if os.name == "nt" else 0      # CREATE_NO_WINDOW
            _proc = subprocess.Popen([py, WORKER, "--repo", REPO, "--vozes", VOZES_DIR, "--porta", str(PORTA), "--pai", str(os.getpid()), "--cache", CACHE],
                                     cwd=REPO, stdout=log, stderr=subprocess.STDOUT, env=env, creationflags=flags)
            print("Irodori-TTS: iniciando o processo de voz...", flush=True)
        for _ in range(240):                 # ler o --help e importar o torch pode levar um tempo
            time.sleep(0.5)
            st = _worker_vivo()
            if st:
                return st
            if _proc.poll() is not None:
                break
        raise RuntimeError("o processo do Irodori não iniciou; veja irodori/worker.log")


def parar():
    if _proc and _proc.poll() is None:
        _proc.terminate()


def status():
    info = {"instalado": instalado(), "rodando": False, "gpu": "", "cuda": False, "erro": _erro["msg"],
            "vozes": [{"id": v[0], "nome": v[1], "sexo": v[2], "descricao": v[3],
                       "pronta": os.path.isfile(os.path.join(VOZES_DIR, v[0] + ".wav"))} for v in VOZES]}
    if info["instalado"]:
        try:
            with open(PRONTO, encoding="utf-8-sig") as f:
                p = json.load(f)
            info["gpu"], info["cuda"] = p.get("gpu", ""), bool(p.get("cuda"))
        except Exception:
            pass
        st = _worker_vivo()
        if st:
            info["rodando"] = True
            info["carregado"] = st.get("carregado", False)
    return info


def arquivo_de(texto, voz):
    h = hashlib.sha1(f"v5|{voz}|{texto}".encode("utf-8")).hexdigest()[:20]
    return os.path.join(CACHE, voz, h + ".wav")


def falar(texto, voz, timeout=600):
    """Devolve o caminho de um .wav com o texto falado pela voz (gera e guarda se ainda não existir)."""
    texto = " ".join(str(texto or "").split())[:400]
    if not texto:
        raise ValueError("texto vazio")
    if voz not in IDS:
        raise ValueError("voz desconhecida")
    saida = arquivo_de(texto, voz)
    if os.path.isfile(saida):
        return saida
    with _trava_and:
        ev = _em_andamento.get(saida)
        dono = ev is None
        if dono:
            ev = _em_andamento[saida] = threading.Event()
    if not dono:
        ev.wait(timeout)
        if os.path.isfile(saida):
            return saida
        raise RuntimeError(_erro["msg"] or "falha ao gerar o áudio")
    try:
        iniciar_worker()
        seed = int(hashlib.md5(texto.encode("utf-8")).hexdigest()[:7], 16)
        try:
            _pedir("/tts", {"texto": texto, "voz": voz, "saida": saida, "seed": seed}, timeout=timeout)
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8")).get("erro", str(e))
            except Exception:
                msg = str(e)
            raise RuntimeError(msg)
        _erro["msg"] = ""
        return saida
    except Exception as e:
        _erro["msg"] = str(e)[-400:]
        raise
    finally:
        with _trava_and:
            _em_andamento.pop(saida, None)
        ev.set()


def _trabalhador():
    while True:
        texto, voz = _fila.get()
        try:
            falar(texto, voz)
        except Exception as e:
            print("Irodori (pré-geração):", str(e)[:200], flush=True)


threading.Thread(target=_trabalhador, daemon=True).start()


def pre_gerar(lista):
    """Põe falas na fila para gerar em segundo plano (a página pede antes de precisar)."""
    n = 0
    for x in lista[:400]:
        t, v = str(x.get("texto", "")).strip(), str(x.get("voz", ""))
        if t and v in IDS and not os.path.isfile(arquivo_de(" ".join(t.split())[:400], v)):
            _fila.put((t, v))
            n += 1
    return n


def amostra(voz):
    if voz not in IDS:
        return None
    for nome in (voz + ".amostra.wav", voz + ".wav"):       # a normalizada, se já existir
        p = os.path.join(VOZES_DIR, nome)
        if os.path.isfile(p):
            return p
    return None


def faltam(lista):
    """Quantas destas falas ainda não têm áudio pronto."""
    n = 0
    for x in lista[:400]:
        t, v = " ".join(str(x.get("texto", "")).split())[:400], str(x.get("voz", ""))
        if t and v in IDS and not os.path.isfile(arquivo_de(t, v)):
            n += 1
    return n
