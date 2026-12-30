import pandas as pd
from checks import Findings, check_against_courseworks, check_attendance, check_grades, check_roster, check_scores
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
        rows += [(uni, name, 10, 10) for name in ["HW1", "HW2", "HW3", "Project 1", "Project 2", "Project 3"]]
        rows += [(uni, "Test 1", 90, 100), (uni, "Test 2", 90, 100), (uni, "Test 3", 90, 100)]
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
    assert check_scores(scores_frame(complete_scores(["a", "b"])), {"a", "b"}) == Findings()


def test_scores_duplicate():
    rows = complete_scores(["a"]) + [("a", "HW1", 5, 10)]
    assert check_scores(scores_frame(rows), {"a"}).errors == ["More than one score for: a on HW1"]


def test_scores_negative():
    rows = [row for row in complete_scores(["a"]) if row[1] != "HW2"] + [("a", "HW2", -1, 10)]
    assert check_scores(scores_frame(rows), {"a"}).errors == ["Negative scores: a on HW2"]


def test_scores_worth_nothing():
    rows = [row for row in complete_scores(["a"]) if row[1] != "HW3"] + [("a", "Homework 3", 0, 0)]
    assert check_scores(scores_frame(rows), {"a"}).errors == ["Worth zero or no points, so they can't count: Homework 3"]


def test_scores_on_two_versions_of_a_test():
    rows = complete_scores(["a"]) + [("a", "Test 2 Form B", 80, 100)]
    assert check_scores(combine_test_versions(scores_frame(rows)), {"a"}).errors == ["More than one score for: a on Test 2"]


def test_scores_missing_test():
    rows = [row for row in complete_scores(["a"]) if row[1] != "Test 1"]
    assert check_scores(scores_frame(rows), {"a"}).errors == [
        "No assignment counts as Test 1. Check CATEGORY_PATTERNS in grades.py against the assignment names."
    ]


def test_scores_above_the_maximum():
    rows = [row for row in complete_scores(["a"]) if row[1] != "HW2"] + [("a", "HW2", 11, 10)]
    assert check_scores(scores_frame(rows), {"a"}) == Findings(warnings=["Scores above the maximum (extra credit?): a on HW2"])


def test_scores_missing_assignments():
    rows = [row for row in complete_scores(["a"]) if row[1] not in ("Lab 12", "Project 3")]
    assert check_scores(scores_frame(rows), {"a"}).errors == [
        "Expected 12 labs, found 11: Lab 1, Lab 10, Lab 11, Lab 2, Lab 3, Lab 4, Lab 5, Lab 6, Lab 7, Lab 8, Lab 9",
        "Expected 6 homeworks and projects, found 5: HW1, HW2, HW3, Project 1, Project 2",
    ]


def test_scores_homework_parts_count_as_one():
    rows = [row for row in complete_scores(["a"]) if row[1] != "HW1"] + [("a", "HW1A", 5, 5), ("a", "HW1B", 5, 5)]
    assert check_scores(scores_frame(rows), {"a"}) == Findings()


def test_scores_not_submitted_is_allowed():
    scores = scores_frame(complete_scores(["a", "b"]))
    scores.loc[(scores["uni"] == "b") & (scores["assignment"] == "Lab 3"), ["score", "lateness"]] = None
    assert check_scores(scores, {"a", "b"}) == Findings()


def test_scores_submitted_but_not_graded():
    rows = [row for row in complete_scores(["a", "b"]) if row[:2] != ("b", "Project 2")] + [("b", "Project 2", None, 100)]
    assert check_scores(scores_frame(rows), {"a", "b"}).errors == ["Submitted but not graded on Project 2: b"]


def test_scores_missing_for_everyone():
    rows = [row for row in complete_scores(["a", "b"]) if row[1] != "Project 2"]
    rows += [("a", "Project 2", None, 100), ("b", "Project 2", None, 100)]
    assert check_scores(scores_frame(rows), {"a", "b"}).errors == ["No scores for anyone (not graded yet?): Project 2"]


def test_scores_no_record():
    rows = [row for row in complete_scores(["a", "b"]) if row[:2] != ("b", "Lab 3")]
    assert check_scores(scores_frame(rows), {"a", "b"}).errors == ["No record of Lab 3 (missing from the data?) for: b"]


def test_scores_student_missing_entirely():
    errors = check_scores(scores_frame(complete_scores(["a"])), {"a", "b"}).errors
    assert len(errors) == 6 + 3 + 12
    assert "No record of HW1 (missing from the data?) for: b" in errors


def courseworks_frame(rows: list[tuple], excused: bool = False) -> pd.DataFrame:
    return scores_frame(rows).assign(excused=excused)


def test_courseworks_matches():
    gradescope = scores_frame([("a", "Lab 8", 2, 2), ("b", "Lab 8", None, 2)])
    # zero is the same as not submitting
    courseworks = courseworks_frame([("a", "Lab 8", 2, 2), ("b", "Lab 8", 0, 2), ("a", "Test 3", 90, 100)])
    assert check_against_courseworks(gradescope, courseworks) == Findings()


def test_courseworks_different_scores():
    gradescope = scores_frame([("a", "Project 1", 85, 100), ("b", "Project 1", None, 100)])
    courseworks = courseworks_frame([("a", "Project 1", 80, 100), ("b", "Project 1", 70, 100)])
    assert check_against_courseworks(gradescope, courseworks).errors == [
        "Different scores in Gradescope and CourseWorks (old export, or needs reposting?): a on Project 1 (85 vs. 80), b on Project 1 (none vs. 70)"
    ]


def test_courseworks_not_posted():
    gradescope = scores_frame([("a", "Project 2", 90, 100), ("b", "Project 2", 80, 100), ("a", "HW1", 9, 10), ("b", "HW1", 8, 10)])
    courseworks = courseworks_frame([("a", "Project 2", 90, 100), ("b", "Project 2", None, 100)])
    findings = check_against_courseworks(gradescope, courseworks)
    assert findings.errors == []
    assert findings.warnings == ["Not posted to CourseWorks, so students can't see them there and they weren't compared: HW1, Project 2 (only b)"]


def test_courseworks_excused():
    courseworks = courseworks_frame([("a", "Lab 8", None, 2)], excused=True)
    assert check_against_courseworks(scores_frame([("a", "Lab 8", None, 2)]), courseworks).errors == [
        "Excused in CourseWorks, which Gradescope doesn't know about: a on Lab 8"
    ]


def test_attendance_ok():
    assert check_attendance(pd.Series({"a": 10, "b": 3}), {"a", "b"}) == Findings()


def test_attendance_empty():
    assert check_attendance(pd.Series(dtype=int), {"a"}).errors == ["The attendance CSVs have no students."]


def test_attendance_mismatches():
    findings = check_attendance(pd.Series({"a": 10, "typo1": 4}), {"a", "b"})
    assert findings.errors == ["Students with no attendance record: b"]
    assert findings.warnings == ["In the attendance sheet but not the SIPA course (typo, or dropped?): typo1"]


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
