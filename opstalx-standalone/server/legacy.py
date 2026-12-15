"""Drain grants and pending invitations from the previous single-node process."""

import json
import time
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


cutover_file = Path(os.environ.get('OPSTALX_CUTOVER_FILE', '/dev/null'))
legacy_url = os.environ.get('OPSTALX_LEGACY_URL')


def cutover():
    value = cutover_file.read_text().strip() if cutover_file.exists() else ''
    return int(value) if value else 0


def in_window():
    start = cutover()
    return bool(start and int(time.time()) <= start + 100 and legacy_url)


def call(path, payload, bearer=None):
    headers = {'Origin': 'https://talx.opslinx.de', 'Content-Type': 'application/json'}
    if bearer:
        headers['Authorization'] = f'Bearer {bearer}'
    try:
        request = Request(legacy_url + path, json.dumps(payload).encode(), headers)
        with urlopen(request, timeout=3) as response:
            return response.status, json.load(response)
    except HTTPError as response:
        if response.headers.get('Content-Type','').startswith('application/json'):
            return response.code, json.load(response)
        return response.code, {}
    except (URLError, OSError):
        return 503, {}
