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
    "ordem": ["agy-stream", "agy-print", "claude", "gemini"],
    "agy": {"caminho": "agy", "modelo": "", "timeout_segundos": 300},
    "claude": {"caminho": "claude", "modelo": "", "timeout_segundos": 360},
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
        os.path.join(home, ".claude", "local"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "claude"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "AnthropicClaude"),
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
        "claude": achar(cfg["claude"]["caminho"]),
        "ordem": cfg["ordem"],
    }


# ---------------------------------------------------------------- prompt

def montar_prompt(itens, quantidade, confusoes=None, verdes=None):
    dados = [{k: it.get(k, "") for k in
              ("id", "topico", "leitura", "significado", "estrutura", "uso", "categoria", "jlpt")}
             for it in itens]
    dados = [{k: v for k, v in d.items() if v} for d in dados]
    return (
        "Você é um professor nativo de japonês preparando flashcards para um estudante brasileiro.\n"
        f"Crie exatamente {quantidade} frases em japonês usando os itens de estudo abaixo.\n\n"
        "ITENS DE ESTUDO (JSON):\n" + json.dumps(dados, ensure_ascii=False) + "\n\n"
        + _secao_verdes(verdes) +
        "REGRAS:\n"
        "1. Cada frase usa de 1 a 3 desses itens. Todos os itens devem aparecer em pelo menos uma frase. "
        "Toda frase precisa ter pelo menos 1 item de estudo.\n"
        "2. As frases devem fazer sentido e ser naturais: algo que um japonês realmente diria no dia a dia "
        "(conversa, trabalho, loja, casa, escola, mensagens). Nada de frases artificiais de livro.\n"
        "3. O item foi cadastrado na forma de dicionário/base, mas na frase ele pode (e deve, quando natural) "
        "aparecer conjugado: passado, negativa, forma -te, forma educada -masu, potencial, volitiva, "
        "condicional, adjetivo no passado etc. Varie as formas entre as frases.\n"
        "4. Se o item for um ponto gramatical (ex.: 〜てしまう), use-o seguindo a estrutura informada.\n"
        "5. O restante da frase deve usar vocabulário e gramática de nível igual ou mais fácil que o JLPT "
        "dos itens (se não houver nível, prefira N5/N4). Frases curtas: até ~20 caracteres quando possível.\n"
        + ("5b. Para completar cada frase, use pelo menos 2 TÓPICOS QUE O ALUNO JÁ DOMINA (de preferência 3), escolhidos de "
           "acordo com o contexto, em vez de palavras que ele pode não conhecer; varie os tópicos entre as frases. Liste em "
           "\"dominados\" cada um que usou, com \"na_frase\" exatamente como aparece escrito na frase.\n" if verdes else "") +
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
        + (',"dominados":[{"id":"id do tópico dominado","na_frase":"como aparece na frase"}]' if verdes else '')
        + (',"confusoes":[{"na_frase":"kanji/palavra da lista de confusões que aparece na frase",'
           '"similar":"o kanji/palavra parecido com que o aluno confunde",'
           '"leitura_similar":"leitura do parecido em hiragana",'
           '"significado_similar":"significado do parecido em português",'
           '"diferenca":"1 ou 2 frases curtas em português mostrando a diferença entre os dois, de preferência ligada a esta frase"}]'
           if confusoes else '') +
        '}]}'
    )


def _secao_verdes(verdes):
    if not verdes:
        return ""
    lista = [{"id": v["id"], "topico": v.get("topico", ""), "significado": v.get("significado", "")} for v in verdes]
    return ("TÓPICOS QUE O ALUNO JÁ DOMINA (verdes; use bastante para completar as frases e diálogos — é a forma de "
            "reforçar o que ele já sabe):\n"
            + json.dumps(lista, ensure_ascii=False) + "\n\n")


def _raiz_topico(t):
    t = re.sub(r"[（(].*?[)）]", "", str(t or ""))
    return t.strip().lstrip("〜~").rstrip("。")


