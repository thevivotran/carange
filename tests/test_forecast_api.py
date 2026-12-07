def test_forecast_data_returns_expected_keys(client):
    resp = client.get("/api/forecast/data")
    assert resp.status_code == 200
    data = resp.json()
    for key in ("series", "events", "low_point", "horizon_net", "shortfall"):
        assert key in data


def test_forecast_data_clamps_horizon(client):
    resp = client.get("/api/forecast/data?horizon=9999")
    assert resp.status_code == 200
    data = resp.json()
    assert data["horizon_days"] == 365


def test_forecast_page_renders(client):
    resp = client.get("/forecast")
    assert resp.status_code == 200


def test_forecast_data_accepts_start_balance_and_estimates_toggle(client):
    resp = client.get("/api/forecast/data?horizon=30&start_balance=12000000&estimates=false")
    assert resp.status_code == 200
    data = resp.json()
    assert data["starting_balance"] == 12_000_000
    assert data["balance_overridden"] is True
    assert data["start_date"] == data["series"][0]["date"]  # dates serialised as ISO strings
    assert isinstance(data["periods"], list)
