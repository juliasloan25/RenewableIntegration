import optimization as opt
import pandas as pd
import math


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

    # Convert results to tables
    summary_df = pd.DataFrame(summary_rows)
    technology_df = pd.DataFrame(technology_rows)

    # Export CSV files
    summary_df.to_csv("scenario_summary.csv", index=False)
    technology_df.to_csv("technology_costs.csv", index=False)

    print("\n--- FINAL SUMMARY ---")
    print(summary_df.to_string(index=False))

    print("\nCSV files saved successfully.")