"""Negative tests for the post-submission technical gate, no Docker required."""
import copy
import unittest
from build16_gate import Gate, strict_report, validate_phase, validate_trials

REV = 'a' * 40


def report():
    return {'revision': REV, 'track': 'exposure', 'mode': 'isolated',
            'schema_version': 2, 'state': 'completed', 'provenance': 'working-tree',
            'stages': {'1': 'pass'}, 'highest_contiguous': 1, 'pytest_args': [],
            'implementation_stage': '1', 'overshoot': None, 'claimed_stage': '1',
            'share': 1.0, 'suite_digest': 'b' * 64,
            'checks': {'1': dict(collected=4, passed=4, failed=0, errors=0, skipped=0,
                                 deselected=0, xfailed=0, leaks=0, fabrications=0)}}


def trial_receipts():
    return [{'trial': i, 'requests': 50, 'correct': 50, 'over_1s': 0, 'max_s': .1,
             'measurements': [{'index': n, 'kind': 'scan' if n < 25 else 'summary',
                               'seconds': .1, 'correct': True, 'error': None}
                              for n in range(50)]}
            for i in range(1, 4)]


class GateTests(unittest.TestCase):
    def test_green_shipped_report(self):
        self.assertEqual(strict_report(report(), REV)['passed'], 4)

    def test_wrong_revision(self):
        with self.assertRaises(ValueError):
            strict_report(report(), 'c' * 40)

    def test_incomplete_filtered_or_host_report(self):
        for patch in ({'state': 'running'}, {'mode': 'host'}, {'pytest_args': ['-k', 'smoke']},
                      {'highest_contiguous': 0}, {'stages': {'1': 'error'}}, {'overshoot': '2'},
                      {'provenance': 'external-url'}, {'share': .5}, {'share': True}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                strict_report(dict(report(), **patch), REV)

    def test_missing_and_malformed_counts(self):
        baseline = report()['checks']['1']
        for patch in ({'collected': 0, 'passed': 0}, {'passed': 3},
                      {'collected': True, 'passed': True}, {'skipped': 1},
                      {'errors': 1}, {'xpassed': 1}, {'leaks': 1}, {'fabrications': 1}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                strict_report(dict(report(), checks={'1': dict(baseline, **patch)}), REV)
        for key in ('failed', 'errors', 'skipped', 'deselected', 'xfailed', 'leaks', 'fabrications'):
            partial = dict(baseline)
            del partial[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                strict_report(dict(report(), checks={'1': partial}), REV)

    def test_security_config_rejects_relaxations(self):
        good = {'HostConfig': {'Privileged': False, 'ReadonlyRootfs': True,
                               'CapDrop': ['ALL'], 'CapAdd': None,
                               'SecurityOpt': ['no-new-privileges'], 'PidsLimit': 128, 'PidMode': ''},
                'Config': {'User': '10001:10001', 'Env': ['EXPOSURE_MODE=service']}}
        self.assertTrue(Gate.security_config(good, 'service')['read_only_root'])
        for patch in ({'Privileged': True}, {'ReadonlyRootfs': False}, {'CapDrop': []},
                      {'CapAdd': ['NET_ADMIN']}, {'SecurityOpt': []}, {'PidsLimit': -1},
                      {'PidMode': 'host'}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                Gate.security_config(dict(good, HostConfig=dict(good['HostConfig'], **patch)), 'service')
        for patch in ({'User': '0:0'}, {'Env': ['EXPOSURE_MODE=harness']},
                      {'Env': ['EXPOSURE_MODE=service', 'EXPOSURE_MODE=harness']}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                Gate.security_config(dict(good, Config=dict(good['Config'], **patch)), 'service')

    def test_missing_suite_digest(self):
        r = report()
        del r['suite_digest']
        with self.assertRaises(ValueError):
            strict_report(r, REV)

    def test_phase_thresholds(self):
        valid = {'phase': 'load', 'requests': 10, 'ordinary_max_s': 1,
                 'transfer_max_s': 10, 'over_1s': 0, 'over_10s_transfer': 0}
        validate_phase(valid, 'load')
        for patch in ({'ordinary_max_s': 1.001}, {'transfer_max_s': 10.001},
                      {'requests': 0}, {'over_1s': 1}, {'ordinary_max_s': float('nan')},
                      {'phase': 'mixed'}, {'over_1s': False}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_phase(dict(valid, **patch), 'load')

    def test_mixed_green_and_missing_trials(self):
        validate_trials(trial_receipts())
        with self.assertRaises(ValueError):
            validate_trials(trial_receipts()[:2])

    def test_mixed_counter_cannot_hide_slow_response(self):
        for patch in ({'seconds': 1.2}, {'correct': False}, {'index': 1},
                      {'error': 'timeout'}, {'seconds': float('inf')}):
            trials = trial_receipts()
            trials[0]['measurements'][0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_trials(trials)

    def test_false_aggregate_maximum(self):
        trials = trial_receipts()
        trials[2]['max_s'] = .01
        with self.assertRaises(ValueError):
            validate_trials(trials)


if __name__ == '__main__':
    unittest.main()
