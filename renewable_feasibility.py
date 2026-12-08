from optimization import (
    Pload,
    cf_pv,
    cf_wind_onshore,
    cf_wind_offshore,
    demand_df,
    l_t
)

# Hours without solar generation
night_hours = [
    t for t in l_t
    if cf_pv[t] == 0
    and cf_wind_onshore[t] > 0
]

# Required wind capacity for each hour
required_wind = {
    t: Pload[t] / cf_wind_onshore[t]
    for t in night_hours
}

# Find the most critical hour
critical_hour = max(
    required_wind,
    key=required_wind.get
)

print("Critical hour:", critical_hour)
print("Date:", demand_df["datetime"].iloc[critical_hour])

print("Demand (MW):", Pload[critical_hour])

print("PV capacity factor:", cf_pv[critical_hour])

print(
    "Onshore wind capacity factor:",
    cf_wind_onshore[critical_hour]
)

print(
    "Offshore wind capacity factor:",
    cf_wind_offshore[critical_hour]
)

print(
    "Required onshore wind capacity (MW):",
    required_wind[critical_hour]
)