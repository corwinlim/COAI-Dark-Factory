"""Post-hackathon regression tests: no-op scans, cache coherence and durability."""
import test_service
from service import Store
import copy
from unittest.mock import patch
import unittest


class ScanOptimization(unittest.TestCase):
    # Reuse test fixtures/helpers without inheriting unrelated test cases.
    setUp = test_service.Contract.setUp
    tearDown = test_service.Contract.tearDown
    call = test_service.Contract.call
    post = test_service.Contract.post
    release = test_service.Contract.release
    advisory = test_service.Contract.advisory
    scan = test_service.Contract.scan
    exposures = test_service.Contract.exposures

    def test_reordered_unchanged_scan_keeps_cache_but_persists_event(self):
        self.release('1.0.0')
        self.release('2.0.0')
        self.release('1.0.0', package='liba')
        self.advisory()
        packages = [{'package': 'libz', 'version': '1.0.0'},
                    {'package': 'liba', 'version': '1.0.0'}]
        self.post('/deployments/d1/scans', {'day': 1, 'packages': packages}, 'scanner', expected=200)
        self.post('/plans', {'day': 1, 'slots': 1}, 'ops')
        summary = self.call('GET', '/summary')
        self.exposures()
        state = self.store.state
        summary_cache = state.summary_cache
        keys = state.exposure_keys
        cached_plans = copy.deepcopy(state.plan_cache)
        before_events = len(self.store.events)
        body = {'day': 1, 'packages': packages[::-1]}
        with patch.object(state, 'refresh', wraps=state.refresh) as refresh:
            result = self.post('/deployments/d1/scans', body, 'scanner', 'repeat-scan', 200)
            refresh.assert_not_called()
        self.assertIs(state.summary_cache, summary_cache)
        self.assertIs(state.exposure_keys, keys)
        self.assertEqual(state.plan_cache, cached_plans)
        self.assertEqual(self.call('GET', '/summary'), summary)
        self.assertEqual(len(self.store.events), before_events + 1)
        self.assertEqual(self.post('/deployments/d1/scans', body, 'scanner', 'repeat-scan', 200), result)
        self.assertEqual(len(self.store.events), before_events + 1)
        self.store.db.close()
        self.store = Store(self.path)
        self.assertEqual(self.call('GET', '/summary'), summary)
        self.assertEqual(self.post('/deployments/d1/scans', body, 'scanner', 'repeat-scan', 200), result)

    def test_unchanged_scan_advances_day_and_overdue(self):
        self.release('1.0.0')
        self.advisory(severity=90)
        self.scan('1.0.0')
        self.assertEqual(self.call('GET', '/summary')[1]['overdue'], 0)
        self.scan('1.0.0', day=8)
        self.assertEqual(self.call('GET', '/summary')[1],
                         {'day': 8, 'open_exposures': 1, 'overdue': 1,
                          'exploited_open': 0, 'risk': 1350})
        self.assertEqual(self.call('GET', '/deployments/d1')[1]['deployment']['last_scan_day'], 8)
        self.assertEqual(self.exposures()[0]['opened_day'], 0)

    def test_partial_change_refreshes_only_changed_packages(self):
        for package in ('libz', 'liba'):
            self.release('1.0.0', package=package)
            self.release('2.0.0', package=package)
            self.post('/advisories', {'advisory_id': package, 'package': package,
                'ranges': [{'introduced': None, 'fixed': '2.0.0'}],
                'severity': 80, 'likelihood': 0, 'day': 0})
        packages = [{'package': 'libz', 'version': '1.0.0'},
                    {'package': 'liba', 'version': '1.0.0'}]
        self.post('/deployments/d1/scans', {'day': 0, 'packages': packages}, 'scanner', expected=200)
        self.assertEqual(self.call('GET', '/summary')[1]['open_exposures'], 2)
        self.exposures()
        state = self.store.state
        packages[0]['version'] = '2.0.0'
        with patch.object(state, 'refresh', wraps=state.refresh) as refresh:
            self.post('/deployments/d1/scans', {'day': 1, 'packages': packages}, 'scanner', expected=200)
            self.assertEqual(set(refresh.call_args.args[1]), {'libz'})
        self.assertEqual(self.call('GET', '/summary')[1]['open_exposures'], 1)
        self.assertEqual([e['advisory_id'] for e in self.exposures()], ['liba'])
        self.post('/deployments/d1/scans', {'day': 1, 'packages': []}, 'scanner', expected=200)
        self.assertEqual(self.exposures(), [])
        self.assertEqual(self.call('GET', '/summary')[1]['risk'], 0)


if __name__ == '__main__':
    unittest.main()
