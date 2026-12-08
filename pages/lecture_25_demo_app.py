"""NYC protected bike routes demo.

Run from the repository root:
    uv run streamlit run pages/lecture_25_demo_app.py

The app loads current bike route data from NYC Open Data and caches it for one hour.
"""

import time

import geopandas as gpd
import requests
import streamlit as st
from shapely.ops import unary_union

DATA_URL = "https://data.cityofnewyork.us/resource/mzxg-pwib.geojson"
DATA_LIMIT = 50000
BRIDGE_TOLERANCE_FT = 15
BOROUGHS = {
    "1": "Manhattan",
    "2": "Bronx",
    "3": "Brooklyn",
    "4": "Queens",
    "5": "Staten Island",
}


def fetch_features():
    for attempt in range(4):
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
            retryable = isinstance(error, (requests.ConnectionError, requests.Timeout)) or (
                error.response is not None and error.response.status_code in {429, 500, 502, 503, 504}
            )
            if not retryable or attempt == 3:
                raise
            time.sleep(2**attempt)

    return response.json()["features"]


def summarize_routes(routes):
    projected = routes.to_crs("EPSG:2263")
    buffered_union = unary_union(projected.geometry.buffer(BRIDGE_TOLERANCE_FT))
    corridors = gpd.GeoDataFrame(
        geometry=list(buffered_union.geoms) if hasattr(buffered_union, "geoms") else [buffered_union],
        crs="EPSG:2263",
    )
    joined = gpd.sjoin(projected, corridors, how="inner", predicate="intersects")
    summary = (
        joined.groupby("index_right")
        .agg(
            length_ft=("geometry", lambda s: s.length.sum()),
            streets=("street", lambda s: ", ".join(dict.fromkeys(s.dropna().head(4)))),
            boro=("boro", "first"),
        )
        .reset_index()
    )
    summary["length_miles"] = (summary["length_ft"] / 5280).round(2)
    summary["borough"] = summary["boro"].astype(str).map(BOROUGHS)
    top_routes = summary.sort_values(by="length_miles", ascending=False).head(15)
    top_segments = joined.index[joined["index_right"].isin(top_routes["index_right"])]
    return top_routes[["borough", "length_miles", "streets"]], top_segments


@st.cache_data(ttl=3600, show_spinner="Loading and analyzing NYC bike routes...")
def load_routes():
    features = fetch_features()
    if not features:
        return None, None, 0

    routes = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    top_routes, top_segments = summarize_routes(routes)
    routes["top_route"] = routes.index.isin(top_segments)
    return routes, top_routes, len(features)


def render_results(routes, top_routes):
    st.subheader("Longest connected groups")
    st.write(
        "Segments within 15 feet are grouped together, and their original lengths are summed. "
        "Groups can branch or cross boroughs, so they are not necessarily single rideable routes. "
        "The borough is taken from the first segment; street names are examples."
    )
    st.dataframe(top_routes, hide_index=True)

    st.subheader("All protected bike route segments")
    st.caption("Red: segments in the 15 longest connected groups. Blue: other protected segments.")
    route_map = routes[["geometry", "top_route"]].explore(
        tooltip=False,
        style_kwds={
            "style_function": lambda feature: {
                "color": "#d62728" if feature["properties"]["top_route"] else "#3388ff",
                "weight": 4 if feature["properties"]["top_route"] else 2,
            }
        },
    )
    st.iframe(route_map.get_root().render(), height=650, alt="Map of NYC protected bike route segments")


def main():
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

    if feature_count >= DATA_LIMIT:
        st.warning(f"The data request reached its {DATA_LIMIT:,}-segment limit; results may be incomplete.")

    render_results(routes, top_routes)


if __name__ == "__main__":
    main()
