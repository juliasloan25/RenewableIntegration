import pandas as pd
import matplotlib.pyplot as plt
from pathlib import Path

# Load results
summary = pd.read_csv("scenario_summary.csv")
technology = pd.read_csv("technology_costs.csv")

# Create output folder
output = Path("comparison_figures")
output.mkdir(exist_ok=True)

# Technology colors
colors = {
    "nuc": "#b86ebb",
    "pv": "#f4c430",
    "won": "#4fa3d1",
    "woff": "#2e6db4",
    "gas": "#888888"
}

labels = {
    "nuc": "Nuclear",
    "pv": "Solar PV",
    "won": "Onshore wind",
    "woff": "Offshore wind",
    "gas": "Gas"
}

scenarios = {
    "with_nuclear": "With nuclear",
    "without_nuclear": "Without nuclear"
}

targets = [20, 50, 80, 90, 100]

# Common plot settings
plt.rcParams.update({
    "font.size": 11,
    "figure.figsize": (9, 5),
    "axes.grid": True,
    "grid.alpha": 0.25,
    "axes.axisbelow": True
})


def save_plot(filename):
    plt.tight_layout()
    plt.savefig(output / filename, dpi=300,
                bbox_inches="tight")
    plt.close()

plt.figure()

for scenario, label in scenarios.items():

    data = summary[summary["Scenario"] == scenario]

    plt.plot(
        data["Target_percent"],
        data["Actual_share_percent"],
        marker="o",
        linewidth=2,
        label=label
    )

plt.plot(
    targets,
    targets,
    "--",
    color="black",
    label="Minimum target"
)

plt.xlabel("Renewable energy target (%)")
plt.ylabel("Actual renewable energy share (%)")
plt.title("Target vs actual renewable energy share")
plt.xticks(targets)
plt.ylim(0, 105)
plt.legend()

save_plot("01_renewable_share.png")

plt.figure()

for scenario, label in scenarios.items():

    data = summary[summary["Scenario"] == scenario]

    plt.plot(
        data["Target_percent"],
        data["Total_cost_BEUR"],
        marker="o",
        linewidth=2,
        label=label
    )

plt.yscale("log")

plt.xlabel("Renewable energy target (%)")
plt.ylabel("Total lifetime cost (B EUR)")
plt.title("Total system cost vs renewable energy target")
plt.xticks(targets)
plt.legend()

save_plot("02_total_cost.png")

plt.figure()

for scenario, label in scenarios.items():

    data = summary[summary["Scenario"] == scenario]

    plt.plot(
        data["Target_percent"],
        data["LCOE_EUR_MWh"],
        marker="o",
        linewidth=2,
        label=label
    )

plt.yscale("log")

plt.xlabel("Renewable energy target (%)")
plt.ylabel("System LCOE (EUR/MWh)")
plt.title("LCOE vs renewable energy target")
plt.xticks(targets)
plt.legend()

save_plot("03_lcoe.png")

capacity_columns = [
    "nuc",
    "pv",
    "wind_onshore",
    "wind_offshore",
    "gas"
]

capacity_colors = [
    colors["nuc"],
    colors["pv"],
    colors["won"],
    colors["woff"],
    colors["gas"]
]

for scenario, label in scenarios.items():

    data = summary[
        (summary["Scenario"] == scenario)
        & (summary["Target_percent"] < 100)
    ].copy()

    data = data.set_index("Target_percent")

    ax = data[capacity_columns].plot(
        kind="bar",
        stacked=True,
        color=capacity_colors,
        figsize=(9, 5)
    )

    ax.set_xlabel("Renewable energy target (%)")
    ax.set_ylabel("Installed capacity (MW)")
    ax.set_title(f"Installed capacity - {label}")
    ax.set_xticklabels(["20%", "50%", "80%", "90%"],
                       rotation=0)

    ax.legend([
        "Nuclear",
        "Solar PV",
        "Onshore wind",
        "Offshore wind",
        "Gas"
    ])

    save_plot(f"04_capacity_{scenario}.png")

tech_order = ["nuc", "pv", "won", "woff", "gas"]

for scenario, label in scenarios.items():

    data = technology[
        technology["Scenario"] == scenario
    ]

    energy = data.pivot(
        index="Target_percent",
        columns="Technology",
        values="Energy_MWh"
    )

    energy = energy[tech_order]

    # Convert energy to percentage
    energy_share = energy.div(
        energy.sum(axis=1),
        axis=0
    ) * 100

    ax = energy_share.plot(
        kind="bar",
        stacked=True,
        color=[colors[t] for t in tech_order],
        figsize=(9, 5)
    )

    ax.set_xlabel("Renewable energy target (%)")
    ax.set_ylabel("Energy share (%)")
    ax.set_title(f"Electricity generation mix - {label}")
    ax.set_ylim(0, 100)
    ax.set_xticklabels(
        ["20%", "50%", "80%", "90%", "100%"],
        rotation=0
    )

    ax.legend([labels[t] for t in tech_order])

    save_plot(f"05_energy_mix_{scenario}.png")
for scenario, label in scenarios.items():

    data = summary[
        (summary["Scenario"] == scenario)
        & (summary["Target_percent"] < 100)
    ].copy()

    data = data.set_index("Target_percent")

    ax = data[
        ["CAPEX_BEUR", "Lifetime_OPEX_BEUR"]
    ].plot(
        kind="bar",
        stacked=True,
        color=["#4fa3d1", "#f4c430"],
        figsize=(9, 5)
    )

    ax.set_xlabel("Renewable energy target (%)")
    ax.set_ylabel("Lifetime cost (B EUR)")
    ax.set_title(f"CAPEX and OPEX breakdown - {label}")

    ax.set_xticklabels(
        ["20%", "50%", "80%", "90%"],
        rotation=0
    )

    ax.legend(["CAPEX", "Lifetime OPEX"])

    save_plot(f"06_cost_breakdown_{scenario}.png")

print("All comparison figures saved successfully.")