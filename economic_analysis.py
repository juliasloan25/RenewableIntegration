import optimization as opt
import pandas as pd
import math


def calculate_cost_breakdown(results) -> pd.DataFrame:
    """Per-plant annual cost breakdown for a solved scenario.

    Columns (EUR/yr unless noted):
      Technology, Capacity_MW, Energy_MWh,
      Annualized_CAPEX, Fixed_OM, Variable_OM, Total, LCOE

    Notes
    -----
    - Annualized CAPEX = CAPEX_per_kW * capacity_kW / lifetime (undiscounted,
      straight-line amortization). This matches the optimization's framing,
      which also uses no discount rate.
    - Gas OPEX is kept lumped under Variable_OM (fuel + var O&M) because the
      model uses a single 0.15 EUR/kWh figure. Fuel is not a separate column.
    - CO2 is not a column because the optimization did not price it.
    """
    capacity = results["capacity_MW"]
    hourly = results["hourly_MW"]

    # tech_key -> (display_name, capacity_dict_key, hourly_dict_key,
    #              capex_per_kW, lifetime_yr,
    #              fixed_om_per_kW_yr, var_om_per_kWh)
    tech_info = {
        "nuc": (
            "Nuclear", "nuc", "nuc",
            opt.CAPEX_nuc_per_kW, opt.LIFETIME_nuc_yr,
            0.0, opt.OPEX_nuc_per_kWh,
        ),
        "gas": (
            "Gas", "gas", "gas",
            opt.CAPEX_gas_per_kW, opt.LIFETIME_gas_yr,
            0.0, opt.OPEX_gas_per_kWh,
        ),
        "pv": (
            "PV", "pv", "pv",
            opt.CAPEX_pv_per_kW, opt.LIFETIME_pv_yr,
            opt.OPEX_pv_per_kW_per_yr, 0.0,
        ),
        "won": (
            "Wind onshore", "wind_onshore", "won",
            opt.CAPEX_wind_onshore_per_kW, opt.LIFETIME_wind_onshore_yr,
            opt.OPEX_wind_onshore_per_kW_per_yr, 0.0,
        ),
        "woff": (
            "Wind offshore", "wind_offshore", "woff",
            opt.CAPEX_wind_offshore_per_kW, opt.LIFETIME_wind_offshore_yr,
            opt.OPEX_wind_offshore_per_kW_per_yr, 0.0,
        ),
    }

    rows = []
    for _, info in tech_info.items():
        (name, cap_key, h_key,
         capex_per_kW, lifetime_yr,
         fixed_om_per_kW_yr, var_om_per_kWh) = info

        cap_MW = capacity[cap_key] or 0.0
        cap_kW = cap_MW * 1000.0

        energy_MWh = sum(
            (v or 0.0) for v in hourly[h_key].values()
        )

        annualized_capex = cap_kW * capex_per_kW / lifetime_yr  # EUR/yr
        fixed_om         = cap_kW * fixed_om_per_kW_yr   # EUR/yr
        variable_om      = energy_MWh * 1000.0 * var_om_per_kWh  # EUR/yr

        total = annualized_capex + fixed_om + variable_om

        # Per-technology LCOE: plant cost / plant generation.
        # NaN for zero-generation plants (undefined, don't report).
        lcoe = total / energy_MWh if energy_MWh > 0 else float("nan")

        rows.append({
            "Technology": name,
            "Capacity_MW": cap_MW,
            "Energy_MWh": energy_MWh,
            "Annualized_CAPEX_EUR": annualized_capex,
            "Fixed_OM_EUR": fixed_om,
            "Variable_OM_EUR": variable_om,
            "Total_annual_EUR": total,
            "LCOE_EUR_MWh": lcoe,
        })

    df = pd.DataFrame(rows)

    # System total row.
    # System LCOE uses total demand served as the denominator.
    # In this model the balance constraint is strict equality,
    # so served = Pload every hour and no energy is unserved.
    total_annual = df["Total_annual_EUR"].sum()
    total_served_MWh = sum(opt.Pload.values())

    total_row = {
        "Technology": "SYSTEM TOTAL",
        "Capacity_MW": df["Capacity_MW"].sum(),
        "Energy_MWh": df["Energy_MWh"].sum(),
        "Annualized_CAPEX_EUR": df["Annualized_CAPEX_EUR"].sum(),
        "Fixed_OM_EUR": df["Fixed_OM_EUR"].sum(),
        "Variable_OM_EUR": df["Variable_OM_EUR"].sum(),
        "Total_annual_EUR": total_annual,
        "LCOE_EUR_MWh": total_annual / total_served_MWh,
    }
    df = pd.concat([df, pd.DataFrame([total_row])], ignore_index=True)

    return df


