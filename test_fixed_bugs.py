"""Each test here failed before v0.4.0. They stop old bugs coming back."""
import json
import subprocess
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from compare_ct import compare, load_both
from dead_grid import check
from loader import load_csv
from reversed_ct import check_phase, check_ramps, find_stuck, load_profile, load_site

HERE = Path(__file__).parent
CT, INV = "Grid_CT_L1_W", "Inv_Out_L1_W"


def make(days=6):
    """3 kW load all day, 5 kW of solar from 9:00 to 15:00, healthy sensor."""
    index = pd.date_range("2025-01-01", periods=days * 288, freq="5min")
    inv = pd.Series(0.0, index=index)
    inv.loc[(index.hour >= 9) & (index.hour < 15)] = 5000.0
    return pd.DataFrame({INV: inv, CT: 3000.0 - inv})


def profile(**extra):
    return {"timestamp": "Time", "sign_source": "test",
            "phases": {"L1": {"grid": ["Grid"], "inverter": ["PV"]}}, **extra}


def save(tmp_path, df):
    path = tmp_path / "site.csv"
    df.to_csv(path, index=False)
    return path


def times(days=4, freq="5min"):
    return pd.date_range("2025-01-01", f"2025-01-{days:02d} 23:59", freq=freq)


def small(tmp_path, **columns):
    df = pd.DataFrame({"Time": pd.date_range("2025-01-01", periods=10, freq="1min")})
    df["Grid"], df["PV"] = 1000.0, 400.0
    for name, values in columns.items():
        df[name] = values
    return save(tmp_path, df)


def save_profile(tmp_path, content):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(content))
    return path


def run_tool(script, *args):
    return subprocess.run([sys.executable, str(HERE / script), *map(str, args)],
                          capture_output=True, text=True, cwd=HERE)


