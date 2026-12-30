from pathlib import Path
from types import SimpleNamespace

import pandas as pd
from sources import add_lateness, canvas_to_scores, count_labs_attended, csv_labs_attended, gradescope_scores


def test_canvas_to_scores():
    students = [SimpleNamespace(id=1, login_id="abc1234")]
    assignments = [
        SimpleNamespace(id=10, name="Project 1", points_possible=100, published=True, due_at="2026-11-14T04:59:59Z"),
        SimpleNamespace(id=11, name="Lab 8", points_possible=2, published=True, due_at=None),
        SimpleNamespace(id=12, name="Project 2", points_possible=100, published=False, due_at=None),
    ]
    submissions = [
        SimpleNamespace(user_id=1, assignment_id=10, score=90.0, submitted_at="2026-11-15T00:00:00Z", seconds_late=3600, excused=False),
        # not submitted, which Canvas still marks as late
        SimpleNamespace(user_id=1, assignment_id=11, score=None, submitted_at=None, seconds_late=999999, excused=None),
        SimpleNamespace(user_id=1, assignment_id=12, score=50.0, submitted_at=None, seconds_late=0, excused=False),
        # someone outside the roster
        SimpleNamespace(user_id=2, assignment_id=10, score=80.0, submitted_at=None, seconds_late=0, excused=False),
    ]

    scores = canvas_to_scores(students, assignments, submissions)

    assert scores["assignment"].tolist() == ["Project 1", "Lab 8"]
    assert scores["uni"].tolist() == ["abc1234", "abc1234"]
    assert scores.loc[0, "lateness"] == pd.Timedelta(hours=1)
    assert scores["lateness"].isna().tolist() == [False, True]
    assert scores["score"].isna().tolist() == [False, True]
    assert scores.loc[0, "due"] == pd.Timestamp("2026-11-14T04:59:59Z")


def test_canvas_to_scores_skips_excused():
    students = [SimpleNamespace(id=1, login_id="abc1234")]
    assignments = [SimpleNamespace(id=10, name="Lab 1", points_possible=2, published=True, due_at=None)]
    submissions = [SimpleNamespace(user_id=1, assignment_id=10, score=None, submitted_at=None, seconds_late=0, excused=True)]
    assert canvas_to_scores(students, assignments, submissions).empty


def test_gradescope_scores(tmp_path: Path):
    csv = tmp_path / "grades.csv"
    csv.write_text(
        "First Name,Last Name,SID,Email,HW1A,HW1A - Max Points,HW1A - Submission Time,HW1A - Lateness (H:M:S),Lab 1,Lab 1 - Max Points,Lab 1 - Submission Time,Lab 1 - Lateness (H:M:S),Total Lateness (H:M:S)\n"
        "A,B,abc1234,a@example.com,20.0,25.0,2026-09-19 00:00:00 -0400,26:30:00,,2.0,,00:00:00,26:30:00\n"
    )

    scores = gradescope_scores(str(csv))

    assert scores["assignment"].tolist() == ["HW1A", "Lab 1"]
    assert scores["score"].tolist()[0] == 20
    assert pd.isna(scores["score"].tolist()[1])
    assert scores["max_points"].tolist() == [25, 2]
    assert scores.loc[0, "lateness"] == pd.Timedelta(hours=26, minutes=30)
    # not submitted, though Gradescope still gives it a lateness of zero
    assert scores["lateness"].isna().tolist() == [False, True]


def test_count_labs_attended():
    section_1 = [
        ["UNI", "Student Name", "9/10-11", "9/17-18", "", "Total"],
        ["abc1234", "A B", "TRUE", "TRUE", "", "2"],
        ["xyz9876", "C D", "FALSE", "TRUE", "", "1"],
        ["", "", "FALSE", "FALSE", "", ""],
    ]
    section_2 = [
        ["typo", "Student Name", "9/10-11", "9/17-18", "", "Total"],
        ["def5555", "E F", "FALSE", "FALSE", "", "0"],
        # attended section 2 once
        ["xyz9876", "C D", "TRUE", "FALSE", "", "1"],
    ]

    assert count_labs_attended([section_1, section_2]).to_dict() == {"abc1234": 2, "def5555": 0, "xyz9876": 2}


def test_csv_labs_attended(tmp_path: Path):
    section_1 = tmp_path / "sipa_1.csv"
    section_1.write_text("UNI,Student Name,9/10-11,9/17-18,,Total\nabc1234,A B,TRUE,TRUE,,2\n,,FALSE,FALSE,,\n")
    section_2 = tmp_path / "sipa_2.csv"
    section_2.write_text("typo,Student Name,9/10-11,9/17-18,,Total\nxyz9876,C D,TRUE,FALSE,,1\n")

    assert csv_labs_attended([str(section_1), str(section_2)]).to_dict() == {"abc1234": 2, "xyz9876": 1}


def test_count_labs_attended_same_session_in_both_sections():
    header = ["UNI", "Student Name", "9/10-11", "9/17-18"]
    section_1 = [header, ["abc1234", "A B", "TRUE", "FALSE"]]
    section_2 = [header, ["abc1234", "A B", "TRUE", "TRUE"]]

    assert count_labs_attended([section_1, section_2]).to_dict() == {"abc1234": 2}


def test_add_lateness(tmp_path: Path):
    scores = pd.DataFrame(
        {
            "uni": ["abc1234", "abc1234", "xyz9876"],
            "assignment": ["Lab 8", "Project 1", "Lab 8"],
            "score": [2.0, 90.0, 1.0],
            "lateness": pd.Series([None, None, None], dtype="timedelta64[ns]"),
        }
    )
    export = tmp_path / "second_half.csv"
    export.write_text(
        "SID,Lab 8,Lab 8 - Max Points,Lab 8 - Submission Time,Lab 8 - Lateness (H:M:S)\nabc1234,0,2,2026-11-04 19:00:00 -0500,25:00:00\n"
    )

    updated = add_lateness(scores, str(export))

    assert updated["lateness"].iloc[0] == pd.Timedelta(hours=25)
    assert updated["lateness"].isna().tolist() == [False, True, True]
    # only the lateness comes from the export
    assert updated["score"].tolist() == [2, 90, 1]
