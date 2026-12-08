from optimization import build_and_solve, plot_results, Pload

renewable_targets = [0.20, 0.50, 0.80, 0.90, 1.00]

total_demand = sum(Pload.values())

for include_nuclear in [True, False]:

    scenario = "with_nuclear" if include_nuclear else "without_nuclear"

    for target in renewable_targets:

        print(f"\nScenario: {scenario}")
        print(f"Renewable target: {target:.0%}")

        results = build_and_solve(
            min_renewable_share=target,
            include_nuclear=include_nuclear
        )

        capacities = results["capacity_MW"]
        hourly = results["hourly_MW"]

        renewable_energy = (
            sum(hourly["pv"].values())
            + sum(hourly["won"].values())
            + sum(hourly["woff"].values())
        )

        actual_share = renewable_energy / total_demand

        print(f"Actual renewable share: {actual_share:.2%}")

        print("Installed capacities (MW):")
        for tech, capacity in capacities.items():
            print(f"  {tech}: {capacity:.2f}")

        print(
            f"Total lifetime cost: "
            f"{results['objective_EUR'] / 1e9:.4f} B EUR"
        )

        plot_results(
            results,
            save_path=f"renewable_{target:.0%}_{scenario}.png"
        )