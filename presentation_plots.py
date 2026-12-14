import matplotlib.pyplot as plt
import numpy as np

targets = [20, 50, 80, 90]

# Total lifetime costs (B EUR)
cost_with = np.array([16.3037, 17.5802, 20.0644, 20.9396])
cost_without = np.array([20.8910, 20.8910, 20.8910, 20.9396])

# Annual demand and system lifetime
annual_demand = 8737739.66
lifetime = 50

# LCOE (EUR/MWh)
lcoe_with = cost_with * 1e9 / (annual_demand * lifetime)
lcoe_without = cost_without * 1e9 / (annual_demand * lifetime)

# Figure 1: Total system cost
plt.figure(figsize=(9, 5))

plt.plot(targets, cost_with, "o-", label="Nuclear allowed")
plt.plot(targets, cost_without, "o-", label="Nuclear excluded")

plt.xlabel("Renewable energy target (%)")
plt.ylabel("Total lifetime cost (B EUR)")
plt.title("Total system cost vs renewable energy target")
plt.xticks(targets)
plt.yscale("linear")
plt.grid(alpha=0.3)
plt.legend()
plt.tight_layout()

plt.savefig("presentation_cost.png", dpi=300)
plt.close()

# Figure 2: LCOE
plt.figure(figsize=(9, 5))

plt.plot(targets, lcoe_with, "o-", label="Nuclear allowed")
plt.plot(targets, lcoe_without, "o-", label="Nuclear excluded")

plt.xlabel("Renewable energy target (%)")
plt.ylabel("System LCOE (EUR/MWh)")
plt.title("LCOE vs renewable energy target")
plt.xticks(targets)
plt.yscale("linear")
plt.grid(alpha=0.3)
plt.legend()
plt.tight_layout()

plt.savefig("presentation_lcoe.png", dpi=300)
plt.close()

print("Presentation plots saved successfully.")