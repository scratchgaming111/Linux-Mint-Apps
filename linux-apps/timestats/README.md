# TimeStats

Native Linux (`.deb`) desktop activity, open-window lifetime, and Firefox/browser website timeframe tracker with an organized statistical analysis suite and dedicated Graphs Studio built for statistics majors.

## Features (v1.1.0)

- **Automatic Background Tracking (`timestats-daemon`)**:
  - Autoruns on desktop login via `/etc/xdg/autostart/timestats-daemon.desktop` (and toggleable per-user in Settings or CLI).
  - Records **Focus Sessions** (`start_ts` -> `end_ts`, active vs idle duration via X11 `MIT-SCREEN-SAVER` or Wayland Sway/GNOME/KDE probes, with configurable `deduct_idle_threshold` and screen-lock pausing via `loginctl`/`xdg-screensaver`).
  - Records **App Open Lifetimes** (`_NET_CLIENT_LIST` / Sway tree), measuring how long applications remained open even in the background, and immediately closes intervals if disabled at runtime.
  - **Browser Website & Open Tab Tracking**: Decompresses live `recovery.jsonlz4` (pure-Python `mozLz40`) and queries `places.sqlite` across Firefox, LibreWolf, Waterfox, Floorp, and Zen, plus Chromium `Default` & `Profile *` history databases.
- **Statistical Suite (`timestats`)**:
  1. **Overview & KPIs**: Focus vs Open ratio (category & scope filtered across open intervals), Daily Category Goals & Streaks, Mean/Median/SD/IQR/Skewness, Shannon Entropy ($H$, Evenness $J$, Effective Apps $2^H$), Gini Concentration ($G$), Context-Switch Rate, Pareto Charts, and numerically sortable summary tables.
  2. **Graphs Studio** *(dedicated pure-visualization workspace with 4 graph sub-tabs + PNG export)*:
     - **Composition & Inequality**: Category Donut, Lorenz Concentration Curve ($L(p)$ with shaded Gini area), Top Apps Pareto, and Active Focus vs Window Open Lifetime comparison.
     - **Distributions & Goodness-of-Fit**: Silverman Gaussian KDE + Histogram, interactive Kaplan-Meier Survival $S(t)$ (Exponential & Log-Normal MLE), interactive Q-Q Plot ($R^2$ + Jarque-Bera & KS $p$-values), and Side-by-Side Boxplots.
     - **Time Series & Circadian**: 24-Hour Diurnal Activity Profile, $7 \times 24$ Circadian Heatmap, Daily Time Series (with proportional cross-midnight splitting) + 7-Day SMA + OLS Trend, and Sample ACF + PACF.
     - **Multivariate, Markov & Websites**: Top Websites Pareto, Markov Transition Matrix $P_{ij}$, Interactive Daily Bivariate Scatter + OLS Regression, and Swimlane Gantt Timeline.
  3. **Timeframes & Ledger**: Interactive Swimlane Gantt timeline + chronological Focus Ledger + App Open Lifetimes table with selection/scroll preservation and right-click context menu ("Add Category Rule...", "Ignore App/Domain").
  4. **Distributions & EDA**: 14-group descriptive panel (with 95% $t$-CI for $\mu$ & Bootstrap 95% CI for Median, MAD, CV, $P_{90}/P_{95}/P_{99}$), KDE, interactive Survival $S(t)$, Boxplots, and interactive Q-Q Plot with JB/KS goodness-of-fit tests.
  5. **Time Series & Markov**: $7 \times 24$ Circadian Heatmap, Daily Time Series + 7-day SMA + OLS Trend, Sample ACF & PACF, and Markov Transition Matrix $P_{ij}$ + Stationary Distribution $\pi$.
  6. **Hypothesis & Correlation Lab**: Welch's two-sample $t$-test, Mann-Whitney $U$, Cohen's $d$, Hedges' $g$, Cliff's $\delta$, Chi-Square $\chi^2$ (Cramér's $V$), Mantel-Cox Log-Rank survival test, and Daily Bivariate Scatter + Pearson $r$ / Spearman $\rho$ / OLS regression.
  7. **Websites & Domains**: Numerically sortable domain breakdown with exact URL & visit timeframe drilldown, selection/scroll preservation, and right-click category/ignore menu.
  8. **Exports, Rules, Goals & Maintenance**: Tidy CSV, JSON, R Analysis Bundle (`.csv` + `.R`), custom categorization rules, per-category Daily Goals/Caps, DB maintenance (`VACUUM` + integrity check, WAL-safe backup, purge ignored), and optional System Tray icon with Focus Block tagger.
- **Smart Lazy Refresh**: Recomputes only the visible tab on refresh, skips 10s auto-refresh on static historical ranges, and provides a Pause Auto-Refresh toggle.

## Build & Install

```bash
cd /home/linux/Projects/linux-apps/timestats
./build-deb.sh
sudo dpkg -i dist/timestats_1.1.0_all.deb
```
