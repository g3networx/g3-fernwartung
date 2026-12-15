"""Atomic delivery of invitations addressed to provisioned devices."""

import secrets
import time
from hmac import compare_digest


class Invitations:
    def __init__(self, state, validate_certificate, validate_envelope):
        self.state = state
        self.validate_certificate = validate_certificate
        self.validate_envelope = validate_envelope

    def send(self, room, target, device, purpose, envelope=None, *, find_key=False):
        room_key = f'room/{room}'
        rate_key = f'rate/{room}'
        receiver_key = f'device/{target.hex()}'
        invitation_key = f'invite/{target.hex()}'

        def change(rows):
            now = int(time.time())
            room_code = rows[room_key]
            if not room_code or room_code['expires'] <= now:
                return (404, {'error': 'room'}), {}
            rate = rows[rate_key]
            if not rate or rate['expires'] <= now:
                rate = {'expires': now + 60, 'count': 0}
            if rate['count'] >= 5:
                return (429, {'error': 'rate'}), {}
            rate['count'] += 1
            updates = {rate_key: (rate, rate['expires'] - now)}
            receiver = rows[receiver_key]
            if not receiver or receiver['expires'] <= now:
                return (409, {'error': 'offline'}), updates
            if purpose:
                if find_key:
                    if not self.validate_certificate(receiver['certificate'], device, purpose, receiver['key']):
                        return (409, {'error': 'key'}), updates
                    return (200, {'key_certificate': receiver['certificate']}), updates
                if not self.validate_envelope(envelope, receiver['key']):
                    return (409, {'error': 'key'}), updates
            invitation = rows[invitation_key]
            if invitation and invitation['expires'] > now:
                answer = ((200, {'queued': True}) if invitation['code'] == room_code['code']
                          else (409, {'error': 'busy'}))
                return answer, updates
            ttl = min(90, room_code['expires'] - now)
            invitation = {'expires': now + ttl, 'nonce': secrets.token_urlsafe(18),
                          'code': room_code['code'], 'envelope': envelope}
            updates[invitation_key] = invitation, ttl
            return (200, {'queued': True}), updates

        return self.state.transact((room_key, rate_key, receiver_key, invitation_key), change)

    def receive(self, identity, value):
        target, device, purpose, public = identity
        receiver_key = f'device/{target.hex()}'
        invitation_key = f'invite/{target.hex()}'
        polling = not value or set(value) == {'key_certificate'}
        certificate = value.get('key_certificate')
        decision = value.get('decision')
        nonce = value.get('invitation')
        if polling:
            if purpose and not self.validate_certificate(certificate, device, purpose, public):
                return 403, {'error': 'key'}
            if not purpose and value:
                return 400, {'error': 'input'}
        elif decision not in ('join', 'decline') or not isinstance(nonce, str):
            return 400, {'error': 'input'}

        def change(rows):
            now = int(time.time())
            invitation = rows[invitation_key]
            if polling:
                receiver = rows[receiver_key]
                updates = {}
                if (not receiver or receiver['expires'] <= now + 14 or
                        receiver['certificate'] != certificate or receiver['key'] != public):
                    receiver = {'expires': now + 20, 'certificate': certificate, 'key': public}
                    updates[receiver_key] = receiver, 20
                if invitation and (invitation['expires'] <= now or (
                        purpose and not self.validate_envelope(invitation['envelope'], public))):
                    updates[invitation_key] = None
                    invitation = None
                return (200, {'invitation': invitation['nonce'] if invitation else None}), updates
            if (not invitation or invitation['expires'] <= now or
                    not compare_digest(nonce.encode(), invitation['nonce'].encode())):
                return (404, {'error': 'expired'}), {}
            if purpose and not self.validate_envelope(invitation['envelope'], public):
                return (403, {'error': 'key'}), {}
            updates = {invitation_key: None}
            if decision == 'decline':
                return (200, {}), updates
            result = {'room': invitation['code']}
            if purpose:
                result['sealed'] = invitation['envelope']
            return (200, result), updates

        return self.state.transact((receiver_key, invitation_key), change)
