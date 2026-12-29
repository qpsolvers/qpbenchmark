# SPDX-License-Identifier: Apache-2.0

"""Unit tests for results."""

import math
import unittest

import numpy as np
import pandas

from qpbenchmark import BenchmarkError, Results

from .custom_test_set import CustomTestSet


def make_results(rows) -> Results:
    """Build a Results instance with a hand-crafted results dataframe.

    Args:
        rows: List of row dictionaries with at least the ``solver``,
            ``settings``, ``found`` and metric columns.

    Returns:
        Results instance whose dataframe holds the given rows.
    """
    results = Results(file_path=None, test_set=CustomTestSet())
    results.df = pandas.DataFrame(rows)
    return results


def constant_rows(solver, settings, metric, value, count=3):
    """Return ``count`` rows with a constant metric value for a solver."""
    return [
        {
            "problem": f"p{i}",
            "solver": solver,
            "settings": settings,
            "runtime": 1.0,
            "found": True,
            "primal_residual": value if metric == "primal_residual" else 0.0,
            "dual_residual": value if metric == "dual_residual" else 0.0,
            "duality_gap": value if metric == "duality_gap" else 0.0,
        }
        for i in range(count)
    ]


class TestResults(unittest.TestCase):
    """Test fixture for the Results class."""

    SETTINGS = "high_accuracy"
    METRIC = "primal_residual"
    SHIFT = 10.0

    # Per-settings tolerance, used both as floor and not-found value:
    TOL = 1e-9

    def _shgeom(self, rows, floor):
        return make_results(rows).get_shgeom_for_metric_and_settings(
            self.METRIC,
            self.SETTINGS,
            shift=self.SHIFT,
            not_found_value=self.TOL,
            floor=floor,
        )

    def test_floor_ignores_precision_beyond_tolerance(self):
        """Two solvers both below tolerance are ranked identically."""
        rows = constant_rows("precise", self.SETTINGS, self.METRIC, 1e-15)
        rows += constant_rows(
            "less_precise", self.SETTINGS, self.METRIC, 1e-11
        )
        means = self._shgeom(rows, floor=self.TOL)
        # Both solve better than asked, so neither is rewarded for it.
        self.assertAlmostEqual(means["precise"], 1.0)
        self.assertAlmostEqual(means["less_precise"], 1.0)
        self.assertEqual(means["precise"], means["less_precise"])

    def test_over_precision_rewarded_without_floor(self):
        """Without the floor, solving beyond tolerance changes the ranking.

        This documents the behavior the floor is meant to fix: a solver that
        goes to machine precision looks arbitrarily better than one that merely
        meets the tolerance.
        """
        rows = constant_rows("precise", self.SETTINGS, self.METRIC, 1e-15)
        rows += constant_rows(
            "less_precise", self.SETTINGS, self.METRIC, 1e-11
        )
        means = self._shgeom(rows, floor=None)
        self.assertNotAlmostEqual(means["precise"], means["less_precise"])
        self.assertGreater(means["less_precise"], means["precise"])

    def test_floor_penalizes_above_tolerance(self):
        """A solver worse than tolerance is penalized proportionally."""
        rows = constant_rows("precise", self.SETTINGS, self.METRIC, 1e-15)
        rows += constant_rows("sloppy", self.SETTINGS, self.METRIC, 1e-3)
        means = self._shgeom(rows, floor=self.TOL)
        self.assertAlmostEqual(means["precise"], 1.0)
        # 1e-3 residual against a 1e-9 floor is 1e6 times the tolerance.
        self.assertAlmostEqual(means["sloppy"] / 1e6, 1.0, places=4)

    def test_floor_yields_positive_finite_means(self):
        """With the floor, means are finite, positive and normalized to >= 1.

        Regression test for the degenerate case where the best solver reaches
        zero residual. An un-floored best mean would then divide by zero.
        """
        rows = constant_rows("precise", self.SETTINGS, self.METRIC, 0.0)
        rows += constant_rows("sloppy", self.SETTINGS, self.METRIC, 1e-2)
        means = self._shgeom(rows, floor=self.TOL)
        for value in means.values():
            self.assertGreater(value, 0.0)
            self.assertTrue(pandas.notna(value))
            self.assertGreaterEqual(round(value, 6), 1.0)

    def test_not_found_is_floored_like_a_solved_tolerance(self):
        """A solver that did not find a solution sits at the tolerance."""
        rows = constant_rows("precise", self.SETTINGS, self.METRIC, 1e-15)
        failed = constant_rows("failed", self.SETTINGS, self.METRIC, 0.0)
        for row in failed:
            row["found"] = False
        means = self._shgeom(rows + failed, floor=self.TOL)
        self.assertAlmostEqual(means["failed"], 1.0)

    def test_build_shgeom_df_with_floors(self):
        """Floors are applied across settings in build_shgeom_df."""
        rows = []
        floors = {}
        not_found = {}
        for settings, tol in [("low_accuracy", 1e-3), ("high_accuracy", 1e-9)]:
            rows += constant_rows("precise", settings, self.METRIC, 1e-15)
            rows += constant_rows("sloppy", settings, self.METRIC, 1e-1)
            floors[settings] = tol
            not_found[settings] = tol
        df = make_results(rows).build_shgeom_df(
            metric=self.METRIC,
            shift=self.SHIFT,
            not_found_values=not_found,
            floors=floors,
        )
        self.assertEqual(sorted(df.index), ["precise", "sloppy"])
        self.assertEqual(sorted(df.columns), ["high_accuracy", "low_accuracy"])
        self.assertTrue((df.to_numpy() > 0.0).all())
        self.assertAlmostEqual(df.loc["precise", "high_accuracy"], 1.0)
        self.assertGreater(
            df.loc["sloppy", "high_accuracy"],
            df.loc["sloppy", "low_accuracy"],
        )

    def test_percentiles_distinguish_consistent_vs_erratic_solver(self):
        """Percentiles expose variance hidden by similar geometric means."""
        rows = []
        # 20 problems: "fast" takes 1s on all problems; "steady" is always 2x
        # slower; "erratic" matches "fast" on 18 problems and hits 10s on 2.
        for i in range(20):
            base = 0.01 if i < 10 else 1.0
            rows.append(
                {
                    "problem": f"p{i}",
                    "solver": "fast",
                    "settings": self.SETTINGS,
                    "runtime": base,
                    "found": True,
                    "primal_residual": 0.0,
                    "dual_residual": 0.0,
                    "duality_gap": 0.0,
                }
            )
            rows.append(
                {
                    "problem": f"p{i}",
                    "solver": "steady",
                    "settings": self.SETTINGS,
                    "runtime": 2.0 * base,
                    "found": True,
                    "primal_residual": 0.0,
                    "dual_residual": 0.0,
                    "duality_gap": 0.0,
                }
            )
            rows.append(
                {
                    "problem": f"p{i}",
                    "solver": "erratic",
                    "settings": self.SETTINGS,
                    "runtime": 10.0 * base if i >= 18 else base,
                    "found": True,
                    "primal_residual": 0.0,
                    "dual_residual": 0.0,
                    "duality_gap": 0.0,
                }
            )
        pcts = make_results(rows).get_percentiles_for_metric_and_settings(
            "runtime",
            self.SETTINGS,
            not_found_value=10.0,
        )
        self.assertAlmostEqual(pcts["fast"][0], 1.0)
        self.assertAlmostEqual(pcts["fast"][1], 1.0)
        self.assertAlmostEqual(pcts["steady"][0], 2.0)
        self.assertAlmostEqual(pcts["steady"][1], 2.0)
        self.assertAlmostEqual(pcts["erratic"][0], 1.0)
        self.assertAlmostEqual(pcts["erratic"][1], 10.0)

    def test_percentiles_custom_min_max_bounds(self):
        """Custom percentiles such as (0, 100) return exact min and max."""
        rows = []
        for i, ratio in enumerate([1.0, 2.0, 4.0, 8.0]):
            rows.append(
                {
                    "problem": f"p{i}",
                    "solver": "best",
                    "settings": self.SETTINGS,
                    "runtime": 1.0,
                    "found": True,
                    "primal_residual": 0.0,
                    "dual_residual": 0.0,
                    "duality_gap": 0.0,
                }
            )
            rows.append(
                {
                    "problem": f"p{i}",
                    "solver": "other",
                    "settings": self.SETTINGS,
                    "runtime": ratio,
                    "found": True,
                    "primal_residual": 0.0,
                    "dual_residual": 0.0,
                    "duality_gap": 0.0,
                }
            )
        pcts = make_results(rows).get_percentiles_for_metric_and_settings(
            "runtime",
            self.SETTINGS,
            not_found_value=10.0,
            percentiles=(0.0, 100.0),
        )
        self.assertAlmostEqual(pcts["other"][0], 1.0)
        self.assertAlmostEqual(pcts["other"][1], 8.0)

    def test_percentiles_floor_and_not_found(self):
        """Residual floor and not_found_value are applied before ratios."""
        rows = constant_rows("precise", self.SETTINGS, self.METRIC, 1e-15)
        rows += constant_rows("at_tol", self.SETTINGS, self.METRIC, 1e-11)
        rows += constant_rows("sloppy", self.SETTINGS, self.METRIC, 1e-6)
        failed = constant_rows("failed", self.SETTINGS, self.METRIC, np.nan)
        for row in failed:
            row["found"] = False
        pcts = make_results(
            rows + failed
        ).get_percentiles_for_metric_and_settings(
            self.METRIC,
            self.SETTINGS,
            not_found_value=self.TOL,
            floor=self.TOL,
        )
        self.assertEqual(pcts["precise"], (1.0, 1.0))
        self.assertEqual(pcts["at_tol"], (1.0, 1.0))
        self.assertEqual(pcts["failed"], (1.0, 1.0))
        self.assertAlmostEqual(pcts["sloppy"][0], 1e3)
        self.assertAlmostEqual(pcts["sloppy"][1], 1e3)

    def test_percentiles_zero_best_edge_cases(self):
        """Zero best values map 0/0 to 1.0, >0/0 to inf and NaN/0 to NaN."""
        rows = [
            {
                "problem": "p0",
                "solver": "zero_a",
                "settings": self.SETTINGS,
                "runtime": 0.0,
                "found": True,
                "primal_residual": 0.0,
                "dual_residual": 0.0,
                "duality_gap": 0.0,
            },
            {
                "problem": "p0",
                "solver": "zero_b",
                "settings": self.SETTINGS,
                "runtime": 0.0,
                "found": True,
                "primal_residual": 0.0,
                "dual_residual": 0.0,
                "duality_gap": 0.0,
            },
            {
                "problem": "p0",
                "solver": "pos",
                "settings": self.SETTINGS,
                "runtime": 1.0,
                "found": True,
                "primal_residual": 0.0,
                "dual_residual": 0.0,
                "duality_gap": 0.0,
            },
            {
                "problem": "p0",
                "solver": "nan_solver",
                "settings": self.SETTINGS,
                "runtime": np.nan,
                "found": True,
                "primal_residual": 0.0,
                "dual_residual": 0.0,
                "duality_gap": 0.0,
            },
        ]
        pcts = make_results(rows).get_percentiles_for_metric_and_settings(
            "runtime",
            self.SETTINGS,
            not_found_value=10.0,
        )
        self.assertEqual(pcts["zero_a"], (1.0, 1.0))
        self.assertEqual(pcts["zero_b"], (1.0, 1.0))
        self.assertTrue(math.isinf(pcts["pos"][0]))
        self.assertTrue(math.isinf(pcts["pos"][1]))
        self.assertTrue(math.isnan(pcts["nan_solver"][0]))
        self.assertTrue(math.isnan(pcts["nan_solver"][1]))

    def test_percentiles_mixed_finite_and_infinite_ratios(self):
        """Mixed finite and infinite ratios keep finite low and inf high."""
        rows = []
        for i in range(20):
            best_t = 0.0 if i == 19 else 1.0
            rows.append(
                {
                    "problem": f"p{i}",
                    "solver": "zero_tail",
                    "settings": self.SETTINGS,
                    "runtime": best_t,
                    "found": True,
                    "primal_residual": 0.0,
                    "dual_residual": 0.0,
                    "duality_gap": 0.0,
                }
            )
            rows.append(
                {
                    "problem": f"p{i}",
                    "solver": "finite_solver",
                    "settings": self.SETTINGS,
                    "runtime": 2.0,
                    "found": True,
                    "primal_residual": 0.0,
                    "dual_residual": 0.0,
                    "duality_gap": 0.0,
                }
            )
        pcts = make_results(rows).get_percentiles_for_metric_and_settings(
            "runtime",
            self.SETTINGS,
            not_found_value=10.0,
        )
        self.assertAlmostEqual(pcts["finite_solver"][0], 2.0)
        self.assertTrue(math.isinf(pcts["finite_solver"][1]))

    def test_percentiles_validation_errors(self):
        """Invalid percentiles or negative metric values raise errors."""
        rows = constant_rows("a", self.SETTINGS, "runtime", 1.0)
        res = make_results(rows)
        for bad in [(-1.0, 95.0), (95.0, 5.0), (5.0, 105.0)]:
            with self.assertRaises(BenchmarkError):
                res.get_percentiles_for_metric_and_settings(
                    "runtime",
                    self.SETTINGS,
                    not_found_value=10.0,
                    percentiles=bad,
                )
        neg_rows = constant_rows("a", self.SETTINGS, self.METRIC, -1.0)
        with self.assertRaises(BenchmarkError):
            make_results(neg_rows).get_percentiles_for_metric_and_settings(
                self.METRIC,
                self.SETTINGS,
                not_found_value=self.TOL,
            )

    def test_build_percentiles_df_multi_settings_and_partial_solver(self):
        """build_percentiles_df sorts axes, applies floors and handles gaps."""
        rows = []
        floors = {"low_accuracy": 1e-3, "high_accuracy": 1e-9}
        not_found = {"low_accuracy": 1e-3, "high_accuracy": 1e-9}
        for settings, tol in floors.items():
            rows += constant_rows("precise", settings, self.METRIC, 1e-15)
            rows += constant_rows("sloppy", settings, self.METRIC, 1e-1)
        rows += constant_rows("only_high", "high_accuracy", self.METRIC, 1e-7)
        df = make_results(rows).build_percentiles_df(
            metric=self.METRIC,
            not_found_values=not_found,
            floors=floors,
        )
        self.assertEqual(list(df.index), ["only_high", "precise", "sloppy"])
        self.assertEqual(list(df.columns), ["high_accuracy", "low_accuracy"])
        self.assertEqual(df.at["precise", "high_accuracy"], (1.0, 1.0))
        self.assertAlmostEqual(df.at["sloppy", "high_accuracy"][0], 1e8)
        self.assertAlmostEqual(df.at["sloppy", "low_accuracy"][0], 1e2)
        self.assertAlmostEqual(df.at["only_high", "high_accuracy"][0], 1e2)
        self.assertTrue(math.isnan(df.at["only_high", "low_accuracy"][0]))
        self.assertTrue(math.isnan(df.at["only_high", "low_accuracy"][1]))

    def test_build_percentiles_df_empty(self):
        """Empty results produce an empty percentiles dataframe."""
        results = Results(file_path=None, test_set=CustomTestSet())
        df = results.build_percentiles_df(
            metric="runtime",
            not_found_values={"high_accuracy": 10.0},
        )
        self.assertTrue(df.empty)


if __name__ == "__main__":
    unittest.main()
