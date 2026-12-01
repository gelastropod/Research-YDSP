import argparse
import math
import os
import re

import matplotlib.pyplot as plt
from matplotlib.patches import Patch
import pandas as pd

"""
Usage:
    python plot_drive_linear.py [csv ...] [-o OUT] [--limit N] [--title T]

Horizontal paired bars of mean drive time (ns per 4 KiB sector) per scheme,
linear scale, encrypt solid / decrypt hatched, with approximate 95%
t-interval whiskers within each pass — matching figures/drive-linear.png.

With no CSV arguments it globs results/drive_*.csv. Only the first --limit
schemes (sorted by encrypt mean, fastest first) are plotted; default 3.
"""

COLUMNS = ["elapsed_s", "sector", "bytes_done", "instant_MBps", "cumulative_MBps",
           "seed_ns", "data_ns", "evolution_ns", "io_ns"]

SECTOR_BYTES = 4096

DISPLAY_NAMES = {
    "ecb": "AES-ECB",
    "xts": "AES-XTS",
    "ctr-aes": "CTR-AES",
    "ctr-blake3": "CTR-BLAKE3",
    "cbc-aes": "CBC-AES",
    "cbc-blake3": "CBC-BLAKE3",
    "xex-sha3": "XEX-SHA3-256",
    "xex-blake2b": "XEX-BLAKE2b",
    "xex-blake2s": "XEX-BLAKE2s",
    "xex-blake3": "XEX-BLAKE3",
    "xex-siphash": "XEX-SipHash128",
    "xex-kmac": "XEX-KMAC",
    "xex-cmac": "XEX-CMAC",
    "xex-ghash": "XEX-GHASH",
    "xex-hmac-sha256": "XEX-HMAC-SHA2-256",
    "xex-hmac-sha3-256": "XEX-HMAC-SHA3-256",
    "xex-hmac-sha2-224": "XEX-HMAC-SHA2-224",
    "xex-hmac-sha3-224": "XEX-HMAC-SHA3-224",
    "xex-hmac-blake2s-256": "XEX-HMAC-BLAKE2s-256",
    "xex-hmac-sm3": "XEX-HMAC-SM3",
    "xex-hmac-ripemd160": "XEX-HMAC-RIPEMD160",
}

# Baselines get their own hues; XEX candidates cycle through green shades.
BASELINE_COLORS = {"ecb": "#2a5d8f", "xts": "#cc6600"}
XEX_GREENS = ["#3f7d76", "#5a938a", "#356e6b", "#4f8a84", "#2f6b63",
              "#5f9a90", "#6fa79c", "#39766d", "#4a8880", "#2e6a62",
              "#679e92", "#437f75"]

# t_{0.975, df} for df = 1..30; normal approx above.
T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365,
       8: 2.306, 9: 2.262, 10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160,
       14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093,
       20: 2.086, 21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060,
       26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042}


def t95(df_):
    return T95.get(df_, 1.96)


def load(csv_path):
    df = pd.read_csv(csv_path)
    if len(df.columns) != len(COLUMNS):
        raise ValueError(f"expected {len(COLUMNS)} columns, got {list(df.columns)}")
    df.columns = COLUMNS
    return df


def scheme_op_for(csv_path):
    stem = os.path.splitext(os.path.basename(csv_path))[0]
    m = re.fullmatch(r"drive_(encrypt|decrypt)_(.+)", stem)
    if not m:
        raise ValueError(f"cannot parse scheme/op from {csv_path}")
    return m.group(2), m.group(1)


def ns_per_sector(df):
    """Per-sample ns/sector from cumulative elapsed_s and bytes_done."""
    d_t = df["elapsed_s"].diff().fillna(df["elapsed_s"].iloc[0]) * 1e9
    d_b = df["bytes_done"].diff().fillna(df["bytes_done"].iloc[0])
    return d_t / (d_b / SECTOR_BYTES)


def mean_ci(values):
    n = len(values)
    mean = values.mean()
    if n < 2:
        return mean, 0.0
    sd = values.std(ddof=1)
    return mean, t95(n - 1) * sd / math.sqrt(n)


