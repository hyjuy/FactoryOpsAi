import unittest

import numpy as np

from experiments.b02_oes_alignment import run_gate

GAS = np.arange(32) * 10.0 + 20.0  # 32 SF6 starts, 10 s apart
ANCHORS = np.array([3.0, 3.0])     # RF start/end agree: OES clock 3 s behind


class GateTest(unittest.TestCase):
    def test_clean_shift_passes(self):
        record, shift = run_gate(GAS, GAS - 3.0, ANCHORS)
        self.assertEqual(record['status'], 'pass')
        self.assertAlmostEqual(shift, 3.0, places=2)
        self.assertEqual(record['test_missed'], 0)
        self.assertEqual(record['test_extra'], 0)

    def test_missing_boundaries_hold(self):
        record, shift = run_gate(GAS[:10], GAS[:10] - 3.0, ANCHORS)
        self.assertEqual(record['status'], 'hold_few_events')
        self.assertIsNone(shift)

    def test_start_end_anchors_disagree_hold(self):
        record, shift = run_gate(GAS, GAS - 3.0, np.array([0.0, 10.0]))
        self.assertEqual(record['status'], 'hold_anchor_disagreement')
        self.assertIsNone(shift)

    def test_scrambled_time_axis_hold(self):
        noise = np.sort(np.random.default_rng(0).uniform(0, 340, 32))
        record, shift = run_gate(GAS, noise, ANCHORS)
        self.assertEqual(record['status'], 'hold_no_supported_shift')
        self.assertIsNone(shift)

    def test_late_clock_slip_hold(self):
        optical = GAS - 3.0
        optical[22:] += 2.0  # OES clock slips in the held-out last third
        record, _ = run_gate(GAS, optical, ANCHORS)
        self.assertEqual(record['status'], 'hold_late_mismatch')


if __name__ == '__main__':
    unittest.main()
