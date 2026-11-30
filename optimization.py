# Pyomo docs: https://pyomo.readthedocs.io/en/stable/
import pyomo.environ as pyo  # requires to have pyomo installed
import pandas  # requires to have pandas and openpyxl installed

# -----------------------------------------------------------------------------
# Data loading
# -----------------------------------------------------------------------------
# Representative day: take 24 consecutive hours starting from this hour-of-year.
# START_HOUR = 0 -> Jan 1, 00:00 UTC (first 24 h of each dataset).
# All four series are aligned by hour-of-year (ignoring the calendar year they
# were actually sampled in). Row 0 of every file is hour 0 UTC of Jan 1:
#   - demand:  2026-01-01T01:00:00+01:00 == 2026-01-01 00:00 UTC
#   - PV:      20230101:0009             == 2023-01-01 00:00 UTC (PVGIS offsets
#                                           the timestamp by 9 min but the hour
#                                           index is 0)
#   - wind:    2019-01-01 00:00          UTC
START_HOUR = 0
N_HOURS = 24
l_t = list(range(N_HOURS))

# --- Electric demand (MW) ----------------------------------------------------
# File:  export_DemandaEnCanarias_2026-11-25_17_48.csv
# Format: ';' separated, columns id;name;geoid;geoname;value;datetime.
# The 'value' column is hourly demand in MW.
demand_df = pandas.read_csv(
    "export_DemandaEnCanarias_2026-11-25_17_48.csv", sep=";"
)
Pload = {t: float(demand_df["value"].iloc[START_HOUR + t]) for t in l_t}

# --- PV capacity factor (0-1 per 1 kWp installed) ----------------------------
# File:  PV_data_Timeseries_28.450_-13.896_SA3_1kWp_crystSi_14_26deg_1deg_2023_2023.csv
# Format: 10 metadata lines, then CSV header 'time,P,G(i),H_sun,T2m,WS10m,Int'.
# Column 'P' is AC output in W for a 1 kWp system -> divide by 1000 for CF.
pv_df = pandas.read_csv(
    "PV_data_Timeseries_28.450_-13.896_SA3_1kWp_crystSi_14_26deg_1deg_2023_2023.csv",
    skiprows=10,
)
cf_pv = {t: float(pv_df["P"].iloc[START_HOUR + t]) / 1000.0 for t in l_t}

# --- Onshore wind capacity factor (0-1 per 1 kW installed) -------------------
# File:  wind_onshore_data_ninja_wind_28.0821_-14.3934_corrected.csv
# Format: 3 '#'-prefixed comment lines, then header 'time,electricity'.
# Column 'electricity' is kW output for a 1 kW system == capacity factor.
wind_onshore_df = pandas.read_csv(
    "wind_onshore_data_ninja_wind_28.0821_-14.3934_corrected.csv", skiprows=3
)
cf_wind_onshore = {
    t: float(wind_onshore_df["electricity"].iloc[START_HOUR + t]) for t in l_t
}

# --- Offshore wind capacity factor (0-1 per 1 kW installed) ------------------
# Same format as the onshore file, different location.
wind_offshore_df = pandas.read_csv(
    "wind_offshore_data_ninja_wind_28.4437_-13.7764_corrected.csv", skiprows=3
)
cf_wind_offshore = {
    t: float(wind_offshore_df["electricity"].iloc[START_HOUR + t]) for t in l_t
}

# -----------------------------------------------------------------------------
# Cost assumptions (module scope so they are easy to tweak in one place)
#
# Objective: minimize total (undiscounted) lifetime cost.
#
# We have two different OPEX styles:
#   - Gas has VARIABLE OPEX (fuel + variable O&M), proportional to kWh produced:
#       OPEX_gas_annual = sum_t Pgas_hourly[t] [MW] * 1 h    # daily MWh
#                        * 365                                # -> annual MWh
#                        * OPEX_gas_per_kWh [EUR/kWh]
#                        * 1e3 [kWh/MWh]
#   - Renewables have FIXED O&M, proportional to installed kW (no fuel cost):
#       OPEX_k_annual   = Pk_capacity [MW]
#                        * OPEX_k_per_kW_per_yr [EUR/kW/yr]
#                        * 1e3 [kW/MW]
#
# CAPEX formula:
#       CAPEX_k         = Pk_capacity [MW] * CAPEX_k_per_kW [EUR/kW] * 1e3 [kW/MW]
# Lifetime objective:
#       lifetime_k      = CAPEX_k + OPEX_k_annual * LIFETIME_YEARS
#
# Notes / simplifications:
#   - One representative day repeated 365x (no seasonality, no weekdays).
#   - No discounting: LIFETIME_YEARS of OPEX valued at face value.
#   - LIFETIME_YEARS makes OPEX comparable to CAPEX; without it the optimiser
#     would under-weight operating cost.
# -----------------------------------------------------------------------------
LIFETIME_YEARS = 50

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