def dominados_de(brutos, verdes_id, texto):
    """Tópicos verdes que realmente aparecem no texto. Aceita ids ou {"id","na_frase"}."""
    saida, vistos = [], set()
    for x in brutos or []:
        if isinstance(x, dict):
            i, nf = str(x.get("id", "")), str(x.get("na_frase", "")).strip()
        else:
            i, nf = str(x), ""
        v = verdes_id.get(i)
        if not v or i in vistos:
            continue
        top = _raiz_topico(v.get("topico", ""))
        ok = bool(top) and top in texto
        if not ok and nf and nf in texto:
            ok = True
        if not ok and len(top) >= 2 and re.search(r"[ぁ-ゖ]$", top):       # verbo/adjetivo conjugado: 食べる → 食べ
            raiz = top[:-1] if not top.endswith("する") else top[:-2]
            ok = len(raiz) >= 1 and re.search(r"[㐀-鿿々]", raiz) is not None and raiz in texto or (len(raiz) >= 2 and raiz in texto)
        if ok:
            vistos.add(i)
            saida.append({"id": i, "topico": v.get("topico", ""), **({"na_frase": nf} if nf and nf in texto else {})})
    return saida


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


def via_claude(cfg, prompt):
    """Claude Code em modo não interativo (claude -p). O pedido vai pela entrada padrão."""
    exe = achar(cfg["claude"]["caminho"])
    if not exe:
        raise RuntimeError("claude (Claude Code) não encontrado")
    cmd = [exe, "-p", "Siga as instrucoes recebidas pela entrada padrao. Responda somente com o JSON pedido, sem usar ferramentas.",
           "--output-format", "json"]
    if cfg["claude"].get("modelo"):
        cmd += ["--model", cfg["claude"]["modelo"]]
    out, err = _rodar(cmd, prompt, cfg["claude"]["timeout_segundos"])
    try:
        env = json.loads(out)
    except ValueError:
        return out
    if isinstance(env, list):  # algumas versões devolvem a lista de mensagens
        env = next((m for m in reversed(env) if isinstance(m, dict) and m.get("type") == "result"), {})
    if env.get("is_error") or env.get("subtype", "success") not in ("success", ""):
        raise RuntimeError("claude: " + str(env.get("result") or env.get("subtype") or "erro")[:300])
    r = env.get("structured_output") or env.get("result")
    if not r:
        raise RuntimeError("claude não devolveu texto")
    return r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)


METODOS = {"agy-stream": via_agy_stream, "agy-print": via_agy_print, "claude": via_claude, "gemini": via_gemini}
NOMES = {"agy-stream": "Antigravity (agy)", "agy-print": "Antigravity (agy -p)", "claude": "Claude (Claude Code)", "gemini": "Gemini CLI"}
PREFIXOS = {"agy": ("agy-stream", "agy-print"), "claude": ("claude",), "gemini": ("gemini",)}


def ordem_com_preferencia(cfg, preferir):
    """Coloca o gerador preferido na frente; os outros ficam como reserva."""
    ordem = list(cfg["ordem"])
    for m in METODOS:
        if m not in ordem:
            ordem.append(m)
    pref = [m for m in ordem if m in PREFIXOS.get(preferir or "", ())]
    return pref + [m for m in ordem if m not in pref]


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


def validar(dados, itens, verdes=None):
    verdes_id = {v["id"]: v for v in (verdes or [])}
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
                      "itens": usados,
                      "dominados": dominados_de(c.get("dominados"), verdes_id, frase)})
    if not saida:
        raise ValueError("nenhuma frase válida na resposta")
    return saida


def consultar(prompt, rotulo, validador, preferir=None, fator_tempo=1):
    """Manda o prompt para o primeiro gerador que funcionar (o preferido primeiro, os outros de reserva).
    Devolve (resultado_validado, nome_do_gerador)."""
    cfg = config()
    if fator_tempo != 1:          # pedidos grandes (diálogos) ganham mais tempo
        cfg = {k: (dict(v, timeout_segundos=int(v.get("timeout_segundos", 300) * fator_tempo))
                   if isinstance(v, dict) and "timeout_segundos" in v else v) for k, v in cfg.items()}
    falhas = []
    for metodo in ordem_com_preferencia(cfg, preferir):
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


def gerar(itens, quantidade, confusoes=None, verdes=None, preferir=None):
    """Devolve (cards, nome_do_gerador). Lanca RuntimeError com o motivo de cada falha."""
    prompt = montar_prompt(itens, quantidade, confusoes, verdes)
    return consultar(prompt, "frases", lambda d: validar(d, itens, verdes), preferir)


# ---------------------------------------------------------------- kanji parecidos

def explicar_confusao(a, b, preferir=None):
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

    return consultar(prompt, "parecidos", validador, preferir)


# ---------------------------------------------------------------- cadastro de palavras desconhecidas

