import optimization as opt
import pandas as pd

from economic_analysis import calculate_economics


# Renewable energy targets
targets = [0.20, 0.50, 0.80, 0.90, 1.00]

# Economic parameters to investigate
parameters = {
    "Gas OPEX": "OPEX_gas_per_kWh",
    "PV CAPEX": "CAPEX_pv_per_kW",
    "Onshore wind CAPEX": "CAPEX_wind_onshore_per_kW",
    "Offshore wind CAPEX": "CAPEX_wind_offshore_per_kW",
    "Nuclear CAPEX": "CAPEX_nuc_per_kW"
}

# Parameter variations
variations = [-0.20, 0.20]

rows = []

# Loop through all scenarios
for include_nuclear in [True, False]:

    scenario = (
        "with_nuclear" if include_nuclear
        else "without_nuclear"
    )

    for target in targets:

        print(f"\n--- {scenario}, {target:.0%} ---")

        # Reference optimization
        base_results = opt.build_and_solve(
            min_renewable_share=target,
            include_nuclear=include_nuclear
        )

        base_eco = calculate_economics(base_results)
        base_lcoe = base_eco["lcoe"]

        # Loop through economic parameters
        for parameter, attribute in parameters.items():

            original_value = getattr(opt, attribute)

            try:

                for change in variations:

                    new_value = original_value * (1 + change)

                    # Modify the economic parameter
                    setattr(opt, attribute, new_value)

                    # Re-optimize
                    results = opt.build_and_solve(
                        min_renewable_share=target,
                        include_nuclear=include_nuclear
                    )

                    eco = calculate_economics(results)

                    # Calculate LCOE variation
                    lcoe_change = (
                        (eco["lcoe"] - base_lcoe)
                        / base_lcoe * 100
                    )

                    # Store results
                    rows.append({
                        "Scenario": scenario,
                        "Target_percent": target * 100,
                        "Parameter": parameter,
                        "Change_percent": change * 100,
                        "Original_value": original_value,
                        "Modified_value": new_value,
                        "Base_LCOE": base_lcoe,
                        "New_LCOE": eco["lcoe"],
                        "LCOE_change_percent": lcoe_change,
                        "Total_cost_BEUR": eco["total_cost"] / 1e9,
                        "Actual_share_percent": eco["actual_share"] * 100,
                        **results["capacity_MW"]
                    })

                    print(
                        f"{parameter} | "
                        f"{change:+.0%} | "
                        f"LCOE: {eco['lcoe']:.2f} EUR/MWh | "
                        f"Change: {lcoe_change:+.2f}%"
                    )

            finally:

                # Restore original parameter
                setattr(opt, attribute, original_value)

        # Save intermediate results
        pd.DataFrame(rows).to_csv(
            "sensitivity_results.csv",
            index=False
        )

# Final results
sensitivity_df = pd.DataFrame(rows)

sensitivity_df.to_csv(
    "sensitivity_results.csv",
    index=False
)

print("\nSensitivity analysis completed.")
print(f"Total cases: {len(sensitivity_df)}")
print("Results saved to sensitivity_results.csv")