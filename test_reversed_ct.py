import json
from pathlib import Path
import pandas as pd
import pytest
from reversed_ct import check_phase, load_profile, load_site

CT = "Grid_CT_L1_W"
INV = "Inv_Out_L1_W"


def make(sign=1, days=6):
    """3 kW load all day, 5 kW of solar from 9:00 to 15:00."""
    index = pd.date_range("2025-01-01", periods=days * 288, freq="5min")
    inv = pd.Series(0.0, index=index)
    inv.loc[(index.hour >= 9) & (index.hour < 15)] = 5000.0
    return pd.DataFrame({INV: inv, CT: (3000.0 - inv) * sign})


def run(df):
    return check_phase(df, "L1", 50000)


def profile(grid=("Grid",), **extra):
    return {
        "timestamp": "Time",
        "sign_source": "test",
        "phases": {"L1": {"grid": list(grid), "inverter": ["PV", "Battery"]}},
        **extra,
    }


def write_site(tmp_path, freq="1min", date_format=None):
    df = pd.DataFrame({"Time": pd.date_range("2025-01-01", periods=10, freq=freq)})
    df["Grid"], df["Import"], df["Export"] = 1000.0, 0.0, 700.0
    df["PV"], df["Battery"] = 400.0, 100.0
    path = tmp_path / "site.csv"
    df.to_csv(path, index=False, date_format=date_format)
    return path


def test_healthy():
    assert run(make())[0] == "unlikely"


def test_reversed():
    assert run(make(sign=-1))[0] == "likely"


def test_repair_date():
    df = make()
    df.loc[:"2025-01-03", CT] *= -1
    verdict, reason = run(df)
    assert verdict == "can't tell"
    assert "reversed to normal around 2025-01-04" in reason


def test_one_odd_day():
    df = make()
    df.loc["2025-01-03":"2025-01-03", CT] *= -1
    assert run(df)[0] == "can't tell"


def test_mostly_confusing_days():
    df = make(days=10)
    df.loc[:"2025-01-03", CT] *= -1
    df.loc[(df.index >= "2025-01-04") & (df.index.hour < 6), CT] *= -1
    assert run(df)[0] == "can't tell"


def test_battery_carries_house():
    df = make()
    df[INV] = 3000.0
    df[CT] = 0.0
    assert run(df)[0] == "can't tell"


def test_dead_sensor():
    df = make()
    df[CT] = 0.0
    assert run(df)[0] == "can't tell"


def test_too_few_days():
    assert run(make(sign=-1, days=2))[0] == "can't tell"


def test_inverter_columns_are_added(tmp_path):
    site = load_site(write_site(tmp_path), profile())
    assert len(site) == 2
    assert (site[CT] == 1000.0).all() and (site[INV] == 500.0).all()


def test_minus_flips_sign(tmp_path):
    site = load_site(write_site(tmp_path), profile(["-Grid"]))
    assert (site[CT] == -1000.0).all()


def test_separate_import_and_export(tmp_path):
    site = load_site(write_site(tmp_path), profile(["Import", "-Export"]))
    assert (site[CT] == -700.0).all()


def test_kilowatts(tmp_path):
    site = load_site(write_site(tmp_path), profile(unit="kW"))
    assert (site[CT] == 1_000_000.0).all()


def test_missing_column_is_named(tmp_path):
    with pytest.raises(ValueError, match="Nope"):
        load_site(write_site(tmp_path), profile(["Nope"]))


def test_unclear_dates_need_a_format(tmp_path):
    style = "%d/%m/%Y %H:%M"
    path = write_site(tmp_path, date_format=style)
    with pytest.raises(ValueError, match="time_format"):
        load_site(path, profile())
    assert len(load_site(path, profile(time_format=style))) == 2


def test_slow_data_is_refused(tmp_path):
    with pytest.raises(ValueError, match="too slow"):
        load_site(write_site(tmp_path, "30min"), profile())


def test_sign_source_is_required(tmp_path):
    bad = profile()
    del bad["sign_source"]
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="sign_source"):
        load_profile(path)


def test_included_profiles_load():
    files = list(Path("profiles").glob("*.json"))
    assert files
    for file in files:
        load_profile(file)
