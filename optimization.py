# -----------------------------------------------------------------------------
# Usage
# -----------------------------------------------------------------------------
# Run: python optimization.py
# This solves one scenario and writes plot.png in the current directory.
#
# To change the scenario, edit the call at the bottom of this file:
#     r = build_and_solve(min_renewable_share=None, include_nuclear=True)
#
# Pyomo docs: https://pyomo.readthedocs.io/en/stable/
import math
import pyomo.environ as pyo  # requires to have pyomo installed
import pandas  # requires to have pandas and openpyxl installed

# -----------------------------------------------------------------------------
# Data loading
# -----------------------------------------------------------------------------
# One full year of hourly data (2023-01-01 00:00 UTC through 2023-12-30 23:00
# UTC; 364 days = 8736 h -- the last 24 h of 2023 are not provided by the
# demand file, so the simulated year is slightly shorter than a true 8760 h).
# The three input datasets are aligned by hour-of-year (ignoring the calendar
# year each was sampled in); row N of every DataFrame is hour N UTC of Jan 1:
#   - demand:  2023-01-01T01:00:00+01:00 == 2023-01-01 00:00 UTC   (8736 h aggregated)
#   - PV:      20230101:0009             == 2023-01-01 00:00 UTC   (8760 h)
#   - wind:    2019-01-01 00:00 UTC                               (8760 h)
N_HOURS = 8736
l_t = list(range(N_HOURS))

# --- Electric demand (MW) ----------------------------------------------------
# File:  Demand_Canarias_2023.csv
# Format: ';' separated, columns id;name;geoid;geoname;value;datetime.
# The file stacks 6 per-island series (Gran Canaria, Tenerife, La Palma,
# Lanzarote y Fuerteventura, La Gomera, El Hierro); we sum across islands per
# UTC hour to get total Canarias demand in MW.
#
# Caveats worth flagging:
#   - La Gomera is missing 38 hours of data (out of 8736); the pivot's
#     fillna(0) treats those hours as 0 MW on La Gomera. Error: ~5 MW out of
#     ~800 MW total for 0.4% of the year, which is acceptable to leave out.
#   - The raw timestamps are labelled in local Canarias time (+01 CET or +02
#     CEST). We parse to UTC first and reindex onto a contiguous hourly grid
#     so any DST holes get interpolated.
demand_raw = pandas.read_csv("Demand_Canarias_2023.csv", sep=";")
demand_raw["ts_utc"] = pandas.to_datetime(demand_raw["datetime"], utc=True)
_demand_pivot = demand_raw.pivot_table(
    index="ts_utc", columns="geoname", values="value", aggfunc="sum",
).fillna(0.0)
_demand_agg = _demand_pivot.sum(axis=1).sort_index()
_canonical_grid = pandas.date_range(
    _demand_agg.index.min(), _demand_agg.index.max(), freq="h",
)
_demand_agg = _demand_agg.reindex(_canonical_grid).interpolate(
    method="linear", limit_direction="both",
)
demand_df = pandas.DataFrame({"datetime": _demand_agg.index, "value": _demand_agg.values})

# --- PV capacity factor (0-1 per 1 kWp installed) ----------------------------
# File:  PV_data_Timeseries_28.450_-13.896_SA3_1kWp_crystSi_14_26deg_1deg_2023_2023.csv
# Format: 10 metadata lines, CSV header 'time,P,G(i),H_sun,T2m,WS10m,Int'.
# Column 'P' is AC output in W for a 1 kWp system -> divide by 1000 for CF.
pv_df = pandas.read_csv(
    "PV_data_Timeseries_28.450_-13.896_SA3_1kWp_crystSi_14_26deg_1deg_2023_2023.csv",
    skiprows=10, skipfooter=10, engine="python",
)

# --- Onshore wind capacity factor (0-1 per 1 kW installed) -------------------
# File:  wind_onshore_data_ninja_wind_28.0821_-14.3934_corrected.csv
# Format: 3 '#'-prefixed comment lines, then header 'time,electricity'.
# Column 'electricity' is kW output for a 1 kW system == capacity factor.
wind_onshore_df = pandas.read_csv(
    "wind_onshore_data_ninja_wind_28.0821_-14.3934_corrected.csv", skiprows=3
)

