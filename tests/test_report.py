# SPDX-License-Identifier: Apache-2.0

"""Unit tests for report generation."""

import tempfile
import unittest
from pathlib import Path

import pandas

from qpbenchmark import Report, Results

from .custom_test_set import CustomTestSet


class TestReport(unittest.TestCase):
    """Test fixture for the Report class."""

    def setUp(self):
        """Create a report from empty results."""
        self.results = Results(file_path=None, test_set=CustomTestSet())
        self.report = Report(author="foobar", results=self.results)

    def test_author(self):
        """Report keeps the author it was created with."""
        self.assertEqual(self.report.author, "foobar")

    def test_write_includes_percentile_tables(self):
        """Generated report includes 5th-95th percentile tables per metric."""
        test_set = CustomTestSet()
        rows = []
        for settings in test_set.solver_settings:
            tol = test_set.tolerances[settings]
            for i in range(20):
                problem = f"p{i}"
                rows.append(
                    {
                        "problem": problem,
                        "solver": "steady",
                        "settings": settings,
                        "runtime": 0.2,
                        "found": True,
                        "primal_residual": 0.1 * tol.primal,
                        "dual_residual": 0.1 * tol.dual,
                        "duality_gap": 0.1 * tol.gap,
                    }
                )
                rows.append(
                    {
                        "problem": problem,
                        "solver": "erratic",
                        "settings": settings,
                        "runtime": 2.0 if i >= 18 else 0.1,
                        "found": True,
                        "primal_residual": (
                            5.0 * tol.primal if i >= 18 else 0.1 * tol.primal
                        ),
                        "dual_residual": 0.1 * tol.dual,
                        "duality_gap": 0.1 * tol.gap,
                    }
                )
        results = Results(file_path=None, test_set=test_set)
        results.df = pandas.DataFrame(rows)
        report = Report(author="foobar", results=results)

        with tempfile.TemporaryDirectory() as tmpdir:
            md_path = Path(tmpdir) / "report.md"
            report.write(str(md_path))
            content = md_path.read_text(encoding="utf-8")

        expected_titles = [
            "5th to 95th percentile range of per-problem computation time "
            "ratios (1.0 is the best):",
            "5th to 95th percentile range of per-problem primal residual "
            "ratios (1.0 is the best):",
            "5th to 95th percentile range of per-problem dual residual "
            "ratios (1.0 is the best):",
            "5th to 95th percentile range of per-problem duality gap "
            "ratios (1.0 is the best):",
        ]
        for title in expected_titles:
            self.assertIn(title, content)

        # On 18/20 problems erratic is best (ratio 1.0) and steady is 2.0; on
        # 2/20 problems steady is best (1.0) and erratic is 10.0.
        self.assertIn("[1.0, 10.0]", content)
        self.assertIn("[1.0, 2.0]", content)
        self.assertIn("[1.0, 5.0]", content)
        self.assertIn("[1.0, 1.0]", content)

    def test_format_percentiles_table_special_values(self):
        """Missing and infinite percentile entries format cleanly."""
        df = pandas.DataFrame(
            {
                "default": [
                    (1.0, 2.5),
                    (float("nan"), float("nan")),
                    (1.0, float("inf")),
                ],
            },
            index=["a", "b", "c"],
        )
        table = Report._Report__format_percentiles_table(df)
        self.assertIn("[1.0, 2.5]", table)
        self.assertIn("| b", table)
        self.assertIn(" - ", table)
        self.assertIn("[1.0, inf]", table)
