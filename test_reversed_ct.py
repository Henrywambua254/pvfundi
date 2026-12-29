import pandas as pd
from reversed_ct import check_phase

CT = "Grid_CT_L1_W"


def make(sign=1, days=6):
    """3 kW load all day, 5 kW of solar from 9:00 to 15:00."""
    index = pd.date_range("2025-01-01", periods=days * 288, freq="5min")
    inv = pd.Series(0.0, index=index)
    inv.loc[(index.hour >= 9) & (index.hour < 15)] = 5000.0
    return pd.DataFrame({"Inv_Out_L1_W": inv, CT: (3000.0 - inv) * sign})


def run(df):
    return check_phase(df, "L1", 50000)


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