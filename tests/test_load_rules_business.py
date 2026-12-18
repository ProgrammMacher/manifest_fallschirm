from app.services.load_rules import (
    CompleteLoadValidationResult,
    LoadValidationState,
    RuleSeat,
    assign_aff_blocks,
    assign_instruction_blocks,
    match_tandem_blocks,
    validate_complete_load,
)
from test_load_rule_reference import load_app, new_load, person, save_and_complete


def test_complete_load_validation_prepares_snapshot_and_marks_it_valid():
    entries = [RuleSeat(1, 10, "Verein")]

    result = validate_complete_load(entries, 2, capacity_override=3)
    entries.append(RuleSeat(2, 11, "TD"))

    assert isinstance(result, CompleteLoadValidationResult)
    assert result.state is LoadValidationState.VALID
    assert result.violations == ()
    assert result.entries == (RuleSeat(1, 10, "Verein"),)
    assert result.base_capacity == 2
    assert result.capacity_override == 3


def test_complete_load_validation_rejects_teacher_without_regular_student():
    result = validate_complete_load([RuleSeat(1, 10, "Lehrer")], 4)

    assert result.state is LoadValidationState.INVALID
    assert tuple(v.code for v in result.violations) == ("teacher_without_student",)
    assert result.violations[0].seat_numbers == (1,)
    assert result.violations[0].person_ids == (10,)


def test_complete_load_validation_allows_teacher_with_regular_student():
    result = validate_complete_load(
        [RuleSeat(1, 10, "Lehrer"), RuleSeat(2, 11, "Schüler")],
        4,
    )

    assert result.state is LoadValidationState.VALID
    assert result.violations == ()


def test_complete_load_validation_enforces_teacher_student_ratio_only_in_strict_mode():
    entries = [
        RuleSeat(1, 10, "Lehrer"),
        RuleSeat(2, 11, "Lehrer"),
        RuleSeat(3, 12, "Lehrer"),
        RuleSeat(4, 13, "Schüler"),
    ]

    legacy_result = validate_complete_load(entries, 4)
    strict_result = validate_complete_load(entries, 4, legacy=False)

    assert legacy_result.violations == ()
    assert tuple((v.code, v.details) for v in strict_result.violations) == (
        (
            "teacher_student_ratio_exceeded",
            (("teachers", "3"), ("students", "1")),
        ),
    )
    assert strict_result.violations[0].seat_numbers == (1, 2, 3, 4)
    assert strict_result.violations[0].person_ids == (10, 11, 12, 13)


def test_complete_load_validation_enforces_teacher_distance_only_in_legacy_mode():
    entries = [
        RuleSeat(1, 10, "Lehrer"),
        RuleSeat(5, 11, "Schüler"),
        RuleSeat(9, 12, "Lehrer"),
    ]

    legacy_result = validate_complete_load(entries, 10)
    strict_result = validate_complete_load(entries, 10, legacy=False)

    assert tuple((v.code, v.details) for v in legacy_result.violations) == (
        (
            "teacher_student_distance_exceeded",
            (("teacher_seat", "1"), ("max_distance", "3")),
        ),
        (
            "teacher_student_distance_exceeded",
            (("teacher_seat", "9"), ("max_distance", "3")),
        ),
    )
    assert tuple(v.seat_numbers for v in legacy_result.violations) == ((1,), (9,))
    assert strict_result.violations == ()


def test_complete_load_validation_centralizes_legacy_filler_rules():
    result = validate_complete_load(
        [
            RuleSeat(1, 10, "Schüler"),
            RuleSeat(2, 11, "Gast"),
            RuleSeat(3, 12, "Auffüller Gast"),
        ],
        2,
    )

    assert tuple(violation.code for violation in result.violations) == (
        "filler_on_extra_seat",
        "filler_requires_block",
        "filler_incompatible_legacy",
    )
    assert dict(result.violations[-1].details)["statuses"] == "Gast"


def test_complete_load_validation_centralizes_strict_filler_rules_without_duplicates():
    entries = [
        RuleSeat(1, 10, "Schüler"),
        RuleSeat(2, 11, "Gast"),
        RuleSeat(3, 12, "Auffüller Gast"),
        RuleSeat(4, 13, "Auffüller Verein"),
    ]

    result = validate_complete_load(entries, 2, legacy=False)

    assert tuple(violation.code for violation in result.violations) == (
        "filler_count_exceeded",
    )


def test_complete_load_validation_rejects_seats_beyond_max_supported_capacity():
    result = validate_complete_load(
        [RuleSeat(7, 10, "Verein"), RuleSeat(8, 11, "Verein")],
        2,
    )

    assert result.state is LoadValidationState.INVALID
    assert tuple((v.code, v.details) for v in result.violations) == (
        (
            "capacity_exceeded",
            (("invalid_seats", "7, 8"), ("capacity", "6")),
        ),
    )
    assert result.violations[0].seat_numbers == (7, 8)
    assert result.violations[0].person_ids == (10, 11)


