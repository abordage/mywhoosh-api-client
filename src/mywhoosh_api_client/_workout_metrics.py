"""Duration, intensity factor and TSS computed from workout steps."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from mywhoosh_api_client._models import WorkoutStep, WorkoutStepType

if TYPE_CHECKING:
    from collections.abc import Sequence


def workout_metrics(steps: Sequence[WorkoutStep]) -> tuple[int, float, int]:
    """Return duration in seconds, intensity factor and TSS for ``steps``."""
    total = 0
    fourth_sum = 0.0
    powered = False
    try:
        for step in steps:
            seconds = int(step.duration.total_seconds())
            total += seconds
            fourth_sum += _step_fourth_sum(step, seconds)
            if step.step_type is not WorkoutStepType.FREE_RIDE:
                powered = True
    except OverflowError:
        raise ValueError("steps power is too large") from None
    if total <= 0 or not powered:
        return total, 0.0, 0
    mean_fourth = fourth_sum / total
    intensity = mean_fourth**0.25
    stress = total * intensity * intensity / 36
    if not math.isfinite(intensity) or not math.isfinite(stress):
        raise ValueError("steps intensity_factor or tss is not a finite number")
    return total, intensity, math.ceil(stress)


def _step_fourth_sum(step: WorkoutStep, seconds: int) -> float:
    if step.step_type is WorkoutStepType.FREE_RIDE:
        return 0.0
    if step.step_type is WorkoutStepType.STEADY:
        return float(step.power_start or 0) ** 4 * seconds
    start = float(step.power_start or 0)
    end = float(step.power_end or 0)
    if start == end:
        return start**4 * seconds
    if seconds == 1:
        return start**4
    total = 0.0
    for index in range(seconds):
        power = start + (end - start) * index / (seconds - 1)
        total += power**4
    return total
