"""Computes the SIPA sections' final grades and writes them to a CSV for curve.ipynb."""

import os
from pathlib import Path

import click
import pandas as pd
from canvasapi import Canvas
from grades import apply_late_policy, categorize, final_grades
from sources import CANVAS_URL, canvas_scores, canvas_students, gradescope_scores, sheet_labs_attended

# update these each semester
COMBINED_COURSE_ID = 251473
SIPA_COURSE_ID = 255881
ATTENDANCE_SPREADSHEET_KEY = "16Cu2guhtb8o-T3YiPAqfO84wOASPj4VU_Pqn65Bhe1g"
ATTENDANCE_WORKSHEETS = ["SIPA 1", "SIPA 2"]


def report(title: str, data: pd.DataFrame | pd.Series | list[str]) -> None:
    if len(data) == 0:
        return
    click.secho(f"\n{title}:", bold=True)
    click.echo("\n".join(data) if isinstance(data, list) else data.to_string())


@click.command()
@click.option(
    "--first-half-csv",
    type=click.Path(exists=True, dir_okay=False),
    help='Gradescope "Download Grades" CSV for the combined course. Use while the first-half scores aren\'t in CourseWorks.',
)
@click.option("--combined-course", default=COMBINED_COURSE_ID, show_default=True, help="CourseWorks course ID for the first half.")
@click.option("--sipa-course", default=SIPA_COURSE_ID, show_default=True, help="CourseWorks course ID for the SIPA sections.")
@click.option("--output", default="pages/tmp/final_grades.csv", show_default=True, type=click.Path(dir_okay=False, path_type=Path))
def main(first_half_csv: str | None, combined_course: int, sipa_course: int, output: Path) -> None:
    """Computes the SIPA sections' final grades. Needs a CourseWorks access token in the CANVAS_API_TOKEN environment variable."""

    token = os.environ.get("CANVAS_API_TOKEN")
    if not token:
        raise click.UsageError("Set CANVAS_API_TOKEN. Create one under Account → Settings → New Access Token in CourseWorks.")

    canvas = Canvas(CANVAS_URL, token)
    sipa = canvas.get_course(sipa_course)
    students = canvas_students(sipa)
    second_half = canvas_scores(sipa, students)

    if first_half_csv:
        first_half = gradescope_scores(first_half_csv)
        # the export has every context's students
        first_half = first_half[first_half["uni"].isin({student.login_id for student in students})]
    else:
        first_half = canvas_scores(canvas.get_course(combined_course), students)

    scores = pd.concat([first_half, second_half], ignore_index=True)
    try:
        attended = sheet_labs_attended(ATTENDANCE_SPREADSHEET_KEY, ATTENDANCE_WORKSHEETS)
    except PermissionError:
        raise click.ClickException("Your gspread login can't open the attendance sheet. See the Final grades section of the README.") from None

    graded = scores[scores["assignment"].map(categorize).notna()]
    report("Assignments used", sorted(graded["assignment"].unique()))
    report("Missing scores (counted as zero), by assignment", graded[graded["score"].isna()].groupby("assignment").size())
    report("Students with no attendance record (counted as zero)", sorted(set(scores["uni"]) - set(attended.index)))

    scores, rejected = apply_late_policy(scores)
    report("Rejected under the late policy (counted as zero; update in Gradescope)", rejected)

    grades = final_grades(scores, attended).round(2)
    grades.index.name = "SID"
    report("Final grades", grades.sort_index())

    output.parent.mkdir(parents=True, exist_ok=True)
    grades.to_csv(output)
    click.echo(f"\nWrote {output}")


if __name__ == "__main__":
    main()
