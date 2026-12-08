import pandas as pd
import matplotlib.pyplot as plt
import numpy as np
from pathlib import Path

df = pd.read_csv("sensitivity_results.csv")

output = Path("sensitivity_figures")
output.mkdir(exist_ok=True)

scenarios = {
    "with_nuclear": "Nuclear allowed",
    "without_nuclear": "Nuclear excluded"
}

plt.rcParams.update({
    "font.size": 11,
    "figure.figsize": (9, 5),
    "axes.grid": True,
    "grid.alpha": 0.25,
    "axes.axisbelow": True
})


def save_plot(filename):
    plt.tight_layout()
    plt.savefig(
        output / filename,
        dpi=300,
        bbox_inches="tight"
    )
    plt.close()

for scenario, label in scenarios.items():

    for target in [20, 50, 80, 90, 100]:

        data = df[
            (df["Scenario"] == scenario)
            & (df["Target_percent"] == target)
        ]

        pivot = data.pivot(
            index="Parameter",
            columns="Change_percent",
            values="LCOE_change_percent"
        )

        # Sort by maximum absolute impact
        order = pivot.abs().max(axis=1).sort_values().index
        pivot = pivot.loc[order]

        y = np.arange(len(pivot))

        fig, ax = plt.subplots()

        ax.barh(
            y,
            pivot[-20],
            color="#4fa3d1",
            label="-20% parameter cost"
        )

        ax.barh(
            y,
            pivot[20],
            color="#d97732",
            label="+20% parameter cost"
        )

        ax.set_yticks(y)
        ax.set_yticklabels(pivot.index)

        ax.axvline(0, color="black", linewidth=1)

        ax.set_xlim(-13, 13)

        ax.set_xlabel("LCOE change (%)")

        ax.set_title(
            f"Sensitivity analysis - {target}% renewables\n"
            f"{label}"
        )

        ax.legend(loc="lower center",
                  bbox_to_anchor=(0.5, -0.28),
                  ncol=2)

        save_plot(
            f"tornado_{target}_{scenario}.png"
        )

for scenario, label in scenarios.items():

    data = df[
        (df["Scenario"] == scenario)
        & (df["Change_percent"] == 20)
    ]

    plt.figure()

    for parameter in data["Parameter"].unique():

        subset = data[
            data["Parameter"] == parameter
        ].sort_values("Target_percent")

        plt.plot(
            subset["Target_percent"],
            subset["LCOE_change_percent"],
            marker="o",
            linewidth=2,
            label=parameter
        )

    plt.xlabel("Renewable energy target (%)")
    plt.ylabel("LCOE change (%)")

    plt.title(
        f"Impact of a 20% cost increase\n{label}"
    )

    plt.xticks([20, 50, 80, 90, 100])
    plt.ylim(-0.5, 13)

    plt.legend()

    save_plot(
        f"sensitivity_vs_target_{scenario}.png"
    )
for scenario, label in scenarios.items():

    data = df[
        (df["Scenario"] == scenario)
        & (df["Target_percent"] < 100)
    ]

    grouped = data.groupby("Target_percent")

    base = grouped["Base_LCOE"].first()
    minimum = grouped["New_LCOE"].min()
    maximum = grouped["New_LCOE"].max()

    plt.figure()

    plt.fill_between(
        base.index,
        minimum,
        maximum,
        color="#4fa3d1",
        alpha=0.25,
        label="Sensitivity range"
    )

    plt.plot(
        base.index,
        base,
        color="#2e6db4",
        marker="o",
        linewidth=2,
        label="Base LCOE"
    )

    plt.xlabel("Renewable energy target (%)")
    plt.ylabel("System LCOE (EUR/MWh)")

    plt.title(
        f"LCOE sensitivity range\n{label}"
    )

    plt.xticks([20, 50, 80, 90])
    plt.legend()

    save_plot(
        f"lcoe_range_{scenario}.png"
    )

print("All sensitivity figures saved successfully.")