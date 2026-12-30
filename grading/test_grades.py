import grades as policy
import pandas as pd
import pytest
from grades import (
    apply_late_policy,
    attendance_percent,
    categorize,
    combine_test_versions,
    final_grades,
    homework_percent,
    lab_exercise_percent,
    scores_by_assignment,
    weighted_tests_percent,
)


def scores_frame(rows: list[tuple]) -> pd.DataFrame:
    """Rows of (uni, assignment, score, max_points[, days_late])."""

    records = []
    for i, row in enumerate(rows):
        uni, assignment, score, max_points, *rest = row
        days_late = rest[0] if rest else 0
        records.append(
            {
                "uni": uni,
                "assignment": assignment,
                "score": score,
                "max_points": max_points,
                "lateness": pd.Timedelta(days=days_late),
                "due": pd.Timestamp("2026-09-01") + pd.Timedelta(days=i),
            }
        )
    return pd.DataFrame(records)


@pytest.mark.parametrize(
    "name,category",
    [
        ("HW1A", "homework"),
        ("Homework 1 Part 2", "homework"),
        ("Project 3", "homework"),
        ("Lab 1", "lab"),
        ("Lab4", "lab"),
        ("Test 1", "Test 1"),
        ("Midterm", "Test 2"),
        ("End-of-Term Test (Secure Browser)", "Test 3"),
        ("End-of-term test", "Test 3"),
        ("Computing in Econ Project 1", None),
        ("Biology Lab 2", None),
        ("[NLP for Digital Humanities] Problem Set 1", None),
        ("Week 8 Reading", None),
        ("Proctorio Practice Quiz (Test Run) (Secure Browser)", None),
    ],
)
def test_categorize(name: str, category: str | None):
    assert categorize(name) == category


def test_homework_parts_combine_then_assignments_count_equally():
    scores = scores_frame(
        [
            ("a", "Homework 1 Part 1", 25, 25),
            ("a", "Homework 1 Part 2", 0, 75),
            ("a", "Project 1", 50, 100),
        ]
    )
    # Homework 1 is 25/100, Project 1 is 50/100, averaged equally
    assert homework_percent(scores)["a"] == pytest.approx(37.5)


def test_homework_missing_score_is_zero():
    scores = scores_frame([("a", "HW1", None, 10), ("a", "HW2", 10, 10)])
    assert homework_percent(scores)["a"] == pytest.approx(50)


def test_homework_ignores_assignments_worth_nothing():
    scores = scores_frame([("a", "Homework 3", 0, 0), ("a", "HW2", 10, 10)])
    assert homework_percent(scores)["a"] == pytest.approx(100)


def test_tests_weighted_equally_by_default():
    scores = scores_frame(
        [
            ("a", "Test 1", 90, 100),
            ("a", "Test 2", 60, 100),
            ("a", "End-of-term test", 60, 100),
        ]
    )
    assert weighted_tests_percent(scores)["a"] == pytest.approx(70)


def test_tests_reweighted_when_later_tests_both_beat_the_first():
    scores = scores_frame(
        [
            ("a", "Test 1", 40, 100),
            ("a", "Test 2", 80, 100),
            ("a", "End-of-term test", 100, 100),
        ]
    )
    # (10 * 40 + 25 * 80 + 25 * 100) / 60
    assert weighted_tests_percent(scores)["a"] == pytest.approx(81.6667, abs=0.001)


def test_tests_not_reweighted_when_only_one_later_test_beats_the_first():
    scores = scores_frame(
        [
            ("a", "Test 1", 40, 100),
            ("a", "Test 2", 30, 100),
            ("a", "End-of-term test", 100, 100),
        ]
    )
    assert weighted_tests_percent(scores)["a"] == pytest.approx(170 / 3)


def test_tests_compare_percentages_not_points():
    scores = scores_frame(
        [
            ("a", "Test 1", 25, 50),
            ("a", "Test 2", 30, 100),
            ("a", "End-of-term test", 30, 100),
        ]
    )
    assert weighted_tests_percent(scores)["a"] == pytest.approx((50 + 30 + 30) / 3)


