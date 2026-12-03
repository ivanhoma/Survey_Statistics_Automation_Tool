"""Edit question sets and reporting settings below, or call Survey methods here."""

from pathlib import Path

from survey_analysis import Survey


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "Массив_опрос_специалистов_Гордей_с_кодировкой.xlsx"

# Exclude unwanted questions here. Matrix IDs expand into their single-choice items.
# IDs refer to the XLSX headers; the questionnaire DOCX uses different numbering.
EXCLUDE = ["Q16", "Q19", "Q30", "Q33", "Q34"]
ROW_QUESTIONS = ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q8", "Q9", "Q10", "Q11", "Q12", "Q13", "Q14", "Q15", "Q17", "Q18", "Q20", "Q21", "Q22", "Q23", "Q24", "Q25", "Q26", "Q27", "Q28", "Q29", "Q32"]
COLUMN_QUESTIONS = ["Q2", "Q3", "Q4", "Q5", "Q12", "Q25"]

# Add a mean row for these numeric single-choice questions (or matrix parents).
MEAN_QUESTIONS = ["Q9", "Q13"]

# Force table questions to be read as one single-choice question per source column.
# Recognized matrix wording is also detected automatically.
MATRIX_QUESTIONS = ["Q14", "Q20", "Q27"]

# Listed answers come first; unlisted answers follow in their automatic order.
# Use exact answer labels from the printed cross tables; absent labels show 0.
# A parent ID applies to all its items; an item ID overrides its parent.
ANSWER_ORDERS = {
    # "Q5": ["Ни одного", "1–3", "4–10", "11–30", "Более 30"],
    # "Q23": ["Да", "Скорее да", "Скорее нет", "Нет", "Затрудняюсь ответить"],
    # "Q14": ["Your first answer", "Your second answer"],
}
EXPORT_INDIVIDUAL = False  # Set True to also write the separate CSV tables.
EXPORT_LONG_CSV = False  # Optional earlier format: one row per answer pair.


def main():
    survey = Survey.from_file(SOURCE, exclude=EXCLUDE, mean_questions=MEAN_QUESTIONS,
                              matrix_questions=MATRIX_QUESTIONS, answer_orders=ANSWER_ORDERS)
    print(survey.question_summary().to_string())

    results = survey.cross(ROW_QUESTIONS, COLUMN_QUESTIONS, normalize="column")
    for (row, column), table in results.items():
        print(f"\n{row} by {column}; overlapping respondent base: {table.overall_base}")
        print("Counts:\n", table.absolute)
        print("Percentages:\n", table.relative.round(1))
        print("Column bases:\n", table.column_base)
        if not table.statistics.empty:
            print("Statistics by column:\n", table.statistics)
            print("Overall statistics:\n", table.overall_statistics)
        if EXPORT_INDIVIDUAL:
            table.to_csv(ROOT / "outputs")

    workbook = survey.export_excel(ROOT / "outputs" / "cross_tables.xlsx",
                                   ROW_QUESTIONS, COLUMN_QUESTIONS)
    print(f"Excel cross tables saved to {workbook}")
    if EXPORT_LONG_CSV:
        combined = survey.combine_tables(results)
        output = ROOT / "outputs" / "combined_tables.csv"
        combined.to_csv(output, index=False, encoding="utf-8-sig")
        print(f"\nCombined table saved to {output}")

    # Other useful calls:
    # table = survey.crosstab("Q15", "Q12", normalize="row")
    # q1 = survey.questions["Q1"]
    # other_column = list(q1.columns)[-1]
    # print(survey.open_answers("Q1", other_column))
    return survey, results


if __name__ == "__main__":
    main()
