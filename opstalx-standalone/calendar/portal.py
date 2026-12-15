"""Calendar pages registered with the existing OpsLinX portal in the lab."""

import base64
import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener

from flask import Blueprint, abort, g, jsonify, render_template, request, send_from_directory


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def install(app, allowed_customers, limit, audit):
    directory = Path(__file__).parent
    calendar = Blueprint('opstalx_calendar', __name__, url_prefix='/opstalx/calendar',
                         template_folder=str(directory / 'templates'))
    tls = app.config.get('OPSTALX_CALENDAR_ROOM_TLS_CONTEXT')
    opener = build_opener(NoRedirect(), HTTPSHandler(context=tls))
    talx = app.config['OPSTALX_CALENDAR_TALX_ORIGIN']

    def authorize():
        if not g.get('user') or g.user.get('setup'):
            abort(401)
        customers = allowed_customers()
        if not customers:
            abort(403)
        return customers

    @calendar.get('/planner')
    def planner():
        mode = request.args.get('mode', '')
        state = request.args.get('state', '')
        if mode not in ('outlook', 'outlook-web', 'thunderbird', 'moderate') or not re.fullmatch(r'[a-f0-9]{32}', state):
            abort(400)
        if not g.get('user'):
            # Keep login on the portal. The original tab can be retried after sign-in.
            return render_template('calendar_signin.html')
        customers = authorize()
        return render_template('calendar_planner.html', mode=mode, state=state, customers=customers, talx=talx)

    @calendar.get('/planner.js')
    def planner_script():
        return send_from_directory(directory / 'web', 'planner.js')

    @calendar.post('/submit')
    def submit():
        customers = authorize()
        customer = request.form.get('customer', type=int)
        action = request.form.get('action')
        if customer not in {entry['id'] for entry in customers} or action not in ('reserve', 'moderate'):
            abort(403)
        uid = str(g.user['uid'])
        limit('opstalx-calendar:' + uid, 20)
        claims = dict(aud='talx.opslinx.de', iss='opslinx-calendar', organizer_id=uid,
                      customer_id=customer, exp=int(time.time()) + 60, action=action)
        if action == 'reserve':
            claims.update(start=request.form.get('start', type=int), end=request.form.get('end', type=int),
                          request_id=request.form.get('request_id'))
        else:
            claims['code'] = request.form.get('code')
        key = app.config.get('OPSTALX_SIGNING_KEY')
        if key is None:
            abort(503)
        def encode(data):
            return base64.urlsafe_b64encode(data).rstrip(b'=')
        payload = encode(json.dumps(claims, separators=(',', ':')).encode())
        body = json.dumps({'grant': (payload + b'.' + encode(key.sign(payload))).decode()}).encode()
        outbound = Request(app.config['OPSTALX_CALENDAR_ROOM_API'], body, {'Content-Type': 'application/json'})
        try:
            with opener.open(outbound, timeout=8) as response:
                result = json.load(response)
        except HTTPError as error:
            return jsonify(error='request'), error.code if error.code in (400, 403, 404, 409) else 503
        except (URLError, OSError, ValueError):
            abort(503)
        audit('opstalx_calendar_' + action, customer)
        return jsonify(result)

    app.register_blueprint(calendar)
