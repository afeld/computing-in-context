from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cli
import pandas as pd
import pytest
from click.testing import CliRunner


def assignment(id: int, name: str, points: float | None) -> SimpleNamespace:
    return SimpleNamespace(id=id, name=name, points_possible=points, published=True, due_at=None)


def submission(assignment_id: int, score: float) -> SimpleNamespace:
    return SimpleNamespace(user_id=1, assignment_id=assignment_id, score=score, submitted_at=None, seconds_late=0, excused=False)


class FakeCourse:
    def __init__(self, assignments: list[SimpleNamespace], scores: dict[int, float]):
        self.assignments = assignments
        self.scores = scores

    def get_users(self, **kwargs):
        return [SimpleNamespace(id=1, login_id="abc1234")]

    def get_assignments(self):
        return self.assignments

    def get_multiple_submissions(self, **kwargs):
        return [submission(assignment_id, score) for assignment_id, score in self.scores.items()]


COURSES = {
    cli.COMBINED_COURSE_ID: FakeCourse(
        [assignment(1, "Homework 1", 100), assignment(2, "Test 1", 100), assignment(3, "Test 2", 100), assignment(4, "Lab 1", 2)],
        {1: 100, 2: 100, 3: 100, 4: 2},
    ),
    cli.SIPA_COURSE_ID: FakeCourse(
        [assignment(5, "Project 1", 100), assignment(6, "End-of-Term Test (Secure Browser)", 100), assignment(7, "Week 8 Reading", None)],
        {5: 50, 6: 100},
    ),
}


def test_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CANVAS_API_TOKEN", "fake")
    monkeypatch.setattr(cli, "Canvas", lambda url, token: SimpleNamespace(get_course=COURSES.get))
    attendance = tmp_path / "attendance.csv"
    attendance.write_text("UNI,Student Name,9/10-11,9/17-18,,Total\nabc1234,A B,TRUE,TRUE,,2\n")
    output = tmp_path / "final_grades.csv"

    result = CliRunner().invoke(cli.main, ["--attendance", str(attendance), "--output", str(output)])

    assert result.exit_code == 0, result.output
    grades = pd.read_csv(output, index_col="SID")
    assert grades.loc["abc1234"].to_dict() == {
        "Homework": 75,
        "Tests": 100,
        # with only one lab, dropping the two lowest leaves none
        "Lab exercises": 0,
        "Lab attendance": 20,
        "Final Grade": 77,
    }


def test_main_needs_token(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("CANVAS_API_TOKEN", raising=False)
    result = CliRunner().invoke(cli.main, ["--attendance", "x.csv"])
    assert result.exit_code != 0
    assert "CANVAS_API_TOKEN" in result.output


def test_main_missing_test(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CANVAS_API_TOKEN", "fake")
    courses = {**COURSES, cli.COMBINED_COURSE_ID: FakeCourse([assignment(1, "Homework 1", 100)], {1: 100})}
    monkeypatch.setattr(cli, "Canvas", lambda url, token: SimpleNamespace(get_course=courses.get))
    attendance = tmp_path / "attendance.csv"
    attendance.write_text("UNI,Student Name,9/10-11\nabc1234,A B,TRUE\n")

    result = CliRunner().invoke(cli.main, ["--attendance", str(attendance), "--output", str(tmp_path / "out.csv")])

    assert result.exit_code == 1
    assert "No assignment counts as Test 1" in result.output
    assert "No assignment counts as Test 2" in result.output
    assert not (tmp_path / "out.csv").exists()
    assert result.exception is None or isinstance(result.exception, SystemExit)


def test_first_half_csv_only_keeps_sipa_students(tmp_path: Path):
    export = tmp_path / "first_half.csv"
    export.write_text("SID,HW1,HW1 - Max Points\nabc1234,9,10\nother99,10,10\n")

    scores, findings = cli.load_first_half(Mock(), cli.COMBINED_COURSE_ID, [], {"abc1234"}, str(export))

    assert scores["uni"].tolist() == ["abc1234"]
    assert findings.warnings == []


def test_main_lateness_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CANVAS_API_TOKEN", "fake")
    monkeypatch.setattr(cli, "Canvas", lambda url, token: SimpleNamespace(get_course=COURSES.get))
    attendance = tmp_path / "attendance.csv"
    attendance.write_text("UNI,Student Name,9/10-11\nabc1234,A B,TRUE\n")
    lateness = tmp_path / "second_half.csv"
    lateness.write_text("SID,Project 1,Project 1 - Max Points,Project 1 - Lateness (H:M:S)\nabc1234,50,100,120:00:00\n")
    output = tmp_path / "final_grades.csv"

    result = CliRunner().invoke(cli.main, ["--attendance", str(attendance), "--lateness-csv", str(lateness), "--output", str(output)])

    assert result.exit_code == 0, result.output
    # Homework 1 is 100, and Project 1 is rejected for being five days late
    assert pd.read_csv(output, index_col="SID").loc["abc1234", "Homework"] == 50
