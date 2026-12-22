"""Post-submission, synthetic HTTP probe for a separate Docker client.

Reuses the historical full-volume builder fixture, but runs it outside the
service's CPU/memory cgroup. Only synthetic credentials/data are used.
"""
import argparse
import concurrent.futures
import json
import urllib.request
import urllib.error
from pathlib import Path
import statistics
import threading
import time

import http_checks as probe

PACKAGES = [{'package': 'p%03d' % p, 'version': '1.0.0'} for p in range(30)]
SUMMARY = {'day': 179, 'open_exposures': 180000, 'overdue': 180000,
           'exploited_open': 0, 'risk': 243000000}
MIXED_DIGEST = Path('/tmp/coai-build16-mixed-digest')
TRIALS = 3


def scan(trial, index):
    did = 'd%03d' % index
    response = probe.request('POST', f'/deployments/{did}/scans',
                             {'day': 179, 'packages': PACKAGES}, 'scanner',
                             key=f'build16-r1-{trial}-{index}')[1]
    expected = {'deployment': {'deployment_id': did, 'team_id': 't%02d' % (index % 20),
                'criticality': index % 5 + 1, 'windows': list(range(7)),
                'packages': PACKAGES, 'last_scan_day': 179}}
    if response != expected:
        raise AssertionError('incorrect scan body: ' + did)


def summary():
    if probe.request('GET', '/summary')[1] != SUMMARY:
        raise AssertionError('incorrect day-179 summary')


def mixed():
    reports = []
    for trial in range(1, TRIALS + 1):
        barrier = threading.Barrier(50, timeout=30)

        def worker(i):
            barrier.wait()
            start = time.monotonic()
            error = None
            try:
                scan(trial, i) if i < 25 else summary()
            except Exception as exc:
                error = type(exc).__name__ + ': ' + str(exc)
            elapsed = time.monotonic() - start
            return {'index': i, 'kind': 'scan' if i < 25 else 'summary',
                    'seconds': elapsed, 'correct': error is None, 'error': error}

        with concurrent.futures.ThreadPoolExecutor(max_workers=50) as pool:
            rows = list(pool.map(worker, range(50)))
        seconds = sorted(r['seconds'] for r in rows)
        report = {'trial': trial, 'requests': 50,
                  'correct': sum(r['correct'] for r in rows),
                  'over_1s': sum(t > 1 for t in seconds),
                  'max_s': max(seconds), 'median_s': statistics.median(seconds),
                  'p95_s': seconds[47], 'measurements': rows}
        reports.append(report)
        print('MIXED_TRIAL ' + json.dumps(report), flush=True)
    if any(r['correct'] != 50 or r['over_1s'] for r in reports):
        raise AssertionError('mixed correctness/latency gate failed')
    MIXED_DIGEST.write_text(probe.digest(probe.request('GET', '/_test/export')[1]), encoding='ascii')


def mixed_restart():
    previous = MIXED_DIGEST.read_text(encoding='ascii')
    if probe.digest(probe.request('GET', '/_test/export')[1]) != previous:
        raise AssertionError('mixed run export changed after SIGKILL')
    summary()
    for trial in range(1, TRIALS + 1):
        for i in range(25):
            scan(trial, i)
    if probe.digest(probe.request('GET', '/_test/export')[1]) != previous:
        raise AssertionError('same-key replays appended events or changed state')
    print('75 mixed scan retries remained durable and idempotent after SIGKILL: PASS')


def secured():
    # Exact populated synthetic state from the preceding harness-mode phases.
    # No test-only route may disclose or replace it, even for an ops caller.
    summary()
    for method, path in (('GET', '/_test/export'), ('POST', '/_test/reset'),
                         ('POST', '/_test/import')):
        for auth in (None, 'Bearer fixture-ops'):
            headers = {} if auth is None else {'Authorization': auth}
            req = urllib.request.Request(probe.BASE + path,
                                         data=b'{}' if method == 'POST' else None,
                                         headers=headers, method=method)
            start = time.monotonic()
            try:
                response = urllib.request.urlopen(req, timeout=10)
            except urllib.error.HTTPError as exc:
                response = exc
            with response:
                body = json.loads(response.read())
                if response.status != 404 or body.get('error', {}).get('code') != 'not_found':
                    raise AssertionError('service mode control route not denied')
            probe.TIMES.append((path, time.monotonic() - start))
    probe.request('GET', '/summary', caller='unknown-token', expected=401)
    probe.request('GET', '/deployments/d001', caller='fixture-team-0', expected=404)
    summary()
    print('Service-mode test controls denied, auth enforced, populated state unchanged: PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['before', 'after', 'load', 'populated',
                                          'mixed', 'mixed-restart', 'secured'])
    parser.add_argument('--url', default='http://exposure:8173')
    args = parser.parse_args()
    probe.BASE = args.url.rstrip('/')
    modes = {'before': probe.before, 'after': probe.after, 'load': probe.load,
             'populated': probe.populated, 'mixed': mixed, 'mixed-restart': mixed_restart, 'secured': secured}
    modes[args.phase]()
    ordinary = [t for p, t in probe.TIMES if p not in ('/_test/reset', '/_test/import')]
    transfers = [t for p, t in probe.TIMES if p in ('/_test/reset', '/_test/import')]
    report = {'phase': args.phase, 'requests': len(probe.TIMES),
              'ordinary_max_s': max(ordinary, default=0),
              'transfer_max_s': max(transfers, default=0),
              'over_1s': sum(t > 1 for t in ordinary),
              'over_10s_transfer': sum(t > 10 for t in transfers)}
    print('PHASE_RESULT ' + json.dumps(report), flush=True)
    if not probe.TIMES or report['over_1s'] or report['over_10s_transfer']:
        raise AssertionError('HTTP phase latency gate failed')


if __name__ == '__main__':
    main()
