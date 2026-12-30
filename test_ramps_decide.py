"""Sites that sell power but rarely buy: can solar jumps settle it?"""
import numpy as np
import pandas as pd

from reversed_ct import check_phase


def make_site(days, heater=False):
    """Battery covers the night. Clouds make the inverter jump all day."""
    rng = np.random.default_rng(7)
    index = pd.date_range("2026-01-01", periods=days * 288, freq="5min")
    day = (index.hour >= 8) & (index.hour < 16)
    load = 1000 + rng.normal(0, 30, len(index))
    inv = np.where(day, rng.uniform(2200, 5800, len(index)), load)
    if heater:
        load = load + np.where(day & (inv > 4000), 2000, 0)
    return pd.DataFrame({"Inv_Out_Home_W": inv, "Grid_CT_Home_W": load - inv}, index=index)


def flip(site, rows=slice(None)):
    site = site.copy()
    column = site.columns.get_loc("Grid_CT_Home_W")
    site.iloc[rows, column] *= -1
    return site


def verdict(site):
    return check_phase(site, "Home", 5000, 1)[0]


def test_healthy_seller_is_cleared():
    assert verdict(make_site(12)) == "unlikely"


def test_reversed_seller_is_caught():
    assert verdict(flip(make_site(12))) == "likely"


def test_accusing_needs_ten_days():
    assert verdict(flip(make_site(7))) == "can't tell"


def test_sun_following_heater_is_not_accused():
    assert verdict(make_site(12, heater=True)) != "likely"


def test_missing_battery_is_not_accused():
    site = flip(make_site(12))
    site.attrs["battery_missing"] = True
    assert verdict(site) == "can't tell"


def test_repair_partway_is_not_settled():
    assert verdict(flip(make_site(12), slice(0, 6 * 288))) == "can't tell"


def test_buying_that_disagrees_blocks_an_accusation():
    site = flip(make_site(12))
    night = (site.index.hour < 6) & (site.index.day <= 2)
    site.loc[night, "Inv_Out_Home_W"] = 0.0
    site.loc[night, "Grid_CT_Home_W"] = 1000.0
    assert verdict(site) == "can't tell"
