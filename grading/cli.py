"""Computes the SIPA sections' final grades and writes them to a CSV for curve.ipynb."""

import os
from pathlib import Path

import click
import pandas as pd
from canvasapi import Canvas
from checks import Findings, check_attendance, check_grades, check_roster, check_scores, check_source_coverage
from grades import apply_late_policy, categorize, final_grades
from sources import CANVAS_URL, canvas_scores, canvas_students, csv_labs_attended, gradescope_scores

# update these each semester
COMBINED_COURSE_ID = 251473
SIPA_COURSE_ID = 255881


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


@click.command()
@click.option(
    "--attendance",
    required=True,
    multiple=True,
    help="CSV export (path or URL) of a SIPA tab of the lab attendance sheet. Repeat for each section.",
)
@click.option(
    "--first-half-csv",
    type=click.Path(exists=True, dir_okay=False),
    help='Gradescope "Download Grades" CSV for the combined course. Use while the first-half scores aren\'t in CourseWorks.',
)
@click.option("--combined-course", default=COMBINED_COURSE_ID, show_default=True, help="CourseWorks course ID for the first half.")
@click.option("--sipa-course", default=SIPA_COURSE_ID, show_default=True, help="CourseWorks course ID for the SIPA sections.")
@click.option("--output", default="pages/tmp/final_grades.csv", show_default=True, type=click.Path(dir_okay=False, path_type=Path))
def main(attendance: tuple[str, ...], first_half_csv: str | None, combined_course: int, sipa_course: int, output: Path) -> None:
    """Computes the SIPA sections' final grades. Needs a CourseWorks access token in the CANVAS_API_TOKEN environment variable."""

    token = os.environ.get("CANVAS_API_TOKEN")
    if not token:
        raise click.UsageError("Set CANVAS_API_TOKEN. Create one under Account → Settings → New Access Token in CourseWorks.")

    canvas = Canvas(CANVAS_URL, token)
    sipa = canvas.get_course(sipa_course)
    students = canvas_students(sipa)
    roster = [getattr(student, "login_id", None) or "" for student in students]
    # stop before downloading scores if the roster itself is off
    stop_on_errors(check_roster(roster))
    unis = set(roster)

    second_half = canvas_scores(sipa, students)
    findings = check_source_coverage(second_half, unis, "the SIPA course's scores")

    if first_half_csv:
        first_half = gradescope_scores(first_half_csv)
        # the export has every context's students
        first_half = first_half[first_half["uni"].isin(unis)]
        findings += check_source_coverage(first_half, unis, "the first-half Gradescope export")
    else:
        first_half = canvas_scores(canvas.get_course(combined_course), students)
        findings += check_source_coverage(first_half, unis, "the combined course's scores")

    scores = pd.concat([first_half, second_half], ignore_index=True)
    attended = csv_labs_attended(list(attendance))

    graded = scores[scores["assignment"].map(categorize).notna()]
    report("Assignments used", sorted(graded["assignment"].unique()))
    report("Missing scores (counted as zero), by assignment", graded[graded["score"].isna()].groupby("assignment").size())
    stop_on_errors(findings + check_scores(scores) + check_attendance(attended, unis))

    scores, rejected = apply_late_policy(scores)
    report("Rejected under the late policy (counted as zero; update in Gradescope)", rejected)

    grades = final_grades(scores, attended).round(2)
    grades.index.name = "SID"
    report("Final grades", grades.sort_index())
    stop_on_errors(check_grades(grades, unis))

    output.parent.mkdir(parents=True, exist_ok=True)
    grades.to_csv(output)
    click.echo(f"\nWrote {output}")


if __name__ == "__main__":
    main()
