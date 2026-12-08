from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import geopandas as gpd
import requests
import streamlit as st
import tenacity.nap
from shapely.geometry import LineString
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "pages" / "lecture_25_demo_app.py"


def feature(street, boro, coordinates):
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": coordinates},
        "properties": {"street": street, "boro": boro},
    }


def test_app_ranks_connected_segments(monkeypatch):
    response = Mock()
    response.json.return_value = {
        "features": [
            feature("First", "1", [[-73.99, 40.75], [-73.99, 40.751]]),
            feature(" FIRST ", "1", [[-73.99, 40.751], [-73.99, 40.752]]),
            feature("Other", "3", [[-73.95, 40.7], [-73.95, 40.7001]]),
        ]
    }
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    st.cache_data.clear()

    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    table = app.dataframe[0].value
    assert list(table["borough"]) == ["Manhattan", "Brooklyn"]
    assert list(table["streets"]) == ["First,  FIRST ", "Other"]
    assert table.iloc[0]["length_miles"] > table.iloc[1]["length_miles"]


def test_same_name_connects_only_nearby_segments(monkeypatch):
    # Lines are 100 feet long with gaps of 25 and 35 feet, respectively.
    lines = gpd.GeoSeries(
        [
            LineString([(1000000, 200000), (1000100, 200000)]),
            LineString([(1000125, 200000), (1000225, 200000)]),
            LineString([(1000260, 200000), (1000360, 200000)]),
        ],
        crs="EPSG:2263",
    ).to_crs("EPSG:4326")
    response = Mock()
    response.json.return_value = {"features": [feature("First", "1", list(line.coords)) for line in lines]}
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    st.cache_data.clear()

    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    table = app.dataframe[0].value
    assert len(table) == 2
    assert list(table["length_miles"]) == [0.04, 0.02]


def test_crossing_different_streets_remain_separate(monkeypatch):
    lines = gpd.GeoSeries(
        [
            LineString([(999900, 200000), (1000000, 200000)]),
            LineString([(1000000, 200000), (1000100, 200000)]),
            LineString([(1000000, 199850), (1000000, 200150)]),
        ],
        crs="EPSG:2263",
    ).to_crs("EPSG:4326")
    response = Mock()
    response.json.return_value = {"features": [feature(name, "1", list(line.coords)) for name, line in zip(["Main", "Main", "Cross"], lines)]}
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    st.cache_data.clear()

    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    table = app.dataframe[0].value
    assert len(table) == 2
    assert list(table["length_miles"]) == [0.06, 0.04]
    assert table.iloc[0]["streets"] == "Cross"
    assert table.iloc[1]["streets"] == "Main"


def test_nearby_unnamed_segments_remain_separate(monkeypatch):
    response = Mock()
    response.json.return_value = {
        "features": [
            feature(None, "1", [[-73.99, 40.75], [-73.99, 40.751]]),
            feature("  ", "1", [[-73.99, 40.751], [-73.99, 40.752]]),
        ]
    }
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    st.cache_data.clear()

    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    assert len(app.dataframe[0].value) == 2


def test_empty_geometry_is_reported_and_excluded(monkeypatch):
    response = Mock()
    response.json.return_value = {
        "features": [
            feature("Main", "1", [[-73.99, 40.75], [-73.99, 40.751]]),
            {"type": "Feature", "geometry": {"type": "MultiLineString", "coordinates": []}, "properties": {"street": "Main", "boro": "1"}},
        ]
    }
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    st.cache_data.clear()

    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    assert len(app.dataframe[0].value) == 1
    assert "1 segment(s) with missing or empty geometry" in app.warning[0].value


def test_all_empty_geometries_are_reported(monkeypatch):
    response = Mock()
    response.json.return_value = {
        "features": [{"type": "Feature", "geometry": {"type": "MultiLineString", "coordinates": []}, "properties": {"street": "Main", "boro": "1"}}]
    }
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    st.cache_data.clear()

    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    assert not app.dataframe
    assert "1 segment(s) with missing or empty geometry" in app.warning[0].value


def test_map_colors_segments_by_connected_group_length(monkeypatch):
    features = [
        feature(
            f"Street {i}",
            "1",
            [[-73.99, 40.55 + i * 0.01], [-73.99, 40.55 + i * 0.01 + (i + 1) * 0.0004]],
        )
        for i in range(16)
    ]
    features.append(feature("Street 15", "1", [features[-1]["geometry"]["coordinates"][-1], [-73.99, 40.7065]]))
    response = Mock()
    response.json.return_value = {"features": features}
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    map_object = Mock()
    map_object.get_root.return_value.render.return_value = "<html></html>"
    captured = {}

    def explore(routes, **kwargs):
        captured["routes"] = routes.copy()
        captured["options"] = kwargs
        return map_object

    monkeypatch.setattr(gpd.GeoDataFrame, "explore", explore)
    st.cache_data.clear()
    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    assert len(app.dataframe[0].value) == 15
    lengths = captured["routes"]["length_miles"].tolist()
    assert lengths == sorted(lengths)
    assert lengths[0] < lengths[1]
    assert lengths[-1] == lengths[-2] == app.dataframe[0].value.iloc[0]["length_miles"]
    assert captured["options"]["column"] == "length_miles"
    assert captured["options"]["legend_kwds"]["caption"] == "Route length (miles)"


