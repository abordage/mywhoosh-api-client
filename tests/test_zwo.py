from datetime import timedelta

import pytest

from mywhoosh_api_client import (
    CustomWorkout,
    Workout,
    WorkoutMessage,
    WorkoutStep,
    WorkoutStepType,
    ZwoWorkout,
    format_zwo,
    parse_zwo,
)
from mywhoosh_api_client._custom_write import (
    require_custom_description,
    require_custom_steps,
    require_custom_title,
)
from mywhoosh_api_client._zwo import MAX_ZWO_DURATION, MAX_ZWO_STEPS

TITLE = "Secret zwo title"
DESCRIPTION = "Secret zwo description"
MESSAGE = "Secret zwo message"


def _file(body: str, *, name: str = TITLE, description: str | None = DESCRIPTION) -> str:
    description_xml = "" if description is None else f"  <description>{description}</description>\n"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<workout_file>\n"
        f"  <name>{name}</name>\n"
        f"{description_xml}"
        "  <sportType>bike</sportType>\n"
        "  <workout>\n"
        f"{body}"
        "  </workout>\n"
        "</workout_file>\n"
    )


def _assert_create_checks(workout: ZwoWorkout) -> None:
    require_custom_title(workout.title)
    require_custom_description(workout.description)
    require_custom_steps(workout.steps)


def test_parse_zwo_reads_supported_steps() -> None:
    parsed = parse_zwo(
        _file(
            '    <Warmup Duration="180.00002" PowerLow="0.5" PowerHigh="0.75" Cadence="90"/>\n'
            '    <SteadyState Duration="60" Power="0.89999998"/>\n'
            '    <IntervalsT Repeat="2" OnDuration="30" OffDuration="15" '
            'OnPower="1.05" OffPower="0.55" Cadence="95" CadenceResting="0"/>\n'
            '    <FreeRide Duration="20"/>\n'
            '    <Cooldown Duration="40" PowerLow="0.6" PowerHigh="0.4"/>\n'
        )
    )
    _assert_create_checks(parsed)
    assert parsed.title == TITLE
    assert parsed.description == DESCRIPTION
    assert parsed.steps[0].step_type is WorkoutStepType.WARM_UP
    assert parsed.steps[0].duration == timedelta(seconds=180)
    assert parsed.steps[0].cadence_rpm == 90
    assert parsed.steps[1].power_start == 0.9
    assert parsed.steps[2].cadence_rpm == 95
    assert parsed.steps[3].cadence_rpm is None
    assert parsed.steps[4].step_type is WorkoutStepType.STEADY
    assert parsed.steps[5].step_type is WorkoutStepType.STEADY
    assert len(parsed.steps) == 8
    assert parsed.steps[6].step_type is WorkoutStepType.FREE_RIDE
    assert parsed.steps[7].step_type is WorkoutStepType.COOL_DOWN


def test_parse_zwo_uses_power_direction_for_ramps() -> None:
    parsed = parse_zwo(
        _file(
            '    <Ramp Duration="10" PowerLow="0.4" PowerHigh="0.8"/>\n'
            '    <Warmup Duration="10" PowerLow="0.8" PowerHigh="0.4"/>\n'
            '    <Cooldown Duration="10" PowerLow="0.7" PowerHigh="0.7"/>\n'
            '    <SteadyState Duration="10" PowerLow="0.65" PowerHigh="0.65"/>\n'
        )
    )
    assert [step.step_type for step in parsed.steps] == [
        WorkoutStepType.WARM_UP,
        WorkoutStepType.COOL_DOWN,
        WorkoutStepType.STEADY,
        WorkoutStepType.STEADY,
    ]


def test_parse_zwo_places_interval_messages() -> None:
    parsed = parse_zwo(
        _file(
            '    <IntervalsT Repeat="2" OnDuration="10" OffDuration="10" '
            'OnPower="1" OffPower="0.5">\n'
            f'      <textevent message="{MESSAGE}" timeoffset="0"/>\n'
            f'      <textevent message="{MESSAGE}" timeoffset="10"/>\n'
            f'      <textevent message="{MESSAGE}" timeoffset="40"/>\n'
            "    </IntervalsT>\n"
        )
    )
    assert parsed.steps[0].messages[0].offset == timedelta(seconds=0)
    assert parsed.steps[1].messages[0].offset == timedelta(seconds=0)
    assert parsed.steps[3].messages[0].offset == timedelta(seconds=10)


