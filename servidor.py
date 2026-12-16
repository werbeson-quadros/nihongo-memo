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
import re
import urllib.parse

import gerador
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(BASE, "web")
DATA = os.path.join(BASE, "dados.json")
EXEMPLO = os.path.join(BASE, "dados-exemplo.json")
BACKUPS = os.path.join(BASE, "backups")
FRASES = os.path.join(BASE, "frases.json")
CONFUSOES = os.path.join(BASE, "confusoes.json")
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
            exp, nome = gerador.explicar_confusao(c["a"], c["b"])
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
            return self._json(200, gerador.status())
        if p == "/api/confusoes":
            with LOCK:
                return self._json(200, ler_confusoes())
        if p == "/api/frases":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            ids = [i for i in q.get("ids", [""])[0].split(",") if i]
            with LOCK:
                c = ler_frases().get(chave(ids))
            return self._json(200, c) if c else self._json(404, {"erro": "sem frases salvas"})
        return super().do_GET()

    def gerar_frases(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            ids = [str(i) for i in body.get("ids", [])]
            qtd = max(1, min(40, int(body.get("quantidade", 10))))
        except Exception:
            return self._json(400, {"erro": "pedido inválido"})
        with LOCK:
            itens = [it for it in read_data().get("items", []) if str(it.get("id")) in ids]
        if not itens:
            return self._json(400, {"erro": "nenhum item selecionado encontrado"})
        try:
            with LOCK:
                confs = [{"a": c["a"], "b": c["b"]} for c in ler_confusoes()][-80:]
            cards, nome = gerador.gerar(itens, qtd, confs)
        except Exception as e:
            return self._json(502, {"erro": str(e)})
        registro = {"cards": cards, "gerador": nome,
                    "criado": datetime.now().strftime("%Y-%m-%d %H:%M"), "ids": sorted(ids)}
        with LOCK:
            todas = ler_frases()
            todas[chave(ids)] = registro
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
            rev = int(read_data().get("rev", 0)) + 1
            write_data({"rev": rev, "columns": body.get("columns"), "items": body["items"]})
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
        print("Tente outra porta:  python servidor.py 8766")
        sys.exit(1)
    srv.daemon_threads = True
    threading.Thread(target=trabalhador_explicacoes, daemon=True).start()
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
    print("  Gerador de frases:", "Antigravity (agy) encontrado" if st["agy"] else
          ("Gemini CLI encontrado" if st["gemini"] else "agy NAO encontrado (veja config-exemplo.json)"))
    print("  Feche esta janela (ou Ctrl+C) para parar.")
    print("=" * 52)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
