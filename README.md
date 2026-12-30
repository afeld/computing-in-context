# Computing in Context course site

[![Documentation Status](https://readthedocs.org/projects/computing-in-context/badge/?version=latest)](https://computing-in-context.afeld.me/?badge=latest)

Built using [Jupyter Book](https://jupyterbook.org/).

## Setup

1. Clone this repository.
1. From this repository directory, run:

   ```sh
   make setup
   ```

## [Running the site locally](https://jupyterbook.org/stable/get-started/build-websites/#running-jupyter-book-start)

```sh
make site
```

## [Starting JupyterLab](https://jupyterlab.readthedocs.io/en/stable/getting_started/starting.html)

```sh
make lab
```

## Slides

The slides are built using [nbconvert](https://nbconvert.readthedocs.io/en/latest/usage.html#convert-revealjs).

On the site, [myst-slides](https://github.com/afeld/myst-slides) publishes a deck for each notebook with slide metadata and adds a "View as slides" link to its page. Its nbconvert settings are in `pages/jupyter_nbconvert_config.py`, which `make slides` doesn't use, so keep the two in sync.

### Presenting

```sh
make slides notebook=[file]
```

For example:

```sh
make slides notebook=pages/lecture_15.ipynb
```

### Creating/editing

Most of the notebooks in this repository are also slide decks, with the Slide Type specified as cell metadata. In JupyterLab:

![Slide type selection](pages/img/slide_type.png)

In general, the presentations are organized as:

- One intro Slide per topic, then Sub-Slides that go into details
- Slides have an H2, while Sub-Slides have an H3+

Easiest to understand this by viewing the presentation.

## Merging notebooks

[nbmerge](https://github.com/jbn/nbmerge?tab=readme-ov-file#usage) seems to be easier than copying across them.

## Final grades

[`grading/`](grading/) computes the SIPA sections' final grades, following the grading policy on the combined CourseWorks course's Course Information page. Scores come from Gradescope, aside from the end-of-term test, which is given in CourseWorks (Canvas). It compares them to what's posted in CourseWorks, applies the late policy, and writes `pages/tmp/final_percentages.csv` for [`curve.ipynb`](pages/curve.ipynb).

1. In CourseWorks, go to Account → Settings → New Access Token and create a token.
1. In the lab staffing and attendance Google Sheet, download each SIPA tab (`SIPA 1`, `SIPA 2`) via File → Download → Comma Separated Values.
1. Each half of the semester has its own Gradescope course. In both, go to Assignments → Download Grades → Download CSV. Download them again after any regrades, since the script uses whatever's in the files. Enter any extensions in Gradescope first, since its lateness is measured from each student's own deadline.
1. Run:

   ```sh
   CANVAS_API_TOKEN=<token> uv run python grading/cli.py \
      --attendance <SIPA 1 CSV> \
      --attendance <SIPA 2 CSV> \
      --gradescope <combined course CSV> \
      --gradescope <SIPA course CSV>
   ```

The script checks the data along the way. Errors, such as duplicate scores, a missing assignment, ungraded work, a score that's different in CourseWorks, or a student without an attendance record, stop it before anything is written. Warnings, such as grades that haven't been posted to CourseWorks, are printed in yellow and the run continues.

Work that wasn't submitted counts as zero, so it doesn't need a score in Gradescope. Work that was submitted but not graded stops the script. So does work excused in CourseWorks, since Gradescope doesn't know about it.

After it runs:

1. Review what it printed, including any warnings:
   - **Assignments used:** confirm every assignment that should count is listed.
   - **Not submitted:** check for anyone unexpected.
   - **Rejected under the late policy:** labs aren't accepted late at all, so check the `lateness` column for near misses. Zero the rejected work in Gradescope, so students see it, and the data stays consistent.
1. To look into a student's grade, open `pages/tmp/assignment_scores.csv`. It has their points on every assignment and test, and the number of labs they attended. Blank means not submitted, and late work that was rejected is 0.
1. If anything changed, run the script again.
1. Open [`pages/curve.ipynb`](pages/curve.ipynb) (`make lab`) and run all cells. It reads `pages/tmp/final_percentages.csv`, adjusts the letter grade cutoffs to meet SIPA's GPA range, and writes `pages/tmp/letter_grades.csv` with each UNI's letter grade.
1. Commit `curve.ipynb`, so the published site shows the new cutoffs to students. The scores stay out of Git, since `tmp/` is ignored.
1. Upload `pages/tmp/letter_grades.csv` to SSOL, via Submit Grades to SSOL in CourseWorks.

Each semester, update the course IDs in [`grading/cli.py`](grading/cli.py), and check the weights and assignment name patterns in [`grading/grades.py`](grading/grades.py) against the syllabus.