# --- Offshore wind capacity factor (0-1 per 1 kW installed) ------------------
# Same format as the onshore file, different location.
wind_offshore_df = pandas.read_csv(
    "wind_offshore_data_ninja_wind_28.4437_-13.7764_corrected.csv", skiprows=3
)

# --- Validate that each file is contiguous hourly data starting at Jan 1 -----
# We rely on "row N == hour N UTC of the file's calendar year" to align the
# four series by row index. The contract that makes that true is:
#   (1) the first timestamp is Jan 1, 00:00 UTC of some year, and
#   (2) every subsequent timestamp is exactly +1 h from the previous one
#       (no DST jumps, no missing hours, no duplicates).
# We should verify that each input datafile meets these criteria before
# running the optimization.
def _validate_hourly_jan1(name: str, timestamps):
    ts = pandas.to_datetime(timestamps, utc=True)
    assert ts.iloc[0].month == 1 and ts.iloc[0].day == 1 and ts.iloc[0].hour == 0, (
        f"{name}: first timestamp {ts.iloc[0]} is not Jan 1 00:00 UTC"
    )
    diffs = ts.diff().dropna()
    bad = diffs[diffs != pandas.Timedelta(hours=1)]
    assert len(bad) == 0, (
        f"{name}: {len(bad)} non-1h gaps/duplicates; first at row {bad.index[0]} "
        f"(prev={ts.iloc[bad.index[0]-1]}, curr={ts.iloc[bad.index[0]]})"
    )

_validate_hourly_jan1("demand (aggregated Canarias)", demand_df["datetime"])
# PVGIS timestamps are 'YYYYMMDD:HHMM' where MM is a fixed sub-hour offset
# (always 09 for SARAH3). Keep only 'YYYYMMDD:HH' for alignment checking.
_validate_hourly_jan1("PV",
    pandas.to_datetime(pv_df["time"].str[:11], format="%Y%m%d:%H", utc=True))
_validate_hourly_jan1("wind onshore",  wind_onshore_df["time"])
_validate_hourly_jan1("wind offshore", wind_offshore_df["time"])

# Check that the aggregated demand has the expected number of rows.
assert len(demand_df) == N_HOURS, (
    f"Aggregated demand has {len(demand_df)} rows; expected {N_HOURS}"
)

Pload            = {t: float(demand_df["value"].iloc[t])             for t in l_t}
cf_pv            = {t: float(pv_df["P"].iloc[t]) / 1000.0            for t in l_t}
cf_wind_onshore  = {t: float(wind_onshore_df["electricity"].iloc[t])  for t in l_t}
cf_wind_offshore = {t: float(wind_offshore_df["electricity"].iloc[t]) for t in l_t}

print(f"Simulating {N_HOURS} hours ({N_HOURS//24} days).")

# -----------------------------------------------------------------------------
# Cost assumptions (module scope so they are easy to tweak in one place)
#
# Objective: minimize total (undiscounted) lifetime cost.
#
# We have two different OPEX styles:
#   - Gas has VARIABLE OPEX (fuel + variable O&M), proportional to kWh produced:
#       OPEX_gas_annual = sum_t Pgas_hourly[t] [MW] * 1 h    # annual MWh
#                                                            # (sim horizon == 1 year)
#                        * OPEX_gas_per_kWh [EUR/kWh]
#                        * 1e3 [kWh/MWh]
#   - Renewables have FIXED O&M, proportional to installed kW (no fuel cost):
#       OPEX_k_annual   = Pk_capacity [MW]
#                        * OPEX_k_per_kW_per_yr [EUR/kW/yr]
#                        * 1e3 [kW/MW]
#
# CAPEX formula (with replacement):
#   Assets with a shorter lifetime than TIMELINE_YEARS get rebuilt mid-horizon.
#   N_BUILDS_k = ceil(TIMELINE_YEARS / LIFETIME_k_yr)
#       CAPEX_k         = Pk_capacity [MW] * CAPEX_k_per_kW [EUR/kW] * 1e3 [kW/MW] * N_BUILDS_k
# Lifetime objective:
#       lifetime_k      = CAPEX_k + OPEX_k_annual * TIMELINE_YEARS
#
# Notes / simplifications:
#   - Horizon is N_HOURS = 8736 h (~1 full year); sum over the horizon is
#     treated directly as annual MWh.
#   - No discounting: TIMELINE_YEARS of OPEX valued at face value. Replacement
#     CAPEX is paid at full nominal cost (no technology-cost decline over time).
#   - TIMELINE_YEARS makes OPEX comparable to CAPEX; without it the optimiser
#     would under-weight operating cost.
# -----------------------------------------------------------------------------
TIMELINE_YEARS = 50

