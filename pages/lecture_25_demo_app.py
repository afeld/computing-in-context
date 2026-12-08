"""NYC protected bike routes demo.

Run from the repository root:
    uv run streamlit run pages/lecture_25_demo_app.py

The app loads current bike route data from NYC Open Data and caches it for one hour.

The dataset represents bike routes as individual line segments. This app groups
nearby segments with the same street name and shows their lengths on a map.
"""

import time
from html import escape

import geopandas as gpd
import requests
import streamlit as st
from shapely.ops import unary_union

DATA_URL = "https://data.cityofnewyork.us/resource/mzxg-pwib.geojson"
# The API request is capped; the app warns if the cap might have truncated results.
DATA_LIMIT = 50000
# A buffer is an area extending this far around each line segment.
BRIDGE_TOLERANCE_FT = 15
# NYC Open Data uses numeric borough codes.
BOROUGHS = {
    "1": "Manhattan",
    "2": "Bronx",
    "3": "Brooklyn",
    "4": "Queens",
    "5": "Staten Island",
}
RETRIES = 3


def is_retryable_error(error):
    """Return True if the error is a temporary network or service failure."""
    return isinstance(error, (requests.ConnectionError, requests.Timeout)) or (
        error.response is not None and error.response.status_code in {429, 500, 502, 503, 504}
    )


def fetch_features():
    """Fetch current Class I (protected) segments as GeoJSON features.

    GeoJSON represents each feature as a geometry (its shape) and properties
    (such as its street and borough).
    Retry temporary network and service failures up to three times. Other HTTP
    errors, and failures after the final attempt, are reported to the caller.
    """
    for attempt in range(RETRIES + 1):
        try:
            response = requests.get(
                DATA_URL,
                params={
                    "$select": "the_geom,street,boro",
                    "$where": "status = 'Current' AND (facilitycl = 'I' OR facilitycl = '1')",
                    "$limit": DATA_LIMIT,
                },
                timeout=(10, 30),
            )
            response.raise_for_status()
            break
        except requests.RequestException as error:
            if not is_retryable_error(error) or attempt == RETRIES:
                raise
            # Back off for 1, 2, then 4 seconds before retrying.
            time.sleep(2**attempt)

    return response.json()["features"]


def group_named_segments(routes):
    """Assign nearby segments with the same street name to a route."""
    # A coordinate reference system (CRS) defines how coordinates are measured.
    # The source uses longitude and latitude in degrees; EPSG:2263 is a local
    # NYC projection in feet, suitable for measuring distances and lengths.
    projected = routes.to_crs("EPSG:2263")
    # Empty geometries have no location or length and cannot be assigned.
    projected = projected[~projected.geometry.isna() & ~projected.geometry.is_empty].copy()

    # Ignore case and surrounding whitespace when matching names. Missing or
    # blank names cannot identify a route, so each remains a separate segment.
    projected["street_key"] = projected["street"].fillna("").str.strip().str.casefold()
    named = projected[projected["street_key"] != ""]
    corridors = []
    for street, group in named.groupby("street_key", sort=False):
        # Merge overlapping 15-foot buffers only within the same street name.
        merged = unary_union(group.geometry.buffer(BRIDGE_TOLERANCE_FT))
        parts = list(merged.geoms) if hasattr(merged, "geoms") else [merged]
        corridors.extend({"street_key": street, "geometry": part} for part in parts)

    projected["route_id"] = -1
    if corridors:
        areas = gpd.GeoDataFrame(corridors, crs=projected.crs)
        # Match each segment to a nearby area with the same normalized name.
        matches = gpd.sjoin(named, areas, predicate="intersects", on_attribute="street_key")
        if not matches.index.is_unique or len(matches) != len(named):
            raise ValueError("Could not assign every named segment to exactly one route.")
        projected.loc[matches.index, "route_id"] = matches["index_right"]

    unnamed = projected["street_key"] == ""
    projected.loc[unnamed, "route_id"] = range(len(corridors), len(corridors) + unnamed.sum())
    return projected


