"""Loopback-only calendar lab using isolated accounts and the real room allocator."""

from collections import Counter
from contextlib import contextmanager
from io import BytesIO
import json
from pathlib import Path
import secrets
import ssl
import sys
from threading import Event, Lock, Thread
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from flask import Flask, abort, g, jsonify, request, send_from_directory, session
from werkzeug.serving import make_server

from build import build
from portal import install


ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT.parent / 'server'))
from room_state import RoomState
from calendar_rooms import calendar_operation


class LabQuorum:
    def __init__(self):
        self.rows = {}
        self.lock = Lock()

    def transact(self, keys, change):
        with self.lock:
            now = int(time.time())
            self.rows = {key: (value, expires) for key, (value, expires) in self.rows.items() if expires > now}
            result, updates = change({key: self.rows.get(key, (None, 0))[0] for key in keys})
            for key, (value, ttl) in updates.items():
                self.rows[key] = (value, now + ttl)
            return result


@contextmanager
def fixture(output, port=0, *, certificate=None, private_key=None):
    from base64 import urlsafe_b64decode
    key = Ed25519PrivateKey.generate()
    quorum = LabQuorum()
    rooms = RoomState(quorum)
    app = Flask(__name__)
    app.secret_key = secrets.token_bytes(32)
    app.config['OPSTALX_SIGNING_KEY'] = key
    app.jinja_env.globals['csrf'] = lambda: session.setdefault('csrf', secrets.token_urlsafe(24))
    counts = Counter()

    @app.before_request
    def authorize():
        g.user = {'uid': session['organizer'], 'setup': False} if 'organizer' in session else None
        if request.path == '/opstalx/calendar/submit':
            if not session.get('csrf') or not secrets.compare_digest(session['csrf'], request.form.get('csrf', '')):
                abort(403)

    @app.get('/lab/sign-in/<role>')
    def signin(role):
        if role not in ('organizer', 'other', 'denied'):
            abort(404)
        session['organizer'] = role
        return 'Laborkonto aktiv'

    @app.get('/calendar-addin/<name>')
    def addin(name):
        return send_from_directory(output / 'outlook', name,
                                   mimetype='application/javascript' if name.endswith('.mjs') else None)

    @app.get('/__opstalx_app__/index.html')
    def guest_page():
        return '''<!doctype html><html lang="de"><meta charset="utf-8"><title>OpsTalX-Laborkonferenz</title>
<h1>OpsTalX-Laborkonferenz</h1><p id="status" role="status">Einladung wird geprüft …</p>
<script>
const code = /^#calendar=([0-9]{10})\\.[A-Za-z0-9_-]{43}$/.exec(location.hash)?.[1];
const status = document.getElementById('status');
if (!code) status.textContent = 'Ungültige Einladung';
else fetch('/lab/calendar/status/'+code, {cache:'no-store'}).then(async response => {
    if (!response.ok) {status.textContent = 'Einladung nicht gefunden'; return;}
    const data = await response.json();
    status.dataset.opens = data.opens;
    status.dataset.available = data.available;
    status.textContent = data.available ? 'Laborkonferenz geöffnet' : 'Laborkonferenz reserviert. Der Beitritt ist ab fünf Minuten vor Beginn möglich.';
}).catch(() => {status.textContent = 'Laborkonferenz nicht erreichbar';});
</script></html>'''

    @app.get('/lab/calendar/status/<code>')
    def room_status(code):
        if len(code) != 10 or not code.isascii() or not code.isdecimal():
            abort(404)
        row = quorum.transact((f'code/{code}',), lambda rows: (rows[f'code/{code}'], {}))
        if not row:
            abort(404)
        return jsonify(opens=row['opens'], available=bool(rooms.find(code)))

    @app.post('/vas/calendar')
    def calendar_api():
        class Adapter:
            headers = request.headers
            rfile = BytesIO(request.get_data())

            def reply(self, body, status=200):
                return jsonify(body), status

        def claim(value, verify):
            try:
                payload, signature = value.split('.')
                def decode(field):
                    return urlsafe_b64decode(field + '=' * (-len(field) % 4))
                verify(payload.encode(), decode(signature))
                data = json.loads(decode(payload))
                return data if type(data.get('exp')) is int and data['exp'] > time.time() else {}
            except (AttributeError, InvalidSignature, TypeError, ValueError):
                return {}

        return calendar_operation(Adapter(), rooms, key.public_key(), claim, lambda room, exp: f'lab.{room}.{exp}')

    def audit(action, customer):
        counts[action] += 1

    if bool(certificate) != bool(private_key):
        raise ValueError('Provide a TLS certificate and private key together')
    tls = (str(certificate), str(private_key)) if certificate else None
    server = make_server('127.0.0.1', port, app, threaded=True, ssl_context=tls)
    address = f'{"https" if tls else "http"}://127.0.0.1:{server.server_port}'
    app.config.update(OPSTALX_CALENDAR_TALX_ORIGIN=address, OPSTALX_CALENDAR_ROOM_API=address+'/vas/calendar')
    if tls:
        app.config['OPSTALX_CALENDAR_ROOM_TLS_CONTEXT'] = ssl.create_default_context(cafile=str(certificate))
        app.config['SESSION_COOKIE_SECURE'] = True
    install(app, lambda: [{'id': 1, 'name': 'OpsTalX Labor'}] if g.user['uid'] != 'denied' else [],
            lambda name, count: None, audit)
    build(output, address, address, lab=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield address, rooms, counts
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--port', type=int, default=8769)
    parser.add_argument('--certificate', type=Path)
    parser.add_argument('--private-key', type=Path)
    args = parser.parse_args()
    with fixture(args.output.resolve(), args.port, certificate=args.certificate, private_key=args.private_key) as (origin, _, _):
        print(origin, flush=True)
        Event().wait()
