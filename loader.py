import sys
import pandas as pd

# "Site AH" is also in this log, but it is mislabelled: it really counts Wh.
COLUMNS = {
    "Seq": "seconds",
    "Power W": "load_w",
    "BatCHG V": "battery_v",
    "BatCur A": "battery_a",   # positive = discharging
    "GRID V": "grid_v",
    "GRID A": "grid_a",
    "Pv AH": "pv_ah",
}


def load_csv(path):
    raw = pd.read_csv(path, sep=";", skipinitialspace=True)
    raw.columns = raw.columns.str.strip()
    missing = [c for c in COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError(f"Missing columns: {missing}")
    df = raw[list(COLUMNS)].rename(columns=COLUMNS)
    df = df.apply(pd.to_numeric, errors="coerce").dropna()
    if not df["seconds"].is_monotonic_increasing:
        raise ValueError("Seq goes backwards: the logger restarted. Split the file first.")
    df = df.drop_duplicates("seconds").reset_index(drop=True)
    df["battery_w"] = df["battery_v"] * df["battery_a"]
    return df


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python loader.py yourfile.csv")
    data = load_csv(sys.argv[1])
    minutes = (data["seconds"].iloc[-1] - data["seconds"].iloc[0]) / 60
    print(f"{len(data)} rows, {minutes:.1f} minutes")