def test_complete_load_validation_uses_capacity_override():
    entries = [RuleSeat(8, 10, "Verein")]

    allowed = validate_complete_load(entries, 2, capacity_override=8)
    rejected = validate_complete_load(entries, 2, capacity_override=7)

    assert allowed.state is LoadValidationState.VALID
    assert allowed.violations == ()
    assert rejected.state is LoadValidationState.INVALID
    assert tuple((v.code, v.details) for v in rejected.violations) == (
        ("capacity_exceeded", (("invalid_seats", "8"), ("capacity", "7"))),
    )


def test_complete_load_validation_reports_tandem_count_mismatches():
    result = validate_complete_load([RuleSeat(1, 10, "TD")], 4)

    assert result.state is LoadValidationState.INVALID
    assert tuple((v.code, v.details) for v in result.violations) == (
        ("tandem_pilot_without_guest", ()),
        (
            "tandem_count_mismatch",
            (("td_count", "1"), ("guest_count", "0")),
        ),
    )
    assert all(v.seat_numbers == (1,) for v in result.violations)
    assert result.has_tandem_block is False


def test_complete_load_validation_reports_video_configuration_violations():
    video_alone = validate_complete_load([RuleSeat(1, 10, "Video")], 4)
    missing_video = validate_complete_load(
        [RuleSeat(1, 10, "G-TD-Video"), RuleSeat(2, 11, "TD")],
        4,
    )
    valid_tandem = validate_complete_load(
        [RuleSeat(1, 10, "G-TD"), RuleSeat(2, 11, "TD")],
        4,
    )

    assert tuple(v.code for v in video_alone.violations) == (
        "video_without_video_guest",
        "video_without_tandem_pilot",
    )
    assert tuple(v.code for v in missing_video.violations) == (
        "tandem_video_count_mismatch",
    )
    assert valid_tandem.violations == ()
    assert valid_tandem.has_tandem_block is True


def test_complete_load_validation_orchestrates_strict_tandem_matching():
    entries = [
        RuleSeat(1, 10, "G-TD"),
        RuleSeat(2, 10, "TD"),
    ]

    legacy_result = validate_complete_load(entries, 4)
    strict_result = validate_complete_load(entries, 4, legacy=False)

    assert all(
        violation.code != "tandem_people_not_distinct"
        for violation in legacy_result.violations
    )
    assert tuple(v.code for v in strict_result.violations) == (
        "tandem_people_not_distinct",
    )
    assert strict_result.violations[0].seat_numbers == (1, 2)


def test_complete_load_validation_orchestrates_strict_aff_assignment():
    entries = [
        RuleSeat(1, 10, "Schueler-Aff-1"),
        RuleSeat(2, 11, "Schueler-Aff-1"),
        RuleSeat(3, 12, "AFF-Lehrer"),
        RuleSeat(4, 12, "AFF-Lehrer"),
    ]

    legacy_result = validate_complete_load(entries, 4)
    strict_result = validate_complete_load(entries, 4, legacy=False)

    assert all(
        violation.code != "aff_assignment_invalid"
        for violation in legacy_result.violations
    )
    assert tuple(v.code for v in strict_result.violations) == (
        "aff_assignment_invalid",
    )
    assert strict_result.violations[0].seat_numbers == (1, 2, 3, 4)


def test_business_rules_delegate_teacher_without_student_and_preserve_messages():
    from types import SimpleNamespace

    from app.routes.load import validate_load_business_rules

    load = SimpleNamespace(aircraft=SimpleNamespace(seats=4))
    entries = [(1, "Lehrer", 3000)]

    assert validate_load_business_rules(load, entries) == (
        False,
        ["Ein Lehrer erfordert mindestens einen Schüler."],
    )
    assert validate_load_business_rules(
        load,
        entries,
        legacy=False,
        rule_seats=[RuleSeat(1, 10, "Lehrer")],
    ) == (
        False,
        [
            "Ein Lehrer erfordert mindestens einen Schüler.",
            "Pro Schüler sind höchstens zwei Lehrer erlaubt.",
        ],
    )


def test_business_rules_preserve_legacy_filler_message():
    from types import SimpleNamespace

    from app.routes.load import validate_load_business_rules

    load = SimpleNamespace(aircraft=SimpleNamespace(seats=2))
    entries = [
        (1, "Schüler", 3000),
        (2, "Auffüller Gast", 3000),
    ]

    assert validate_load_business_rules(load, entries) == (
        False,
        [
            "Auffüller ist nur erlaubt, wenn bereits ein Tandemblock "
            "und/oder ein Schüler/Lehrer-Block im Load vorhanden ist."
        ],
    )


