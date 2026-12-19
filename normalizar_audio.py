# -*- coding: utf-8 -*-
"""Deixa todas as vozes do Irodori com o mesmo volume, timbre equilibrado e sem picos.

Usado pelo irodori_worker.py (roda no Python do Irodori, que tem numpy/scipy/soundfile/pyloudnorm).
Etapas de cada áudio:
  1. corta graves inúteis (< 70 Hz) e o silêncio do começo/fim (deixa 120 ms);
  2. equalização: aproxima o espectro médio de cada voz do espectro médio de todas as vozes
     (homens com homens, mulheres com mulheres; correção suave de no máximo ±3 dB acima de 250 Hz) — nenhuma fica abafada ou estridente demais;
  3. compressão leve (2:1) para a fala não oscilar entre trechos fortes e fracos;
  4. volume integrado em -20 LUFS (ITU-R BS.1770) e pico máximo de -1,5 dBFS;
  5. fades de 8 ms e gravação em WAV 16 bits.
"""
import json
import os
import threading

import numpy as np
from scipy import signal

try:
    import soundfile as sf
except Exception:                      # só para testes fora do ambiente do Irodori
    sf = None
try:
    import pyloudnorm as pyln
except Exception:
    pyln = None

ALVO_LUFS = -20.0
PICO = 10 ** (-1.5 / 20)
VERSAO = 1

_trava = threading.Lock()
_eq_cache = {}            # voz -> ganhos por banda
_alvo = {"bandas": None}
CENTROS = np.array([125 * 2 ** (i / 3) for i in range(0, 19)])   # 125 Hz .. 8 kHz


def ler(caminho):
    if sf:
        x, sr = sf.read(caminho, dtype="float64", always_2d=True)
        return x.mean(axis=1), sr
    from scipy.io import wavfile
    sr, x = wavfile.read(caminho)
    if x.dtype.kind == "i":
        x = x / float(np.iinfo(x.dtype).max)
    x = x.astype(np.float64)
    if x.ndim > 1:
        x = x.mean(axis=1)
    return x, sr


def gravar(caminho, x, sr):
    x = np.clip(x, -1.0, 1.0)
    if sf:
        sf.write(caminho, x, sr, subtype="PCM_16", format="WAV")
    else:
        from scipy.io import wavfile
        wavfile.write(caminho, sr, (x * 32767).astype(np.int16))


def _bandas(x, sr):
    """Nível (dB) do espectro médio em bandas de 1/3 de oitava, relativo à média."""
    f, p = signal.welch(x, sr, nperseg=4096)
    niv = []
    for c in CENTROS:
        m = (f >= c / 2 ** (1 / 6)) & (f < c * 2 ** (1 / 6))
        niv.append(10 * np.log10(p[m].mean() + 1e-20) if m.any() else -200)
    niv = np.array(niv)
    return niv - niv.mean()