CATEGORIAS = ["verbo (godan)", "verbo (ichidan)", "verbo irregular", "verbo (suru)", "verbo auxiliar", "substantivo",
              "adjetivo i", "adjetivo na", "advérbio", "partícula", "conjunção", "contador", "pronome", "sufixo",
              "prefixo", "interjeição", "expressão", "gramática", "kanji"]


def montar_prompt_cadastro(palavras, exemplos):
    dados = [{"palavra": p["texto"], "frase": p.get("frase", ""), "traducao_da_frase": p.get("traducao", "")} for p in palavras]
    return (
        "Você é um professor nativo de japonês cadastrando vocabulário no caderno de estudos de um estudante brasileiro.\n"
        "O aluno marcou, dentro de frases de revisão, palavras/kanji que ele NÃO conhece. Cadastre cada uma como tópico de estudo.\n\n"
        "PALAVRAS MARCADAS (com a frase onde apareceram):\n" + json.dumps(dados, ensure_ascii=False) + "\n\n"
        "EXEMPLOS DE TÓPICOS JÁ CADASTRADOS (siga exatamente este padrão de preenchimento):\n"
        + json.dumps(exemplos, ensure_ascii=False) + "\n\n"
        "REGRAS DO CADERNO:\n"
        "1. \"topico\": a palavra na forma de dicionário/base, escrita como um japonês escreveria (verbos no infinitivo: 食べました → 食べる; "
        "adjetivos na forma base). Se o aluno marcou só um pedaço de palavra, cadastre a palavra inteira que faz sentido no contexto da frase. "
        "Se marcou um kanji isolado que não é palavra sozinho, cadastre a palavra da frase que usa esse kanji.\n"
        "2. Se a palavra marcada estava conjugada, cadastre TAMBÉM, como item separado, o ponto gramatical da conjugação "
        "(ex.: 食べてしまった → 食べる e 〜てしまう), com o tópico começando por 〜 e categoria \"gramática\". Não crie itens de "
        "conjugações básicas demais (ます, た, て, ない).\n"
        "3. \"leitura\": em hiragana quando o tópico tem kanji; em romaji (Hepburn, vogais longas dobradas: koohii) quando o tópico é só kana.\n"
        "4. \"significado\": tradução curta em português do Brasil (vários sentidos separados por ; ).\n"
        "5. \"estrutura\": como a palavra se encaixa na frase (ex.: \"〜を食べる\", \"[Verbo na forma -te] + しまう\", \"[subst.] + が + 好き\").\n"
        "6. \"uso\": quando usar, em português, com uma frase de exemplo curta em japonês.\n"
        "7. \"categoria\": uma destas: " + ", ".join(CATEGORIAS) + ".\n"
        "8. \"jlpt\": N5, N4, N3, N2 ou N1 (o nível mais provável) ou \"\" se não for do JLPT.\n"
        "9. \"sons\": para cada kanji do tópico, uma linha \"K: ON1・ON2 ／ kun1・kun2\" com on'yomi em katakana e kun'yomi em hiragana "
        "com o okurigana entre parênteses (ex.: \"食: ショク・ジキ ／ た(べる)・く(う)\"), linhas separadas por \\n. \"\" se não tiver kanji.\n"
        "10. \"origem\": a palavra exatamente como o aluno marcou.\n\n"
        "Responda SOMENTE com um JSON válido, sem markdown e sem usar ferramentas, no formato:\n"
        '{"itens":[{"topico":"","leitura":"","significado":"","estrutura":"","uso":"","categoria":"","jlpt":"","sons":"","origem":""}]}'
    )


def cadastrar_palavras(palavras, exemplos, preferir="claude"):
    """Devolve (itens_no_formato_do_sistema, nome_do_gerador)."""
    def validador(d):
        lista = d.get("itens") if isinstance(d, dict) else d
        if not isinstance(lista, list):
            raise ValueError("JSON sem lista de itens")
        out = []
        for it in lista:
            if not isinstance(it, dict):
                continue
            top = str(it.get("topico", "")).strip()
            sig = str(it.get("significado", "")).strip()
            if not top or not sig:
                continue
            jl = str(it.get("jlpt", "")).strip().upper()
            out.append({"topico": top, "leitura": str(it.get("leitura", "")).strip(), "significado": sig,
                        "estrutura": str(it.get("estrutura", "")).strip(), "uso": str(it.get("uso", "")).strip(),
                        "categoria": str(it.get("categoria", "")).strip(),
                        "jlpt": jl if jl in ("N1", "N2", "N3", "N4", "N5") else "",
                        "sons": str(it.get("sons", "")).replace("\\n", "\n").strip(),
                        "origem": str(it.get("origem", "")).strip()})
        if not out:
            raise ValueError("nenhum item válido na resposta")
        return out
    return consultar(montar_prompt_cadastro(palavras, exemplos), "cadastro", validador, preferir)


