"""Respondent-based cross tables for single and multiple choice surveys."""

from dataclasses import dataclass, field
from copy import copy
from math import isfinite
from pathlib import Path
from typing import Callable, Literal, Mapping, Sequence
import re

import pandas as pd


Mask = pd.Series | Callable[[pd.DataFrame], pd.Series]


@dataclass
class Question:
    """Explicit schema; columns maps source column names to option labels for multi."""

    id: str
    label: str
    kind: Literal["single", "multiple"]
    columns: str | Mapping[str, str]
    options: Sequence[str] | None = None
    separator: str | None = None  # Only for multiple choices stored in one cell.
    selected_values: Sequence | None = None  # E.g. [1, True] for binary columns.
    recode: Mapping[str, str] | None = None
    other_label: str | None = None  # Group unmapped single choices, if desired.
    eligible: Mask | None = None
    parent_label: str | None = None  # Shared prompt for a matrix item.
    item_label: str | None = None


@dataclass
class CrossTable:
    row_question: str
    column_question: str
    absolute: pd.DataFrame
    relative: pd.DataFrame
    denominators: pd.DataFrame
    row_base: pd.Series
    column_base: pd.Series
    overall_base: int
    normalize: str
    statistics: pd.DataFrame = field(default_factory=pd.DataFrame)
    overall_statistics: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))

    def to_csv(self, directory: str | Path) -> None:
        """Save counts, percentages, exact bases and optional statistics as UTF-8 CSV."""
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        prefix = re.sub(r"[^\w.-]+", "_", f"{self.row_question}_by_{self.column_question}")
        for name, frame in (("counts", self.absolute), ("percent", self.relative),
                            ("bases", self.denominators)):
            frame.to_csv(directory / f"{prefix}_{name}.csv", encoding="utf-8-sig")
        if not self.statistics.empty:
            self.statistics.to_csv(directory / f"{prefix}_statistics.csv", encoding="utf-8-sig")
            self.overall_statistics.to_csv(directory / f"{prefix}_overall_statistics.csv",
                                           encoding="utf-8-sig")


def _clean(value):
    if pd.isna(value):
        return None
    value = str(value).strip()
    return value or None


def order_answers(labels: Sequence[str]) -> list[str]:
    """Sort on the first number; keep nonnumeric answers in their source order."""
    numbers = [re.search(r"[+-]?(?:\d+(?:[.,]\d+)?|[.,]\d+)", label) for label in labels]
    minimum = min((float(m[0].replace(",", ".")) for m in numbers if m), default=0)

    def key(item):
        label, match = item
        if match is None:
            return (1, 0, 0)
        number = float(match[0].replace(",", "."))
        starts_with_number = bool(re.match(r"\s*[+-]?(?:\d|[.,]\d)", label))
        # Under/less-than at the lowest boundary, over/more-than at later ones.
        tie = int(starts_with_number) if number == minimum else int(not starts_with_number)
        return (0, number, tie)

    # Python's stable sort preserves original order when keys are equal.
    return [label for label, _ in sorted(zip(labels, numbers), key=key)]


def _common_header_parts(columns: Sequence[str]) -> tuple[str, list[str]] | None:
    """Find the last shared prefix ending at a spaced dash, never mid-word."""
    first = columns[0]
    boundaries = list(re.finditer(r"\s+[-–—]\s+", first))
    for match in reversed(boundaries):
        prefix = first[:match.end()]
        if all(c.startswith(prefix) and c[len(prefix):].strip() for c in columns):
            return first[:match.start()].strip(), [c[len(prefix):].strip() for c in columns]
    return None


