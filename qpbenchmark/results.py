# SPDX-License-Identifier: Apache-2.0

"""Test case results."""

import math
from pathlib import Path
from typing import Dict, Optional, Tuple, Union

import numpy as np
import pandas
import qpsolvers

from .exceptions import BenchmarkError, ResultsError
from .problem import Problem
from .shgeom import shgeom
from .spdlog import logging
from .test_set import TestSet


class Results:
    """Test set results.

    Attributes:
        df: Data frame storing the results.
        file_path: Path to the results CSV file.
        test_set: Test set from which results were produced.
    """

    df: pandas.DataFrame
    file_path: Optional[Path]
    test_set: TestSet

    @staticmethod
    def check_df(df) -> None:
        """Check consistency of a full results dataframe.

        Raises:
            ResultsError: if the dataframe is inconsitent.
        """
        if not isinstance(df["found"].dtype, np.dtypes.BoolDType):
            raise ResultsError('"found" column has some non-boolean values')

    @staticmethod
    def read_from_file(path: Union[str, Path]) -> Optional[pandas.DataFrame]:
        """Load a pandas dataframe from a CSV or Parquet file.

        Args:
            path: Path to the file to load.

        Returns:
            Loaded dataframe, or None if the file does not exist.
        """
        file_path = Path(path)
        if not file_path.exists():
            return None
        elif file_path.suffix not in (".csv", ".parquet"):
            raise BenchmarkError(
                f"unknown file extension to read results from in '{file_path}'"
            )
        logging.info("Loading existing results from '%s'...", file_path)
        read_func = (
            pandas.read_csv
            if file_path.suffix == ".csv"
            else pandas.read_parquet
        )
        df = read_func(file_path)
        logging.info("Loaded %d rows from '%s'", df.shape[0], file_path)
        return df

    def __init__(
        self, file_path: Optional[Union[str, Path]], test_set: TestSet
    ):
        """Initialize results.

        Args:
            file_path: Path to the results file (format: CSV or Parquet), or
                `None` if there is no file associated with these results.
            test_set: Test set from which results were produced.
        """
        df = pandas.DataFrame(
            [],
            columns=[
                "problem",
                "solver",
                "settings",
                "runtime",
                "found",
                "primal_residual",
                "dual_residual",
                "duality_gap",
            ],
        ).astype(
            {
                "problem": str,
                "solver": str,
                "settings": str,
                "runtime": float,
                "found": bool,
                "primal_residual": float,
                "dual_residual": float,
                "duality_gap": float,
            }
        )
        if file_path is not None:
            df_from_file = Results.read_from_file(file_path)
            if df_from_file is not None:
                df = pandas.concat([df, df_from_file])
        Results.check_df(df)

        # Filter out problems from the CSV that are in the test set
        problems = set(problem.name for problem in test_set)
        test_set_df = df[df["problem"].isin(problems)]
        complementary_df = df[~df["problem"].isin(problems)]

        self.__complementary_df = complementary_df
        self.df = test_set_df
        self.file_path = Path(file_path) if file_path is not None else None
        self.test_set = test_set

    @property
    def nb_rows(self) -> int:
        """Number of rows in the dataframe."""
        return self.df.shape[0]

    def write(self, path: Optional[Union[str, Path]] = None) -> None:
        """Write results to their CSV file for persistence.

        Args:
            path: Optional path to a separate file to write to.
        """
        path_check = path or self.file_path
        if path_check is None:
            raise BenchmarkError("no path to save results to")
        save_path = Path(path_check)
        save_df = pandas.concat([self.df, self.__complementary_df])
        save_df = save_df.sort_values(by=["problem", "solver", "settings"])
        if save_path.suffix == ".csv":
            save_df.to_csv(save_path, index=False)
        elif save_path.suffix == ".parquet":
            save_df.to_parquet(save_path, index=False)
        else:  # unknown file extension
            raise BenchmarkError(
                f"unknown results file extension in '{save_path}'"
            )
        logging.debug(
            "Test set results written to '%s' (%d rows saved)",
            save_path,
            save_df.shape[0],
        )

    def has(self, problem: Problem, solver: str, settings: str) -> bool:
        """Check if results contain a given run of a solver on a problem.

        Args:
            problem: Test set problem.
            solver: Name of the QP solver.
            settings: Name of the corresponding solver settings.

        Returns:
            True if a result for this instance is present.
        """
        return (
            (self.df["problem"] == problem.name)
            & (self.df["solver"] == solver)
            & (self.df["settings"] == settings)
        ).any()

    def is_timeout(
        self, problem: Problem, solver: str, settings: str, time_limit: float
    ) -> bool:
        """Check whether a particular result was a timeout."""
        runtime = self.df[
            (self.df["problem"] == problem.name)
            & (self.df["solver"] == solver)
            & (self.df["settings"] == settings)
        ]["runtime"].iat[0]
        return runtime > 0.99 * time_limit

    def update(
        self,
        problem: Problem,
        solver: str,
        settings: str,
        solution: qpsolvers.Solution,
        runtime: float,
    ) -> None:
        """Update entry for a given (problem, solver) pair.

        Args:
            problem: Problem solved.
            solver: Solver name.
            settings: Solver settings.
            solution: Solution found by the solver.
            runtime: Duration the solver took, in seconds.
        """
        self.df = self.df.drop(
            self.df.index[
                (self.df["problem"] == problem.name)
                & (self.df["solver"] == solver)
                & (self.df["settings"] == settings)
            ]
        )
        found: bool = True if solution.found else False  # make sure not None
        self.df = pandas.concat(
            [
                self.df,
                pandas.DataFrame(
                    {
                        "problem": [problem.name],
                        "solver": [solver],
                        "settings": [settings],
                        "runtime": [runtime],
                        "found": [found],
                        "primal_residual": [solution.primal_residual()],
                        "dual_residual": [solution.dual_residual()],
                        "duality_gap": [solution.duality_gap()],
                    }
                ),
            ],
            ignore_index=True,
        )

    def build_success_rate_df(
        self,
        primal_tolerances: Dict[str, float],
        dual_tolerances: Dict[str, float],
        gap_tolerances: Dict[str, float],
    ) -> Tuple[pandas.DataFrame, pandas.DataFrame]:
        """Build the success-rate data frame.

        Args:
            primal_tolerances: Primal-residual tolerance for each settings.
            dual_tolerances: Dual-residual tolerance for each settings.
            gap_tolerances: Duality-gap tolerance for each settings.

        Returns:
            Success-rate data frames.
        """
        solvers = set(self.df["solver"].to_list())
        all_settings = set(self.df["settings"].to_list())
        df = self.df.fillna(value=np.nan)  # replace None by NaN for abs()
        found_and_valid = {
            settings: df["found"]
            & (df["primal_residual"] < primal_tolerances[settings])
            & (df["dual_residual"] < dual_tolerances[settings])
            & (df["duality_gap"] < gap_tolerances[settings])
            for settings in all_settings
        }
        success_rate_df = (
            pandas.DataFrame(
                {
                    settings: {
                        solver: 100.0
                        * found_and_valid[settings][
                            (df["settings"] == settings)
                            & (df["solver"] == solver)
                        ]
                        .astype(float)
                        .mean()
                        for solver in solvers
                    }
                    for settings in all_settings
                }
            )
            .reindex(columns=sorted(all_settings))
            .sort_index()
        )
        return success_rate_df

    def build_correct_rate_df(
        self,
        primal_tolerances: Dict[str, float],
        dual_tolerances: Dict[str, float],
        gap_tolerances: Dict[str, float],
    ) -> Tuple[pandas.DataFrame, pandas.DataFrame]:
        """Build the correctness-rate data frame.

        Args:
            primal_tolerances: Primal-residual tolerance for each settings.
            dual_tolerances: Dual-residual tolerance for each settings.
            gap_tolerances: Duality-gap tolerance for each settings.

        Returns:
            Correctness-rate data frames.
        """
        solvers = set(self.df["solver"].to_list())
        all_settings = set(self.df["settings"].to_list())
        df = self.df.fillna(value=np.nan)  # replace None by NaN for abs()
        found_and_valid = {
            settings: df["found"]
            & (df["primal_residual"] < primal_tolerances[settings])
            & (df["dual_residual"] < dual_tolerances[settings])
            & (df["duality_gap"] < gap_tolerances[settings])
            for settings in all_settings
        }
        correctness_rate_df = (
            pandas.DataFrame(
                {
                    settings: {
                        solver: 100.0
                        * (
                            df[
                                (df["settings"] == settings)
                                & (df["solver"] == solver)
                            ]["found"]
                            == found_and_valid[settings][
                                (df["settings"] == settings)
                                & (df["solver"] == solver)
                            ]
                        )
                        .astype(float)
                        .mean()
                        for solver in solvers
                    }
                    for settings in all_settings
                }
            )
            .reindex(columns=sorted(all_settings))
            .sort_index()
        )
        return correctness_rate_df

    def get_shgeom_for_metric_and_settings(
        self,
        metric: str,
        settings: str,
        shift: float,
        not_found_value: float,
        floor: Optional[float] = None,
    ) -> Dict[str, float]:
        """Get shifted geometric means for a given metric with given settings.

        Args:
            metric: Name of the metric column to average.
            settings: Name of the settings column to filter on.
            shift: Shift of the shifted geometric mean.
            not_found_value: Value to apply when a solver has not found a
                solution.
            floor: If set, clip metric values from below to this value before
                averaging. This is used to floor residuals at the requested
                tolerance, so that over-accuracy (e.g. 1e-15 versus a 1e-9
                residual) is neither penalized nor rewarded.

        Returns:
            Dictionary with the shifted geometric mean of each solver.
        """
        solvers = set(self.df["solver"].to_list())
        means = {}
        for solver in solvers:
            solver_df = self.df[
                (self.df["solver"] == solver)
                & (self.df["settings"] == settings)
            ]
            column_values = np.array(
                [
                    (
                        solver_df.at[i, metric]
                        if solver_df.at[i, "found"]
                        else not_found_value
                    )
                    for i in solver_df.index
                ]
            )
            if floor is not None:
                column_values = np.maximum(column_values, floor)
            try:
                means[solver] = shgeom(column_values, shift)
            except BenchmarkError as exn:
                raise BenchmarkError(
                    f"Cannot evaluate mean for {settings=} of {solver=}"
                ) from exn
        best_mean = np.min(list(means.values()))
        return {solver: means[solver] / best_mean for solver in solvers}

    def build_shgeom_df(
        self,
        metric: str,
        shift: float,
        not_found_values: Dict[str, float],
        floors: Optional[Dict[str, float]] = None,
    ) -> pandas.DataFrame:
        """Compute the shifted geometric mean for a given metric.

        Args:
            metric: Name of the metric column to average.
            shift: Shift of the shifted geometric mean.
            not_found_values: Values to apply when a solver has not found a
                solution (one per settings). For instance, time limits are used
                for the runtime of a solver that fails to solve a problem.
            floors: Per-settings lower bounds applied to metric values before
                averaging (see :func:`get_shgeom_for_metric_and_settings`).
                Used to clip residuals at their corresponding tolerances.

        Returns:
            Shifted geometric mean of the prescribed column.
        """
        all_settings = set(self.df["settings"].to_list())
        return (
            pandas.DataFrame(
                {
                    settings: self.get_shgeom_for_metric_and_settings(
                        metric,
                        settings,
                        shift=shift,
                        not_found_value=not_found_values[settings],
                        floor=(
                            floors[settings] if floors is not None else None
                        ),
                    )
                    for settings in all_settings
                }
            )
            .reindex(columns=sorted(all_settings))
            .sort_index()
        )

    def _get_effective_metric_df(
        self,
        metric: str,
        settings: str,
        not_found_value: float,
        floor: Optional[float] = None,
    ) -> pandas.DataFrame:
        """Build a dataframe of effective metric values for one settings.

        Unsolved instances are assigned ``not_found_value``, and values are
        optionally clipped from below at ``floor``.

        Args:
            metric: Name of the metric column.
            settings: Name of the settings column to filter on.
            not_found_value: Value to apply when a solver has not found a
                solution.
            floor: If set, clip metric values from below to this value.

        Returns:
            Dataframe with columns ``problem``, ``solver`` and ``value``.
        """
        settings_df = self.df[self.df["settings"] == settings]
        values = np.where(
            settings_df["found"].to_numpy(dtype=bool),
            settings_df[metric].to_numpy(dtype=float),
            float(not_found_value),
        )
        if floor is not None:
            values = np.maximum(values, floor)
        return pandas.DataFrame(
            {
                "problem": settings_df["problem"].to_numpy(),
                "solver": settings_df["solver"].to_numpy(),
                "value": values,
            }
        )

    def get_percentiles_for_metric_and_settings(
        self,
        metric: str,
        settings: str,
        not_found_value: float,
        floor: Optional[float] = None,
        percentiles: Tuple[float, float] = (5.0, 95.0),
    ) -> Dict[str, Tuple[float, float]]:
        """Get low/high percentiles of per-problem ratios for a metric.

        For each problem in the test set under ``settings``, every solver's
        effective metric value is divided by the best (minimum) solver's
        effective metric value on that problem. Returning the requested
        percentiles of those per-problem ratios quantifies how consistently
        each solver performs relative to the best solver.

        Args:
            metric: Name of the metric column to evaluate.
            settings: Name of the settings column to filter on.
            not_found_value: Value to apply when a solver has not found a
                solution.
            floor: If set, clip metric values from below to this value before
                computing ratios.
            percentiles: Pair ``(low, high)`` of percentiles in ``[0, 100]``
                with ``low <= high`` (defaults to 5th and 95th percentiles).

        Returns:
            Dictionary mapping each solver name to a ``(low, high)`` tuple of
            ratio percentiles.

        Raises:
            BenchmarkError: If ``percentiles`` are out of bounds or negative
                metric values are detected.
        """
        low_q, high_q = percentiles
        if not (0.0 <= low_q <= high_q <= 100.0):
            raise BenchmarkError(
                f"Invalid percentiles {percentiles=}: "
                "expected 0.0 <= low <= high <= 100.0"
            )
        eff_df = self._get_effective_metric_df(
            metric,
            settings,
            not_found_value=not_found_value,
            floor=floor,
        )
        vals = eff_df["value"].to_numpy(dtype=float)
        if (vals < 0.0).any():
            raise BenchmarkError(
                f"Cannot compute percentiles for {settings=}, "
                f"negative values detected: {vals[vals < 0.0]}"
            )
        if not eff_df.empty:
            best_by_problem = eff_df.groupby("problem")["value"].transform(
                "min"
            )
            bests = best_by_problem.to_numpy(dtype=float)
            ratios = np.empty_like(vals)
            zero_best = bests == 0.0
            ratios[~zero_best] = vals[~zero_best] / bests[~zero_best]
            ratios[zero_best] = np.where(
                np.isnan(vals[zero_best]),
                np.nan,
                np.where(vals[zero_best] == 0.0, 1.0, np.inf),
            )
            eff_df["ratio"] = ratios
        else:
            eff_df["ratio"] = np.array([], dtype=float)

        solvers = set(self.df["solver"].to_list())
        result: Dict[str, Tuple[float, float]] = {}
        for solver in solvers:
            solver_ratios = eff_df.loc[
                eff_df["solver"] == solver, "ratio"
            ].to_numpy(dtype=float)
            if len(solver_ratios) == 0 or np.isnan(solver_ratios).any():
                result[solver] = (float("nan"), float("nan"))
            else:
                sorted_ratios = np.sort(solver_ratios)
                result[solver] = (
                    self._linear_percentile(sorted_ratios, low_q),
                    self._linear_percentile(sorted_ratios, high_q),
                )
        return result

    @staticmethod
    def _linear_percentile(sorted_values: np.ndarray, q: float) -> float:
        """Compute a linear-interpolated percentile handling infinities safely.

        Matches ``numpy.percentile(..., method="linear")`` on finite inputs
        while avoiding ``inf - inf`` NaN artifacts when ``+inf`` is present.

        Args:
            sorted_values: Non-empty, NaN-free sorted 1D array of floats.
            q: Percentile in ``[0.0, 100.0]``.

        Returns:
            Interpolated percentile value.
        """
        pos = (q / 100.0) * (len(sorted_values) - 1)
        lo = int(math.floor(pos))
        hi = int(math.ceil(pos))
        lo_val = float(sorted_values[lo])
        hi_val = float(sorted_values[hi])
        if lo == hi or lo_val == hi_val:
            return lo_val
        if math.isinf(hi_val):
            return hi_val
        frac = pos - lo
        return lo_val + frac * (hi_val - lo_val)

    def build_percentiles_df(
        self,
        metric: str,
        not_found_values: Dict[str, float],
        floors: Optional[Dict[str, float]] = None,
        percentiles: Tuple[float, float] = (5.0, 95.0),
    ) -> pandas.DataFrame:
        """Compute low/high ratio percentiles for a given metric.

        Args:
            metric: Name of the metric column to evaluate.
            not_found_values: Values to apply when a solver has not found a
                solution (one per settings).
            floors: Per-settings lower bounds applied to metric values before
                computing per-problem ratios.
            percentiles: Pair ``(low, high)`` of percentiles in ``[0, 100]``
                with ``low <= high`` (defaults to 5th and 95th percentiles).

        Returns:
            Dataframe indexed by solver with settings as columns, where each
            cell stores a ``(low, high)`` tuple of ratio percentiles.
        """
        all_settings = set(self.df["settings"].to_list())
        return (
            pandas.DataFrame(
                {
                    settings: self.get_percentiles_for_metric_and_settings(
                        metric,
                        settings,
                        not_found_value=not_found_values[settings],
                        floor=(
                            floors[settings] if floors is not None else None
                        ),
                        percentiles=percentiles,
                    )
                    for settings in all_settings
                }
            )
            .reindex(columns=sorted(all_settings))
            .sort_index()
        )