# Gas (variable OPEX = fuel + var O&M)
CAPEX_gas_per_kW                = 823     # EUR/kW         (value from the example)
OPEX_gas_per_kWh                = 0.15    # EUR/kWh        (value from the example)

# PV (fixed O&M)
CAPEX_pv_per_kW                 = 650     # EUR/kWp
OPEX_pv_per_kW_per_yr           = 10      # EUR/kWp/yr

# Onshore wind (fixed O&M)
CAPEX_wind_onshore_per_kW       = 1400    # EUR/kWp
OPEX_wind_onshore_per_kW_per_yr = 41.5    # EUR/kWp/yr

# Offshore wind (fixed O&M)
CAPEX_wind_offshore_per_kW      = 4000    # EUR/kWp
OPEX_wind_offshore_per_kW_per_yr= 100     # EUR/kWp/yr

# Nuclear (variable OPEX; must-run at full capacity, so OPEX is effectively a
# function of installed capacity since Pnuc_hourly[t] == Pnuc_capacity for all t)
CAPEX_nuc_per_kW                = 3600    # EUR/kW         (value from reference code)
OPEX_nuc_per_kWh                = 0.02    # EUR/kWh        (value from reference code)

# Lifetimes for each technology, in years.
# If LIFETIME_k_yr < TIMELINE_YEARS, the plant is rebuilt as necessary
# and the CAPEX is paid again for each rebuild.
# With these values and TIMELINE_YEARS = 50, N_BUILDS below works out
# to 2 for everything except nuclear.
LIFETIME_gas_yr                 = 25
LIFETIME_pv_yr                  = 25
LIFETIME_wind_onshore_yr        = 25
LIFETIME_wind_offshore_yr       = 25
LIFETIME_nuc_yr                 = 50

N_BUILDS_gas  = math.ceil(TIMELINE_YEARS / LIFETIME_gas_yr)
N_BUILDS_pv   = math.ceil(TIMELINE_YEARS / LIFETIME_pv_yr)
N_BUILDS_won  = math.ceil(TIMELINE_YEARS / LIFETIME_wind_onshore_yr)
N_BUILDS_woff = math.ceil(TIMELINE_YEARS / LIFETIME_wind_offshore_yr)
N_BUILDS_nuc  = math.ceil(TIMELINE_YEARS / LIFETIME_nuc_yr)