def test_block_color_templates_and_exports_use_the_canonical_palette(load_app):
    from app.routes.load import (
        _INSTRUCTION_EXPORT_COLORS,
        _TANDEM_EXPORT_COLORS,
        _archive_colors_from_css_class,
    )

    app = load_app[0]
    with app.app_context():
        block_css = app.jinja_env.get_template(
            "load/partials/block_colors.css"
        ).render()
        editor_styles = app.jinja_env.get_template(
            "load/partials/editor_styles.html"
        ).render()

    assert ".tandem-seat-10{--tandem-bg:#e9f9e9;--tandem-color:#7acb7a;" in block_css
    assert ".instruction-seat-10{--instr-bg:#fff2df;--instr-color:#e99b44;" in block_css
    assert "--tandem-color:#0d6efd;" in editor_styles
    assert "--instr-color:#e6c463;" in editor_styles
    for color_definition in (
        "--load-feedback-error-border:#B02A37",
        "--load-feedback-error-background:#FDECEC",
        "--load-feedback-warning-border:#E8A5B8",
        "--load-feedback-warning-background:#FDF1F5",
        "--load-feedback-info-border:#5BC0DE",
        "--load-feedback-info-background:#EEF9FD",
    ):
        assert color_definition in editor_styles
    for selector, background, border in (
        (
            ".seat-row.load-rule-error td",
            "var(--load-feedback-error-background)",
            "var(--load-feedback-error-border)",
        ),
        (
            ".seat-row.load-rule-warning td",
            "var(--load-feedback-warning-background)",
            "var(--load-feedback-warning-border)",
        ),
        (
            ".seat-row.load-rule-info td",
            "var(--load-feedback-info-background)",
            "var(--load-feedback-info-border)",
        ),
    ):
        assert selector in editor_styles
        assert background in editor_styles
        assert border in editor_styles
    for frame_rule in (
        "border-top:3px solid var(--load-feedback-error-border)",
        "border-bottom:3px solid var(--load-feedback-error-border)",
        "border-left:8px solid var(--load-feedback-error-border)",
        "border-right:3px solid var(--load-feedback-error-border)",
        "border-top:3px solid var(--load-feedback-warning-border)",
        "border-bottom:3px solid var(--load-feedback-warning-border)",
        "border-left:6px solid var(--load-feedback-warning-border)",
        "border-right:3px solid var(--load-feedback-warning-border)",
        "input.person-input.load-rule-error{\n  border:3px solid var(--load-feedback-error-border)",
        "input.person-input.load-rule-warning{\n  border:3px solid var(--load-feedback-warning-border)",
    ):
        assert frame_rule in editor_styles
    assert _TANDEM_EXPORT_COLORS == {
        1: ("#e8f1ff", "#6aa8ff"),
        2: ("#e9f9e9", "#7acb7a"),
        3: ("#fff7e0", "#e6c463"),
        4: ("#ffece5", "#e6a48c"),
        5: ("#f3e8ff", "#b79ce6"),
        6: ("#e7fbff", "#6fd3e6"),
        7: ("#f0ffe8", "#9ad36f"),
        8: ("#fff0f7", "#e6a1c4"),
        9: ("#f7f7ff", "#9aa8ff"),
        10: ("#fff6e8", "#e6b26f"),
    }
    assert _INSTRUCTION_EXPORT_COLORS == {
        1: ("#fff7e0", "#e6c463"),
        2: ("#fff2c7", "#e0b84e"),
        3: ("#fffbe8", "#d6c86a"),
        4: ("#fff3d9", "#d9a84e"),
        5: ("#fff8cc", "#d1b100"),
        6: ("#f0f6ff", "#6aa8ff"),
        7: ("#eef9f0", "#6fbf8a"),
        8: ("#fdf1f7", "#e6a1c4"),
        9: ("#f6f6f6", "#9aa0a6"),
        10: ("#fef6e8", "#e6b26f"),
    }
    assert _archive_colors_from_css_class("tandem-seat tandem-seat-2") == (
        "#e9f9e9",
        "#7acb7a",
    )


def test_business_rules_delegate_capacity_and_preserve_error_message():
    from types import SimpleNamespace

    from app.routes.load import validate_load_business_rules

    load = SimpleNamespace(aircraft=SimpleNamespace(seats=2))
    entries = [(7, "Verein", 3000), (8, "Verein", 3000)]

    assert validate_load_business_rules(load, entries) == (
        False,
        [
            "Sitz außerhalb der erlaubten Kapazität: 7, 8. "
            "Erlaubt sind maximal 6 Sitze für diesen Load."
        ],
    )
    assert validate_load_business_rules(
        load,
        entries,
        capacity_override=8,
    ) == (True, [])


