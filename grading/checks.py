"""Sanity checks on the grading data, so problems surface before grades are submitted. Errors would make grades wrong, so they stop the run; warnings need a person to look."""

import re
from dataclasses import dataclass, field

import pandas as pd
from grades import HOMEWORK_COUNT, LAB_COUNT, TEST_NAMES, base_assignment, categorize

UNI = re.compile(r"^[a-z]{2,3}\d{1,4}$")
# CourseWorks rounds scores
SCORE_TOLERANCE = 0.01


@dataclass
class Findings:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def __add__(self, other: Findings) -> Findings:
        return Findings(self.errors + other.errors, self.warnings + other.warnings)


def _list(values) -> str:
    return ", ".join(sorted(str(value) for value in values))


def _pairs(rows: pd.DataFrame) -> str:
    return ", ".join(f"{uni} on {assignment}" for uni, assignment in rows[["uni", "assignment"]].drop_duplicates().itertuples(index=False))


def check_roster(unis: list[str]) -> Findings:
    """Problems with the SIPA course's students."""

    findings = Findings()
    if not unis:
        findings.errors.append("The SIPA course has no students.")
        return findings

    blank = [uni for uni in unis if not uni]
    if blank:
        findings.errors.append(f"Students without a UNI in CourseWorks: {len(blank)}")
    duplicates = pd.Series(unis).loc[lambda series: series.duplicated() & (series != "")]
    if not duplicates.empty:
        findings.errors.append(f"UNIs listed more than once in CourseWorks: {_list(set(duplicates))}")
    odd = [uni for uni in unis if uni and not UNI.match(uni)]
    if odd:
        findings.warnings.append(f"Doesn't look like a UNI: {_list(odd)}")
    return findings


def check_scores(scores: pd.DataFrame, unis: set[str]) -> Findings:
    """Problems with the combined scores, before grades are computed. Every student needs a score on everything they submitted."""

    graded = scores.assign(category=scores["assignment"].map(categorize)).dropna(subset=["category"])
    return _invalid_scores(graded) + _missing_tests(graded) + _missing_assignments(graded) + _missing_scores(graded, unis) + _unusual_scores(graded)


def _invalid_scores(graded: pd.DataFrame) -> Findings:
    """Scores that would make grades wrong."""

    findings = Findings()
    duplicates = graded[graded.duplicated(["uni", "assignment"], keep=False)]
    if not duplicates.empty:
        findings.errors.append(f"More than one score for: {_pairs(duplicates)}")
    negative = graded[graded["score"] < 0]
    if not negative.empty:
        findings.errors.append(f"Negative scores: {_pairs(negative)}")
    worthless = graded[~(graded["max_points"] > 0)]
    if not worthless.empty:
        findings.errors.append(f"Worth zero or no points, so they can't count: {_list(worthless['assignment'].unique())}")
    return findings


def _missing_tests(graded: pd.DataFrame) -> Findings:
    missing = [test for test in TEST_NAMES if test not in set(graded["category"])]
    return Findings(
        errors=[f"No assignment counts as {test}. Check CATEGORY_PATTERNS in grades.py against the assignment names." for test in missing]
    )


def _missing_assignments(graded: pd.DataFrame) -> Findings:
    """Whether all the labs, homeworks, and projects are there."""

    labs = set(graded.loc[graded["category"] == "lab", "assignment"])
    homework = set(graded.loc[graded["category"] == "homework", "assignment"].map(base_assignment))

    findings = Findings()
    for description, expected, found in [("labs", LAB_COUNT, labs), ("homeworks and projects", HOMEWORK_COUNT, homework)]:
        if len(found) != expected:
            findings.errors.append(f"Expected {expected} {description}, found {len(found)}: {_list(found)}")
    return findings


def _missing_scores(graded: pd.DataFrame, unis: set[str]) -> Findings:
    """Missing scores that aren't explained by the student not submitting, which counts as zero."""

    findings = Findings()
    for assignment, scores in graded.groupby("assignment"):
        no_record = unis - set(scores["uni"])
        if no_record:
            findings.errors.append(f"No record of {assignment} (missing from the data?) for: {_list(no_record)}")

        blank = scores["score"].isna()
        # lateness is only set for work that was submitted
        ungraded = scores[blank & scores["lateness"].notna()]
        if blank.all():
            findings.errors.append(f"No scores for anyone (not graded yet?): {assignment}")
        elif not ungraded.empty:
            findings.errors.append(f"Submitted but not graded on {assignment}: {_list(ungraded['uni'])}")
    return findings


