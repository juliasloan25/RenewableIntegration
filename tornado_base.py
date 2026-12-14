"""Tornado sensitivity plot for the BASE CASE only.

Base case = unconstrained renewables, nuclear allowed (same scenario as the
__main__ in optimization.py). For each of 5 economic parameters, re-solve
with -20% / +20% and record the resulting change in system LCOE; then
draw a tornado bar chart sorted by impact.

Outputs:
  - sensitivity_base.csv   raw results (per parameter / variation)
  - tornado_base.png       the tornado plot
"""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import optimization as opt
from economic_analysis import calculate_economics


parameters = {
    "Gas OPEX":            "OPEX_gas_per_kWh",
    "PV CAPEX":            "CAPEX_pv_per_kW",
    "Onshore wind CAPEX":  "CAPEX_wind_onshore_per_kW",
    "Offshore wind CAPEX": "CAPEX_wind_offshore_per_kW",
    "Nuclear CAPEX":       "CAPEX_nuc_per_kW",
}
variations = [-0.20, 0.20]


def solve_base():
    """Run the base case (unconstrained, with nuclear) and return LCOE."""
    results = opt.build_and_solve(
        min_renewable_share=None, include_nuclear=True
    )
    return calculate_economics(results)["lcoe"]


# --- Reference LCOE ----------------------------------------------------------
base_lcoe = solve_base()
print(f"Base case LCOE: {base_lcoe:.2f} EUR/MWh")

# --- Sweep -------------------------------------------------------------------
rows = []
for parameter, attribute in parameters.items():
    original = getattr(opt, attribute)
    try:
        for change in variations:
            setattr(opt, attribute, original * (1 + change))
            new_lcoe = solve_base()
            lcoe_change = (new_lcoe - base_lcoe) / base_lcoe * 100
            rows.append({
                "Parameter": parameter,
                "Change_percent": change * 100,
                "Original_value": original,
                "Modified_value": original * (1 + change),
                "Base_LCOE": base_lcoe,
                "New_LCOE": new_lcoe,
                "LCOE_change_percent": lcoe_change,
            })
            print(
                f"{parameter:>22s} | {change:+.0%} | "
                f"LCOE: {new_lcoe:6.2f} EUR/MWh | "
                f"change: {lcoe_change:+.2f}%"
            )
    finally:
        setattr(opt, attribute, original)

df = pd.DataFrame(rows)
df.to_csv("sensitivity_base.csv", index=False)

# --- Tornado plot ------------------------------------------------------------
pivot = df.pivot(
    index="Parameter",
    columns="Change_percent",
    values="LCOE_change_percent",
)
# Sort rows so the biggest impact ends up on top
order = pivot.abs().max(axis=1).sort_values().index
pivot = pivot.loc[order]
y = np.arange(len(pivot))

fig, ax = plt.subplots(figsize=(9, 5))
ax.barh(y, pivot[-20], color="#4fa3d1", label="-20% parameter cost")
ax.barh(y, pivot[20],  color="#d97732", label="+20% parameter cost")

ax.set_yticks(y)
ax.set_yticklabels(pivot.index)
ax.axvline(0, color="black", linewidth=1)
ax.set_xlabel("LCOE change (%)")
ax.set_title(
    f"Base case sensitivity\n"
    f"Reference LCOE = {base_lcoe:.2f} EUR/MWh "
    f"(unconstrained renewables, nuclear allowed)"
)
ax.grid(True, alpha=0.25)
ax.set_axisbelow(True)
ax.legend(loc="lower center", bbox_to_anchor=(0.5, -0.28), ncol=2)

plt.tight_layout()
plt.savefig("tornado_base.png", dpi=300, bbox_inches="tight")
plt.close()

print("\nSaved tornado_base.png and sensitivity_base.csv")
