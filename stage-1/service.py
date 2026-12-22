"""Exposure HTTP service. No runtime network clients or third-party dependencies."""
import argparse
import copy
import hmac
from bisect import bisect_right
import json
import os
import re
import sqlite3
import threading
import time
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs, unquote

ID = re.compile(r'[A-Za-z0-9_.:-]{1,64}\Z', re.ASCII)
PACKAGE = re.compile(r'[a-z0-9][a-z0-9-]{0,63}\Z', re.ASCII)
UNCONFIGURED = object()
# The public contest contract needs unauthenticated transfer controls. Only
# harness mode enables them; service mode must be provisioned offline.
BODY_LIMIT = 1024 * 1024
TRANSFER_LIMIT = 32 * 1024 * 1024
MAX_CONNECTIONS = 64
IO_TIMEOUT = 10
MODES = ('harness', 'service')
VERSION = re.compile(r'(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\Z', re.ASCII)


class Failure(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


def fail(code, status=409):
    raise Failure(status, code)


def require(ok):
    if not ok:
        fail('validation_failed', 422)


def obj(value, required, optional=()):
    require(type(value) is dict and set(required) <= value.keys()
            and value.keys() <= set(required) | set(optional))


def integer(value, lo=0, hi=None):
    require(type(value) is int and value >= lo and (hi is None or value <= hi))


def name(value, pattern=ID):
    require(type(value) is str and pattern.fullmatch(value) is not None)


def token(value):
    require(type(value) is str and bool(value))


def version(value):
    name(value, VERSION)
    return version_tuple(value)


@lru_cache(maxsize=16384)
def version_tuple(value):
    return tuple(map(int, value.split('.')))


def windows(value):
    require(type(value) is list and 1 <= len(value) <= 7)
    for day in value:
        integer(day, 0, 6)
    require(len(set(value)) == len(value))


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def parse(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result)
            result[key] = value
        return result
    try:
        return json.loads(raw, object_pairs_hook=pairs,
                          parse_constant=lambda _: fail('validation_failed', 422))
    except (ValueError, UnicodeError, RecursionError):
        fail('validation_failed', 422)


def error(exc):
    return exc.status, {'error': {'code': exc.code, 'message': exc.code.replace('_', ' ')}}


def validate_reset(body):
    obj(body, ('teams', 'deployments', 'feed_token', 'scanner_token', 'ops_token'))
    require(type(body['teams']) is list and type(body['deployments']) is list)
    teams, deployments, tokens = set(), set(), set()
    for role in ('feed', 'scanner', 'ops'):
        value = body[role + '_token']
        token(value)
        require(value not in tokens)
        tokens.add(value)
    for team in body['teams']:
        obj(team, ('team_id', 'token'))
        name(team['team_id'])
        token(team['token'])
        require(team['team_id'] not in teams and team['token'] not in tokens)
        teams.add(team['team_id'])
        tokens.add(team['token'])
    for deployment in body['deployments']:
        obj(deployment, ('deployment_id', 'team_id', 'criticality', 'windows'))
        name(deployment['deployment_id'])
        name(deployment['team_id'])
        integer(deployment['criticality'], 1, 5)
        windows(deployment['windows'])
        require(deployment['deployment_id'] not in deployments and deployment['team_id'] in teams)
        deployments.add(deployment['deployment_id'])


class State:
    def __init__(self, reset=UNCONFIGURED):
        self.day = 0
        self.callers = {}
        self.reserved = set()
        self.deployments = {}
        self.releases = {}
        self.advisories = {}
        self.by_package = {}
        self.exposures = {}
        self.plans = {}
        self.retries = {}
        self.plan_cache = {}
        self.plan_boundaries = None
        self.summary_cache = None
        self.exposure_keys = None
        self.match_cache = {}
        if reset is not UNCONFIGURED:
            validate_reset(reset)
            for role in ('feed', 'scanner', 'ops'):
                self.callers['role:' + role] = reset[role + '_token']
            for team in reset['teams']:
                self.callers['team:' + team['team_id']] = team['token']
            self.reserved.update(self.callers.values())
            for deployment in reset['deployments']:
                value = copy.deepcopy(deployment)
                value.update(packages=[], last_scan_day=None)
                self.deployments[value['deployment_id']] = value

    def authenticate(self, header):
        if not header or not header.startswith('Bearer '):
            fail('unauthenticated', 401)
        value = header[7:].encode('utf-8', 'surrogatepass')
        matched = None
        for caller, current in self.callers.items():
            if hmac.compare_digest(current.encode('utf-8', 'surrogatepass'), value):
                matched = caller
        if matched is not None:
            return matched
        fail('unauthenticated', 401)

    def route(self, method, path, caller):
        parts = path.split('/')
        route, target, roles = None, None, ()
        if method == 'POST' and path in ('/tokens', '/releases', '/advisories', '/plans'):
            route = path[1:]
            roles = ('role:feed',) if route in ('releases', 'advisories') else ('role:ops',)
        elif method == 'GET' and path in ('/exposures', '/summary'):
            route = path[1:]
            roles = ('role:ops', 'team') if route == 'exposures' else ('role:ops',)
        elif len(parts) in (3, 4) and parts[1] in ('deployments', 'advisories'):
            target = unquote(parts[2])
            if parts[1] == 'deployments':
                if len(parts) == 3 and method == 'GET':
                    route, roles = 'deployment', ('role:ops', 'team')
                elif len(parts) == 4 and method == 'POST' and parts[3] in ('scans', 'changes'):
                    route = parts[3]
                    roles = ('role:scanner',) if route == 'scans' else ('role:ops',)
            elif len(parts) == 3 and method == 'GET':
                route, roles = 'advisory', ('role:ops',)
            elif len(parts) == 4 and method == 'POST' and parts[3] == 'exploited':
                route, roles = 'exploited', ('role:feed',)
        if route is None:
            fail('not_found', 404)
        if caller not in roles and not ('team' in roles and caller.startswith('team:')):
            fail('forbidden', 403)
        if target is not None:
            records = self.deployments if route in ('deployment', 'scans', 'changes') else self.advisories
            if target not in records:
                fail('not_found', 404)
            if caller.startswith('team:') and records[target]['team_id'] != caller[5:]:
                fail('not_found', 404)
        return route, target

    def validate(self, route, body):
        if route == 'releases':
            obj(body, ('package', 'version', 'day'))
            name(body['package'], PACKAGE)
            version(body['version'])
        elif route == 'advisories':
            obj(body, ('advisory_id', 'package', 'ranges', 'severity', 'likelihood', 'day'))
            name(body['advisory_id'])
            name(body['package'], PACKAGE)
            integer(body['severity'], 0, 100)
            integer(body['likelihood'], 0, 1000)
            require(type(body['ranges']) is list and 1 <= len(body['ranges']) <= 10)
            for item in body['ranges']:
                obj(item, ('introduced', 'fixed'))
                lo, hi = item['introduced'], item['fixed']
                if lo is not None:
                    version(lo)
                if hi is not None:
                    version(hi)
                require(lo is None or hi is None or version(lo) < version(hi))
        elif route == 'scans':
            obj(body, ('day', 'packages'))
            require(type(body['packages']) is list)
            seen = set()
            for item in body['packages']:
                obj(item, ('package', 'version'))
                name(item['package'], PACKAGE)
                version(item['version'])
                require(item['package'] not in seen)
                seen.add(item['package'])
        elif route == 'changes':
            obj(body, ('day',), ('criticality', 'windows'))
            require('criticality' in body or 'windows' in body)
            if 'criticality' in body:
                integer(body['criticality'], 1, 5)
            if 'windows' in body:
                windows(body['windows'])
        elif route == 'tokens':
            obj(body, ('token', 'day'), ('role', 'team_id'))
            require(('role' in body) != ('team_id' in body))
            token(body['token'])
            if 'role' in body:
                require(body['role'] in ('feed', 'scanner'))
            else:
                name(body['team_id'])
        elif route == 'plans':
            obj(body, ('day', 'slots'))
            integer(body['slots'], 0, 1000)
        elif route == 'exploited':
            obj(body, ('day',))
        else:
            fail('not_found', 404)
        integer(body['day'])

    def matches(self, advisory, value):
        key = advisory['advisory_id'], value
        cached = self.match_cache.get(key)
        if cached is None:
            v = version_tuple(value)
            cached = any((r['introduced'] is None or version_tuple(r['introduced']) <= v)
                         and (r['fixed'] is None or v < version_tuple(r['fixed'])) for r in advisory['ranges'])
            self.match_cache[key] = cached
        return cached

    def refresh(self, deployment_ids, advisory_ids, day):
        for did in deployment_ids:
            deployment = self.deployments[did]
            packages = {p['package']: p['version'] for p in deployment['packages']}
            for aid in advisory_ids:
                advisory = self.advisories[aid]
                current = packages.get(advisory['package'])
                key = (did, aid)
                if current is not None and self.matches(advisory, current):
                    if key not in self.exposures:
                        severity = advisory['severity']
                        duration = 7 if severity >= 90 else 30 if severity >= 70 else 90 if severity >= 40 else 180
                        self.exposures[key] = {'deployment_id': did, 'advisory_id': aid,
                                               'package': advisory['package'], 'version': current,
                                               'opened_day': day, 'fix_by': day + duration}
                    else:
                        self.exposures[key]['version'] = current
                else:
                    self.exposures.pop(key, None)

    def exposure(self, value):
        result = dict(value)
        result['exploited'] = self.advisories[value['advisory_id']]['exploited_day'] is not None
        result['overdue'] = self.day > value['fix_by']
        return result

    def weight(self, exposure, day):
        advisory = self.advisories[exposure['advisory_id']]
        exploited = advisory['exploited_day'] is not None and advisory['exploited_day'] <= day
        return self.deployments[exposure['deployment_id']]['criticality'] * advisory['severity'] * (10 if exploited else 1) * (5 if day > exposure['fix_by'] else 1)

    def get(self, route, target, query, caller):
        if route == 'deployment':
            return {'deployment': self.deployments[target]}
        if route == 'advisory':
            return {'advisory': self.advisories[target]}
        if route == 'summary':
            if self.summary_cache is not None and self.summary_cache['day'] == self.day:
                return self.summary_cache
            values = list(self.exposures.values())
            self.summary_cache = {'day': self.day, 'open_exposures': len(values),
                    'overdue': sum(self.day > v['fix_by'] for v in values),
                    'exploited_open': sum(self.advisories[v['advisory_id']]['exploited_day'] is not None for v in values),
                    'risk': sum(self.weight(v, self.day) for v in values)}
            return self.summary_cache
        require(query.keys() <= {'deployment_id', 'limit', 'after'} and all(len(v) == 1 for v in query.values()))
        did = query.get('deployment_id', [None])[0]
        if did is not None:
            if did not in self.deployments or (caller.startswith('team:') and self.deployments[did]['team_id'] != caller[5:]):
                fail('not_found', 404)
        limit = query.get('limit', ['100'])[0]
        require(re.fullmatch(r'[0-9]+', limit, re.ASCII) is not None and len(limit) <= 10)
        limit = int(limit)
        integer(limit, 1, 500)
        after = None
        if 'after' in query:
            after = tuple(query['after'][0].split('/'))
            require(len(after) == 2)
            for item in after:
                name(item)
        values = []
        if self.exposure_keys is None:
            self.exposure_keys = sorted(self.exposures)
        for key in self.exposure_keys:
            if after is not None and key <= after:
                continue
            if did is not None and key[0] != did:
                continue
            if caller.startswith('team:') and self.deployments[key[0]]['team_id'] != caller[5:]:
                continue
            values.append(self.exposure(self.exposures[key]))
            if len(values) > limit:
                break
        return {'exposures': values[:limit], 'has_more': len(values) > limit}

    def mutate(self, route, target, body):
        day = body['day']
        if day < self.day:
            fail('stale_time')
        if route == 'releases':
            package, v = body['package'], body['version']
            if v in self.releases.get(package, {}):
                fail('already_released')
            result = copy.deepcopy(body)
            self.releases.setdefault(package, {})[v] = day
            return 201, {'release': result}
        if route == 'advisories':
            aid = body['advisory_id']
            if aid in self.advisories:
                fail('already_exists')
            result = copy.deepcopy(body)
            result['published_day'] = result.pop('day')
            result['exploited_day'] = None
            self.advisories[aid] = result
            self.by_package.setdefault(body['package'], set()).add(aid)
            self.refresh(self.deployments, [aid], day)
            return 201, {'advisory': result}
        if route == 'exploited':
            result = self.advisories[target]
            if result['exploited_day'] is not None:
                fail('already_exploited')
            result['exploited_day'] = day
            return 200, {'advisory': result}
        if route == 'scans':
            if any(p['version'] not in self.releases.get(p['package'], {}) for p in body['packages']):
                fail('unknown_release')
            deployment = self.deployments[target]
            packages = sorted(body['packages'], key=lambda p: p['package'])
            if packages != deployment['packages']:
                old = {p['package']: p['version'] for p in deployment['packages']}
                new = {p['package']: p['version'] for p in packages}
                affected = {p for p in old.keys() | new.keys() if old.get(p) != new.get(p)}
                deployment['packages'] = copy.deepcopy(packages)
                aids = set().union(*(self.by_package.get(p, set()) for p in affected))
                self.refresh([target], aids, day)
                self.invalidate_domain_caches()
            # A fresh unchanged scan is still an acknowledged durable event.
            # Time advances in post(); summary_cache checks its own day, and
            # plan_cache keys include the weekday and overdue boundary.
            deployment['last_scan_day'] = day
            return 200, {'deployment': deployment}
        if route == 'changes':
            deployment = self.deployments[target]
            for field in ('criticality', 'windows'):
                if field in body:
                    deployment[field] = copy.deepcopy(body[field])
            return 200, {'deployment': deployment}
        if route == 'tokens':
            selector = 'role' if 'role' in body else 'team_id'
            caller = ('role:' if selector == 'role' else 'team:') + body[selector]
            if caller not in self.callers:
                fail('not_found', 404)
            if body['token'] in self.reserved:
                fail('token_taken')
            self.reserved.add(body['token'])
            self.callers[caller] = body['token']
            return 200, {'token': {selector: body[selector], 'day': day}}
        if route == 'plans':
            if day in self.plans:
                fail('already_planned')
            slots = body['slots']
            if self.plan_boundaries is None:
                self.plan_boundaries = sorted({e['fix_by'] + 1 for e in self.exposures.values()})
            plan_key = (day % 7, bisect_right(self.plan_boundaries, day), slots)
            if plan_key in self.plan_cache:
                upgrades = copy.deepcopy(self.plan_cache[plan_key])
            else:
                ranked = sorted(self.exposures.values(), key=lambda e: (-self.weight(e, day), e['deployment_id'], e['advisory_id']))
                upgrades, used = [], set()
                # Cache candidate lists per running package/version during this plan.
                candidates = {}
                for exposure in ranked:
                    if len(upgrades) >= slots:
                        break
                    did, package = exposure['deployment_id'], exposure['package']
                    if day % 7 not in self.deployments[did]['windows'] or (did, package) in used:
                        continue
                    current = exposure['version']
                    cache_key = package, current
                    if cache_key not in candidates:
                        candidates[cache_key] = sorted((v for v, released in self.releases.get(package, {}).items()
                                                        if released <= day and version(v) > version(current)), key=version)
                    advisory = self.advisories[exposure['advisory_id']]
                    chosen = next((v for v in candidates[cache_key] if not self.matches(advisory, v)), None)
                    if chosen is not None:
                        upgrades.append({'deployment_id': did, 'package': package, 'version': chosen})
                        used.add((did, package))
                self.plan_cache[plan_key] = copy.deepcopy(upgrades)
            plan = {'day': day, 'slots': slots, 'upgrades': upgrades}
            self.plans[day] = plan
            return 201, {'plan': plan}
        raise AssertionError(route)

    def invalidate_domain_caches(self):
        self.plan_cache.clear()
        self.plan_boundaries = None
        self.summary_cache = None
        self.exposure_keys = None

    def post(self, caller, path, body, key):
        route, target = self.route('POST', path, caller)
        self.validate(route, body)
        require(type(key) is str and 1 <= len(key) <= 200)
        identity = (caller, key)
        signature = encode([path, body])
        previous = self.retries.get(identity)
        if previous is not None:
            if previous[0] != signature:
                return error(Failure(409, 'idempotency_key_reuse')), False
            return copy.deepcopy(previous[1]), False
        try:
            result = self.mutate(route, target, body)
            self.day = max(self.day, body['day'])
            if route not in ('plans', 'tokens', 'scans'):
                self.invalidate_domain_caches()
        except Failure as exc:
            result = error(exc)
        result = copy.deepcopy(result)
        self.retries[identity] = (signature, result)
        return result, True


class Store:
    """An acknowledged event is fsynced before any response is sent.

    The log is the sole durable source; replay also independently validates imports.
    SQLite FULL synchronization makes a transaction survive process termination.
    """
    def __init__(self, path, mode='harness'):
        if mode not in MODES:
            raise ValueError('invalid exposure mode')
        self.mode = mode
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, value TEXT NOT NULL)')
        self.db.commit()
        self.lock = threading.RLock()
        self.events = [json.loads(row[0]) for row in self.db.execute('SELECT value FROM events ORDER BY id')]
        self.state = self.reconstruct(self.events)

    @staticmethod
    def reconstruct(events):
        require(type(events) is list)
        state = State()
        for index, event in enumerate(events):
            require(type(event) is dict)
            if index == 0:
                obj(event, ('reset',))
                state = State(event['reset'])
            else:
                obj(event, ('caller', 'path', 'body', 'key', 'response'))
                require(type(event['caller']) is str and event['caller'] in state.callers)
                require(type(event['path']) is str)
                result, fresh = state.post(event['caller'], event['path'], event['body'], event['key'])
                require(fresh and encode(result) == encode(event['response']))
        return state

    def replace(self, events, state):
        values = [(encode(event),) for event in events]
        with self.db:
            self.db.execute('DELETE FROM events')
            self.db.executemany('INSERT INTO events(value) VALUES (?)', values)
        self.events, self.state = events, state

    def provision(self, body):
        """Offline bootstrap, never replaces existing event history."""
        state = State(body)
        event = {'reset': body}
        with self.lock, self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if self.db.execute('SELECT 1 FROM events LIMIT 1').fetchone():
                fail('already_provisioned')
            self.db.execute('INSERT INTO events(value) VALUES (?)', (encode(event),))
        self.events, self.state = [event], state

    def request(self, method, path, query, auth, raw, key):
        if method == 'GET' and path == '/health':
            return 200, {'status': 'ok'}
        with self.lock:
            if path.startswith('/_test/'):
                if self.mode != 'harness':
                    fail('not_found', 404)
                if method == 'GET' and path == '/_test/export':
                    # Past events are immutable. A list snapshot remains stable
                    # when later requests append events or replace the log.
                    return 200, {'format': 'exposure-stage-1-events-v1', 'events': list(self.events)}
                if method == 'POST' and path == '/_test/reset':
                    body = parse(raw)
                    state = State(body)
                    self.replace([{'reset': body}], state)
                    return 204, None
                if method == 'POST' and path == '/_test/import':
                    body = parse(raw)
                    obj(body, ('format', 'events'))
                    require(body['format'] == 'exposure-stage-1-events-v1')
                    try:
                        state = self.reconstruct(body['events'])
                    except (Failure, TypeError, ValueError, KeyError, RecursionError):
                        fail('validation_failed', 422)
                    self.replace(body['events'], state)
                    return 204, None
                fail('not_found', 404)
            caller = self.state.authenticate(auth)
            route, target = self.state.route(method, path, caller)
            if method == 'GET':
                return 200, copy.deepcopy(self.state.get(route, target, query, caller))
            body = parse(raw)
            result, fresh = self.state.post(caller, path, body, key)
            if fresh:
                event = {'caller': caller, 'path': path, 'body': body, 'key': key, 'response': list(result)}
                try:
                    with self.db:
                        self.db.execute('INSERT INTO events(value) VALUES (?)', (encode(event),))
                except Exception:
                    self.state = self.reconstruct(self.events)
                    raise
                self.events.append(event)
            return result


