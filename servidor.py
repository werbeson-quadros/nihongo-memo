#!/usr/bin/env python3
"""Nihongo MEMO - servidor local.

Serve a pagina (pasta web/) para toda a rede local e guarda os itens em dados.json.
Uso:  python servidor.py [porta]      (porta padrao: 8765)
"""
import http.server
import json
import os
import shutil
import socket
import sys
import threading
import time
import queue
import random
import re
import urllib.parse

import gerador
import irodori
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(BASE, "web")
DATA = os.path.join(BASE, "dados.json")
EXEMPLO = os.path.join(BASE, "dados-exemplo.json")
BACKUPS = os.path.join(BASE, "backups")
FRASES = os.path.join(BASE, "frases.json")
CONFUSOES = os.path.join(BASE, "confusoes.json")
DESCONHECIDAS = os.path.join(BASE, "desconhecidas.json")
PREFS = os.path.join(BASE, "preferencias.json")
HIST = os.path.join(BASE, "historico.json")       # eventos: mudanças de cor, tópicos novos/removidos, respostas
CONSELHO = os.path.join(BASE, "conselho.json")
VERDES = {"#43a047", "#7cb342"}   # cor verde = tópico que o aluno já domina
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("PORTA", "8765"))
LOCK = threading.Lock()


def read_data():
    try:
        with open(DATA, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return d
    except FileNotFoundError:
        if os.path.exists(EXEMPLO):  # primeira vez: comeca com os itens de exemplo
            with open(EXEMPLO, encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:  # arquivo corrompido: nao apaga, so avisa
        print("Aviso: nao consegui ler dados.json:", e)
    return {"rev": 0, "columns": None, "items": []}


def write_data(d):
    # Backup diario: o primeiro salvamento de cada dia guarda o estado anterior.
    if os.path.exists(DATA):
        os.makedirs(BACKUPS, exist_ok=True)
        bk = os.path.join(BACKUPS, "dados-" + datetime.now().strftime("%Y-%m-%d") + ".json")
        if not os.path.exists(bk):
            shutil.copy2(DATA, bk)
    tmp = DATA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    for tentativa in range(10):  # Windows/antivirus as vezes seguram o arquivo
        try:
            os.replace(tmp, DATA)
            return
        except PermissionError:
            time.sleep(0.1 * (tentativa + 1))
    os.replace(tmp, DATA)


def ler_frases():
    try:
        with open(FRASES, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def salvar_frases(d):
    tmp = FRASES + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FRASES)


# ---------------------------------------------------------------- kanji parecidos
CJK = re.compile(r"[\u3400-\u9fff々]")
FILA = queue.Queue()


def ler_confusoes():
    try:
        with open(CONFUSOES, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except Exception:
        return []


def salvar_confusoes(lista):
    tmp = CONFUSOES + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(lista, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CONFUSOES)


def _marcar(cid, **campos):
    with LOCK:
        lista = ler_confusoes()
        for c in lista:
            if c["id"] == cid:
                c.update(campos)
        salvar_confusoes(lista)


def ler_json(caminho, padrao):
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return padrao


def salvar_json(caminho, dados):
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


# ---------------------------------------------------------------- histórico (estatísticas)
def agora_iso():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def anexar_eventos(evs):
    """Acrescenta eventos ao historico.json (chamar com LOCK)."""
    if not evs:
        return
    h = ler_json(HIST, [])
    if not isinstance(h, list):
        h = []
    h.extend(evs)
    salvar_json(HIST, h)


def eventos_da_lista(velha, nova):
    """Compara a lista antiga com a nova e gera eventos de cor / novo / removido."""
    ts = agora_iso()
    antes = {str(i.get("id")): i for i in velha}
    depois = {str(i.get("id")): i for i in nova}
    evs = []
    for iid, it in depois.items():
        cor = str(it.get("cor", "") or "").lower()
        if iid not in antes:
            evs.append({"t": "novo", "ts": ts, "id": iid, "topico": it.get("topico", ""), "cor": cor})
        else:
            de = str(antes[iid].get("cor", "") or "").lower()
            if de != cor:
                evs.append({"t": "cor", "ts": ts, "id": iid, "topico": it.get("topico", ""), "de": de, "para": cor})
    for iid, it in antes.items():
        if iid not in depois:
            evs.append({"t": "removido", "ts": ts, "id": iid, "topico": it.get("topico", ""),
                        "cor": str(it.get("cor", "") or "").lower()})
    return evs


def preferido():
    g = ler_json(PREFS, {}).get("gerador", "agy")
    return g if g in ("agy", "claude", "gemini") else "agy"


# ---------------------------------------------------------------- palavras desconhecidas (lista oculta)
def ler_desc():
    d = ler_json(DESCONHECIDAS, {})
    d.setdefault("lista", [])
    d.setdefault("novos", [])
    d.setdefault("job", {"status": "parado"})
    return d


def resumo_desc(d):
    return {"pendentes": len(d["lista"]), "novos": len(d["novos"]), "job": d["job"]}


def _hira(s):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in str(s or ""))


def _norm_topico(t):
    t = re.sub(r"\s*[(（].*?[)）]\s*", "", str(t or ""))
    return re.sub(r"[\s　]", "", t).lstrip("〜～~").rstrip("。")


def _so_kana(t):
    return bool(re.fullmatch(r"[\u3040-\u30ffー〜～・]+", t))


def mesmo_topico(a, b):
    """Duplicado = mesmo tópico (sem 〜/espaços/descrições) com a mesma leitura. Igual à regra da página."""
    ta, tb = _norm_topico(a.get("topico")), _norm_topico(b.get("topico"))
    sem = lambda t: t[:-2] if len(t) > 2 and t.endswith("する") and re.search(r"[\u3400-\u9fff]", t[:-2]) else t  # 案内する = 案内
    if not ta or not tb or (ta != tb and sem(ta) != sem(tb)):
        return False
    if _so_kana(ta):
        return True
    leit = lambda x: (lambda h: h if re.fullmatch(r"[\u3040-\u30ffー・]+", h) else "")(_hira(_norm_topico(x.get("leitura"))))
    la, lb = leit(a), leit(b)
    lsem = lambda l: l[:-2] if len(l) > 2 and l.endswith("する") else l
    return not la or not lb or lsem(la) == lsem(lb)


def trabalhador_cadastro():
    """Manda a lista oculta para o Claude cadastrar no padrão do sistema."""
    with LOCK:
        d = ler_desc()
        lote = d["lista"][:40]
        dados = read_data()
    ids_lote = {p["id"] for p in lote}
    # exemplos reais do caderno, para o Claude copiar o padrão de preenchimento
    itens = dados.get("items", [])
    exemplos = []
    for cat in ("verbo (godan)", "substantivo", "adjetivo na", "gramática", "advérbio"):
        it = next((i for i in itens if i.get("categoria") == cat and i.get("uso") and i.get("estrutura")), None)
        if it:
            exemplos.append({k: it.get(k, "") for k in ("topico", "leitura", "significado", "estrutura", "uso", "categoria", "jlpt", "sons")})
    try:
        novos, nome = gerador.cadastrar_palavras(lote, exemplos, "claude")
    except Exception as e:
        with LOCK:
            d = ler_desc()
            d["job"] = {"status": "erro", "msg": str(e)[:600], "fim": datetime.now().strftime("%H:%M")}
            salvar_json(DESCONHECIDAS, d)
        return
    with LOCK:
        d = ler_desc()
        existentes = list(read_data().get("items", [])) + list(d["novos"])
        aceitos, repetidos = [], []
        for n, it in enumerate(novos):
            if not _norm_topico(it["topico"]) or any(mesmo_topico(it, e) for e in existentes):
                repetidos.append(it["topico"])
                continue
            existentes.append(it)
            it["id"] = "n" + datetime.now().strftime("%y%m%d%H%M%S") + f"{n:02d}"
            it["cor"] = ""
            it.pop("origem", None)
            aceitos.append(it)
        d["novos"].extend(aceitos)
        d["lista"] = [p for p in d["lista"] if p["id"] not in ids_lote]
        d["job"] = {"status": "ok", "gerador": nome, "adicionados": [i["topico"] for i in aceitos],
                    "repetidos": repetidos, "fim": datetime.now().strftime("%H:%M")}
        salvar_json(DESCONHECIDAS, d)


def trabalhador_explicacoes():
    """Gera as explicações das confusões uma de cada vez (um agy por vez)."""
    while True:
        cid = FILA.get()
        with LOCK:
            c = next((x for x in ler_confusoes() if x["id"] == cid), None)
        if not c:
            continue
        _marcar(cid, status="gerando", erro="")
        try:
            exp, nome = gerador.explicar_confusao(c["a"], c["b"], preferido())
            _marcar(cid, status="ok", explicacao=exp, gerador=nome)
        except Exception as e:
            _marcar(cid, status="erro", erro=str(e)[:500])


def chave(ids):
    return ",".join(sorted(set(ids)))


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".woff2": "font/woff2",
        ".woff": "font/woff",
        ".ttf": "font/ttf",
        ".otf": "font/otf",
    }

    def __init__(self, *a, **k):
        super().__init__(*a, directory=WEB, **k)

    def log_message(self, *a):
        pass

    def end_headers(self):
        p = self.path.split("?")[0]
        if p.startswith("/fonts/") and not p.endswith(".css"):
            self.send_header("Cache-Control", "public, max-age=31536000")
        else:
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/api/data":
            with LOCK:
                d = read_data()
            return self._json(200, d)
        if p == "/api/gerador":
            st = gerador.status()
            st["preferido"] = preferido()
            return self._json(200, st)
        if p in ("/api/frases/aleatorias", "/api/frases/contagem"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            with LOCK:
                todas = ler_json(FRASES, {})
            pools = {"": [], "quiz": [], "escuta": []}
            vistos = set()
            for k, reg in todas.items():
                suf = k.rsplit("|", 1)[1] if "|" in k else ""
                if suf not in pools or not isinstance(reg, dict):
                    continue
                for c in reg.get("cards") or []:
                    if not isinstance(c, dict):
                        continue
                    marca = suf + "|" + str(c.get("pergunta", "")) + str(c.get("frase", "")) + "|".join(map(str, c.get("opcoes") or []))
                    if marca in vistos:
                        continue
                    vistos.add(marca)
                    pools[suf].append(c)
            if p.endswith("contagem"):
                return self._json(200, {"frases": len(pools[""]), "quiz": len(pools["quiz"]), "escuta": len(pools["escuta"])})
            tp = q.get("tipo", [""])[0]
            tp = tp if tp in pools else ""
            try:
                n = max(1, min(80, int(q.get("n", ["10"])[0])))
            except ValueError:
                n = 10
            lista = pools[tp][:]
            random.shuffle(lista)
            return self._json(200, {"cards": lista[:n], "total": len(lista)})
        if p == "/api/tts/status":
            return self._json(200, irodori.status())
        if p in ("/api/tts", "/api/tts/amostra"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            voz = q.get("voz", [""])[0]
            try:
                if p == "/api/tts/amostra":
                    arq = irodori.amostra(voz)
                    if not arq:
                        return self._json(404, {"erro": "voz ainda não criada"})
                else:
                    arq = irodori.falar(q.get("texto", [""])[0], voz)
            except Exception as e:
                return self._json(503, {"erro": str(e)[-400:]})
            with open(arq, "rb") as f:
                b = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            return self.wfile.write(b)
        if p == "/api/eventos":
            with LOCK:
                h = ler_json(HIST, [])
            return self._json(200, h if isinstance(h, list) else [])
        if p == "/api/conselho":
            with LOCK:
                return self._json(200, ler_json(CONSELHO, {}))
        if p == "/api/desconhecidas":
            with LOCK:
                return self._json(200, resumo_desc(ler_desc()))
        if p == "/api/confusoes":
            with LOCK:
                return self._json(200, ler_confusoes())
        if p == "/api/frases":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            ids = [i for i in q.get("ids", [""])[0].split(",") if i]
            tp = q.get("tipo", [""])[0]
            sufixo = "|" + tp if tp in ("quiz", "escuta") else ""
            with LOCK:
                c = ler_frases().get(chave(ids) + sufixo)
            return self._json(200, c) if c else self._json(404, {"erro": "sem frases salvas"})
        return super().do_GET()

    def gerar_frases(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            ids = [str(i) for i in body.get("ids", [])]
            qtd = max(1, min(40, int(body.get("quantidade", 10))))
            pref = body.get("gerador") or preferido()
            tipo = body.get("tipo") if body.get("tipo") in ("quiz", "escuta") else ""
            quiz = tipo == "quiz"
            if tipo == "escuta":
                qtd = min(qtd, 10)
        except Exception:
            return self._json(400, {"erro": "pedido inválido"})
        with LOCK:
            todos = read_data().get("items", [])
            itens = [it for it in todos if str(it.get("id")) in ids]
            verdes = [it for it in todos if str(it.get("cor", "")).lower() in VERDES and str(it.get("id")) not in ids]
        if not itens:
            return self._json(400, {"erro": "nenhum item selecionado encontrado"})
        try:
            with LOCK:
                confs = [{"a": c["a"], "b": c["b"]} for c in ler_confusoes()][-80:]
            import random
            verdes = random.sample(verdes, min(len(verdes), 120))  # varia os tópicos verdes a cada geração
            if tipo == "escuta":
                cards, nome = gerador.gerar_escuta(itens, qtd, verdes, pref)
                for c in cards:        # um homem e uma mulher sorteados para cada diálogo
                    c["vozes"] = {"M": random.choice(irodori.HOMENS), "F": random.choice(irodori.MULHERES), "N": "n1"}
            elif quiz:
                cards, nome = gerador.gerar_quiz(itens, qtd, verdes, pref)
            else:
                cards, nome = gerador.gerar(itens, qtd, confs, verdes, pref)
        except Exception as e:
            return self._json(502, {"erro": str(e)})
        registro = {"cards": cards, "gerador": nome,
                    "criado": datetime.now().strftime("%Y-%m-%d %H:%M"), "ids": sorted(ids)}
        with LOCK:
            todas = ler_frases()
            todas[chave(ids) + ("|" + tipo if tipo else "")] = registro
            salvar_frases(todas)
        self._json(200, registro)

    def do_PUT(self):
        if self.path.split("?")[0] == "/api/frases":
            return self.gerar_frases()
        if self.path.split("?")[0] != "/api/data":
            return self._json(404, {"erro": "nao encontrado"})
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            if not isinstance(body, dict) or not isinstance(body.get("items"), list):
                raise ValueError
        except Exception:
            return self._json(400, {"erro": "dados invalidos"})
        with LOCK:
            velho = read_data()
            rev = int(velho.get("rev", 0)) + 1
            try:
                evs = eventos_da_lista(velho.get("items", []), body["items"])
            except Exception as e:
                evs = []
                print("Aviso: não consegui comparar as listas para o histórico:", e)
            write_data({"rev": rev, "columns": body.get("columns"), "items": body["items"]})
            try:
                anexar_eventos(evs)
            except Exception as e:
                print("Aviso: não consegui gravar o histórico:", e)
        self._json(200, {"rev": rev})

    def _body(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

    def do_POST(self):
        p = self.path.split("?")[0]
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if p == "/api/confusoes":
            try:
                body = self._body()
                a, b = str(body.get("a", "")).strip(), str(body.get("b", "")).strip()
            except Exception:
                return self._json(400, {"erro": "pedido inválido"})
            if not a or not b or a == b or not CJK.search(a) or not CJK.search(b) or len(a) > 12 or len(b) > 12:
                return self._json(400, {"erro": "escolha kanji diferentes"})
            with LOCK:
                lista = ler_confusoes()
                existe = next((c for c in lista if {c["a"], c["b"]} == {a, b}), None)
                if not existe:
                    cid = datetime.now().strftime("%Y%m%d%H%M%S%f")
                    lista.append({"id": cid, "a": a, "b": b, "criado": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                  "status": "pendente", "explicacao": None, "erro": ""})
                    salvar_confusoes(lista)
                    FILA.put(cid)
                return self._json(200, lista)
        if p == "/api/tts/faltam":
            try:
                falas = self._body().get("falas", [])
                assert isinstance(falas, list)
            except Exception:
                return self._json(400, {"erro": "pedido inválido"})
            if not irodori.instalado():
                return self._json(200, {"faltam": 0, "total": len(falas)})
            return self._json(200, {"faltam": irodori.faltam(falas), "total": len(falas), "erro": irodori._erro["msg"]})
        if p == "/api/tts/pregerar":
            try:
                n = irodori.pre_gerar(self._body().get("falas", [])) if irodori.instalado() else 0
            except Exception as e:
                return self._json(400, {"erro": str(e)})
            return self._json(200, {"na_fila": n})
        if p == "/api/eventos":
            try:
                evs = self._body().get("eventos", [])
                assert isinstance(evs, list)
            except Exception:
                return self._json(400, {"erro": "pedido inválido"})
            limpos = []
            for e in evs[:500]:
                if not isinstance(e, dict) or e.get("t") != "resp":
                    continue
                ts = str(e.get("ts", ""))
                if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", ts):
                    ts = agora_iso()
                try:
                    aud = max(0, min(50, int(e.get("audicoes") or 0)))
                except (TypeError, ValueError):
                    aud = 0
                limpos.append({"t": "resp", "ts": ts, "modo": str(e.get("modo", ""))[:10], "tipo": str(e.get("tipo", ""))[:12],
                               **({"audicoes": aud} if aud else {}),
                               "dif": str(e.get("dif", ""))[:10], "acertou": bool(e.get("acertou")),
                               "itens": [str(x) for x in (e.get("itens") or [])][:10], "frase": str(e.get("frase", ""))[:120]})
            with LOCK:
                anexar_eventos(limpos)
            return self._json(200, {"ok": len(limpos)})
        if p == "/api/conselho":
            try:
                resumo = self._body().get("resumo")
                assert isinstance(resumo, dict)
            except Exception:
                return self._json(400, {"erro": "pedido inválido"})
            with LOCK:
                ids_validos = {str(i.get("id")) for i in read_data().get("items", [])}
            try:
                cons, nome = gerador.aconselhar(resumo, ids_validos, preferido())
            except Exception as e:
                return self._json(502, {"erro": str(e)})
            reg = {"criado": datetime.now().strftime("%Y-%m-%d %H:%M"), "gerador": nome, "conselho": cons}
            with LOCK:
                salvar_json(CONSELHO, reg)
            return self._json(200, reg)
        if p == "/api/preferencias":
            try:
                g = str(self._body().get("gerador", ""))
            except Exception:
                return self._json(400, {"erro": "pedido inválido"})
            if g not in ("agy", "claude", "gemini"):
                return self._json(400, {"erro": "gerador desconhecido"})
            with LOCK:
                pr = ler_json(PREFS, {})
                pr["gerador"] = g
                salvar_json(PREFS, pr)
            return self._json(200, {"preferido": g})
        if p == "/api/desconhecidas":
            try:
                b = self._body()
                texto = str(b.get("texto", "")).strip()
            except Exception:
                return self._json(400, {"erro": "pedido inválido"})
            if not texto or len(texto) > 30:
                return self._json(400, {"erro": "selecione uma palavra"})
            with LOCK:
                d = ler_desc()
                if not any(x["texto"] == texto for x in d["lista"]):
                    d["lista"].append({"id": datetime.now().strftime("%Y%m%d%H%M%S%f"), "texto": texto,
                                       "frase": str(b.get("frase", ""))[:200], "leitura": str(b.get("leitura", ""))[:200],
                                       "traducao": str(b.get("traducao", ""))[:300],
                                       "criado": datetime.now().strftime("%Y-%m-%d %H:%M")})
                    salvar_json(DESCONHECIDAS, d)
                return self._json(200, resumo_desc(d))
        if p == "/api/desconhecidas/cadastrar":
            with LOCK:
                d = ler_desc()
                if d["job"].get("status") == "rodando":
                    return self._json(200, resumo_desc(d))
                if not d["lista"]:
                    return self._json(400, {"erro": "a lista está vazia"})
                d["job"] = {"status": "rodando", "inicio": datetime.now().strftime("%H:%M"), "n": min(40, len(d["lista"]))}
                salvar_json(DESCONHECIDAS, d)
            threading.Thread(target=trabalhador_cadastro, daemon=True).start()
            return self._json(200, resumo_desc(d))
        if p == "/api/desconhecidas/consumir":
            with LOCK:
                d = ler_desc()
                novos, d["novos"] = d["novos"], []
                if d["job"].get("status") in ("ok", "erro"):
                    d["job"]["visto"] = True
                salvar_json(DESCONHECIDAS, d)
            return self._json(200, {"itens": novos, "resumo": resumo_desc(d)})
        if p == "/api/confusoes/explicar":
            cid = q.get("id", [""])[0]
            with LOCK:
                lista = ler_confusoes()
                for c in lista:
                    if c["id"] == cid:
                        c["status"] = "pendente"
                        FILA.put(cid)
                salvar_confusoes(lista)
                return self._json(200, lista)
        return self.do_PUT()

    def do_DELETE(self):
        p = self.path.split("?")[0]
        if p != "/api/confusoes":
            return self._json(404, {"erro": "não encontrado"})
        cid = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id", [""])[0]
        with LOCK:
            lista = [c for c in ler_confusoes() if c["id"] != cid]
            salvar_confusoes(lista)
            return self._json(200, lista)


def ips_locais():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # nao envia nada, so descobre a interface
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                ips.add(ip)
    except Exception:
        pass
    return sorted(ips)


def main():
    if not os.path.isdir(WEB):
        print("Pasta 'web' nao encontrada ao lado do servidor.py")
        sys.exit(1)
    try:
        srv = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    except OSError as e:
        print(f"Nao consegui abrir a porta {PORT}: {e}")
        print("Tente outra porta:  python servidor.py 8770")
        sys.exit(1)
    srv.daemon_threads = True
    threading.Thread(target=trabalhador_explicacoes, daemon=True).start()
    with LOCK:  # um cadastro que ficou pela metade quando o servidor fechou
        d = ler_desc()
        if d["job"].get("status") == "rodando":
            d["job"] = {"status": "erro", "msg": "o servidor foi fechado durante o cadastro; tente de novo"}
            salvar_json(DESCONHECIDAS, d)
    with LOCK:  # explicações que ficaram pela metade na última vez
        pend = [c["id"] for c in ler_confusoes() if c.get("status") in ("pendente", "gerando")]
    for cid in pend:
        FILA.put(cid)
    print("=" * 52)
    print("  Nihongo MEMO rodando!")
    print(f"  Neste computador:  http://localhost:{PORT}")
    for ip in ips_locais():
        print(f"  Na rede (celular): http://{ip}:{PORT}")
    st = gerador.status()
    print("  Antigravity (agy):", "encontrado" if st["agy"] else "NAO encontrado")
    print("  Claude (Claude Code):", "encontrado" if st["claude"] else "NAO encontrado")
    if st["gemini"]:
        print("  Gemini CLI: encontrado (reserva)")
    print("  Irodori-TTS (vozes):", "instalado" if irodori.instalado() else "nao instalado (opcional: instalar_irodori.bat)")
    print("  Feche esta janela (ou Ctrl+C) para parar.")
    print("=" * 52)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
