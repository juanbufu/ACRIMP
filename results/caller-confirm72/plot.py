"""Draw the strong-leaf comparison at the three observed scopes."""
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT = Path(__file__).resolve().parent


def scores(window):
    with (OUT / f"{window}-bench-summary.csv").open() as source:
        leaf = {r["group"]: float(r["deep_saved_pct"])
                for r in csv.DictReader(source) if r["arm"] == "compact-leaf"}
    profile = json.loads((OUT / f"pattern-{window}.json").read_text())
    switch = profile["strata"]["idOf/different"]
    return [leaf["all"], leaf["target"], 100 * switch["net_saved_B"] / switch["leaf_B"]]


def main():
    fig, ax = plt.subplots(figsize=(8, 3.7))
    for window, offset, color in [("discovery", 0.18, "#496d89"), ("holdout", -0.18, "#267252")]:
        values = scores(window)
        bars = ax.barh([2-i+offset for i in range(3)], values, height=0.3,
                       color=color, label=window.capitalize())
        ax.bar_label(bars, labels=[f"{v:.2f}%" for v in values], padding=4)
    ax.set_yticks([2, 1, 0], ["All callers", "Key-request validator", "Validator: signer-switch reads"])
    ax.set_xlim(0, 24)
    ax.set_xlabel("Traffic saved relative to the strong leaf rule (%)")
    ax.spines[["right", "top"]].set_visible(False)
    ax.legend(loc="upper right", frameon=False)
    fig.tight_layout()
    fig.savefig(OUT / "scope-comparison.png", dpi=190)
    plt.close(fig)


if __name__ == "__main__":
    main()
