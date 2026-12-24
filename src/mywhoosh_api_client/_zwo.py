"""Read and write ZWO workout files."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import TYPE_CHECKING
from xml.etree.ElementTree import (
    Element,
    ParseError,
    TreeBuilder,
    XMLParser,
    fromstring,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

from mywhoosh_api_client._custom_write import (
    require_custom_description,
    require_custom_steps,
    require_custom_title,
)
from mywhoosh_api_client._models import (
    CustomWorkout,
    Workout,
    WorkoutMessage,
    WorkoutStep,
    WorkoutStepType,
    ZwoWorkout,
)

MAX_ZWO_STEPS = 1000
_POWER_DIGITS = 4
_ROOT = "workout_file"
_WORKOUT = "workout"
_NAME = "name"
_DESCRIPTION = "description"
_SPORT = "sporttype"
_DURATION_TYPE = "durationtype"
_SKIP_STEP_CHILDREN = frozenset({"textnotification", "gameplayevent"})
_RAMP_TAGS = frozenset({"warmup", "ramp", "cooldown"})
_REJECTED_TAGS = frozenset({"maxeffort", "restday", "solidstate"})
_INTERVAL_POWER_RANGE = frozenset({"poweronlow", "poweronhigh", "powerofflow", "poweroffhigh"})


class _DoctypeRejectedError(Exception):
    """Raised when the XML parser sees a document type declaration."""


class _RejectingTreeBuilder(TreeBuilder):
    """Tree builder that refuses a document type declaration."""

    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        """Reject a document type declaration before entities expand."""
        del name, pubid, system
        raise _DoctypeRejectedError


def parse_zwo(data: bytes | str) -> ZwoWorkout:
    """Return the workout stored in a ZWO file.

    The caller reads the file. Element and attribute names ignore case.
    A document type declaration, a namespace and broken XML raise
    ``ValueError``. The result passes the same checks as
    ``create_custom_workout``.

    Args:
        data: File contents as bytes or text.

    Returns:
        The parsed workout.

    Raises:
        ValueError: The file cannot be converted without guessing.
    """
    root = _parse_root(data)
    title, description, workout = _read_header(root)
    drafts = _read_workout(workout)
    steps = _expand_steps(drafts)
    try:
        checked = require_custom_steps(steps)
    except ValueError as exc:
        if str(exc) == "steps power is too large":
            raise
        raise ValueError("ZWO steps are not accepted") from None
    return ZwoWorkout(title=title, description=description, steps=checked)


def format_zwo(workout: Workout | CustomWorkout | ZwoWorkout) -> bytes:
    """Return UTF-8 ZWO bytes for one workout.

    Repeats are written as separate steps. A ramp is named from the power
    direction: the first rising step is ``Warmup``, the last falling step is
    ``Cooldown``, and any other ramp is ``Ramp``.

    Args:
        workout: Catalog, custom or parsed ZWO workout.

    Returns:
        File contents with an XML declaration.

    Raises:
        ValueError: The workout cannot be written as ZWO.
    """
    title, description, steps = _workout_fields(workout)
    try:
        checked_title = require_custom_title(title)
        checked_description = require_custom_description(description)
        checked_steps = require_custom_steps(steps)
    except ValueError:
        raise ValueError("workout cannot be written as ZWO") from None
    if len(checked_steps) > MAX_ZWO_STEPS:
        raise ValueError("workout has more than 1000 steps")
    _require_xml_text(checked_title)
    if checked_description:
        _require_xml_text(checked_description)
    for step in checked_steps:
        for message in step.messages:
            _require_xml_text(message.text)
    return _write_xml(checked_title, checked_description, checked_steps)


def _parse_root(data: bytes | str) -> Element:
    if not isinstance(data, bytes | str):
        raise ValueError("ZWO data must be bytes or str")
    # The standard parser is required. A document type declaration is rejected first.
    parser = XMLParser(target=_RejectingTreeBuilder())  # noqa: S314
    try:
        root = fromstring(data, parser=parser)  # noqa: S314
    except _DoctypeRejectedError:
        raise ValueError("ZWO XML must not contain a document type declaration") from None
    except ParseError as exc:
        line = exc.lineno if exc.lineno is not None else 1
        raise ValueError(f"ZWO XML is invalid at line {line}") from None
    except LookupError:
        raise ValueError("ZWO XML encoding is not supported") from None
    except UnicodeEncodeError:
        raise ValueError("ZWO XML could not be parsed") from None
    except ValueError:
        raise ValueError("ZWO XML could not be parsed") from None
    if not isinstance(root, Element):
        raise ValueError("ZWO XML could not be parsed")
    _reject_namespace(root)
    if _tag(root) != _ROOT:
        raise ValueError("ZWO root must be workout_file")
    return root


def _read_header(root: Element) -> tuple[str, str | None, Element]:
    names: list[str] = []
    descriptions: list[str] = []
    sports: list[str] = []
    duration_types: list[str] = []
    workouts: list[Element] = []
    for child in root:
        _reject_namespace(child)
        tag = _tag(child)
        if tag == _NAME:
            names.append(_text(child))
        elif tag == _DESCRIPTION:
            descriptions.append(_text(child))
        elif tag == _SPORT:
            sports.append(_text(child))
        elif tag == _DURATION_TYPE:
            duration_types.append(_text(child))
        elif tag == _WORKOUT:
            workouts.append(child)
    if len(names) != 1:
        raise ValueError("ZWO file must contain one name")
    if len(workouts) != 1:
        raise ValueError("ZWO file must contain one workout")
    if len(descriptions) > 1 or len(sports) > 1 or len(duration_types) > 1:
        raise ValueError("ZWO file has a repeated header field")
    try:
        title = require_custom_title(names[0])
    except ValueError:
        raise ValueError("ZWO name is missing or empty") from None
    description = descriptions[0] if descriptions else None
    if description == "":
        description = None
    if description is not None:
        try:
            require_custom_description(description)
        except ValueError:
            raise ValueError("ZWO description is not accepted") from None
    sport = sports[0].strip() if sports else ""
    if sport and sport.casefold() not in {"bike", "ride"}:
        raise ValueError("ZWO sportType is not accepted")
    duration_type = duration_types[0].strip() if duration_types else ""
    if duration_type and duration_type.casefold() != "time":
        raise ValueError("ZWO durationType is not accepted")
    return title, description, workouts[0]


def _read_workout(workout: Element) -> list[_Draft]:
    drafts: list[_Draft] = []
    total = 0
    for index, child in enumerate(workout, start=1):
        _reject_namespace(child)
        draft = _read_element(child, index)
        total += draft.step_count
        if total > MAX_ZWO_STEPS:
            raise ValueError("ZWO workout has more than 1000 steps")
        drafts.append(draft)
    if not drafts:
        raise ValueError("ZWO workout must contain at least one element")
    return drafts


def _read_element(element: Element, index: int) -> _Draft:
    tag = _tag(element)
    if tag in _REJECTED_TAGS or tag not in {
        "steadystate",
        "warmup",
        "ramp",
        "cooldown",
        "intervalst",
        "freeride",
    }:
        raise ValueError(f"ZWO element {index} is not supported")
    attrs = _attrs(element, index)
    if tag == "steadystate":
        return _read_steady(element, attrs, index)
    if tag in _RAMP_TAGS:
        return _read_ramp(element, attrs, index)
    if tag == "intervalst":
        return _read_intervals(element, attrs, index)
    return _read_free_ride(element, attrs, index)


def _read_steady(element: Element, attrs: dict[str, str], index: int) -> _Draft:
    duration = _duration(attrs, index)
    if "power" in attrs:
        power = _power(attrs["power"], index)
    else:
        low = _power_attr(attrs, "powerlow", index)
        high = _power_attr(attrs, "powerhigh", index)
        if low != high:
            raise ValueError(f"ZWO element {index} SteadyState power is not constant")
        power = low
    cadence = _cadence(attrs, "cadence", index)
    messages = _step_messages(element, duration, index)
    return _Draft(
        steps=(
            _StepDraft(
                step_type=WorkoutStepType.STEADY,
                duration=duration,
                power_start=power,
                power_end=power,
                cadence_rpm=cadence,
                messages=messages,
            ),
        )
    )


def _read_ramp(element: Element, attrs: dict[str, str], index: int) -> _Draft:
    duration = _duration(attrs, index)
    start = _power_attr(attrs, "powerlow", index)
    end = _power_attr(attrs, "powerhigh", index)
    if start < end:
        step_type = WorkoutStepType.WARM_UP
    elif start > end:
        step_type = WorkoutStepType.COOL_DOWN
    else:
        step_type = WorkoutStepType.STEADY
    cadence = _cadence(attrs, "cadence", index)
    messages = _step_messages(element, duration, index)
    return _Draft(
        steps=(
            _StepDraft(
                step_type=step_type,
                duration=duration,
                power_start=start,
                power_end=end,
                cadence_rpm=cadence,
                messages=messages,
            ),
        )
    )


def _read_free_ride(element: Element, attrs: dict[str, str], index: int) -> _Draft:
    duration = _duration(attrs, index)
    cadence = _cadence(attrs, "cadence", index)
    messages = _step_messages(element, duration, index)
    return _Draft(
        steps=(
            _StepDraft(
                step_type=WorkoutStepType.FREE_RIDE,
                duration=duration,
                power_start=None,
                power_end=None,
                cadence_rpm=cadence,
                messages=messages,
            ),
        )
    )


def _read_intervals(element: Element, attrs: dict[str, str], index: int) -> _Draft:
    if _INTERVAL_POWER_RANGE & attrs.keys():
        raise ValueError(f"ZWO element {index} IntervalsT power range is not supported")
    if "onpower" not in attrs or "offpower" not in attrs:
        raise ValueError(f"ZWO element {index} IntervalsT power is missing")
    repeat = _repeat(attrs, index)
    on_duration = _named_duration(attrs, "onduration", index)
    off_duration = _named_duration(attrs, "offduration", index)
    on_power = _power(attrs["onpower"], index)
    off_power = _power(attrs["offpower"], index)
    cadence = _cadence(attrs, "cadence", index)
    cadence_rest = _cadence(attrs, "cadenceresting", index)
    if repeat * 2 > MAX_ZWO_STEPS:
        raise ValueError("ZWO workout has more than 1000 steps")
    block = repeat * (on_duration + off_duration)
    raw_messages = _interval_messages(element, block, index)
    return _Draft(
        steps=(),
        step_count=repeat * 2,
        interval=_IntervalDraft(
            repeat=repeat,
            on_duration=on_duration,
            off_duration=off_duration,
            on_power=on_power,
            off_power=off_power,
            cadence=cadence,
            cadence_rest=cadence_rest,
            messages=raw_messages,
        ),
    )


def _expand_steps(drafts: Sequence[_Draft]) -> tuple[WorkoutStep, ...]:
    steps: list[WorkoutStep] = []
    for draft in drafts:
        items = draft.steps if draft.interval is None else _expand_interval(draft.interval)
        for item in items:
            steps.append(
                WorkoutStep(
                    step_type=item.step_type,
                    duration=timedelta(seconds=item.duration),
                    power_start=item.power_start,
                    power_end=item.power_end,
                    cadence_rpm=item.cadence_rpm,
                    messages=item.messages,
                )
            )
    return tuple(steps)


def _expand_interval(interval: _IntervalDraft) -> tuple[_StepDraft, ...]:
    steps: list[_StepDraft] = []
    for _ in range(interval.repeat):
        steps.append(
            _StepDraft(
                step_type=WorkoutStepType.STEADY,
                duration=interval.on_duration,
                power_start=interval.on_power,
                power_end=interval.on_power,
                cadence_rpm=interval.cadence,
                messages=(),
            )
        )
        steps.append(
            _StepDraft(
                step_type=WorkoutStepType.STEADY,
                duration=interval.off_duration,
                power_start=interval.off_power,
                power_end=interval.off_power,
                cadence_rpm=interval.cadence_rest,
                messages=(),
            )
        )
    return _place_interval_messages(tuple(steps), interval.messages)


def _step_messages(
    element: Element,
    duration: int,
    index: int,
) -> tuple[WorkoutMessage, ...]:
    messages: list[WorkoutMessage] = []
    for child in element:
        _reject_namespace(child)
        tag = _tag(child)
        if tag in _SKIP_STEP_CHILDREN:
            continue
        if tag != "textevent":
            raise ValueError(f"ZWO element {index} is not supported")
        parsed = _text_event(child, index)
        if parsed is None:
            continue
        text, offset = parsed
        if offset < 0 or offset > duration:
            raise ValueError(f"ZWO element {index} message offset is outside the step")
        messages.append(WorkoutMessage(text=text, offset=timedelta(seconds=offset)))
    return tuple(messages)


def _interval_messages(
    element: Element,
    duration: int,
    index: int,
) -> tuple[tuple[str, int], ...]:
    messages: list[tuple[str, int]] = []
    for child in element:
        _reject_namespace(child)
        tag = _tag(child)
        if tag in _SKIP_STEP_CHILDREN:
            continue
        if tag != "textevent":
            raise ValueError(f"ZWO element {index} is not supported")
        parsed = _text_event(child, index)
        if parsed is None:
            continue
        text, offset = parsed
        if offset < 0 or offset > duration:
            raise ValueError(f"ZWO element {index} message offset is outside the step")
        messages.append((text, offset))
    return tuple(messages)


def _place_interval_messages(
    steps: tuple[_StepDraft, ...],
    messages: Sequence[tuple[str, int]],
) -> tuple[_StepDraft, ...]:
    buckets: list[list[WorkoutMessage]] = [[] for _ in steps]
    total = sum(step.duration for step in steps)
    for text, offset in messages:
        step_index, local = _interval_slot(steps, offset, total)
        buckets[step_index].append(WorkoutMessage(text=text, offset=timedelta(seconds=local)))
    placed: list[_StepDraft] = []
    for step, bucket in zip(steps, buckets, strict=True):
        placed.append(
            _StepDraft(
                step_type=step.step_type,
                duration=step.duration,
                power_start=step.power_start,
                power_end=step.power_end,
                cadence_rpm=step.cadence_rpm,
                messages=tuple(bucket),
            )
        )
    return tuple(placed)


def _interval_slot(
    steps: Sequence[_StepDraft],
    offset: int,
    total: int,
) -> tuple[int, int]:
    if offset == total:
        last = steps[-1]
        return len(steps) - 1, last.duration
    elapsed = 0
    for index, step in enumerate(steps):
        end = elapsed + step.duration
        if offset < end:
            return index, offset - elapsed
        elapsed = end
    last = steps[-1]
    return len(steps) - 1, last.duration


def _text_event(element: Element, index: int) -> tuple[str, int] | None:
    attrs = _attrs(element, index)
    text = attrs.get("message", "")
    if text == "":
        return None
    try:
        require_custom_description(text)
    except ValueError:
        raise ValueError(f"ZWO element {index} message is not accepted") from None
    if "timeoffset" not in attrs:
        raise ValueError(f"ZWO element {index} message timeoffset is missing")
    offset = _rounded_number(attrs["timeoffset"], index, "timeoffset")
    return text, offset


def _duration(attrs: dict[str, str], index: int) -> int:
    return _named_duration(attrs, "duration", index)


def _named_duration(attrs: dict[str, str], name: str, index: int) -> int:
    if name not in attrs:
        raise ValueError(f"ZWO element {index} {name} is missing")
    seconds = _rounded_number(attrs[name], index, name)
    if seconds <= 0:
        raise ValueError(f"ZWO element {index} duration must be greater than zero")
    return seconds


def _repeat(attrs: dict[str, str], index: int) -> int:
    if "repeat" not in attrs:
        raise ValueError(f"ZWO element {index} Repeat is missing")
    value = _whole_number(attrs["repeat"], index, "Repeat")
    if value <= 0:
        raise ValueError(f"ZWO element {index} Repeat must be greater than zero")
    return value


def _power_attr(attrs: dict[str, str], name: str, index: int) -> float:
    if name not in attrs:
        raise ValueError(f"ZWO element {index} {name} is missing")
    return _power(attrs[name], index)


def _power(raw: str, index: int) -> float:
    number = _finite_float(raw, index, "power")
    if number <= 0:
        raise ValueError(f"ZWO element {index} power must be greater than zero")
    rounded = round(number, _POWER_DIGITS)
    if rounded <= 0:
        raise ValueError(f"ZWO element {index} power must be greater than zero")
    return rounded


def _cadence(attrs: dict[str, str], name: str, index: int) -> int | None:
    if name not in attrs:
        return None
    value = _whole_number(attrs[name], index, name)
    if value == 0:
        return None
    if value < 0:
        raise ValueError(f"ZWO element {index} cadence must be greater than zero")
    return value


def _rounded_number(raw: str, index: int, field: str) -> int:
    number = _finite_float(raw, index, field)
    try:
        seconds = round(number)
        timedelta(seconds=seconds)
    except OverflowError:
        raise ValueError(f"ZWO element {index} {field} is too large") from None
    return seconds


def _whole_number(raw: str, index: int, field: str) -> int:
    number = _finite_float(raw, index, field)
    if not number.is_integer():
        raise ValueError(f"ZWO element {index} {field} must be an integer")
    return int(number)


def _finite_float(raw: str, index: int, field: str) -> float:
    try:
        number = float(raw)
    except ValueError:
        raise ValueError(f"ZWO element {index} {field} is not a number") from None
    if not math.isfinite(number):
        raise ValueError(f"ZWO element {index} {field} is not a finite number")
    return number


def _workout_fields(
    workout: Workout | CustomWorkout | ZwoWorkout,
) -> tuple[str, str | None, tuple[WorkoutStep, ...]]:
    if not isinstance(workout, Workout | CustomWorkout | ZwoWorkout):
        raise ValueError("workout must be a Workout, CustomWorkout or ZwoWorkout")
    return workout.title, workout.description, workout.steps


def _write_xml(
    title: str,
    description: str | None,
    steps: Sequence[WorkoutStep],
) -> bytes:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<workout_file>",
        f"    <name>{_escape_text(title)}</name>",
    ]
    if description:
        lines.append(f"    <description>{_escape_text(description)}</description>")
    lines.append("    <sportType>bike</sportType>")
    lines.append("    <workout>")
    last = len(steps) - 1
    for index, step in enumerate(steps):
        lines.extend(_write_step(step, first=index == 0, last=index == last))
    lines.append("    </workout>")
    lines.append("</workout_file>")
    lines.append("")
    return "\n".join(lines).encode("utf-8")


def _write_step(step: WorkoutStep, *, first: bool, last: bool) -> list[str]:
    duration = int(step.duration.total_seconds())
    cadence = "" if step.cadence_rpm is None else f' Cadence="{step.cadence_rpm}"'
    messages = [
        (
            "            <textevent "
            f"message={_quote_attr(message.text)} "
            f'timeoffset="{int(message.offset.total_seconds())}"/>'
        )
        for message in step.messages
    ]
    if step.step_type is WorkoutStepType.FREE_RIDE:
        open_tag = f'        <FreeRide Duration="{duration}"{cadence}'
    elif step.power_start == step.power_end:
        open_tag = (
            f'        <SteadyState Duration="{duration}" '
            f'Power="{_power_text(step.power_start)}"{cadence}'
        )
    else:
        start = _power_text(step.power_start)
        end = _power_text(step.power_end)
        rising = float(step.power_start or 0) < float(step.power_end or 0)
        falling = float(step.power_start or 0) > float(step.power_end or 0)
        if first and rising:
            name = "Warmup"
        elif last and falling:
            name = "Cooldown"
        else:
            name = "Ramp"
        open_tag = (
            f'        <{name} Duration="{duration}" PowerLow="{start}" PowerHigh="{end}"{cadence}'
        )
    if not messages:
        return [f"{open_tag}/>"]
    written = [f"{open_tag}>"]
    written.extend(messages)
    written.append(f"        </{open_tag.split()[0][1:]}>")
    return written


def _power_text(value: float | None) -> str:
    number = float(value or 0)
    return format(number, ".16g")


def _require_xml_text(value: str) -> None:
    for char in value:
        code = ord(char)
        if (
            code in {0x9, 0xA, 0xD}
            or 0x20 <= code <= 0xD7FF
            or 0xE000 <= code <= 0xFFFD
            or 0x10000 <= code <= 0x10FFFF
        ):
            continue
        raise ValueError("workout contains a character that XML 1.0 does not allow")


def _escape_text(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _quote_attr(value: str) -> str:
    escaped = _escape_text(value).replace('"', "&quot;")
    return f'"{escaped}"'


def _attrs(element: Element, index: int) -> dict[str, str]:
    folded: dict[str, str] = {}
    for key, value in element.attrib.items():
        if key.casefold().startswith("xmlns"):
            raise ValueError(f"ZWO element {index} uses a namespace")
        name = key.casefold()
        if name in folded:
            raise ValueError(f"ZWO element {index} has a repeated attribute")
        folded[name] = value
    return folded


def _reject_namespace(element: Element) -> None:
    if element.tag.startswith("{") or any(
        key.casefold().startswith("xmlns") for key in element.attrib
    ):
        raise ValueError("ZWO XML must not use a namespace")


def _tag(element: Element) -> str:
    return element.tag.casefold()


def _text(element: Element) -> str:
    return "".join(element.itertext())


class _StepDraft:
    """Validated step values before a public model is built."""

    def __init__(
        self,
        *,
        step_type: WorkoutStepType,
        duration: int,
        power_start: float | None,
        power_end: float | None,
        cadence_rpm: int | None,
        messages: tuple[WorkoutMessage, ...],
    ) -> None:
        self.step_type = step_type
        self.duration = duration
        self.power_start = power_start
        self.power_end = power_end
        self.cadence_rpm = cadence_rpm
        self.messages = messages


class _IntervalDraft:
    """Validated IntervalsT values before repeats are expanded."""

    def __init__(
        self,
        *,
        repeat: int,
        on_duration: int,
        off_duration: int,
        on_power: float,
        off_power: float,
        cadence: int | None,
        cadence_rest: int | None,
        messages: tuple[tuple[str, int], ...],
    ) -> None:
        self.repeat = repeat
        self.on_duration = on_duration
        self.off_duration = off_duration
        self.on_power = on_power
        self.off_power = off_power
        self.cadence = cadence
        self.cadence_rest = cadence_rest
        self.messages = messages


class _Draft:
    """One workout element after validation."""

    def __init__(
        self,
        steps: tuple[_StepDraft, ...],
        step_count: int | None = None,
        interval: _IntervalDraft | None = None,
    ) -> None:
        self.steps = steps
        self.step_count = len(steps) if step_count is None else step_count
        self.interval = interval