def color_for(scheme, xex_index):
    if scheme in BASELINE_COLORS:
        return BASELINE_COLORS[scheme]
    return XEX_GREENS[xex_index % len(XEX_GREENS)]


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", nargs="*",
                   help="drive CSVs (default: all results/drive_*.csv)")
    p.add_argument("-o", "--output", default="figures/drive-linear.png")
    p.add_argument("--limit", type=int, default=3,
                   help="plot only the first N schemes (sorted by encrypt mean)")
    p.add_argument("--schemes",
                   help="comma-separated scheme aliases to plot, e.g. "
                        "ecb,xts,xex-blake3 (overrides --limit ordering)")
    p.add_argument("--title", default="1 GiB on drive")
    p.add_argument("--dpi", type=int, default=150)
    args = p.parse_args()

    if args.csv:
        csv_paths = list(args.csv)
    else:
        results = "results"
        csv_paths = sorted(
            os.path.join(results, f) for f in os.listdir(results)
            if re.fullmatch(r"drive_(encrypt|decrypt)_.+\.csv", f))
    if not csv_paths:
        raise SystemExit("no drive CSVs found")

    # stats[scheme][op] = (mean, half_width)
    stats = {}
    for path in csv_paths:
        scheme, op = scheme_op_for(path)
        stats.setdefault(scheme, {})[op] = mean_ci(ns_per_sector(load(path)))

    def sort_key(item):
        enc = item[1].get("encrypt") or item[1].get("decrypt")
        return enc[0]

    if args.schemes:
        wanted = [s.strip() for s in args.schemes.split(",") if s.strip()]
        schemes = [(s, stats[s]) for s in wanted if s in stats]
        missing = [s for s in wanted if s not in stats]
        if missing:
            print(f"warning: no CSV data for {', '.join(missing)}")
    else:
        schemes = sorted(stats.items(), key=sort_key)[: args.limit]

    fig, ax = plt.subplots(figsize=(10.3, 4.6))
    # One contiguous bar per scheme, halves of equal thickness:
    # solid encrypt on top, hatched decrypt directly beneath it.
    enc_h, dec_h = 0.4, 0.4
    enc_y, dec_y = 0.2, -0.2

    xex_index = 0
    yticks = []
    for i, (scheme, ops) in enumerate(schemes):
        y = len(schemes) - 1 - i  # fastest at top
        color = BASELINE_COLORS.get(scheme)
        if color is None:
            color = XEX_GREENS[xex_index % len(XEX_GREENS)]
            xex_index += 1
        ax.axhspan(y - 0.5, y + 0.5,
                   color="#eef5f7" if i % 2 == 0 else "white", zorder=0)
        if "encrypt" in ops:
            mean, half = ops["encrypt"]
            ax.barh(y + enc_y, mean, height=enc_h, color=color,
                    edgecolor=color, lw=0, zorder=3)
            if half > 0:
                ax.errorbar(mean, y + enc_y, xerr=half, fmt="none",
                            ecolor="black", elinewidth=1, capsize=3, zorder=4)
        if "decrypt" in ops:
            mean, half = ops["decrypt"]
            ax.barh(y + dec_y, mean, height=dec_h, color=color,
                    edgecolor="white", lw=0, hatch="//", zorder=3)
            if half > 0:
                ax.errorbar(mean, y + dec_y, xerr=half, fmt="none",
                            ecolor="black", elinewidth=1, capsize=3, zorder=4)
        yticks.append((y, DISPLAY_NAMES.get(scheme, scheme.upper())))

    ax.set_yticks([y for y, _ in yticks])
    ax.set_yticklabels([s for _, s in yticks], fontweight="bold")
    ax.set_xlabel("Mean time (ns per 4 KiB sector) \u00b7 linear scale",
                  fontweight="bold")
    ax.set_title(args.title, loc="left", fontweight="bold", fontsize=16)
    ax.set_xlim(left=0)
    ax.set_ylim(-0.5, len(schemes) - 0.5)
    ax.grid(axis="x", alpha=0.3, zorder=0)
    ax.set_axisbelow(True)
    ax.xaxis.set_major_formatter(
        plt.FuncFormatter(lambda v, _: f"{v / 1000:.0f}k" if v else "0"))
    ax.legend(handles=[
        Patch(facecolor="0.45", label="Encrypt"),
        Patch(facecolor="0.45", edgecolor="white", hatch="//", label="Decrypt")],
        loc="upper right", frameon=False)

    fig.text(0.01, 0.01,
             "Whiskers: approximate 95% t intervals within each pass.",
             fontsize=8, color="0.35")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(args.output, dpi=args.dpi)
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