def _unusual_scores(graded: pd.DataFrame) -> Findings:
    """Scores that are probably fine, but worth a look."""

    extra = graded[graded["score"] > graded["max_points"]]
    return Findings(warnings=[f"Scores above the maximum (extra credit?): {_pairs(extra)}"] if not extra.empty else [])


def check_against_courseworks(gradescope: pd.DataFrame, courseworks: pd.DataFrame) -> Findings:
    """Differences between the scores in Gradescope and what was posted to CourseWorks."""

    findings = Findings()
    excused = courseworks[courseworks["excused"]]
    if not excused.empty:
        findings.errors.append(f"Excused in CourseWorks, which Gradescope doesn't know about: {_pairs(excused)}")

    posted = courseworks[["uni", "assignment", "score"]].rename(columns={"score": "posted"})
    both = gradescope.merge(posted, on=["uni", "assignment"], how="left")
    # not submitting counts as zero, so it's the same as a posted zero
    different = both[both["posted"].notna() & ((both["score"].fillna(0) - both["posted"]).abs() > SCORE_TOLERANCE)]
    if not different.empty:
        details = [
            f"{uni} on {assignment} ({_score(score)} vs. {_score(posted)})"
            for uni, assignment, score, posted in different[["uni", "assignment", "score", "posted"]].itertuples(index=False)
        ]
        findings.errors.append(f"Different scores in Gradescope and CourseWorks (old export, or needs reposting?): {_list(details)}")
    return findings + _not_posted(both)


def _score(score: float) -> str:
    return "none" if pd.isna(score) else f"{score:g}"


def _not_posted(both: pd.DataFrame) -> Findings:
    """Assignments with Gradescope scores that aren't in CourseWorks."""

    descriptions = []
    for assignment, scores in both[both["score"].notna()].groupby("assignment"):
        missing = scores.loc[scores["posted"].isna(), "uni"]
        if len(missing) == len(scores):
            descriptions.append(assignment)
        elif len(missing):
            descriptions.append(f"{assignment} (only {_list(missing)})")
    if not descriptions:
        return Findings()
    explanation = "Not posted to CourseWorks, so students can't see them there and they weren't compared"
    return Findings(warnings=[f"{explanation}: {', '.join(descriptions)}"])


def check_attendance(labs_attended: pd.Series, unis: set[str]) -> Findings:
    """Mismatches between the attendance sheet and the SIPA course."""

    findings = Findings()
    if labs_attended.empty:
        findings.errors.append("The attendance CSVs have no students.")
        return findings

    missing = unis - set(labs_attended.index)
    if missing:
        findings.errors.append(f"Students with no attendance record: {_list(missing)}")
    unknown = set(labs_attended.index) - unis
    if unknown:
        findings.warnings.append(f"In the attendance sheet but not the SIPA course (typo, or dropped?): {_list(unknown)}")
    return findings


def check_grades(grades: pd.DataFrame, unis: set[str]) -> Findings:
    """Problems with the computed grades, before they're written."""

    return _invalid_grades(grades) + _grade_roster_mismatch(grades, unis) + _extra_credit_grades(grades)


def _invalid_grades(grades: pd.DataFrame) -> Findings:
    findings = Findings()
    missing_values = grades.index[grades.isna().any(axis=1)]
    if len(missing_values):
        findings.errors.append(f"Missing values in the grades for: {_list(missing_values)}")
    negative = grades.index[(grades < 0).any(axis=1)]
    if len(negative):
        findings.errors.append(f"Negative grades for: {_list(negative)}")
    too_high = grades.index[grades["Final Grade"] > 100]
    if len(too_high):
        findings.errors.append(f"Final Grade above 100 for: {_list(too_high)}")
    return findings


def _grade_roster_mismatch(grades: pd.DataFrame, unis: set[str]) -> Findings:
    findings = Findings()
    ungraded = unis - set(grades.index)
    if ungraded:
        findings.errors.append(f"No grade for: {_list(ungraded)}")
    unknown = set(grades.index) - unis
    if unknown:
        findings.errors.append(f"Grades for students not in the SIPA course: {_list(unknown)}")
    return findings


def _extra_credit_grades(grades: pd.DataFrame) -> Findings:
    categories = grades.drop(columns="Final Grade")
    above_100 = categories.index[(categories > 100).any(axis=1)]
    if len(above_100):
        return Findings(warnings=[f"Category grades above 100 (extra credit?) for: {_list(above_100)}"])
    return Findings()