# ---------------------------------------------------------------- questões de múltipla escolha

TIPOS_QUIZ = ("correta", "incorreta", "lacuna")
ENUNCIADOS = {"correta": "Qual destas frases está gramaticalmente correta?",
              "incorreta": "Qual destas frases está INCORRETA?",
              "lacuna": "Complete o espaço com a opção correta."}


def montar_prompt_quiz(itens, quantidade, verdes=None):
    dados = [{k: it.get(k, "") for k in
              ("id", "topico", "leitura", "significado", "estrutura", "uso", "categoria", "jlpt")}
             for it in itens]
    dados = [{k: v for k, v in d.items() if v} for d in dados]
    return (
        "Você é um professor nativo de japonês criando questões de múltipla escolha para um estudante brasileiro.\n"
        f"Crie exatamente {quantidade} questões que treinam o USO CORRETO dos itens de estudo abaixo dentro da frase.\n\n"
        "ITENS DE ESTUDO (JSON):\n" + json.dumps(dados, ensure_ascii=False) + "\n\n"
        + _secao_verdes(verdes) +
        "TIPOS DE QUESTÃO (misture os três em proporções parecidas):\n"
        "• \"correta\": 4 frases quase idênticas; só UMA está gramaticalmente correta e natural. As outras 3 diferem por um "
        "detalhe mínimo ligado ao item estudado (partícula, conjugação, forma do verbo/adjetivo, ordem, palavra parecida), "
        "para confundir quem não domina a estrutura.\n"
        "• \"incorreta\": 4 frases parecidas usando o item; TRÊS estão corretas e naturais e só UMA tem um erro gramatical "
        "sutil ligado ao item estudado. A resposta é a frase errada.\n"
        "• \"lacuna\": uma frase com um espaço ＿＿＿ e 4 opções curtas para preencher; as opções são variações mínimas do "
        "item (formas, conjugações, partículas ou palavras parecidas). Só uma completa a frase corretamente.\n\n"
        "REGRAS:\n"
        "1. Toda questão testa pelo menos 1 item de estudo; todos os itens devem aparecer em pelo menos uma questão.\n"
        "2. Frases curtas, naturais, do dia a dia; vocabulário do mesmo nível JLPT dos itens ou mais fácil.\n"
        "3. As opções erradas devem estar realmente erradas (não apenas pouco comuns) e a certa deve ser inequívoca. "
        "As 4 opções precisam ser diferentes entre si.\n"
        "4. Varie a posição da resposta certa entre as questões.\n"
        "5. Em \"explicacoes\", explique em português, para CADA opção, por que ela está certa ou errada (curto).\n"
        "6. Em \"frase\" coloque a frase correta completa: no tipo correta, a opção certa; no tipo incorreta, a versão "
        "CORRIGIDA da frase errada; no tipo lacuna, a frase com o espaço preenchido. \"leitura\", \"romaji\", \"traducao\", "
        "\"furigana\" e \"itens\" se referem a essa frase.\n"
        "7. Em \"furigana\", liste cada kanji da frase, na ordem, com a leitura que ele tem NESTA frase "
        "(ex.: [[\"三\",\"さん\"],[\"十\",\"じゅっ\"],[\"分\",\"ぷん\"]]); leituras especiais como 今日 vão inteiras: [\"今日\",\"きょう\"].\n"
        + ("8. Em cada questão, use pelo menos 2 tópicos que o aluno já domina (lista acima) para completar a frase e as "
           "alternativas, variando entre as questões, e liste-os em \"dominados\" com \"na_frase\" como aparecem na frase.\n"
           if verdes else "") +
        "\nResponda SOMENTE com um JSON válido, sem markdown e sem usar ferramentas, neste formato:\n"
        '{"questoes":[{"tipo":"correta | incorreta | lacuna",'
        '"enunciado":"a pergunta em português",'
        '"lacuna":"a frase com ＿＿＿ (só no tipo lacuna; nos outros, \\"\\")",'
        '"opcoes":["opção 1","opção 2","opção 3","opção 4"],'
        '"resposta":0,'
        '"explicacoes":["por que a opção 1 está certa/errada","…","…","…"],'
        '"frase":"a frase correta completa","leitura":"a frase em hiragana","romaji":"a frase em romaji",'
        '"traducao":"tradução natural em português do Brasil",'
        '"furigana":[["kanji","leitura nesta frase"]],'
        '"itens":[{"id":"id do item testado","na_frase":"como aparece na frase","funcao":"o que a questão testa sobre esse item"}]'
        + (',"dominados":[{"id":"id","na_frase":"como aparece"}]' if verdes else '') +
        '}]}\n'
        "(\"resposta\" é o índice 0 a 3 da opção que responde à pergunta; no tipo incorreta, é o índice da frase ERRADA.)"
    )


