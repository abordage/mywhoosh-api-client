"""Read and write ZWO workout files."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import TYPE_CHECKING
from xml.etree.ElementTree import (
    Element,
    ParseError,
    SubElement,
    TreeBuilder,
    XMLParser,
    fromstring,
    indent,
    tostring,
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
MAX_ZWO_DURATION = 24 * 60 * 60
_POWER_DIGITS = 4
_ROOT = "workout_file"
_WORKOUT = "workout"
_NAME = "name"
_DESCRIPTION = "description"
_SPORT = "sporttype"
_DURATION_TYPE = "durationtype"
_SKIP_STEP_CHILDREN = frozenset({"textnotification", "gameplayevent"})
_RAMP_TAGS = frozenset({"warmup", "ramp", "cooldown"})
_INTERVAL_POWER_RANGE = frozenset({"poweronlow", "poweronhigh", "powerofflow", "poweroffhigh"})
_SUPPORTED_TAGS = frozenset({"steadystate", "warmup", "ramp", "cooldown", "intervalst", "freeride"})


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
    steps = _read_workout(workout)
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
    ``Cooldown``, and any other ramp is ``Ramp``. CRLF and CR in the title,
    description and messages are written as LF. Message offsets are rounded
    to a whole second.

    Args:
        workout: Catalog, custom or parsed ZWO workout.

    Returns:
        File contents with an XML declaration.

    Raises:
        ValueError: The workout cannot be written as ZWO.
    """
    title, description, steps = _workout_fields(workout)
    title = _normalize_newlines(title)
    if description is not None:
        description = _normalize_newlines(description)
        if description.strip() == "":
            description = None
    _require_step_limit(steps)
    _require_duration_limit(steps)
    checked_title = require_custom_title(title)
    checked_description = require_custom_description(description)
    checked_steps = require_custom_steps(_normalized_steps(steps))
    _require_xml_text(checked_title, "title")
    if checked_description:
        _require_xml_text(checked_description, "description")
    for step_index, step in enumerate(checked_steps, start=1):
        for message_index, message in enumerate(step.messages, start=1):
            _require_xml_text(
                message.text,
                f"step {step_index} message {message_index}",
            )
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
    if description is not None and description.strip() == "":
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


def _read_workout(workout: Element) -> tuple[WorkoutStep, ...]:
    steps: list[WorkoutStep] = []
    total_seconds = 0
    for index, child in enumerate(workout, start=1):
        _reject_namespace(child)
        added = _read_element(child, index)
        steps.extend(added)
        if len(steps) > MAX_ZWO_STEPS:
            raise ValueError("ZWO workout has more than 1000 steps")
        total_seconds += sum(int(step.duration.total_seconds()) for step in added)
        if total_seconds > MAX_ZWO_DURATION:
            raise ValueError("ZWO workout is longer than 24 hours")
    if not steps:
        raise ValueError("ZWO workout must contain at least one element")
    return tuple(steps)


def _read_element(element: Element, index: int) -> list[WorkoutStep]:
    tag = _tag(element)
    if tag not in _SUPPORTED_TAGS:
        raise ValueError(f"ZWO element {index} is not supported")
    attrs = _attrs(element, index)
    if tag == "steadystate":
        return [_read_steady(element, attrs, index)]
    if tag in _RAMP_TAGS:
        return [_read_ramp(element, attrs, index)]
    if tag == "intervalst":
        return _read_intervals(element, attrs, index)
    return [_read_free_ride(element, attrs, index)]


def _read_steady(element: Element, attrs: dict[str, str], index: int) -> WorkoutStep:
    duration = _duration(attrs, index)
    if "power" in attrs:
        power = _power(attrs["power"], index)
    else:
        low = _power_attr(attrs, "powerlow", index)
        high = _power_attr(attrs, "powerhigh", index)
        if low != high:
            raise ValueError(f"ZWO element {index} SteadyState power is not constant")
        power = low
    return WorkoutStep(
        step_type=WorkoutStepType.STEADY,
        duration=timedelta(seconds=duration),
        power_start=power,
        power_end=power,
        cadence_rpm=_cadence(attrs, "cadence", index),
        messages=_bound_messages(_element_messages(element, index), duration, index),
    )


