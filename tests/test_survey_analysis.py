import tempfile
import unittest
from pathlib import Path

import pandas as pd

from survey_analysis import Question, Survey, infer_questions, order_answers


class CrossTableTests(unittest.TestCase):
    def setUp(self):
        self.data = pd.DataFrame({
            "group": ["A", "A", "B", "B", "B", None],
            "single": ["Yes", "No", "Yes", None, "No", "Yes"],
            "x": ["X", "X", None, None, None, "X"],
            "other": ["custom text", None, "different text", None, None, None],
        })
        self.questions = [
            Question("group", "Group", "single", "group", options=["A", "B", "C"]),
            Question("single", "Single", "single", "single"),
            Question("multi", "Multi", "multiple", {"x": "X", "other": "Other"}),
        ]
        self.survey = Survey(self.data, self.questions)

    def test_single_counts_and_pairwise_column_base(self):
        t = self.survey.crosstab("single", "group")
        self.assertEqual(t.overall_base, 4)
        self.assertEqual(t.column_base.tolist(), [2, 2, 0])
        self.assertEqual(t.absolute.loc["Yes", "B"], 1)
        self.assertEqual(t.relative.loc["Yes", "B"], 50)
        self.assertTrue(pd.isna(t.relative.loc["Yes", "C"]))

    def test_multiple_choice_uses_respondents_and_groups_write_ins(self):
        t = self.survey.crosstab("multi", "group")
        self.assertEqual(t.overall_base, 3)
        self.assertEqual(t.column_base.tolist(), [2, 1, 0])
        self.assertEqual(t.absolute.loc["Other", "A"], 1)
        self.assertEqual(t.relative.loc["Other", "A"], 50)
        self.assertEqual(t.relative["A"].sum(), 150)
        self.assertEqual(len(self.survey.open_answers("multi", "other")), 2)

    def test_multiple_on_both_axes(self):
        t = self.survey.crosstab("multi", "multi", normalize="row")
        self.assertEqual(t.overall_base, 4)
        self.assertEqual(t.absolute.loc["X", "Other"], 1)
        self.assertAlmostEqual(t.relative.loc["X", "Other"], 100 / 3)
        self.assertEqual(t.relative.loc["Other", "Other"], 100)

    def test_total_normalization_and_filter(self):
        t = self.survey.crosstab("single", "group", normalize="total")
        self.assertEqual(t.relative.loc["Yes", "A"], 25)
        t = self.survey.crosstab("multi", "group", respondents=lambda d: d.group.eq("A"))
        self.assertEqual(t.overall_base, 2)

    def test_explicit_eligibility_includes_nonresponders(self):
        self.questions[2].eligible = lambda d: d.group.notna()
        survey = Survey(self.data, self.questions)
        t = survey.crosstab("multi", "group")
        self.assertEqual(t.overall_base, 5)
        self.assertEqual(t.column_base["B"], 3)
        self.assertAlmostEqual(t.relative.loc["Other", "B"], 100 / 3)

    def test_recode_single_preserves_missing(self):
        q = Question("g", "Recode", "single", "group", recode={"A": "Public"}, other_label="Other")
        survey = Survey(self.data, [q])
        t = survey.crosstab("g", "g")
        self.assertEqual(t.overall_base, 5)
        self.assertEqual(t.absolute.loc["Other", "Other"], 3)

    def test_binary_and_delimited(self):
        data = pd.DataFrame({"a": [1, 0, 1], "b": [0, 1, 0],
                             "choices": ["X; X; Y", "Y", None]})
        survey = Survey(data, [
            Question("binary", "Binary", "multiple", {"a": "A", "b": "B"}, selected_values=[1]),
            Question("list", "List", "multiple", "choices", separator=";"),
        ])
        t = survey.crosstab("list", "binary")
        self.assertEqual(t.overall_base, 2)
        self.assertEqual(t.absolute.loc["X", "A"], 1)
        self.assertEqual(t.column_base["A"], 1)

    def test_empty_base(self):
        t = self.survey.crosstab("multi", "group", respondents=lambda d: d.group.eq("Z"))
        self.assertEqual(t.overall_base, 0)
        self.assertTrue(t.absolute.eq(0).all().all())
        self.assertTrue(t.relative.isna().all().all())

    def test_file_roundtrips_and_cross_sets(self):
        with tempfile.TemporaryDirectory() as temp:
            for suffix in (".csv", ".xlsx"):
                path = Path(temp) / f"survey{suffix}"
                if suffix == ".csv":
                    self.data.to_csv(path, index=False)
                else:
                    self.data.to_excel(path, index=False)
                survey = Survey.from_file(path, self.questions)
                tables = survey.cross(["single", "multi"], ["group"])
                self.assertEqual(len(tables), 2)
                tables["multi", "group"].to_csv(Path(temp) / "output")
                self.assertTrue((Path(temp) / "output/multi_by_group_bases.csv").exists())

    def test_inference_and_explicit_exclusion(self):
        data = pd.DataFrame({"metadata": [1], "1. Specialty - Doctor": ["Doctor"],
                             "1. Specialty - Other": ["Free text"], "2. Group": ["A"],
                             "3. Comment": ["Ignore"],
                             "4. Matrix one answer per item - First": ["Yes"],
                             "4. Matrix one answer per item - Second": ["No"],
                             "5. Training - did you attend?": ["No"]})
        questions = infer_questions(data, exclude=["Q3"])
        self.assertEqual([q.id for q in questions], ["Q1", "Q2", "Q4.1", "Q4.2", "Q5"])
        self.assertEqual(questions[-1].kind, "single")
        self.assertEqual(questions[0].columns["1. Specialty - Other"], "Other")

    def test_matrix_selection_expands_items_with_separate_bases(self):
        data = pd.DataFrame({"1. Group": ["A", "A", "B"],
                             "2. Matrix one answer per item - First": ["Yes", "No", None],
                             "2. Matrix one answer per item - Second": [None, "Yes", None]})
        survey = Survey(data, infer_questions(data))
        tables = survey.cross(["Q2", "Q2.1"], ["Q1"])
        self.assertEqual(list(tables), [("Q2.1", "Q1"), ("Q2.2", "Q1")])
        self.assertEqual(tables["Q2.1", "Q1"].overall_base, 2)
        self.assertEqual(tables["Q2.2", "Q1"].overall_base, 1)
        self.assertEqual(len(survey.cross(["Q1"], ["Q2"])), 2)
        self.assertEqual([q.id for q in infer_questions(data, exclude=["Q2.1"])], ["Q1", "Q2.2"])
        with self.assertRaisesRegex(ValueError, "Unknown or excluded question IDs: Q99"):
            survey.cross(["Q99"], ["Q1"])

    def test_invalid_configuration_is_rejected(self):
        with self.assertRaises(ValueError):
            Survey(self.data, [self.questions[0], self.questions[0]])
        with self.assertRaises(ValueError):
            self.survey.crosstab("single", "group", normalize="bad")
        with self.assertRaises(ValueError):
            self.survey.crosstab("single", "group", respondents=pd.Series([True]))
        with self.assertRaises(ValueError):
            Survey(self.data, [Question("g", "G", "single", "group", options=["A"])])

    def test_combined_table_preserves_all_cells_and_bases(self):
        tables = self.survey.cross(["single", "multi"], ["group"])
        combined = self.survey.combine_tables(tables)
        self.assertEqual(len(combined), sum(t.absolute.size for t in tables.values()))
        cell = combined.loc[(combined.row_question == "multi")
                            & (combined.row_answer == "Other")
                            & (combined.column_answer == "A")].iloc[0]
        self.assertEqual(cell["count"], 1)
        self.assertEqual(cell["percent"], 50)
        self.assertEqual(cell["percentage_base"], 2)
        self.assertEqual(cell["overall_base"], 3)
        self.assertEqual(cell["row_question_text"], "Multi")
        empty = combined.loc[combined.column_answer == "C"]
        self.assertTrue(empty["count"].eq(0).all())
        self.assertTrue(empty["percent"].isna().all())
        self.assertTrue(self.survey.combine_tables({}).empty)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "combined.csv"
            combined.to_csv(path, index=False, encoding="utf-8-sig")
            restored = pd.read_csv(path)
            pd.testing.assert_frame_equal(restored, combined)

    def test_excel_banner_layout_and_percentage_bases(self):
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as temp:
            path = self.survey.export_excel(Path(temp) / "cross.xlsx", ["multi", "single"], ["group"])
            workbook = load_workbook(path, data_only=True)
            self.assertEqual(workbook.sheetnames, ["АбсЗнач", "Проценты"])
            counts, percent = workbook.worksheets
            self.assertEqual(counts.freeze_panes, "E5")
            self.assertEqual(percent.freeze_panes, "F5")
            self.assertEqual(counts["E1"].value, "Group")
            self.assertEqual(counts["D4"].value, "Всего")
            self.assertEqual(percent["D4"].value, "Всего%")
            self.assertEqual(counts["C5"].value, "База")
            self.assertEqual(counts["D5"].value, 4)  # Own-question base includes missing group.
            self.assertEqual(counts["E5"].value, 2)  # Pairwise A base.
            self.assertEqual(counts["F5"].value, 1)  # Pairwise B base.
            self.assertEqual(counts["C7"].value, "Other")
            self.assertEqual(counts["E7"].value, 1)
            self.assertEqual(percent["D7"].value, 0.5)  # Overall 2/4.
            self.assertEqual(percent["E7"].value, 2)    # Overall count.
            self.assertEqual(percent["F7"].value, 0.5)  # Group A 1/2.
            self.assertEqual(percent["H7"].value, None)  # Empty group C.
            self.assertEqual(percent["F7"].number_format, "0.0%")
            self.assertEqual(percent["F5"].number_format, "0")
            self.assertEqual(counts["D8"].value, 5)  # Next question has its own base.
            workbook.close()

    def test_excel_matrix_items_and_respondent_filter(self):
        from openpyxl import load_workbook

        data = pd.DataFrame({"1. Group": ["A", "B"],
                             "2. Matrix one answer per item - First": ["Yes", "No"],
                             "2. Matrix one answer per item - Second": ["=a", None]})
        survey = Survey(data, infer_questions(data))
        with tempfile.TemporaryDirectory() as temp:
            path = survey.export_excel(Path(temp) / "cross.xlsx", ["Q2"], ["Q1"],
                                       respondents=lambda d: d["1. Group"].eq("A"))
            workbook = load_workbook(path)
            sheet = workbook["АбсЗнач"]
            self.assertIn("A5:A12", [str(m) for m in sheet.merged_cells.ranges])
            self.assertEqual(sheet["D5"].value, 1)
            self.assertEqual(sheet["D9"].value, 1)
            self.assertEqual([sheet.cell(r, 3).value for r in (6, 7, 8)], ["Yes", "No", "=a"])
            self.assertEqual([sheet.cell(r, 3).value for r in (10, 11, 12)], ["Yes", "No", "=a"])
            self.assertEqual(sheet["C12"].data_type, "s")
            workbook.close()