class Server(ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True

    def __init__(self, *args, **kwargs):
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(*args, **kwargs)

    def get_request(self):
        connection, client = super().get_request()
        connection.settimeout(IO_TIMEOUT)
        return connection, client

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            # Do not allocate unbounded request threads. Overload is a close,
            # not an acknowledged domain mutation.
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'Exposure'
    sys_version = ''

    def log_message(self, *_args):
        pass  # Never log tokens, request bodies or query data.

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request()

    def handle_expect_100(self):
        self.send_error(417)
        self.close_connection = True
        return False

    def read_body(self, length):
        # read1 avoids blocking until the whole body arrives. Enforce an
        # absolute body deadline in addition to per-socket idle timeout.
        deadline = time.monotonic() + IO_TIMEOUT
        raw = bytearray()
        while len(raw) < length:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            self.connection.settimeout(remaining)
            chunk = self.rfile.read1(min(length - len(raw), 65536))
            require(bool(chunk))
            raw.extend(chunk)
        self.connection.settimeout(IO_TIMEOUT)
        return bytes(raw)

    def handle_request(self):
        try:
            split = urlsplit(self.path)
            require(self.path.startswith('/') and not split.scheme and not split.netloc and not split.fragment)
            test_route = split.path.startswith('/_test/')
            if test_route and self.server.store.mode != 'harness':
                fail('not_found', 404)
            auths = self.headers.get_all('Authorization', [])
            if len(auths) > 1:
                fail('unauthenticated', 401)
            auth = auths[0] if auths else None
            raw = b''
            if self.command == 'POST' and not test_route:
                # Authorization and path precedence also hold for malformed JSON.
                with self.server.store.lock:
                    caller = self.server.store.state.authenticate(auth)
                    self.server.store.state.route('POST', split.path, caller)
            lengths = self.headers.get_all('Content-Length', [])
            require(not self.headers.get_all('Transfer-Encoding', []))
            require(len(lengths) <= 1)
            if self.command == 'POST':
                require(len(lengths) == 1 and re.fullmatch(r'[0-9]{1,10}', lengths[0]) is not None)
                length = int(lengths[0])
                limit = TRANSFER_LIMIT if test_route else BODY_LIMIT
                if length > limit:
                    fail('payload_too_large', 413)
                raw = self.read_body(length)
            else:
                require(not lengths or lengths[0] == '0')
            keys = self.headers.get_all('Idempotency-Key', [])
            require(len(keys) <= 1)
            result = self.server.store.request(self.command, split.path,
                                               parse_qs(split.query, keep_blank_values=True, max_num_fields=32),
                                               auth, raw, keys[0] if keys else None)
        except TimeoutError:
            result = error(Failure(408, 'request_timeout'))
        except Failure as exc:
            result = error(exc)
        except (ValueError, UnicodeError, RecursionError):
            result = error(Failure(422, 'validation_failed'))
        except Exception:
            result = error(Failure(500, 'internal_error'))
        status, body = result
        data = b'' if body is None else encode(body).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            # Closing prevents unread invalid/unauthorized bodies becoming requests.
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        self.close_connection = True


def main():
    parser = argparse.ArgumentParser(description='Exposure Stage 1')
    parser.add_argument('--provision', metavar='RESET_FILE',
                        help='offline one-time initialization of a new service database')
    args = parser.parse_args()
    mode = os.environ.get('EXPOSURE_MODE', 'harness')
    if mode not in MODES:
        parser.error('EXPOSURE_MODE must be harness or service')
    os.umask(0o077)
    store = Store(os.environ.get('STATE_PATH', '/data/exposure.sqlite3'), mode)
    if args.provision:
        if mode != 'service':
            parser.error('offline provisioning requires EXPOSURE_MODE=service')
        try:
            with open(args.provision, 'rb') as f:
                raw = f.read(TRANSFER_LIMIT + 1)
            require(len(raw) <= TRANSFER_LIMIT)
            store.provision(parse(raw))
        except (OSError, Failure, sqlite3.Error):
            parser.exit(1, 'Provisioning rejected; database not reset.\n')
        finally:
            store.db.close()
        return
    if mode == 'service' and not store.events:
        store.db.close()
        parser.exit(1, 'Service mode requires an offline-provisioned database.\n')
    server = Server(('0.0.0.0', int(os.environ.get('PORT', '8080'))), Handler)
    server.store = store
    server.serve_forever()


if __name__ == '__main__':
    main()
