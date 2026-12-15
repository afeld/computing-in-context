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

[`grading/`](grading/) computes the SIPA sections' final grades, following the grading policy on the combined CourseWorks course's Course Information page. It pulls scores from CourseWorks (Canvas), applies the late policy, and writes `pages/tmp/final_grades.csv` for [`curve.ipynb`](pages/curve.ipynb).

1. In CourseWorks, go to Account → Settings → New Access Token and create a token.
1. Lab attendance comes from the "SIPA" tabs of the lab staffing and attendance Google Sheet, through [gspread](https://docs.gspread.org/). [Create an OAuth client ID](https://docs.gspread.org/en/latest/oauth2.html#for-end-users-using-oauth-client-id) in a Google Cloud project that your Columbia account can use, and save it as `~/.config/gspread/computing_in_context_credentials.json`. This is separate from gspread's default `credentials.json`, since an OAuth client can be limited to its own Google organization.
1. Run:

   ```sh
   CANVAS_API_TOKEN=<token> uv run python grading/cli.py
   ```

   The first run opens a browser to log in to Google. Use an account that can see the attendance sheet. The login is saved in `~/.config/gspread/computing_in_context_authorized_user.json`.

The script prints which assignments it used, missing scores, students without attendance records, and work rejected under the late policy, which should be zeroed in Gradescope so students see it.

If the first-half scores haven't made it from Gradescope to CourseWorks, pass a Gradescope "Download Grades" export from the combined course with `--first-half-csv <path>`.

Each semester, update the course IDs and attendance sheet in [`grading/cli.py`](grading/cli.py), and check the weights and assignment name patterns in [`grading/grades.py`](grading/grades.py) against the syllabus.
