import pandas as pd
import pytest
from reversed_ct import check_phase, load_site

CT = "Grid_CT_L1_W"


def make(sign=1, days=6):
    """3 kW load all day, 5 kW of solar from 9:00 to 15:00."""
    index = pd.date_range("2025-01-01", periods=days * 288, freq="5min")
    inv = pd.Series(0.0, index=index)
    inv.loc[(index.hour >= 9) & (index.hour < 15)] = 5000.0
    return pd.DataFrame({"Inv_Out_L1_W": inv, CT: (3000.0 - inv) * sign})


def run(df):
    return check_phase(df, "L1", 50000)


def write_site(tmp_path, freq):
    df = pd.DataFrame({"Timestamp_EAT": pd.date_range("2025-01-01", periods=10, freq=freq)})
    df["Gen_Power_W"] = 0.0
    for p in ["L1", "L2", "L3"]:
        df[f"Grid_CT_{p}_W"] = 1000.0
        df[f"Inv_Out_{p}_W"] = 0.0
    path = tmp_path / "site.csv"
    df.to_csv(path, index=False)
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
    df["Inv_Out_L1_W"] = 3000.0
    df[CT] = 0.0
    assert run(df)[0] == "can't tell"


def test_dead_sensor():
    df = make()
    df[CT] = 0.0
    assert run(df)[0] == "can't tell"


def test_too_few_days():
    assert run(make(sign=-1, days=2))[0] == "can't tell"


def test_export_positive_flips_sign(tmp_path):
    path = write_site(tmp_path, "1min")
    assert (load_site(path)[CT] == 1000.0).all()
    assert (load_site(path, export_positive=True)[CT] == -1000.0).all()


def test_slow_data_is_refused(tmp_path):
    with pytest.raises(ValueError, match="too slow"):
        load_site(write_site(tmp_path, "30min"))
