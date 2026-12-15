"""Validate scoped calendar grants from the OpsLinX portal."""

import json
import re
import time


def calendar_operation(handler, rooms, portal_key, signed_claim, moderator_token):
    try:
        length = int(handler.headers.get('Content-Length', '0'))
        if not 1 <= length <= 2048:
            raise ValueError()
        data = json.loads(handler.rfile.read(length))
        if not isinstance(data, dict) or set(data) != {'grant'}:
            raise ValueError()
    except (ValueError, TypeError):
        return handler.reply({'error': 'input'}, 400)

    claim = signed_claim(data['grant'], lambda message, signature: portal_key.verify(signature, message))
    now = int(time.time())
    customer = claim.get('customer_id')
    owner = claim.get('organizer_id')
    if (claim.get('iss') != 'opslinx-calendar' or claim.get('aud') != 'talx.opslinx.de'
            or claim.get('exp', 0) > now + 65 or type(customer) is not int or customer <= 0
            or not isinstance(owner, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', owner)):
        return handler.reply({'error': 'authorization'}, 403)

    if claim.get('action') == 'reserve':
        start, end, request_id = claim.get('start'), claim.get('end'), claim.get('request_id')
        if (type(start) is not int or type(end) is not int or not now-300 <= start <= now+90*86400
                or not max(now, start) < end <= start+12*3600 or not isinstance(request_id, str)
                or not re.fullmatch(r'[a-f0-9]{32}', request_id)):
            return handler.reply({'error': 'schedule'}, 400)
        code = rooms.reserve(owner, customer, request_id, start, end)
        return handler.reply({'code': code} if code else {'error': 'conflict'}, 200 if code else 409)

    code = claim.get('code')
    if claim.get('action') != 'moderate' or not isinstance(code, str) or not re.fullmatch(r'\d{10}', code):
        return handler.reply({'error': 'input'}, 400)
    room = rooms.calendar_moderator(code, owner, customer)
    if not room:
        return handler.reply({'error': 'not_available'}, 404)
    room_id, expiry = room
    return handler.reply({'room': room_id, 'jwt': moderator_token(room_id, min(expiry, now + 120))})