def validar_quiz(dados, itens, verdes=None):
    lista = dados.get("questoes") if isinstance(dados, dict) else dados
    if not isinstance(lista, list):
        raise ValueError("JSON sem lista de questões")
    saida = []
    for q in lista:
        if not isinstance(q, dict):
            continue
        tipo = str(q.get("tipo", "")).strip().lower()
        if tipo not in TIPOS_QUIZ:
            continue
        ops = [str(o).strip() for o in (q.get("opcoes") or [])]
        if len(ops) != 4 or not all(ops) or len(set(ops)) != 4:
            continue
        try:
            resp = int(q.get("resposta"))
        except (TypeError, ValueError):
            continue
        if not 0 <= resp <= 3:
            continue
        lac = ""
        if tipo == "lacuna":
            lac = re.sub(r"[＿_]{2,}|＿|\(\s*\)|（\s*）", "＿＿＿", str(q.get("lacuna", "")).strip())
            if "＿＿＿" not in lac:
                continue
        frase = str(q.get("frase", "")).strip() or (ops[resp] if tipo == "correta" else "")
        if not frase:
            continue
        exps = [str(e).strip() for e in (q.get("explicacoes") or [])][:4]
        exps += [""] * (4 - len(exps))
        try:
            base = validar({"cards": [{**q, "frase": frase, "confusoes": []}]}, itens, verdes)[0]
        except ValueError:
            continue
        base.update({"tipo": tipo, "enunciado": str(q.get("enunciado", "")).strip() or ENUNCIADOS[tipo],
                     "lacuna": lac, "opcoes": ops, "resposta": resp, "explicacoes": exps})
        saida.append(base)
    if not saida:
        raise ValueError("nenhuma questão válida na resposta")
    return saida


def gerar_quiz(itens, quantidade, verdes=None, preferir=None):
    prompt = montar_prompt_quiz(itens, quantidade, verdes)
    return consultar(prompt, "quiz", lambda d: validar_quiz(d, itens, verdes), preferir)


# ---------------------------------------------------------------- conselho de estudo (estatísticas)