def test_missing_test_raises():
    scores = scores_frame([("a", "Test 1", 25, 50), ("a", "Test 2", 30, 100)])
    with pytest.raises(ValueError, match="Test 3"):
        weighted_tests_percent(scores)


def test_two_lowest_labs_dropped():
    labs = [("a", f"Lab {n}", 2, 2) for n in range(1, 11)]
    labs += [("a", "Lab 11", 0, 2), ("a", "Lab 12", None, 2)]
    assert lab_exercise_percent(scores_frame(labs))["a"] == pytest.approx(100)


def test_lab_scores_partial():
    labs = [("a", f"Lab {n}", 1, 2) for n in range(1, 13)]
    assert lab_exercise_percent(scores_frame(labs))["a"] == pytest.approx(50)


def test_attendance_capped():
    attended = pd.Series({"a": 12, "b": 10, "c": 5})
    assert attendance_percent(attended).to_dict() == {"a": 100, "b": 100, "c": 50}


def test_late_policy_allows_grace_days():
    scores = scores_frame([("a", "HW1", 10, 10, 1.5), ("a", "HW2", 10, 10, 3)])
    adjusted, rejected = apply_late_policy(scores)
    assert adjusted["score"].tolist() == [10, 10]
    assert rejected.empty


def test_late_policy_rejects_more_than_four_days_on_one_assignment():
    scores = scores_frame([("a", "HW1", 10, 10, 4.01)])
    adjusted, rejected = apply_late_policy(scores)
    assert adjusted["score"].tolist() == [0]
    assert rejected["assignment"].tolist() == ["HW1"]
    assert rejected["days_late"].tolist() == [5]


def test_late_policy_rejects_once_grace_days_run_out():
    scores = scores_frame(
        [
            ("a", "HW1", 10, 10, 4),
            ("a", "HW2", 10, 10, 3.5),  # rounds up to 4, leaving 1
            ("a", "HW3", 10, 10, 2),  # not enough left
            ("a", "Project 1", 10, 10, 0.01),  # uses the last day
        ]
    )
    adjusted, rejected = apply_late_policy(scores)
    assert adjusted["score"].tolist() == [10, 10, 0, 10]
    assert rejected["assignment"].tolist() == ["HW3"]


def test_late_policy_rejects_late_labs_without_using_grace_days():
    scores = scores_frame([("a", "Lab 1", 2, 2, 0.01), ("a", "HW1", 10, 10, 4), ("a", "HW2", 10, 10, 4), ("a", "HW3", 10, 10, 1)])
    adjusted, rejected = apply_late_policy(scores)
    assert adjusted["score"].tolist() == [0, 10, 10, 10]
    assert rejected["assignment"].tolist() == ["Lab 1"]


def test_late_policy_ignores_tests():
    scores = scores_frame([("a", "Test 1", 90, 100, 20)])
    adjusted, rejected = apply_late_policy(scores)
    assert adjusted["score"].tolist() == [90]
    assert rejected.empty


def test_late_policy_tracks_students_separately():
    scores = scores_frame([("a", "HW1", 10, 10, 4), ("b", "HW1", 10, 10, 5)])
    adjusted, rejected = apply_late_policy(scores)
    assert adjusted["score"].tolist() == [10, 0]
    assert rejected["uni"].tolist() == ["b"]


def test_final_grades():
    rows = [
        ("a", "HW1", 10, 10),
        ("a", "Test 1", 100, 100),
        ("a", "Test 2", 100, 100),
        ("a", "Test 3", 100, 100),
        ("b", "HW1", 5, 10),
        ("b", "Test 1", 50, 100),
        ("b", "Test 2", 50, 100),
        ("b", "Test 3", 50, 100),
    ]
    rows += [(uni, f"Lab {n}", 2, 2) for uni in "ab" for n in range(1, 13)]
    attended = pd.Series({"a": 10, "b": 5})

    grades = final_grades(scores_frame(rows), attended)

    assert grades.loc["a", "Final Grade"] == pytest.approx(100)
    # 20 * 0.5 + 60 * 0.5 + 10 * 1 + 10 * 0.5
    assert grades.loc["b", "Final Grade"] == pytest.approx(55)
    assert list(grades.columns) == ["Homework", "Tests", "Lab exercises", "Lab attendance", "Final Grade"]