# Human-readable "Quantity (unit)" labels used when exporting the breakdown
# to CSV for the report. Keep the DataFrame's internal column names
# programmatic so downstream code (e.g. `system_row["LCOE_EUR_MWh"]`) works.
_COST_BREAKDOWN_EXPORT_COLUMNS = {
    "Technology":           "Technology",
    "Capacity_MW":          "Capacity (MW)",
    "Energy_MWh":           "Energy (MWh)",
    "Annualized_CAPEX_EUR": "Annualized CAPEX (EUR/yr)",
    "Fixed_OM_EUR":         "Fixed O&M (EUR/yr)",
    "Variable_OM_EUR":      "Variable O&M (EUR/yr)",
    "Total_annual_EUR":     "Total annual cost (EUR/yr)",
    "LCOE_EUR_MWh":         "LCOE (EUR/MWh)",
}


def cost_breakdown_for_export(df: pd.DataFrame) -> pd.DataFrame:
    """Report-ready breakdown: 'Quantity (unit)' headers, scientific
    notation values with 4 significant figures."""
    out = df.copy()
    for col in out.columns:
        if col == "Technology":
            continue
        out[col] = out[col].apply(lambda x: f"{x:.3e}")
    return out.rename(columns=_COST_BREAKDOWN_EXPORT_COLUMNS)


def plot_cost_breakdown(
    df: pd.DataFrame,
    save_path: str | None = None,
    show: bool = False,
    title: str = "Per-plant costs and LCOE",
):
    """Two-panel figure visualizing the cost breakdown DataFrame.

    Left:  stacked bar of (Annualized CAPEX, Fixed O&M, Variable O&M) per
           plant, in MEUR/yr. Easier to compare than the raw table.
    Right: LCOE per plant, with the system LCOE drawn as a dashed line.

    The 'SYSTEM TOTAL' row is used only for the reference LCOE line.
    Technologies with zero generation are omitted.
    """
    import matplotlib.pyplot as plt
    import numpy as np

    plants = df[df["Technology"] != "SYSTEM TOTAL"].copy()
    system = df[df["Technology"] == "SYSTEM TOTAL"].iloc[0]
    plants = plants[plants["Energy_MWh"] > 0].reset_index(drop=True)

    # Cost-component colors: CAPEX distinct, O&M (fixed + variable) merged
    # into a single color so they read as one visual "O&M" block.
    color_capex = "#2e6db4"
    color_om    = "#d97732"
    # Per-technology colors for the LCOE bars, matching the dispatch palette
    tech_colors = {
        "Nuclear":       "#b86ebb",
        "PV":            "#f4c430",
        "Wind onshore":  "#4fa3d1",
        "Wind offshore": "#2e6db4",
        "Gas":           "#888888",
    }
    color_system = "#2f2f2f"  # neutral dark color for the "System" bar

    n = len(plants)
    x_plants = np.arange(n, dtype=float)

    fig, axes = plt.subplots(1, 2, figsize=(12, 5))

    # --- Left: stacked cost components (CAPEX + O&M), plants only ----------
    ax = axes[0]
    capex_M = plants["Annualized_CAPEX_EUR"].to_numpy() / 1e6
    om_M = (
        plants["Fixed_OM_EUR"].to_numpy()
        + plants["Variable_OM_EUR"].to_numpy()
    ) / 1e6

    ax.bar(x_plants, capex_M, color=color_capex, label="Annualized CAPEX")
    ax.bar(x_plants, om_M, bottom=capex_M, color=color_om,
           label="O&M (fixed + variable, incl. fuel)")

    ax.set_xticks(x_plants)
    ax.set_xticklabels(plants["Technology"], rotation=15, ha="right")
    ax.set_ylabel("Annual cost (MEUR / yr)")
    ax.set_title("Cost breakdown per plant")
    ax.legend(loc="upper right", fontsize=9)
    ax.grid(True, alpha=0.3, axis="y")
    ax.set_axisbelow(True)

    # --- Right: LCOE per plant + System LCOE bar ------------
    ax = axes[1]
    bar_colors = [tech_colors.get(t, "#999") for t in plants["Technology"]]
    lcoe_vals = plants["LCOE_EUR_MWh"].to_numpy()
    sys_lcoe = float(system["LCOE_EUR_MWh"])

    x_system = n  # immediately after the last plant bar, no gap
    x_all = np.concatenate([x_plants, [x_system]])
    labels_all = list(plants["Technology"]) + ["System"]

    ax.bar(x_plants, lcoe_vals, color=bar_colors)
    ax.bar(x_system, sys_lcoe, color=color_system,
           edgecolor="black", linewidth=1.5)

    for xi, v in zip(x_plants, lcoe_vals):
        ax.annotate(f"{v:.1f}", (xi, v), ha="center", va="bottom", fontsize=9)
    ax.annotate(
        f"{sys_lcoe:.1f}", (x_system, sys_lcoe),
        ha="center", va="bottom", fontsize=9, fontweight="bold",
    )

    ax.set_xticks(x_all)
    ax.set_xticklabels(labels_all, rotation=15, ha="right")
    ax.set_ylabel("LCOE (EUR / MWh)")
    ax.set_title("LCOE per plant")
    ax.grid(True, alpha=0.3, axis="y")
    ax.set_axisbelow(True)
    ax.set_ylim(top=max(lcoe_vals.max(), sys_lcoe) * 1.15)

    fig.suptitle(title, fontsize=13)
    fig.tight_layout()

    if save_path:
        fig.savefig(save_path, dpi=150, bbox_inches="tight")
        print(f"Saved plot -> {save_path}")
    if show:
        plt.show()
    plt.close(fig)