def grid_log(source="grid", dead=False, step=10, counter_stuck=False):
    rows, pv_ah = [], 10.0
    for n in range(120):
        load = 2500 if (n // 30) % 2 else 500
        if not counter_stuck:
            pv_ah += 0.5 * step / 3600
        grid_a = load / 230 if source == "grid" and not dead else 0.0
        rows.append({"seconds": n * step, "load_w": load, "battery_w": 0.0,
                     "grid_v": 230.0, "grid_a": grid_a, "pv_ah": pv_ah})
    return pd.DataFrame(rows)


# A. Wrong accusations

def test_01_frozen_inside_sensor(tmp_path):
    df = pd.DataFrame({"Time": times()})
    df["Grid"] = np.where(np.arange(len(df)) % 2, 1400.0, 2600.0)
    df["Inside"], df["PV"] = 2000.0, 0.0
    settings = profile()
    settings["phases"]["L1"]["inside"] = ["Inside"]
    site = load_both(save(tmp_path, df), settings)
    assert compare(site[CT], site[INV], 5000, 1)[0] == "can't tell"


def test_02_inverter_reading_stuck_at_zero():
    df = make()
    day = df[INV] > 0
    df[INV], df[CT] = 0.0, 0.0
    df.loc[day, CT] = -3000.0
    assert check_phase(df, "L1", 5000, 1)[0] == "can't tell"


def test_03_battery_readings_missing(tmp_path):
    df = pd.DataFrame({"Time": times(6)})
    hour = df["Time"].dt.hour
    df["PV"] = np.where((hour >= 9) & (hour < 15), 3000.0, 0.0)
    df["Grid"] = np.where(hour >= 20, -1500.0 - np.arange(len(df)) % 7, 0.0)
    site = load_site(save(tmp_path, df), profile(battery_missing=True))
    assert check_phase(site, "L1", 5000, 1)[0] == "can't tell"


def test_04_stalled_pv_counter():
    assert check(grid_log(source="pv", counter_stuck=True))[0] == "can't tell"


# B. Lost data

def test_05_blank_generator_means_off(tmp_path):
    path = small(tmp_path, Gen=np.nan)
    assert len(load_site(path, profile(generator=["Gen"]))) == 2


def test_06_blank_pv_is_the_users_choice(tmp_path):
    path = small(tmp_path, PV=[np.nan] * 10)
    assert (load_site(path, profile(blank_means_zero=["PV"]))[INV] == 0).all()
    notes = load_site(path, profile()).attrs["notes"]
    assert any("blank" in note for note in notes)


def test_07_steady_rounded_readings_are_kept(tmp_path):
    df = pd.DataFrame({"Time": times(6)})
    day = df["Time"].dt.hour.between(6, 17)
    df["PV"] = np.where(day, 2.0, 0.0)
    df["Grid"] = np.where(day, -1.6, 0.4)
    site = load_site(save(tmp_path, df), profile(unit="kW"))
    assert check_phase(site, "L1", 5000, 1)[0] == "unlikely"


def test_08_repeated_timestamps(tmp_path):
    df = pd.DataFrame({"Time": times().repeat(2)})
    df["Grid"], df["PV"] = -800.0, 0.0
    site = load_site(save(tmp_path, df), profile())
    assert site.attrs["stuck_hours"]["L1"] > 90


def test_09a_one_spike_on_a_dead_sensor():
    df = grid_log(dead=True)
    df.loc[10, "grid_a"] = 0.25
    assert check(df)[0] == "likely"


def test_09b_one_dropout_on_a_working_sensor():
    df = grid_log()
    df.loc[57:59, "grid_a"] = 500 / 230
    assert check(df)[0] == "unlikely"


def test_10_comma_decimals_do_not_empty_the_log(tmp_path):
    path = tmp_path / "log.csv"
    path.write_text("Seq;Power W;BatCHG V;GRID V;GRID A;BatCur A;Pv AH\n"
                    + "".join(f"{n}0;500;53,6;230,1;0,5;0,1;1,2\n" for n in range(1, 9)))
    with pytest.raises(ValueError, match="not numbers"):
        load_csv(path)


def test_11a_unreadable_numbers_are_reported(tmp_path):
    path = tmp_path / "site.csv"
    path.write_text("Time;Grid;PV\n" + "".join(
        f"2025-01-01 00:0{n};{'1,234' if n == 3 else '1000'};400\n" for n in range(10)))
    site = load_site(path, profile(separator=";"))
    assert any("not numbers" in note for note in site.attrs.get("notes", []))


def test_11b_thousands_separator(tmp_path):
    path = tmp_path / "site.csv"
    path.write_text("Time;Grid;PV\n2025-01-01 00:00;1.234,5;400,0\n"
                    "2025-01-01 00:01;1.234,5;400,0\n")
    site = load_site(path, profile(separator=";", decimal=",", thousands="."))
    assert (site[CT] == 1234.5).all()


def test_12_one_odd_day_in_a_long_file():
    df = make(days=40)
    df.loc["2025-01-20":"2025-01-20", CT] *= -1
    assert check_phase(df, "L1", 50000)[0] == "unlikely"


def test_13_clamp_check_needs_enough_time():
    index = times()
    inside = pd.Series(0.0, index=index)
    for start, rows in ((0, 7), (288, 7), (576, 6)):
        inside.iloc[start:start + rows] = 2000.0
    assert compare(inside, inside, 50000)[0] == "can't tell"


def test_14_ramp_limits_are_the_same_up_and_down():
    index = times()
    inv = pd.Series(np.where(np.arange(len(index)) % 2, 1100.0, 0.0), index=index)
    assert check_ramps(inv, 5000.0 - inv, 333.3 + 0.05 * inv) is None


# C. Misleading messages

def test_15_frozen_clamp_is_called_frozen(tmp_path):
    df = pd.DataFrame({"Time": times()})
    df["Grid"], df["PV"] = 500.0, 0.0
    df["Inside"] = np.where(np.arange(len(df)) % 2, 1000.0, 3000.0)
    settings = profile()
    settings["phases"]["L1"]["inside"] = ["Inside"]
    result = run_tool("compare_ct.py", save(tmp_path, df), "--profile",
                      save_profile(tmp_path, settings), "--rated", 5000)
    assert "stuck" in result.stdout


def test_16_ignored_days_are_mentioned():
    df = make(days=10)
    df.loc["2025-01-05 00:00":"2025-01-05 05:59", CT] *= -1
    verdict, reason = check_phase(df, "L1", 50000)
    assert verdict == "unlikely" and "unclear" in reason


def test_17_short_repair_is_not_blamed_on_the_battery():
    df = make(days=4)
    df.loc[:"2025-01-02 12:00", CT] *= -1
    assert "partway" in check_phase(df, "L1", 50000)[1]


def test_18_dead_clamp_is_explained():
    df = make()
    df[CT] = np.random.default_rng(1).normal(0, 30, len(df))
    assert "may be dead" in check_phase(df, "L1", 50000)[1]


def test_19_slow_log_is_explained():
    assert "too slow" in check(grid_log(step=300))[1]


def test_20_wrong_size_is_mentioned():
    index = times()
    inside = pd.Series(2000.0, index=index)
    assert "CT ratio" in compare(inside * 2, inside, 50000)[1]


def test_21_same_value_across_a_gap_is_not_stuck():
    index = pd.to_datetime(["2025-01-01 00:00", "2025-01-01 00:01", "2025-01-01 00:02",
                            "2025-01-01 05:02", "2025-01-01 05:03"])
    assert not find_stuck(pd.Series([1.0, 2.0, 3.0, 3.0, 4.0], index=index)).any()


# D. Bad input

def test_22_header_only_log(tmp_path):
    path = tmp_path / "log.csv"
    path.write_text("Seq;Power W;BatCHG V;GRID V;GRID A;BatCur A;Pv AH\n")
    with pytest.raises(ValueError):
        load_csv(path)


def test_23_badly_shaped_profile(tmp_path):
    with pytest.raises(ValueError):
        load_profile(save_profile(tmp_path, {**profile(), "phases": ["L1"]}))


def test_24_rated_must_be_a_real_number(tmp_path):
    result = run_tool("reversed_ct.py", small(tmp_path), "--profile",
                      save_profile(tmp_path, profile()), "--rated", "nan")
    assert result.returncode == 2


def test_25_mixed_time_zones(tmp_path):
    path = tmp_path / "site.csv"
    path.write_text("Time,Grid,PV\n2025-01-01T03:00:00+03:00,1000,400\n"
                    "2025-01-01T00:01:00Z,1000,400\n")
    assert len(load_site(path, profile())) == 1
