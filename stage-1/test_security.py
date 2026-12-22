"""HTTP and offline-bootstrap security regressions; synthetic fixtures only."""
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from service import BODY_LIMIT, TRANSFER_LIMIT, Handler, Server, Store
from test_service import RESET, TOKENS


class SecurityHTTP(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.temp.name, 'db.sqlite3'), 'service')
        self.store.provision(RESET)
        self.server = Server(('127.0.0.1', 0), Handler)
        self.server.store = self.store
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .01})
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.store.db.close()
        self.temp.cleanup()

    def request(self, method, path, data=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        try:
            conn.request(method, path, body=data, headers=headers or {})
            response = conn.getresponse()
            return response.status, response.read(), dict(response.getheaders())
        finally:
            conn.close()

    def raw(self, request):
        with socket.create_connection(('127.0.0.1', self.server.server_port), timeout=3) as conn:
            conn.sendall(request)
            result = b''
            while True:
                data = conn.recv(8192)
                if not data:
                    break
                result += data
            return int(result.split(b' ', 2)[1]), result

    def test_service_test_routes_denied_for_every_caller(self):
        for key in (None, TOKENS['ops'], TOKENS['feed'], TOKENS['t1']):
            headers = {} if key is None else {'Authorization': 'Bearer ' + key}
            for method, path in (('GET', '/_test/export'), ('POST', '/_test/reset'),
                                 ('POST', '/_test/import')):
                status, body, _ = self.request(method, path, b'{}' if method == 'POST' else None, headers)
                self.assertEqual(status, 404)
                self.assertNotIn(key.encode() if key else b'fixture-secret', body)
        self.assertEqual(len(self.store.events), 1)

    def test_harness_mode_preserves_contract(self):
        self.store.mode = 'harness'
        self.assertEqual(self.request('GET', '/_test/export')[0], 200)
        self.assertEqual(self.request('POST', '/_test/reset', json.dumps(RESET))[0], 204)

    def test_team_auth_and_no_cache(self):
        status, body, headers = self.request('GET', '/deployments/d1', headers={'Authorization': 'Bearer ' + TOKENS['t1']})
        self.assertEqual(status, 200)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(self.request('GET', '/deployments/d2', headers={'Authorization': 'Bearer ' + TOKENS['t1']})[0], 404)
        self.assertEqual(self.request('GET', '/summary')[0], 401)

    def test_oversize_rejected_before_read(self):
        head = ('POST /releases HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer ' +
                TOKENS['feed'] + '\r\nContent-Length: ' + str(BODY_LIMIT + 1) + '\r\n\r\n').encode()
        self.assertEqual(self.raw(head)[0], 413)
        self.assertEqual(len(self.store.events), 1)
        self.store.mode = 'harness'
        head = ('POST /_test/import HTTP/1.1\r\nHost: localhost\r\nContent-Length: ' +
                str(TRANSFER_LIMIT + 1) + '\r\n\r\n').encode()
        self.assertEqual(self.raw(head)[0], 413)

    def test_duplicate_length_or_transfer_encoding_rejected(self):
        base = ('POST /releases HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer ' +
                TOKENS['feed'] + '\r\nIdempotency-Key: x\r\n').encode()
        for headers in (b'Content-Length: 0\r\nContent-Length: 3\r\n',
                        b'Content-Length: 0\r\nTransfer-Encoding: chunked\r\n',
                        b'Transfer-Encoding:\r\n'):
            self.assertEqual(self.raw(base + headers + b'\r\n')[0], 422)
        self.assertEqual(len(self.store.events), 1)

    def test_duplicate_auth_and_key(self):
        base = ('POST /releases HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer ' +
                TOKENS['feed'] + '\r\nContent-Length: 2\r\n').encode()
        self.assertEqual(self.raw(base + b'Authorization: Bearer different\r\n\r\n{}')[0], 401)
        self.assertEqual(self.raw(base + b'Idempotency-Key: first\r\nIdempotency-Key: second\r\n\r\n{}')[0], 422)
        self.assertEqual(len(self.store.events), 1)

    def test_expect_rejected_and_absolute_target_rejected(self):
        self.assertEqual(self.raw(b'POST /releases HTTP/1.1\r\nHost: localhost\r\nExpect: 100-continue\r\nContent-Length: 100\r\n\r\n')[0], 417)
        self.assertEqual(self.raw(b'GET http://localhost/health HTTP/1.1\r\nHost: localhost\r\n\r\n')[0], 422)

    def test_bounded_query_fields(self):
        path = '/exposures?' + '&'.join('x%d=1' % i for i in range(33))
        self.assertEqual(self.request('GET', path, headers={'Authorization': 'Bearer ' + TOKENS['ops']})[0], 422)

    def test_connection_slot_recovers_after_overload(self):
        count = 0
        try:
            while self.server.slots.acquire(blocking=False):
                count += 1
            self.assertEqual(count, 64)
            with socket.create_connection(('127.0.0.1', self.server.server_port), timeout=3) as sock:
                self.assertEqual(sock.recv(1), b'')
        finally:
            for _ in range(count):
                self.server.slots.release()
        self.assertEqual(self.request('GET', '/health')[0], 200)


class Bootstrap(unittest.TestCase):
    def test_empty_service_and_invalid_mode_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, EXPOSURE_MODE='service', STATE_PATH=d + '/db.sqlite3', PORT='0')
            cmd = [sys.executable, str(Path(__file__).with_name('service.py'))]
            result = subprocess.run(cmd, env=env, capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'offline-provisioned', result.stderr)
            result = subprocess.run(cmd, env=dict(env, EXPOSURE_MODE='typo'), capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)

    def test_offline_provision_once_and_never_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'db.sqlite3'
            secret = Path(d) / 'reset.json'
            secret.write_text(json.dumps(RESET))
            env = dict(os.environ, EXPOSURE_MODE='service', STATE_PATH=str(path))
            cmd = [sys.executable, str(Path(__file__).with_name('service.py')), '--provision', str(secret)]
            first = subprocess.run(cmd, env=env, capture_output=True, timeout=5)
            self.assertEqual(first.returncode, 0)
            self.assertNotIn(TOKENS['ops'].encode(), first.stdout + first.stderr)
            original = Store(str(path), 'service')
            events = original.events
            original.db.close()
            second = subprocess.run(cmd, env=env, capture_output=True, timeout=5)
            self.assertNotEqual(second.returncode, 0)
            reopened = Store(str(path), 'service')
            try:
                self.assertEqual(reopened.events, events)
                self.assertEqual(reopened.state.authenticate('Bearer ' + TOKENS['ops']), 'role:ops')
                if os.name == 'posix':
                    self.assertEqual(path.stat().st_mode & 0o077, 0)
            finally:
                reopened.db.close()


if __name__ == '__main__':
    unittest.main()
