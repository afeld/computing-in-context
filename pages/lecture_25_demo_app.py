"""NYC protected bike routes demo.

Run from the repository root:
    uv run streamlit run pages/lecture_25_demo_app.py

The app loads current bike route data from NYC Open Data and caches it for one hour.

The dataset represents bike routes as individual line segments. This app groups
nearby segments, sums their lengths, and shows the longest groups on a map.
These groups can branch, so they are not necessarily routes a person can ride
from one end to the other.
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


def join_segments_to_groups(routes):
    """Assign each route segment to a group of nearby segments.

    Return a GeoDataFrame: a table with a geometry column containing each
    segment's shape. The spatial join adds index_right, the group's ID.
    """
    # A coordinate reference system (CRS) defines how coordinates are measured.
    # The source uses longitude and latitude in degrees; EPSG:2263 is a local
    # NYC projection in feet, suitable for measuring distances and lengths.
    projected = routes.to_crs("EPSG:2263")

    # Draw an area extending 15 feet from each line, then merge overlapping areas.
    # Both lines are buffered, so gaps of less than about 30 feet can be bridged.
    buffered_union = unary_union(projected.geometry.buffer(BRIDGE_TOLERANCE_FT))

    # The merged result may be one shape or several separate shapes.
    corridors = gpd.GeoDataFrame(
        geometry=list(buffered_union.geoms) if hasattr(buffered_union, "geoms") else [buffered_union],
        crs="EPSG:2263",
    )
    # A spatial join matches shapes by location: here, each original line is
    # matched to the merged area it intersects. The lines themselves stay intact.
    return gpd.sjoin(projected, corridors, how="inner", predicate="intersects")


def summarize_routes(routes):
    """Rank connected groups and find the group length for each segment."""
    joined = join_segments_to_groups(routes)

    # Sum the original lines' lengths in feet, not the sizes of their buffers.
    # Street names come from the first four non-null entries, with duplicates
    # removed; the first available borough is an example, not a boundary.
    summary = (
        joined.groupby("index_right")
        .agg(
            length_ft=("geometry", lambda s: s.length.sum()),
            streets=("street", lambda s: ", ".join(dict.fromkeys(s.dropna().head(4)))),
            boro=("boro", "first"),
        )
        .reset_index()
    )
    # Convert feet to miles and translate NYC's borough codes into names.
    summary["length_miles"] = (summary["length_ft"] / 5280).round(2)
    summary["borough"] = summary["boro"].astype(str).map(BOROUGHS)
    top_routes = summary.sort_values(by="length_miles", ascending=False).head(15)
    # Give each original segment its group's total, for consistent map colors.
    segment_lengths = joined["index_right"].map(summary.set_index("index_right")["length_miles"])
    return top_routes[["borough", "length_miles", "streets"]], segment_lengths


@st.cache_data(ttl=3600, show_spinner="Loading and analyzing NYC bike routes...")
def load_routes():
    """Fetch and analyze routes once per hour, returning data for the table and map.

    Return (None, None, 0) when the API returns no features.
    """
    features = fetch_features()
    if not features:
        return None, None, 0

    # EPSG:4326 describes the source's longitude/latitude coordinates.
    # Keep those coordinates for the map; the analysis projects a copy.
    routes = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    top_routes, segment_lengths = summarize_routes(routes)
    routes["length_miles"] = segment_lengths
    return routes, top_routes, len(features)


def render_results(routes, top_routes):
    """Display the ranking and color each map segment by its group's length."""
    st.subheader("Longest connected groups")
    st.write(
        "Each segment is surrounded by a 15-foot buffer; overlapping buffers form a group. "
        "This can connect segments separated by almost 30 feet. Their original lengths are summed. "
        "Groups can branch or cross boroughs, so they are not necessarily single rideable routes. "
        "The borough is the first available value; street names are examples."
    )
    st.dataframe(top_routes, hide_index=True)

    st.subheader("All protected bike route segments")
    st.caption("Colors show the total length of each connected group, not individual segment lengths.")
    # Folium inserts tooltip values into HTML, so escape names from the API.
    map_routes = routes[["geometry", "street", "length_miles"]].copy()
    map_routes["street"] = map_routes["street"].fillna("Unnamed").map(escape)
    # GeoPandas creates a Folium map with a length legend and hover values.
    route_map = map_routes.explore(
        column="length_miles",
        cmap="viridis",
        tiles="Esri.WorldGrayCanvas",
        tooltip=["street", "length_miles"],
        tooltip_kwds={"aliases": ["Street", "Group length (miles)"]},
        legend_kwds={"caption": "Connected group length (miles)"},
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
        routes, top_routes, feature_count = load_routes()
    except requests.RequestException as error:
        st.error(f"Could not load NYC bike route data: {error}")
        st.button("Try again")
        st.stop()

    if routes is None:
        st.warning("No current protected bike routes were returned by NYC Open Data.")
        st.stop()

    # An exactly full response may mean the API omitted additional segments.
    if feature_count >= DATA_LIMIT:
        st.warning(f"The data request reached its {DATA_LIMIT:,}-segment limit; results may be incomplete.")

    render_results(routes, top_routes)


if __name__ == "__main__":
    main()
