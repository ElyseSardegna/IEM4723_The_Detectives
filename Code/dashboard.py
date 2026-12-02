# Navigate to the /Code folder using cd
# Run docker compose up -d --build
#    The loader service uploads the CSVs to MySQL automatically, then the
#    dashboard starts at localhost:5555
# Run docker compose logs loader to see the upload report
#    You can also verify upload from localhost:2222

import json
from io import StringIO

import pandas as pd
import streamlit as st

from db import r, read_table    # Redis connection and MySQL reader

CACHE_SECONDS = 600    # how long data stays in Redis before MySQL is queried again

SOLVER_KEY = "optimizer:results"    # Redis key where optimizer.py saves its results
#Will need # result_df to hold the coordinates chosen by your model in its .py file
#from db import r
#r.set("optimizer:results", result_df[["lat", "lon"]].to_json(orient="records"))


ATTRACTION_TABLE = "boston_attractions"
CRIME_TABLES = {
    "Violent": "boston_crime_violent",
    "Nonviolent": "boston_crime_nonviolent",
}

NAME_COLUMNS = ["name", "attraction", "attraction name", "attraction_name", "title"]
DESCRIPTION_COLUMNS = ["description"]    # lowercase: find_column ignores the table's capitals

# Map styling
ATTRACTION_STYLE = {"color": "#00A650FF", "size": 80}
CRIME_STYLES = {
    "Violent": {"color": "#E31A1C80", "size": 15},
    "Nonviolent": {"color": "#FF8C0080", "size": 15},
}
SOLVER_STYLE = {"color": "#0057FFFF", "size": 250}


# Data loading
def cache_key(table_name):
    return f"dashboard:{table_name}"


def find_column(df, accepted_names):
    lookup = {col.lower(): col for col in df.columns}
    for name in accepted_names:
        if name in lookup:
            return lookup[name]
    raise KeyError(f"No column named any of {accepted_names}. "
                   f"Columns found: {list(df.columns)}")


def load_points(table_name, include_details=False):
    """Get a table's points from Redis, querying MySQL only if they are not cached."""
    key = cache_key(table_name)
    cached = r.get(key)
    if cached is not None:
        return pd.read_json(StringIO(cached), orient="split")

    df = read_table(table_name)
    if include_details:
        df = df.rename(columns={find_column(df, NAME_COLUMNS): "name",
                                find_column(df, DESCRIPTION_COLUMNS): "Description"})
        df = df[["name", "Description", "lat", "lon"]]
    else:
        df = df[["lat", "lon"]]    # only keep what the map needs, to save memory
    # A missing description shouldn't remove an attraction from the map
    df = df.dropna(subset=[col for col in df.columns if col != "Description"])

    r.set(key, df.to_json(orient="split", index=False), ex=CACHE_SECONDS)
    return df


def load_description(attraction_name):
    #Look up an attraction's description from attractions table
    # load_points refills the cache from MySQL if it has expired
    data = load_points(ATTRACTION_TABLE, include_details=True)
    matches = data.loc[data["name"].astype(str) == attraction_name, "Description"].dropna()

    return None if matches.empty else matches.iloc[0]


#Optimizer results
def load_solver_results():
    #Read coordinates saved by optimizer.py (empty if none are saved yet)
    saved = r.get(SOLVER_KEY)
    records = json.loads(saved) if saved else []
    return pd.DataFrame(records, columns=["lat", "lon"])


# Dashboard/Display
st.title("Where to stay in Boston")
st.caption("Based on proximity to attractions and distance from crime-ridden areas")

st.sidebar.header("Filters")
if st.sidebar.button("Reload data"):
    r.delete(*[cache_key(t) for t in [ATTRACTION_TABLE, *CRIME_TABLES.values()]])

try:
    attractions = load_points(ATTRACTION_TABLE, include_details=True)
    crimes = {crime: load_points(table) for crime, table in CRIME_TABLES.items()}
except Exception as error:
    st.error(f"Could not load data. Has mySQL.py been run?\n\n{error}")
    st.stop()

attraction_names = sorted(attractions["name"].astype(str).unique())
crime_types = list(CRIME_TABLES)

user_attractions = st.sidebar.multiselect("Attractions", attraction_names, default=attraction_names)
user_crime_type = st.sidebar.multiselect("Crimes To Avoid", crime_types, default=crime_types)

# Actually apply filters
selected_attractions = attractions[attractions["name"].astype(str).isin(user_attractions)]
selected_crimes = {crime: crimes[crime] for crime in user_crime_type}
solver_results = load_solver_results()

# Map
# Later layers are drawn on top: crimes--> attractions--> solver results
layers = []
for crime in crime_types:
    if crime in selected_crimes:
        # Identical coordinates would draw on top of each other, so send each only once
        points = selected_crimes[crime].drop_duplicates()
        layers.append(points.assign(**CRIME_STYLES[crime]))
layers.append(selected_attractions[["lat", "lon"]].assign(**ATTRACTION_STYLE))
layers.append(solver_results.assign(**SOLVER_STYLE))

layers = [layer for layer in layers if not layer.empty]

st.markdown(
    ":green[●] Attractions  \n"
    ":red[●] Violent crimes  \n"
    ":orange[●] Nonviolent crimes  \n"
    ":blue[●] Suggested places to stay"
)

if layers:
    map_data = pd.concat(layers, ignore_index=True)
    st.map(map_data, latitude="lat", longitude="lon", color="color", size="size")
else:
    st.info("Nothing to show. Select at least one attraction or crime type.")

# Attraction descriptions
st.subheader("Learn about an attraction")
asked_attraction = st.selectbox("Which attraction would you like described?", attraction_names,
                                index=None, placeholder="Type or choose an attraction")
if asked_attraction:
    description = load_description(asked_attraction)
    if description:
        st.markdown(f"**{asked_attraction}**")
        st.write(description)
    else:
        st.info(f"No description is available for {asked_attraction}.")