# -----------------------------------------------------------------------------
# Model + solve, wrapped in a function for easy re-runs across scenarios.
# -----------------------------------------------------------------------------
def build_and_solve(
    min_renewable_share: float | None = None,  # e.g. 0.8 for 80% renewable energy
    include_nuclear: bool = False,             # if True, runs with nuclear baseload enabled
) -> dict:
    """Build, solve, and return results for the optimization problem.

    Parameters
    ----------
    min_renewable_share : float or None
        If set, enforces  sum_t (PV + onshore + offshore) >=
        min_renewable_share * sum_t Pload[t]  over the simulated horizon.
    include_nuclear : bool
        If True, nuclear is available as a must-run baseload technology
        (Pnuc_hourly[t] == Pnuc_capacity at every hour). If False (default),
        nuclear is fixed to 0 MW and contributes nothing to the balance or
        the cost.

    Returns
    -------
    dict with keys 'min_renewable_share', 'capacity_MW', 'hourly_MW',
    'objective_EUR'.
    """
    model = pyo.ConcreteModel()
    model.t = pyo.Set(initialize=l_t)

    # Capacity variables (MW, scalar)
    model.Pgas_capacity           = pyo.Var(within=pyo.NonNegativeReals)
    model.Pnuc_capacity           = pyo.Var(within=pyo.NonNegativeReals)
    model.Ppv_capacity            = pyo.Var(within=pyo.NonNegativeReals)
    model.Pwind_onshore_capacity  = pyo.Var(within=pyo.NonNegativeReals)
    model.Pwind_offshore_capacity = pyo.Var(within=pyo.NonNegativeReals)

    # Hourly dispatch variables (MW, one per hour)
    model.Pgas_hourly           = pyo.Var(model.t, within=pyo.NonNegativeReals)
    model.Pnuc_hourly           = pyo.Var(model.t, within=pyo.NonNegativeReals)
    model.Ppv_hourly            = pyo.Var(model.t, within=pyo.NonNegativeReals)
    model.Pwind_onshore_hourly  = pyo.Var(model.t, within=pyo.NonNegativeReals)
    model.Pwind_offshore_hourly = pyo.Var(model.t, within=pyo.NonNegativeReals)

    # Balance constraint: total generation must meet demand at every hour.
    def constraint_balance(m, t):
        return (
            m.Pgas_hourly[t]
            + m.Pnuc_hourly[t]
            + m.Ppv_hourly[t]
            + m.Pwind_onshore_hourly[t]
            + m.Pwind_offshore_hourly[t]
            == Pload[t]
        )
    model.Constr_balance = pyo.Constraint(model.t, rule=constraint_balance)

    # Capacity constraints.
    #   Gas is dispatchable:            Pgas_hourly[t] <= Pgas_capacity
    #   Renewables are resource-bound:  Pk_hourly[t]   <= Pk_capacity * cf_k[t]
    # The '<=' (not '==') allows curtailment.
    def constraint_gas_size(m, t):
        return m.Pgas_hourly[t] <= m.Pgas_capacity
    model.Constr_gas_size = pyo.Constraint(model.t, rule=constraint_gas_size)

    def constraint_pv_size(m, t):
        return m.Ppv_hourly[t] <= m.Ppv_capacity * cf_pv[t]
    model.Constr_pv_size = pyo.Constraint(model.t, rule=constraint_pv_size)

    def constraint_wind_onshore_size(m, t):
        return m.Pwind_onshore_hourly[t] <= m.Pwind_onshore_capacity * cf_wind_onshore[t]
    model.Constr_wind_onshore_size = pyo.Constraint(model.t, rule=constraint_wind_onshore_size)

    def constraint_wind_offshore_size(m, t):
        return m.Pwind_offshore_hourly[t] <= m.Pwind_offshore_capacity * cf_wind_offshore[t]
    model.Constr_wind_offshore_size = pyo.Constraint(model.t, rule=constraint_wind_offshore_size)

    # Nuclear is baseload must-run: it generates at its full installed capacity
    # every hour (no dispatch flexibility). Implicit cap: Pnuc_capacity cannot
    # exceed min(Pload[t]) because gas/renewables can't absorb excess output.
    def constraint_nuc_size(m, t):
        return m.Pnuc_hourly[t] == m.Pnuc_capacity
    model.Constr_nuc_size = pyo.Constraint(model.t, rule=constraint_nuc_size)

    if not include_nuclear:
        # Force nuclear out of the solution without changing the model shape.
        model.Pnuc_capacity.fix(0.0)
        for t in l_t:
            model.Pnuc_hourly[t].fix(0.0)

    # Optional minimum renewable share constraint.
    # Enforced on ENERGY share (sum_t MWh), matching the assignment's phrasing
    # ("20, 50, 80, 90, 100%"). Uses >= so the model can always exceed it.
    if min_renewable_share is not None:
        total_demand_MWh = sum(Pload[t] for t in l_t)
        def c_min_renewable(m):
            renewable = sum(
                m.Ppv_hourly[t] + m.Pwind_onshore_hourly[t] + m.Pwind_offshore_hourly[t]
                for t in l_t
            )
            return renewable >= min_renewable_share * total_demand_MWh
        model.Constr_min_renewable = pyo.Constraint(rule=c_min_renewable)

    # Objective
    def func_obj(m):
        # CAPEX is multiplied by N_BUILDS_k to account for mid-horizon rebuilds
        # when the asset lifetime is shorter than TIMELINE_YEARS.
        CAPEX_gas           = m.Pgas_capacity           * CAPEX_gas_per_kW           * 10**3 * N_BUILDS_gas
        CAPEX_nuc           = m.Pnuc_capacity           * CAPEX_nuc_per_kW           * 10**3 * N_BUILDS_nuc
        CAPEX_pv            = m.Ppv_capacity            * CAPEX_pv_per_kW            * 10**3 * N_BUILDS_pv
        CAPEX_wind_onshore  = m.Pwind_onshore_capacity  * CAPEX_wind_onshore_per_kW  * 10**3 * N_BUILDS_won
        CAPEX_wind_offshore = m.Pwind_offshore_capacity * CAPEX_wind_offshore_per_kW * 10**3 * N_BUILDS_woff

        # Gas: variable OPEX (fuel + var O&M), proportional to MWh produced.
        # Sim horizon == 1 year, so sum_t Pgas_hourly[t] IS annual MWh.
        OPEX_gas           = sum(m.Pgas_hourly[t] for t in l_t) * OPEX_gas_per_kWh * 10**3
        # Nuclear: variable OPEX framing to stay symmetric with gas. Since
        # nuclear is must-run, sum_t Pnuc_hourly[t] == Pnuc_capacity * N_HOURS.
        OPEX_nuc           = sum(m.Pnuc_hourly[t] for t in l_t) * OPEX_nuc_per_kWh * 10**3
        # Renewables: fixed O&M, proportional to installed capacity (EUR/kW/yr).
        OPEX_pv            = m.Ppv_capacity            * OPEX_pv_per_kW_per_yr            * 10**3
        OPEX_wind_onshore  = m.Pwind_onshore_capacity  * OPEX_wind_onshore_per_kW_per_yr  * 10**3
        OPEX_wind_offshore = m.Pwind_offshore_capacity * OPEX_wind_offshore_per_kW_per_yr * 10**3

        CAPEX_total = CAPEX_gas + CAPEX_nuc + CAPEX_pv + CAPEX_wind_onshore + CAPEX_wind_offshore
        OPEX_annual = OPEX_gas  + OPEX_nuc  + OPEX_pv  + OPEX_wind_onshore  + OPEX_wind_offshore
        return CAPEX_total + OPEX_annual * TIMELINE_YEARS

    model.goal = pyo.Objective(rule=func_obj, sense=pyo.minimize)

    # Solve
    opt = pyo.SolverFactory("highs")
    opt.solve(model)

    # Collect results into a dict for easy comparison across scenarios
    return {
        "min_renewable_share": min_renewable_share,
        "capacity_MW": {
            "nuc":           pyo.value(model.Pnuc_capacity),
            "gas":           pyo.value(model.Pgas_capacity),
            "pv":            pyo.value(model.Ppv_capacity),
            "wind_onshore":  pyo.value(model.Pwind_onshore_capacity),
            "wind_offshore": pyo.value(model.Pwind_offshore_capacity),
        },
        "hourly_MW": {
            "nuc":  model.Pnuc_hourly.get_values(),
            "gas":  model.Pgas_hourly.get_values(),
            "pv":   model.Ppv_hourly.get_values(),
            "won":  model.Pwind_onshore_hourly.get_values(),
            "woff": model.Pwind_offshore_hourly.get_values(),
        },
        "objective_EUR": pyo.value(model.goal),
    }


