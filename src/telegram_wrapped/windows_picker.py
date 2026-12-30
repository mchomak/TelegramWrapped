"""Open the Windows folder dialog for the local Docker panel."""
import argparse
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .local_ui import _pick_folder


def create_picker_server(import_root, panel_port, port=8767):
    root = Path(import_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError('Import root must be a directory')
    origins = {f'http://{host}:{panel_port}' for host in ('127.0.0.1', 'localhost')}
    picker_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def allowed(self):
            return (self.path == '/pick' and self.headers.get('Origin') in origins
                    and self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}')

        def respond(self, status, result=None):
            payload = json.dumps(result).encode() if result is not None else b''
            self.send_response(status)
            if self.allowed():
                self.send_header('Access-Control-Allow-Origin', self.headers['Origin'])
                self.send_header('Access-Control-Allow-Methods', 'POST')
                self.send_header('Access-Control-Allow-Headers', 'X-TW-Folder-Picker')
                self.send_header('Vary', 'Origin')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            if payload:
                self.wfile.write(payload)

        def do_OPTIONS(self):
            self.respond(204 if self.allowed() else 403)

        def do_POST(self):
            if not self.allowed() or self.headers.get('X-TW-Folder-Picker') != '1':
                return self.respond(403)
            if not picker_lock.acquire(blocking=False):
                return self.respond(409, {'error': 'Диалог выбора папки уже открыт.'})
            try:
                folder = _pick_folder('Выберите папку с выгрузкой Telegram', initialdir=str(root))
                if not folder:
                    return self.respond(200, {'cancelled': True})
                selected = Path(folder).resolve(strict=True)
                if not selected.is_dir() or not selected.is_relative_to(root):
                    return self.respond(400, {'error': 'Выберите папку внутри каталога импорта, с которого открылся диалог.'})
                relative = selected.relative_to(root)
                return self.respond(200, {'directory': relative.as_posix() if relative.parts else ''})
            except Exception:
                return self.respond(500, {'error': 'Не удалось открыть системный диалог или прочитать выбранную папку.'})
            finally:
                picker_lock.release()

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--panel-port', type=int, required=True)
    args = parser.parse_args()
    with create_picker_server(os.environ['TW_WINDOWS_IMPORT_DIR'], args.panel_port) as server:
        server.serve_forever()