def test_parse_zwo_skips_unknown_fields_and_comments() -> None:
    parsed = parse_zwo(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<workout_file>\n"
        f"  <name>{TITLE}</name>\n"
        "  <author>ignored</author>\n"
        "  <sportType> Ride </sportType>\n"
        "  <durationType>TIME</durationType>\n"
        "  <workout>\n"
        "    <!-- comment -->\n"
        '    <SteadyState Duration="13.2" Power="0.7" Cadence="0" pace="1" FlatRoad="1" '
        'CadenceLow="80" CadenceHigh="90">\n'
        '      <TextNotification message="ignored"/>\n'
        "      <gameplayevent/>\n"
        '      <textevent message="" timeoffset="1"/>\n'
        f'      <textevent message="{MESSAGE}" timeoffset="2.4"/>\n'
        "    </SteadyState>\n"
        "  </workout>\n"
        "</workout_file>\n"
    )
    assert parsed.description is None
    assert parsed.steps[0].duration == timedelta(seconds=13)
    assert parsed.steps[0].cadence_rpm is None
    assert parsed.steps[0].messages[0].offset == timedelta(seconds=2)


def test_parse_zwo_accepts_bytes_bom_and_case() -> None:
    xml = _file('    <freeride Duration="8"/>\n').encode("utf-8")
    parsed = parse_zwo(b"\xef\xbb\xbf" + xml)
    assert parsed.steps[0].step_type is WorkoutStepType.FREE_RIDE
    parsed_text = parse_zwo(_file('    <FreeRide Duration="8"/>\n'))
    assert parsed_text.steps[0].duration == timedelta(seconds=8)


def test_repr_shows_only_step_count() -> None:
    parsed = parse_zwo(_file('    <SteadyState Duration="5" Power="0.5"/>\n'))
    text = repr(parsed)
    assert text == "ZwoWorkout(steps=1)"
    assert TITLE not in text
    assert DESCRIPTION not in text


def test_metrics_follow_copied_steps() -> None:
    original = ZwoWorkout(
        title=TITLE,
        steps=(WorkoutStep.steady(timedelta(seconds=60), power=0.8),),
    )
    copied = original.model_copy(
        update={"steps": (WorkoutStep.steady(timedelta(seconds=120), power=0.8),)}
    )
    assert original.duration == timedelta(seconds=60)
    assert copied.duration == timedelta(seconds=120)
    assert copied.tss != original.tss
    assert copied.intensity_factor == original.intensity_factor


def test_duration_sums_fractional_step_lengths() -> None:
    workout = ZwoWorkout(
        title=TITLE,
        steps=(
            WorkoutStep.steady(timedelta(seconds=1.5), power=0.8),
            WorkoutStep.steady(timedelta(seconds=1.5), power=0.8),
        ),
    )
    assert workout.duration == timedelta(seconds=3)


def test_duration_does_not_use_step_power() -> None:
    workout = ZwoWorkout(
        title=TITLE,
        steps=(WorkoutStep.steady(timedelta(seconds=60), power=1e80),),
    )
    assert workout.duration == timedelta(seconds=60)
    with pytest.raises(ValueError, match="steps power is too large"):
        _ = workout.tss
    with pytest.raises(ValueError, match="steps power is too large"):
        _ = workout.intensity_factor


def test_format_zwo_roundtrip_keeps_contract_fields() -> None:
    original = ZwoWorkout(
        title=TITLE,
        description="",
        steps=(
            WorkoutStep.warm_up(
                timedelta(seconds=20),
                power_start=0.5,
                power_end=0.7,
                cadence_rpm=85,
                messages=(WorkoutMessage(text=MESSAGE, offset=timedelta(seconds=3)),),
            ),
            WorkoutStep.steady(timedelta(seconds=15), power=0.9),
            WorkoutStep.cool_down(
                timedelta(seconds=10),
                power_start=0.6,
                power_end=0.4,
            ),
            WorkoutStep.free_ride(timedelta(seconds=5)),
        ),
    )
    written = format_zwo(original)
    assert written.startswith(b'<?xml version="1.0" encoding="UTF-8"?>')
    assert b"<description>" not in written
    parsed = parse_zwo(written)
    _assert_create_checks(parsed)
    assert parsed.title == original.title
    assert parsed.description is None
    assert len(parsed.steps) == 4
    assert parsed.steps[0].power_start == 0.5
    assert parsed.steps[0].messages[0].text == MESSAGE
    assert parsed.steps[3].step_type is WorkoutStepType.FREE_RIDE
    catalog = Workout(
        id="1",
        title=TITLE,
        description=DESCRIPTION,
        duration=timedelta(seconds=20),
        category="Tempo",
        steps=original.steps,
    )
    custom = CustomWorkout(
        id="2",
        title=TITLE,
        description=DESCRIPTION,
        duration=timedelta(seconds=20),
        steps=original.steps,
    )
    assert parse_zwo(format_zwo(catalog)).title == TITLE
    assert parse_zwo(format_zwo(custom)).description == DESCRIPTION


