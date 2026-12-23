from datetime import timedelta

import pytest

from mywhoosh_api_client import WorkoutMessage, WorkoutStep, WorkoutStepType

DURATION = timedelta(seconds=120)
MESSAGE = WorkoutMessage(text="Hold", offset=timedelta(seconds=10))


def test_warm_up_sets_type_and_powers() -> None:
    step = WorkoutStep.warm_up(DURATION, power_start=0.5, power_end=0.7, cadence_rpm=80)
    assert step.step_type is WorkoutStepType.WARM_UP
    assert step.duration == DURATION
    assert step.power_start == 0.5
    assert step.power_end == 0.7
    assert step.cadence_rpm == 80
    assert step.messages == ()


def test_steady_copies_one_power_to_both_ends() -> None:
    step = WorkoutStep.steady(
        DURATION,
        power=0.8,
        cadence_rpm=90,
        messages=[MESSAGE],
    )
    assert step.step_type is WorkoutStepType.STEADY
    assert step.power_start == 0.8
    assert step.power_end == 0.8
    assert step.cadence_rpm == 90
    assert step.messages == (MESSAGE,)


def test_cool_down_sets_type_and_powers() -> None:
    step = WorkoutStep.cool_down(DURATION, power_start=0.6, power_end=0.4)
    assert step.step_type is WorkoutStepType.COOL_DOWN
    assert step.power_start == 0.6
    assert step.power_end == 0.4
    assert step.messages == ()


def test_free_ride_leaves_powers_empty() -> None:
    step = WorkoutStep.free_ride(DURATION, cadence_rpm=70, messages=(MESSAGE,))
    assert step.step_type is WorkoutStepType.FREE_RIDE
    assert step.power_start is None
    assert step.power_end is None
    assert step.cadence_rpm == 70
    assert step.messages == (MESSAGE,)


@pytest.mark.parametrize(
    "messages",
    ["Hold", b"Hold", [object()], {"text": "Hold"}],
)
def test_constructors_reject_invalid_messages(messages: object) -> None:
    with pytest.raises(ValueError, match="messages must be a sequence of workout messages"):
        WorkoutStep.steady(DURATION, power=0.8, messages=messages)  # type: ignore[arg-type]
