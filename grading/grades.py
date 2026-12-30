"""Final grade calculation for the SIPA sections, following the grading policy in the combined syllabus's Course Information page.

Scores come in as a long DataFrame, one row per student per assignment, with columns:

- `uni`
- `assignment`: name as it appears in CourseWorks or Gradescope
- `score`: points earned; missing means not submitted, which counts as zero
- `max_points`
- `lateness`: a Timedelta; zero or NaT if on time or not submitted
- `due`: used to order assignments for the late policy; only needed for late work
"""

import math
import re
from collections import defaultdict

import pandas as pd

# category weights, as percentages of the final grade
HOMEWORK_WEIGHT = 20
TEST_WEIGHT = 60
LAB_EXERCISE_WEIGHT = 10
LAB_ATTENDANCE_WEIGHT = 10

# three homeworks and three projects
HOMEWORK_COUNT = 6
LAB_COUNT = 12
LABS_DROPPED = 2
# 12 labs, but full credit for attending 10
LABS_ATTENDED_FOR_FULL_CREDIT = 10

GRACE_DAYS = 9
SECONDS_PER_DAY = 24 * 60 * 60
MAX_GRACE_DAYS_PER_ASSIGNMENT = 4

TEST_NAMES = ["Test 1", "Test 2", "Test 3"]
EQUAL_TEST_WEIGHTS = [20, 20, 20]
# used when a student scores higher on both Test 2 and Test 3 than on Test 1
REWEIGHTED_TEST_WEIGHTS = [10, 25, 25]

# Names are matched from the start, so other contexts' assignments ("Computing in Econ Project 1", "Biology Lab 1") are ignored. Update these if the assignments get renamed.
CATEGORY_PATTERNS = {
    "homework": re.compile(r"^(Homework|HW|Project)\s*\d", re.IGNORECASE),
    "lab": re.compile(r"^Lab\s*\d", re.IGNORECASE),
    "Test 1": re.compile(r"^Test 1\b", re.IGNORECASE),
    "Test 2": re.compile(r"^(Test 2|Midterm)\b", re.IGNORECASE),
    "Test 3": re.compile(r"^(Test 3|End-of-term test)\b", re.IGNORECASE),
}

# "HW1A"/"HW1B" and "Homework 1 Part 1"/"Homework 1 Part 2" are parts of one assignment
HOMEWORK_PART = re.compile(r"(\s*Part\s*\d+|(?<=\d)[A-Z])$", re.IGNORECASE)


def categorize(assignment: str) -> str | None:
    """The grading category of an assignment, or None if it doesn't count toward the SIPA grade."""

    for category, pattern in CATEGORY_PATTERNS.items():
        if pattern.search(assignment):
            return category
    return None


def base_assignment(assignment: str) -> str:
    """The assignment's name without its part, if any."""

    return HOMEWORK_PART.sub("", assignment)


def _in_category(scores: pd.DataFrame, category: str) -> pd.DataFrame:
    return scores[scores["assignment"].map(categorize) == category]


