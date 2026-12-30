from pathlib import Path
import pandas as pd
import pytest
from dead_grid import check, pv_limit_w
from loader import load_csv

REAL_FILE = Path(__file__).parent / "deye_5k_sample.csv"


def make(source, dead=False, grid_v=230.0):
    """Fake 20 minutes of data where the load switches between 500 W and 2500 W."""
    rows, pv_ah = [], 0.0
    for n in range(120):
        load = 2500 if (n // 30) % 2 else 500
        if source == "pv":
            pv_ah += (load / 300) * 10 / 3600
        else:
            pv_ah += 0.5 * 10 / 3600      # a little sun, far too weak for the load
        rows.append({
            "seconds": n * 10,
            "load_w": load,
            "battery_w": load if source == "battery" else 0,
            "grid_v": grid_v,
            "grid_a": load / 230 if source == "grid" and not dead else 0,
            "pv_ah": pv_ah,
        })
    return pd.DataFrame(rows)


def test_working_grid_sensor():
    assert check(make("grid"))[0] == "unlikely"


def test_dead_grid_sensor():
    assert check(make("grid", dead=True))[0] == "likely"


def test_battery_carries_house():
    assert check(make("battery"))[0] == "can't tell"


def test_pv_carries_house():
    assert check(make("pv"))[0] == "can't tell"


def test_grid_is_off():
    assert check(make("battery", grid_v=5.0))[0] == "can't tell"


def test_short_pv_window_is_not_trusted():
    assert pv_limit_w(make("pv"), 0, 30) is None


def test_pv_counter_reset_is_not_trusted():
    df = make("pv")
    df.loc[10:, "pv_ah"] = 0.0
    assert pv_limit_w(df, 0, 180) is None


def test_logger_restart_is_refused(tmp_path):
    path = tmp_path / "log.csv"
    row = ";500;53;230;0;0;1\n"
    path.write_text("Seq;Power W;BatCHG V;GRID V;GRID A;BatCur A;Pv AH\n"
                    + "10" + row + "20" + row + "10" + row)
    with pytest.raises(ValueError, match="restarted"):
        load_csv(path)


@pytest.mark.skipif(not Path(REAL_FILE).exists(), reason="no real file")
def test_real_file():
    verdict, _, events = check(load_csv(REAL_FILE))
    assert verdict == "likely" and len(events) == 3
