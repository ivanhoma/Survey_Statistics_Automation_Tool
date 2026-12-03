# Survey cross tables

A small Python/pandas library, with no UI. One source row represents one respondent.
Supports single choice and multiple choice, including open text attached to an option.

## Run

Requires Python 3.10+.

```sh
python -m pip install --upgrade -r requirements.txt
python main.py
python -m unittest discover -s tests -v
```

Edit `SOURCE`, `ROW_QUESTIONS` and `COLUMN_QUESTIONS` in `main.py`. The example
uses the supplied workbook and creates every combination of the two question
sets. All pairs are saved in `outputs/cross_tables.xlsx` in the reference layout.
Survey inputs and reference documents are kept locally and are not included in
this repository. Set `SOURCE` to your own workbook before running the program.
Set `EXPORT_LONG_CSV = True` to also save the earlier `outputs/combined_tables.csv` format.
Set `EXPORT_INDIVIDUAL = True` to also save separate CSVs for each pair.
Existing files with the same names are replaced; older separate CSVs are left in place.
All results are also pandas objects, so exporting is optional.

## Excel layout (like cross.xlsx)

Running `main.py` also creates `outputs/cross_tables.xlsx` with sheets
`АбсЗнач` (counts) and `Проценты` (column percentages). Row questions are
stacked vertically, and column questions form grouped banners across the top.
Each question or matrix item begins with a `База` row containing respondent
counts. Questions in `MEAN_QUESTIONS` also have a `Среднее` row. The percentage sheet includes `Всего%` and `Всего` columns; the count
sheet includes `Всего`. Headers and question labels are merged and wrapped,
and panes are frozen. You can call the exporter yourself:

```python
survey.export_excel("outputs/cross_tables.xlsx", ROW_QUESTIONS, COLUMN_QUESTIONS)
```

Overall columns use all respondents in the row question's base, including those
who did not answer a banner question. Each banner uses its pair-specific base,
shown above its cells. Percentages are numeric Excel percentages; zero bases
produce blank percentages. Multiple choice percentages can exceed 100% in sum.
Matrix items are separate single-choice blocks grouped under their parent.
All items share the matrix's full answer list in the same order, including zero
counts for options not selected in an item. Vertical borders separate column
question groups from the merged headers to the bottom of both sheets, matching
the horizontal row separators.
Means are ordinary numbers on both sheets, formatted with two decimal places;
the extra overall count column on the percentage sheet is blank for mean rows.
Score groupings and explicit missing answer categories are not automatically added.

## Answer order, numeric means, and table questions

Edit these settings in `main.py`:

```python
MEAN_QUESTIONS = ["Q9", "Q13"]
MATRIX_QUESTIONS = ["Q14", "Q20", "Q27"]
ANSWER_ORDERS = {
    "Q5": ["Ни одного", "1–3", "4–10", "11–30", "Более 30"],
    "Q23": ["Да", "Скорее да", "Скорее нет", "Нет", "Затрудняюсь ответить"],
}
```

**Automatic answer order.** Inferred answers sort by the first number in their
label, ascending. At the smallest number, word-led answers come before number-led
ones (`Менее 1 года`, `1–3 года`). At other equal numbers, number-led answers
come first (`15–20 лет`, `Более 15 лет`). Answers without numbers come last,
keeping their original order. Decimal points, decimal commas, and signed numbers
are supported. The same order is used in row answers, column banners, and CSVs.
Explicit `Question.options` and explicit multiple-choice column mappings retain
their supplied order.

**Manual answer order.** `ANSWER_ORDERS` takes priority over automatic order.
Use exact string labels from the printed cross tables, including punctuation
and decimals (e.g. Q13 uses `"4.0"`, not `"4"`). Listed answers come first;
unlisted answers follow in their existing order. Listed answers absent from the
data appear with zero counts, so check spelling carefully. Duplicate or blank
labels and unknown question IDs raise an error. Use a parent key such as `"Q14"`
to set one order for the entire matrix. An order specified for an individual
item such as `"Q14.2"` also applies to the entire matrix. Conflicting parent or
item orders raise an error so rows always stay aligned.

