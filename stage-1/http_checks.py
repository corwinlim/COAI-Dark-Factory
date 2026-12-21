"""Synthetic HTTP checks run inside a network-disabled container by builder_check.py."""
import concurrent.futures
import hashlib
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.request

BASE = 'http://127.0.0.1:' + os.environ.get('PORT', '8080')
TOKENS = {'feed': 'fixture-feed', 'scanner': 'fixture-scanner', 'ops': 'fixture-ops'}
TIMES = []
SERIAL = 0


def request(method, path, body=None, caller='ops', key=None, expected=200):
    global SERIAL
    SERIAL += 1
    headers = {'Authorization': 'Bearer ' + TOKENS.get(caller, caller)}
    if method == 'POST':
        headers.update({'Idempotency-Key': key or 'probe-' + str(SERIAL), 'Content-Type': 'application/json'})
    data = None if method == 'GET' else json.dumps(body).encode()
    start = time.monotonic()
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        response = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        raw = response.read()
        result = response.status, json.loads(raw) if raw else None
    elapsed = time.monotonic() - start
    TIMES.append((path, elapsed))
    assert result[0] == expected, (path, expected, result)
    return result


def reset(deployments=1, teams=1):
    body = {'teams': [{'team_id': 't%02d' % i, 'token': 'fixture-team-%d' % i} for i in range(teams)],
            'deployments': [{'deployment_id': 'd%03d' % i, 'team_id': 't%02d' % (i % teams),
                             'criticality': i % 5 + 1, 'windows': list(range(7))} for i in range(deployments)],
            'feed_token': TOKENS['feed'], 'scanner_token': TOKENS['scanner'], 'ops_token': TOKENS['ops']}
    request('POST', '/_test/reset', body, expected=204)