def test_format_zwo_names_ramps_from_power_direction() -> None:
    workout = ZwoWorkout(
        title=TITLE,
        steps=(
            WorkoutStep.cool_down(
                timedelta(seconds=10),
                power_start=0.4,
                power_end=0.8,
            ),
            WorkoutStep.warm_up(
                timedelta(seconds=10),
                power_start=0.8,
                power_end=0.5,
            ),
            WorkoutStep.steady(timedelta(seconds=10), power=0.5),
            WorkoutStep.cool_down(
                timedelta(seconds=10),
                power_start=0.7,
                power_end=0.3,
            ),
        ),
    )
    xml = format_zwo(workout).decode("utf-8")
    assert "<Warmup " in xml
    assert "<Ramp " in xml
    assert "<Cooldown " in xml


@pytest.mark.parametrize(
    ("xml", "match"),
    [
        (_file('    <MaxEffort Duration="10"/>\n'), "element 1"),
        (_file('    <SteadyState Duration="10" PowerLow="0.4" PowerHigh="0.6"/>\n'), "element 1"),
        (
            _file('    <IntervalsT Repeat="2" OnDuration="10" OffDuration="10" OffPower="0.5"/>\n'),
            "element 1",
        ),
        (
            _file(
                '    <IntervalsT Repeat="2" OnDuration="10" OffDuration="10" '
                'OnPower="1" OffPower="0.5" PowerOnLow="0.8"/>\n'
            ),
            "element 1",
        ),
        (
            '<?xml version="1.0"?><workout_file><name>A</name><workout>'
            f'<textevent message="{MESSAGE}" timeoffset="1"/>'
            "</workout></workout_file>",
            "element 1",
        ),
        (
            _file(
                '    <SteadyState Duration="10" Power="0.5">'
                f'<textevent message="{MESSAGE}"/></SteadyState>\n'
            ),
            "timeoffset",
        ),
        (
            _file(
                '    <SteadyState Duration="10" Power="0.5">'
                f'<textevent message="{MESSAGE}" timeoffset="11"/></SteadyState>\n'
            ),
            "offset",
        ),
        (
            _file(
                '    <IntervalsT Repeat="0" OnDuration="10" OffDuration="10" '
                'OnPower="1" OffPower="0.5"/>\n'
            ),
            "Repeat",
        ),
        (_file('    <SteadyState Duration="0" Power="0.5"/>\n'), "duration"),
        (_file('    <SteadyState Duration="10" Power="0"/>\n'), "power"),
        (_file('    <SteadyState Duration="10" Power="nan"/>\n'), "finite"),
        (_file('    <SteadyState Duration="10" Power="0.5" Cadence="1.5"/>\n'), "integer"),
        (_file('    <SteadyState Duration="10"/>\n'), "powerlow"),
        ("<workout_file><name>A</name></workout_file>", "one workout"),
        ("<other><name>A</name><workout/></other>", "workout_file"),
        (
            '<?xml version="1.0"?><workout_file xmlns="urn:zwo"><name>A</name>'
            '<workout><SteadyState Duration="10" Power="0.5"/></workout></workout_file>',
            "namespace",
        ),
        ("<workout_file>", "line"),
        (b'<?xml version="1.0" encoding="no-such"?><workout_file/>', "encoding"),
        (
            '<?xml version="1.0" encoding="utf-16-le"?><workout_file/>'.encode("utf-16-le"),
            "could not be parsed",
        ),
        (_file('    <SteadyState Duration="10" Power="0.5"/>\n', name=" "), "name"),
        (
            _file(
                '    <SteadyState Duration="10" Power="0.5"/>\n',
            ).replace("bike", "run"),
            "sportType",
        ),
        (
            _file('    <SteadyState Duration="10" Power="0.5"/>\n').replace(
                "</name>",
                "</name>\n  <durationType>distance</durationType>",
            ),
            "durationType",
        ),
    ],
)
def test_parse_zwo_rejects_unsupported_files(xml: str | bytes, match: str) -> None:
    with pytest.raises(ValueError, match=match) as caught:
        parse_zwo(xml)
    text = str(caught.value)
    assert TITLE not in text
    assert DESCRIPTION not in text
    assert MESSAGE not in text


