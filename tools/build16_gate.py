"""Post-submission technical gate: exact Git revisions, isolated Docker and pinned harness.

No production release or competition eligibility is inferred. Output is a new
directory outside both checkouts. Only per-run synthetic resources are removed.
"""
import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

BASE_IMAGE = 'python:3.14-slim@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76'
HARNESS_REV = 'eaa253c6a54a2c5bb65bc094519f5508f76f1979'
SHA = re.compile(r'[0-9a-f]{40}\Z')


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def strict_report(report, revision):
    """Extra local release gate, stricter than a partial-suite score."""
    if not isinstance(report, dict):
        raise ValueError('report must be an object')
    expected = {'revision': revision, 'track': 'exposure', 'mode': 'isolated',
                'schema_version': 2, 'state': 'completed', 'provenance': 'working-tree',
                'stages': {'1': 'pass'}, 'highest_contiguous': 1,
                'pytest_args': [], 'implementation_stage': '1', 'overshoot': None,
                'claimed_stage': '1', 'share': 1.0}
    for key, value in expected.items():
        if key not in report or report[key] != value:
            raise ValueError(f'official report mismatch: {key}')
    if type(report['highest_contiguous']) is not int or type(report['schema_version']) is not int:
        raise ValueError('invalid numeric metadata')
    if type(report['share']) not in (int, float):
        raise ValueError('invalid share')
    checks = report.get('checks')
    if not isinstance(checks, dict):
        raise ValueError('missing checks')
    counts = checks.get('1', {})
    if not isinstance(counts, dict):
        raise ValueError('missing stage-1 counts')
    collected, passed = counts.get('collected'), counts.get('passed')
    if type(collected) is not int or type(passed) is not int or collected <= 0 or passed != collected:
        raise ValueError('not every shipped stage-1 check passed')
    for key in ('failed', 'errors', 'skipped', 'deselected', 'xfailed', 'leaks', 'fabrications', 'xpassed'):
        value = counts.get(key, 0 if key == 'xpassed' else None)
        if type(value) is not int or value != 0:
            raise ValueError('non-green count: ' + key)
    if not re.fullmatch(r'[0-9a-f]{64}', str(report.get('suite_digest', ''))):
        raise ValueError('missing suite digest')
    return {'passed': passed, 'collected': collected, 'suite_digest': report['suite_digest']}


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def validate_phase(data, name):
    if (not isinstance(data, dict) or data.get('phase') != name
            or type(data.get('requests')) is not int or data['requests'] <= 0):
        raise ValueError('invalid phase result')
    for key, maximum in (('ordinary_max_s', 1), ('transfer_max_s', 10)):
        if not number(data.get(key)) or data[key] > maximum:
            raise ValueError('phase exceeded limit: ' + key)
    for key in ('over_1s', 'over_10s_transfer'):
        if type(data.get(key)) is not int or data[key] != 0:
            raise ValueError('invalid phase count: ' + key)


def validate_trials(trials):
    if len(trials) != 3:
        raise ValueError('expected three mixed trial receipts')
    for trial, data in enumerate(trials, 1):
        if (not isinstance(data, dict) or data.get('trial') != trial
                or data.get('requests') != 50 or data.get('correct') != 50
                or data.get('over_1s') != 0):
            raise ValueError('mixed trial counters failed')
        rows = data.get('measurements')
        if not isinstance(rows, list) or len(rows) != 50:
            raise ValueError('mixed measurements absent')
        if any(not isinstance(row, dict) for row in rows):
            raise ValueError('invalid mixed measurement')
        if [row.get('index') for row in rows] != list(range(50)):
            raise ValueError('missing or duplicate mixed request index')
        for i, row in enumerate(rows):
            if (row.get('kind') != ('scan' if i < 25 else 'summary')
                    or row.get('correct') is not True or row.get('error') is not None
                    or not number(row.get('seconds')) or row['seconds'] > 1):
                raise ValueError('mixed request incorrect or too slow')
        if data.get('max_s') != max(row['seconds'] for row in rows):
            raise ValueError('mixed maximum does not match raw measurements')