**Means.** `MEAN_QUESTIONS` selects numeric single-choice questions for additional
mean rows. A matrix parent selects all its items. Answers must be entirely numeric;
ranges such as `1–3` or text such as `Более 15 лет` raise an error, rather than
being assigned guessed scores. Decimal commas are accepted. Means use individual
respondents' answers, not an unweighted average of the available answer options.
Missing answers are excluded from means even when an explicit eligibility rule
includes those respondents in the base. Empty groups have blank means. Filters
and pair-specific banner bases apply as usual; overall Excel means include all
respondents answering the row question, even if they skipped a banner question.

**Table questions.** `MATRIX_QUESTIONS` forces the listed source groups to be
read as matrix items even if their wording is not recognized automatically. The
shared prompt is cut at the last common **spaced dash** boundary, preserving
dashes inside the prompt or the remaining item labels. For example, headers
`Question - explanation - Topic A - details` and
`Question - explanation - Topic B - details` produce the shared prompt
`Question - explanation` and item labels `Topic A - details` / `Topic B - details`.
The shared prompt appears once in a merged Excel cell. For a format where a
shared prefix is also part of the item wording, define explicit `Question`
objects with `parent_label` and `item_label`.
The shared answer list includes answers from all source items, even when an
individual item is excluded from reporting. Each item still keeps its own
respondent base. Choices absent from every source item can be added through
`ANSWER_ORDERS` or explicit `Question.options`.

These settings are also available through the library:

```python
survey = Survey.from_file(
    "responses.xlsx",
    mean_questions=MEAN_QUESTIONS,
    matrix_questions=MATRIX_QUESTIONS,
    answer_orders=ANSWER_ORDERS,
)
table = survey.crosstab("Q13", "Q12")
print(table.statistics)          # Index: "mean"; columns: banner answers.
print(table.overall_statistics)  # Overall mean within this pair's base.
```

For an existing DataFrame, pass `matrix_questions` to `infer_questions`, then
pass `mean_questions` and `answer_orders` to `Survey(data, questions, ...)`.
Individual CSV export includes separate `_statistics.csv` and
`_overall_statistics.csv` files when means are enabled. Counts, percentages,
and the combined long CSV contain only answer categories; statistics remain
separate so they cannot be mistaken for counts or percentages.

The combined CSV has one row per pair of answer options, with question IDs,
question texts, answer labels, `count`, `percent`, `percentage_base`, `row_base`,
`column_base`, `overall_base`, and `normalize`. Zero counts are included, and
undefined percentages are blank. Different question bases remain separate.
You can also build the combined DataFrame directly:

```python
combined = survey.combine_tables(results)
combined.to_csv("combined_tables.csv", index=False, encoding="utf-8-sig")
```

On Windows, to use this project's virtual environment explicitly:

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

The requirements constrain pandas and NumPy to a compatible combination.
If an existing environment reports `numpy.dtype size changed`, run the upgrade
command using that same environment's Python executable, then restart any running
Python console or notebook kernel.

```python
from survey_analysis import Survey

survey = Survey.from_file("responses.xlsx", exclude=["Q16", "Q19"])
print(survey.question_summary())
tables = survey.cross(["Q1", "Q6"], ["Q2", "Q12"], normalize="column")
t = tables["Q6", "Q12"]
counts = t.absolute
percentages = t.relative.round(1)  # 0 to 100, not fractions
exact_percentage_bases = t.denominators
```

## Bases and percentages

By default, a respondent enters a pair's base only if they answered **both**
questions. For a multiple choice question, at least one nonempty option counts
as an answer. This automatically excludes skipped questions and adjusts each
cross table separately. Blank cells alone cannot distinguish a routed skip from
item nonresponse; explicit eligibility rules are supported for that reason.

For each cell, the numerator counts respondents selecting both options once.
Choose the denominator using `normalize`:

| Mode | Denominator |
| --- | --- |
| `column` (default) | Respondents in that column option who are in the pair's base |
| `row` | Respondents in that row option who are in the pair's base |
| `total` | All respondents in the pair's base |

