# -*- coding: utf-8 -*-
"""
Processo auxiliar do Nihongo MEMO que fala com o Irodori-TTS.

Roda com o Python do ambiente do Irodori (irodori/Irodori-TTS/.venv), nunca com o Python do servidor.
O servidor.py inicia este processo sozinho quando precisa de uma voz do Irodori.

  python irodori_worker.py --repo <pasta do Irodori-TTS> --vozes <pasta das vozes> --porta 8766
  python irodori_worker.py ... --preparar      (baixa o modelo e cria o banco de vozes; usado pelo instalador)

Como funciona: o infer.py oficial é executado dentro deste processo (runpy) a cada pedido.
O modelo fica guardado na memória entre um pedido e outro, então só a primeira fala demora.
Cada "voz" é um áudio de referência criado uma vez a partir de uma descrição em japonês
(Voice Design); depois todas as falas daquele ator usam o mesmo áudio, então a voz não muda no meio do diálogo.
"""
import argparse
import contextlib
import io
import json
import os
import runpy
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# vozes criadas por descrição (nenhuma imita uma pessoa real)
VOZES = [
    {"id": "m1", "nome": "Haruto", "sexo": "M", "caption": "落ち着いた低めの声の30代の男性。穏やかで聞き取りやすい話し方。"},
    {"id": "m2", "nome": "Sora", "sexo": "M", "caption": "明るく爽やかな声の20代前半の男性。親しみやすく元気な話し方。"},
    {"id": "m3", "nome": "Kenji", "sexo": "M", "caption": "優しく温かみのある声の40代の男性。ゆったりとした丁寧な話し方。"},
    {"id": "m4", "nome": "Ren", "sexo": "M", "caption": "少しハスキーで落ち着いた声の若い男性。自然体でくだけた話し方。"},
    {"id": "m5", "nome": "Daichi", "sexo": "M", "caption": "はきはきとした声の男子大学生。テンポよく快活に話す。"},
    {"id": "m6", "nome": "Masao", "sexo": "M", "caption": "深みのある渋い声の50代の男性。ゆっくりと落ち着いて話す。"},
    {"id": "f1", "nome": "Yui", "sexo": "F", "caption": "明るく澄んだ声の20代の女性。はっきりと聞き取りやすい話し方。"},
    {"id": "f2", "nome": "Aoi", "sexo": "F", "caption": "落ち着いた優しい声の30代の女性。穏やかで丁寧な話し方。"},
    {"id": "f3", "nome": "Hina", "sexo": "F", "caption": "元気でかわいらしい声の女子大学生。明るくテンポよく話す。"},
    {"id": "f4", "nome": "Sakura", "sexo": "F", "caption": "柔らかく穏やかな声の40代の女性。温かみのあるゆったりした話し方。"},
    {"id": "f5", "nome": "Mio", "sexo": "F", "caption": "少し低めで知的な声の女性。落ち着いて歯切れよく話す。"},
    {"id": "f6", "nome": "Nanako", "sexo": "F", "caption": "ハキハキとした声の20代後半の女性。社会人らしくきびきびと話す。"},
    {"id": "n1", "nome": "Narrador", "sexo": "N", "caption": "ニュースのアナウンサーのような、落ち着いた明瞭な声の女性。標準語で丁寧に読み上げる。"},
]
POR_ID = {v["id"]: v for v in VOZES}
TEXTO_REF = "こんにちは。今日はいい天気ですね。駅の近くに新しいカフェができたので、週末に一緒に行きませんか。"
ESTILO = "自然な日常会話のように、普通の速さで話す"

ap = argparse.ArgumentParser()
ap.add_argument("--repo", required=True)
ap.add_argument("--vozes", required=True)
ap.add_argument("--porta", type=int, default=8766)
ap.add_argument("--modelo", default="Aratako/Irodori-TTS-v5-Small")
ap.add_argument("--passos", type=int, default=32)
ap.add_argument("--preparar", action="store_true")
ap.add_argument("--cache", default="", help="pasta audio_cache do Nihongo MEMO (para normalizar os áudios antigos)")
ap.add_argument("--pai", type=int, default=0, help="pid do servidor; o worker fecha sozinho quando ele fechar")
ARGS = ap.parse_args()
if not ARGS.preparar:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")   # o instalador já baixou tudo: não consultar a internet a cada fala

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import normalizar_audio as NA
except Exception as _e:
    NA = None
    print("Aviso: normalização de áudio indisponível:", _e, flush=True)
