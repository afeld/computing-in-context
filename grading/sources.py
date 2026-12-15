"""Loaders that turn CourseWorks (Canvas), Gradescope, and attendance data into the long scores format that grades.py expects."""

from typing import Any

import pandas as pd
from canvasapi.course import Course
from grades import categorize

CANVAS_URL = "https://courseworks2.columbia.edu"
SCORE_COLUMNS = ["uni", "assignment", "score", "max_points", "lateness", "due"]


def canvas_students(course: Course) -> list[Any]:
    return list(course.get_users(enrollment_type=["student"]))


def canvas_scores(course: Course, students: list[Any]) -> pd.DataFrame:
    """Scores for the given students on the graded SIPA assignments in a CourseWorks course."""

    graded = [assignment for assignment in course.get_assignments() if categorize(assignment.name)]
    # only request what's needed, since the combined course has every context's students and assignments
    submissions = course.get_multiple_submissions(
        student_ids=[student.id for student in students],
        assignment_ids=[assignment.id for assignment in graded],
    )
    return canvas_to_scores(students, graded, list(submissions))


def canvas_to_scores(students: list[Any], assignments: list[Any], submissions: list[Any]) -> pd.DataFrame:
    """Converts canvasapi users, assignments, and submissions to the long scores format."""

    unis = {student.id: student.login_id for student in students}
    by_id = {assignment.id: assignment for assignment in assignments if assignment.published and assignment.points_possible is not None}

    rows = []
    for submission in submissions:
        assignment = by_id.get(submission.assignment_id)
        uni = unis.get(submission.user_id)
        if assignment is None or uni is None or getattr(submission, "excused", False):
            continue
        # Canvas counts unsubmitted work as late once the due date passes
        submitted = submission.submitted_at is not None
        rows.append(
            {
                "uni": uni,
                "assignment": assignment.name,
                "score": submission.score,
                "max_points": assignment.points_possible,
                "lateness": pd.Timedelta(seconds=submission.seconds_late or 0) if submitted else None,
                "due": pd.Timestamp(assignment.due_at) if assignment.due_at else None,
            }
        )
    return _scores_frame(rows)


def gradescope_scores(path: str) -> pd.DataFrame:
    """Scores from a Gradescope "Download Grades" CSV.

    Gradescope doesn't include due dates, so the columns' order is used for the late policy.
    """

    export = pd.read_csv(path, dtype={"SID": str})
    assignments = [col for col in export.columns if f"{col} - Max Points" in export.columns]

    rows = []
    for _, student in export.iterrows():
        for assignment in assignments:
            lateness = student.get(f"{assignment} - Lateness (H:M:S)")
            rows.append(
                {
                    "uni": student["SID"],
                    "assignment": assignment,
                    "score": student[assignment],
                    "max_points": student[f"{assignment} - Max Points"],
                    "lateness": pd.to_timedelta(lateness) if isinstance(lateness, str) else None,
                    "due": None,
                }
            )
    return _scores_frame(rows)


def labs_attended(path_or_url: str, uni_column: str = "UNI", count_column: str = "Sum") -> pd.Series:
    """The number of labs each student attended, from a CSV (file or URL) with one row per student."""

    attendance = pd.read_csv(path_or_url, dtype={uni_column: str})
    return pd.to_numeric(attendance.set_index(uni_column)[count_column]).fillna(0)


def _scores_frame(rows: list[dict]) -> pd.DataFrame:
    scores = pd.DataFrame(rows, columns=SCORE_COLUMNS)
    scores["score"] = pd.to_numeric(scores["score"])
    scores["max_points"] = pd.to_numeric(scores["max_points"])
    scores["lateness"] = pd.to_timedelta(scores["lateness"])
    scores["due"] = pd.to_datetime(scores["due"], utc=True)
    return scores
