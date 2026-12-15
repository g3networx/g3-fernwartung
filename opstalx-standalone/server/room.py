from base64 import urlsafe_b64decode, urlsafe_b64encode
from hashlib import sha256
from hmac import compare_digest, digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import time
from ha_state import QuorumState, StateUnavailable
from invitations import Invitations
from rejoin import Rejoin
from room_state import RoomState
import legacy

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import load_pem_public_key

def encode(value):
    return urlsafe_b64encode(json.dumps(value, separators=(',', ':')).encode()).rstrip(b'=')

def decode(value):
    return urlsafe_b64decode(value + '=' * (-len(value) % 4))

key = (Path(os.environ['CREDENTIALS_DIRECTORY']) / 'jwt.key').read_bytes().strip()
portal_key = load_pem_public_key(Path(os.environ.get(
    'OPSTALX_PORTAL_PUBLIC_KEY_FILE', '/etc/opstalx-ar/portal-release.pub')).read_bytes())
base = 'https://talx.opslinx.de'
credentials = Path(os.environ['CREDENTIALS_DIRECTORY'])
tls = ssl.create_default_context(cafile=str(credentials / 'state-ca.crt'))
tls.load_cert_chain(credentials / 'state-client.crt', credentials / 'state-client.key')
state = QuorumState(os.environ['OPSTALX_STATE_ENDPOINTS'].split(),
                   tls, os.environ.get('OPSTALX_STATE_NAMESPACE', '/opstalx/v1'))
rooms = RoomState(state, int(os.environ.get('OPSTALX_ROOM_CODE_TTL', '1800')))
rejoin = Rejoin(state, int(os.environ.get('OPSTALX_REJOIN_TTL', '240')))


def signed_claim(token, verifier, parts=2):
    if not isinstance(token, str) or len(token) > 2048:
        return {}
    fields = token.split('.')
    if len(fields) != parts or not all(re.fullmatch(r'[A-Za-z0-9_-]+', part) for part in fields):
        return {}
    try:
        verifier('.'.join(fields[:-1]).encode(), decode(fields[-1]))
        result = json.loads(decode(fields[-2]))
        if isinstance(result, dict) and type(result.get('exp')) is int and result['exp'] > time.time():
            return result
    except (ValueError, TypeError, InvalidSignature):
        pass
    return {}


def verify_moderator(body, signature):
    if not compare_digest(digest(key, body, sha256), signature):
        raise InvalidSignature()


def moderator_room(token):
    claim = signed_claim(token, verify_moderator, parts=3)
    if (claim.get('iss') == 'opstalx-lab' and claim.get('aud') == 'jitsi'
            and claim.get('sub') == 'talx.opslinx.de'
            and isinstance(claim.get('context'), dict)
            and claim['context'].get('user') == {'name': 'Support', 'moderator': True}
            and re.fullmatch(r'[a-f0-9]{32}', str(claim.get('room', '')))):
        return claim['room']
    return None


def moderator_token(room, expiry):
    claim = {'iss':'opstalx-lab','aud':'jitsi','sub':'talx.opslinx.de','room':room,
             'exp':expiry,'context':{'user':{'name':'Support','moderator':True}}}
    body = encode({'alg':'HS256','typ':'JWT'})+b'.'+encode(claim)
    return (body+b'.'+urlsafe_b64encode(digest(key,body,sha256)).rstrip(b'=')).decode()


def inbox_device(token):
    claim = signed_claim(token, lambda body, signature: portal_key.verify(signature, body))
    now = int(time.time())
    device = claim.get('sub')
    if (claim.get('iss') == 'opslinx-vas-inbox' and claim.get('aud') == 'talx.opslinx.de'
            and type(claim.get('iat')) is int and now-300 <= claim['iat'] <= now+5
            and claim['exp'] <= claim['iat']+300
            and isinstance(device, str) and re.fullmatch(r'[A-Za-z0-9_-]{6,40}', device)):
        purpose = claim.get('purpose')
        if purpose is None and 'key' not in claim:
            return invite_target(device), device, None, None
        public = claim.get('key')
        if purpose in ('conference', 'vas') and isinstance(public, str) and re.fullmatch(r'[A-Za-z0-9_-]{43}', public):
            return invite_target(device, purpose), device, purpose, public
    return None


def invite_target(device, purpose=None):
    prefix = 'vas-inbox:' if purpose is None else f'keyed-inbox:{purpose}:'
    return digest(key, (prefix + device).encode(), sha256)


