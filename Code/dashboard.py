# Navigate to the /Code folder using cd
# Run docker compose up -d --build
#    The loader service uploads the CSVs to MySQL automatically, then the
#    dashboard starts at localhost:5555
# Run docker compose logs loader to see the upload report
#    You can also verify upload from localhost:2222

import json
from io import StringIO

import altair as alt
import pandas as pd
import streamlit as st
import numpy as np
import pydeck as pdk

from db import r, read_table    # Redis connection and MySQL reader

CACHE_SECONDS = 600    # how long data stays in Redis before MySQL is queried again/data is refreshed
SOLVER_KEY = "optimizer:results"    # Redis key where optimizer.py saves its results

from optimizer import optimize_locations
@st.cache_resource

def gurobi_license_available():
    #True if Gurobi can start with a valid license (Code/gurobi.lic), False otherwise
    try:
        import gurobipy as gp
        with gp.Env():
            pass
        return True
    except Exception:
        return False

GUROBI_OK = gurobi_license_available()

ATTRACTION_TABLE = "boston_attractions"
CRIME_TABLES = {
    "Violent": "boston_crime_violent",
    "Nonviolent": "boston_crime_nonviolent",
}

NAME_COLUMNS = ["name", "attraction", "attraction name", "attraction_name", "title"]
DESCRIPTION_COLUMNS = ["description"]    # lowercase: find_column ignores the table's capitals

# Map styling
# Points are fairly transparent, so users can see road and neighborhood names underneath
ATTRACTION_STYLE = {"color": "#00A65099", "size": 80}
CRIME_STYLES = {
    "Violent": {"color": "#E31A1C40", "size": 15},
    "Nonviolent": {"color": "#FF8C0040", "size": 15},
}
SOLVER_STYLE = {"color": "#0057FF80", "size": 250}


# Data loading
def cache_key(table_name):
    # "v2" skips data cached before crime dates were kept
    return f"dashboard:v2:{table_name}"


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

    # Standardize column names - lowercase and strip whitespace
    df.columns = df.columns.str.strip().str.lower()

    # Rename longitude column to lon
    df = df.rename(columns={"long": "lon"})
 
    if include_details:
        df = df.rename(columns={find_column(df, NAME_COLUMNS): "name",
                                find_column(df, DESCRIPTION_COLUMNS): "Description"})
        df = df[["name", "Description", "lat", "lon"]]
    else:
        df = df[["lat", "lon", "date"]]    # every other table loaded here is a crime table

    # A missing description shouldn't remove an attraction from the map
    df = df.dropna(subset=[col for col in df.columns if col != "Description"])

    r.set(key, df.to_json(orient="split", index=False), ex=CACHE_SECONDS)

    return df

def load_crime_details(table_name):
    #Get each incident's street, type and date, from Redis if cached or from mySQL
    key = cache_key(f"details:{table_name}")
    cached = r.get(key)
    if cached is not None:
        return pd.read_json(StringIO(cached), orient="split")

    df = read_table(table_name)
    df.columns = df.columns.str.strip().str.lower()
    df = df[["street", "type", "date"]].copy()

    # Some streets have a city and zip code on extra lines, so keep only the first line
    df["street"] = (df["street"].str.strip()
                    .str.split(r"[\r\n]", regex=True).str[0]
                    .str.replace(r"\s+", " ", regex=True)
                    .str.strip().str.upper())
    df["type"] = df["type"].str.strip()

    r.set(key, df.to_json(orient="split", index=False), ex=CACHE_SECONDS)
    return df

def crime_dates(df):
    # standardize to calendar day of each incident
    return pd.to_datetime(df["date"], utc=True, errors="coerce").dt.date

def filter_by_date(df, start, end):
    #Keep incidents that happened from user-selected start through end. Includes endpoints
    return df[crime_dates(df).between(start, end)]

def count_by_street(incidents):
    #One row per street, with a column for each crime category and a total
    counts = pd.crosstab(incidents["street"], incidents["category"])
    counts["Total"] = counts.sum(axis=1)
    counts = counts.sort_values("Total", ascending=False).reset_index()
    counts.columns.name = None
    return counts.rename(columns={"street": "Street"})

def count_by_type(incidents):
    #One row per type of crime, most common first
    counts = incidents.groupby(["type", "category"]).size().reset_index(name="Number of Crimes")
    counts = counts.sort_values("Number of Crimes", ascending=False)
    return counts.rename(columns={"type": "Type of Crime", "category": "Category"})

