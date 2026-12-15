"""Publish the elected signaling origin to the local Nginx edge."""

import os
import socket
from threading import Thread
import time
from urllib.request import urlopen
from http.server import ThreadingHTTPServer

from ha_state import StateUnavailable
from room import Rooms, state
from room_state import SignalingOwner


NODE = os.environ['OPSTALX_NODE_NAME']
NODES = ('talx1', 'talx2')
if NODE not in NODES:
    raise ValueError('Unknown TalX signaling node')
ORIGINS = {key: f'127.0.0.1:{18446 if key == NODE else 18447}' for key in NODES}
LEASE = SignalingOwner(state, NODE, ttl=20)


def local_ready():
    try:
        for endpoint in ('http://127.0.0.1:8080/about/health',
                         'http://127.0.0.1:18446/opstalx-update/update.json'):
            with urlopen(endpoint, timeout=1.5) as response:
                if response.status != 200:
                    return False
        for port in (5280, 8888):
            with socket.create_connection(('127.0.0.1', port), timeout=1.5):
                pass
        return True
    except OSError:
        return False


def renew():
    # Give the first node priority when the entire cluster starts together.
    if NODE == 'talx2':
        time.sleep(4)
    while True:
        try:
            if local_ready():
                LEASE.refresh()
        except StateUnavailable:
            pass
        time.sleep(3)


class Ingress(Rooms):
    def do_GET(self):
        if self.path not in ('/ha/ready','/ha/route'):
            return self.send_error(404)
        try:
            owner = LEASE.current()
        except StateUnavailable:
            owner = None
        if self.path == '/ha/ready':
            return self.reply({'ready': owner == NODE}, 200 if owner == NODE else 503)
        if owner not in ORIGINS:
            return self.reply({'ready': False}, 503)
        self.send_response(204)
        self.send_header('X-OpsTalX-Origin', ORIGINS[owner])
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()


if __name__ == '__main__':
    Thread(target=renew, daemon=True).start()
    with ThreadingHTTPServer(('127.0.0.1',18762), Ingress) as server:
        server.serve_forever()