def test_map_with_one_group(monkeypatch):
    response = Mock()
    response.json.return_value = {"features": [feature("First", "1", [[-73.99, 40.75], [-73.99, 40.751]])]}
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    st.cache_data.clear()

    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    assert len(app.get("iframe")) == 1


def test_slider_filters_map_without_changing_ranking(monkeypatch):
    response = Mock()
    response.json.return_value = {
        "features": [
            feature("Long", "1", [[-73.99, 40.75], [-73.99, 40.752]]),
            feature("Short", "3", [[-73.95, 40.7], [-73.95, 40.7001]]),
        ]
    }
    request = Mock(return_value=response)
    monkeypatch.setattr(requests, "get", request)
    map_object = Mock()
    map_object.get_root.return_value.render.return_value = "<html></html>"
    displayed = []

    def explore(routes, **kwargs):
        displayed.append((routes.copy(), kwargs))
        return map_object

    monkeypatch.setattr(gpd.GeoDataFrame, "explore", explore)
    st.cache_data.clear()
    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    table = app.dataframe[0].value
    long_length, short_length = table["length_miles"].tolist()
    assert set(displayed[-1][0]["street"]) == {"Long", "Short"}

    app.slider[0].set_value((long_length, long_length)).run()
    assert not app.exception
    assert list(displayed[-1][0]["street"]) == ["Long"]
    assert displayed[-1][1]["vmin"] == short_length
    assert displayed[-1][1]["vmax"] == long_length
    assert app.dataframe[0].value.equals(table)
    assert request.call_count == 1

    app.slider[0].set_value((0.0, 0.0)).run()
    assert not app.exception
    assert not app.get("iframe")
    assert "No routes match" in app.info[0].value
    assert app.dataframe[0].value.equals(table)


def test_slider_handles_zero_length_routes(monkeypatch):
    response = Mock()
    response.json.return_value = {"features": [feature("Tiny", "1", [[-73.99, 40.75], [-73.99, 40.7500001]])]}
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    st.cache_data.clear()

    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    assert app.dataframe[0].value.iloc[0]["length_miles"] == 0.0
    assert len(app.get("iframe")) == 1


def test_map_tooltip_shows_escaped_street_names(monkeypatch):
    response = Mock()
    response.json.return_value = {
        "features": [
            feature("A & <B>", "1", [[-73.99, 40.75], [-73.99, 40.751]]),
            feature(None, "1", [[-73.98, 40.75], [-73.98, 40.751]]),
        ]
    }
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    map_object = Mock()
    map_object.get_root.return_value.render.return_value = "<html></html>"
    captured = {}

    def explore(routes, **kwargs):
        captured["streets"] = routes["street"].tolist()
        captured["options"] = kwargs
        return map_object

    monkeypatch.setattr(gpd.GeoDataFrame, "explore", explore)
    st.cache_data.clear()
    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    assert captured["streets"] == ["A &amp; &lt;B&gt;", "Unnamed"]
    assert captured["options"]["tooltip"] == ["street", "length_miles"]
    assert captured["options"]["tooltip_kwds"]["aliases"] == ["Street", "Route length (miles)"]


def test_app_handles_empty_data_and_request_errors(monkeypatch):
    response = Mock()
    response.json.return_value = {"features": []}
    request = Mock(return_value=response)
    monkeypatch.setattr(requests, "get", request)
    st.cache_data.clear()

    app = AppTest.from_file(APP).run()
    assert not app.exception
    assert "No current protected bike routes" in app.warning[0].value

    request.side_effect = requests.ConnectionError("unavailable")
    sleep = Mock()
    monkeypatch.setattr(tenacity.nap, "time", SimpleNamespace(sleep=sleep))
    st.cache_data.clear()
    app = AppTest.from_file(APP).run()
    assert not app.exception
    assert "Could not load NYC bike route data" in app.error[0].value
    assert request.call_count == 5
    assert sleep.call_args_list == [call(1), call(2), call(4)]


def test_app_retries_service_unavailable(monkeypatch):
    unavailable = requests.Response()
    unavailable.status_code = 503
    unavailable.url = "https://data.cityofnewyork.us/"
    response = Mock()
    response.json.return_value = {"features": []}
    request = Mock(side_effect=[unavailable, response])
    monkeypatch.setattr(requests, "get", request)
    monkeypatch.setattr(tenacity.nap, "time", SimpleNamespace(sleep=Mock()))
    st.cache_data.clear()

    app = AppTest.from_file(APP).run()

    assert not app.exception
    assert not app.error
    assert "No current protected bike routes" in app.warning[0].value
    assert request.call_count == 2


def test_app_does_not_retry_client_errors(monkeypatch):
    response = requests.Response()
    response.status_code = 400
    response.url = "https://data.cityofnewyork.us/"
    request = Mock(return_value=response)
    monkeypatch.setattr(requests, "get", request)
    st.cache_data.clear()

    app = AppTest.from_file(APP).run()

    assert not app.exception
    assert "Could not load NYC bike route data" in app.error[0].value
    assert request.call_count == 1