def apply_late_policy(scores: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Zeroes late labs, and homework submitted past the deadline plus available grace days. Returns the adjusted scores and the rejected submissions.

    Any part of a day late costs a full grace day. Rejected work doesn't use up grace days. Labs aren't accepted late, so they can't use grace days. Tests are left alone.
    """

    late = scores.assign(days_late=_grace_days_needed(scores["lateness"]))
    late = late[late["assignment"].map(categorize).isin(["homework", "lab"]) & (late["days_late"] > 0)]
    rejected = _rejected_late_work(late.sort_values("due", kind="stable", na_position="first"))

    adjusted = scores.copy()
    adjusted.loc[rejected.index, "score"] = 0
    return adjusted, rejected.reset_index(drop=True)


def _grace_days_needed(lateness: pd.Series) -> pd.Series:
    """Whole days late, since any part of a day costs a full grace day."""

    return (lateness.dt.total_seconds().fillna(0) / SECONDS_PER_DAY).map(math.ceil)


def _rejected_late_work(late: pd.DataFrame) -> pd.DataFrame:
    """The late labs, and the late homework that doesn't fit in each student's grace days, going in order. Keeps the scores' index."""

    rejected = {}
    # days already used by an assignment's other parts, which count as one assignment
    used = defaultdict(int)
    remaining = {uni: GRACE_DAYS for uni in late["uni"].unique()}
    for index, row in late.iterrows():
        days = row["days_late"]
        assignment = (row["uni"], base_assignment(row["assignment"]))
        extra_days = max(days - used[assignment], 0)
        is_lab = categorize(row["assignment"]) == "lab"
        if not is_lab and days <= MAX_GRACE_DAYS_PER_ASSIGNMENT and extra_days <= remaining[row["uni"]]:
            remaining[row["uni"]] -= extra_days
            used[assignment] += extra_days
        else:
            rejected[index] = {
                "uni": row["uni"],
                "assignment": row["assignment"],
                "lateness": row["lateness"],
                "days_late": days,
                "grace_days_left": remaining[row["uni"]],
            }
    return pd.DataFrame.from_dict(rejected, orient="index", columns=["uni", "assignment", "lateness", "days_late", "grace_days_left"])


def homework_percent(scores: pd.DataFrame) -> pd.Series:
    """Each student's homework percentage, with each assignment/project counting equally."""

    homework = _in_category(scores, "homework").copy()
    homework["base_assignment"] = homework["assignment"].map(base_assignment)
    homework["score"] = homework["score"].fillna(0)

    totals = homework.groupby(["uni", "base_assignment"])[["score", "max_points"]].sum()
    # e.g. an assignment set up in CourseWorks without points
    totals = totals[totals["max_points"] > 0]
    percents = totals["score"] / totals["max_points"] * 100
    return percents.groupby("uni").mean()


def combine_test_versions(scores: pd.DataFrame) -> pd.DataFrame:
    """Scores with each test's versions (Form A/B, Make Up, etc.) under one name, keeping the version each student took."""

    categories = scores["assignment"].map(categorize)
    is_test = categories.isin(TEST_NAMES)
    combined = scores.assign(assignment=categories.where(is_test, scores["assignment"]))

    by_student = combined.groupby(["uni", "assignment"])["score"]
    took_a_version = by_student.transform("count") > 0
    # keep one row for students who didn't take any version, so they show up as missing a score
    repeated = combined.duplicated(["uni", "assignment"])
    not_taken = is_test & combined["score"].isna() & (took_a_version | repeated)
    return combined[~not_taken].reset_index(drop=True)


def weighted_tests_percent(scores: pd.DataFrame) -> pd.Series:
    """Each student's weighted test percentage."""

    tests = scores.assign(test=scores["assignment"].map(categorize))
    tests = tests[tests["test"].isin(TEST_NAMES)]
    missing = set(TEST_NAMES) - set(tests["test"])
    if missing:
        raise ValueError(f"No scores found for {', '.join(sorted(missing))}. Check CATEGORY_PATTERNS against the assignment names.")

    tests["percent"] = tests["score"].fillna(0) / tests["max_points"] * 100
    by_test = tests.pivot_table(index="uni", columns="test", values="percent", aggfunc="sum").reindex(columns=TEST_NAMES).fillna(0)
    # so floating point error doesn't turn a tie into an improvement
    by_test = by_test.round(6)

    improved = (by_test["Test 2"] > by_test["Test 1"]) & (by_test["Test 3"] > by_test["Test 1"])
    equal = by_test.mul(EQUAL_TEST_WEIGHTS).sum(axis=1)
    reweighted = by_test.mul(REWEIGHTED_TEST_WEIGHTS).sum(axis=1)
    return equal.where(~improved, reweighted) / TEST_WEIGHT


def lab_exercise_percent(scores: pd.DataFrame) -> pd.Series:
    """Each student's lab exercise percentage, with the lowest labs dropped."""

    labs = _in_category(scores, "lab")
    percents = labs["score"].fillna(0) / labs["max_points"] * 100
    num_kept = labs["assignment"].nunique() - LABS_DROPPED
    return percents.groupby(labs["uni"]).apply(lambda student: student.nlargest(num_kept).mean())


def attendance_percent(labs_attended: pd.Series) -> pd.Series:
    """Each student's lab attendance percentage, from the number of labs attended."""

    return labs_attended.clip(upper=LABS_ATTENDED_FOR_FULL_CREDIT) / LABS_ATTENDED_FOR_FULL_CREDIT * 100


def final_grades(scores: pd.DataFrame, labs_attended: pd.Series) -> pd.DataFrame:
    """Each category's percentage and the weighted Final Grade (0-100) for every student in `scores`. Students missing from a category get zero for it."""

    students = pd.Index(scores["uni"].unique(), name="uni")
    grades = pd.DataFrame(
        {
            "Homework": homework_percent(scores),
            "Tests": weighted_tests_percent(scores),
            "Lab exercises": lab_exercise_percent(scores),
            "Lab attendance": attendance_percent(labs_attended),
        }
    )
    grades = grades.reindex(students).fillna(0)
    grades["Final Grade"] = (
        grades["Homework"] * HOMEWORK_WEIGHT
        + grades["Tests"] * TEST_WEIGHT
        + grades["Lab exercises"] * LAB_EXERCISE_WEIGHT
        + grades["Lab attendance"] * LAB_ATTENDANCE_WEIGHT
    ) / 100
    return grades


def _assignment_order(assignment: str) -> tuple:
    """Sorts by homework, projects, tests, then labs, in number order."""

    category = categorize(assignment)
    groups = [assignment.startswith("Project"), category in TEST_NAMES, category == "lab"]
    return (*reversed(groups), [int(number) for number in re.findall(r"\d+", assignment)], assignment)


def scores_by_assignment(scores: pd.DataFrame, labs_attended: pd.Series) -> pd.DataFrame:
    """Each student's points on every assignment and test, for looking into a grade. Blank means not submitted."""

    names = sorted(scores["assignment"].unique(), key=_assignment_order)
    labels = scores["assignment"] + " (out of " + scores["max_points"].map("{:g}".format) + ")"
    table = scores.assign(label=labels).pivot(index="uni", columns="label", values="score")
    ordered = labels.groupby(scores["assignment"]).unique().loc[names].explode()
    return table[ordered.tolist()].assign(**{"Labs attended": labs_attended}).sort_index()
