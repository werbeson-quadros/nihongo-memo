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

def montar_prompt(itens, quantidade, confusoes=None):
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
        "6. Use kanji normalmente, como um japonês escreveria.\n"
        "7. Em \"furigana\", liste cada kanji da frase, na ordem em que aparecem, com a leitura que ele tem NESTA frase "
        "(só a parte do kanji, sem okurigana), atento às mudanças de som: 三十分 → [[\"三\",\"さん\"],[\"十\",\"じゅっ\"],[\"分\",\"ぷん\"]], "
        "友達 → [[\"友\",\"とも\"],[\"達\",\"だち\"]], 食べました → [[\"食\",\"た\"]]. Quando a leitura não se divide por kanji "
        "(今日 = きょう, 明日 = あした), use o grupo inteiro: [\"今日\",\"きょう\"].\n\n"
        + _secao_confusoes(confusoes) +
        "RESPOSTA: responda SOMENTE com um JSON válido, sem markdown, sem comentários e sem usar "
        "ferramentas ou arquivos, exatamente neste formato:\n"
        '{"cards":[{"frase":"frase em japonês",'
        '"leitura":"a frase inteira em hiragana",'
        '"pecas":["a frase dividida em blocos naturais, na ordem certa, sem pontuação: cada substantivo com sua partícula, cada verbo/adjetivo com sua conjugação (ex.: [\"昨日\",\"友達と\",\"ラーメンを\",\"食べました\"]); juntando os blocos deve dar exatamente a frase sem pontuação"],'
        '"furigana":[["kanji (ou grupo de kanji)","leitura em hiragana que ele tem NESTA frase"]],'
        '"romaji":"a frase em romaji",'
        '"traducao":"tradução natural em português do Brasil",'
        '"itens":[{"id":"id do item usado",'
        '"na_frase":"como o item aparece escrito na frase (ex.: 食べた)",'
        '"funcao":"explicação curta em português da função desse item NESTA frase e da forma/conjugação usada"}]'
        + (',"confusoes":[{"na_frase":"kanji/palavra da lista de confusões que aparece na frase",'
           '"similar":"o kanji/palavra parecido com que o aluno confunde",'
           '"leitura_similar":"leitura do parecido em hiragana",'
           '"significado_similar":"significado do parecido em português",'
           '"diferenca":"1 ou 2 frases curtas em português mostrando a diferença entre os dois, de preferência ligada a esta frase"}]'
           if confusoes else '') +
        '}]}'
    )


def _secao_confusoes(confusoes):
    if not confusoes:
        return ""
    pares = "; ".join(f"{c['a']} ↔ {c['b']}" for c in confusoes)
    return ("KANJI QUE O ALUNO CONFUNDE: " + pares + "\n"
            "8. Sempre que uma frase contiver um desses kanji/palavras (de qualquer lado do par), preencha o campo "
            "\"confusoes\" do card com uma entrada para cada parecido, explicando a diferença. Se a frase não "
            "contiver nenhum, deixe \"confusoes\": []. Não force o uso desses kanji.\n\n")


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
        sem_pont = re.sub(r"[。、．，！？!?,.「」『』…\s　]", "", frase)
        pecas = [re.sub(r"[。、．，！？!?,.「」『』…\s　]", "", str(x)) for x in (c.get("pecas") or []) if isinstance(x, str)]
        pecas = [x for x in pecas if x]
        if len(pecas) < 2 or "".join(pecas) != sem_pont:
            pecas = []  # a página divide sozinha
        confs = []
        for x in c.get("confusoes") or []:
            if not isinstance(x, dict):
                continue
            nf, sim = str(x.get("na_frase", "")).strip(), str(x.get("similar", "")).strip()
            if nf and sim and nf in frase and nf != sim:
                confs.append({"na_frase": nf, "similar": sim,
                              "leitura_similar": str(x.get("leitura_similar", "")).strip(),
                              "significado_similar": str(x.get("significado_similar", "")).strip(),
                              "diferenca": str(x.get("diferenca", "")).strip()})
        saida.append({"frase": frase,
                      "pecas": pecas,
                      "furigana": _furigana_ok(frase, c.get("furigana")),
                      "confusoes": confs,
                      "leitura": str(c.get("leitura", "")).strip(),
                      "romaji": str(c.get("romaji", "")).strip(),
                      "traducao": str(c.get("traducao", "")).strip(),
                      "itens": usados})
    if not saida:
        raise ValueError("nenhuma frase válida na resposta")
    return saida