def _read_ramp(element: Element, attrs: dict[str, str], index: int) -> WorkoutStep:
    duration = _duration(attrs, index)
    start = _power_attr(attrs, "powerlow", index)
    end = _power_attr(attrs, "powerhigh", index)
    if start < end:
        step_type = WorkoutStepType.WARM_UP
    elif start > end:
        step_type = WorkoutStepType.COOL_DOWN
    else:
        step_type = WorkoutStepType.STEADY
    return WorkoutStep(
        step_type=step_type,
        duration=timedelta(seconds=duration),
        power_start=start,
        power_end=end,
        cadence_rpm=_cadence(attrs, "cadence", index),
        messages=_bound_messages(_element_messages(element, index), duration, index),
    )


def _read_free_ride(element: Element, attrs: dict[str, str], index: int) -> WorkoutStep:
    duration = _duration(attrs, index)
    return WorkoutStep(
        step_type=WorkoutStepType.FREE_RIDE,
        duration=timedelta(seconds=duration),
        cadence_rpm=_cadence(attrs, "cadence", index),
        messages=_bound_messages(_element_messages(element, index), duration, index),
    )


def _read_intervals(element: Element, attrs: dict[str, str], index: int) -> list[WorkoutStep]:
    if _INTERVAL_POWER_RANGE & attrs.keys():
        raise ValueError(f"ZWO element {index} IntervalsT power range is not supported")
    if "onpower" not in attrs or "offpower" not in attrs:
        raise ValueError(f"ZWO element {index} IntervalsT power is missing")
    repeat = _repeat(attrs, index)
    if repeat * 2 > MAX_ZWO_STEPS:
        raise ValueError("ZWO workout has more than 1000 steps")
    on_duration = _named_duration(attrs, "onduration", index)
    off_duration = _named_duration(attrs, "offduration", index)
    on_power = _power(attrs["onpower"], index)
    off_power = _power(attrs["offpower"], index)
    cadence = _cadence(attrs, "cadence", index)
    cadence_rest = _cadence(attrs, "cadenceresting", index)
    block = repeat * (on_duration + off_duration)
    raw_messages = _bound_messages(_element_messages(element, index), block, index)
    steps: list[WorkoutStep] = []
    for _ in range(repeat):
        steps.append(
            WorkoutStep.steady(
                timedelta(seconds=on_duration),
                power=on_power,
                cadence_rpm=cadence,
            )
        )
        steps.append(
            WorkoutStep.steady(
                timedelta(seconds=off_duration),
                power=off_power,
                cadence_rpm=cadence_rest,
            )
        )
    return _place_interval_messages(steps, raw_messages)


def _element_messages(element: Element, index: int) -> tuple[WorkoutMessage, ...]:
    messages: list[WorkoutMessage] = []
    for child in element:
        _reject_namespace(child)
        tag = _tag(child)
        if tag in _SKIP_STEP_CHILDREN:
            continue
        if tag != "textevent":
            raise ValueError(f"ZWO element {index} is not supported")
        parsed = _text_event(child, index)
        if parsed is not None:
            messages.append(parsed)
    return tuple(messages)


def _bound_messages(
    messages: Sequence[WorkoutMessage],
    duration: int,
    index: int,
) -> tuple[WorkoutMessage, ...]:
    checked: list[WorkoutMessage] = []
    for message in messages:
        offset = int(message.offset.total_seconds())
        if offset < 0 or offset > duration:
            raise ValueError(f"ZWO element {index} message offset is outside the step")
        checked.append(message)
    return tuple(checked)


def _place_interval_messages(
    steps: Sequence[WorkoutStep],
    messages: Sequence[WorkoutMessage],
) -> list[WorkoutStep]:
    buckets: list[list[WorkoutMessage]] = [[] for _ in steps]
    total = sum(int(step.duration.total_seconds()) for step in steps)
    for message in messages:
        offset = int(message.offset.total_seconds())
        step_index, local = _interval_slot(steps, offset, total)
        buckets[step_index].append(
            WorkoutMessage(text=message.text, offset=timedelta(seconds=local))
        )
    placed: list[WorkoutStep] = []
    for step, bucket in zip(steps, buckets, strict=True):
        placed.append(step.model_copy(update={"messages": tuple(bucket)}))
    return placed


