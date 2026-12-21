"""Contract regressions; synthetic tokens only. Run: python -m unittest -v."""
import concurrent.futures
import copy
import json
import os
import tempfile
import unittest

from service import Store, Failure, error, encode

RESET = {'teams': [{'team_id': 't1', 'token': 'synthetic-team-1'},
                   {'team_id': 't2', 'token': 'synthetic-team-2'}],
         'deployments': [{'deployment_id': 'd1', 'team_id': 't1', 'criticality': 3, 'windows': list(range(7))},
                         {'deployment_id': 'd2', 'team_id': 't2', 'criticality': 5, 'windows': [0]}],
         'feed_token': 'synthetic-feed', 'scanner_token': 'synthetic-scanner', 'ops_token': 'synthetic-ops'}
TOKENS = {'feed': RESET['feed_token'], 'scanner': RESET['scanner_token'], 'ops': RESET['ops_token'],
          't1': RESET['teams'][0]['token'], 't2': RESET['teams'][1]['token']}


class Contract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temp.name, 'state.sqlite3')
        self.store = Store(self.path)
        self.counter = 0
        self.assertEqual(self.call('POST', '/_test/reset', RESET)[0], 204)

    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()

    def call(self, method, path, body=None, role='ops', key=None, query=None, raw=None):
        self.counter += 1
        try:
            return self.store.request(method, path, query or {}, 'Bearer ' + TOKENS.get(role, role),
                                      raw if raw is not None else encode(body).encode(),
                                      key if key is not None else str(self.counter))
        except Failure as exc:
            return error(exc)

    def post(self, path, body, role='feed', key=None, expected=201):
        result = self.call('POST', path, body, role, key)
        self.assertEqual(result[0], expected, result)
        return result

    def release(self, v, day=0, package='libz'):
        return self.post('/releases', {'package': package, 'version': v, 'day': day})

    def advisory(self, aid='A1', severity=75, day=0, ranges=None):
        return self.post('/advisories', {'advisory_id': aid, 'package': 'libz',
                         'ranges': ranges or [{'introduced': '1.0.0', 'fixed': '2.0.0'}],
                         'severity': severity, 'likelihood': 120, 'day': day})

    def scan(self, v, day=0, did='d1', key=None):
        packages = [] if v is None else [{'package': 'libz', 'version': v}]
        return self.post('/deployments/' + did + '/scans', {'day': day, 'packages': packages},
                         'scanner', key, 200)

    def exposures(self):
        return self.call('GET', '/exposures')[1]['exposures']

    def test_lifecycle_risk_and_planning(self):
        for v in ('1.0.0', '1.9.0', '2.0.0', '10.0.0'):
            self.release(v)
        self.scan('1.0.0')
        self.advisory()
        e = self.exposures()[0]
        self.assertEqual((e['opened_day'], e['fix_by'], e['overdue']), (0, 30, False))
        self.scan('1.9.0', 4)
        self.assertEqual(self.exposures()[0]['opened_day'], 0)
        self.assertEqual(self.exposures()[0]['version'], '1.9.0')
        self.post('/advisories/A1/exploited', {'day': 30}, expected=200)
        self.assertEqual(self.call('GET', '/summary')[1]['risk'], 2250)
        self.post('/deployments/d1/changes', {'day': 31, 'criticality': 5}, 'ops', expected=200)
        self.assertEqual(self.call('GET', '/summary')[1]['risk'], 18750)
        plan = self.post('/plans', {'day': 31, 'slots': 5}, 'ops')[1]['plan']
        self.assertEqual(plan['upgrades'], [{'deployment_id': 'd1', 'package': 'libz', 'version': '2.0.0'}])
        self.assertEqual(self.exposures()[0]['version'], '1.9.0')
        self.scan('2.0.0', 31)
        self.assertEqual(self.exposures(), [])
        self.scan('1.0.0', 32)
        self.assertEqual((self.exposures()[0]['opened_day'], self.exposures()[0]['fix_by']), (32, 62))
        self.scan(None, 32)
        self.assertEqual(self.exposures(), [])

    def test_validation_and_precedence(self):
        invalid = ('01.0.0', '1.0', '1.0.0-beta', '1000000000.0.0', '1.0.0\n', '١.0.0')
        for v in invalid:
            self.post('/releases', {'package': 'libz', 'version': v, 'day': 0}, expected=422)
        self.post('/releases', {'package': 'libz', 'version': '0.0.0', 'day': True}, expected=422)
        self.assertEqual(self.call('POST', '/deployments/no/scans', role='t1', raw=b'{')[0], 403)
        self.assertEqual(self.call('POST', '/deployments/no/scans', role='scanner', raw=b'{')[0], 404)
        self.assertEqual(self.call('POST', '/releases', role='bad', raw=b'{')[0], 401)
        self.assertEqual(self.call('POST', '/releases', role='feed', raw=b'{')[0], 422)
        self.assertEqual(self.call('POST', '/releases', role='feed', raw=b'{"day":0,"day":1}')[0], 422)
        self.assertEqual(self.call('GET', '/deployments/d2', role='t1')[0], 404)
        self.assertEqual(self.call('GET', '/summary', role='t1')[0], 403)
        before = self.call('GET', '/_test/export')
        broken = copy.deepcopy(RESET)
        broken['deployments'][0]['windows'] = [0, 0]
        self.assertEqual(self.call('POST', '/_test/reset', broken)[0], 422)
        self.assertEqual(before, self.call('GET', '/_test/export'))
        for invalid_reset in (None, [], {}, True, 0, 'bad'):
            self.assertEqual(self.call('POST', '/_test/reset', invalid_reset)[0], 422)
            self.assertEqual(before, self.call('GET', '/_test/export'))
        self.assertEqual(self.call('POST', '/_test/import', {
            'format': 'exposure-stage-1-events-v1', 'events': [{'reset': None}]})[0], 422)
        for body in ({'day': 0}, {'day': 0, 'windows': []}, {'day': 0, 'criticality': False},
                     {'day': 0, 'criticality': 2, 'unknown': 2}):
            self.assertEqual(self.call('POST', '/deployments/d1/changes', body)[0], 422)
        for query in ({'limit': ['0']}, {'limit': ['501']}, {'after': ['d1/A1/x']}, {'after': ['/A1']},
                      {'limit': ['1', '2']}):
            self.assertEqual(self.call('GET', '/exposures', query=query)[0], 422)

    def test_refusal_retry_rotation_and_restart(self):
        body = {'day': 20, 'packages': [{'package': 'libz', 'version': '1.0.0'}]}
        refusal = self.call('POST', '/deployments/d1/scans', body, 'scanner', 'refusal')
        self.assertEqual(refusal[1]['error']['code'], 'unknown_release')
        self.assertEqual(self.call('GET', '/summary')[1]['day'], 0)
        self.release('1.0.0', 25)
        self.post('/tokens', {'role': 'scanner', 'token': 'synthetic-new-scanner', 'day': 25}, 'ops', expected=200)
        self.assertEqual(self.call('POST', '/deployments/d1/scans', body, 'scanner', 'refusal')[0], 401)
        self.store.db.close()
        self.store = Store(self.path)
        self.assertEqual(self.call('POST', '/deployments/d1/scans', body, 'synthetic-new-scanner', 'refusal'), refusal)
        changed = dict(body, day=26)
        self.assertEqual(self.call('POST', '/deployments/d1/scans', changed, 'synthetic-new-scanner', 'refusal')[1]['error']['code'], 'idempotency_key_reuse')
        self.assertEqual(self.call('POST', '/tokens', {'role': 'scanner', 'token': TOKENS['scanner'], 'day': 26})[1]['error']['code'], 'token_taken')
        stale = self.call('POST', '/plans', {'day': 24, 'slots': 0}, key='stale')
        self.assertEqual(stale[1]['error']['code'], 'stale_time')
        self.assertEqual(self.call('GET', '/summary')[1]['day'], 25)
        exported = self.call('GET', '/_test/export')[1]
        self.assertEqual(self.call('POST', '/_test/reset', RESET)[0], 204)
        self.assertEqual(self.call('POST', '/_test/import', exported)[0], 204)
        self.assertEqual(self.call('GET', '/_test/export')[1], exported)
        self.assertEqual(self.call('POST', '/plans', {'day': 24, 'slots': 0}, key='stale'), stale)
        for broken in ({}, dict(exported, extra=True), dict(exported, events=[{'reset': {}}])):
            self.assertEqual(self.call('POST', '/_test/import', broken)[0], 422)
            self.assertEqual(self.call('GET', '/_test/export')[1], exported)
        corrupt = copy.deepcopy(exported)
        corrupt['events'][-1]['response'][0] = 200
        self.assertEqual(self.call('POST', '/_test/import', corrupt)[0], 422)

    def test_concurrent_duplicates_and_canonical_body(self):
        body = {'package': 'libz', 'version': '1.0.0', 'day': 0}
        def send(_):
            return self.store.request('POST', '/releases', {}, 'Bearer ' + TOKENS['feed'], encode(body).encode(), 'same')
        with concurrent.futures.ThreadPoolExecutor(max_workers=50) as pool:
            results = list(pool.map(send, range(50)))
        self.assertTrue(all(r == results[0] for r in results))
        self.assertEqual(results[0][0], 201)
        self.assertEqual(len(self.store.events), 2)
        self.assertEqual(self.call('POST', '/releases', role='feed', raw=b'{ "day": 0, "version": "1.0.0", "package": "libz" }', key='same'), results[0])
        self.assertEqual(self.call('POST', '/releases', dict(body, extra=0), 'feed', 'same')[0], 422)

    def test_plan_cache_overdue_boundaries_and_invalidation(self):
        self.release('1.0.0')
        self.release('2.0.0')
        self.advisory(severity=90)
        self.scan('1.0.0', 0, 'd1')
        self.post('/deployments/d2/changes', {'day': 1, 'windows': list(range(7))}, 'ops', expected=200)
        self.scan('1.0.0', 1, 'd2')
        for day, expected in ((1, 'd2'), (8, 'd1'), (15, 'd2'), (22, 'd2')):
            plan = self.post('/plans', {'day': day, 'slots': 1}, 'ops')[1]['plan']
            self.assertEqual(plan['upgrades'][0]['deployment_id'], expected)
        self.post('/deployments/d1/changes', {'day': 22, 'criticality': 5}, 'ops', expected=200)
        plan = self.post('/plans', {'day': 29, 'slots': 1}, 'ops')[1]['plan']
        self.assertEqual(plan['upgrades'][0]['deployment_id'], 'd1')

    def test_independent_exposure_and_plan_oracle(self):
        import random
        rng = random.Random(1947)
        versions = ['1.%d.0' % i for i in range(8)]
        for value in versions:
            self.release(value)
        for i in range(12):
            lo = rng.randrange(6)
            hi = rng.randrange(lo + 1, 8)
            self.advisory('A%02d' % i, rng.randrange(101), ranges=[
                {'introduced': versions[lo], 'fixed': versions[hi]}])
        previous = {}
        for day in range(25):
            for did in ('d1', 'd2'):
                self.scan(rng.choice(versions + [None]), day, did)
            state = self.store.state
            expected = set()
            for did, deployment in state.deployments.items():
                running = {p['package']: tuple(map(int, p['version'].split('.'))) for p in deployment['packages']}
                for aid, advisory in state.advisories.items():
                    v = running.get(advisory['package'])
                    def cv(value):
                        return tuple(map(int, value.split('.')))
                    matching = v is not None and any((r['introduced'] is None or cv(r['introduced']) <= v)
                        and (r['fixed'] is None or v < cv(r['fixed'])) for r in advisory['ranges'])
                    if matching:
                        expected.add((did, aid))
            self.assertEqual(set(state.exposures), expected)
            for pair in expected & previous.keys():
                self.assertEqual(state.exposures[pair]['fix_by'], previous[pair])
            previous = {pair: e['fix_by'] for pair, e in state.exposures.items()}
            slots = rng.randrange(5)
            plan = self.post('/plans', {'day': day, 'slots': slots}, 'ops')[1]['plan']
            used = set()
            for upgrade in plan['upgrades']:
                did, package, value = (upgrade[k] for k in ('deployment_id', 'package', 'version'))
                self.assertNotIn((did, package), used)
                used.add((did, package))
                deployment = state.deployments[did]
                self.assertIn(day % 7, deployment['windows'])
                current = next(p['version'] for p in deployment['packages'] if p['package'] == package)
                self.assertGreater(cv(value), cv(current))
                self.assertIn(value, state.releases[package])
                self.assertTrue(any(e['deployment_id'] == did and e['package'] == package and
                    not any((r['introduced'] is None or cv(r['introduced']) <= cv(value)) and
                            (r['fixed'] is None or cv(value) < cv(r['fixed']))
                            for r in state.advisories[e['advisory_id']]['ranges'])
                    for e in state.exposures.values()))
            self.assertLessEqual(len(used), slots)
            if len(used) < slots:
                for pair, exposure in state.exposures.items():
                    did, package = exposure['deployment_id'], exposure['package']
                    if (did, package) in used or day % 7 not in state.deployments[did]['windows']:
                        continue
                    advisory = state.advisories[exposure['advisory_id']]
                    for value in versions:
                        if cv(value) <= cv(exposure['version']):
                            continue
                        self.assertTrue(any((r['introduced'] is None or cv(r['introduced']) <= cv(value)) and
                            (r['fixed'] is None or cv(value) < cv(r['fixed'])) for r in advisory['ranges']))

    def test_pagination_bands_and_maximal_plan(self):
        self.release('1.0.0')
        self.release('2.0.0')
        for index, severity in enumerate((0, 40, 70, 90)):
            self.advisory('A' + str(index), severity)
        self.scan('1.0.0')
        self.scan('1.0.0', did='d2')
        self.assertEqual([e['fix_by'] for e in self.exposures()[:4]], [180, 90, 30, 7])
        page = self.call('GET', '/exposures', query={'limit': ['3']})[1]
        self.assertTrue(page['has_more'])
        more = self.call('GET', '/exposures', query={'after': ['d1/A2'], 'limit': ['500']})[1]
        self.assertEqual(len(more['exposures']), 5)
        self.assertFalse(more['has_more'])
        self.assertEqual(len(self.call('GET', '/exposures', role='t1')[1]['exposures']), 4)
        self.assertEqual(self.call('GET', '/exposures', role='t1', query={'deployment_id': ['d2']})[0], 404)
        plan = self.post('/plans', {'day': 1, 'slots': 1000}, 'ops')[1]['plan']
        self.assertEqual(len(plan['upgrades']), 1)
        self.assertEqual(plan['upgrades'][0]['deployment_id'], 'd1')
        self.assertEqual(self.call('POST', '/plans', {'day': 1, 'slots': 1})[1]['error']['code'], 'already_planned')
        self.assertEqual(self.call('GET', '/summary')[1]['open_exposures'], 8)


if __name__ == '__main__':
    unittest.main()