def test_final_grades_missing_attendance_is_zero():
    rows = [("a", "HW1", 10, 10)] + [("a", f"Test {n}", 100, 100) for n in (1, 2, 3)]
    grades = final_grades(scores_frame(rows), pd.Series(dtype=float))
    assert grades.loc["a", "Lab attendance"] == 0
    # homework and tests only
    assert grades.loc["a", "Final Grade"] == pytest.approx(80)


def test_weights_add_up():
    assert policy.HOMEWORK_WEIGHT + policy.TEST_WEIGHT + policy.LAB_EXERCISE_WEIGHT + policy.LAB_ATTENDANCE_WEIGHT == 100
    assert sum(policy.EQUAL_TEST_WEIGHTS) == policy.TEST_WEIGHT
    assert sum(policy.REWEIGHTED_TEST_WEIGHTS) == policy.TEST_WEIGHT
    assert len(policy.EQUAL_TEST_WEIGHTS) == len(policy.REWEIGHTED_TEST_WEIGHTS) == len(policy.TEST_NAMES)


def test_combine_test_versions():
    scores = scores_frame(
        [
            ("a", "Test 1 Form A", None, 25),
            ("a", "Test 1 Form B", 20, 25),
            ("b", "Test 1 Form A", None, 25),
            ("b", "Test 1 Form B", None, 25),
            ("b", "HW1", None, 10),
        ]
    )

    combined = combine_test_versions(scores)

    assert combined[["uni", "assignment"]].values.tolist() == [["a", "Test 1"], ["b", "Test 1"], ["b", "HW1"]]
    # b didn't take any version, which still counts as a missing score
    assert combined["score"].isna().tolist() == [False, True, True]


def test_late_policy_charges_a_multi_part_homework_once():
    scores = scores_frame([("a", "HW1A", 10, 10, 4), ("a", "HW1B", 10, 10, 3), ("a", "HW2", 10, 10, 4), ("a", "HW3", 10, 10, 1)])
    adjusted, rejected = apply_late_policy(scores)
    assert adjusted["score"].tolist() == [10, 10, 10, 10]
    assert rejected.empty


def test_tests_tie_is_not_an_improvement():
    # both 88%, but 17.6 / 20 * 100 is slightly more in floating point
    scores = scores_frame([("a", "Test 1", 22, 25), ("a", "Test 2", 17.6, 20), ("a", "Test 3", 100, 100)])
    assert weighted_tests_percent(scores)["a"] == pytest.approx((88 + 88 + 100) / 3)


def test_scores_by_assignment():
    scores = scores_frame(
        [
            ("b", "Lab 10", 2, 2),
            ("b", "Lab 2", None, 2),
            ("b", "Test 1", 20, 25),
            ("b", "Project 1", 90, 100),
            ("b", "HW 3", 80, 100),
            ("b", "Homework 1 Part 2", 70, 75),
            ("a", "Lab 10", 0, 2),
        ]
    )

    table = scores_by_assignment(scores, pd.Series({"a": 3, "b": 12, "dropped": 1}))

    assert table.index.tolist() == ["a", "b"]
    assert table.columns.tolist() == [
        "Homework 1 Part 2 (out of 75)",
        "HW 3 (out of 100)",
        "Project 1 (out of 100)",
        "Test 1 (out of 25)",
        "Lab 2 (out of 2)",
        "Lab 10 (out of 2)",
        "Labs attended",
    ]
    assert table["Lab 10 (out of 2)"].tolist() == [0, 2]
    # not submitted, as opposed to a zero
    assert table["Lab 2 (out of 2)"].isna().all()
    assert table["Labs attended"].tolist() == [3, 12]
