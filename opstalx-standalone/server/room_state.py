"""HA room-code lookup, single-use portal launches and signaling ownership."""

import secrets
import time


class RoomState:
    def __init__(self, state, code_ttl=1800):
        self.state = state
        self.code_ttl = code_ttl

    def create(self, nonce, grant_expires):
        grant_key = f'grant/{nonce}'
        for _ in range(12):
            room = secrets.token_hex(16)
            code = f'{secrets.randbelow(10**10):010d}'
            room_key, code_key = f'room/{room}', f'code/{code}'

            def change(rows):
                now = int(time.time())
                if grant_expires < now or rows[grant_key]:
                    return False, {}
                if rows[room_key] or rows[code_key]:
                    return None, {}
                expiry = now + self.code_ttl
                result = (room, code, expiry)
                return result, {
                    grant_key: (True, grant_expires - now + 1),
                    room_key: ({'code': code, 'expires': expiry}, self.code_ttl),
                    code_key: ({'room': room, 'expires': expiry}, self.code_ttl),
                }

            result = self.state.transact((grant_key, room_key, code_key), change)
            if result is not None:
                return result
        raise RuntimeError('Could not allocate a unique room code')

    def find(self, code):
        key = f'code/{code}'

        def lookup(rows):
            row = rows[key]
            now = int(time.time())
            return (row['room'] if row and row.get('opens', 0) <= now < row['expires'] else None), {}

        return self.state.transact((key,), lookup)

    def reserve(self, owner, customer, request_id, start, end):
        reservation_key = f'calendar/{owner}/{request_id}'
        for _ in range(12):
            room = secrets.token_hex(16)
            code = f'{secrets.randbelow(10**10):010d}'
            room_key, code_key = f'room/{room}', f'code/{code}'

            def change(rows):
                now = int(time.time())
                previous = rows[reservation_key]
                if previous:
                    same = (previous['customer'], previous['start'], previous['end']) == (customer, start, end)
                    return (previous['code'] if same and previous['expires'] > now else False), {}
                if rows[room_key] or rows[code_key]:
                    return None, {}
                expiry = end + 3600
                ttl = expiry - now
                if ttl <= 0:
                    return False, {}
                opens = start - 300
                return code, {
                    reservation_key: ({'code': code, 'expires': expiry, 'customer': customer,
                                       'start': start, 'end': end}, ttl),
                    room_key: ({'code': code, 'expires': expiry, 'opens': opens}, ttl),
                    code_key: ({'room': room, 'expires': expiry, 'opens': opens,
                                'owner': owner, 'customer': customer}, ttl),
                }

            code = self.state.transact((reservation_key, room_key, code_key), change)
            if code is not None:
                return code
        raise RuntimeError('Could not allocate a unique calendar room code')

    def calendar_moderator(self, code, owner, customer):
        key = f'code/{code}'

        def lookup(rows):
            entry = rows[key]
            if (entry and entry.get('owner') == owner and entry.get('customer') == customer
                    and entry['opens'] <= int(time.time()) < entry['expires']):
                return (entry['room'], entry['expires']), {}
            return None, {}

        return self.state.transact((key,), lookup)

    def import_existing(self, code, room, expires):
        room_key, code_key = f'room/{room}', f'code/{code}'

        def change(rows):
            ttl = expires - int(time.time())
            if ttl <= 0:
                return False, {}
            existing = rows[code_key]
            if existing and existing['room'] != room:
                raise ValueError('Legacy room code collides with an existing room')
            if rows[room_key] and rows[room_key]['code'] != code:
                raise ValueError('Legacy room has a conflicting code')
            if existing and rows[room_key]:
                return True, {}
            return True, {
                room_key: ({'code': code, 'expires': expires}, ttl),
                code_key: ({'room': room, 'expires': expires}, ttl),
            }

        return self.state.transact((room_key, code_key), change)


class SignalingOwner:
    """Keep the live signaling node sticky until its quorum lease expires."""

    def __init__(self, state, node, ttl=20):
        self.state = state
        self.node = node
        self.ttl = ttl

    def refresh(self):
        def claim(rows):
            owner = rows['signaling-owner']
            if owner and owner != self.node:
                return owner, {}
            return self.node, {'signaling-owner': (self.node, self.ttl)}

        return self.state.transact(('signaling-owner',), claim)

    def current(self):
        return self.state.transact(('signaling-owner',), lambda rows: (rows['signaling-owner'], {}))
