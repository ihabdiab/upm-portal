from upm_shared.dashboards import DashboardDefinition
from upm_shared.enums import WidgetType


def test_every_widget_type_validates():
    widgets = [
        {
            "id": f"w{i}",
            "type": wt.value,
            "title": wt.value,
            "source": {"table": "t"},
            "query": {"table": "t", "columns": ["a"]},
            "viz": {"x": "a", "y": "b", "lat": "lat", "lon": "lon"},
            "grid": {"x": 0, "y": 0, "w": 6, "h": 6},
        }
        for i, wt in enumerate(WidgetType)
    ]
    d = DashboardDefinition.model_validate(
        {"version": 1, "layout": {"cols": 12, "rowHeight": 40}, "widgets": widgets}
    )
    assert len(d.widgets) == len(list(WidgetType))
    # The Phase-3 chart types are present and typed correctly.
    by_id = {w.id: w for w in d.widgets}
    types = {w.type for w in d.widgets}
    assert {WidgetType.HEATMAP, WidgetType.GAUGE, WidgetType.RADAR, WidgetType.MAP} <= types
    assert by_id["w0"].viz["x"] == "a"