# -----------------------------------------------------------------------------
# Plotting
# -----------------------------------------------------------------------------
# Visual conventions shared by every plot:
TECH_ORDER  = ["nuc", "pv", "won", "woff", "gas"]  # stacking order (bottom -> top)
TECH_LABELS = {"nuc": "Nuclear", "pv": "PV", "won": "Wind onshore",
               "woff": "Wind offshore", "gas": "Gas"}
TECH_COLORS = {"nuc": "#b86ebb", "pv": "#f4c430", "won": "#4fa3d1",
               "woff": "#2e6db4", "gas": "#888888"}


def plot_results(results: dict, save_path: str | None = None, show: bool = False):
    """Make a 3-panel figure for the solved scenario.

    Row 1: average-day mean hourly dispatch (stacked by tech) + pie of
           total energy share across the year.
    Row 2: daily-aggregated dispatch vs demand across every day of the year.
    """
    import matplotlib.pyplot as plt

    hourly = results["hourly_MW"]
    # Pyomo may return `None` or tiny negative values ('-0.0') -- clip to 0.
    def clean(seq_dict):
        return [max(0.0, (seq_dict[t] or 0.0)) for t in l_t]

    series_by_tech = {k: clean(hourly[k]) for k in TECH_ORDER}
    demand_hourly  = [Pload[t] for t in l_t]
    totals = {k: sum(series_by_tech[k]) for k in TECH_ORDER}  # MWh over year

    # --- Figure layout --------------------------------------------------------
    fig, axes = plt.subplot_mosaic(
        [["avg",   "avg",   "pie"],
         ["daily", "daily", "daily"]],
        figsize=(14, 9),
    )

    # --- Hourly-style stacked panel helper (used by the "average day" panel). --
    def plot_hourly_stack(ax, xs, series, demand, xlabel, ylabel, title):
        ax.stackplot(
            xs,
            [series[k] for k in TECH_ORDER],
            labels=[TECH_LABELS[k] for k in TECH_ORDER],
            colors=[TECH_COLORS[k] for k in TECH_ORDER],
            alpha=0.85,
        )
        ax.plot(xs, demand, "k--", linewidth=2, label="Demand")
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        ax.set_xticks(range(0, len(xs), max(1, len(xs) // 8)))
        ax.set_xlim(xs[0], xs[-1])
        ax.set_ylim(bottom=0)
        ax.legend(loc="upper left", fontsize=9)
        ax.grid(True, alpha=0.3)

    n_full_days = N_HOURS // 24

    def to_daily_sum(hourly_vals):
        # Sum MW samples per 24-hour chunk -> MWh/day.
        return [sum(hourly_vals[d*24:(d+1)*24]) for d in range(n_full_days)]

    def avg_day(hourly_vals):
        # For each hour-of-day h, mean MW across every full day.
        return [
            sum(hourly_vals[d*24 + h] for d in range(n_full_days)) / n_full_days
            for h in range(24)
        ]

    # Row 2 (full width): daily-aggregated dispatch over the year.
    tech_daily   = {k: to_daily_sum(series_by_tech[k]) for k in TECH_ORDER}
    demand_daily = to_daily_sum(demand_hourly)
    ax_d = axes["daily"]
    ax_d.stackplot(
        range(n_full_days),
        [tech_daily[k] for k in TECH_ORDER],
        labels=[TECH_LABELS[k] for k in TECH_ORDER],
        colors=[TECH_COLORS[k] for k in TECH_ORDER],
        alpha=0.85,
    )
    ax_d.plot(range(n_full_days), demand_daily, "k--", linewidth=1.2, label="Demand")
    ax_d.set_xlabel("Day of simulation (day 0 = Jan 1)")
    ax_d.set_ylabel("Energy (MWh / day)")
    ax_d.set_title(f"Daily dispatch vs demand ({n_full_days} days)")
    ax_d.set_xlim(0, n_full_days - 1)
    ax_d.set_ylim(bottom=0)
    ax_d.legend(loc="upper left", fontsize=9)
    ax_d.grid(True, alpha=0.3)

    # Row 1 left (spans two-thirds width): average 24-h day across every full day.
    tech_avg_day   = {k: avg_day(series_by_tech[k]) for k in TECH_ORDER}
    demand_avg_day = avg_day(demand_hourly)
    plot_hourly_stack(
        axes["avg"],
        list(range(24)),
        tech_avg_day,
        demand_avg_day,
        xlabel="Hour of day (UTC)",
        ylabel="Mean power across days (MW)",
        title=f"Average day: mean hourly dispatch vs mean demand ({n_full_days} days)",
    )

    # --- Pie chart: energy share over the whole duration (both layouts) ------------
    nonzero = [(TECH_LABELS[k], totals[k], TECH_COLORS[k])
               for k in TECH_ORDER if totals[k] > 1e-6]
    if nonzero:
        pie_labels, pie_sizes, pie_colors = zip(*nonzero)
        axes["pie"].pie(
            pie_sizes,
            labels=pie_labels,
            colors=pie_colors,
            autopct="%1.1f%%",
            startangle=90,
            wedgeprops={"edgecolor": "white", "linewidth": 1},
        )
    axes["pie"].set_title(f"Energy share by technology ({N_HOURS} h total)")

    tag = ("unconstrained" if results["min_renewable_share"] is None
           else f"renew >= {results['min_renewable_share']:.0%}")
    fig.suptitle(
        f"Scenario: {tag}   |   Total lifetime cost: "
        f"{results['objective_EUR']/1e9:.2f} B EUR"
    )
    fig.tight_layout()

    if save_path:
        fig.savefig(save_path, dpi=120, bbox_inches="tight")
        print(f"Saved plot -> {save_path}")
    if show:
        plt.show()
    plt.close(fig)


# -----------------------------------------------------------------------------
# Run the optimization
# -----------------------------------------------------------------------------
if __name__ == "__main__":
    # Local import to avoid a circular dependency: economic_analysis
    # imports optimization at module scope.
    from economic_analysis import (
        calculate_cost_breakdown, format_cost_breakdown,
        cost_breakdown_for_export, plot_cost_breakdown,
    )

    r = build_and_solve(min_renewable_share=None, include_nuclear=True)

    tag = ("unconstrained" if r["min_renewable_share"] is None
           else f"renew >= {r['min_renewable_share']:.0%}")
    c = r["capacity_MW"]
    print(f"scenario: {tag}")
    print(f"  nuclear       = {c['nuc']:>7.1f} MW")
    print(f"  gas           = {c['gas']:>7.1f} MW")
    print(f"  pv            = {c['pv']:>7.1f} MW")
    print(f"  wind onshore  = {c['wind_onshore']:>7.1f} MW")
    print(f"  wind offshore = {c['wind_offshore']:>7.1f} MW")
    print(f"  total cost    = {r['objective_EUR']/1e9:>7.3f} B EUR (lifetime, undiscounted)")

    # Per-plant cost breakdown + system LCOE.
    breakdown_df = calculate_cost_breakdown(r)
    print("\nCost breakdown (MEUR/yr, LCOE in EUR/MWh):")
    print(format_cost_breakdown(breakdown_df))

    system_row = breakdown_df.iloc[-1]
    print(
        f"\nSystem LCOE: {system_row['LCOE_EUR_MWh']:.2f} EUR/MWh "
        f"(total annual cost "
        f"{system_row['Total_annual_EUR'] / 1e6:,.1f} MEUR / "
        f"demand served "
        f"{sum(Pload.values()) / 1e6:.3f} TWh)"
    )

    cost_breakdown_for_export(breakdown_df).to_csv(
        "cost_breakdown_base.csv", index=False
    )
    print("\nSaved cost_breakdown_base.csv")

    plot_cost_breakdown(
        breakdown_df,
        save_path="cost_breakdown_base.png",
        title="Base case: per-plant costs and LCOE",
    )

    plot_results(r, save_path="plot.png")