def crime_bar_chart(data, label_column, count_column):
    #Horizontal bars, longest at the top, colored by crime category like the map
    categories = list(CRIME_STYLES)
    colors = [CRIME_STYLES[c]["color"][:7] for c in categories]    # [:7] drops map's opacity

    return (
        alt.Chart(data)
        .mark_bar(cornerRadiusEnd=4)
        .encode(
            x=alt.X(f"sum({count_column}):Q", title="Number of crimes"),
            y=alt.Y(f"{label_column}:N", title=None,
                    sort=alt.EncodingSortField(field=count_column, op="sum", order="descending"),
                    axis=alt.Axis(labelLimit=320, labelOverlap=False)),
            color=alt.Color("Category:N", title=None,
                            scale=alt.Scale(domain=categories, range=colors),
                            legend=alt.Legend(orient="top")),
            tooltip=[alt.Tooltip(f"{label_column}:N"),
                     alt.Tooltip("Category:N"),
                     alt.Tooltip(f"{count_column}:Q", title="Number of crimes", format=",")],
        )
        .properties(height=alt.Step(24))    # each bar gets the same room, however many there are
    )

@st.fragment
def street_section(incidents):
    #Fragment, so moving the slider redraws only this section, not the maps
    st.subheader("Number of Crimes on Each Street")
    counts = count_by_street(incidents)
    shown = st.slider("Number of streets to show", min_value=5, max_value=50, value=15, step=5)
    shown = min(shown, len(counts))    # a short time period may have only a few streets
    st.caption(f"The {shown} streets with the most crimes, out of {len(counts):,}")

    #Reshape to one row per street and category
    top = counts.head(shown).drop(columns="Total").melt(
        id_vars="Street", var_name="Category", value_name="Number of Crimes")
    top = top[top["Number of Crimes"] > 0]

    st.altair_chart(crime_bar_chart(top, "Street", "Number of Crimes"), width="stretch")

    with st.expander("See all streets as a table"):
        st.dataframe(counts, hide_index=True)

def load_description(attraction_name):
    #Look up an attraction's description from attractions table
    #there's potential here to connect an agent to answer better attraction questions
    # load_points refills the cache from MySQL if it has expired
    data = load_points(ATTRACTION_TABLE, include_details=True)
    matches = data.loc[data["name"].astype(str) == attraction_name, "Description"].dropna()

    return None if matches.empty else matches.iloc[0]

@st.fragment
def description_section():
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

#Optimizer results
def load_solver_results():
    #Read coordinates saved by optimizer.py (empty if none are saved yet)
    saved = r.get(SOLVER_KEY)
    records = json.loads(saved) if saved else []
    return pd.DataFrame(records, columns=["lat", "lon"])


# Dashboard/Display
st.title("Where to stay in Boston")
st.caption("Based on proximity to attractions and distance from crime-ridden areas")

# Create dashboard tabs
tab_weights, tab_map, tab_stats = st.tabs([
    "Attraction Information",
    "Map of Recommended Locations",
    "Crime Statistics"
])

st.sidebar.header("Filters")
try:
    attractions = load_points(ATTRACTION_TABLE, include_details=True)
    crimes = {crime: load_points(table) for crime, table in CRIME_TABLES.items()}
    crime_details = {crime: load_crime_details(table) for crime, table in CRIME_TABLES.items()}
except Exception as error:
    st.error(f"Could not load data. Has mySQL.py been run?\n\n{error}")
    st.stop()

attraction_names = sorted(attractions["name"].dropna().astype(str).unique().tolist())
crime_types = list(CRIME_TABLES.keys())

# Select crime types to avoid
user_crime_type = st.sidebar.multiselect("Select crime types to avoid:",crime_types,default=crime_types)

# Select the time period of crimes to include
all_dates = pd.concat([crime_dates(df) for df in crimes.values()]).dropna()
first_date, last_date = all_dates.min(), all_dates.max()

start_date, end_date = st.sidebar.slider(
    "Select the time period of crimes:",
    min_value=first_date,
    max_value=last_date,
    value=(first_date, last_date),    # starts with every crime included
    format="MMM D, YYYY",
)

crimes = {crime: filter_by_date(df, start_date, end_date) for crime, df in crimes.items()}
crime_details = {crime: filter_by_date(df, start_date, end_date)
                 for crime, df in crime_details.items()}

shown_crimes = sum(len(crimes[crime]) for crime in user_crime_type)
st.sidebar.caption(f"{shown_crimes:,} crimes in this time period")

# Select important attractions
st.sidebar.subheader("Tourist Attraction Preferences")

selected_attraction_names = st.sidebar.multiselect("Select your most important attractions:",attraction_names,default=[])

# Assign default weights of 1 to all attractions, which can be adjusted by the user
attractions["Tourist_Weight"] = 1

# Allow users to adjust selected attraction weights
if selected_attraction_names:
    st.sidebar.subheader("Adjust Importance of Selected Attractions")
    
    for attraction in selected_attraction_names:
        weight = st.sidebar.slider(f"Importance of {attraction}",min_value=1, max_value=10,value=5,key=f"weight_{attraction}")
        attractions.loc[attractions["name"].astype(str) == attraction,"Tourist_Weight"] = weight