def public_certificate(token, device, purpose, public):
    if not isinstance(token, str) or len(token) > 512:
        return False
    verified = signed_claim(token, lambda body, signature: portal_key.verify(signature, body))
    return (verified.get('iss') == 'opslinx-invite-key' and verified.get('aud') == 'opstalx-e2ee-invite-v1'
            and verified.get('sub') == device and verified.get('purpose') == purpose
            and verified.get('key') == public)


def sealed_invite(envelope, public):
    if not isinstance(envelope, dict) or set(envelope) != {'pub', 'iv', 'box', 'recipientKey'}:
        return False
    return envelope['recipientKey'] == public and all(
        isinstance(envelope[field], str) and re.fullmatch(r'[A-Za-z0-9_-]{%d}' % size, envelope[field])
        for field, size in (('pub', 43), ('iv', 16), ('box', 64)))


invitations = Invitations(state, public_certificate, sealed_invite)


def verified_grant(grant):
    if not isinstance(grant, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,1000}[.][A-Za-z0-9_-]{86}',grant):
        return False
    payload, signature = grant.split('.')
    try:
        portal_key.verify(decode(signature), payload.encode())
        claim = json.loads(decode(payload))
        now = int(time.time())
        expiry = claim['exp']
        jti = claim['jti']
        if (claim['aud'] != 'talx.opslinx.de' or claim['iss'] != 'opslinx-portal'
                or type(claim['customer_id']) is not int or claim['customer_id'] <= 0
                or type(expiry) is not int or not now <= expiry <= now+65
                or not re.fullmatch(r'[a-f0-9]{32}', jti)):
            return False
    except (ValueError, KeyError, TypeError, InvalidSignature):
        return False
    return jti, expiry

