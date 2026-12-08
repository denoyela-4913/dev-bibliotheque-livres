#!/usr/bin/env python3
"""Petit serveur local SANS cache navigateur (python -m http.server laisse le navigateur garder d'anciens .js / .css,
ce qui mélange vieux et nouveaux scripts après une mise à jour du site).   python3 tools/serve.py [port]"""
import http.server, os, sys, functools

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class NoCache(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control', 'no-store, max-age=0')
        super().end_headers()

    def log_message(self, *a):
        pass


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    handler = functools.partial(NoCache, directory=ROOT)
    with http.server.ThreadingHTTPServer(('', port), handler) as srv:
        print(f'→ http://localhost:{port}   (Ctrl+C pour arrêter)')
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