def test_parse_zwo_rejects_doctype_and_nested_entities() -> None:
    xml = (
        '<?xml version="1.0"?>\n'
        "<!DOCTYPE workout_file [\n"
        '  <!ENTITY a "123">\n'
        '  <!ENTITY b "&a;&a;&a;&a;&a;">\n'
        "]>\n"
        "<workout_file><name>A</name><workout>"
        '<SteadyState Duration="10" Power="0.5"/>'
        "</workout></workout_file>"
    )
    with pytest.raises(ValueError, match="document type declaration"):
        parse_zwo(xml)


def test_parse_zwo_rejects_unescaped_ampersand_and_surrogate() -> None:
    with pytest.raises(ValueError, match="line"):
        parse_zwo(_file('    <SteadyState Duration="10" Power="0.5"/>\n', name="A & B"))
    with pytest.raises(ValueError, match="could not be parsed") as caught:
        parse_zwo("<workout_file>\ud800</workout_file>")
    assert "\ud800" not in str(caught.value)


def test_parse_zwo_rejects_too_many_steps_before_expanding() -> None:
    xml = _file(
        '    <IntervalsT Repeat="1000000000" OnDuration="10" OffDuration="10" '
        'OnPower="1" OffPower="0.5"/>\n'
    )
    with pytest.raises(ValueError, match="1000 steps"):
        parse_zwo(xml)
    many = "".join(
        '    <SteadyState Duration="1" Power="0.5"/>\n' for _ in range(MAX_ZWO_STEPS + 1)
    )
    with pytest.raises(ValueError, match="1000 steps"):
        parse_zwo(_file(many))


def test_parse_zwo_rejects_non_text_input() -> None:
    with pytest.raises(ValueError, match="bytes or str"):
        parse_zwo(1)  # type: ignore[arg-type]


def test_format_zwo_rejects_invalid_workouts() -> None:
    with pytest.raises(ValueError, match="step_type is not accepted"):
        format_zwo(
            ZwoWorkout(
                title=TITLE,
                steps=(
                    WorkoutStep(
                        step_type=WorkoutStepType.UNKNOWN,
                        duration=timedelta(seconds=10),
                    ),
                ),
            )
        )
    with pytest.raises(ValueError, match="at least one step"):
        format_zwo(ZwoWorkout(title=TITLE, steps=()))
    with pytest.raises(ValueError, match="title contains a character"):
        format_zwo(
            ZwoWorkout(
                title="bad\x00title",
                steps=(WorkoutStep.steady(timedelta(seconds=5), power=0.5),),
            )
        )
    with pytest.raises(ValueError, match="step 2 message 1 offset"):
        format_zwo(
            ZwoWorkout(
                title=TITLE,
                steps=(
                    WorkoutStep.steady(timedelta(seconds=5), power=0.5),
                    WorkoutStep.steady(
                        timedelta(seconds=5),
                        power=0.5,
                        messages=(WorkoutMessage(text=MESSAGE, offset=timedelta(seconds=9)),),
                    ),
                ),
            )
        )
    too_many = ZwoWorkout(
        title=TITLE,
        steps=tuple(
            WorkoutStep.steady(timedelta(seconds=1), power=0.5) for _ in range(MAX_ZWO_STEPS + 1)
        ),
    )
    with pytest.raises(ValueError, match="1000 steps"):
        format_zwo(too_many)
    with pytest.raises(ValueError, match="Workout, CustomWorkout or ZwoWorkout"):
        format_zwo("nope")  # type: ignore[arg-type]


def test_parse_zwo_error_does_not_include_file_text() -> None:
    with pytest.raises(ValueError, match="line") as caught:
        parse_zwo(f"<workout_file><name>{TITLE}</name>")
    assert TITLE not in str(caught.value)