def summarize_routes(segments):
    """Rank routes using the total length already assigned to each segment."""
    summary = (
        segments.groupby("route_id")
        .agg(
            length_miles=("length_miles", "first"),
            streets=("street", lambda s: ", ".join(dict.fromkeys(s.dropna().head(4)))),
            boro=("boro", "first"),
        )
        .reset_index()
    )
    # Translate NYC's borough codes into names.
    summary["borough"] = summary["boro"].astype(str).map(BOROUGHS)
    top_routes = summary.sort_values(by="length_miles", ascending=False).head(15)
    return top_routes[["borough", "length_miles", "streets"]]


@st.cache_data(ttl=3600, show_spinner="Loading and analyzing NYC bike routes...")
def load_routes():
    """Fetch and analyze routes once per hour, retaining rows with empty geometry.

    Return None when the API returns no features.
    """
    features = fetch_features()
    if not features:
        return None

    # EPSG:4326 describes the source's longitude/latitude coordinates.
    routes = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    segments = group_named_segments(routes)
    if not segments.empty:
        # Sum the original lines in feet, then assign each segment its route's
        # length in miles. Index alignment leaves empty geometries unassigned.
        route_lengths = segments.geometry.length.groupby(segments["route_id"]).transform("sum")
        routes["route_id"] = segments["route_id"]
        routes["length_miles"] = (route_lengths / 5280).round(2)
    return routes


def render_results(routes):
    """Display the ranking and color each map segment by its route's length."""
    st.subheader("Longest named routes")
    st.write(
        "Segments with the same street name are grouped when their 15-foot buffers overlap, "
        "which can connect gaps of almost 30 feet. Routes that change names are split, "
        "and groups with the same name can branch or cross boroughs. "
        "Unnamed segments are kept separate; the borough is the first available value."
    )
    st.dataframe(summarize_routes(routes), hide_index=True)

    st.subheader("All protected bike route segments")
    st.caption("Colors show the total length of each route, not individual segment lengths.")
    longest_route = float(routes["length_miles"].max())
    min_length, max_length = st.slider(
        "Route length on map (miles)",
        min_value=0.0,
        max_value=max(0.01, longest_route),
        value=(0.0, max(0.01, longest_route)),
        step=0.01,
    )
    matching = routes[routes["length_miles"].between(min_length, max_length)]
    if matching.empty:
        st.info("No routes match the selected length range.")
        return

    # Folium inserts tooltip values into HTML, so escape names from the API.
    map_routes = matching[["geometry", "street", "length_miles"]].copy()
    map_routes["street"] = map_routes["street"].fillna("").str.strip().replace("", "Unnamed").map(escape)
    # GeoPandas creates a Folium map with a length legend and hover values.
    route_map = map_routes.explore(
        column="length_miles",
        cmap="viridis",
        vmin=float(routes["length_miles"].min()),
        vmax=longest_route,
        tiles="Esri.WorldGrayCanvas",
        tooltip=["street", "length_miles"],
        tooltip_kwds={"aliases": ["Street", "Route length (miles)"]},
        legend_kwds={"caption": "Route length (miles)"},
        style_kwds={"weight": 4},
    )
    # Embed the complete interactive map HTML in Streamlit.
    st.iframe(route_map.get_root().render(), height=650, alt="Map of NYC protected bike route segments")


def main():
    """Load data and render the app, reporting empty or failed requests."""
    st.set_page_config(page_title="NYC protected bike routes", layout="wide")
    st.title("NYC protected bike routes")
    st.markdown(
        "Explore current Class I protected bike routes from "
        "[NYC Open Data](https://data.cityofnewyork.us/Transportation/New-York-City-Bike-Routes/mzxg-pwib)."
    )

    try:
        routes = load_routes()
    except requests.RequestException as error:
        st.error(f"Could not load NYC bike route data: {error}")
        st.button("Try again")
        st.stop()

    if routes is None:
        st.warning("No current protected bike routes were returned by NYC Open Data.")
        st.stop()

    feature_count = len(routes)
    routes = routes[~routes.geometry.isna() & ~routes.geometry.is_empty]
    skipped = feature_count - len(routes)
    if skipped:
        st.warning(f"{skipped:,} segment(s) with missing or empty geometry could not be mapped or ranked.")
    if routes.empty:
        st.stop()

    # An exactly full response may mean the API omitted additional segments.
    if feature_count >= DATA_LIMIT:
        st.warning(f"The data request reached its {DATA_LIMIT:,}-segment limit; results may be incomplete.")

    render_results(routes)


if __name__ == "__main__":
    main()