def aconselhar(resumo, ids_validos, preferir=None):
    """Lê o resumo das estatísticas e devolve um plano de estudo."""
    prompt = (
        "Você é um professor nativo de japonês e coach de estudos de um estudante brasileiro.\n"
        "Abaixo estão as estatísticas reais das revisões dele (respostas certas/erradas por tópico, por categoria "
        "gramatical, por nível JLPT, por modo de treino e tipo de questão, o radar de memória com tópicos esquecendo, "
        "e kanji que ele confunde). Analise e diga O QUE ele deve estudar agora e COMO.\n\n"
        "ESTATÍSTICAS (JSON):\n" + json.dumps(resumo, ensure_ascii=False) + "\n\n"
        "REGRAS:\n"
        "1. Baseie-se nos números: priorize erros frequentes, taxas de erro altas com várias tentativas e tópicos "
        "esquecendo. Ignore tópicos com 1 erro isolado se houver problemas maiores.\n"
        "2. Procure padrões (ex.: erra sempre partículas, ou conjugações na forma -te, ou um nível JLPT) e explique-os.\n"
        "3. Dê de 2 a 5 prioridades. Em cada uma, \"ids\" são os ids dos tópicos do resumo a revisar (só ids que "
        "aparecem nas estatísticas) e \"modo\" é o modo de treino mais útil: flash (flashcards), montar (montar frases), "
        "quiz (múltipla escolha) ou escuta (diálogos para treinar a compreensão auditiva).\n"
        "4. \"como_estudar\": dicas concretas e curtas, com um exemplo em japonês quando ajudar.\n"
        "5. Escreva em português do Brasil, tom encorajador e direto.\n\n"
        "Responda SOMENTE com um JSON válido, sem markdown e sem usar ferramentas, neste formato:\n"
        '{"diagnostico":"2 a 4 frases sobre o momento atual do aluno",'
        '"prioridades":[{"assunto":"título curto","ids":["id"],"motivo":"por que isto agora (cite os números)",'
        '"como_estudar":"o que fazer","modo":"flash | montar | quiz | escuta"}],'
        '"plano":[{"dia":"Dia 1","atividade":"o que fazer nesse dia (10–20 min)"}],'
        '"dica":"uma dica final curta"}'
    )

    def validador(d):
        if not isinstance(d, dict) or not str(d.get("diagnostico", "")).strip():
            raise ValueError("resposta sem diagnóstico")
        prios = []
        for p in d.get("prioridades") or []:
            if not isinstance(p, dict) or not str(p.get("assunto", "")).strip():
                continue
            modo = str(p.get("modo", "")).strip().lower()
            prios.append({"assunto": str(p["assunto"]).strip(),
                          "ids": [str(i) for i in (p.get("ids") or []) if str(i) in ids_validos][:20],
                          "motivo": str(p.get("motivo", "")).strip(),
                          "como_estudar": str(p.get("como_estudar", "")).strip(),
                          "modo": modo if modo in ("flash", "montar", "quiz", "escuta") else "quiz"})
        plano = [{"dia": str(x.get("dia", "")).strip(), "atividade": str(x.get("atividade", "")).strip()}
                 for x in (d.get("plano") or []) if isinstance(x, dict) and x.get("atividade")][:7]
        return {"diagnostico": str(d["diagnostico"]).strip(), "prioridades": prios[:5], "plano": plano,
                "dica": str(d.get("dica", "")).strip()}

    return consultar(prompt, "conselho", validador, preferir)


# ---------------------------------------------------------------- escuta (diálogos no estilo do JLPT 聴解)