def preparar_eq(dir_vozes):
    """Calcula a curva média das vozes de referência (por sexo) e a correção de cada uma."""
    perfis = {}
    for nome in sorted(os.listdir(dir_vozes)):
        if nome.endswith(".wav") and nome.count(".") == 1 and not nome.startswith("_"):
            try:
                x, sr = ler(os.path.join(dir_vozes, nome))
                x = _aparar(_passa_alta(x, sr), sr)
                perfis[nome[:-4]] = _bandas(x, sr)
            except Exception:
                pass
    if len(perfis) < 3:
        return
    # alvo separado para vozes masculinas e femininas (não deixar homem "fino" nem mulher "grave")
    grupos = {}
    for v, b in perfis.items():
        grupos.setdefault("M" if v.startswith("m") else "F", {})[v] = b
    for g in grupos.values():
        if len(g) < 2:
            continue
        alvo = np.mean(list(g.values()), axis=0)
        for v, b in g.items():
            corr = np.clip(alvo - b, -3.0, 3.0)
            corr[CENTROS < 250] = 0.0          # região da voz fundamental fica intacta
            corr = np.convolve(np.pad(corr, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")
            _eq_cache[v] = corr


def _passa_alta(x, sr):
    sos = signal.butter(2, 70, btype="highpass", fs=sr, output="sos")
    return signal.sosfiltfilt(sos, x)


def _aparar(x, sr, pad=0.12):
    jan = max(1, int(sr * 0.01))
    n = len(x) // jan
    if n < 3:
        return x
    rms = np.sqrt((x[: n * jan].reshape(n, jan) ** 2).mean(axis=1) + 1e-12)
    lim = rms.max() * 10 ** (-40 / 20)
    voz = np.where(rms > lim)[0]
    if not len(voz):
        return x
    ini = max(0, voz[0] * jan - int(pad * sr))
    fim = min(len(x), (voz[-1] + 1) * jan + int(pad * sr))
    return x[ini:fim]


def _equalizar(x, sr, voz):
    corr = _eq_cache.get(voz)
    if corr is None or not np.any(np.abs(corr) > 0.3):
        return x
    nyq = sr / 2
    freqs = [0.0] + [c for c in CENTROS if c < nyq * 0.95] + [nyq]
    ganhos = [corr[0]] + list(corr[: len(freqs) - 2]) + [corr[len(freqs) - 3]]
    h = signal.firwin2(1025, freqs, 10 ** (np.array(ganhos) / 20), fs=sr)
    return signal.fftconvolve(x, h, mode="same")


def _comprimir(x, sr, limiar_db=-26.0, razao=2.0):
    jan = max(1, int(sr * 0.02))
    env = np.sqrt(signal.fftconvolve(x ** 2, np.ones(jan) / jan, mode="same").clip(1e-12))
    env_db = 20 * np.log10(env)
    excesso = np.maximum(0.0, env_db - limiar_db)
    ganho_db = -excesso * (1 - 1 / razao)
    # suaviza o ganho (ataque/relaxamento ~ 30 ms)
    k = max(1, int(sr * 0.03))
    ganho_db = signal.fftconvolve(ganho_db, np.ones(k) / k, mode="same")
    return x * 10 ** (ganho_db / 20)


def _loudness(x, sr):
    if pyln and len(x) > sr * 0.45:
        try:
            v = pyln.Meter(sr).integrated_loudness(x)
            if np.isfinite(v):
                return v
        except Exception:
            pass
    # reserva: RMS só dos trechos com voz
    jan = max(1, int(sr * 0.4))
    n = max(1, len(x) // jan)
    blocos = np.sqrt((x[: n * jan].reshape(n, -1) ** 2).mean(axis=1) + 1e-12) if len(x) >= jan else np.array([np.sqrt((x ** 2).mean() + 1e-12)])
    db = 20 * np.log10(blocos)
    g = db[db > db.max() - 20]
    return float(20 * np.log10(np.sqrt(np.mean((10 ** (g / 20)) ** 2)))) - 0.7


def normalizar(caminho, voz=None, saida=None):
    x, sr = ler(caminho)
    if len(x) < sr * 0.05:
        return False
    x = x - x.mean()
    x = _passa_alta(x, sr)
    x = _aparar(x, sr)
    if voz:
        x = _equalizar(x, sr, voz)
    x = _comprimir(x, sr)
    lu = _loudness(x, sr)
    x = x * 10 ** ((ALVO_LUFS - lu) / 20)
    pico = np.abs(x).max()
    if pico > PICO:                     # limitador suave só nos picos
        x = np.where(np.abs(x) > PICO * 0.8,
                     np.sign(x) * (PICO * 0.8 + (PICO * 0.2) * np.tanh((np.abs(x) - PICO * 0.8) / (PICO * 0.2))), x)
    f = int(sr * 0.008)
    if len(x) > 4 * f:
        x[:f] *= np.linspace(0, 1, f)
        x[-f:] *= np.linspace(1, 0, f)
    destino = saida or caminho
    tmp = destino + ".norm.tmp.wav"
    gravar(tmp, x, sr)
    os.replace(tmp, destino)
    return True


def normalizar_pasta(cache_dir, log=print):
    """Normaliza (uma vez) os áudios já guardados antes desta versão."""
    marca = os.path.join(cache_dir, "normalizados.json")
    try:
        with open(marca, encoding="utf-8") as fh:
            feitos = set(json.load(fh))
    except Exception:
        feitos = set()
    n = 0
    for voz in sorted(os.listdir(cache_dir)) if os.path.isdir(cache_dir) else []:
        d = os.path.join(cache_dir, voz)
        if not os.path.isdir(d):
            continue
        for nome in os.listdir(d):
            rel = f"{voz}/{nome}"
            if not nome.endswith(".wav") or ".tmp" in nome or rel in feitos:
                continue
            try:
                normalizar(os.path.join(d, nome), voz)
                feitos.add(rel)
                n += 1
            except Exception as e:
                log("não consegui normalizar", rel, e)
            if n and n % 25 == 0:
                _salvar_marca(marca, feitos)
    _salvar_marca(marca, feitos)
    if n:
        log(f"{n} áudios antigos normalizados")
    return feitos


def _salvar_marca(marca, feitos):
    with _trava:
        _salvar_marca_(marca, feitos)


def _salvar_marca_(marca, feitos):
    tmp = marca + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(sorted(feitos), fh)
    os.replace(tmp, marca)


def marcar(cache_dir, caminho):
    """Registra um áudio novo (já normalizado) para não ser processado de novo."""
    try:
        rel = os.path.relpath(caminho, cache_dir).replace("\\", "/")
        marca = os.path.join(cache_dir, "normalizados.json")
        with _trava:
            try:
                with open(marca, encoding="utf-8") as fh:
                    feitos = set(json.load(fh))
            except Exception:
                feitos = set()
            feitos.add(rel)
            _salvar_marca_(marca, feitos)
    except Exception:
        pass
