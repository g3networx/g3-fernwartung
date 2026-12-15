"""Short-lived, revocable authorization for a participant in an open conference."""

from hashlib import sha256
import re
import secrets
import time


class Rejoin:
    def __init__(self, state, ttl=240):
        self.state = state
        self.ttl = ttl

    @staticmethod
    def key(ticket):
        return 'rejoin/' + sha256(ticket.encode('ascii')).hexdigest()

    def issue(self, code, room, moderator):
        ticket = secrets.token_urlsafe(32)
        ticket_key, code_key = self.key(ticket), f'code/{code}'

        def enroll(rows):
            now = int(time.time())
            entry = rows[code_key]
            if not entry or entry['room'] != room or not entry.get('opens', 0) <= now < entry['expires']:
                return None, {}
            return ticket, {ticket_key: ({
                'room': room, 'moderator': moderator, 'expires': now + self.ttl,
            }, self.ttl)}

        return self.state.transact((ticket_key, code_key), enroll)

    def use(self, ticket, action, peer=None, endpoint=None):
        if not isinstance(ticket, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}', ticket):
            return None
        ticket_key = self.key(ticket)

        def authorize(rows):
            entry = rows[ticket_key]
            now = int(time.time())
            if not entry or entry['expires'] <= now:
                return None, {}
            if action == 'leave':
                return {}, {ticket_key: None}
            if action == 'claim':
                if entry.get('peer', peer) != peer:
                    return None, {}
                entry.update(peer=peer, endpoint=endpoint, claimed_until=now + 120)
            if action == 'keep' and 'claimed_until' in entry:
                entry['claimed_until'] = now + 120
            entry['expires'] = now + self.ttl
            return entry, {ticket_key: (entry, self.ttl)}

        return self.state.transact((ticket_key,), authorize)

    def check(self, lease, room, peer, endpoint):
        key = 'rejoin/' + lease

        def verify(rows):
            entry = rows[key]
            now = int(time.time())
            valid = bool(entry and entry['room'] == room and entry['expires'] > now
                         and entry.get('claimed_until', 0) > now
                         and entry.get('peer') == peer and entry.get('endpoint') == endpoint)
            return valid, {}

        return self.state.transact((key,), verify)
