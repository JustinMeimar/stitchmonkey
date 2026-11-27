#!/usr/bin/env python3
"""Serves the dashboard on localhost. It syncs at start and again whenever
the fossils' records or scripts, or the dashboard's own sources, change, and
an open page reloads itself after each sync."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
from pathlib import Path
import threading
import time
import traceback

import build

POLL_SECONDS = 3
RELOAD = '''<script>
let served = null;
setInterval(async () => {
  try {
    const now = await (await fetch("/version", { cache: "no-store" })).text();
    if (served !== null && now !== served) location.reload();
    served = now;
  } catch {}
}, 2000);
</script>
'''


def signature():
    """What a sync reads: the six fossils' record directories and scripts,
    the common modules and the dashboard's sources, by modification time."""
    fossils = [build.FOSSILS / name for name in build.FOSSIL_NAMES]
    paths = [*(path for fossil in fossils for path in fossil.glob('records/*')),
             *(path for fossil in fossils for path in fossil.glob('*.py')),
             *build.COMMON.glob('*.py'),
             *(build.HERE / name for name in ('build.py', 'template.html', 'versions.toml'))]
    return sorted((str(path), path.stat().st_mtime_ns) for path in paths if path.exists())


class Page:
    def __init__(self):
        self.lock = threading.Lock()
        self.html = '<p>Syncing...</p>' + RELOAD
        self.version = 0

    def update(self, html):
        with self.lock:
            self.html = html
            self.version += 1


def watch(page):
    seen = None
    while True:
        current = signature()
        if current != seen:
            seen = current
            print(time.strftime('%H:%M:%S'), 'syncing', flush=True)
            try:
                importlib.reload(build.sys.modules["variant"])
                importlib.reload(build)
                page.update(build.render(build.sync(), RELOAD))
            except Exception:
                traceback.print_exc()
        time.sleep(POLL_SECONDS)


def handler(page):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split('?', 1)[0]
            if path == '/':
                body, kind = page.html, 'text/html; charset=utf-8'
            elif path == '/version':
                body, kind = str(page.version), 'text/plain'
            else:
                self.send_error(404)
                return
            data = body.encode()
            self.send_response(200)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('port', type=int, nargs='?', default=8077)
    args = parser.parse_args()
    page = Page()
    threading.Thread(target=watch, args=(page,), daemon=True).start()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), handler(page))
    print(f'http://127.0.0.1:{args.port}/', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
