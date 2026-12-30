"""Loaders that turn CourseWorks (Canvas), Gradescope, and attendance data into the long scores format that grades.py expects."""

import re
from typing import Any

import pandas as pd
from canvasapi.course import Course
from grades import categorize

CANVAS_URL = "https://courseworks2.columbia.edu"
# attendance columns are headed by dates, like "9/10-11"
SESSION_COLUMN = re.compile(r"^\d+/\d+")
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
        if assignment is not None and uni is not None and not getattr(submission, "excused", False):
            rows.append(_canvas_row(uni, assignment, submission))
    return _scores_frame(rows)


def _canvas_row(uni: str, assignment: Any, submission: Any) -> dict:
    # Canvas counts unsubmitted work as late once the due date passes
    submitted = submission.submitted_at is not None
    return {
        "uni": uni,
        "assignment": assignment.name,
        "score": submission.score,
        "max_points": assignment.points_possible,
        "lateness": pd.Timedelta(seconds=submission.seconds_late or 0) if submitted else None,
        "due": pd.Timestamp(assignment.due_at) if assignment.due_at else None,
    }


def gradescope_scores(path: str) -> pd.DataFrame:
    """Scores from a Gradescope "Download Grades" CSV.

    Gradescope doesn't include due dates, so the columns' order is used for the late policy.
    """

    export = pd.read_csv(path, dtype={"SID": str})
    assignments = [col for col in export.columns if f"{col} - Max Points" in export.columns]

    rows = [_gradescope_row(student, assignment) for _, student in export.iterrows() for assignment in assignments]
    return _scores_frame(rows)


def _gradescope_row(student: pd.Series, assignment: str) -> dict:
    # Gradescope gives missing submissions a lateness of zero
    submitted = pd.notna(student.get(f"{assignment} - Submission Time"))
    lateness = student.get(f"{assignment} - Lateness (H:M:S)")
    return {
        "uni": student["SID"],
        "assignment": assignment,
        "score": student[assignment],
        "max_points": student[f"{assignment} - Max Points"],
        "lateness": pd.to_timedelta(lateness) if submitted and isinstance(lateness, str) else None,
        "due": None,
    }


def add_lateness(scores: pd.DataFrame, path: str) -> pd.DataFrame:
    """The scores with lateness filled in from a Gradescope export, since Gradescope doesn't send submission times to CourseWorks."""

    from_export = gradescope_scores(path).groupby(["uni", "assignment"])["lateness"].max()
    keys = pd.MultiIndex.from_frame(scores[["uni", "assignment"]])
    lateness = pd.Series(from_export.reindex(keys).to_numpy(), index=scores.index)
    return scores.assign(lateness=lateness.fillna(scores["lateness"]))


def csv_labs_attended(paths_or_urls: list[str]) -> pd.Series:
    """The number of labs each student attended, from CSV exports (files or URLs) of the attendance sheet's SIPA tabs."""

    worksheets = [pd.read_csv(path_or_url, header=None, dtype=str, keep_default_na=False).values.tolist() for path_or_url in paths_or_urls]
    return count_labs_attended(worksheets)


def count_labs_attended(worksheets: list[list[list[str]]]) -> pd.Series:
    """The number of checked-off sessions per student, from worksheets with UNIs in the first column and a checkbox column per session."""

    # by session, since someone who went to the other section's lab shows up in both worksheets
    attended: dict[str, set[str]] = {}
    for header, *rows in worksheets:
        sessions = [i for i, title in enumerate(header) if SESSION_COLUMN.match(title)]
        for row in rows:
            # the UNI column's header isn't consistent, so go by position
            uni = row[0].strip()
            if uni:
                attended.setdefault(uni, set()).update(header[i] for i in sessions if row[i] == "TRUE")

    return pd.Series({uni: len(sessions) for uni, sessions in attended.items()}, name="attended", dtype=int)


def _scores_frame(rows: list[dict]) -> pd.DataFrame:
    scores = pd.DataFrame(rows, columns=SCORE_COLUMNS)
    scores["score"] = pd.to_numeric(scores["score"])
    scores["max_points"] = pd.to_numeric(scores["max_points"])
    scores["lateness"] = pd.to_timedelta(scores["lateness"])
    scores["due"] = pd.to_datetime(scores["due"], utc=True)
    return scores