def digest(document):
    return hashlib.sha256(json.dumps(document, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def release(package, v, day=0, key=None):
    return request('POST', '/releases', {'package': package, 'version': v, 'day': day}, 'feed', key, 201)


def before():
    reset()
    release('libz', '1.0.0')
    release('libz', '2.0.0')
    request('POST', '/advisories', {'advisory_id': 'A1', 'package': 'libz',
            'ranges': [{'introduced': None, 'fixed': '2.0.0'}], 'severity': 90, 'likelihood': 0, 'day': 0}, 'feed', expected=201)
    request('POST', '/deployments/d000/scans', {'day': 0, 'packages': [{'package': 'libz', 'version': '1.0.0'}]}, 'scanner')
    refusal = {'day': 20, 'packages': [{'package': 'libz', 'version': '3.0.0'}]}
    request('POST', '/deployments/d000/scans', refusal, 'scanner', 'refusal', 409)
    release('libz', '3.0.0')
    request('POST', '/tokens', {'role': 'scanner', 'token': 'fixture-scanner-new', 'day': 0})
    def duplicate(_):
        return release('libz', '4.0.0', key='concurrent-same')
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=50) as pool:
        results = list(pool.map(duplicate, range(50)))
    assert all(r == results[0] for r in results)
    print('50 concurrent duplicate requests: PASS; wall %.4fs' % (time.monotonic() - start))
    def distinct(index):
        return release('parallel', '1.0.%d' % index, key='distinct-%d' % index)
    with concurrent.futures.ThreadPoolExecutor(max_workers=50) as pool:
        results = list(pool.map(distinct, range(50)))
    assert all(result[0] == 201 for result in results)
    print('50 concurrent distinct durable mutations: PASS')
    plan = request('POST', '/plans', {'day': 0, 'slots': 2}, expected=201)[1]['plan']
    assert plan['upgrades'] == [{'deployment_id': 'd000', 'package': 'libz', 'version': '2.0.0'}]
    summary = request('GET', '/summary')[1]
    assert summary == {'day': 0, 'open_exposures': 1, 'overdue': 0, 'exploited_open': 0, 'risk': 90}
    exported = request('GET', '/_test/export')[1]
    with open('/tmp/exposure-probe-digest', 'w') as file:
        file.write(digest(exported))
    print('HTTP lifecycle, plan, token rotation and completed refusal prepared: PASS')


def after():
    exported = request('GET', '/_test/export')[1]
    with open('/tmp/exposure-probe-digest') as file:
        assert file.read() == digest(exported)
    refusal = {'day': 20, 'packages': [{'package': 'libz', 'version': '3.0.0'}]}
    result = request('POST', '/deployments/d000/scans', refusal, 'fixture-scanner-new', 'refusal', 409)
    assert result[1]['error']['code'] == 'unknown_release'
    request('POST', '/deployments/d000/scans', refusal, 'scanner', 'refusal', 401)
    reset()
    request('POST', '/_test/import', exported, expected=204)
    assert digest(request('GET', '/_test/export')[1]) == digest(exported)
    request('POST', '/deployments/d000/scans', refusal, 'fixture-scanner-new', 'refusal', 409)
    request('POST', '/tokens', {'role': 'scanner', 'token': 'fixture-scanner', 'day': 0}, expected=409)
    request('POST', '/deployments/d000/scans', refusal, 'fixture-scanner-new')
    assert request('GET', '/summary')[1]['open_exposures'] == 0
    print('SIGKILL restart exact export, refusal replay, retired tokens, transfer and continuation: PASS')


def load():
    reset(300, 20)
    for p in range(100):
        for v in range(30):
            release('p%03d' % p, '1.%d.0' % v)
    for a in range(600):
        request('POST', '/advisories', {'advisory_id': 'A%03d' % a, 'package': 'p%03d' % (a % 30),
                'ranges': [{'introduced': None, 'fixed': '1.29.0'}],
                'severity': 90, 'likelihood': 1000, 'day': 0}, 'feed', expected=201)
    for d in range(300):
        request('POST', '/deployments/d%03d/scans' % d, {'day': 0, 'packages': [
            {'package': 'p%03d' % p, 'version': '1.0.0'} for p in range(30)]}, 'scanner')
    summary = request('GET', '/summary')[1]
    assert summary['open_exposures'] == 180000 and summary['risk'] == 48600000
    for day in range(180):
        plan = request('POST', '/plans', {'day': day, 'slots': 1000}, expected=201)[1]['plan']
        assert len(plan['upgrades']) == 1000
        pairs = {(u['deployment_id'], u['package']) for u in plan['upgrades']}
        assert len(pairs) == 1000 and all(u['version'] == '1.29.0' for u in plan['upgrades'])
    request('GET', '/exposures?limit=500')
    exported = request('GET', '/_test/export')[1]
    request('POST', '/_test/import', exported, expected=204)
    assert digest(request('GET', '/_test/export')[1]) == digest(exported)
    with open('/tmp/exposure-load-digest', 'w') as file:
        file.write(digest(exported))
    print('Bounded load: 20 teams / 300 deployments / 100 packages / 3000 releases / 600 advisories / 30 packages per deployment / 180 days / 180000 exposures: PASS')


def populated():
    with open('/tmp/exposure-load-digest') as file:
        assert file.read() == digest(request('GET', '/_test/export')[1])
    assert request('GET', '/summary')[1]['open_exposures'] == 180000
    def read(_):
        return request('GET', '/summary')
    with concurrent.futures.ThreadPoolExecutor(max_workers=50) as pool:
        results = list(pool.map(read, range(50)))
    assert all(result == results[0] for result in results)
    print('Populated SIGKILL/restart state and 50-way summary contention: PASS')


if __name__ == '__main__':
    globals()[sys.argv[1]]()
    ordinary = [t for path, t in TIMES if path not in ('/_test/reset', '/_test/import')]
    transfers = [t for path, t in TIMES if path in ('/_test/reset', '/_test/import')]
    print('HTTP requests=%d ordinary max=%.4fs median=%.4fs reset/import max=%.4fs' % (
          len(TIMES), max(ordinary, default=0), statistics.median(ordinary) if ordinary else 0, max(transfers, default=0)))
    print('Slowest requests: ' + repr(sorted(TIMES, key=lambda item: item[1], reverse=True)[:5]))
    assert max(ordinary, default=0) <= 1, 'ordinary request exceeded 1s'
    assert max(transfers, default=0) <= 10, 'reset/import exceeded 10s'
