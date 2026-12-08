import time
from pathlib import Path
from unittest.mock import Mock

import geopandas as gpd
import requests
import streamlit as st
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
            feature("Second", "1", [[-73.99, 40.751], [-73.99, 40.752]]),
            feature("Other", "3", [[-73.95, 40.7], [-73.95, 40.7001]]),
        ]
    }
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    st.cache_data.clear()

    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    table = app.dataframe[0].value
    assert list(table["borough"]) == ["Manhattan", "Brooklyn"]
    assert list(table["streets"]) == ["First, Second", "Other"]
    assert table.iloc[0]["length_miles"] > table.iloc[1]["length_miles"]


def test_map_highlights_only_top_groups(monkeypatch):
    features = [
        feature(
            f"Street {i}",
            "1",
            [[-73.99, 40.55 + i * 0.01], [-73.99, 40.55 + i * 0.01 + (i + 1) * 0.0004]],
        )
        for i in range(16)
    ]
    features.append(feature("Connected", "1", [features[-1]["geometry"]["coordinates"][-1], [-73.99, 40.7065]]))
    response = Mock()
    response.json.return_value = {"features": features}
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    map_object = Mock()
    map_object.get_root.return_value.render.return_value = "<html></html>"
    captured = {}

    def explore(routes, **kwargs):
        captured["routes"] = routes.copy()
        captured["style"] = kwargs["style_kwds"]["style_function"]
        return map_object

    monkeypatch.setattr(gpd.GeoDataFrame, "explore", explore)
    st.cache_data.clear()
    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    assert len(app.dataframe[0].value) == 15
    assert captured["routes"]["top_route"].tolist() == [False] + [True] * 16
    assert captured["style"]({"properties": {"top_route": True}})["color"] == "#d62728"
    assert captured["style"]({"properties": {"top_route": False}})["color"] == "#3388ff"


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
    monkeypatch.setattr(time, "sleep", Mock())
    st.cache_data.clear()
    app = AppTest.from_file(APP).run()
    assert not app.exception
    assert "Could not load NYC bike route data" in app.error[0].value
    assert request.call_count == 5


def test_app_retries_service_unavailable(monkeypatch):
    unavailable = requests.Response()
    unavailable.status_code = 503
    unavailable.url = "https://data.cityofnewyork.us/"
    response = Mock()
    response.json.return_value = {"features": []}
    request = Mock(side_effect=[unavailable, response])
    monkeypatch.setattr(requests, "get", request)
    monkeypatch.setattr(time, "sleep", Mock())
    st.cache_data.clear()

    app = AppTest.from_file(APP).run()

    assert not app.exception
    assert not app.error
    assert "No current protected bike routes" in app.warning[0].value
    assert request.call_count == 2
