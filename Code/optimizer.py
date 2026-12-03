
import pandas as pd
import numpy as np
import geopandas as gpd
import gurobipy as gp
import shapely

from gurobipy import GRB
from shapely.geometry import Point, MultiPoint
from scipy.spatial import cKDTree
from scipy.spatial.distance import cdist


def optimize_locations(
    tourist_data,
    crime_data,
    total_facilities=3,
    grid_spacing=250,
    max_candidates=10,
    crime_radius_m=500,
    max_crime_distance_m=200
):
    
    # Copy and clean data

    tourist_data = tourist_data.copy()
    crime_data = crime_data.copy()

# Standardize column names
    tourist_data.columns = tourist_data.columns.str.strip().str.lower()
    crime_data.columns = crime_data.columns.str.strip().str.lower()

# Standardize coordinate names
    tourist_data = tourist_data.rename(columns={
        "long": "lon",
        "longitude": "lon",
        "latitude": "lat"
    })

    crime_data = crime_data.rename(columns={
        "long": "lon",
        "longitude": "lon",
        "latitude": "lat"
    })

    tourist_lat_col = "lat"
    tourist_lon_col = "lon"

    crime_lat_col = "lat"
    crime_lon_col = "lon"

    # Check required columns
    for label, df in [
        ("Tourist", tourist_data),
        ("Crime", crime_data)
    ]:
        missing = {"lat", "lon"} - set(df.columns)

        if missing:
            raise ValueError(
                f"{label} data is missing coordinate columns: {missing}. "
                f"Available columns: {df.columns.tolist()}"
            )
        
    # Clean tourist coordinates
    tourist_data[tourist_lat_col] = pd.to_numeric(
        tourist_data[tourist_lat_col], errors="coerce"
    )

    tourist_data[tourist_lon_col] = pd.to_numeric(
        tourist_data[tourist_lon_col], errors="coerce"
    )

    tourist_data = tourist_data.dropna(
        subset=[tourist_lat_col, tourist_lon_col]
    ).copy()

    # Clean crime coordinates
    crime_data[crime_lat_col] = pd.to_numeric(
        crime_data[crime_lat_col], errors="coerce"
    )

    crime_data[crime_lon_col] = pd.to_numeric(
        crime_data[crime_lon_col], errors="coerce"
    )

    crime_data = crime_data.dropna(
        subset=[crime_lat_col, crime_lon_col]
    ).copy()

    # Validate geographic coordinates
        # Boston bounding box (roughly: south, north, west, east)
    BOSTON_BOUNDS = (42.20, 42.45, -71.20, -70.90)
    south, north, west, east = BOSTON_BOUNDS

    tourist_data = tourist_data[
        tourist_data[tourist_lat_col].between(south, north)
        & tourist_data[tourist_lon_col].between(west, east)
    ].copy()

    crime_data = crime_data[
        crime_data[crime_lat_col].between(south, north)
        & crime_data[crime_lon_col].between(west, east)
    ].copy()

    if tourist_data.empty:
        raise ValueError("No valid tourist attraction coordinates.")

    # Extract streamlit attraction weights if available, otherwise default to 1 for all attractions

    if "tourist_weight" in tourist_data.columns:
        tourist_weights = pd.to_numeric(
            tourist_data["tourist_weight"],
            errors="coerce"
        ).fillna(1).to_numpy()
    else:
        tourist_weights = np.ones(len(tourist_data))

    # Convert to EPSG:26986

    tourist_gdf = gpd.GeoDataFrame(
        tourist_data.copy(),
        geometry=gpd.points_from_xy(
            tourist_data[tourist_lon_col],
            tourist_data[tourist_lat_col]
        ),
        crs="EPSG:4326"
    ).to_crs("EPSG:26986")

    crime_gdf = gpd.GeoDataFrame(
        crime_data.copy(),
        geometry=gpd.points_from_xy(
            crime_data[crime_lon_col],
            crime_data[crime_lat_col]
        ),
        crs="EPSG:4326"
    ).to_crs("EPSG:26986")

    tourist_xy = np.column_stack([
        tourist_gdf.geometry.x,
        tourist_gdf.geometry.y
    ])

    crime_xy = np.column_stack([
        crime_gdf.geometry.x,
        crime_gdf.geometry.y
    ])

    #   Generate candidate locations

    all_coordinates = np.vstack([
        tourist_xy,
        crime_xy
    ])

    study_area = shapely.multipoints(all_coordinates).convex_hull.buffer(250)
    min_x, min_y, max_x, max_y = study_area.bounds

    gx, gy = np.meshgrid(
        np.arange(min_x, max_x + grid_spacing, grid_spacing),
        np.arange(min_y, max_y + grid_spacing, grid_spacing),
        indexing="ij"
    )
    gx, gy = gx.ravel(), gy.ravel()
    inside = shapely.intersects_xy(study_area, gx, gy)

    candidate_locations = gpd.GeoDataFrame(
        geometry=gpd.points_from_xy(gx[inside], gy[inside]),
        crs="EPSG:26986"
    )

    # Keep only candidates within max_crime_distance_m of a crime incident.
    # This removes grid points outside Boston (water, neighboring towns),
    # since the crime data only covers Boston. It is applied before the
    # candidate limit so that every remaining candidate is usable.
    if len(crime_xy) > 0:

        nearest_crime_distance, _ = cKDTree(crime_xy).query(
            shapely.get_coordinates(candidate_locations.geometry.values)
        )

        candidate_locations = candidate_locations[
            nearest_crime_distance <= max_crime_distance_m
        ].copy()

    if len(candidate_locations) < total_facilities:
        raise ValueError(
            f"Not enough candidate locations within {max_crime_distance_m} m "
            "of a crime incident."
        )

    # Retain your restricted-license candidate limit
    if len(candidate_locations) > max_candidates:

        selected_indices = np.linspace(
            0,
            len(candidate_locations) - 1,
            max_candidates,
            dtype=int
        )

        candidate_locations = candidate_locations.iloc[
            selected_indices
        ].copy()

    candidate_locations = candidate_locations.reset_index(drop=True)

    candidate_locations["Candidate_ID"] = range(
        len(candidate_locations)
    )

    candidate_xy = np.column_stack([
        candidate_locations.geometry.x,
        candidate_locations.geometry.y
    ])

    # Calculate distances

    tourist_distance = cdist(
        tourist_xy,
        candidate_xy
    )

    crime_distance = cdist(
        crime_xy,
        candidate_xy
    )

    # Each candidate receives a crime-risk score:
    # Number of crime incidents within the chosen radius.

    if len(crime_xy) > 0:

        crime_risk = np.sum(
            crime_distance <= crime_radius_m,
            axis=0
        )

    else:

        crime_risk = np.zeros(len(candidate_locations))

    # Find nearest candidates

    K = min(10, len(candidate_locations))

    nearest_candidates = {}

    for i in range(len(tourist_data)):

        nearest_candidates[i] = np.argsort(
            tourist_distance[i]
        )[:K].tolist()

    # Build Gurobi model

    model = gp.Model("Boston_Accommodation_Location")

    J = range(len(candidate_locations))
    I = range(len(tourist_data))

    x = model.addVars(
        J,
        vtype=GRB.BINARY,
        name="Accommodation"
    )

    y = model.addVars(
        [(i, j) for i in I for j in nearest_candidates[i]],
        vtype=GRB.BINARY,
        name="Assignment"
    )

    # Select exactly three accommodation locations
    model.addConstr(
        gp.quicksum(x[j] for j in J) == total_facilities
    )

    # Assign each attraction to exactly one candidate
    for i in I:

        model.addConstr(
            gp.quicksum(
                y[i, j] for j in nearest_candidates[i]
            ) == 1
        )

    # Assignment only to selected locations
    for i in I:
        for j in nearest_candidates[i]:

            model.addConstr(
                y[i, j] <= x[j]
            )

    # Objective functions

    tourist_objective = gp.quicksum(
        tourist_weights[i]
        * tourist_distance[i, j]
        * y[i, j]

        for i in I
        for j in nearest_candidates[i]
    )

    crime_objective = gp.quicksum(
        crime_risk[j] * x[j]
        for j in J
    )

    # Hierarchical optimization

    model.ModelSense = GRB.MINIMIZE

    model.setObjectiveN(
        tourist_objective,
        index=0,
        priority=2,
        weight=1.0,
        abstol=0.0,
        reltol=0.0,
        name="Tourist_Accessibility"
    )

    model.setObjectiveN(
        crime_objective,
        index=1,
        priority=1,
        weight=1.0,
        abstol=0.0,
        reltol=0.0,
        name="Crime_Avoidance"
    )

    model.Params.MIPGap = 0.01

    # Solve model

    model.optimize()

    if model.SolCount == 0:
        return None

    # Extract Recommended Locations

    selected_locations = []

    for j in J:

        if x[j].X > 0.5:

            selected_locations.append({
                "Candidate_ID": candidate_locations.iloc[j]["Candidate_ID"],
                "Crime_Risk": crime_risk[j],
                "Easting": candidate_locations.geometry.iloc[j].x,
                "Northing": candidate_locations.geometry.iloc[j].y
            })

    selected_locations_df = pd.DataFrame(
        selected_locations
    )

    # Convert to Latitude and Longitude

    selected_gdf = gpd.GeoDataFrame(
        selected_locations_df,
        geometry=gpd.points_from_xy(
            selected_locations_df["Easting"],
            selected_locations_df["Northing"]
        ),
        crs="EPSG:26986"
    ).to_crs("EPSG:4326")

    selected_locations_df["lon"] = selected_gdf.geometry.x
    selected_locations_df["lat"] = selected_gdf.geometry.y

    return selected_locations_df
