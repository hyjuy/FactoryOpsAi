import unittest
from datetime import date

import numpy as np

from experiments.b02_augmentation import LotSplit, WaferKey, augment_training_trace


class AugmentationSplitTests(unittest.TestCase):
    def setUp(self):
        self.train = WaferKey(date(2024, 7, 9), 6)
        self.validation = WaferKey(date(2024, 7, 19), 1)
        self.test = WaferKey(date(2024, 8, 5), 1)
        self.split = LotSplit(frozenset({self.train}), frozenset({self.validation}), frozenset({self.test}))

    def test_rejects_lot_overlap_even_for_different_wafers(self):
        second_wafer = WaferKey(self.train.day, 9)
        with self.assertRaisesRegex(ValueError, "lot date"):
            LotSplit(self.split.train, frozenset({second_wafer}), self.split.test)

    def test_held_out_and_unknown_sources_rejected_before_loading(self):
        def forbidden_loader(_):
            self.fail("Held-out data reached augmentation loader")

        for source in (self.validation, self.test, WaferKey(date(2024, 8, 6), 1)):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "non-training"):
                augment_training_trace(self.split, source, forbidden_loader)

    def test_preprocessing_fit_guard_rejects_mixed_sources(self):
        with self.assertRaisesRegex(ValueError, "non-training"):
            self.split.require_training((self.train, self.test))

    def test_training_copy_retains_parent_and_preserves_input(self):
        time = np.array([0.0, 0.04, 0.08, 0.12, 0.16, 0.20])
        signal = np.arange(12).reshape(-1, 2)
        result = augment_training_trace(
            self.split, self.train, lambda _: (time, signal),
            time_shift_s=2.0, dropped_window_s=(0.07, 0.14),
        )
        self.assertEqual(result.parent, self.train)
        self.assertEqual(result.dropped_window_s, (0.07, 0.14))
        np.testing.assert_allclose(result.timestamps, [2.0, 2.04, 2.16, 2.20])
        np.testing.assert_array_equal(result.values, signal[[0, 1, 4, 5]])
        self.assertFalse(np.shares_memory(result.timestamps, time))
        self.assertFalse(np.shares_memory(result.values, signal))

    def test_rejects_outside_or_empty_dropout(self):
        loader = lambda _: (np.array([0., 0.04, 0.08]), np.array([0, 1, 2]))
        for window in ((-1., 0.06), (0.01, 0.02)):
            with self.subTest(window=window), self.assertRaises(ValueError):
                augment_training_trace(self.split, self.train, loader, dropped_window_s=window)
