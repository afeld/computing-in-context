from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cli
import pandas as pd
import pytest
from click.testing import CliRunner


def assignment(id: int, name: str, points: float | None) -> SimpleNamespace:
    return SimpleNamespace(id=id, name=name, points_possible=points, published=True, due_at=None)


def submission(assignment_id: int, score: float | None) -> SimpleNamespace:
    return SimpleNamespace(user_id=1, assignment_id=assignment_id, score=score, submitted_at=None, seconds_late=0, excused=False)


class FakeCourse:
    def __init__(self, assignments: list[SimpleNamespace], scores: Mapping[int, float | None]):
        self.assignments = assignments
        self.scores = dict(scores)

    def get_users(self, **kwargs):
        return [SimpleNamespace(id=1, login_id="abc1234")]

    def get_assignments(self):
        return self.assignments

    def get_multiple_submissions(self, **kwargs):
        return [submission(assignment_id, score) for assignment_id, score in self.scores.items()]


def fake_course(first_id: int, names: list[str], score_percent: dict[str, float]) -> FakeCourse:
    """A course with full marks on everything, aside from the given scores."""

    assignments = [assignment(id, name, 2 if name.startswith("Lab") else 100) for id, name in enumerate(names, first_id)]
    return FakeCourse(assignments, {a.id: score_percent.get(a.name, 100) / 100 * a.points_possible for a in assignments})


FIRST_HALF = ["Homework 1", "Homework 2", "Homework 3", "Test 1", "Test 2", *(f"Lab {n}" for n in range(1, 8))]
SECOND_HALF = ["Project 1", "Project 2", "Project 3", "End-of-Term Test (Secure Browser)", *(f"Lab {n}" for n in range(8, 13))]
COURSES = {
    cli.COMBINED_COURSE_ID: fake_course(1, FIRST_HALF, {}),
    cli.SIPA_COURSE_ID: fake_course(101, SECOND_HALF, {"Project 1": 50, "Project 2": 50, "Project 3": 50}),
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
        "Lab exercises": 100,
        "Lab attendance": 20,
        "Final Grade": 87,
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
    lateness.write_text(
        "SID,Project 1,Project 1 - Max Points,Project 1 - Submission Time,Project 1 - Lateness (H:M:S)\nabc1234,50,100,2026-11-18 23:59:59 -0500,120:00:00\n"
    )
    output = tmp_path / "final_grades.csv"

    result = CliRunner().invoke(cli.main, ["--attendance", str(attendance), "--lateness-csv", str(lateness), "--output", str(output)])

    assert result.exit_code == 0, result.output
    # the homeworks are 100, Projects 2 and 3 are 50, and Project 1 is rejected for being five days late
    assert pd.read_csv(output, index_col="SID").loc["abc1234", "Homework"] == pytest.approx(400 / 6, abs=0.01)


def test_main_missing_score_stops_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CANVAS_API_TOKEN", "fake")
    first_half = fake_course(1, FIRST_HALF, {})
    first_half.scores[1] = None
    courses = {**COURSES, cli.COMBINED_COURSE_ID: first_half}
    monkeypatch.setattr(cli, "Canvas", lambda url, token: SimpleNamespace(get_course=courses.get))
    attendance = tmp_path / "attendance.csv"
    attendance.write_text("UNI,Student Name,9/10-11\nabc1234,A B,TRUE\n")

    result = CliRunner().invoke(cli.main, ["--attendance", str(attendance), "--output", str(tmp_path / "out.csv")])

    assert result.exit_code == 1
    assert "No scores for anyone (not graded or posted yet?): Homework 1" in result.output
    assert not (tmp_path / "out.csv").exists()