# -----------------------------------------------------------------------------
# Model + solve, wrapped in a function for easy re-runs across scenarios.
# -----------------------------------------------------------------------------
def build_and_solve(
    min_renewable_share: float | None = None,  # e.g. 0.8 for 80% renewable energy
) -> dict:
    """Build, solve, and return results for the 4-technology sizing problem.

    Parameters
    ----------
    min_renewable_share : float or None
        If set, enforces  sum_t (PV + onshore + offshore) >=
        min_renewable_share * sum_t Pload[t]  on the representative day
        (equivalent to the same share on the whole year since each day is
        repeated 365x).

    Returns
    -------
    dict with keys 'min_renewable_share', 'capacity_MW', 'hourly_MW',
    'objective_EUR'.
    """
    model = pyo.ConcreteModel()
    model.t = pyo.Set(initialize=l_t)

    # Capacity variables (MW, scalar)
    model.Pgas_capacity           = pyo.Var(within=pyo.NonNegativeReals)
    model.Ppv_capacity            = pyo.Var(within=pyo.NonNegativeReals)
    model.Pwind_onshore_capacity  = pyo.Var(within=pyo.NonNegativeReals)
    model.Pwind_offshore_capacity = pyo.Var(within=pyo.NonNegativeReals)

    # Hourly dispatch variables (MW, one per hour)
    model.Pgas_hourly           = pyo.Var(model.t, within=pyo.NonNegativeReals)
    model.Ppv_hourly            = pyo.Var(model.t, within=pyo.NonNegativeReals)
    model.Pwind_onshore_hourly  = pyo.Var(model.t, within=pyo.NonNegativeReals)
    model.Pwind_offshore_hourly = pyo.Var(model.t, within=pyo.NonNegativeReals)

    # Balance constraint: total generation must meet demand at every hour.
    def constraint_balance(m, t):
        return (
            m.Pgas_hourly[t]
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
        CAPEX_gas           = m.Pgas_capacity           * CAPEX_gas_per_kW           * 10**3
        CAPEX_pv            = m.Ppv_capacity            * CAPEX_pv_per_kW            * 10**3
        CAPEX_wind_onshore  = m.Pwind_onshore_capacity  * CAPEX_wind_onshore_per_kW  * 10**3
        CAPEX_wind_offshore = m.Pwind_offshore_capacity * CAPEX_wind_offshore_per_kW * 10**3

        # Gas: variable OPEX (fuel + var O&M), proportional to MWh produced.
        OPEX_gas           = sum(m.Pgas_hourly[t] for t in l_t) * 365 * OPEX_gas_per_kWh * 10**3
        # Renewables: fixed O&M, proportional to installed capacity (EUR/kW/yr).
        OPEX_pv            = m.Ppv_capacity            * OPEX_pv_per_kW_per_yr            * 10**3
        OPEX_wind_onshore  = m.Pwind_onshore_capacity  * OPEX_wind_onshore_per_kW_per_yr  * 10**3
        OPEX_wind_offshore = m.Pwind_offshore_capacity * OPEX_wind_offshore_per_kW_per_yr * 10**3

        CAPEX_total = CAPEX_gas + CAPEX_pv + CAPEX_wind_onshore + CAPEX_wind_offshore
        OPEX_annual = OPEX_gas  + OPEX_pv  + OPEX_wind_onshore  + OPEX_wind_offshore
        return CAPEX_total + OPEX_annual * LIFETIME_YEARS

    model.goal = pyo.Objective(rule=func_obj, sense=pyo.minimize)

    # Solve
    opt = pyo.SolverFactory("highs")
    opt.solve(model)

    # Collect results into a dict for easy comparison across scenarios
    return {
        "min_renewable_share": min_renewable_share,
        "capacity_MW": {
            "gas":           pyo.value(model.Pgas_capacity),
            "pv":            pyo.value(model.Ppv_capacity),
            "wind_onshore":  pyo.value(model.Pwind_onshore_capacity),
            "wind_offshore": pyo.value(model.Pwind_offshore_capacity),
        },
        "hourly_MW": {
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
TECH_ORDER  = ["pv", "won", "woff", "gas"]  # stacking order (bottom -> top)
TECH_LABELS = {"pv": "PV", "won": "Wind onshore", "woff": "Wind offshore", "gas": "Gas"}
TECH_COLORS = {"pv": "#f4c430", "won": "#4fa3d1", "woff": "#2e6db4", "gas": "#888888"}


def plot_results(results: dict, save_path: str | None = None, show: bool = False):
    """Make a 2-panel figure for one solved scenario.

    Left panel : stacked dispatch (MW) across the 24-hour representative day,
                 with the demand profile overlaid as a dashed black line.
    Right panel: pie chart of each technology's share of the day's energy
                 production (MWh), which equals its share of the year's
                 energy under our 'one representative day repeated' model.
    """
    import matplotlib.pyplot as plt

    hourly = results["hourly_MW"]
    # Pyomo may return `None` or tiny negative values ('-0.0') -- clip to 0.
    def clean(seq_dict):
        return [max(0.0, (seq_dict[t] or 0.0)) for t in l_t]

    series_by_tech = {k: clean(hourly[k]) for k in TECH_ORDER}
    demand         = [Pload[t] for t in l_t]

    fig, (ax_dispatch, ax_pie) = plt.subplots(1, 2, figsize=(14, 5))

    # --- Left: stacked dispatch vs demand ---
    ax_dispatch.stackplot(
        l_t,
        [series_by_tech[k] for k in TECH_ORDER],
        labels=[TECH_LABELS[k] for k in TECH_ORDER],
        colors=[TECH_COLORS[k] for k in TECH_ORDER],
        alpha=0.85,
    )
    ax_dispatch.plot(l_t, demand, "k--", linewidth=2, label="Demand")
    ax_dispatch.set_xlabel("Hour of representative day (UTC)")
    ax_dispatch.set_ylabel("Power (MW)")
    ax_dispatch.set_title("Hourly dispatch vs demand")
    ax_dispatch.set_xticks(range(0, N_HOURS, 3))
    ax_dispatch.set_xlim(0, N_HOURS - 1)
    ax_dispatch.set_ylim(bottom=0)
    ax_dispatch.legend(loc="upper left", fontsize=9)
    ax_dispatch.grid(True, alpha=0.3)

    # --- Right: production-share pie ---
    totals = {k: sum(series_by_tech[k]) for k in TECH_ORDER}  # MWh over the day
    nonzero = [(TECH_LABELS[k], totals[k], TECH_COLORS[k])
               for k in TECH_ORDER if totals[k] > 1e-6]
    if nonzero:
        pie_labels, pie_sizes, pie_colors = zip(*nonzero)
        ax_pie.pie(
            pie_sizes,
            labels=pie_labels,
            colors=pie_colors,
            autopct="%1.1f%%",
            startangle=90,
            wedgeprops={"edgecolor": "white", "linewidth": 1},
        )
    ax_pie.set_title("Energy share by technology (daily MWh)")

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
    r = build_and_solve(min_renewable_share=None)

    tag = ("unconstrained" if r["min_renewable_share"] is None
           else f"renew >= {r['min_renewable_share']:.0%}")
    c = r["capacity_MW"]
    print(f"scenario: {tag}")
    print(f"  gas           = {c['gas']:>7.1f} MW")
    print(f"  pv            = {c['pv']:>7.1f} MW")
    print(f"  wind onshore  = {c['wind_onshore']:>7.1f} MW")
    print(f"  wind offshore = {c['wind_offshore']:>7.1f} MW")
    print(f"  total cost    = {r['objective_EUR']/1e9:>7.3f} B EUR (lifetime, undiscounted)")

    plot_results(r, save_path="plot.png")