REPO = os.path.abspath(ARGS.repo)
DIR_VOZES = os.path.abspath(ARGS.vozes)
os.makedirs(DIR_VOZES, exist_ok=True)
os.chdir(REPO)
sys.path.insert(0, REPO)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- o que o infer.py desta versão aceita
try:
    AJUDA = subprocess.run([sys.executable, "infer.py", "--help"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300).stdout
except Exception as e:
    AJUDA = ""
    log("Aviso: não consegui ler o --help do infer.py:", e)
FLAG_VOZ = "--voice-caption" if "--voice-caption" in AJUDA else ("--caption" if "--caption" in AJUDA else None)
TEM = {f: f in AJUDA for f in ("--style-caption", "--no-ref", "--model-precision", "--num-steps", "--seed", "--ref-wav")}

try:
    import torch
    CUDA = bool(torch.cuda.is_available())
    GPU = torch.cuda.get_device_name(0) if CUDA else ""
except Exception:
    CUDA, GPU = False, ""

# guarda o modelo carregado entre um pedido e outro
try:
    from irodori_tts import inference_runtime as _ir
    _orig = _ir.InferenceRuntime.from_key
    _cache = {}

    def _from_key(key, *a, **k):
        try:
            hash(key)
            kk = key
        except TypeError:
            kk = repr(key)
        if kk not in _cache:
            _cache.clear()
            _cache[kk] = _orig(key, *a, **k)
        return _cache[kk]

    _ir.InferenceRuntime.from_key = staticmethod(_from_key)
    CACHE_OK = True
except Exception as e:
    CACHE_OK = False
    log("Aviso: não consegui manter o modelo na memória (cada fala vai recarregar):", e)

TRAVA = threading.Lock()
ESTADO = {"carregado": False, "ultimo_erro": "", "gerados": 0}


def _base(seed):
    a = ["--hf-checkpoint", ARGS.modelo]
    if TEM["--model-precision"] and CUDA:
        a += ["--model-precision", "bf16"]
    if TEM["--num-steps"]:
        a += ["--num-steps", str(ARGS.passos)]
    if TEM["--seed"] and seed is not None:
        a += ["--seed", str(int(seed) % 2_000_000_000)]
    return a


def _infer(args):
    """Roda o infer.py oficial aqui dentro, com estes argumentos."""
    antigo = sys.argv
    sys.argv = ["infer.py"] + args
    saida = io.StringIO()
    try:
        with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(saida):
            runpy.run_path(os.path.join(REPO, "infer.py"), run_name="__main__")
    except SystemExit as e:
        if e.code not in (0, None):
            raise RuntimeError("infer.py recusou: " + saida.getvalue()[-1200:])
    except Exception:
        raise RuntimeError(traceback.format_exc()[-1500:] + "\n" + saida.getvalue()[-800:])
    finally:
        sys.argv = antigo
    ESTADO["carregado"] = True
    return saida.getvalue()


def _wav_ok(p):
    return os.path.isfile(p) and os.path.getsize(p) > 2000


def garantir_voz(vid):
    """Cria (uma única vez) o áudio de referência da voz."""
    v = POR_ID.get(vid)
    if not v:
        raise ValueError("voz desconhecida: " + str(vid))
    ref = os.path.join(DIR_VOZES, vid + ".wav")
    if _wav_ok(ref):
        return ref
    if not FLAG_VOZ:
        raise RuntimeError("esta versão do Irodori-TTS não aceita descrição de voz (--voice-caption)")
    log(f"criando a voz {v['nome']} ({vid})...")
    tmp = ref + ".tmp.wav"
    base = _base(1000 + VOZES.index(v) * 7919) + [FLAG_VOZ, v["caption"], "--text", TEXTO_REF, "--output-wav", tmp]
    tentativas = [base + ["--no-ref"]] if FLAG_VOZ == "--caption" and TEM["--no-ref"] else [base]
    if TEM["--no-ref"] and FLAG_VOZ != "--caption":
        tentativas.append(base + ["--no-ref"])
    erro = None
    for t in tentativas:
        try:
            _infer(t)
            if _wav_ok(tmp):
                os.replace(tmp, ref)
                preparar_normalizacao()
                return ref
        except Exception as e:
            erro = e
    raise RuntimeError(f"não consegui criar a voz {vid}: {erro}")


def sintetizar(texto, vid, saida, seed=None):
    with TRAVA:
        t0 = time.time()
        ref = garantir_voz(vid)
        if TEM["--ref-wav"] or not FLAG_VOZ:
            args = _base(seed) + ["--ref-wav", ref]          # mesma voz em todas as falas do ator
        else:
            args = _base(seed) + [FLAG_VOZ, POR_ID[vid]["caption"]]
            if TEM["--no-ref"] and FLAG_VOZ == "--caption":
                args.append("--no-ref")
        if TEM["--style-caption"]:
            args += ["--style-caption", ESTILO]
        tmp = saida + ".tmp.wav"
        os.makedirs(os.path.dirname(saida), exist_ok=True)
        _infer(args + ["--text", texto, "--output-wav", tmp])
        if not _wav_ok(tmp):
            raise RuntimeError("o Irodori não gerou o arquivo de áudio")
        normalizado = False
        if NA:
            try:
                normalizado = NA.normalizar(tmp, vid)
            except Exception as e:
                log("Aviso: não normalizei", e)
        os.replace(tmp, saida)
        if normalizado and ARGS.cache:
            NA.marcar(os.path.abspath(ARGS.cache), saida)
        ESTADO["gerados"] += 1
        log(f"{vid}: {texto[:30]}… ({time.time() - t0:.1f}s)")
        return time.time() - t0


def preparar_normalizacao():
    """Curvas de equalização de cada voz e amostras normalizadas para a tela de escolha."""
    if not NA:
        return
    try:
        NA.preparar_eq(DIR_VOZES)
        for v in VOZES:
            ref = os.path.join(DIR_VOZES, v["id"] + ".wav")
            am = os.path.join(DIR_VOZES, v["id"] + ".amostra.wav")
            if _wav_ok(ref) and (not os.path.isfile(am) or os.path.getmtime(am) < os.path.getmtime(ref)):
                NA.normalizar(ref, v["id"], saida=am)
    except Exception as e:
        log("Aviso: preparação da normalização falhou:", e)


def status():
    return {"ok": True, "cuda": CUDA, "gpu": GPU, "modelo": ARGS.modelo, "carregado": ESTADO["carregado"],
            "cache_modelo": CACHE_OK, "flag_voz": FLAG_VOZ, "flags": TEM, "gerados": ESTADO["gerados"],
            "ultimo_erro": ESTADO["ultimo_erro"],
            "vozes": [{**{k: v[k] for k in ("id", "nome", "sexo")},
                       "pronta": _wav_ok(os.path.join(DIR_VOZES, v["id"] + ".wav"))} for v in VOZES]}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith("/status"):
            return self._json(200, status())
        self._json(404, {"erro": "nao encontrado"})

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return self._json(400, {"erro": "pedido inválido"})
        try:
            if self.path.startswith("/tts"):
                seg = sintetizar(str(body["texto"]), str(body["voz"]), str(body["saida"]), body.get("seed"))
                return self._json(200, {"ok": True, "segundos": round(seg, 2)})
            if self.path.startswith("/voz"):
                with TRAVA:
                    garantir_voz(str(body["voz"]))
                return self._json(200, {"ok": True})
        except Exception as e:
            ESTADO["ultimo_erro"] = str(e)[-600:]
            log("ERRO:", e)
            return self._json(500, {"erro": str(e)[-600:]})
        self._json(404, {"erro": "nao encontrado"})


if ARGS.preparar:
    print("GPU:", GPU or "nenhuma (CPU)", flush=True)
    print("Opções do infer.py encontradas:", FLAG_VOZ, [k for k, v in TEM.items() if v], flush=True)
    if not FLAG_VOZ:
        print("ERRO: esta versão do Irodori-TTS não tem --voice-caption. Saída do --help:\n" + AJUDA[-2000:], flush=True)
        sys.exit(2)
    try:
        from huggingface_hub import snapshot_download
        for repo in (ARGS.modelo, "Aratako/Semantic-DACVAE-Japanese-32dim"):
            print("Baixando", repo, "(vários GB na primeira vez)...", flush=True)
            snapshot_download(repo)
    except Exception as e:
        print("Aviso: download antecipado falhou (" + str(e)[:200] + "); o modelo será baixado na primeira voz.", flush=True)
    print("Criando as vozes. Na primeira, o programa carrega o modelo e pode ficar alguns minutos sem mostrar nada.", flush=True)
    for i, v in enumerate(VOZES, 1):
        t0 = time.time()
        print(f"[{i}/{len(VOZES)}] voz {v['nome']}... (a primeira vez baixa o modelo, pode demorar bastante)", flush=True)
        with TRAVA:
            garantir_voz(v["id"])
        print(f"        pronta em {time.time() - t0:.0f}s", flush=True)
    t = sintetizar("テストです。聞こえますか。", "f1", os.path.join(DIR_VOZES, "_teste.wav"), 7)
    print(f"Teste de fala: {t:.1f}s", flush=True)
    sys.exit(0)

def _pai_vivo(pid):
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return code.value == 259                       # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _vigiar_pai():
    while True:
        time.sleep(5)
        if not _pai_vivo(ARGS.pai):
            log("o servidor fechou; encerrando o Irodori.")
            os._exit(0)


if ARGS.pai:
    threading.Thread(target=_vigiar_pai, daemon=True).start()
preparar_normalizacao()
if NA and ARGS.cache and os.path.isdir(ARGS.cache):
    threading.Thread(target=lambda: NA.normalizar_pasta(os.path.abspath(ARGS.cache), log), daemon=True).start()
srv = ThreadingHTTPServer(("127.0.0.1", ARGS.porta), H)
log(f"Irodori worker ouvindo em 127.0.0.1:{ARGS.porta} | GPU: {GPU or 'nenhuma'} | voz: {FLAG_VOZ}")
srv.serve_forever()
