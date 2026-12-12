"""Unit tests for TimeStats statistical engine."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from timestats.stats_engine import (
    acf,
    chi2_sf,
    chi_square_independence,
    circadian_heatmap,
    compute_descriptive,
    compute_goal_adherence,
    correlation_analysis,
    daily_series,
    ecdf_and_survival,
    gaussian_kde,
    gini_coefficient,
    jarque_bera_test,
    kolmogorov_smirnov_normality,
    log_rank_test,
    mann_whitney_u,
    norm_cdf,
    norm_ppf,
    pacf,
    qq_plot_data,
    shannon_entropy,
    split_session_by_local_day,
    t_ppf,
    transition_matrix,
    welch_t_test,
)


class TestStatsEngine(unittest.TestCase):
    def test_special_functions_accuracy(self) -> None:
        self.assertAlmostEqual(norm_cdf(1.95996398), 0.975, places=6)
        self.assertAlmostEqual(norm_ppf(0.975), 1.95996398, places=6)
        self.assertAlmostEqual(t_ppf(0.975, 10), 2.228139, places=4)
        self.assertAlmostEqual(chi2_sf(5.991465, 2), 0.05, places=4)

    def test_descriptive_and_inequality(self) -> None:
        vals = [10.0, 20.0, 30.0, 40.0, 50.0, 100.0]
        d = compute_descriptive(vals, bootstrap_reps=100)
        self.assertEqual(d.n, 6)
        self.assertAlmostEqual(d.total, 250.0, places=9)
        self.assertAlmostEqual(d.median, 35.0, places=9)
        self.assertLess(d.ci95_mean_lo, d.mean)
        self.assertLess(d.mean, d.ci95_mean_hi)
        self.assertLessEqual(d.ci95_median_lo, d.median)
        self.assertLessEqual(d.median, d.ci95_median_hi)
        self.assertGreater(d.skewness, 0.0)

        ent = shannon_entropy([25.0, 25.0, 25.0, 25.0])
        self.assertAlmostEqual(ent["entropy_bits"], 2.0, places=9)
        self.assertAlmostEqual(ent["evenness"], 1.0, places=9)
        self.assertAlmostEqual(gini_coefficient([10.0, 10.0, 10.0, 10.0]), 0.0, places=9)
        self.assertGreater(gini_coefficient([0.0, 0.0, 0.0, 100.0]), 0.7)

    def test_kde_survival_and_qq(self) -> None:
        vals = [5.0, 12.0, 18.0, 25.0, 32.0, 48.0, 75.0, 120.0, 240.0, 300.0]
        gx, gy, bw = gaussian_kde(vals, grid_points=60, log_transform=True)
        self.assertEqual(len(gx), 60)
        self.assertEqual(len(gy), 60)
        self.assertGreater(bw, 0.0)
        self.assertTrue(all(y >= 0.0 for y in gy))

        surv = ecdf_and_survival(vals)
        self.assertEqual(len(surv["t"]), len(surv["survival"]))
        self.assertGreaterEqual(surv["survival"][0], surv["survival"][-1])

        qq = qq_plot_data(vals, log_normal=True)
        self.assertGreaterEqual(qq["r2"], 0.8)
        self.assertLessEqual(qq["r2"], 1.0)
        self.assertIn("jb_p", qq)
        self.assertIn("ks_p", qq)
        self.assertGreaterEqual(qq["jb_p"], 0.0)
        self.assertLessEqual(qq["jb_p"], 1.0)

        # Normal-like sample should have high JB & KS p-values; strongly skewed should have small JB p
        sym = [-2.0, -1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0]
        jb_sym = jarque_bera_test(sym)
        ks_sym = kolmogorov_smirnov_normality(sym)
        self.assertGreater(jb_sym["p_value"], 0.2)
        self.assertGreater(ks_sym["p_value"], 0.2)

        skewed = [1.0] * 25 + [100.0, 200.0, 400.0]
        self.assertLess(jarque_bera_test(skewed)["p_value"], 0.001)

    def test_circadian_timeseries_acf_and_markov(self) -> None:
        base = datetime(2026, 12, 7, 9, 30, 0).timestamp()  # Monday 09:30
        sessions = [
            {"start_ts": base, "end_ts": base + 3600, "duration_sec": 3600, "active_sec": 3600, "app_display": "VS Code", "site_domain": None},
            {"start_ts": base + 3600, "end_ts": base + 5400, "duration_sec": 1800, "active_sec": 1800, "app_display": "Firefox", "site_domain": "arxiv.org"},
            {"start_ts": base + 5400, "end_ts": base + 7200, "duration_sec": 1800, "active_sec": 1800, "app_display": "VS Code", "site_domain": None},
        ]
        grid = circadian_heatmap(sessions)
        self.assertAlmostEqual(grid[0][9], 30.0, places=5)
        self.assertAlmostEqual(grid[0][10], 60.0, places=5)
        self.assertAlmostEqual(grid[0][11], 30.0, places=5)

        tm = transition_matrix(sessions, by="app", top_k=5)
        self.assertEqual(len(tm["labels"]), 2)
        self.assertEqual(tm["switch_count"], 2)
        self.assertAlmostEqual(sum(tm["stationary"]), 1.0, places=6)
        for row in tm["probs"]:
            self.assertAlmostEqual(sum(row), 1.0, places=6)

        ts = daily_series(sessions, base - 86400 * 4, base + 86400, metric="active_sec")
        self.assertGreaterEqual(len(ts["dates"]), 5)
        a = acf([10.0, 20.0, 10.0, 20.0, 10.0, 20.0], max_lag=3)
        self.assertEqual(len(a["lags"]), 3)
        self.assertLess(a["acf"][0], 0.0)

    def test_hypothesis_tests_and_correlations(self) -> None:
        a = [10.0, 12.0, 14.0, 11.0, 13.0, 15.0]
        b = [30.0, 34.0, 29.0, 35.0, 32.0, 31.0]
        wt = welch_t_test(a, b)
        self.assertLess(wt["t_stat"], -10.0)
        self.assertLess(wt["p_value"], 1e-5)
        self.assertLess(wt["cohens_d"], -3.0)

        mw = mann_whitney_u(a, b)
        self.assertLess(mw["p_value"], 0.01)
        self.assertAlmostEqual(mw["cliffs_delta"], -1.0, places=9)

        chi = chi_square_independence([[30, 5], [5, 30]])
        self.assertLess(chi["p_value"], 1e-5)
        self.assertGreater(chi["cramers_v"], 0.6)

        corr = correlation_analysis([1, 2, 3, 4, 5], [2, 4, 6, 8, 10])
        self.assertAlmostEqual(corr["pearson_r"], 1.0, places=9)
        self.assertAlmostEqual(corr["spearman_rho"], 1.0, places=9)
        self.assertAlmostEqual(corr["ols_slope"], 2.0, places=9)

        # Log-rank survival test
        lr = log_rank_test([5.0, 6.0, 7.0, 8.0, 9.0, 10.0], [50.0, 60.0, 70.0, 80.0, 90.0, 100.0])
        self.assertGreater(lr["chi2"], 5.0)
        self.assertLess(lr["p_value"], 0.02)

        # PACF on AR(1)-like alternating series: lag 1 negative, higher lags near 0
        p_res = pacf([10.0, 20.0, 10.0, 20.0, 10.0, 20.0, 10.0, 20.0], max_lag=4)
        self.assertEqual(len(p_res["lags"]), 4)
        self.assertLess(p_res["pacf"][0], -0.4)

    def test_cross_midnight_splitting_and_goal_adherence(self) -> None:
        # Session from 23:30 on Dec 7 to 01:30 on Dec 8 (120 min total: 30m on Dec 7, 90m on Dec 8)
        st = datetime(2026, 12, 7, 23, 30, 0).timestamp()
        en = datetime(2026, 12, 8, 1, 30, 0).timestamp()
        sess = {
            "start_ts": st,
            "end_ts": en,
            "duration_sec": 7200.0,
            "active_sec": 7200.0,
            "category": "Coding & Dev",
        }
        slices = split_session_by_local_day(sess, metric="active_sec")
        self.assertEqual(len(slices), 2)
        self.assertEqual(slices[0][0], "2026-12-07")
        self.assertAlmostEqual(slices[0][1], 30.0, places=4)
        self.assertEqual(slices[1][0], "2026-12-08")
        self.assertAlmostEqual(slices[1][1], 90.0, places=4)

        ts = daily_series([sess], st - 3600, en + 3600, metric="active_sec")
        idx0 = ts["dates"].index("2026-12-07")
        idx1 = ts["dates"].index("2026-12-08")
        self.assertAlmostEqual(ts["minutes"][idx0], 30.0, places=4)
        self.assertAlmostEqual(ts["minutes"][idx1], 90.0, places=4)

        # Goal adherence & streaks (2 consecutive days meeting Coding >= 25m, and Social <= 15m)
        ref = datetime(2026, 12, 8, 12, 0, 0).date()
        goals = [
            {"category": "Coding & Dev", "goal_type": "min", "target_minutes": 25.0},
            {"category": "Social & Forums", "goal_type": "max", "target_minutes": 15.0},
        ]
        adh = compute_goal_adherence([sess], goals, ref_date=ref, metric="active_sec")
        self.assertEqual(adh["met_today"], 2)
        self.assertAlmostEqual(adh["adherence_pct"], 100.0, places=4)
        self.assertEqual(adh["best_streak"], 2)


if __name__ == "__main__":
    unittest.main()
