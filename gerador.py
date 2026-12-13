"""Gera frases de revisao (flashcards) usando o Antigravity CLI (agy) instalado no PC.

Ordem de tentativa (configuravel em config.json, veja config-exemplo.json):
  1. agy em modo stream-json (feito para ser chamado por outros programas)
  2. agy -p (modo "print")
  3. gemini CLI, se estiver instalado
"""
import json
import os
import re
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(BASE, "config.json")
WORKDIR = os.path.join(BASE, ".gerador")  # pasta vazia: o agente nao enxerga seus arquivos

PADRAO = {
    "ordem": ["agy-stream", "agy-print", "gemini"],
    "agy": {"caminho": "agy", "modelo": "", "timeout_segundos": 300},
    "gemini": {"caminho": "gemini", "modelo": "", "timeout_segundos": 240},
}


def config():
    cfg = json.loads(json.dumps(PADRAO))
    try:
        with open(CONFIG, encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    except FileNotFoundError:
        pass
    except Exception as e:
        print("Aviso: config.json invalido:", e)
    return cfg


def achar(caminho):
    """Procura o executavel no PATH e nos lugares comuns de instalacao."""
    if os.path.isabs(caminho) and os.path.exists(caminho):
        return caminho
    p = shutil.which(caminho)
    if p:
        return p
    home = os.path.expanduser("~")
    extras = [
        os.path.join(home, ".local", "bin"),
        os.path.join(home, ".antigravity", "bin"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Antigravity", "bin"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Antigravity", "bin"),
        os.path.join(os.environ.get("APPDATA", ""), "npm"),
    ]
    for d in extras:
        for ext in ("", ".exe", ".cmd", ".bat"):
            f = os.path.join(d, caminho + ext)
            if d and os.path.isfile(f):
                return f
    return None


def status():
    cfg = config()
    return {
        "agy": achar(cfg["agy"]["caminho"]),
        "gemini": achar(cfg["gemini"]["caminho"]),
        "ordem": cfg["ordem"],
    }


# ---------------------------------------------------------------- prompt

def montar_prompt(itens, quantidade):
    dados = [{k: it.get(k, "") for k in
              ("id", "topico", "leitura", "significado", "estrutura", "uso", "categoria", "jlpt")}
             for it in itens]
    dados = [{k: v for k, v in d.items() if v} for d in dados]
    return (
        "Você é um professor nativo de japonês preparando flashcards para um estudante brasileiro.\n"
        f"Crie exatamente {quantidade} frases em japonês usando os itens de estudo abaixo.\n\n"
        "ITENS DE ESTUDO (JSON):\n" + json.dumps(dados, ensure_ascii=False) + "\n\n"
        "REGRAS:\n"
        "1. Cada frase usa de 1 a 3 desses itens. Todos os itens devem aparecer em pelo menos uma frase.\n"
        "2. As frases devem fazer sentido e ser naturais: algo que um japonês realmente diria no dia a dia "
        "(conversa, trabalho, loja, casa, escola, mensagens). Nada de frases artificiais de livro.\n"
        "3. O item foi cadastrado na forma de dicionário/base, mas na frase ele pode (e deve, quando natural) "
        "aparecer conjugado: passado, negativa, forma -te, forma educada -masu, potencial, volitiva, "
        "condicional, adjetivo no passado etc. Varie as formas entre as frases.\n"
        "4. Se o item for um ponto gramatical (ex.: 〜てしまう), use-o seguindo a estrutura informada.\n"
        "5. O restante da frase deve usar vocabulário e gramática de nível igual ou mais fácil que o JLPT "
        "dos itens (se não houver nível, prefira N5/N4). Frases curtas: até ~20 caracteres quando possível.\n"
        "6. Use kanji normalmente, como um japonês escreveria.\n\n"
        "RESPOSTA: responda SOMENTE com um JSON válido, sem markdown, sem comentários e sem usar "
        "ferramentas ou arquivos, exatamente neste formato:\n"
        '{"cards":[{"frase":"frase em japonês",'
        '"leitura":"a frase inteira em hiragana",'
        '"romaji":"a frase em romaji",'
        '"traducao":"tradução natural em português do Brasil",'
        '"itens":[{"id":"id do item usado",'
        '"na_frase":"como o item aparece escrito na frase (ex.: 食べた)",'
        '"funcao":"explicação curta em português da função desse item NESTA frase e da forma/conjugação usada"}]}]}'
    )


# ---------------------------------------------------------------- execucao

def _rodar(cmd, entrada, timeout):
    os.makedirs(WORKDIR, exist_ok=True)
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    p = subprocess.Popen(cmd, cwd=WORKDIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, creationflags=flags)
    try:
        out, err = p.communicate(entrada.encode("utf-8") if entrada is not None else None, timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise RuntimeError(f"não respondeu em {timeout}s")
    out = out.decode("utf-8", "replace")
    err = err.decode("utf-8", "replace")
    if p.returncode != 0 and not out.strip():
        raise RuntimeError(f"saiu com código {p.returncode}: {err.strip()[-400:] or 'sem mensagem'}")
    return out, err


def _textos(obj, chave):
    """Junta recursivamente todos os valores de texto de uma chave."""
    achados = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == chave and isinstance(v, str):
                achados.append(v)
            else:
                achados += _textos(v, chave)
    elif isinstance(obj, list):
        for v in obj:
            achados += _textos(v, chave)
    return achados


def via_agy_stream(cfg, prompt):
    exe = achar(cfg["agy"]["caminho"])
    if not exe:
        raise RuntimeError("agy não encontrado")
    cmd = [exe, "--input-format", "stream-json", "--output-format", "stream-json"]
    if cfg["agy"].get("modelo"):
        cmd += ["--model", cfg["agy"]["modelo"]]
    linha = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    out, err = _rodar(cmd, linha, cfg["agy"]["timeout_segundos"])
    resposta, deltas = None, []
    for ln in out.splitlines():
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        tipo = ev.get("event") or ev.get("type")
        if tipo == "result":
            if str(ev.get("status", "SUCCESS")).upper() not in ("SUCCESS", ""):
                raise RuntimeError(f"agy terminou com status {ev.get('status')}: {ev.get('error') or ''}")
            r = ev.get("response")
            resposta = r if isinstance(r, str) else (json.dumps(r, ensure_ascii=False) if r else None)
        else:
            deltas += _textos(ev, "text_delta")
    texto = resposta or "".join(deltas)
    if not texto.strip():
        raise RuntimeError("agy não devolveu texto. " + err.strip()[-300:])
    return texto


def via_agy_print(cfg, prompt):
    exe = achar(cfg["agy"]["caminho"])
    if not exe:
        raise RuntimeError("agy não encontrado")
    if exe.lower().endswith((".cmd", ".bat")):
        raise RuntimeError("modo -p indisponível com atalho .cmd")
    t = cfg["agy"]["timeout_segundos"]
    cmd = [exe, "-p", prompt, "--output-format", "json", "--print-timeout", f"{t}s"]
    if cfg["agy"].get("modelo"):
        cmd += ["--model", cfg["agy"]["modelo"]]
    out, err = _rodar(cmd, None, t + 15)
    try:
        env = json.loads(out)
        if isinstance(env, dict) and "response" in env:
            if str(env.get("status", "SUCCESS")).upper() != "SUCCESS":
                raise RuntimeError(f"agy: {env.get('status')} {env.get('error') or ''}")
            r = env["response"]
            return r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
    except ValueError:
        pass
    return out


def via_gemini(cfg, prompt):
    exe = achar(cfg["gemini"]["caminho"])
    if not exe:
        raise RuntimeError("gemini CLI não encontrado")
    cmd = [exe, "-p", "Siga as instrucoes recebidas pela entrada padrao."]
    if cfg["gemini"].get("modelo"):
        cmd += ["-m", cfg["gemini"]["modelo"]]
    out, err = _rodar(cmd, prompt, cfg["gemini"]["timeout_segundos"])
    return out


METODOS = {"agy-stream": via_agy_stream, "agy-print": via_agy_print, "gemini": via_gemini}
NOMES = {"agy-stream": "Antigravity (agy)", "agy-print": "Antigravity (agy -p)", "gemini": "Gemini CLI"}


# ---------------------------------------------------------------- resposta

def extrair_json(texto):
    t = texto.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except ValueError:
        pass
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(t[i:j + 1])
        except ValueError:
            pass
    i, j = t.find("["), t.rfind("]")
    if i >= 0 and j > i:
        return json.loads(t[i:j + 1])
    raise ValueError("resposta não contém JSON")


def validar(dados, itens):
    por_id = {it["id"]: it for it in itens}
    por_topico = {it.get("topico", ""): it for it in itens}
    cards = dados.get("cards") if isinstance(dados, dict) else dados
    if not isinstance(cards, list):
        raise ValueError("JSON sem lista de cards")
    saida = []
    for c in cards:
        if not isinstance(c, dict):
            continue
        frase = str(c.get("frase", "")).strip()
        if not frase:
            continue
        usados = []
        for u in c.get("itens") or []:
            if not isinstance(u, dict):
                continue
            it = por_id.get(str(u.get("id", ""))) or por_topico.get(str(u.get("topico", "")))
            if not it:
                continue
            usados.append({"id": it["id"], "topico": it.get("topico", ""),
                           "na_frase": str(u.get("na_frase", "")).strip(),
                           "funcao": str(u.get("funcao", "")).strip()})
        saida.append({"frase": frase,
                      "leitura": str(c.get("leitura", "")).strip(),
                      "romaji": str(c.get("romaji", "")).strip(),
                      "traducao": str(c.get("traducao", "")).strip(),
                      "itens": usados})
    if not saida:
        raise ValueError("nenhuma frase válida na resposta")
    return saida


def gerar(itens, quantidade):
    """Devolve (cards, nome_do_gerador). Lanca RuntimeError com o motivo de cada falha."""
    cfg = config()
    prompt = montar_prompt(itens, quantidade)
    falhas = []
    for metodo in cfg["ordem"]:
        f = METODOS.get(metodo)
        if not f:
            continue
        try:
            print(f"[frases] tentando {NOMES[metodo]}...", flush=True)
            texto = f(cfg, prompt)
            cards = validar(extrair_json(texto), itens)
            print(f"[frases] ok: {len(cards)} cards via {NOMES[metodo]}", flush=True)
            return cards, NOMES[metodo]
        except Exception as e:
            print(f"[frases] {NOMES[metodo]} falhou: {e}", flush=True)
            falhas.append(f"{NOMES[metodo]}: {e}")
    raise RuntimeError(" | ".join(falhas) or "nenhum gerador configurado")
