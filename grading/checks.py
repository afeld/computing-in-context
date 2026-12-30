"""Sanity checks on the grading data, so problems surface before grades are submitted. Errors would make grades wrong, so they stop the run; warnings need a person to look."""

import re
from dataclasses import dataclass, field

import pandas as pd
from grades import LAB_COUNT, LABS_DROPPED, TEST_NAMES, categorize

UNI = re.compile(r"^[a-z]{2,3}\d{1,4}$")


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


def check_scores(scores: pd.DataFrame) -> Findings:
    """Problems with the combined scores, before grades are computed."""

    graded = scores.assign(category=scores["assignment"].map(categorize)).dropna(subset=["category"])
    return (
        _invalid_scores(graded)
        + _missing_tests(graded)
        + _lab_count(graded)
        + _unusual_scores(graded)
        + _missing_records(graded)
        + _missing_submission_times(graded)
    )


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


def _lab_count(graded: pd.DataFrame) -> Findings:
    lab_count = graded.loc[graded["category"] == "lab", "assignment"].nunique()
    if lab_count == LAB_COUNT:
        return Findings()
    return Findings(warnings=[f"Expected {LAB_COUNT} labs, found {lab_count}. The {LABS_DROPPED} lowest get dropped either way."])


def _unusual_scores(graded: pd.DataFrame) -> Findings:
    """Scores that are probably fine, but worth a look."""

    findings = Findings()
    extra = graded[graded["score"] > graded["max_points"]]
    if not extra.empty:
        findings.warnings.append(f"Scores above the maximum (extra credit?): {_pairs(extra)}")
    unscored = graded.groupby("assignment")["score"].count().loc[lambda counts: counts == 0]
    if not unscored.empty:
        findings.warnings.append(f"No scores for anyone, so everyone gets zero (not graded or posted yet?): {_list(unscored.index)}")
    return findings


def _missing_records(graded: pd.DataFrame) -> Findings:
    """Assignments a student has no row for at all, as opposed to a blank score."""

    has_record = graded.groupby(["uni", "assignment"]).size().unstack(fill_value=0) > 0
    gaps = has_record.stack().loc[lambda recorded: ~recorded].index.to_frame(index=False)
    if gaps.empty:
        return Findings()
    explanation = "Homework and labs without one are left out of the student's average, and tests count as zero"
    return Findings(warnings=[f"No record of an assignment (excused, or missing from the data?). {explanation}: {_pairs(gaps)}"])


def _missing_submission_times(graded: pd.DataFrame) -> Findings:
    """Assignments with scores but no lateness for anyone, which would all look on time."""

    scored = graded[graded["category"].isin(["homework", "lab"]) & graded["score"].notna()]
    unknown = scored.groupby("assignment")["lateness"].count().loc[lambda counts: counts == 0]
    if unknown.empty:
        return Findings()
    return Findings(
        warnings=[f"No submission times, so late work can't be caught (pass --first-half-csv and --lateness-csv): {_list(unknown.index)}"]
    )


def check_source_coverage(scores: pd.DataFrame, unis: set[str], source: str) -> Findings:
    """Students missing from one source of scores, such as a Gradescope export."""

    missing = unis - set(scores["uni"])
    return Findings(warnings=[f"Students missing from {source}: {_list(missing)}"] if missing else [])


def check_attendance(labs_attended: pd.Series, unis: set[str]) -> Findings:
    """Mismatches between the attendance sheet and the SIPA course."""

    findings = Findings()
    if labs_attended.empty:
        findings.errors.append("The attendance CSVs have no students.")
        return findings

    missing = unis - set(labs_attended.index)
    if missing:
        findings.warnings.append(f"Students with no attendance record (counted as zero): {_list(missing)}")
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
