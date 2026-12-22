"""Synthetic full-open-volume mixed HTTP benchmark, not the official harness.

Run: python benchmark_mixed.py --trials 3
Compare an earlier service.py: python benchmark_mixed.py --service /path/to/service.py
The server binds loopback only and uses disposable SQLite with synthetic tokens.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from urllib.request import Request, urlopen

N_DEPLOYMENTS = 300
PACKAGES = [{'package': f'p{i:03}', 'version': '1.0.0'} for i in range(30)]
SUMMARY = {'day': 179, 'open_exposures': 180000, 'overdue': 180000,
           'exploited_open': 0, 'risk': 180000 * 3 * 80 * 5}


def module_at(path):
    spec = importlib.util.spec_from_file_location('bench_service', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def seed(service, db):
    store = module_at(service).Store(str(db))
    count = 0
    def post(path, value, role, expected):
        nonlocal count
        count += 1
        status, body = store.request('POST', path, {}, f'Bearer bench-{role}',
                                     json.dumps(value).encode(), f'seed-{count}')
        if status != expected:
            raise RuntimeError((path, status, body))
    try:
        post('/_test/reset', {
            'teams': [{'team_id': f't{i:02}', 'token': f'bench-team-{i}'} for i in range(20)],
            'deployments': [{'deployment_id': f'd{i:03}', 'team_id': f't{i % 20:02}',
                             'criticality': 3, 'windows': list(range(7))}
                            for i in range(N_DEPLOYMENTS)],
            'feed_token': 'bench-feed', 'scanner_token': 'bench-scanner',
            'ops_token': 'bench-ops'}, 'ops', 204)
        for i in range(100):
            for j in range(30):
                post('/releases', {'package': f'p{i:03}', 'version': f'1.{j}.0',
                                   'day': 0}, 'feed', 201)
        for i in range(600):
            post('/advisories', {'advisory_id': f'a{i:03}', 'package': f'p{i % 30:03}',
                                'ranges': [{'introduced': '1.0.0', 'fixed': '1.1.0'}],
                                'severity': 80, 'likelihood': 0, 'day': 0}, 'feed', 201)
        for i in range(N_DEPLOYMENTS):
            post(f'/deployments/d{i:03}/scans', {'day': 0, 'packages': PACKAGES}, 'scanner', 200)
        post('/deployments/d299/scans', {'day': 179, 'packages': PACKAGES}, 'scanner', 200)
        assert len(store.state.exposures) == 180000
    finally:
        store.db.close()


def serve(service, db, ready):
    mod = module_at(service)
    server = mod.Server(('127.0.0.1', 0), mod.Handler)
    server.store = mod.Store(str(db))
    pending = ready.with_suffix('.tmp')
    pending.write_text(str(server.server_address[1]), encoding='ascii')
    pending.replace(ready)
    server.serve_forever()


def batch(url, trial):
    barrier = threading.Barrier(50, timeout=15)
    def worker(i):
        if i < 25:
            did = f'd{i:03}'
            req = Request(f'{url}/deployments/{did}/scans',
                          json.dumps({'day': 179, 'packages': PACKAGES}).encode(),
                          {'Authorization': 'Bearer bench-scanner',
                           'Idempotency-Key': f'batch-{trial}-{i}',
                           'Content-Type': 'application/json'}, method='POST')
            expected = {'deployment': {'deployment_id': did, 'team_id': f't{i % 20:02}',
                         'criticality': 3, 'windows': list(range(7)), 'packages': PACKAGES,
                         'last_scan_day': 179}}
        else:
            req = Request(f'{url}/summary', headers={'Authorization': 'Bearer bench-ops'})
            expected = SUMMARY
        barrier.wait()
        start = time.perf_counter()
        with urlopen(req, timeout=30) as response:
            status, body = response.status, json.load(response)
        return time.perf_counter() - start, status == 200 and body == expected
    with ThreadPoolExecutor(max_workers=50) as pool:
        measured = list(pool.map(worker, range(50)))
    times = sorted(t for t, _ in measured)
    return {'trial': trial, 'correct': sum(ok for _, ok in measured), 'requests': 50,
            'over_1s': sum(t > 1 for t in times), 'max_s': round(max(times), 6),
            'median_s': round(statistics.median(times), 6), 'p95_s': round(times[47], 6)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--service', type=Path, default=Path(__file__).with_name('service.py'))
    p.add_argument('--trials', type=int, default=3)
    p.add_argument('--strict-latency', action='store_true',
                   help='also exit nonzero for any request over one second')
    p.add_argument('--worker', nargs=2, type=Path, help=argparse.SUPPRESS)
    args = p.parse_args()
    service = args.service.resolve()
    if args.worker:
        serve(service, *args.worker)
        return
    if not 1 <= args.trials <= 20:
        p.error('--trials must be 1..20')
    with tempfile.TemporaryDirectory(prefix='coai-mixed-') as d:
        db, ready = Path(d) / 'state.sqlite3', Path(d) / 'port'
        seed(service, db)
        child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()),
                                  '--service', str(service), '--worker', str(db), str(ready)])
        try:
            deadline = time.monotonic() + 60
            while not ready.exists():
                if child.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError('server startup failed')
                time.sleep(.05)
            url = 'http://127.0.0.1:' + ready.read_text()
            results = [batch(url, trial) for trial in range(1, args.trials + 1)]
            print(json.dumps({'service_sha256': hashlib.sha256(service.read_bytes()).hexdigest(),
                  'python': platform.python_version(), 'platform': platform.system(),
                  'cpu_count': os.cpu_count(), 'mode': 'host-http-separate-process-no-docker',
                  'dataset': {'teams': 20, 'deployments': 300, 'packages': 100,
                              'releases': 3000, 'advisories': 600, 'day': 179,
                              'open_exposures': 180000, 'scans_per_batch': 25,
                              'summaries_per_batch': 25}, 'results': results}, indent=2))
            passed = all(r['correct'] == 50 and
                         (not args.strict_latency or r['over_1s'] == 0) for r in results)
            return 0 if passed else 1
        finally:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == '__main__':
    sys.exit(main())
