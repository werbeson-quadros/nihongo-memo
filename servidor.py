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
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(BASE, "web")
DATA = os.path.join(BASE, "dados.json")
EXEMPLO = os.path.join(BASE, "dados-exemplo.json")
BACKUPS = os.path.join(BASE, "backups")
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
        if self.path.split("?")[0] == "/api/data":
            with LOCK:
                d = read_data()
            return self._json(200, d)
        return super().do_GET()

    def do_PUT(self):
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

    do_POST = do_PUT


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
    print("=" * 52)
    print("  Nihongo MEMO rodando!")
    print(f"  Neste computador:  http://localhost:{PORT}")
    for ip in ips_locais():
        print(f"  Na rede (celular): http://{ip}:{PORT}")
    print("  Feche esta janela (ou Ctrl+C) para parar.")
    print("=" * 52)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