def format_cost_breakdown(df: pd.DataFrame) -> str:
    """Pretty print the breakdown in MEUR/yr for readability."""
    show = df.copy()
    # Convert EUR -> MEUR/yr, keep LCOE in EUR/MWh.
    for col in [
        "Annualized_CAPEX_EUR", "Fixed_OM_EUR", "Variable_OM_EUR",
        "Total_annual_EUR",
    ]:
        show.insert(
            len(show.columns),
            col.replace("_EUR", "_MEUR_yr"),
            show[col] / 1e6,
        )
        del show[col]
    # Reorder: put LCOE last.
    lcoe_col = show.pop("LCOE_EUR_MWh")
    show["LCOE_EUR_MWh"] = lcoe_col
    return show.to_string(
        index=False,
        float_format=lambda x: f"{x:,.2f}",
    )


def calculate_economics(results):

    capacity = results["capacity_MW"]
    hourly = results["hourly_MW"]
    years = opt.TIMELINE_YEARS

    # Annual energy generation (MWh)
    energy = {
        tech: sum(values.values())
        for tech, values in hourly.items()
    }

    # CAPEX (EUR)
    capex = {
        "nuc": capacity["nuc"] * 1000
        * opt.CAPEX_nuc_per_kW * opt.N_BUILDS_nuc,

        "gas": capacity["gas"] * 1000
        * opt.CAPEX_gas_per_kW * opt.N_BUILDS_gas,

        "pv": capacity["pv"] * 1000
        * opt.CAPEX_pv_per_kW * opt.N_BUILDS_pv,

        "won": capacity["wind_onshore"] * 1000
        * opt.CAPEX_wind_onshore_per_kW * opt.N_BUILDS_won,

        "woff": capacity["wind_offshore"] * 1000
        * opt.CAPEX_wind_offshore_per_kW * opt.N_BUILDS_woff
    }

    # Annual OPEX (EUR/year)
    opex = {
        "nuc": energy["nuc"] * 1000
        * opt.OPEX_nuc_per_kWh,

        "gas": energy["gas"] * 1000
        * opt.OPEX_gas_per_kWh,

        "pv": capacity["pv"] * 1000
        * opt.OPEX_pv_per_kW_per_yr,

        "won": capacity["wind_onshore"] * 1000
        * opt.OPEX_wind_onshore_per_kW_per_yr,

        "woff": capacity["wind_offshore"] * 1000
        * opt.OPEX_wind_offshore_per_kW_per_yr
    }

    total_capex = sum(capex.values())
    annual_opex = sum(opex.values())
    lifetime_opex = annual_opex * years

    total_cost = total_capex + lifetime_opex

    annual_demand = sum(opt.Pload.values())

    lcoe = total_cost / (annual_demand * years)

    renewable_energy = (
        energy["pv"] + energy["won"] + energy["woff"]
    )

    actual_share = renewable_energy / annual_demand

    # Validate economic calculations
    assert math.isclose(
        total_cost,
        results["objective_EUR"],
        rel_tol=1e-8,
        abs_tol=0.01
    ), "Cost validation failed"

    return {
        "energy": energy,
        "capex": capex,
        "opex": opex,
        "total_capex": total_capex,
        "annual_opex": annual_opex,
        "lifetime_opex": lifetime_opex,
        "total_cost": total_cost,
        "lcoe": lcoe,
        "actual_share": actual_share
    }