def consultar(prompt, rotulo, validador):
    """Manda o prompt para o primeiro gerador que funcionar (agy, depois gemini).
    Devolve (resultado_validado, nome_do_gerador)."""
    cfg = config()
    falhas = []
    for metodo in cfg["ordem"]:
        f = METODOS.get(metodo)
        if not f:
            continue
        try:
            print(f"[{rotulo}] tentando {NOMES[metodo]}...", flush=True)
            res = validador(extrair_json(f(cfg, prompt)))
            print(f"[{rotulo}] ok via {NOMES[metodo]}", flush=True)
            return res, NOMES[metodo]
        except Exception as e:
            print(f"[{rotulo}] {NOMES[metodo]} falhou: {e}", flush=True)
            falhas.append(f"{NOMES[metodo]}: {e}")
    raise RuntimeError(" | ".join(falhas) or "nenhum gerador configurado")


_KJ = re.compile(r"[\u3400-\u9fff々〆]")


def _furigana_ok(frase, fg):
    """Confere se o furigana cobre todos os kanji da frase, na ordem. Se não, a página calcula sozinha."""
    if not isinstance(fg, list) or not fg:
        return []
    chars, pos, out = list(frase), 0, []
    for par in fg:
        if not isinstance(par, (list, tuple)) or len(par) < 2:
            return []
        t, r = str(par[0]).strip(), str(par[1]).strip()
        while pos < len(chars) and not _KJ.match(chars[pos]):
            pos += 1
        if not t or not r or "".join(chars[pos:pos + len(t)]) != t or not all(_KJ.match(x) for x in t):
            return []
        out.append([t, r])
        pos += len(t)
    while pos < len(chars) and not _KJ.match(chars[pos]):
        pos += 1
    return out if pos >= len(chars) else []


def gerar(itens, quantidade, confusoes=None):
    """Devolve (cards, nome_do_gerador). Lanca RuntimeError com o motivo de cada falha."""
    prompt = montar_prompt(itens, quantidade, confusoes)
    return consultar(prompt, "frases", lambda d: validar(d, itens))


# ---------------------------------------------------------------- kanji parecidos

def explicar_confusao(a, b):
    """Pede ao Antigravity a diferença entre dois kanji/palavras que o aluno confunde."""
    prompt = (
        "Você é um professor nativo de japonês. Um estudante brasileiro confunde "
        f"「{a}」 com 「{b}」.\n"
        "Explique de forma curta e prática como diferenciar os dois (forma/radical, significado, leitura e uso).\n\n"
        "Responda SOMENTE com um JSON válido, sem markdown e sem usar ferramentas, neste formato:\n"
        '{"a":{"texto":"' + a + '","leitura":"leituras principais em hiragana (on e kun, separadas por ・)",'
        '"significado":"significado em português"},'
        '"b":{"texto":"' + b + '","leitura":"leituras principais em hiragana","significado":"significado em português"},'
        '"diferenca":"2 ou 3 frases curtas em português mostrando como diferenciar",'
        '"dica":"uma dica curta para memorizar a diferença (ex.: pelo radical)",'
        '"exemplos":[{"frase":"frase curta e comum com ' + a + '","traducao":"tradução"},'
        '{"frase":"frase curta e comum com ' + b + '","traducao":"tradução"}]}'
    )

    def validador(d):
        if not isinstance(d, dict) or not str(d.get("diferenca", "")).strip():
            raise ValueError("resposta sem 'diferenca'")
        lado = lambda x, t: {"texto": t, "leitura": str((x or {}).get("leitura", "")).strip(),
                             "significado": str((x or {}).get("significado", "")).strip()}
        ex = [{"frase": str(e.get("frase", "")).strip(), "traducao": str(e.get("traducao", "")).strip()}
              for e in (d.get("exemplos") or []) if isinstance(e, dict) and e.get("frase")]
        return {"a": lado(d.get("a"), a), "b": lado(d.get("b"), b),
                "diferenca": str(d["diferenca"]).strip(), "dica": str(d.get("dica", "")).strip(),
                "exemplos": ex[:4]}

    return consultar(prompt, "parecidos", validador)