# Apply the filters
selected_crimes = {
    crime: crimes[crime] for crime in user_crime_type
}

# Determine which attractions the optimizer should use
if selected_attraction_names:

    # Use only attractions selected by the user
    selected_attractions = attractions[
        attractions["name"].astype(str).isin(selected_attraction_names)
    ].copy()

else:
    # If the user makes no selections, use all available attractions
    selected_attractions = attractions.copy()

    st.info(
        "No tourist attractions selected. "
        "The optimizer will use all available Boston attractions "
        "with equal importance."
    )


# First tab: Selected attraction descriptions and map
with tab_weights:
    # Attraction descriptions
    description_section()

    st.header("Your Selected Tourist Attractions")

    if not selected_attractions.empty:
        # Display a map containing only selected attractions
        st.subheader("Map of Your Selected Attractions")
        show_crimes = st.toggle("Show crime points")

        attraction_map = selected_attractions[
            ["name", "lat", "lon"]
        ].copy()

        attraction_map["lat"] = pd.to_numeric(
            attraction_map["lat"], errors="coerce"
        )

        attraction_map["lon"] = pd.to_numeric(
            attraction_map["lon"], errors="coerce"
        )

        attraction_map = attraction_map.dropna(
            subset=["lat", "lon"]
        )

        if not attraction_map.empty:
            # Attractions not chosen in the sidebar
            # (empty when nothing is chosen, since every attraction is in use)
            unselected_map = attractions.loc[
                ~attractions.index.isin(selected_attractions.index),
                ["name", "lat", "lon"]
            ].copy()

            unselected_map["lat"] = pd.to_numeric(
                unselected_map["lat"], errors="coerce"
            )

            unselected_map["lon"] = pd.to_numeric(
                unselected_map["lon"], errors="coerce"
            )

            unselected_map = unselected_map.dropna(
                subset=["lat", "lon"]
            )
            # Create map points with hover labels
            unselected_layer = pdk.Layer(
                "ScatterplotLayer",
                data=unselected_map,
                get_position="[lon, lat]",
                get_radius=100,
                get_fill_color=[160, 160, 160, 130],    # translucent light gray
                pickable=True,
            )
            attraction_layer = pdk.Layer(
                "ScatterplotLayer",
                data=attraction_map,
                get_position="[lon, lat]",
                get_radius=100,
                get_fill_color=[0, 180, 0, 180],
                pickable=True,
            )
            # Crime points follow the crime types and time period chosen in the sidebar
            crime_layers = []

            if show_crimes:
                for crime, df in selected_crimes.items():

                    # Turn the "#RRGGBBAA" color into the [R, G, B, A] list pydeck needs
                    color = list(bytes.fromhex(CRIME_STYLES[crime]["color"][1:]))

                    crime_layers.append(pdk.Layer(
                        "ScatterplotLayer",
                        data=df[["lat", "lon"]].drop_duplicates(),
                        get_position="[lon, lat]",
                        get_radius=CRIME_STYLES[crime]["size"],
                        radius_min_pixels=2,    # keeps the dots visible when zoomed out
                        get_fill_color=color,
                    ))

                if selected_crimes:
                    st.markdown(
                        ":green[●] Selected attractions  \n"
                        + "  \n".join(
                            f":{'red' if crime == 'Violent' else 'orange'}[●] {crime} crimes"
                            for crime in selected_crimes
                        )
                    )
                else:
                    st.info("Select at least one crime type in the sidebar to see crime points.")

            # Display attraction name when hovering over a dot
            tooltip = {
                "html": "<b>{name}</b>",
                "style": {
                    "backgroundColor": "white",
                    "color": "black"
                }
            }

            # Build the map
            attraction_deck = pdk.Deck(
                # Later layers are drawn on top: crimes --> other attractions --> selected
                layers=[*crime_layers, unselected_layer, attraction_layer],
                initial_view_state=pdk.ViewState(
                    latitude=attraction_map["lat"].mean(),
                    longitude=attraction_map["lon"].mean(),
                    zoom=11,
                    pitch=0,
                ),
                map_style="https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
                tooltip=tooltip,
            )
            st.pydeck_chart(attraction_deck)
    else:
        st.info("Select one or more tourist attractions using the sidebar.")