class Rooms(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        try:
            self.operation()
        except StateUnavailable:
            self.reply({'error': 'unavailable'}, 503)

    def operation(self):
        if self.path == '/vas/calendar':
            from calendar_rooms import calendar_operation
            return calendar_operation(self, rooms, portal_key, signed_claim, moderator_token)
        if self.path == '/vas/rejoin':
            return self.do_rejoin()
        if self.path in ('/vas/invite', '/vas/inbox'):
            self.do_invitation()
            return
        if self.path != '/vas/redeem' or self.headers.get('Origin') != base:
            self.send_error(403)
            return
        try:
            length = int(self.headers.get('Content-Length','-1'))
            if not 1<=length<=2048:
                raise ValueError()
            value = json.loads(self.rfile.read(length))
            if isinstance(value, dict) and set(value) == {'code'}:
                code = value['code']
                if not isinstance(code, str) or not re.fullmatch(r'[0-9]{10}', code):
                    self.send_error(404)
                    return
                room = rooms.find(code)
                if not room:
                    self.send_error(404)
                    return
                self.reply({'room': room})
                return
            grant = verified_grant(value['grant'])
            if not grant:
                self.send_error(403)
                return
        except (ValueError, TypeError, KeyError):
            self.send_error(400)
            return
        # A grant belongs to exactly one writer across the migration. The old
        # portal issues every grant with a 60-second lifetime.
        started = legacy.cutover()
        if started and grant[1] <= started + 60:
            if not legacy.in_window():
                self.send_error(403)
                return
            status, result = legacy.call('/vas/redeem', value)
            if status == 200:
                token = result['url'].split('#jwt=', 1)[1]
                claim = signed_claim(token, verify_moderator, parts=3)
                room = moderator_room(token)
                if not room or not rooms.import_existing(result['code'],room,claim['exp']):
                    self.send_error(503)
                    return
            self.reply(result,status)
            return
        created = rooms.create(*grant)
        if not created:
            self.send_error(403)
            return
        room, code, expires = created
        token = moderator_token(room, expires)
        self.reply({'url':f'/vas/?room={room}#jwt={token}', 'code':code})

    def do_rejoin(self):
        if self.headers.get('Origin') != base:
            return self.reply({'error': 'authorization'}, 403)
        try:
            length = int(self.headers.get('Content-Length', '-1'))
            if not 1 <= length <= 320:
                raise ValueError()
            value = json.loads(self.rfile.read(length))
            if not isinstance(value, dict):
                raise ValueError()
        except (ValueError, TypeError):
            return self.reply({'error': 'input'}, 400)
        if set(value) == {'code', 'room'}:
            code, room = value['code'], value['room']
            if (not isinstance(code, str) or not re.fullmatch(r'[0-9]{10}', code) or
                    not isinstance(room, str) or not re.fullmatch(r'[a-f0-9]{32}', room)):
                return self.reply({'error': 'input'}, 400)
            authorization = self.headers.get('Authorization')
            if authorization is not None and not (
                    authorization.startswith('Bearer ') and moderator_room(authorization[7:]) == room):
                return self.reply({'error': 'authorization'}, 403)
            ticket = rejoin.issue(code, room, authorization is not None)
            return self.reply({'ticket': ticket} if ticket else {'error': 'expired'}, 200 if ticket else 404)
        action = value.get('action')
        if action in ('claim', 'check'):
            fields = {'action', 'peer', 'endpoint'}
            fields |= {'ticket'} if action == 'claim' else {'lease', 'room'}
            patterns = {'peer': r'[A-Za-z0-9_-]{87}', 'endpoint': r'[a-f0-9]{8}',
                        'lease': r'[a-f0-9]{64}', 'room': r'[a-f0-9]{32}'}
            if set(value) != fields or any(not isinstance(value[k], str) or not re.fullmatch(pattern, value[k])
                                           for k, pattern in patterns.items() if k in fields):
                return self.reply({'error': 'input'}, 400)
            if action == 'claim':
                entry = rejoin.use(value['ticket'], action, value['peer'], value['endpoint'])
                if not entry:
                    return self.reply({'error': 'expired'}, 404)
                return self.reply({'lease': rejoin.key(value['ticket']).split('/', 1)[1]})
            valid = rejoin.check(value['lease'], value['room'], value['peer'], value['endpoint'])
            return self.reply({}, 200 if valid else 404)
        if set(value) != {'ticket', 'action'} or action not in ('keep', 'join', 'leave'):
            return self.reply({'error': 'input'}, 400)
        entry = rejoin.use(value['ticket'], action)
        if entry is None:
            return self.reply({'error': 'expired'}, 404)
        if action != 'join':
            return self.reply({})
        token = moderator_token(entry['room'], min(entry['expires'], int(time.time()) + 120)) if entry['moderator'] else None
        self.reply({'room': entry['room'], 'jwt': token})

    def do_invitation(self):
        header = self.headers.get('Authorization', '')
        if not header.startswith('Bearer '):
            self.reply({'error': 'authorization'}, 401)
            return
        token = header[7:]
        try:
            length = int(self.headers.get('Content-Length', '-1'))
            if not 1 <= length <= 768:
                raise ValueError()
            value = json.loads(self.rfile.read(length))
            if not isinstance(value, dict):
                raise ValueError()
        except (TypeError, ValueError):
            self.reply({'error': 'input'}, 400)
            return
        if self.path == '/vas/invite':
            room = moderator_room(token)
            if self.headers.get('Origin') != base or not room:
                self.reply({'error': 'authorization'}, 403)
                return
            device = value.get('id')
            if not isinstance(device, str) or not re.fullmatch(r'[A-Za-z0-9_-]{6,40}', device):
                self.reply({'error': 'input'}, 400)
                return
            purpose = value.get('purpose')
            if set(value) == {'id'}:
                status, result = invitations.send(room, invite_target(device), device, None)
            elif purpose in ('conference', 'vas') and set(value) == {'id', 'purpose', 'action'} and value['action'] == 'key':
                status, result = invitations.send(room, invite_target(device, purpose), device, purpose, find_key=True)
            elif purpose in ('conference', 'vas') and set(value) == {'id', 'purpose', 'sealed'}:
                status, result = invitations.send(room, invite_target(device, purpose), device, purpose, value['sealed'])
            else:
                status, result = 400, {'error': 'input'}
        else:
            target = inbox_device(token)
            if not target:
                self.reply({'error': 'authorization'}, 401)
                return
            status, result = invitations.receive(target, value)
            if legacy.in_window():
                poll = not value or set(value) == {'key_certificate'}
                if (poll and status == 200 and not result.get('invitation')) or (
                        not poll and status == 404):
                    prior_status, prior_result = legacy.call('/vas/inbox', value, token)
                    if prior_status == 200:
                        status, result = prior_status, prior_result
        self.reply(result, status)

    def reply(self, payload, status=200):
        response = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(response)))
        self.end_headers()
        self.wfile.write(response)

if __name__ == '__main__':
    port = int(os.environ.get('OPSTALX_ROOM_PORT', '8761'))
    ThreadingHTTPServer(('127.0.0.1', port), Rooms).serve_forever()