def _numeric_answer(label: str) -> float:
    if not re.fullmatch(r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?", label):
        raise ValueError(f"Expected a purely numeric answer, got {label!r}.")
    value = float(label.replace(",", "."))
    if not isfinite(value):
        raise ValueError(f"Expected a finite numeric answer, got {label!r}.")
    return value


class Survey:
    """One row per respondent; no weights or automatic deduplication."""

    def __init__(self, data: pd.DataFrame, questions: Sequence[Question], *,
                 mean_questions: Sequence[str] = (),
                 answer_orders: Mapping[str, Sequence[str]] | None = None):
        if not data.columns.is_unique:
            raise ValueError("Source column names must be unique.")
        self.data = data.reset_index(drop=True).copy()
        self.questions = {q.id: q for q in questions}
        if len(self.questions) != len(questions):
            raise ValueError("Question IDs must be unique.")
        self._encoded = {}
        for q in questions:
            self._encoded[q.id] = self._encode(q)
        # Matrix orders are synchronized across items below.
        orders = answer_orders or {}
        for question_id in orders:
            self.resolve_questions([question_id])
        for q in questions:
            preferred = orders.get(q.id, orders.get(q.id.rsplit(".", 1)[0]))
            if preferred is not None:
                if isinstance(preferred, str):
                    raise ValueError(f"{q.id}: answer order must be a list of labels, not a string.")
                preferred = list(preferred)
                if (any(not isinstance(v, str) or not v.strip() for v in preferred)
                        or len(set(preferred)) != len(preferred)):
                    raise ValueError(f"{q.id}: answer order must contain unique nonempty string labels.")
                membership, eligible = self._encoded[q.id]
                labels = preferred + [v for v in membership.columns if v not in preferred]
                self._encoded[q.id] = (membership.reindex(columns=labels, fill_value=False), eligible)
        matrix_groups = {}
        for q in questions:
            if q.kind == "single" and "." in q.id:
                matrix_groups.setdefault(q.id.rsplit(".", 1)[0], []).append(q)
        for parent, items in matrix_groups.items():
            configured = [list(orders[key]) for key in [parent, *(q.id for q in items)]
                          if orders.get(key) is not None]
            if configured and any(order != configured[0] for order in configured[1:]):
                raise ValueError(
                    f"{parent}: matrix items must share one answer order. "
                    f"Set answer_orders[{parent!r}] and remove conflicting item orders."
                )
            shared = order_answers(list(dict.fromkeys(
                label for q in items for label in self._encoded[q.id][0].columns)))
            # Preserve an explicitly supplied schema order, unless overridden.
            preferred = (configured[0] if configured else
                         next((list(q.options) for q in items if q.options is not None), []))
            labels = preferred + [label for label in shared if label not in preferred]
            for q in items:
                membership, eligible = self._encoded[q.id]
                self._encoded[q.id] = (membership.reindex(columns=labels, fill_value=False), eligible)
        self._numeric_values = {}
        for question_id in self.resolve_questions(mean_questions):
            q = self.questions[question_id]
            if q.kind != "single":
                raise ValueError(f"{question_id}: mean requires a single-choice numeric question.")
            membership, _ = self._encoded[question_id]
            try:
                scores = pd.Series([_numeric_answer(v) for v in membership.columns],
                                   index=membership.columns, dtype=float)
            except ValueError as error:
                raise ValueError(f"{question_id}: cannot calculate mean. {error}") from error
            self._numeric_values[question_id] = membership.astype(float).dot(scores).where(
                membership.any(axis=1))

    @classmethod
    def from_file(cls, path: str | Path, questions: Sequence[Question] | None = None,
                  *, sheet_name: str | int = 0, exclude: Sequence[str] = (),
                  mean_questions: Sequence[str] = (), matrix_questions: Sequence[str] = (),
                  answer_orders: Mapping[str, Sequence[str]] | None = None,
                  **read_options) -> "Survey":
        """Read XLSX/CSV with optional numeric means, matrix IDs and answer orders.

        CSV defaults to UTF-8 BOM; pass sep/encoding as needed.
        """
        path = Path(path)
        if path.suffix.lower() == ".xlsx":
            data = pd.read_excel(path, sheet_name=sheet_name, **read_options)
        elif path.suffix.lower() == ".csv":
            read_options.setdefault("encoding", "utf-8-sig")
            data = pd.read_csv(path, **read_options)
        else:
            raise ValueError("Expected an .xlsx or .csv file.")
        if not isinstance(data, pd.DataFrame):
            raise ValueError("Select one sheet, not sheet_name=None.")
        if questions is None:
            questions = infer_questions(data, exclude=exclude, matrix_questions=matrix_questions)
        elif matrix_questions:
            raise ValueError("matrix_questions is only used with automatic inference.")
        return cls(data, questions, mean_questions=mean_questions, answer_orders=answer_orders)

    def _encode(self, q: Question) -> tuple[pd.DataFrame, pd.Series]:
        if q.kind not in ("single", "multiple"):
            raise ValueError(f"{q.id}: unsupported question kind {q.kind!r}")
        if q.kind == "single" and not isinstance(q.columns, str):
            raise ValueError(f"{q.id}: single choice needs one source column.")
        if q.kind == "multiple" and isinstance(q.columns, str) and not q.separator:
            raise ValueError(f"{q.id}: specify separator for choices in one cell.")
        if q.other_label is not None and q.recode is None:
            raise ValueError(f"{q.id}: other_label requires a recode mapping.")

        if isinstance(q.columns, str):
            values = self.data[q.columns].map(_clean)
            if q.kind == "single":
                if q.recode is not None:
                    values = values.map(lambda v: None if pd.isna(v) else
                                        q.recode.get(v, q.other_label if q.other_label is not None else v))
                observed = list(dict.fromkeys(values.dropna()))
                labels = list(q.options) if q.options is not None else order_answers(observed)
                unknown = set(observed) - set(labels)
                if unknown:
                    raise ValueError(f"{q.id}: values missing from options: {sorted(unknown)}")
                membership = pd.DataFrame({v: values.eq(v) for v in labels}, index=self.data.index)
                answered = values.notna()
            else:
                selections = values.map(lambda v: list(dict.fromkeys(
                    token.strip() for token in v.split(q.separator) if token.strip())) if pd.notna(v) else [])
                observed = list(dict.fromkeys(v for choices in selections for v in choices))
                labels = list(q.options) if q.options is not None else order_answers(observed)
                if set(observed) - set(labels):
                    raise ValueError(f"{q.id}: selections missing from options.")
                membership = pd.DataFrame({v: selections.map(lambda a: v in a) for v in labels},
                                          index=self.data.index)
                answered = selections.map(bool)
        else:
            labels = list(q.columns.values())
            membership = pd.DataFrame(index=self.data.index)
            for source, label in q.columns.items():
                raw = self.data[source]
                selected = (raw.isin(q.selected_values) if q.selected_values is not None
                            else raw.map(_clean).notna())
                membership[label] = selected
            answered = membership.any(axis=1)
            if q.options is not None:
                raise ValueError(f"{q.id}: for option columns, order options in the columns mapping.")
        if len(labels) != len(set(labels)):
            raise ValueError(f"{q.id}: option labels must be unique.")
        eligible = answered
        if q.eligible is not None:
            eligible = q.eligible(self.data) if callable(q.eligible) else q.eligible
            if not isinstance(eligible, pd.Series) or not eligible.index.equals(self.data.index):
                raise ValueError(f"{q.id}: eligibility must be a Series aligned to survey.data.index.")
            if eligible.isna().any() or not pd.api.types.is_bool_dtype(eligible.dtype):
                raise ValueError(f"{q.id}: eligibility must contain only booleans, without missing values.")
        membership = membership.astype(bool).mul(eligible, axis=0).astype(bool)
        membership.columns.name = q.id
        return membership, eligible.astype(bool)

    def question_summary(self) -> pd.DataFrame:
        """Review schema and question-specific bases before selecting cross sets."""
        return pd.DataFrame([
            {"id": q.id, "label": q.label, "kind": q.kind,
             "options": len(self._encoded[q.id][0].columns),
             "base": int(self._encoded[q.id][1].sum()),
             "answered": int(self._encoded[q.id][0].any(axis=1).sum())}
            for q in self.questions.values()
        ]).set_index("id")

    def open_answers(self, question: str, source_column: str) -> pd.DataFrame:
        """Retrieve original nonempty text, with source row positions (zero based)."""
        q = self.questions[question]
        sources = [q.columns] if isinstance(q.columns, str) else list(q.columns)
        if source_column not in sources:
            raise ValueError("The column does not belong to this question.")
        values = self.data[source_column]
        return values[values.map(_clean).notna()].rename("text").to_frame().rename_axis("respondent_row")

    def crosstab(self, rows: str, columns: str, *,
                 normalize: Literal["column", "row", "total"] = "column",
                 respondents: Mask | None = None) -> CrossTable:
        """Count each respondent once per option pair; percentages are 0..100.

        Default bases require an answer to BOTH questions. Explicit eligibility
        replaces the answered mask for that question. Multiple choice totals can
        exceed 100%; denominators count people, never the number of selections.
        """
        if normalize not in ("column", "row", "total"):
            raise ValueError("normalize must be 'column', 'row', or 'total'.")
        left, left_valid = self._encoded[rows]
        right, right_valid = self._encoded[columns]
        valid = left_valid & right_valid
        if respondents is not None:
            mask = respondents(self.data) if callable(respondents) else respondents
            if (not isinstance(mask, pd.Series) or not mask.index.equals(self.data.index)
                    or mask.isna().any() or not pd.api.types.is_bool_dtype(mask.dtype)):
                raise ValueError("respondents must be an aligned boolean Series without missing values.")
            valid &= mask
        left = left.loc[valid].astype("int64")
        right = right.loc[valid].astype("int64")
        absolute = left.T.dot(right)
        row_base = left.sum().rename("base")
        column_base = right.sum().rename("base")
        overall_base = int(valid.sum())
        denominators = pd.DataFrame(overall_base, index=absolute.index, columns=absolute.columns)
        if normalize == "column":
            for column in denominators:
                denominators[column] = int(column_base[column])
        elif normalize == "row":
            for row in denominators.index:
                denominators.loc[row, :] = int(row_base[row])
        relative = absolute.div(denominators.where(denominators.ne(0))).mul(100)
        table = CrossTable(rows, columns, absolute, relative, denominators,
                           row_base, column_base, overall_base, normalize)
        if rows in self._numeric_values:
            numbers = self._numeric_values[rows].loc[valid]
            means = [numbers.loc[right[column].astype(bool)].mean() for column in right]
            table.statistics = pd.DataFrame([means], index=["mean"], columns=absolute.columns)
            table.overall_statistics = pd.Series({"mean": numbers.mean()})
        return table

    def cross(self, row_questions: Sequence[str], column_questions: Sequence[str],
              **options) -> dict[tuple[str, str], CrossTable]:
        """Cross both sets, expanding matrix parent IDs into single-choice items."""
        row_questions = self.resolve_questions(row_questions)
        column_questions = self.resolve_questions(column_questions)
        return {(row, column): self.crosstab(row, column, **options)
                for row in row_questions for column in column_questions}

    def resolve_questions(self, question_ids: Sequence[str]) -> list[str]:
        """Resolve explicit item IDs or matrix parents, preserving selection order."""
        resolved = []
        unknown = []
        for question_id in question_ids:
            matches = ([question_id] if question_id in self.questions else
                       [key for key in self.questions if key.startswith(question_id + ".")])
            if not matches:
                unknown.append(question_id)
            for key in matches:
                if key not in resolved:
                    resolved.append(key)
        if unknown:
            raise ValueError(
                f"Unknown or excluded question IDs: {', '.join(unknown)}. "
                "Check EXCLUDE and survey.question_summary() for available IDs."
            )
        return resolved

    def combine_tables(self, tables: Mapping[tuple[str, str], CrossTable]) -> pd.DataFrame:
        """One row per option pair, with counts, percentages and respondent bases.

        Includes zero cells and undefined percentages. Tables keep their original
        order and normalization; counts from different questions are not summed.
        """
        columns = ["row_question", "row_question_text", "row_answer",
                   "column_question", "column_question_text", "column_answer",
                   "count", "percent", "percentage_base", "row_base",
                   "column_base", "overall_base", "normalize"]
        records = []
        for table in tables.values():
            for row in table.absolute.index:
                for column in table.absolute.columns:
                    records.append([
                        table.row_question, self.questions[table.row_question].label, row,
                        table.column_question, self.questions[table.column_question].label, column,
                        int(table.absolute.loc[row, column]), table.relative.loc[row, column],
                        int(table.denominators.loc[row, column]), int(table.row_base.loc[row]),
                        int(table.column_base.loc[column]), table.overall_base, table.normalize,
                    ])
        return pd.DataFrame(records, columns=columns)

    def export_excel(self, path: str | Path, row_questions: Sequence[str],
                     column_questions: Sequence[str], *, respondents: Mask | None = None) -> Path:
        """Export banner-style sheets АбсЗнач and Проценты, as in cross.xlsx.

        Each question/item starts with a respondent base row. Percentage cells
        use column bases, while overall totals use the row question's own base.
        Missing percentages are blank. Excel stores percentages as fractions.
        """
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter

        rows = self.resolve_questions(row_questions)
        columns = self.resolve_questions(column_questions)
        if not rows or not columns:
            raise ValueError("Select at least one row and one column question.")
        tables = self.cross(rows, columns, normalize="column", respondents=respondents)
        # Reuse cross-table filtering/validation for overall totals as well.
        totals = {q: self.crosstab(q, q, respondents=respondents) for q in rows}
        matrix_labels = {}
        parents = dict.fromkeys(q.rsplit(".", 1)[0] for q in self.questions if "." in q)
        for parent in parents:
            siblings = [item for key, item in self.questions.items() if key.startswith(parent + ".")]
            parts = _common_header_parts([item.label for item in siblings])
            for item, item_label in zip(siblings, parts[1] if parts else [item.label for item in siblings]):
                matrix_labels[item.id] = (item.parent_label or (parts[0] if parts else parent),
                                         item.item_label or item_label)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            for percent, sheet_name in ((False, "АбсЗнач"), (True, "Проценты")):
                first_banner = 6 if percent else 5  # Excel column number.
                width = first_banner - 1 + sum(len(self._encoded[q][0].columns) for q in columns)
                values = [[None] * width for _ in range(4)]
                values[3][3] = "Всего%" if percent else "Всего"
                if percent:
                    values[3][4] = "Всего"
                banner_spans = []
                offset = first_banner - 1
                for q in columns:
                    options = list(self._encoded[q][0].columns)
                    if not options:
                        continue
                    values[0][offset] = self.questions[q].label
                    values[3][offset:offset + len(options)] = options
                    banner_spans.append((offset + 1, offset + len(options)))
                    offset += len(options)

                blocks = []
                statistic_rows = []
                for q in rows:
                    total = totals[q]
                    start = len(values) + 1
                    parent = q.rsplit(".", 1)[0] if "." in q else None
                    label = self.questions[q].label
                    base = [None] * width
                    if parent:
                        base[0], base[1] = matrix_labels[q]
                    else:
                        base[0] = label
                    base[2:4] = ["База", total.overall_base]
                    if percent:
                        base[4] = total.overall_base
                    offset = first_banner - 1
                    for col in columns:
                        table = tables[q, col]
                        numbers = [int(v) for v in table.column_base]
                        base[offset:offset + len(numbers)] = numbers
                        offset += len(numbers)
                    values.append(base)
                    for answer in total.absolute.index:
                        count = int(total.row_base[answer])
                        line = [None] * width
                        line[2] = answer
                        line[3] = (count / total.overall_base if total.overall_base else None) if percent else count
                        if percent:
                            line[4] = count
                        offset = first_banner - 1
                        for col in columns:
                            table = tables[q, col]
                            numbers = (table.relative.loc[answer] / 100 if percent
                                       else table.absolute.loc[answer])
                            line[offset:offset + len(numbers)] = [
                                None if pd.isna(v) else float(v) if percent else int(v) for v in numbers
                            ]
                            offset += len(numbers)
                        values.append(line)
                    for statistic, value in total.overall_statistics.items():
                        line = [None] * width
                        line[2] = {"mean": "Среднее"}.get(statistic, statistic)
                        line[3] = None if pd.isna(value) else float(value)
                        offset = first_banner - 1
                        for col in columns:
                            numbers = tables[q, col].statistics.loc[statistic]
                            line[offset:offset + len(numbers)] = [
                                None if pd.isna(v) else float(v) for v in numbers
                            ]
                            offset += len(numbers)
                        values.append(line)
                        statistic_rows.append(len(values))
                    blocks.append((q, parent, start, len(values)))

                pd.DataFrame(values).to_excel(writer, sheet_name=sheet_name, index=False, header=False)
                sheet = writer.sheets[sheet_name]
                sheet.freeze_panes = f"{get_column_letter(first_banner)}5"
                sheet.sheet_view.showGridLines = False
                sheet.sheet_properties.pageSetUpPr.fitToPage = True
                sheet.page_setup.orientation = "landscape"
                sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
                sheet.page_setup.fitToWidth = 1
                sheet.page_setup.fitToHeight = 0
                sheet.print_title_rows = "1:4"
                sheet.print_options.horizontalCentered = True
                sheet.print_area = f"A1:{get_column_letter(width)}{len(values)}"
                header_fill = PatternFill("solid", fgColor="DCE6F1")
                base_fill = PatternFill("solid", fgColor="E8EEF5")
                line_color = Side(style="thin", color="C8D2DF")
                for row in sheet:
                    for cell in row:
                        cell.font = Font(name="Calibri", size=11)
                        cell.alignment = Alignment(vertical="center", horizontal="left" if cell.column <= 3 else "right",
                                                   wrap_text=True)
                        cell.number_format = "0"
                        # Treat all survey text literally, including values starting with '='.
                        if isinstance(cell.value, str):
                            cell.data_type = "s"
                for start, end in banner_spans:
                    sheet.merge_cells(start_row=1, start_column=start, end_row=3, end_column=end)
                for row in sheet.iter_rows(min_row=1, max_row=4):
                    for cell in row:
                        cell.fill = header_fill
                        cell.font = Font(name="Calibri", size=11, bold=True)
                        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                for q, parent, start, end in blocks:
                    if parent:
                        if end > start:
                            sheet.merge_cells(start_row=start, start_column=2, end_row=end, end_column=2)
                    else:
                        sheet.merge_cells(start_row=start, start_column=1, end_row=end, end_column=2)
                    for cell in sheet[start]:
                        cell.fill = base_fill
                        cell.font = Font(name="Calibri", size=11, bold=True)
                        cell.border = Border(top=line_color, bottom=line_color)
                    if percent:
                        for row in sheet.iter_rows(min_row=start + 1, max_row=end, min_col=4):
                            for cell in row:
                                if cell.column != 5:
                                    cell.number_format = "0.0%"
                for row in statistic_rows:
                    for cell in sheet[row]:
                        cell.font = Font(name="Calibri", size=11, italic=True)
                        if cell.column >= 4:
                            cell.number_format = "0.00"
                # Matrix parent labels span all selected consecutive items.
                pos = 0
                while pos < len(blocks):
                    _, parent, start, end = blocks[pos]
                    next_pos = pos + 1
                    if parent:
                        while next_pos < len(blocks) and blocks[next_pos][1] == parent:
                            end = blocks[next_pos][3]
                            next_pos += 1
                        if end > start:
                            sheet.merge_cells(start_row=start, start_column=1, end_row=end, end_column=1)
                    pos = next_pos
                # Separate question banners through the merged headers and all data rows.
                # Copy existing borders so row separators survive at intersections.
                for start, end in banner_spans:
                    for row in range(1, len(values) + 1):
                        for column, edge in ((start, "left"), (end, "right")):
                            cell = sheet.cell(row, column)
                            border = copy(cell.border)
                            setattr(border, edge, line_color)
                            cell.border = border
                for col, col_width in (("A", 30), ("B", 30), ("C", 65), ("D", 14)):
                    sheet.column_dimensions[col].width = col_width
                for col in range(5, width + 1):
                    sheet.column_dimensions[get_column_letter(col)].width = 19
                for row in range(1, 4):
                    sheet.row_dimensions[row].height = 36
                sheet.row_dimensions[4].height = 145
                for row in range(5, len(values) + 1):
                    text = str(sheet.cell(row, 3).value or "")
                    sheet.row_dimensions[row].height = min(409, max(30, 16 * (len(text) // 60 + 1)))
        return path


def infer_questions(data: pd.DataFrame, *, exclude: Sequence[str] = (),
                    matrix_questions: Sequence[str] = ()) -> list[Question]:
    """Infer the supplied numbered export format (not arbitrary survey formats).

    Numbered single columns are single choice. Groups with ' - option' headers
    are multiple choice unless the prompt explicitly requests one answer per
    item (matrix questions), which become individual single-choice questions.
    matrix_questions explicitly marks additional matrix parent IDs. Shared
    prompts end at the last common spaced dash boundary.
    Free-text single columns MUST be excluded manually.
    Inferred multiple choice columns use nonblank=selected, not 0/1 coding.
    """
    groups = {}
    for column in data.columns:
        match = re.match(r"^(\d+)\.\s*(.*)", str(column))
        if match:
            groups.setdefault(f"Q{match[1]}", []).append(column)
    questions = []
    unknown = set(matrix_questions) - set(groups)
    if unknown:
        raise ValueError(f"Unknown matrix question IDs: {', '.join(sorted(unknown))}")
    for question_id, columns in groups.items():
        if question_id in exclude:
            continue
        parts = _common_header_parts(columns)
        label = parts[0] if parts else columns[0]
        if len(columns) == 1 and question_id not in matrix_questions:
            # A dash inside a single question's wording is not an option separator.
            questions.append(Question(question_id, columns[0], "single", columns[0]))
        else:
            if question_id in matrix_questions or any(phrase in label.lower() for phrase in (
                "для каждого пункта", "по каждому пункту", "по каждому ресурсу",
                "one answer per", "one response per")):
                if parts is None:
                    raise ValueError(f"{question_id}: matrix headers need a common prompt followed by a spaced dash.")
                # Pool the full source matrix before excluding individual items.
                options = order_answers(list(dict.fromkeys(
                    value for column in columns for value in data[column].map(_clean).dropna())))
                for position, (column, item_label) in enumerate(zip(columns, parts[1]), start=1):
                    item_id = f"{question_id}.{position}"
                    if item_id not in exclude:
                        questions.append(Question(item_id, column, "single", column,
                                                  options=options,
                                                  parent_label=label, item_label=item_label))
                continue
            if parts is None:
                raise ValueError(f"{question_id}: ambiguous column group; define its schema explicitly.")
            options = dict(zip(columns, parts[1]))
            ranks = {v: i for i, v in enumerate(order_answers(list(options.values())))}
            questions.append(Question(question_id, label, "multiple",
                                      dict(sorted(options.items(), key=lambda item: ranks[item[1]]))))
    return questions