# Extract the weights for the selected attractions
tourist_weights = selected_attractions["Tourist_Weight"].to_numpy()
# Second tab: Full map with attractions, crimes, and recommended locations
with tab_map:

    st.header("Optimal Locations Map")

    # Run optimization (only possible with a Gurobi license)
    if not GUROBI_OK:
        st.warning(
            "No Gurobi software license was found, so the optimizer is disabled. "
            "Add a license file named gurobi.lic to the Code folder and restart "
            "(docker compose up -d) to enable it. The rest of the dashboard works normally."
        )

    elif st.button("Find Best Accommodation Locations"):

        # Clean and validate selected tourist attractions
        valid_tourist_data = selected_attractions.copy()
        valid_tourist_data["lat"] = pd.to_numeric(
            valid_tourist_data["lat"], errors="coerce")

        valid_tourist_data["lon"] = pd.to_numeric(
            valid_tourist_data["lon"], errors="coerce")

        # Remove attractions with missing coordinates
        valid_tourist_data = valid_tourist_data.dropna(
            subset=["lat", "lon"])

        # Keep attractions within Boston boundaries
        valid_tourist_data = valid_tourist_data[
            valid_tourist_data["lat"].between(42.20, 42.45)
            & valid_tourist_data["lon"].between(-71.20, -70.90)
        ].copy()

        # Check at least 1 valid attraction remains
        if len(valid_tourist_data) < 1:
            st.warning("Please select at least one valid tourist attraction.")

        else:
            # Combine selected crime datasets into one DataFrame
            if selected_crimes:
                crime_data_for_model = pd.concat(
                    selected_crimes.values(),
                    ignore_index=True
                )
            else:
                crime_data_for_model = pd.DataFrame()

            with st.spinner("Optimizing accommodation locations..."):
                solver_results = optimize_locations(
                    tourist_data=valid_tourist_data,
                    crime_data=crime_data_for_model)

                if solver_results is not None and not solver_results.empty:

                    # Save optimization results to Redis
                    r.set(
                        SOLVER_KEY,
                        solver_results.to_json(orient="records")
                    )

                    st.success("Optimization completed!")
                    st.write("Recommended accommodation locations:")
                    st.write(solver_results)
                else:
                    st.warning("No optimal solution was found.")

    # Later layers are drawn on top: crimes --> attractions --> solver results
    layers = []

    for crime in crime_types:
        if crime in selected_crimes:
            # Remove duplicate crime coordinates
            points = selected_crimes[crime][["lat", "lon"]].drop_duplicates()

            layers.append(points.assign(**CRIME_STYLES[crime]))

    # Add selected tourist attractions
    layers.append(
        selected_attractions[["lat", "lon"]].assign(**ATTRACTION_STYLE))

    # Load recommended accommodation locations from Redis
    solver_results = load_solver_results()

    # Make sure coordinates are numeric
    if not solver_results.empty:

        solver_results["lat"] = pd.to_numeric(
            solver_results["lat"], errors="coerce")

        solver_results["lon"] = pd.to_numeric(
            solver_results["lon"], errors="coerce")

        solver_results = solver_results.dropna(
            subset=["lat", "lon"])

        if not solver_results.empty:
            layers.append(
                solver_results.assign(**SOLVER_STYLE)
            )

    st.write("Recommended locations loaded:", len(solver_results))
    # Remove empty layers
    layers = [layer for layer in layers if not layer.empty]

    # Map legend
    st.markdown(
        ":green[●] Attractions  \n"
        ":red[●] Violent crimes  \n"
        ":orange[●] Nonviolent crimes  \n"
        ":blue[●] Suggested places to stay"
    )

    # Display map
    if layers:
        map_data = pd.concat(layers, ignore_index=True)

        # Make sure map coordinates and size are numeric
        map_data["lat"] = pd.to_numeric(
            map_data["lat"], errors="coerce")

        map_data["lon"] = pd.to_numeric(
            map_data["lon"], errors="coerce")

        map_data["size"] = pd.to_numeric(
            map_data["size"], errors="coerce")

        # Remove rows with invalid coordinates
        map_data = map_data.dropna(
            subset=["lat", "lon"])

        st.map(
            map_data,
            latitude="lat",
            longitude="lon",
            color="color",
            size="size"
        )
    else:
        st.info("Nothing to show. Select at least one attraction or crime type.")

# Third tab: Crime counts by street and by type
with tab_stats:
    st.header("Crime Statistics")

    if not user_crime_type:
        st.info("Select at least one crime type in the sidebar to see statistics.")

    elif shown_crimes == 0:
        st.info("No crimes in this time period. Widen the time slider in the sidebar.")

    else:

        # Combine the crime categories chosen in the sidebar
        incidents = pd.concat(
            [crime_details[crime].assign(category=crime) for crime in user_crime_type],
            ignore_index=True
        )

        st.caption(f"{len(incidents):,} incidents in the selected crime categories")
        street_section(incidents)

        st.subheader("Number of Each Type of Crime")
        type_counts = count_by_type(incidents)
        st.altair_chart(crime_bar_chart(type_counts, "Type of Crime", "Number of Crimes"),
                        width="stretch")

        with st.expander("See crime types as a table"):
            st.dataframe(type_counts, hide_index=True)
