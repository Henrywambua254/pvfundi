def make_ramps(sign=1, hidden_source=0.0):
    """10 kW load while the inverter jumps between 2 kW and 6 kW."""
    index = pd.date_range("2025-01-01", periods=4 * 288, freq="5min")
    inv = pd.Series([2000.0, 6000.0] * (2 * 288), index=index)
    return pd.DataFrame({INV: inv, CT: (10000.0 - inv - hidden_source) * sign})


def test_ramps_agree_when_healthy():
    verdict, reason = run(make_ramps())
    assert verdict == "unlikely" and "ramps agree" in reason


def test_ramps_agree_when_reversed():
    verdict, reason = run(make_ramps(sign=-1))
    assert verdict == "likely" and "ramps agree" in reason


def test_unmeasured_source_is_not_blamed_on_sensor():
    verdict, reason = run(make_ramps(hidden_source=20000.0))
    assert verdict == "can't tell" and "ramps suggest normal" in reason


def test_frozen_sensor_is_not_called_reversed(tmp_path):
    df = pd.DataFrame({"Time": pd.date_range("2025-01-01", periods=4 * 288, freq="5min")})
    df["Grid"], df["PV"], df["Battery"] = -800.0, 0.0, 0.0
    path = tmp_path / "frozen.csv"
    df.to_csv(path, index=False)
    site = load_site(path, profile())
    assert site.attrs["stuck_hours"]["L1"] > 90
    assert run(site)[0] == "can't tell"


def test_decimal_commas(tmp_path):
    path = tmp_path / "comma.csv"
    path.write_text("Time;Grid;PV;Battery\n"
                    "2025-01-01 00:00;1000,5;400,5;100,5\n"
                    "2025-01-01 00:01;1000,5;400,5;100,5\n")
    with pytest.raises(ValueError, match="not numbers"):
        load_site(path, profile(separator=";"))
    site = load_site(path, profile(separator=";", decimal=","))
    assert (site[CT] == 1000.5).all()