class ReportingSettingsTests(unittest.TestCase):
    def test_numeric_answer_order_and_stable_text_order(self):
        answers = ["1-3 года", "8-15 лет", "Более 15 лет", "4-7 лет", "Работаю с детьми",
                   "Не имею опыта", "Менее 1 года", "Более 30 лет"]
        self.assertEqual(order_answers(answers), [
            "Менее 1 года", "1-3 года", "4-7 лет", "8-15 лет", "Более 15 лет",
            "Более 30 лет", "Работаю с детьми", "Не имею опыта"])
        self.assertEqual(order_answers(["Более 15 лет", "15-20 лет", "До 1 года", "1-3 года"]),
                         ["До 1 года", "1-3 года", "15-20 лет", "Более 15 лет"])
        self.assertEqual(order_answers(["10", "2,5", "2.05", "-2", "0", "-10"]),
                         ["-10", "-2", "0", "2.05", "2,5", "10"])
        self.assertEqual(order_answers(["Z", "A"]), ["Z", "A"])
        self.assertEqual(order_answers([]), [])

    def test_automatic_order_on_both_axes_and_inferred_multiple_choice(self):
        data = pd.DataFrame({"1. Score": ["10", "2", "1"],
                             "2. Ages - 10–15": ["X", None, None],
                             "2. Ages - 1–3": [None, "X", None],
                             "2. Ages - Other": [None, None, "X"]})
        survey = Survey(data, infer_questions(data))
        table = survey.crosstab("Q1", "Q2")
        self.assertEqual(table.absolute.index.tolist(), ["1", "2", "10"])
        self.assertEqual(table.absolute.columns.tolist(), ["1–3", "10–15", "Other"])
        self.assertEqual(table.absolute.loc["10", "10–15"], 1)
        explicit = Survey(data, [Question("score", "Score", "single", "1. Score",
                                         options=["10", "2", "1"])])
        self.assertEqual(explicit.crosstab("score", "score").absolute.index.tolist(), ["10", "2", "1"])

    def test_partial_manual_orders_preserve_counts_and_add_absent_answers(self):
        data = pd.DataFrame({"1. Score": ["10", "2", "1"],
                             "2. Multi - A": ["X", "X", None],
                             "2. Multi - B": [None, "X", "X"]})
        survey = Survey(data, infer_questions(data),
                        answer_orders={"Q1": ["10", "5"], "Q2": ["B", "A"]})
        table = survey.crosstab("Q1", "Q2")
        self.assertEqual(table.absolute.index.tolist(), ["10", "5", "1", "2"])
        self.assertEqual(table.absolute.columns.tolist(), ["B", "A"])
        self.assertEqual(table.absolute.loc["5"].sum(), 0)
        self.assertEqual(table.overall_base, 3)
        self.assertEqual(table.absolute.loc["2"].tolist(), [1, 1])
        for orders in ({"Q99": ["A"]}, {"Q1": ["2", "2"]}, {"Q1": [""]}, {"Q1": "10"}):
            with self.subTest(orders=orders), self.assertRaises(ValueError):
                Survey(data, infer_questions(data), answer_orders=orders)

    def test_numeric_means_respect_filters_missing_values_and_multiple_choice_banners(self):
        data = pd.DataFrame({"score": [1, 3, None, 7, 9],
                             "a": ["X", "X", "X", None, None],
                             "b": [None, "X", "X", "X", None]})
        questions = [Question("score", "Score", "single", "score",
                              eligible=lambda d: pd.Series(True, index=d.index)),
                     Question("group", "Group", "multiple", {"a": "A", "b": "B", "score": "C"},
                              selected_values=["X"])]
        survey = Survey(data, questions, mean_questions=["score"])
        table = survey.crosstab("score", "group", normalize="row")
        self.assertEqual(table.statistics.loc["mean", "A"], 2)
        self.assertEqual(table.statistics.loc["mean", "B"], 5)
        self.assertTrue(pd.isna(table.statistics.loc["mean", "C"]))
        self.assertAlmostEqual(table.overall_statistics["mean"], 11 / 3)
        self.assertEqual(table.overall_base, 4)  # Eligible missing score contributes to base, not mean.
        table = survey.crosstab("score", "group", respondents=lambda d: d.index.to_series().lt(2))
        self.assertEqual(table.statistics.loc["mean", "B"], 3)
        self.assertEqual(table.overall_statistics["mean"], 2)
        empty = survey.crosstab("score", "group", respondents=lambda d: d.score.eq(100))
        self.assertTrue(empty.statistics.isna().all().all())
        self.assertTrue(pd.isna(empty.overall_statistics["mean"]))
        self.assertTrue(survey.crosstab("group", "score").statistics.empty)
        with tempfile.TemporaryDirectory() as temp:
            table.to_csv(temp)
            restored = pd.read_csv(Path(temp) / "score_by_group_statistics.csv", index_col=0)
            self.assertEqual(restored.loc["mean", "B"], 3)

    def test_numeric_means_reject_ranges_text_and_multiple_answers(self):
        for answer in ("1-3", "Более 15", "Unknown", "NaN", "inf", "1e999"):
            data = pd.DataFrame({"score": [answer]})
            with self.subTest(answer=answer), self.assertRaisesRegex(ValueError, "cannot calculate mean"):
                Survey(data, [Question("Q1", "Score", "single", "score")], mean_questions=["Q1"])
        data = pd.DataFrame({"score": ["1,5", "2.5", None]})
        survey = Survey(data, [Question("Q1", "Score", "single", "score")], mean_questions=["Q1"])
        self.assertEqual(survey.crosstab("Q1", "Q1").overall_statistics["mean"], 2)
        with self.assertRaisesRegex(ValueError, "single-choice numeric"):
            Survey(data, [Question("Q1", "Score", "multiple", {"score": "1"})], mean_questions=["Q1"])

    def test_matrix_common_dash_boundary_parent_order_and_excel_means(self):
        from openpyxl import load_workbook

        prompt = "2. Training - effects - rate each topic"
        first, second = prompt + " - Topic A - details", prompt + " - Topic B - details"
        data = pd.DataFrame({"1. Group": ["A", "B", None], first: [1, 3, 9], second: [2, None, 8]})
        questions = infer_questions(data, matrix_questions=["Q2"])
        self.assertEqual(questions[1].parent_label, prompt)
        self.assertEqual(questions[1].item_label, "Topic A - details")
        survey = Survey(data, questions, mean_questions=["Q2"],
                        answer_orders={"Q2": ["9", "1", "3"]})
        expected = ["9", "1", "3", "2.0", "8.0"]
        self.assertEqual(survey.crosstab("Q2.1", "Q1").absolute.index.tolist(), expected)
        self.assertEqual(survey.crosstab("Q2.2", "Q1").absolute.index.tolist(), expected)
        with tempfile.TemporaryDirectory() as temp:
            path = survey.export_excel(Path(temp) / "matrix.xlsx", ["Q2.2"], ["Q1"])
            workbook = load_workbook(path)
            for sheet in workbook:
                self.assertEqual(sheet["A5"].value, prompt)
                self.assertEqual(sheet["B5"].value, "Topic B - details")
                mean_row = next(row[0].row for row in sheet.iter_rows(min_col=3, max_col=3)
                                if row[0].value == "Среднее")
                self.assertEqual(sheet.cell(mean_row, 4).value, 5)  # Includes missing banner: (2+8)/2.
                banner = 6 if sheet.title == "Проценты" else 5
                self.assertEqual(sheet.cell(mean_row, banner).value, 2)
                self.assertIsNone(sheet.cell(mean_row, banner + 1).value)
                self.assertEqual(sheet.cell(mean_row, banner).number_format, "0.00")
                if sheet.title == "Проценты":
                    self.assertIsNone(sheet.cell(mean_row, 5).value)
            workbook.close()
        # Shared text inside a word cannot be removed from the item labels.
        parts = infer_questions(pd.DataFrame({"3. Prompt - Alpha": [1], "3. Prompt - Alpine": [2]}),
                                matrix_questions=["Q3"])
        self.assertEqual([q.item_label for q in parts], ["Alpha", "Alpine"])
        with self.assertRaisesRegex(ValueError, "Unknown matrix"):
            infer_questions(data, matrix_questions=["Q99"])

    def test_file_settings_are_not_forwarded_to_pandas(self):
        data = pd.DataFrame({"1. Prompt - part - A": [3, 1], "1. Prompt - part - B": [2, 4]})
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "data.csv"
            data.to_csv(path, index=False)
            survey = Survey.from_file(path, matrix_questions=["Q1"], mean_questions=["Q1"],
                                      answer_orders={"Q1.1": ["3", "1"]})
            self.assertEqual(survey.questions["Q1.1"].item_label, "A")
            table = survey.crosstab("Q1.1", "Q1.2")
            self.assertEqual(table.absolute.index.tolist(), ["3", "1", "2", "4"])
            self.assertEqual(table.overall_statistics["mean"], 2)

    def test_matrix_shared_options_on_both_axes_and_zero_counts(self):
        data = pd.DataFrame({
            "1. Group": ["A", "B", "A", "B"],
            "2. Matrix - First": ["1-3 года", "Более 15 лет", "Other", None],
            "2. Matrix - Second": ["8-15 лет", "Менее 1 года", "15-20 лет", "Unknown"],
            "2. Matrix - Empty": [None, None, None, None],
        })
        survey = Survey(data, infer_questions(data, matrix_questions=["Q2"]))
        expected = ["Менее 1 года", "1-3 года", "8-15 лет", "15-20 лет", "Более 15 лет",
                    "Other", "Unknown"]
        for item in ("Q2.1", "Q2.2", "Q2.3"):
            with self.subTest(item=item):
                row_table = survey.crosstab(item, "Q1")
                column_table = survey.crosstab("Q1", item)
                self.assertEqual(row_table.absolute.index.tolist(), expected)
                self.assertEqual(column_table.absolute.columns.tolist(), expected)
        first = survey.crosstab("Q2.1", "Q1")
        self.assertEqual(first.overall_base, 3)
        self.assertEqual(first.row_base["Unknown"], 0)
        self.assertEqual(first.relative.loc["Unknown", "A"], 0)
        self.assertEqual(first.absolute.loc["1-3 года", "A"], 1)
        empty = survey.crosstab("Q2.3", "Q1")
        self.assertEqual(empty.overall_base, 0)
        self.assertTrue(empty.absolute.eq(0).all().all())
        self.assertTrue(empty.relative.isna().all().all())

    def test_matrix_manual_order_applies_to_all_items_and_conflicts_are_rejected(self):
        data = pd.DataFrame({"1. Matrix - First": ["Yes", None],
                             "1. Matrix - Second": ["No", "Unknown"]})
        questions = infer_questions(data, matrix_questions=["Q1"])
        for key in ("Q1", "Q1.1", "Q1.2"):
            with self.subTest(key=key):
                survey = Survey(data, questions, answer_orders={key: ["Unknown", "Never", "No"]})
                table = survey.crosstab("Q1.1", "Q1.2")
                expected = ["Unknown", "Never", "No", "Yes"]
                self.assertEqual(table.absolute.index.tolist(), expected)
                self.assertEqual(table.absolute.columns.tolist(), expected)
                self.assertEqual(table.overall_base, 1)
                self.assertEqual(table.absolute.loc["Yes", "No"], 1)
                self.assertEqual(table.row_base["Never"], 0)
        for orders in ({"Q1": ["Yes"], "Q1.2": ["No"]},
                       {"Q1.1": ["Yes"], "Q1.2": ["No"]}):
            with self.subTest(orders=orders), self.assertRaisesRegex(ValueError, "share one answer order"):
                Survey(data, questions, answer_orders=orders)

    def test_matrix_union_survives_exclusion_and_explicit_schemas(self):
        data = pd.DataFrame({"1. Matrix - First": ["3", "1"],
                             "1. Matrix - Second": ["2", None]})
        questions = infer_questions(data, matrix_questions=["Q1"], exclude=["Q1.1"])
        survey = Survey(data, questions, mean_questions=["Q1"])
        table = survey.crosstab("Q1.2", "Q1.2")
        self.assertEqual(table.absolute.index.tolist(), ["1", "2", "3"])
        self.assertEqual(table.overall_base, 1)
        self.assertEqual(table.overall_statistics["mean"], 2)
        explicit = Survey(data, [
            Question("Q1.1", "First", "single", "1. Matrix - First", options=["3", "1", "0"]),
            Question("Q1.2", "Second", "single", "1. Matrix - Second"),
        ])
        table = explicit.crosstab("Q1.1", "Q1.2")
        self.assertEqual(table.absolute.index.tolist(), ["3", "1", "0", "2"])
        self.assertEqual(table.absolute.columns.tolist(), ["3", "1", "0", "2"])

    def test_excel_column_question_borders_preserve_row_borders_and_mean_format(self):
        from openpyxl import load_workbook

        data = pd.DataFrame({"score": ["1", "3"], "group": ["A", "B"], "single": ["Yes", "Yes"]})
        survey = Survey(data, [Question("score", "Score", "single", "score"),
                               Question("group", "Group", "single", "group"),
                               Question("single", "Single", "single", "single")],
                        mean_questions=["score"])
        with tempfile.TemporaryDirectory() as temp:
            path = survey.export_excel(Path(temp) / "borders.xlsx", ["score"], ["group", "single"])
            workbook = load_workbook(path)
            for sheet in workbook:
                start = 6 if sheet.title == "Проценты" else 5
                for row in range(1, sheet.max_row + 1):
                    for column, edge in ((start, "left"), (start + 1, "right"),
                                         (start + 2, "left"), (start + 2, "right")):
                        with self.subTest(sheet=sheet.title, row=row, column=column, edge=edge):
                            border = getattr(sheet.cell(row, column).border, edge)
                            self.assertEqual(border.style, "thin")
                            self.assertEqual(border.color.rgb, "00C8D2DF")
                self.assertIsNone(sheet.cell(6, start).border.right.style)
                self.assertEqual(sheet.cell(5, start).border.top.style, "thin")
                self.assertEqual(sheet.cell(5, start).border.bottom.style, "thin")
                self.assertEqual(sheet.cell(8, 3).value, "Среднее")
                self.assertEqual(sheet.cell(8, start).number_format, "0.00")
                self.assertEqual(sheet.cell(8, start + 2).value, 2)
            workbook.close()


if __name__ == "__main__":
    unittest.main()
