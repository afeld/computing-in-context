"""Computes the SIPA sections' final grades and writes them to a CSV for curve.ipynb."""

import os
from pathlib import Path
from typing import Any

import click
import pandas as pd
from canvasapi import Canvas
from canvasapi.course import Course
from checks import Findings, check_against_courseworks, check_attendance, check_grades, check_roster, check_scores
from grades import apply_late_policy, categorize, combine_test_versions, final_grades, scores_by_assignment
from sources import CANVAS_URL, canvas_scores, canvas_students, csv_labs_attended, gradescope_scores

# update these each semester
COMBINED_COURSE_ID = 251473
SIPA_COURSE_ID = 255881

# the end-of-term test is given in CourseWorks; everything else is graded in Gradescope
COURSEWORKS_TEST = "Test 3"


def report(title: str, data: pd.DataFrame | pd.Series | list[str]) -> None:
    if len(data) == 0:
        return
    click.secho(f"\n{title}:", bold=True)
    click.echo("\n".join(data) if isinstance(data, list) else data.to_string())


def stop_on_errors(findings: Findings) -> None:
    """Prints the warnings, then stops if there are errors."""

    for warning in findings.warnings:
        click.secho(f"\nWarning: {warning}", fg="yellow", err=True)
    if findings.errors:
        raise click.ClickException("\n".join(["Fix these before computing grades:", *findings.errors]))


def canvas_token() -> str:
    token = os.environ.get("CANVAS_API_TOKEN")
    if not token:
        raise click.UsageError("Set CANVAS_API_TOKEN. Create one under Account → Settings → New Access Token in CourseWorks.")
    return token


def load_roster(sipa: Course) -> tuple[list[Any], set[str]]:
    """The SIPA course's students and their UNIs. Stops before any scores are downloaded if the roster itself is off."""

    students = canvas_students(sipa)
    roster = [getattr(student, "login_id", None) or "" for student in students]
    stop_on_errors(check_roster(roster))
    return students, set(roster)


def load_gradescope(paths: tuple[str, ...], unis: set[str]) -> pd.DataFrame:
    """Scores that count toward the SIPA grade, from both halves' exports."""

    scores = pd.concat([gradescope_scores(path) for path in paths], ignore_index=True)
    # the combined course has every context's students and assignments
    return scores[scores["uni"].isin(unis) & scores["assignment"].map(categorize).notna()]


def combine_sources(gradescope: pd.DataFrame, courseworks: pd.DataFrame) -> pd.DataFrame:
    """Gradescope's scores, plus CourseWorks's for the test that's given there."""

    return pd.concat(
        [
            gradescope[gradescope["assignment"].map(categorize) != COURSEWORKS_TEST],
            courseworks[courseworks["assignment"].map(categorize) == COURSEWORKS_TEST],
        ],
        ignore_index=True,
    )


def report_assignments(scores: pd.DataFrame) -> None:
    names = scores["assignment"].unique()
    report("Assignments used", sorted(name for name in names if categorize(name)))


def report_not_submitted(scores: pd.DataFrame) -> None:
    graded = scores[scores["assignment"].map(categorize).notna()]
    not_submitted = graded[graded["score"].isna()].groupby("assignment")["uni"].apply(lambda unis: ", ".join(sorted(unis)))
    report("Not submitted (counted as zero)", [f"{assignment}: {unis}" for assignment, unis in not_submitted.items()])


def reject_late_work(scores: pd.DataFrame) -> pd.DataFrame:
    scores, rejected = apply_late_policy(scores)
    report("Rejected under the late policy (counted as zero; update in Gradescope)", rejected)
    return scores


def compute_grades(scores: pd.DataFrame, attended: pd.Series, unis: set[str]) -> pd.DataFrame:
    """Computes and checks the final grades."""

    grades = final_grades(scores, attended).round(2)
    report("Final grades", grades.sort_index())
    stop_on_errors(check_grades(grades, unis))
    return grades


def write_csv(data: pd.DataFrame, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(output, index_label="SID")
    click.echo(f"\nWrote {output}")


@click.command()
@click.option(
    "--attendance",
    required=True,
    multiple=True,
    help="CSV export (path or URL) of a SIPA tab of the lab attendance sheet. Repeat for each section.",
)
@click.option(
    "--gradescope",
    required=True,
    multiple=True,
    type=click.Path(exists=True, dir_okay=False),
    help='Gradescope "Download Grades" CSV. Repeat for the combined (first half) and SIPA (second half) courses.',
)
@click.option("--combined-course", default=COMBINED_COURSE_ID, show_default=True, help="CourseWorks course ID for the first half.")
@click.option("--sipa-course", default=SIPA_COURSE_ID, show_default=True, help="CourseWorks course ID for the SIPA sections.")
@click.option(
    "--output",
    default="pages/tmp/final_percentages.csv",
    show_default=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Where to write the percentages. assignment_scores.csv goes in the same folder.",
)
def main(
    attendance: tuple[str, ...],
    gradescope: tuple[str, ...],
    combined_course: int,
    sipa_course: int,
    output: Path,
) -> None:
    """Computes the SIPA sections' final grades. Needs a CourseWorks access token in the CANVAS_API_TOKEN environment variable."""

    canvas = Canvas(CANVAS_URL, canvas_token())
    sipa = canvas.get_course(sipa_course)
    students, unis = load_roster(sipa)

    gradescope_data = load_gradescope(gradescope, unis)
    courseworks_data = pd.concat([canvas_scores(canvas.get_course(combined_course), students), canvas_scores(sipa, students)], ignore_index=True)
    scores = combine_sources(gradescope_data, courseworks_data)
    attended = csv_labs_attended(list(attendance))

    report_assignments(scores)
    scores = combine_test_versions(scores)
    stop_on_errors(check_scores(scores, unis) + check_against_courseworks(gradescope_data, courseworks_data) + check_attendance(attended, unis))

    # anything else without a score is an error above
    report_not_submitted(scores)
    scores = reject_late_work(scores)
    write_csv(compute_grades(scores, attended, unis), output)
    write_csv(scores_by_assignment(scores, attended), output.with_name("assignment_scores.csv"))


if __name__ == "__main__":
    main()