`row_base` and `column_base` report respondent counts for each option, while
`overall_base` counts unique respondents in the pair. These are **not** sums
of cell counts. Multiple choice options can overlap, so percentages can sum to
more than 100%. Zero denominators yield `NaN` percentages, rather than 0%.
Unselected options in the schema remain visible with zero counts.

To include everyone eligible for a question, including eligible nonresponders,
define `eligible` on its `Question`. This replaces that question's default
answered mask; the other question still uses its own base rule. Selections
outside explicit eligibility are excluded. A `respondents` filter can further
restrict any table. Masks must be boolean Series aligned to `survey.data.index`
(reset to zero-based row positions when loaded).

## Source layout and explicit schemas

Automatic inference supports the supplied export's numbered headings:

- `2. Question text`: one column containing single choice answers.
- `1. Question text - Option`: multiple columns, one per option. A nonblank
  cell means selected, even when its content is an open write-in.
- Metadata columns without numbered headings are ignored.

Inference cannot reliably identify every question type. Review
`question_summary()` and explicitly exclude unwanted questions and free text.
Numbered groups with just one source column are treated as single choice;
define a one-option multiple choice question explicitly if needed.
Recognized matrix prompts become separate single-choice items (`Q14.1`,
`Q14.2`, etc.). Selecting `Q14` in either set passed to `cross()` includes all
its items; an individual item can also be selected. Use an item ID with
`crosstab()`. Each item has its own respondent base. Explicit schemas are more
reliable for unrecognized formats. A scale included in your lists is treated as
categorical answers, with means added when selected in `MEAN_QUESTIONS`. A free-text question included
in your lists will have one category per distinct answer.
The XLSX question numbering differs from the questionnaire DOCX; the example
uses XLSX numbering. Scale scores and geographic coding mentioned in
the accompanying requirements are outside this single/multiple-choice scope.

For other layouts or full control, supply `Question` objects:

```python
from survey_analysis import Question, Survey

questions = [
    Question("Q2", "Experience", "single", "experience",
             options=["Under 1 year", "1–3 years", "4+ years"]),
    Question("Q3", "Workplace", "single", "workplace",
             recode={"State institution": "State institution"},
             other_label="Other"),
    Question("Q6", "Age groups", "multiple",
             {"children": "Children", "adults": "Adults", "other_text": "Other"},
             eligible=lambda df: df["has_patients"].eq("Yes")),
]
survey = Survey.from_file("responses.csv", questions, sep=";", encoding="utf-8-sig")
table = survey.crosstab("Q6", "Q3", normalize="column")
```

For binary option columns use `selected_values=[1]` (otherwise even zero is
nonblank). For multiple answers in one cell use
`Question("Q1", "Interests", "multiple", "interests", separator=";")`.
Separators are literal; duplicate selections within one cell count once. Do not
use a delimiter that also occurs inside an answer. Automatic inference never
splits answers on commas, because survey options and write-ins contain commas.

Single choice strings are trimmed; distinct write-ins remain separate categories
unless you supply a `recode` mapping. With `other_label`, every unmapped nonempty
value goes into that category. Otherwise unmapped values remain unchanged.
Missing values always remain missing. When `options` is given, any unlisted
observed value raises an error to prevent silent losses. Values use string labels.
For multiple choice column schemas, option order follows the column mapping.
Unknown/nonanswer codes such as `-99` must be cleaned or recoded by the caller.
For text-preserving CSV import, pass `dtype=str, keep_default_na=False` if literal
responses like `NA` must not be interpreted as missing by pandas.

## Open text and filters

```python
# Multiple choice write-ins count under the source column's option label.
# Original values remain unchanged and can be reviewed separately.
text = survey.open_answers("Q6", "other_text")

table = survey.crosstab(
    "Q6", "Q3", normalize="row",
    respondents=lambda df: df["experience"].eq("4+ years"),
)
```

The library does not deduplicate respondents, apply weights, perform significance
tests, or infer survey routing from the wording of questions. Change the input
DataFrame or schema and construct a new `Survey` to recompute its encoded data.
