"""Short-lived TalX state committed by a separate etcd quorum."""

import base64
import json
import random
import time
from urllib.error import URLError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener


class StateUnavailable(Exception):
    """A quorum could not confirm the operation."""


def _b64(data):
    return base64.b64encode(data).decode('ascii')


class QuorumState:
    def __init__(self, endpoints, tls, namespace='/opstalx/v1'):
        self.endpoints = tuple(endpoint.rstrip('/') for endpoint in endpoints)
        if not self.endpoints or any(not endpoint.startswith('https://') for endpoint in self.endpoints):
            raise ValueError('TalX quorum endpoints require HTTPS')
        self.http = build_opener(ProxyHandler({}), HTTPSHandler(context=tls))
        self.namespace = namespace.rstrip('/')

    def _request(self, method, data, *, retry_read=False):
        body = json.dumps(data, separators=(',', ':')).encode()
        endpoints = random.sample(self.endpoints, len(self.endpoints))
        for endpoint in endpoints:
            request = Request(endpoint + '/v3/' + method, body,
                              {'Content-Type': 'application/json'})
            try:
                with self.http.open(request, timeout=1.5) as response:
                    result = json.load(response)
                if 'error' not in result:
                    return result
            except (URLError, OSError, ValueError):
                pass
            if not retry_read:
                # The response may have been lost after the write committed.
                # Resubmitting here could change an operation's meaning.
                break
        raise StateUnavailable('TalX state quorum unavailable')

    def transact(self, keys, change):
        """Read a consistent view and commit `{key: (value, ttl) | None}` by CAS."""
        encoded = {key: _b64(f'{self.namespace}/{key}'.encode()) for key in keys}
        reads = [{'request_range': {'key': key}} for key in encoded.values()]
        for attempt in range(8):
            reply = self._request('kv/txn', {'success': reads}, retry_read=True)
            rows = {}
            for name, response in zip(encoded, reply.get('responses', []), strict=True):
                values = response['response_range'].get('kvs', [])
                if values:
                    row = values[0]
                    rows[name] = (row['mod_revision'], json.loads(base64.b64decode(row['value'])))
                else:
                    rows[name] = ('0', None)
            result, updates = change({name: row[1] for name, row in rows.items()})
            if not updates:
                return result
            compare = [
                {'key': encoded[name], 'target': 'MOD', 'result': 'EQUAL', 'mod_revision': row[0]}
                for name, row in rows.items()
            ]
            lease_ids = {}
            operations = []
            for name, update in updates.items():
                key = encoded[name]
                if update is None:
                    operations.append({'request_delete_range': {'key': key}})
                    continue
                value, ttl = update
                if ttl not in lease_ids:
                    lease_ids[ttl] = self._request('lease/grant', {'TTL': str(ttl)})['ID']
                operations.append({'request_put': {'key': key, 'lease': lease_ids[ttl],
                                   'value': _b64(json.dumps(value, separators=(',', ':')).encode())}})
            reply = self._request('kv/txn', {'compare': compare, 'success': operations})
            if reply.get('succeeded'):
                return result
            time.sleep(random.uniform(0.002, 0.02) * (attempt + 1))
        raise StateUnavailable('TalX state changed too often to commit')