def _interval_slot(
    steps: Sequence[WorkoutStep],
    offset: int,
    total: int,
) -> tuple[int, int]:
    if offset == total:
        last = int(steps[-1].duration.total_seconds())
        return len(steps) - 1, last
    elapsed = 0
    for index, step in enumerate(steps):
        duration = int(step.duration.total_seconds())
        end = elapsed + duration
        if offset < end:
            return index, offset - elapsed
        elapsed = end
    last = int(steps[-1].duration.total_seconds())
    return len(steps) - 1, last


def _text_event(element: Element, index: int) -> WorkoutMessage | None:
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
    return WorkoutMessage(text=text, offset=timedelta(seconds=offset))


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


def _normalized_steps(steps: Sequence[WorkoutStep]) -> tuple[WorkoutStep, ...]:
    normalized: list[WorkoutStep] = []
    for step in steps:
        messages = tuple(
            WorkoutMessage(
                text=_normalize_newlines(message.text),
                offset=timedelta(seconds=round(message.offset.total_seconds())),
            )
            for message in step.messages
        )
        normalized.append(step.model_copy(update={"messages": messages}))
    return tuple(normalized)


def _require_step_limit(steps: Sequence[WorkoutStep]) -> None:
    if len(steps) > MAX_ZWO_STEPS:
        raise ValueError("workout has more than 1000 steps")


def _require_duration_limit(steps: Sequence[WorkoutStep]) -> None:
    total = 0
    for step in steps:
        total += int(step.duration.total_seconds())
        if total > MAX_ZWO_DURATION:
            raise ValueError("workout is longer than 24 hours")


def _write_xml(
    title: str,
    description: str | None,
    steps: Sequence[WorkoutStep],
) -> bytes:
    root = Element("workout_file")
    SubElement(root, "name").text = title
    if description:
        SubElement(root, "description").text = description
    SubElement(root, "sportType").text = "bike"
    workout = SubElement(root, "workout")
    last = len(steps) - 1
    for index, step in enumerate(steps):
        _append_step(workout, step, first=index == 0, last=index == last)
    indent(root, space="    ")
    body = tostring(root, encoding="utf-8", xml_declaration=False)
    if not isinstance(body, bytes):
        raise ValueError("workout cannot be written as ZWO")
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + body + b"\n"


def _append_step(workout: Element, step: WorkoutStep, *, first: bool, last: bool) -> None:
    duration = str(int(step.duration.total_seconds()))
    if step.step_type is WorkoutStepType.FREE_RIDE:
        element = SubElement(workout, "FreeRide", {"Duration": duration})
    elif step.power_start == step.power_end:
        element = SubElement(
            workout,
            "SteadyState",
            {"Duration": duration, "Power": repr(float(step.power_start or 0))},
        )
    else:
        start = float(step.power_start or 0)
        end = float(step.power_end or 0)
        if first and start < end:
            name = "Warmup"
        elif last and start > end:
            name = "Cooldown"
        else:
            name = "Ramp"
        element = SubElement(
            workout,
            name,
            {
                "Duration": duration,
                "PowerLow": repr(start),
                "PowerHigh": repr(end),
            },
        )
    if step.cadence_rpm is not None:
        element.set("Cadence", str(step.cadence_rpm))
    for message in step.messages:
        SubElement(
            element,
            "textevent",
            {
                "message": message.text,
                "timeoffset": str(int(message.offset.total_seconds())),
            },
        )


def _normalize_newlines(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _require_xml_text(value: str, place: str) -> None:
    for char in value:
        code = ord(char)
        if (
            code in {0x9, 0xA, 0xD}
            or 0x20 <= code <= 0xD7FF
            or 0xE000 <= code <= 0xFFFD
            or 0x10000 <= code <= 0x10FFFF
        ):
            continue
        raise ValueError(f"{place} contains a character that XML 1.0 does not allow")


def _attrs(element: Element, index: int) -> dict[str, str]:
    folded: dict[str, str] = {}
    for key, value in element.attrib.items():
        if key.startswith("{"):
            raise ValueError(f"ZWO element {index} uses a namespace")
        name = key.casefold()
        if name in folded:
            raise ValueError(f"ZWO element {index} has a repeated attribute")
        folded[name] = value
    return folded


def _reject_namespace(element: Element) -> None:
    if element.tag.startswith("{") or any(key.startswith("{") for key in element.attrib):
        raise ValueError("ZWO XML must not use a namespace")


def _tag(element: Element) -> str:
    return element.tag.casefold()


def _text(element: Element) -> str:
    return "".join(element.itertext())