class Gate:
    def __init__(self, repo, harness, out, revision):
        self.repo, self.harness, self.out, self.revision = repo, harness, out, revision
        self.run_id = uuid.uuid4().hex[:16]
        self.name = 'coai-b16-' + self.run_id
        self.image = self.name + ':service'
        self.service = self.name + '-service'
        self.network = self.name + '-net'
        self.data = self.name + '-data'
        self.probes = self.name + '-probes'
        self.cleanup = []
        self.report = {'schema': 'coai.build16.3.v1', 'run_id': self.run_id,
                       'candidate_revision': revision, 'harness_revision': HARNESS_REV,
                       'started_at': utc(), 'technical_gate': 'HOLD',
                       'release_gate': 'HOLD', 'checks': {}, 'resources': {'prefix': self.name},
                       'limitations': ['Post-submission developer verification; not a judged BAND run.',
                                       'Shipped harness checks only; no hidden tests or independent reviewer sign-off.',
                                       'Competition branch remains frozen.']}
        self.save()

    def save(self):
        pending = self.out / 'gate.json.tmp'
        pending.write_text(json.dumps(self.report, indent=2) + '\n', encoding='utf-8')
        pending.replace(self.out / 'gate.json')

    def cmd(self, label, args, cwd=None, timeout=120, check=True, log=True):
        args = list(map(str, args))
        print(f'[{label}]', flush=True)
        try:
            result = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding='utf-8', errors='replace', timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            if log:
                partial = getattr(exc, 'stdout', '') or ''
                if isinstance(partial, bytes):
                    partial = partial.decode('utf-8', errors='replace')
                (self.out / (label + '.log')).write_text(partial + '\n' + str(exc) + '\n',
                                                          encoding='utf-8')
            raise RuntimeError(label + ' could not execute') from exc
        if log:
            (self.out / (label + '.log')).write_text(
                result.stdout + f'\nEXIT_CODE={result.returncode}\n', encoding='utf-8')
        if check and result.returncode:
            raise RuntimeError(f'{label} failed (exit {result.returncode}); see log')
        return result

    def docker(self, label, *args, **kwargs):
        return self.cmd(label, ['docker', *args], **kwargs)

    def inspect(self, name):
        return json.loads(self.docker('inspect-' + name, 'inspect', name, log=False).stdout)[0]

    def record(self, label, fn):
        try:
            value = fn()
            self.report['checks'][label] = {'status': 'PASS', 'result': value}
        except Exception as exc:
            self.report['checks'][label] = {'status': 'FAIL', 'error': str(exc)}
        self.save()
        return self.report['checks'][label]['status'] == 'PASS'

    def verify_checkout(self, root, revision):
        actual = self.cmd('revision-' + root.name, ['git', '-C', root, 'rev-parse', 'HEAD']).stdout.strip()
        if actual != revision:
            raise ValueError(f'wrong revision in {root.name}: {actual}')
        dirty = self.cmd('status-' + root.name, ['git', '-C', root, 'status', '--porcelain=v1',
                                               '--untracked-files=all']).stdout
        if dirty.strip():
            raise ValueError(f'checkout is not clean: {root.name}')
        return actual

    def preflight(self):
        self.verify_checkout(self.repo, self.revision)
        self.verify_checkout(self.harness, HARNESS_REV)
        source = self.repo / 'stage-1/service.py'
        dockerfile = self.repo / 'stage-1/Dockerfile'
        if dockerfile.read_text(encoding='utf-8').splitlines()[0] != 'FROM ' + BASE_IMAGE:
            raise ValueError('base image digest is not pinned to reviewed build')
        return {'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
                'base_image': BASE_IMAGE, 'dockerfile_sha256': hashlib.sha256(dockerfile.read_bytes()).hexdigest()}

    def unit_tests(self):
        stage = self.cmd('stage1-unittest', [sys.executable, '-m', 'unittest', '-v'],
                         cwd=self.repo / 'stage-1')
        gate = self.cmd('gate-unittest', [sys.executable, '-m', 'unittest', 'discover', '-s', 'tools',
                                         '-p', 'test_build16_gate.py', '-v'], cwd=self.repo)
        counts = {}
        for name, result, minimum in (('stage1', stage, 21), ('gate', gate, 10)):
            match = re.search(r'Ran (\d+) tests? in ', result.stdout)
            if not match or int(match[1]) < minimum:
                raise RuntimeError('expected regression tests did not execute: ' + name)
            counts[name] = int(match[1])
        return counts

    def healthy(self, label):
        start = time.monotonic()
        while time.monotonic() - start < 60:
            state = self.inspect(self.service)['State']
            if not state.get('Running'):
                raise RuntimeError('service exited before health: ' + label)
            if state.get('Health', {}).get('Status') == 'healthy':
                elapsed = time.monotonic() - start
                if elapsed > 60:
                    break
                self.report['resources'].setdefault('health_seconds', {})[label] = elapsed
                self.save()
                return
            time.sleep(.25)
        raise RuntimeError('service health exceeded 60 seconds: ' + label)

    @staticmethod
    def security_config(container, mode):
        host = container['HostConfig']
        cfg = container['Config']
        opts = host.get('SecurityOpt') or []
        if (host.get('Privileged') is not False or host.get('ReadonlyRootfs') is not True
                or {x.upper() for x in (host.get('CapDrop') or [])} != {'ALL'}
                or host.get('CapAdd')
                or not any(x in opts for x in ('no-new-privileges', 'no-new-privileges:true'))
                or host.get('PidsLimit') != 128 or host.get('PidMode') == 'host'
                or cfg.get('User') != '10001:10001'
                or [e for e in cfg.get('Env', []) if e.startswith('EXPOSURE_MODE=')] != ['EXPOSURE_MODE=' + mode]):
            raise ValueError('service security configuration mismatch')
        return {'read_only_root': True, 'cap_drop': 'ALL', 'no_new_privileges': True,
                'privileged': False, 'pids_limit': 128, 'user': cfg['User'], 'mode': mode}

    def check_isolation(self, container, mode='harness'):
        host = container['HostConfig']
        if (host.get('NanoCpus') != 2_000_000_000 or host.get('Memory') != 3 * 1024**3
                or host.get('MemorySwap') != 3 * 1024**3):
            raise ValueError('service CPU/memory limit mismatch')
        if host.get('PortBindings'):
            raise ValueError('service exposes a published port')
        nets = container['NetworkSettings']['Networks']
        if set(nets) != {self.network}:
            raise ValueError('service network mismatch')
        mounted = [m for m in container['Mounts']
                   if m['Destination'] == '/data' and m.get('Name') == self.data]
        if len(mounted) != 1 or len(container['Mounts']) != 1 or mounted[0].get('RW') is not True:
            raise ValueError('service data volume mismatch')
        security = self.security_config(container, mode)
        network = self.inspect(self.network)
        if network.get('Internal') is not True:
            raise ValueError('service network is not internal')
        return {'service_id': container['Id'], 'image_id': container['Image'],
                'nano_cpus': host['NanoCpus'], 'memory_bytes': host['Memory'], 'memory_swap_bytes': host['MemorySwap'],
                'network_id': network['Id'], 'internal_network': True,
                'published_ports': False, 'data_volume': self.data, 'security': security}

    def phase(self, name):
        container = self.name + '-client-' + name
        args = ['create', '--name', container, '--network', self.network,
                '--user', '0:0', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                '--read-only',
                '--mount', f'type=volume,source={self.probes},target=/tmp',
                '--mount', f'type=bind,source={self.repo / "stage-1/isolated_probe.py"},target=/app/isolated_probe.py,readonly',
                '--mount', f'type=bind,source={self.repo / "stage-1/http_checks.py"},target=/app/http_checks.py,readonly',
                '--entrypoint', 'python', self.report['resources']['image_id'],
                '/app/isolated_probe.py', name]
        self.docker('create-client-' + name, *args)
        self.cleanup.append(('container', container))
        meta = self.inspect(container)
        if (meta['Id'] in (self.report['resources']['service_id'],
                                  self.report['resources'].get('secured_service', {}).get('service_id'))
                or meta['HostConfig'].get('NetworkMode') not in
                    (self.network, self.report['resources']['network_id'])
                or meta['HostConfig'].get('PortBindings')
                or meta['HostConfig'].get('PidMode') == 'host'):
            raise ValueError('client is not a separate container')
        self.report['resources'].setdefault('client_ids', {})[name] = meta['Id']
        self.save()
        result = self.docker('probe-' + name, 'start', '-a', container, timeout=1800, check=False)
        if result.returncode != 0 or self.inspect(container)['State'].get('ExitCode') != 0:
            raise RuntimeError('HTTP probe failed: ' + name)
        lines = [line.removeprefix('PHASE_RESULT ') for line in result.stdout.splitlines()
                 if line.startswith('PHASE_RESULT ')]
        if len(lines) != 1:
            raise RuntimeError('missing or ambiguous phase result: ' + name)
        data = json.loads(lines[0])
        validate_phase(data, name)
        if name == 'mixed':
            trials = [json.loads(line.removeprefix('MIXED_TRIAL '))
                      for line in result.stdout.splitlines() if line.startswith('MIXED_TRIAL ')]
            validate_trials(trials)
            data['trials'] = [{k: v for k, v in t.items() if k != 'measurements'} for t in trials]
        self.report['resources'].setdefault('phases', {})[name] = data
        self.save()

    def restart(self, label):
        self.docker('sigkill-' + label, 'kill', '--signal', 'KILL', self.service)
        self.docker('restart-' + label, 'start', self.service)
        self.check_isolation(self.inspect(self.service))
        self.healthy(label)

    def start_service(self, mode):
        self.docker('start-service-' + mode, 'run', '-d', '--name', self.service,
                    '--cpus', '2', '--memory', '3g', '--memory-swap', '3g',
                    '--network', self.network, '--network-alias', 'exposure',
                    '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                    '--pids-limit', '128',
                    '--mount', f'type=volume,source={self.data},target=/data',
                    '-e', 'PORT=8173', '-e', 'EXPOSURE_MODE=' + mode, self.image)
        self.cleanup.append(('container', self.service))
        return self.check_isolation(self.inspect(self.service), mode)

    def runtime_security(self, mode):
        result = self.docker('runtime-security-' + mode, 'exec', self.service, 'python', '-c',
            'import json,os,stat; s=dict(line.split(":",1) for line in open("/proc/self/status") if ":" in line); '
            'print(json.dumps({"uid":os.getuid(),"cap_eff":int(s["CapEff"].strip(),16),'
            '"no_new_privs":int(s["NoNewPrivs"].strip()),'
            '"data_mode":stat.S_IMODE(os.stat("/data").st_mode),'
            '"db_mode":stat.S_IMODE(os.stat(os.environ["STATE_PATH"]).st_mode)}))')
        result = json.loads(result.stdout)
        if result != {'uid': 10001, 'cap_eff': 0, 'no_new_privs': 1, 'data_mode': 0o700, 'db_mode': 0o600}:
            raise ValueError('runtime privilege or file mode mismatch')
        return result

    def isolated(self):
        self.docker('docker-version', 'version', '--format', '{{.Server.Version}}')
        self.docker('build', 'build', '--tag', self.image, self.repo / 'stage-1', timeout=900)
        self.cleanup.append(('image', self.image))
        self.docker('create-network', 'network', 'create', '--internal', self.network)
        self.cleanup.append(('network', self.network))
        for volume in (self.data, self.probes):
            self.docker('volume-' + volume, 'volume', 'create', volume)
            self.cleanup.append(('volume', volume))
        self.report['resources'].update(self.start_service('harness'))
        # Verify the actual bytes executing in the container, not the image tag.
        checksum = self.docker('container-source', 'exec', self.service, 'python', '-c',
                               'import hashlib,os; print(hashlib.sha256(open("/app/service.py","rb").read()).hexdigest()); print(os.getuid())').stdout.splitlines()
        if checksum != [self.report['checks']['provenance']['result']['source_sha256'], '10001']:
            raise ValueError('source checksum or nonroot UID mismatch')
        self.report['resources']['container_source_sha256'] = checksum[0]
        self.report['resources']['uid'] = 10001
        self.healthy('initial')
        self.report['resources']['runtime_security_harness'] = self.runtime_security('harness')
        self.docker('runtime-versions', 'exec', self.service, 'python', '-c',
                    'import sys,sqlite3; print(sys.version); print(sqlite3.sqlite_version)')
        inventory = self.docker('os-package-inventory', 'exec', self.service, 'dpkg-query', '-W',
                                '-f=${Package}\t${Version}\n').stdout
        if not inventory.strip():
            raise ValueError('empty package inventory')
        self.report['resources']['os_package_inventory'] = {
            'packages': len(inventory.splitlines()),
            'sha256': hashlib.sha256(inventory.encode()).hexdigest(),
            'scope': 'inventory only; not a CVE scan'}
        for phase, kill in [('before', False), ('after', True), ('load', False),
                            ('populated', True), ('mixed', True), ('mixed-restart', True)]:
            if kill:
                self.restart(phase)
            self.phase(phase)
        # Reuse only the per-run synthetic volume, never any user database.
        # Retire the old container before reusing its network alias.
        self.docker('stop-harness-service', 'stop', self.service)
        self.docker('retire-harness-service', 'rm', self.service)
        self.cleanup.remove(('container', self.service))
        self.report['resources']['harness_service_retired'] = True
        self.service = self.name + '-secured-service'
        security = self.start_service('service')
        self.report['resources']['secured_service'] = security
        self.healthy('secured')
        self.report['resources']['runtime_security_service'] = self.runtime_security('service')
        self.phase('secured')
        return {'synthetic_full_volume_phases': 6, 'mixed_requests': 150,
                'forced_restarts': 4, 'secured_mode_phase': 'PASS'}

    def remove_resources(self):
        failures = []
        for kind, name in reversed(self.cleanup):
            args = {'container': ['rm', '-f', '-v', name],
                    'network': ['network', 'rm', name],
                    'volume': ['volume', 'rm', name],
                    'image': ['image', 'rm', name]}[kind]
            try:
                result = self.docker('cleanup-' + name.replace(':', '-'), *args, check=False)
                if result.returncode:
                    failures.append(name)
            except RuntimeError:
                failures.append(name)
        if failures:
            raise RuntimeError('cleanup incomplete: ' + ', '.join(failures))
        return {'removed': len(self.cleanup)}

    def official(self):
        # The offline submission check is deliberately informational: no raw room or
        # usage export is created here, and its failure is never erased.
        check = self.cmd('official-offline-check', [sys.executable, '-m', 'harness', 'check',
                         self.repo, '--track', 'exposure'], cwd=self.harness, check=False)
        self.report['offline_submission_check'] = {'exit_code': check.returncode,
                                                    'scope': 'informational; not eligibility proof'}
        self.save()
        dest = self.out / 'official'
        run = self.cmd('official-run', [sys.executable, '-m', 'harness', 'run', '--track', 'exposure',
                       '--repo', self.repo, '--stage', '1', '--mode', 'isolated', '--out', dest],
                       cwd=self.harness, timeout=2700, check=False)
        if run.returncode:
            raise RuntimeError('official isolated harness returned ' + str(run.returncode))
        report = json.loads((dest / 'report.json').read_text(encoding='utf-8'))
        result = strict_report(report, self.revision)
        # Official validator checks the digest against the exact pinned suite.
        self.cmd('official-validate', [sys.executable, '-c',
                 'import json,sys; from harness.report import validate; '
                 'issues=validate(json.load(open(sys.argv[1], encoding="utf-8")), "exposure"); '
                 'print(json.dumps(issues)); sys.exit(bool(issues))', dest / 'report.json'],
                 cwd=self.harness)
        return result

    def run(self):
        try:
            if self.record('provenance', self.preflight):
                self.record('unit_tests', self.unit_tests)
                try:
                    self.record('isolated_docker', self.isolated)
                finally:
                    self.record('cleanup', self.remove_resources)
                self.record('official_shipped_harness', self.official)
                required = ('provenance', 'unit_tests', 'isolated_docker', 'cleanup',
                            'official_shipped_harness')
                if all(self.report['checks'].get(k, {}).get('status') == 'PASS' for k in required):
                    self.report['technical_gate'] = 'PASS'
        finally:
            self.report['finished_at'] = utc()
            self.save()
        print('TECHNICAL_GATE=' + self.report['technical_gate'])
        print('RELEASE_GATE=HOLD (independent review required)')
        print('EVIDENCE=' + str(self.out))
        return 0 if self.report['technical_gate'] == 'PASS' else 1


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo', required=True, type=Path)
    p.add_argument('--harness', required=True, type=Path)
    p.add_argument('--expected-revision', required=True)
    p.add_argument('--out', required=True, type=Path)
    args = p.parse_args()
    repo, harness, out = (v.resolve() for v in (args.repo, args.harness, args.out))
    if not SHA.fullmatch(args.expected_revision):
        p.error('expected-revision must be a full lowercase commit SHA')
    if out.is_relative_to(repo) or out.is_relative_to(harness):
        p.error('output must be outside both Git checkouts')
    if out.exists():
        p.error('output directory already exists; preserve prior evidence')
    out.mkdir(parents=True, exist_ok=False)
    return Gate(repo, harness, out, args.expected_revision).run()


if __name__ == '__main__':
    sys.exit(main())