def test_parse_zwo_rejects_more_invalid_values() -> None:
    with pytest.raises(ValueError, match="at least one element"):
        parse_zwo(_file(""))
    with pytest.raises(ValueError, match="one name"):
        parse_zwo(
            _file('    <SteadyState Duration="10" Power="0.5"/>\n').replace(
                "</name>",
                "</name>\n  <name>Other</name>",
            )
        )
    with pytest.raises(ValueError, match="repeated header"):
        parse_zwo(
            _file('    <SteadyState Duration="10" Power="0.5"/>\n').replace(
                "</description>",
                "</description>\n  <description>Other</description>",
            )
        )
    with pytest.raises(ValueError, match="too large"):
        parse_zwo(_file('    <SteadyState Duration="1e20" Power="0.5"/>\n'))
    with pytest.raises(ValueError, match="cadence"):
        parse_zwo(_file('    <SteadyState Duration="10" Power="0.5" Cadence="-1"/>\n'))
    with pytest.raises(ValueError, match="power"):
        parse_zwo(_file('    <SteadyState Duration="10" Power="0.00004"/>\n'))
    with pytest.raises(ValueError, match="not a number"):
        parse_zwo(_file('    <SteadyState Duration="10" Power="fast"/>\n'))
    with pytest.raises(ValueError, match="outside the step"):
        parse_zwo(
            _file(
                '    <SteadyState Duration="10" Power="0.5">'
                f'<textevent message="{MESSAGE}" timeoffset="-1"/></SteadyState>\n'
            )
        )
    with pytest.raises(ValueError, match="not supported"):
        parse_zwo(_file('    <SteadyState Duration="10" Power="0.5"><MaxEffort/></SteadyState>\n'))
    with pytest.raises(ValueError, match="Repeat is missing"):
        parse_zwo(
            _file('    <IntervalsT OnDuration="10" OffDuration="10" OnPower="1" OffPower="0.5"/>\n')
        )
    parsed = parse_zwo(
        _file(
            '    <SteadyState Duration="10" Power="0.5"/>\n',
            description="",
        )
    )
    assert parsed.description is None
    spaced = parse_zwo(
        _file(
            '    <SteadyState Duration="10" Power="0.5"/>\n',
            description=" \n\t ",
        )
    )
    assert spaced.description is None


def test_parse_and_format_reject_workouts_longer_than_one_day() -> None:
    with pytest.raises(ValueError, match="24 hours"):
        parse_zwo(_file('    <Ramp Duration="10000000000000" PowerLow="0.5" PowerHigh="0.9"/>\n'))
    with pytest.raises(ValueError, match="24 hours"):
        parse_zwo(
            _file(
                f'    <SteadyState Duration="{MAX_ZWO_DURATION}" Power="0.5"/>\n'
                '    <SteadyState Duration="1" Power="0.5"/>\n'
            )
        )
    with pytest.raises(ValueError, match="24 hours"):
        format_zwo(
            ZwoWorkout(
                title=TITLE,
                steps=(
                    WorkoutStep.warm_up(
                        timedelta(seconds=MAX_ZWO_DURATION + 1),
                        power_start=0.5,
                        power_end=0.9,
                    ),
                ),
            )
        )


def test_format_zwo_keeps_message_newlines_and_normalizes_cr() -> None:
    workout = ZwoWorkout(
        title="line\r\nbreak",
        description="keep\rtext",
        steps=(
            WorkoutStep.steady(
                timedelta(seconds=10),
                power=0.123456789012345,
                messages=(WorkoutMessage(text="a\nb\tc", offset=timedelta(seconds=1)),),
            ),
        ),
    )
    written = format_zwo(workout)
    parsed = parse_zwo(written)
    assert parsed.title == "line\nbreak"
    assert parsed.description == "keep\ntext"
    assert parsed.steps[0].messages[0].text == "a\nb\tc"
    assert parsed.steps[0].power_start == 0.1235
    assert b"&#10;" in written
    assert b"&#09;" in written


def test_format_zwo_rounds_fractional_message_offset() -> None:
    workout = ZwoWorkout(
        title=TITLE,
        steps=(
            WorkoutStep.steady(
                timedelta(seconds=10),
                power=0.5,
                messages=(WorkoutMessage(text=MESSAGE, offset=timedelta(seconds=2.4)),),
            ),
        ),
    )
    parsed = parse_zwo(format_zwo(workout))
    assert parsed.steps[0].messages[0].offset == timedelta(seconds=2)


def test_format_zwo_keeps_rounded_offset_at_step_end() -> None:
    workout = ZwoWorkout(
        title=TITLE,
        steps=(
            WorkoutStep.steady(
                timedelta(seconds=10),
                power=0.5,
                messages=(WorkoutMessage(text=MESSAGE, offset=timedelta(seconds=9.6)),),
            ),
        ),
    )
    parsed = parse_zwo(format_zwo(workout))
    assert parsed.steps[0].messages[0].offset == timedelta(seconds=10)