def montar_prompt_escuta(itens, plano, verdes=None):
    dados = [{k: it.get(k, "") for k in
              ("id", "topico", "leitura", "significado", "estrutura", "uso", "categoria", "jlpt")}
             for it in itens]
    dados = [{k: v for k, v in d.items() if v} for d in dados]
    niveis = sorted({str(it.get("jlpt", "")).upper() for it in itens if it.get("jlpt")})
    return (
        "Você é um professor nativo de japonês que elabora a prova de compreensão auditiva (聴解) do JLPT.\n"
        f"Crie exatamente {len(plano)} questões de escuta para um estudante brasileiro. Cada questão é um DIÁLOGO entre "
        "um homem (M) e uma mulher (F) que será lido por vozes sintéticas; o aluno só OUVE o diálogo e depois responde.\n\n"
        "ITENS DE ESTUDO (JSON):\n" + json.dumps(dados, ensure_ascii=False) + "\n\n"
        "PLANO (quais itens cada questão deve usar, de forma natural e audível no diálogo):\n"
        + json.dumps(plano, ensure_ascii=False) + "\n\n"
        + _secao_verdes(verdes) +
        "COMO É CADA QUESTÃO:\n"
        "• \"situacao\": a frase do narrador antes do diálogo, no estilo do JLPT. Ex.: 「駅で男の人と女の人が話しています。」\n"
        "• \"pergunta\": a pergunta em japonês que o narrador faz antes e depois do diálogo. Varie entre: o que o homem/a mulher "
        "vai fazer (このあと何をしますか), fez, foi fazer, por que, quando, onde, quanto, qual coisa/pessoa escolheu, ou algo "
        "sobre alguém/algo de quem eles falam.\n"
        "• \"falas\": o diálogo. Entre 3 e 6 falas do homem E entre 3 e 6 falas da mulher (contando separado), alternando de "
        "forma natural. Assunto do cotidiano (compras, trabalho, escola, viagem, restaurante, casa, amigos, transporte, "
        "consultório, correio, banco, festa, mudança...). Japonês falado e natural (話し言葉), com あいづち quando couber.\n"
        "• O diálogo deve fazer ZIGUE-ZAGUE para testar a compreensão de verdade, como no JLPT: citar várias opções e "
        "descartá-las, mudar de plano no meio (やっぱり…, それより…, あ、でも…), corrigir uma informação, recusar com "
        "indireta (ちょっと…), condições, horários ou números que mudam. TODAS as 4 alternativas devem aparecer ou ser "
        "sugeridas no diálogo, e as 3 erradas devem parecer certas para quem ouviu só uma parte. A resposta certa só fica "
        "clara para quem acompanhou o diálogo inteiro; nunca deixe a resposta literal na última fala sem contexto.\n"
        "• \"opcoes\": 4 alternativas curtas em japonês (frases ou expressões), diferentes entre si, mesmo formato.\n"
        "• \"resposta\": índice 0 a 3 da alternativa certa (varie a posição entre as questões).\n"
        "• \"chave\": índices (a partir de 0) das falas que decidem a resposta.\n"
        "• \"armadilhas\": para cada fala que leva a uma alternativa errada: {\"fala\": índice, \"opcao\": índice da alternativa "
        "errada, \"explicacao\": em português, por que engana}.\n"
        "• \"explicacao\": em português, como chegar à resposta (cite o trecho decisivo).\n"
        "• Em cada fala: \"texto\" com kanji normal, \"leitura\" toda em hiragana (exatamente a mesma fala, incluindo "
        "números lidos por extenso), \"traducao\" em português do Brasil.\n"
        "• \"itens\": os itens de estudo usados, com \"na_frase\" exatamente como aparecem no texto e \"funcao\" (português: "
        "o que significam ali).\n\n"
        "REGRAS:\n"
        f"1. Nível do vocabulário e da gramática: {', '.join(niveis) if niveis else 'o dos itens'} ou mais fácil, "
        "exceto os próprios itens de estudo.\n"
        "2. Escreva números, horários e preços com algarismos no \"texto\" e por extenso em hiragana na \"leitura\".\n"
        "3. Não use nomes de pessoas reais famosas. Nomes comuns (田中さん, 山田さん...) podem aparecer.\n"
        "4. Sem marcações de palco, sem parênteses, sem emojis dentro das falas: só o que é dito.\n"
        + ("5. OBRIGATÓRIO: cada diálogo usa NO MÍNIMO 5 tópicos diferentes que o aluno já domina (lista acima), além "
           "dos itens do plano, espalhados pelas falas e escolhidos de acordo com o assunto; varie os tópicos entre os "
           "diálogos. Liste cada um em \"dominados\" com \"na_frase\" exatamente como aparece no texto das falas.\n"
           if verdes else "") +
        "\nResponda SOMENTE com um JSON válido, sem markdown e sem usar ferramentas, neste formato:\n"
        '{"questoes":[{"tema":"assunto em português (2 a 5 palavras)","situacao":"…","pergunta":"…",'
        '"pergunta_pt":"a pergunta em português",'
        '"falas":[{"quem":"M","texto":"…","leitura":"…","traducao":"…"},{"quem":"F","texto":"…","leitura":"…","traducao":"…"}],'
        '"opcoes":["…","…","…","…"],"opcoes_pt":["…","…","…","…"],"resposta":0,"chave":[3],'
        '"armadilhas":[{"fala":1,"opcao":2,"explicacao":"…"}],"explicacao":"…",'
        '"itens":[{"id":"id do item","na_frase":"…","funcao":"…"}]'
        + (',"dominados":[{"id":"id do tópico dominado","na_frase":"como aparece no texto"}]' if verdes else '') +
        '}]}'
    )


