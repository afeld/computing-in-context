import pandas as pd
from checks import Findings, check_attendance, check_grades, check_roster, check_scores, check_source_coverage
from grades import combine_test_versions


def scores_frame(rows: list[tuple]) -> pd.DataFrame:
    """Rows of (uni, assignment, score, max_points)."""

    return pd.DataFrame(
        [
            {"uni": uni, "assignment": name, "score": score, "max_points": max_points, "lateness": pd.Timedelta(0), "due": pd.NaT}
            for uni, name, score, max_points in rows
        ]
    )


def complete_scores(unis: list[str]) -> list[tuple]:
    """Rows covering every category, so only the problem under test is reported."""

    rows = []
    for uni in unis:
        rows += [(uni, "HW1", 10, 10), (uni, "Test 1", 90, 100), (uni, "Test 2", 90, 100), (uni, "Test 3", 90, 100)]
        rows += [(uni, f"Lab {n}", 2, 2) for n in range(1, 13)]
    return rows


def test_findings_combine():
    combined = Findings(errors=["a"]) + Findings(warnings=["b"])
    assert combined == Findings(errors=["a"], warnings=["b"])


def test_roster_ok():
    assert check_roster(["abc1234", "de56"]) == Findings()


def test_roster_empty():
    assert check_roster([]).errors == ["The SIPA course has no students."]


def test_roster_problems():
    findings = check_roster(["abc1234", "abc1234", "", "Not A UNI"])
    assert findings.errors == ["Students without a UNI in CourseWorks: 1", "UNIs listed more than once in CourseWorks: abc1234"]
    assert findings.warnings == ["Doesn't look like a UNI: Not A UNI"]


def test_scores_ok():
    assert check_scores(scores_frame(complete_scores(["a", "b"]))) == Findings()


def test_scores_duplicate():
    rows = complete_scores(["a"]) + [("a", "HW1", 5, 10)]
    assert check_scores(scores_frame(rows)).errors == ["More than one score for: a on HW1"]


def test_scores_negative():
    rows = complete_scores(["a"]) + [("a", "HW2", -1, 10)]
    assert check_scores(scores_frame(rows)).errors == ["Negative scores: a on HW2"]


def test_scores_worth_nothing():
    rows = complete_scores(["a"]) + [("a", "Homework 3", None, 0)]
    assert check_scores(scores_frame(rows)).errors == ["Worth zero or no points, so they can't count: Homework 3"]


def test_scores_on_two_versions_of_a_test():
    rows = complete_scores(["a"]) + [("a", "Test 2 Form B", 80, 100)]
    assert check_scores(combine_test_versions(scores_frame(rows))).errors == ["More than one score for: a on Test 2"]


def test_scores_missing_test():
    rows = [row for row in complete_scores(["a"]) if row[1] != "Test 1"]
    assert check_scores(scores_frame(rows)).errors == [
        "No assignment counts as Test 1. Check CATEGORY_PATTERNS in grades.py against the assignment names."
    ]


def test_scores_warnings():
    rows = [row for row in complete_scores(["a", "b"]) if row[1] != "Lab 12"]
    rows += [("a", "HW2", 11, 10), ("b", "HW2", 10, 10), ("a", "Project 2", None, 100), ("b", "Project 2", None, 100)]

    assert check_scores(scores_frame(rows)).warnings == [
        "Expected 12 labs, found 11. The 2 lowest get dropped either way.",
        "Scores above the maximum (extra credit?): a on HW2",
        "No scores for anyone, so everyone gets zero (not graded or posted yet?): Project 2",
    ]


def test_source_coverage():
    first_half = scores_frame([("a", "HW1", 10, 10)])
    assert check_source_coverage(first_half, {"a", "b"}, "the first-half Gradescope export").warnings == [
        "Students missing from the first-half Gradescope export: b"
    ]


def test_attendance_ok():
    assert check_attendance(pd.Series({"a": 10, "b": 3}), {"a", "b"}) == Findings()


def test_attendance_empty():
    assert check_attendance(pd.Series(dtype=int), {"a"}).errors == ["The attendance CSVs have no students."]


def test_attendance_mismatches():
    findings = check_attendance(pd.Series({"a": 10, "typo1": 4}), {"a", "b"})
    assert findings.warnings == [
        "Students with no attendance record (counted as zero): b",
        "In the attendance sheet but not the SIPA course (typo, or dropped?): typo1",
    ]


def test_grades_ok():
    grades = pd.DataFrame({"Homework": [100.0, 50.0], "Final Grade": [100.0, 50.0]}, index=["a", "b"])
    assert check_grades(grades, {"a", "b"}) == Findings()


def test_grades_errors():
    grades = pd.DataFrame({"Homework": [float("nan"), -5.0, 50.0], "Final Grade": [101.0, 50.0, 50.0]}, index=["a", "b", "extra"])
    assert check_grades(grades, {"a", "b", "c"}).errors == [
        "Missing values in the grades for: a",
        "Negative grades for: b",
        "Final Grade above 100 for: a",
        "No grade for: c",
        "Grades for students not in the SIPA course: extra",
    ]


def test_grades_above_100_in_a_category():
    grades = pd.DataFrame({"Homework": [101.0], "Final Grade": [90.0]}, index=["a"])
    assert check_grades(grades, {"a"}).warnings == ["Category grades above 100 (extra credit?) for: a"]


def test_scores_student_without_a_record():
    rows = [row for row in complete_scores(["a", "b"]) if row[:2] != ("b", "Lab 3")]
    [warning] = check_scores(scores_frame(rows)).warnings
    assert warning.startswith("No record of an assignment")
    assert warning.endswith("b on Lab 3")


def test_scores_without_submission_times():
    scores = scores_frame(complete_scores(["a"]))
    scores.loc[scores["assignment"].isin(["Lab 3", "Test 1"]), "lateness"] = pd.NaT
    # tests don't have a late policy
    assert check_scores(scores).warnings == ["No submission times, so late work can't be caught (pass --first-half-csv and --lateness-csv): Lab 3"]