def test_business_rules_delegate_tandem_counts_and_preserve_messages():
    from types import SimpleNamespace

    from app.routes.load import validate_load_business_rules

    load = SimpleNamespace(aircraft=SimpleNamespace(seats=4))
    cases = [
        (
            [(1, "TD", 3000)],
            [
                "TD/TD-Vereins-Schirm ohne Tandemgast ist nicht erlaubt.",
                "Anzahl TD (1) entspricht nicht Anzahl Tandemgäste (0).",
            ],
        ),
        (
            [(1, "G-TD", 3000), (2, "G-TD", 3000)],
            ["Anzahl TD (0) entspricht nicht Anzahl Tandemgäste (2)."],
        ),
        (
            [(1, "G-TD-Video", 3000), (2, "TD", 3000)],
            ["Für 1 G-TD-Video müssen genau 1 Video-Springer vorhanden sein."],
        ),
        (
            [(1, "Video", 3000)],
            [
                "Status Video ist nur zusammen mit mindestens einem G-TD-Video erlaubt.",
                "Status Video ist nur zusammen mit mindestens einem TD/TD-Vereins-Schirm erlaubt.",
            ],
        ),
    ]

    for entries, expected_errors in cases:
        ok, errors = validate_load_business_rules(load, entries)
        assert not ok
        assert errors == expected_errors


def test_complete_load_validation_reports_aff_quantity_violations():
    cases = [
        (
            [RuleSeat(1, 10, "AFF-Lehrer")],
            "aff_teacher_without_aff_student",
            (),
        ),
        (
            [RuleSeat(1, 10, "Schueler-Aff-1")],
            "aff_teachers_insufficient",
            (("required", "1"), ("actual", "0")),
        ),
        (
            [
                RuleSeat(1, 10, "Schueler-Aff-2"),
                RuleSeat(2, 11, "AFF-Lehrer"),
            ],
            "aff2_missing_teachers",
            (),
        ),
        (
            [
                RuleSeat(1, 10, "Schueler-Aff-1"),
                RuleSeat(2, 11, "AFF-Lehrer"),
                RuleSeat(3, 12, "AFF-Lehrer"),
            ],
            "aff1_extra_teacher",
            (),
        ),
        (
            [
                RuleSeat(1, 10, "Schueler-Aff-2"),
                RuleSeat(2, 11, "AFF-Lehrer"),
                RuleSeat(3, 12, "AFF-Lehrer"),
                RuleSeat(4, 13, "AFF-Lehrer"),
            ],
            "aff_teachers_excess",
            (("required", "2"), ("actual", "3")),
        ),
    ]

    for entries, expected_code, expected_details in cases:
        result = validate_complete_load(entries, 4)
        assert result.state is LoadValidationState.INVALID
        assert tuple((v.code, v.details) for v in result.violations) == (
            (expected_code, expected_details),
        )

    valid_aff1 = validate_complete_load(
        [RuleSeat(1, 10, "Schueler-Aff-1"), RuleSeat(2, 11, "AFF-Lehrer")],
        4,
    )
    valid_aff2 = validate_complete_load(
        [
            RuleSeat(1, 10, "Schueler-Aff-2"),
            RuleSeat(2, 11, "AFF-Lehrer"),
            RuleSeat(3, 12, "AFF-Lehrer"),
        ],
        4,
    )
    assert valid_aff1.violations == ()
    assert valid_aff1.has_aff_instruction_block is True
    assert valid_aff2.violations == ()


def test_business_rules_delegate_aff_quantities_and_preserve_messages():
    from types import SimpleNamespace

    from app.routes.load import validate_load_business_rules

    load = SimpleNamespace(aircraft=SimpleNamespace(seats=4))
    cases = [
        (
            [(1, "AFF-Lehrer", 3000)],
            ["AFF-Lehrer erfordert mindestens einen AFF-Schüler (Schüler-AFF-1/2)."],
        ),
        (
            [(1, "Schueler-Aff-1", 3000)],
            ["Zu wenige AFF-Lehrer: benötigt 1, vorhanden 0."],
        ),
        (
            [(1, "Schueler-Aff-2", 3000), (2, "AFF-Lehrer", 3000)],
            ["Schüler-AFF-2-Lehrer erfordert zwei AFF-Lehrer."],
        ),
        (
            [
                (1, "Schueler-Aff-1", 3000),
                (2, "AFF-Lehrer", 3000),
                (3, "AFF-Lehrer", 3000),
            ],
            ["Schüler-AFF-1-Lehrer erfordert genau einen AFF-Lehrer."],
        ),
        (
            [
                (1, "Schueler-Aff-2", 3000),
                (2, "AFF-Lehrer", 3000),
                (3, "AFF-Lehrer", 3000),
                (4, "AFF-Lehrer", 3000),
            ],
            ["Zu viele AFF-Lehrer: benötigt 2, vorhanden 3."],
        ),
    ]

    for entries, expected_errors in cases:
        ok, errors = validate_load_business_rules(load, entries)
        assert not ok
        assert errors == expected_errors


