"""Guard lot splits and apply timestamp perturbations to B02 training traces."""
from dataclasses import dataclass
from datetime import date
from typing import Callable

import numpy as np


@dataclass(frozen=True, order=True)
class WaferKey:
    day: date        # The published BOSCH dataset has one lot per date.
    wafer: int


@dataclass(frozen=True)
class LotSplit:
    train: frozenset[WaferKey]
    validation: frozenset[WaferKey]
    test: frozenset[WaferKey]

    def __post_init__(self):
        if not all(isinstance(keys, frozenset) and keys for keys in (self.train, self.validation, self.test)):
            raise ValueError("Train, validation and test must be nonempty immutable sets")
        train, validation, test = ({key.day for key in keys} for keys in (self.train, self.validation, self.test))
        if train & validation or train & test or validation & test:
            raise ValueError("A lot date cannot appear in more than one split")

    def require_training(self, sources):
        """Call before loading augmentation inputs or fitting any parameters."""
        for source in sources:
            if source not in self.train:
                raise ValueError(f"Training operation rejected non-training source: {source}")


@dataclass(frozen=True)
class AugmentedTrace:
    parent: WaferKey
    time_shift_s: float
    dropped_window_s: tuple[float, float] | None
    timestamps: np.ndarray
    values: np.ndarray


def augment_training_trace(
    split: LotSplit,
    source: WaferKey,
    load_trace: Callable[[WaferKey], tuple[np.ndarray, np.ndarray]],
    *,
    time_shift_s: float = 0.0,
    dropped_window_s: tuple[float, float] | None = None,
) -> AugmentedTrace:
    """Apply one fixed shift and optional contiguous dropout to a derived OES trace.

    The dropout window uses the original time coordinate (seconds). The shift
    is added afterwards. The loader receives only verified training keys.
    """
    split.require_training((source,))
    if not np.isfinite(time_shift_s):
        raise ValueError("Time shift must be finite")
    timestamps, values = map(np.asarray, load_trace(source))
    if (
        timestamps.ndim != 1
        or values.ndim == 0
        or len(timestamps) != len(values)
        or len(timestamps) < 2
        or not np.isfinite(timestamps).all()
        or not (np.diff(timestamps) > 0).all()
    ):
        raise ValueError("Expected increasing timestamps and one value row per timestamp")
    keep = np.ones(len(timestamps), dtype=bool)
    if dropped_window_s is not None:
        start, end = dropped_window_s
        if not np.isfinite([start, end]).all() or not timestamps[0] < start < end < timestamps[-1]:
            raise ValueError("Dropout must be a finite interval inside the recorded trace")
        keep = (timestamps < start) | (timestamps >= end)
        if keep.all():
            raise ValueError("Dropout interval contains no samples")
    transformed_times = timestamps[keep].astype(np.float64, copy=False) + time_shift_s
    if not np.isfinite(transformed_times).all() or not (np.diff(transformed_times) > 0).all():
        raise ValueError("Time shift lost timestamp precision")
    return AugmentedTrace(
        source, time_shift_s, dropped_window_s, transformed_times, values[keep]
    )
