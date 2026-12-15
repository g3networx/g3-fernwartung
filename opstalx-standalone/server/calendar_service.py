"""Run scheduled rooms separately from instant conferences and the HA election."""

from http.server import ThreadingHTTPServer
import json
import os
import re

from ha_state import StateUnavailable
from room import Rooms, base, rooms, state


class CalendarRooms(Rooms):
    def do_GET(self):
        if self.path != '/health':
            return self.reply({'error': 'not_found'}, 404)
        try:
            state.transact(('health',), lambda rows: (True, {}))
        except StateUnavailable:
            return self.reply({'ready': False}, 503)
        self.reply({'ready': True})

    def operation(self):
        if self.path == '/vas/calendar':
            return super().operation()
        if self.headers.get('Origin') != base:
            return self.reply({'error': 'authorization'}, 403)
        if self.path == '/vas/calendar/rejoin':
            return self.do_rejoin()
        if self.path != '/vas/calendar/redeem':
            return self.reply({'error': 'not_found'}, 404)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 1 <= length <= 80:
                raise ValueError()
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict) or set(data) != {'code'} or not isinstance(data['code'], str):
                raise ValueError()
            if not re.fullmatch(r'[0-9]{10}', data['code']):
                raise ValueError()
        except (TypeError, ValueError):
            return self.reply({'error': 'input'}, 400)
        room = rooms.find(data['code'])
        if not room:
            return self.reply({'error': 'not_available'}, 404)
        return self.reply({'room': room})


if __name__ == '__main__':
    port = int(os.environ.get('OPSTALX_ROOM_PORT', '18769'))
    ThreadingHTTPServer(('127.0.0.1', port), CalendarRooms).serve_forever()
