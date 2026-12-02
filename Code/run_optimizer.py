import pandas as pd
from db import r, read_table
from optimizer import optimize_locations

attractions = read_table("boston_attractions")
violent     = read_table("boston_crime_violent")
nonviolent  = read_table("boston_crime_nonviolent")

# normalize column names to what optimizer.py expects
for df in (attractions, violent, nonviolent):
    df.columns = [c.strip().lower() for c in df.columns]

crimes = pd.concat([violent, nonviolent], ignore_index=True)

result = optimize_locations(attractions, crimes)

if result is None or result.empty:
    print("Solver found no solution.")
else:
    out = result.rename(columns={"Latitude": "lat", "Longitude": "lon"})[["lat", "lon"]]
    print(out)
    r.set("optimizer:results", out.to_json(orient="split", index=False))
    print(f"Saved {len(out)} locations to Redis.")
