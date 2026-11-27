"""Serve this folder and accept POSTed captures. See README.md here.

Everything is one origin on purpose. Migi's chat window sets
`connect-src 'self'`, so a page can only POST back to where it came
from; serving the Migi checkout, the capture pages and the save endpoint
together is what lets the browser hand finished frames to disk.

    python3 tools/app-capture/serve.py Migi=../Migi SaintHollow=../saint-hollow

Each NAME=PATH is symlinked in so the checkout, the capture pages and the
save endpoint all sit on one origin.
"""
import http.server, os, re, socketserver, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = HERE
CAPS = os.path.join(HERE, "out")        # captures land here
LINKS = os.path.join(HERE, "src")       # checkouts are symlinked here
os.makedirs(CAPS, exist_ok=True)
os.makedirs(LINKS, exist_ok=True)
SAFE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        name = self.path.rsplit("/", 1)[-1]
        if not self.path.startswith("/save/") or not SAFE.match(name):
            self.send_error(400, "bad name")
            return
        n = int(self.headers.get("Content-Length", 0))
        if n > 40_000_000:
            self.send_error(413)
            return
        with open(os.path.join(CAPS, name), "wb") as fh:
            fh.write(self.rfile.read(n))
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = 8198
    for arg in sys.argv[1:]:
        if arg.isdigit():
            port = int(arg)
            continue
        name, _, path = arg.partition("=")
        if not path or not SAFE.match(name):
            sys.exit("expected NAME=PATH (or a port), got %r" % arg)
        link = os.path.join(LINKS, name)
        if os.path.islink(link):
            os.unlink(link)
        os.symlink(os.path.abspath(os.path.expanduser(path)), link)
        print("  /src/%s -> %s" % (name, path))
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    print("serving %s on http://127.0.0.1:%d  (captures land in %s)" % (HERE, port, CAPS))
    with socketserver.ThreadingTCPServer(("127.0.0.1", port), H) as srv:
        srv.serve_forever()
