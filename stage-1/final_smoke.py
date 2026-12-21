import json
import subprocess
import time
import urllib.error
import urllib.request
import uuid

name = 'exposure-smoke-' + uuid.uuid4().hex[:12]
volume = name + '-data'


def docker(*args):
    return subprocess.check_output(['docker', *args], text=True).strip()


def request(method, path, body=None, authorization=None, key=None):
    headers = {'Content-Type': 'application/json'}
    if authorization:
        headers['Authorization'] = 'Bearer ' + authorization
    if key:
        headers['Idempotency-Key'] = key
    req = urllib.request.Request(base + path, method=method, headers=headers,
                                 data=None if method == 'GET' else json.dumps(body).encode())
    start = time.monotonic()
    try:
        response = urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        response.read()
        print('%s %s -> %d in %.4fs' % (method, path, response.status, time.monotonic() - start), flush=True)
        return response.status


try:
    print('Image ' + docker('image', 'inspect', '--format', '{{.Id}}', 'exposure-stage1:final'), flush=True)
    start = time.monotonic()
    docker('run', '-d', '--name', name, '--cpus', '2', '--memory', '3g', '--network', 'bridge',
           '-e', 'PORT=8173', '-p', '127.0.0.1::8173', '-v', volume + ':/data', 'exposure-stage1:final')
    mapping = json.loads(docker('inspect', '--format', '{{json .NetworkSettings.Ports}}', name))
    port = mapping['8173/tcp'][0]['HostPort']
    base = 'http://127.0.0.1:' + port
    while True:
        try:
            assert request('GET', '/health') == 200
            break
        except (urllib.error.URLError, ConnectionResetError, TimeoutError):
            if time.monotonic() - start > 60:
                raise
            time.sleep(.1)
    print('Host published-port health since docker run: %.4fs' % (time.monotonic() - start), flush=True)
    print('UID ' + docker('exec', name, 'id', '-u'), flush=True)
    print('Bridge port publishing; offline behavior is tested separately with --network none', flush=True)
    print('CPU/memory ' + docker('inspect', '--format', '{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}}', name), flush=True)
    assert request('POST', '/_test/reset', {'teams': [], 'deployments': [], 'feed_token': 'smoke-fixture-feed',
                                          'scanner_token': 'smoke-fixture-scanner', 'ops_token': 'smoke-fixture-ops'}) == 204
    assert request('POST', '/releases', {'package': 'smoke', 'version': '0.0.0', 'day': 0},
                   'smoke-fixture-feed', 'smoke-key') == 201
    assert request('POST', '/_test/reset', None) == 422
    assert request('POST', '/_test/import', {'format': 'exposure-stage-1-events-v1', 'events': [{'reset': None}]}) == 422
    assert request('GET', '/summary', authorization='smoke-fixture-ops') == 200
    print('Final-source build, host port, PORT override and basic HTTP smoke: PASS (latency gate remains blocked)', flush=True)
except Exception:
    print(docker('logs', name), flush=True)
    print(docker('inspect', '--format', '{{json .State}}', name), flush=True)
    raise
finally:
    subprocess.run(['docker', 'rm', '-f', name], check=False)
    print('Retained volume ' + volume, flush=True)
