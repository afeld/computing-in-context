from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import cli
import pandas as pd
import pytest
from click.testing import CliRunner, Result

FIRST_HALF = ["Homework 1", "Homework 2", "Homework 3", "Test 1", "Test 2", *(f"Lab {n}" for n in range(1, 8))]
SECOND_HALF = ["Project 1", "Project 2", "Project 3", *(f"Lab {n}" for n in range(8, 13))]


def max_points(assignment: str) -> int:
    return 2 if assignment.startswith("Lab") else 100


class FakeCourse:
    def __init__(self, scores: Mapping[str, float]):
        self.scores = dict(scores)

    def get_users(self, **kwargs):
        return [SimpleNamespace(id=1, login_id="abc1234")]

    def get_assignments(self):
        return [
            SimpleNamespace(id=id, name=name, points_possible=max_points(name), published=True, due_at=None) for id, name in enumerate(self.scores)
        ]

    def get_multiple_submissions(self, **kwargs):
        return [
            SimpleNamespace(user_id=1, assignment_id=id, score=score, submitted_at=None, seconds_late=0, excused=False)
            for id, score in enumerate(self.scores.values())
        ]


def gradescope_csv(path: Path, scores: Mapping[str, float | None], lateness: Mapping[str, str] = {}) -> Path:
    """An export with the given scores for abc1234, plus a student from another section."""

    columns: dict[str, list] = {"SID": ["abc1234", "other99"]}
    for name, score in scores.items():
        columns[name] = [score, 0]
        columns[f"{name} - Max Points"] = [max_points(name)] * 2
        columns[f"{name} - Submission Time"] = ["2026-11-18 23:59:59 -0500"] * 2
        columns[f"{name} - Lateness (H:M:S)"] = [lateness.get(name, "00:00:00")] * 2
    pd.DataFrame(columns).to_csv(path, index=False)
    return path


@pytest.fixture
def courses(monkeypatch: pytest.MonkeyPatch) -> dict[int, FakeCourse]:
    """The CourseWorks courses, which only have the end-of-term test unless a test adds to them."""

    monkeypatch.setenv("CANVAS_API_TOKEN", "fake")
    courses = {cli.COMBINED_COURSE_ID: FakeCourse({}), cli.SIPA_COURSE_ID: FakeCourse({"End-of-Term Test (Secure Browser)": 100})}
    monkeypatch.setattr(cli, "Canvas", lambda url, token: SimpleNamespace(get_course=courses.get))
    return courses


def run(tmp_path: Path, scores: Mapping[str, float | None] = {}, lateness: Mapping[str, str] = {}) -> Result:
    """Runs the command with full marks on everything, aside from the given scores."""

    exports = [
        gradescope_csv(
            tmp_path / f"{i}.csv", {name: max_points(name) for name in names} | {name: scores[name] for name in names if name in scores}, lateness
        )
        for i, names in enumerate([FIRST_HALF, SECOND_HALF])
    ]
    attendance = tmp_path / "attendance.csv"
    attendance.write_text("UNI,Student Name,9/10-11,9/17-18,,Total\nabc1234,A B,TRUE,TRUE,,2\n")
    args = ["--gradescope", exports[0], "--gradescope", exports[1], "--attendance", attendance, "--output", tmp_path / "out.csv"]
    return CliRunner().invoke(cli.main, [str(arg) for arg in args])


def test_main(tmp_path: Path, courses: dict[int, FakeCourse]):
    result = run(tmp_path, {"Project 1": 50, "Project 2": 50, "Project 3": 50})

    assert result.exit_code == 0, result.output
    grades = pd.read_csv(tmp_path / "out.csv", index_col="SID")
    # not the student from the other section
    assert grades.index.tolist() == ["abc1234"]
    assert grades.loc["abc1234"].to_dict() == {
        "Homework": 75,
        "Tests": 100,
        "Lab exercises": 100,
        "Lab attendance": 20,
        "Final Grade": 87,
    }


def test_main_needs_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("CANVAS_API_TOKEN", raising=False)
    result = run(tmp_path)
    assert result.exit_code != 0
    assert "CANVAS_API_TOKEN" in result.output


def test_main_rejects_late_work(tmp_path: Path, courses: dict[int, FakeCourse]):
    result = run(tmp_path, lateness={"Project 1": "120:00:00"})
    assert result.exit_code == 0, result.output
    assert pd.read_csv(tmp_path / "out.csv", index_col="SID").loc["abc1234", "Homework"] == pytest.approx(500 / 6, abs=0.01)
    by_assignment = pd.read_csv(tmp_path / "assignment_scores.csv", index_col="SID")
    assert by_assignment["Project 1 (out of 100)"].tolist() == [0]
    assert by_assignment["Project 2 (out of 100)"].tolist() == [100]
    assert by_assignment["Test 3 (out of 100)"].tolist() == [100]


def test_main_ignores_gradescope_end_of_term_test(tmp_path: Path, courses: dict[int, FakeCourse]):
    # Gradescope has an empty assignment for it
    gradescope = pd.DataFrame({"uni": ["a", "a"], "assignment": ["End-of-term test", "Lab 8"], "excused": False})
    courseworks = pd.DataFrame({"uni": ["a", "a"], "assignment": ["Test 3 (Secure Browser)", "Lab 8"], "excused": False})
    assert cli.combine_sources(gradescope, courseworks)["assignment"].tolist() == ["Lab 8", "Test 3 (Secure Browser)"]


def test_main_ungraded_work_stops_the_run(tmp_path: Path, courses: dict[int, FakeCourse]):
    result = run(tmp_path, {"Homework 1": None})
    assert result.exit_code == 1
    assert "No scores for anyone (not graded yet?): Homework 1" in result.output
    assert not (tmp_path / "out.csv").exists()


def test_main_mismatch_with_courseworks_stops_the_run(tmp_path: Path, courses: dict[int, FakeCourse]):
    courses[cli.SIPA_COURSE_ID].scores["Project 1"] = 80
    result = run(tmp_path, {"Project 1": 85})
    assert result.exit_code == 1
    assert "abc1234 on Project 1 (85 vs. 80)" in result.output
    assert not (tmp_path / "out.csv").exists()


def test_main_missing_export(tmp_path: Path, courses: dict[int, FakeCourse], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("test_cli.FIRST_HALF", ["Homework 1"])
    result = run(tmp_path)
    assert result.exit_code == 1
    assert "No assignment counts as Test 1" in result.output
    assert "Expected 12 labs, found 5" in result.output
    assert isinstance(result.exception, SystemExit)
