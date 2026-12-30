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


def make_ramps(sign=1.0, hidden_source=0.0):
    """10 kW load while the inverter jumps between 2 kW and 6 kW."""
    index = pd.date_range("2025-01-01", periods=4 * 288, freq="5min")
    inv = pd.Series([2000.0, 6000.0] * (2 * 288), index=index)
    return pd.DataFrame({INV: inv, CT: (10000.0 - inv - hidden_source) * sign})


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


# Energy check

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


def test_reversed_while_charging_from_grid():
    """A reversed sensor can make a real inverter charge from the grid all night."""
    df = make()
    df[INV] = -3000.0
    df[CT] = -3500.0
    assert run(df)[0] == "likely"


def test_hidden_solar_is_not_called_reversed():
    """Battery covers the night, and unmeasured panels export during the day."""
    df = make()
    day = df[INV] > 0
    df[INV] = 3000.0
    df[CT] = 0.0
    df.loc[day, INV] = 500.0
    df.loc[day, CT] = -5500.0
    verdict, reason = run(df)
    assert verdict == "can't tell" and "hidden power source" in reason


# Ramp check

def test_ramps_agree_when_healthy():
    verdict, reason = run(make_ramps())
    assert verdict == "unlikely" and "ramps agree" in reason


def test_ramps_agree_when_reversed():
    verdict, reason = run(make_ramps(sign=-1.0))
    assert verdict == "likely" and "ramps agree" in reason


def test_unmeasured_source_is_not_blamed_on_sensor():
    verdict, reason = run(make_ramps(hidden_source=20000.0))
    assert verdict == "can't tell" and "ramps suggest normal" in reason


def test_wrong_phase_is_not_called_reversed():
    verdict, reason = run(make_ramps(sign=-0.5))
    assert verdict == "can't tell" and "wrong phase" in reason


# Reading files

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


def test_decimal_commas(tmp_path):
    path = tmp_path / "comma.csv"
    path.write_text("Time;Grid;PV;Battery\n"
                    "2025-01-01 00:00;1000,5;400,5;100,5\n"
                    "2025-01-01 00:01;1000,5;400,5;100,5\n")
    with pytest.raises(ValueError, match="not numbers"):
        load_site(path, profile(separator=";"))
    site = load_site(path, profile(separator=";", decimal=","))
    assert (site[CT] == 1000.5).all()


def test_title_rows_can_be_skipped(tmp_path):
    path = tmp_path / "title.csv"
    path.write_text("My Solar App\n"
                    "Time,Grid,PV,Battery\n"
                    "2025-01-01 00:00,1000,400,100\n"
                    "2025-01-01 00:01,1000,400,100\n")
    assert (load_site(path, profile(skip_rows=1))[CT] == 1000.0).all()


def test_frozen_sensor_is_not_called_reversed(tmp_path):
    df = pd.DataFrame({"Time": pd.date_range("2025-01-01", periods=4 * 288, freq="5min")})
    df["Grid"], df["PV"], df["Battery"] = -800.0, 0.0, 0.0
    path = tmp_path / "frozen.csv"
    df.to_csv(path, index=False)
    site = load_site(path, profile())
    assert site.attrs["stuck_hours"]["L1"] > 90
    assert run(site)[0] == "can't tell"


# Profiles

def save_profile(tmp_path, content):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(content))
    return path


def test_sign_source_is_required(tmp_path):
    bad = profile()
    del bad["sign_source"]
    with pytest.raises(ValueError, match="sign_source"):
        load_profile(save_profile(tmp_path, bad))


def test_profile_typo_is_caught(tmp_path):
    with pytest.raises(ValueError, match="unitz"):
        load_profile(save_profile(tmp_path, profile(unitz="kW")))


def test_included_profiles_load():
    files = list((Path(__file__).parent / "profiles").glob("*.json"))
    assert files
    for file in files:
        load_profile(file)


def test_slightly_late_logger_is_accepted(tmp_path):
    assert len(load_site(write_site(tmp_path, "902s"), profile())) == 10


def test_a_few_bad_times_are_skipped(tmp_path):
    df = pd.DataFrame({"Time": pd.date_range("2025-01-01", periods=40, freq="1min").astype(str)})
    df["Grid"], df["PV"], df["Battery"] = 1000.0, 400.0, 100.0
    df.loc[5, "Time"] = "9/5/2026 21:40"
    path = tmp_path / "mixed.csv"
    df.to_csv(path, index=False)
    assert load_site(path, profile()).attrs["bad_times"] == 1