if __name__ == "__main__":

    targets = [0.20, 0.50, 0.80, 0.90, 1.00]

    summary_rows = []
    technology_rows = []
    breakdown_rows = []

    for include_nuclear in [True, False]:

        scenario = (
            "with_nuclear" if include_nuclear
            else "without_nuclear"
        )

        for target in targets:

            print(f"\nRunning {scenario}, {target:.0%}")

            results = opt.build_and_solve(
                min_renewable_share=target,
                include_nuclear=include_nuclear
            )

            eco = calculate_economics(results)

            # System-level results
            summary_rows.append({
                "Scenario": scenario,
                "Target_percent": target * 100,
                "Actual_share_percent": eco["actual_share"] * 100,
                **results["capacity_MW"],
                "CAPEX_BEUR": eco["total_capex"] / 1e9,
                "Annual_OPEX_MEUR": eco["annual_opex"] / 1e6,
                "Lifetime_OPEX_BEUR": eco["lifetime_opex"] / 1e9,
                "Total_cost_BEUR": eco["total_cost"] / 1e9,
                "LCOE_EUR_MWh": eco["lcoe"]
            })

            # Technology-level results
            for tech in eco["energy"]:

                technology_rows.append({
                    "Scenario": scenario,
                    "Target_percent": target * 100,
                    "Technology": tech,
                    "Energy_MWh": eco["energy"][tech],
                    "CAPEX_BEUR": eco["capex"][tech] / 1e9,
                    "Annual_OPEX_MEUR": eco["opex"][tech] / 1e6,
                    "Lifetime_cost_BEUR": (
                        eco["capex"][tech]
                        + eco["opex"][tech] * opt.TIMELINE_YEARS
                    ) / 1e9
                })

            print(f"LCOE: {eco['lcoe']:.2f} EUR/MWh")
            print("Cost validation: PASSED")

            # Per-plant cost breakdown (annualized CAPEX + O&M + fuel + CO2)
            # and LCOE (per tech + system row).
            breakdown_df = calculate_cost_breakdown(results)
            print("\nCost breakdown (MEUR/yr, LCOE in EUR/MWh):")
            print(format_cost_breakdown(breakdown_df))

            system_row = breakdown_df.iloc[-1]
            print(
                f"\nSystem LCOE: {system_row['LCOE_EUR_MWh']:.2f} EUR/MWh "
                f"(total annual cost "
                f"{system_row['Total_annual_EUR'] / 1e6:,.1f} MEUR / "
                f"demand served "
                f"{sum(opt.Pload.values()) / 1e6:.3f} TWh)"
            )

            tagged = breakdown_df.copy()
            tagged.insert(0, "Scenario", scenario)
            tagged.insert(1, "Target_percent", target * 100)
            breakdown_rows.append(tagged)

    # Convert results to tables
    summary_df = pd.DataFrame(summary_rows)
    technology_df = pd.DataFrame(technology_rows)

    breakdown_df_all = pd.concat(breakdown_rows, ignore_index=True)

    # Export CSV files
    summary_df.to_csv("scenario_summary.csv", index=False)
    technology_df.to_csv("technology_costs.csv", index=False)
    breakdown_df_all.to_csv("cost_breakdown.csv", index=False)

    print("\n--- FINAL SUMMARY ---")
    print(summary_df.to_string(index=False))

    print("\nCSV files saved successfully.")