def test_rule_validation_api_returns_structured_targets(load_app):
    app, _, _ = load_app
    teacher, extra_seat_person = person(is_teacher=True), person()
    load = new_load(load_app, seats=4)
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True

    response = client.post(
        f"/loads/api/{load.id}/rule-validation",
        json={
            "legacy": False,
            "entries": [
                {"seat": 1, "person_id": teacher.id, "status": "Lehrer"},
                {"seat": 9, "person_id": extra_seat_person.id, "status": "Verein"},
            ],
        },
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["state"] == "invalid"
    violations = {item["code"]: item for item in payload["violations"]}
    assert violations["teacher_without_student"] == {
        "code": "teacher_without_student",
        "message": "Ein Lehrer erfordert mindestens einen Schüler.",
        "severity": "ERROR",
        "seat_numbers": [1],
        "person_ids": [teacher.id],
        "block_ids": [f"instruction:1"],
    }
    assert violations["capacity_exceeded"]["seat_numbers"] == [9]
    assert violations["capacity_exceeded"]["person_ids"] == [extra_seat_person.id]


def test_rule_validation_api_rejects_malformed_entries(load_app):
    app, _, _ = load_app
    load = new_load(load_app)
    response = app.test_client().post(
        f"/loads/api/{load.id}/rule-validation",
        json={"entries": [{"seat": "bad", "person_id": 1, "status": "Lehrer"}]},
    )

    assert response.status_code == 400


def test_validator_assigns_visual_targets_for_every_rule_code():
    from app.routes.load import _serialize_load_rule_violations

    cases = [
        ("teacher_without_student", 4, True, [RuleSeat(1, 101, "Lehrer")], (1,)),
        (
            "teacher_student_ratio_exceeded", 4, False,
            [
                RuleSeat(1, 101, "Lehrer"), RuleSeat(2, 102, "Lehrer"),
                RuleSeat(3, 103, "Lehrer"), RuleSeat(4, 104, "Schüler"),
            ],
            (1, 2, 3, 4),
        ),
        (
            "teacher_student_distance_exceeded", 10, True,
            [RuleSeat(1, 101, "Lehrer"), RuleSeat(5, 102, "Schüler")],
            (1,),
        ),
        ("capacity_exceeded", 2, True, [RuleSeat(7, 101, "Verein")], (7,)),
        ("tandem_pilot_without_guest", 4, True, [RuleSeat(1, 101, "TD")], (1,)),
        ("tandem_count_mismatch", 4, True, [RuleSeat(1, 101, "G-TD")], (1,)),
        (
            "tandem_video_count_mismatch", 4, True,
            [RuleSeat(1, 101, "G-TD-Video"), RuleSeat(2, 102, "TD")],
            (1,),
        ),
        ("video_without_video_guest", 4, True, [RuleSeat(1, 101, "Video")], (1,)),
        (
            "video_without_tandem_pilot", 4, True,
            [RuleSeat(1, 101, "G-TD-Video"), RuleSeat(2, 102, "Video")],
            (1, 2),
        ),
        (
            "tandem_people_not_distinct", 4, False,
            [RuleSeat(1, 101, "G-TD"), RuleSeat(2, 101, "TD")],
            (1, 2),
        ),
        (
            "aff_teacher_without_aff_student", 4, True,
            [RuleSeat(1, 101, "AFF-Lehrer")],
            (1,),
        ),
        ("aff2_missing_teachers", 4, True, [RuleSeat(1, 101, "Schueler-Aff-2")], (1,)),
        ("aff_teachers_insufficient", 4, True, [RuleSeat(1, 101, "Schueler-Aff-1")], (1,)),
        (
            "aff1_extra_teacher", 4, True,
            [
                RuleSeat(1, 101, "Schueler-Aff-1"),
                RuleSeat(2, 102, "AFF-Lehrer"), RuleSeat(3, 103, "AFF-Lehrer"),
            ],
            (2, 3),
        ),
        (
            "aff_teachers_excess", 4, True,
            [
                RuleSeat(1, 101, "Schueler-Aff-2"),
                RuleSeat(2, 102, "AFF-Lehrer"), RuleSeat(3, 103, "AFF-Lehrer"),
                RuleSeat(4, 104, "AFF-Lehrer"),
            ],
            (2, 3, 4),
        ),
        (
            "aff_assignment_invalid", 4, False,
            [
                RuleSeat(1, 101, "Schueler-Aff-1"),
                RuleSeat(2, 102, "Schueler-Aff-1"),
                RuleSeat(3, 109, "AFF-Lehrer"), RuleSeat(4, 109, "AFF-Lehrer"),
            ],
            (1, 2, 3, 4),
        ),
        (
            "invalid_filler_status", 4, True,
            [RuleSeat(1, 101, "Auffüller Unerlaubt")],
            (1,),
        ),
        (
            "filler_count_exceeded", 4, True,
            [RuleSeat(1, 101, "Auffüller Gast"), RuleSeat(2, 102, "Auffüller Verein")],
            (1, 2),
        ),
        (
            "filler_on_extra_seat", 2, True,
            [RuleSeat(3, 101, "Auffüller Gast")],
            (3,),
        ),
        (
            "filler_requires_block", 2, True,
            [RuleSeat(1, 101, "Schüler"), RuleSeat(2, 102, "Auffüller Gast")],
            (2,),
        ),
        (
            "filler_not_full_legacy", 3, True,
            [RuleSeat(1, 101, "Schüler"), RuleSeat(2, 102, "Auffüller Gast")],
            (2, 3),
        ),
        (
            "filler_incompatible_legacy", 2, True,
            [
                RuleSeat(1, 101, "Schüler"), RuleSeat(2, 102, "Auffüller Gast"),
                RuleSeat(3, 103, "Gast"),
            ],
            (3,),
        ),
        (
            "filler_not_full_strict", 3, False,
            [RuleSeat(1, 101, "Schüler"), RuleSeat(2, 102, "Auffüller Gast")],
            (2, 3),
        ),
        (
            "filler_incompatible_strict", 3, False,
            [
                RuleSeat(1, 101, "Schüler"), RuleSeat(2, 102, "Auffüller Gast"),
                RuleSeat(3, 103, "Gast"),
            ],
            (3,),
        ),
        (
            "filler_teacher_without_student", 2, False,
            [RuleSeat(1, 101, "Lehrer"), RuleSeat(2, 102, "Auffüller Gast")],
            (1,),
        ),
    ]

    for code, capacity, legacy, entries, expected_seats in cases:
        result = validate_complete_load(entries, capacity, legacy=legacy)
        violation = next(v for v in result.violations if v.code == code)
        serialized = _serialize_load_rule_violations(result)
        serialized_by_code = {item["code"]: item for item in serialized}
        assert violation.seat_numbers == expected_seats, code
        assert violation.person_ids, code
        assert violation.severity == "ERROR", code
        assert serialized_by_code[code]["message"], code
        assert serialized_by_code[code]["seat_numbers"] == list(expected_seats)
        if code in {
            "teacher_without_student", "teacher_student_ratio_exceeded",
            "teacher_student_distance_exceeded", "tandem_pilot_without_guest",
            "tandem_count_mismatch", "tandem_video_count_mismatch",
            "video_without_video_guest", "video_without_tandem_pilot",
            "tandem_people_not_distinct", "aff_teacher_without_aff_student",
            "aff2_missing_teachers", "aff_teachers_insufficient",
            "aff1_extra_teacher", "aff_teachers_excess", "aff_assignment_invalid",
            "filler_count_exceeded", "filler_requires_block",
            "filler_not_full_legacy", "filler_not_full_strict",
            "filler_incompatible_legacy", "filler_incompatible_strict",
            "filler_teacher_without_student",
        }:
            assert violation.block_ids


def test_tandem_assigns_distinct_people_with_alternative_matching():
    entries = [
        RuleSeat(1, 1, "G-TD-Video"), RuleSeat(2, 2, "TD"),
        RuleSeat(3, 2, "Video"), RuleSeat(4, 3, "TD"),
        RuleSeat(5, 4, "G-TD"),
    ]
    assert match_tandem_blocks(entries) == [(1, 4, 3), (5, 2)]


def test_display_uses_same_alternative_tandem_assignment():
    from types import SimpleNamespace
    from app.services.tandem_block_service import build_tandem_blocks

    definitions = [(1, 1, "G-TD-Video"), (2, 2, "TD"), (3, 2, "Video"),
                   (4, 3, "TD"), (5, 4, "G-TD")]
    entries = [
        SimpleNamespace(id=seat, seat=seat, person_id=pid, status_code=status)
        for seat, pid, status in definitions
    ]
    blocks = build_tandem_blocks(SimpleNamespace(entries=entries))
    assert {tuple(sorted(entry.seat for entry in b["entries"]))
            for b in blocks if b["type"] == "block"} == {(1, 3, 4), (2, 5)}


def test_aff_blocks_use_exact_student_levels_and_distinct_seats():
    entries = [
        RuleSeat(1, 1, "Schueler-AFF-2"), RuleSeat(2, 2, "AFF-Lehrer"),
        RuleSeat(3, 3, "Schueler-AFF-1"), RuleSeat(4, 4, "AFF-Lehrer"),
        RuleSeat(5, 5, "AFF-Lehrer"), RuleSeat(6, 6, "Lehrer"),
    ]
    blocks = assign_aff_blocks(entries)
    assert blocks is not None
    assert [tuple(entry.seat for entry in block) for block in blocks] == [(1, 2, 4), (3, 5)]


def test_aff_teacher_cannot_be_assigned_to_multiple_students():
    entries = [
        RuleSeat(1, 1, "Schueler-Aff-1"), RuleSeat(2, 9, "AFF-Lehrer"),
        RuleSeat(3, 2, "Schueler-Aff-1"), RuleSeat(4, 9, "AFF-Lehrer"),
    ]
    assert assign_aff_blocks(entries, complete=True) is None


def test_instruction_blocks_choose_first_seat_on_nearest_teacher_tie():
    entries = [
        RuleSeat(1, 1, "Lehrer"),
        RuleSeat(3, 3, "Schüler"),
        RuleSeat(5, 5, "Lehrer"),
    ]

    assignment = assign_instruction_blocks(entries)

    assert [
        tuple(entry.seat for entry in block)
        for block in assignment.blocks
    ] == [(1, 3), (5, 3)]
    assert assignment.secondary_students == (entries[1],)


def test_instruction_blocks_reassign_orphan_without_emptying_primary_teacher():
    entries = [
        RuleSeat(1, 1, "Schüler"),
        RuleSeat(2, 2, "Lehrer"),
        RuleSeat(3, 3, "Schüler"),
        RuleSeat(4, 4, "Lehrer"),
    ]

    assignment = assign_instruction_blocks(entries)

    assert [
        tuple(entry.seat for entry in block)
        for block in assignment.blocks
    ] == [(2, 1), (4, 3)]
    assert assignment.secondary_students == ()


def test_instruction_blocks_limit_secondary_teachers_and_exclude_same_person():
    entries = [
        RuleSeat(1, 1, "Lehrer"),
        RuleSeat(5, 5, "Schüler"),
        RuleSeat(9, 9, "Lehrer"),
        RuleSeat(10, 10, "Lehrer"),
    ]

    assignment = assign_instruction_blocks(entries)

    assert [
        tuple(entry.seat for entry in block)
        for block in assignment.blocks
    ] == [(1, 5), (9, 5)]
    assert assignment.secondary_students == (entries[1],)
    assert assign_instruction_blocks([
        RuleSeat(1, 7, "Lehrer"),
        RuleSeat(2, 7, "Schüler"),
    ]).blocks == ()


def test_instruction_blocks_keep_null_person_identity_behavior():
    assignment = assign_instruction_blocks([
        RuleSeat(1, None, "Lehrer"),
        RuleSeat(2, 5, "Schüler"),
    ])
    same_unknown_person = assign_instruction_blocks([
        RuleSeat(1, None, "Lehrer"),
        RuleSeat(2, None, "Schüler"),
    ])

    assert [tuple(entry.seat for entry in block) for block in assignment.blocks] == [(1, 2)]
    assert same_unknown_person.blocks == ()


def test_instruction_service_preserves_warning_colors_and_singles():
    from types import SimpleNamespace
    from app.services.tandem_block_service import build_tandem_blocks

    entries = [
        SimpleNamespace(id=1, seat=1, person_id=1, status_code="Lehrer"),
        SimpleNamespace(id=5, seat=5, person_id=5, status_code="Schüler"),
        SimpleNamespace(id=7, seat=7, person_id=7, status_code="Gast"),
        SimpleNamespace(id=9, seat=9, person_id=9, status_code="Lehrer"),
    ]

    blocks = build_tandem_blocks(SimpleNamespace(entries=entries))

    assert [
        (
            block["block_type"],
            block["color_index"],
            tuple(entry.seat for entry in block["entries"]),
            block["warnings"],
        )
        for block in blocks if block["type"] == "block"
    ] == [
        ("instruction", 1, (1, 5), ["Achtung, zwei Lehrer für einen Schüler!"]),
        ("instruction", 2, (5, 9), ["Achtung, zwei Lehrer für einen Schüler!"]),
    ]
    assert [(block["entry_id"], block["type"]) for block in blocks if block["type"] == "single"] == [(7, "single")]


def test_aff_two_teachers_must_be_distinct_people():
    entries = [RuleSeat(1, 1, "Schueler-Aff-2"), RuleSeat(2, 9, "AFF-Lehrer"),
               RuleSeat(3, 9, "AFF-Lehrer")]
    assert assign_aff_blocks(entries, complete=True) is None


def test_aff_display_does_not_mix_normal_teachers_and_students():
    from types import SimpleNamespace
    from app.services.tandem_block_service import build_tandem_blocks

    definitions = [(1, "Schueler-Aff-2"), (2, "Lehrer"), (3, "AFF-Lehrer"),
                   (4, "Schüler"), (5, "AFF-Lehrer")]
    entries = [
        SimpleNamespace(id=seat, seat=seat, person_id=seat, status_code=status)
        for seat, status in definitions
    ]
    blocks = build_tandem_blocks(SimpleNamespace(entries=entries))
    assert {tuple(sorted(entry.seat for entry in b["entries"]))
            for b in blocks if b["type"] == "block"} == {(1, 3, 5), (2, 4)}


def test_tandem_rejects_duplicate_people_within_a_block():
    assert match_tandem_blocks([RuleSeat(1, 1, "G-TD"), RuleSeat(2, 1, "TD")]) is None
    assert match_tandem_blocks([
        RuleSeat(1, 1, "G-TD-Video"), RuleSeat(2, 2, "TD"),
        RuleSeat(3, 2, "Video"),
    ]) is None


def test_tandem_allows_same_person_in_different_blocks():
    entries = [
        RuleSeat(1, 1, "G-TD"), RuleSeat(2, 2, "TD"),
        RuleSeat(3, 1, "G-TD"), RuleSeat(4, 3, "TD"),
    ]
    assert match_tandem_blocks(entries) == [(1, 2), (3, 4)]


def test_filler_accepts_extra_seat_with_students_and_passengers():
    entries = [
        RuleSeat(1, 1, "Schüler"), RuleSeat(2, 2, "Mitflieger"),
        RuleSeat(3, 3, "Auffüller Gast"),
    ]
    assert validate_complete_load(entries, 2, legacy=False).violations == ()


def test_filler_rejects_free_regular_seat_and_independent_jumpers():
    filler = RuleSeat(3, 3, "Auffüller Gast")
    not_full = validate_complete_load(
        [RuleSeat(1, 1, "Schüler"), filler], 2, legacy=False
    )
    independent_jumpers = validate_complete_load(
        [RuleSeat(1, 1, "Verein"), RuleSeat(2, 2, "Mitflieger"), filler],
        2,
        legacy=False,
    )
    guest_with_filler = validate_complete_load(
        [RuleSeat(1, 1, "Gast"), RuleSeat(2, 2, "Schüler"), filler],
        2,
        legacy=False,
    )

    assert tuple(v.code for v in not_full.violations) == ("filler_not_full_strict",)
    assert tuple(v.code for v in independent_jumpers.violations) == (
        "filler_incompatible_strict",
    )
    assert tuple(v.code for v in guest_with_filler.violations) == (
        "filler_incompatible_strict",
    )


def test_filler_preserves_strict_teacher_without_student_messages():
    from types import SimpleNamespace

    from app.routes.load import validate_load_business_rules

    load = SimpleNamespace(aircraft=SimpleNamespace(seats=2))
    entries = [(1, "Lehrer", 3000), (2, "Auffüller Gast", 3000)]
    rule_seats = [
        RuleSeat(1, 1, "Lehrer"),
        RuleSeat(2, 2, "Auffüller Gast"),
    ]

    ok, errors = validate_load_business_rules(
        load, entries, legacy=False, rule_seats=rule_seats
    )

    assert not ok
    assert errors == [
        "Ein Lehrer erfordert mindestens einen Schüler.",
        "Pro Schüler sind höchstens zwei Lehrer erlaubt.",
        "Auffüller erfordert für jeden Lehrer einen Schüler.",
    ]


def test_extra_seat_filler_is_saved_and_completed(load_app):
    teacher = person(is_teacher=True)
    student = person(is_student=True)
    filler = person()
    load = new_load(load_app, seats=2)
    saved, status, flashes, _ = save_and_complete(load_app, load, [
        (1, teacher, "Lehrer", 3000), (2, student, "Schüler", 3000),
        (3, filler, "Auffüller Gast", 3000),
    ], student_confirm=(2,))
    assert len(saved) == 3 and status == "completed", flashes


def test_changed_legacy_tandem_must_satisfy_new_rules(load_app):
    from app import db
    from app.models.load_entry import LoadEntry

    guest = person(is_tandem_guest=True)
    pilot = person(is_tandemmaster=True, is_video=True)
    load = new_load(load_app)
    for seat, p, status in [(1, guest, "G-TD-Video"), (2, pilot, "TD"), (3, pilot, "Video")]:
        db.session.add(LoadEntry(load_id=load.id, seat=seat, person_id=p.id,
                                 status_code=status, height_m=3000))
    db.session.commit()
    saved, status, flashes, _ = save_and_complete(load_app, load, [
        (1, guest, "G-TD-Video", 3000), (2, pilot, "TD", 3000),
        (3, pilot, "Video", 3000),
    ], load_height=4000)
    assert len(saved) == 3 and status == "completed"
    assert any("unterschiedliche Personen" in message for _, message in flashes)


def test_instruction_block_recognized_despite_duplicate_person():
    from types import SimpleNamespace
    from app.services.tandem_block_service import build_tandem_blocks

    entries = [
        SimpleNamespace(id=1, seat=1, person_id=1, status_code="Schüler"),
        SimpleNamespace(id=2, seat=2, person_id=1, status_code="Schüler"),
        SimpleNamespace(id=7, seat=7, person_id=4, status_code="Lehrer"),
    ]
    blocks = build_tandem_blocks(SimpleNamespace(entries=entries))
    instr = [tuple(sorted(e.seat for e in b["entries"])) for b in blocks
             if b["type"] == "block" and b["block_type"] == "instruction"]
    # Mehrfachbelegung derselben Person darf die Blockerkennung nicht verhindern.
    assert (1, 2, 7) in instr
    assert any(b["css_class"].startswith("instruction-seat") for b in blocks
               if b["type"] == "block" and 7 in b["entry_ids"])