def validar_escuta(dados, itens, verdes=None):
    lista = dados.get("questoes") if isinstance(dados, dict) else dados
    if not isinstance(lista, list):
        raise ValueError("JSON sem lista de questões")
    por_id = {it["id"]: it for it in itens}
    por_topico = {it.get("topico", ""): it for it in itens}
    verdes_id = {v["id"]: v for v in (verdes or [])}
    saida, motivos = [], []
    for q in lista:
        if not isinstance(q, dict):
            continue
        falas = []
        for f in q.get("falas") or []:
            if not isinstance(f, dict):
                continue
            quem = str(f.get("quem", "")).strip().upper()[:1]
            quem = {"男": "M", "H": "M", "女": "F", "W": "F"}.get(quem, quem)
            txt = re.sub(r"^(男|女|男の人|女の人)\s*[:：]\s*", "", str(f.get("texto", "")).strip())
            if quem not in ("M", "F") or not txt:
                continue
            falas.append({"quem": quem, "texto": txt, "leitura": str(f.get("leitura", "")).strip(),
                          "traducao": str(f.get("traducao", "")).strip()})
        nm, nf = sum(f["quem"] == "M" for f in falas), sum(f["quem"] == "F" for f in falas)
        if not (3 <= nm <= 6 and 3 <= nf <= 6):
            motivos.append(f"diálogo com {nm} falas do homem e {nf} da mulher")
            continue
        ops = [str(o).strip() for o in (q.get("opcoes") or [])]
        if len(ops) != 4 or not all(ops) or len(set(ops)) != 4:
            motivos.append("alternativas inválidas")
            continue
        try:
            resp = int(q.get("resposta"))
        except (TypeError, ValueError):
            continue
        if not 0 <= resp <= 3 or not str(q.get("pergunta", "")).strip():
            continue
        tudo = "".join(f["texto"] for f in falas)
        usados = []
        for u in q.get("itens") or []:
            if not isinstance(u, dict):
                continue
            it = por_id.get(str(u.get("id", ""))) or por_topico.get(str(u.get("topico", "")))
            if not it or any(x["id"] == it["id"] for x in usados):
                continue
            nf_ = str(u.get("na_frase", "")).strip()
            usados.append({"id": it["id"], "topico": it.get("topico", ""),
                           "na_frase": nf_ if nf_ in tudo else "", "funcao": str(u.get("funcao", "")).strip()})
        if not usados:
            motivos.append("diálogo sem os itens de estudo")
            continue
        n = len(falas)
        chave = sorted({int(x) for x in (q.get("chave") or []) if str(x).lstrip("-").isdigit() and 0 <= int(x) < n})
        arms = []
        for a in q.get("armadilhas") or []:
            if not isinstance(a, dict):
                continue
            try:
                fi = int(a.get("fala"))
            except (TypeError, ValueError):
                continue
            if 0 <= fi < n:
                try:
                    oi = int(a.get("opcao"))
                    oi = oi if 0 <= oi <= 3 and oi != resp else -1
                except (TypeError, ValueError):
                    oi = -1
                arms.append({"fala": fi, "opcao": oi, "explicacao": str(a.get("explicacao", "")).strip()})
        opt = [str(o).strip() for o in (q.get("opcoes_pt") or [])][:4]
        opt += [""] * (4 - len(opt))
        saida.append({"tipo": "escuta", "tema": str(q.get("tema", "")).strip(),
                      "situacao": str(q.get("situacao", "")).strip() or "男の人と女の人が話しています。",
                      "pergunta": str(q["pergunta"]).strip(), "pergunta_pt": str(q.get("pergunta_pt", "")).strip(),
                      "falas": falas, "opcoes": ops, "opcoes_pt": opt, "resposta": resp, "chave": chave,
                      "armadilhas": arms, "explicacao": str(q.get("explicacao", "")).strip(), "itens": usados,
                      # campos usados pelas outras telas (estatísticas, "não conheço")
                      "frase": ops[resp], "leitura": "", "romaji": "", "traducao": opt[resp],
                      "dominados": dominados_de(q.get("dominados"), verdes_id, tudo)})
    if verdes and saida:
        minimo = min(4, len(verdes_id))
        bons = [q for q in saida if len(q["dominados"]) >= minimo]
        if bons and len(bons) < len(saida):
            print(f"[escuta] {len(saida) - len(bons)} diálogo(s) descartado(s) por usar menos de {minimo} tópicos verdes", flush=True)
        saida = bons or saida
    if not saida:
        raise ValueError("nenhum diálogo válido na resposta" + (f" ({'; '.join(motivos[:3])})" if motivos else ""))
    return saida


def plano_escuta(itens, quantidade):
    """Distribui 1 ou 2 itens por questão, passando por todos antes de repetir."""
    import random
    ids = [it["id"] for it in itens]
    random.shuffle(ids)
    plano, pos = [], 0
    for k in range(quantidade):
        n = 1 if len(ids) == 1 else random.choice((1, 2, 2))
        grupo = []
        for _ in range(n):
            if pos >= len(ids):
                random.shuffle(ids)
                pos = 0
            if ids[pos] not in grupo:
                grupo.append(ids[pos])
            pos += 1
        plano.append({"questao": k + 1, "ids": grupo})
    return plano


def gerar_escuta(itens, quantidade, verdes=None, preferir=None):
    plano = plano_escuta(itens, quantidade)
    prompt = montar_prompt_escuta(itens, plano, verdes)
    return consultar(prompt, "escuta", lambda d: validar_escuta(d, itens, verdes), preferir,
                     fator_tempo=max(1.5, quantidade / 3))
