"""Build and test an isolated Docker container, retaining its volume as evidence.
Run from repository root: python3 stage-1/builder_check.py [--load]
"""
import pathlib
import subprocess
import sys
import time
import uuid

ROOT = pathlib.Path(__file__).resolve().parent
NAME = 'exposure-builder-' + uuid.uuid4().hex[:12]
VOLUME = NAME + '-data'


def docker(*args, capture=False):
    result = subprocess.run(['docker', *args], check=True, text=True,
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout.strip() if capture else None


def healthy():
    start = time.monotonic()
    while time.monotonic() - start < 60:
        running = docker('inspect', '--format', '{{.State.Running}}', NAME, capture=True)
        if running != 'true':
            docker('logs', NAME)
            raise AssertionError('container exited before ready')
        status = docker('inspect', '--format', '{{.State.Health.Status}}', NAME, capture=True)
        if status == 'healthy':
            print('Docker healthy in %.3fs' % (time.monotonic() - start), flush=True)
            return
        time.sleep(.2)
    raise AssertionError('not healthy in 60s')


if __name__ == '__main__':
    docker('build', '-t', 'exposure-stage1:builder', str(ROOT))
    try:
        docker('run', '-d', '--name', NAME, '--cpus', '2', '--memory', '3g', '--network', 'none',
               '-e', 'PORT=8173', '-p', '127.0.0.1::8173', '-v', VOLUME + ':/data', 'exposure-stage1:builder')
        print('Container=%s volume=%s; no outbound network; 2 CPU / 3 GiB; PORT=8173' % (NAME, VOLUME), flush=True)
        healthy()
        docker('cp', str(ROOT / 'http_checks.py'), NAME + ':/tmp/http_checks.py')
        docker('exec', '--user', '0', NAME, 'chmod', '0444', '/tmp/http_checks.py')
        docker('exec', NAME, 'python', '/tmp/http_checks.py', 'before')
        docker('kill', '--signal', 'KILL', NAME)
        docker('start', NAME)
        healthy()
        docker('exec', NAME, 'python', '/tmp/http_checks.py', 'after')
        if '--load' in sys.argv:
            docker('exec', NAME, 'python', '/tmp/http_checks.py', 'load')
            docker('kill', '--signal', 'KILL', NAME)
            docker('start', NAME)
            healthy()
            docker('exec', NAME, 'python', '/tmp/http_checks.py', 'populated')
        print('Builder Docker checks PASS', flush=True)
    finally:
        # Only the exact test container created by this process is touched.
        # The named disk volume remains available for inspection after failure.
        subprocess.run(['docker', 'rm', '-f', NAME], check=False)
        print('Retained synthetic-data volume: ' + VOLUME, flush=True)
