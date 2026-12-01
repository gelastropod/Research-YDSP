import argparse
import math

import matplotlib.pyplot as plt
from matplotlib.patches import Patch
import pandas as pd

"""
Usage:
    python plot_memory_linear.py [csv] [-o OUT] [--limit N] [--schemes a,b,c]

Horizontal paired bars of mean in-memory time (ns per 4 KiB sector) per
implementation, linear scale, encrypt solid / decrypt hatched as one
contiguous bar, with 95% Student t intervals across trials — matching
figures/memory-linear.png.

Reads results/throughput.csv by default, filtered to --volume bytes.
"""

IMPL_NAMES = {
    "AES-ECB": "AES-ECB",
    "AES-XTS-manual-sequential": "AES-XTS",
    "AES-XTS-OpenSSL-full-sector": "AES-XTS-OpenSSL",
    "Ratchet-CTR-AES": "CTR-AES",
    "Ratchet-CTR-BLAKE3": "CTR-BLAKE3",
    "Ratchet-CBC-AES": "CBC-AES",
    "Ratchet-CBC-BLAKE3": "CBC-BLAKE3",
    "Ratchet-XEX-SHA3": "XEX-SHA3-256",
    "Ratchet-XEX-BLAKE2B": "XEX-BLAKE2b",
    "Ratchet-XEX-BLAKE2S": "XEX-BLAKE2s",
    "Ratchet-XEX-BLAKE3": "XEX-BLAKE3",
    "Ratchet-XEX-SIPHASH": "XEX-SipHash128",
    "Ratchet-XEX-KMAC": "XEX-KMAC",
    "Ratchet-XEX-CMAC": "XEX-CMAC",
    "Ratchet-XEX-GHASH": "XEX-GHASH",
    "Ratchet-XEX-HMAC-SHA256": "XEX-HMAC-SHA2-256",
    "Ratchet-XEX-HMAC-SHA3-256": "XEX-HMAC-SHA3-256",
    "Ratchet-XEX-HMAC-SHA2-224": "XEX-HMAC-SHA2-224",
    "Ratchet-XEX-HMAC-SHA3-224": "XEX-HMAC-SHA3-224",
    "Ratchet-XEX-HMAC-BLAKE2S-256": "XEX-HMAC-BLAKE2s-256",
    "Ratchet-XEX-HMAC-SM3": "XEX-HMAC-SM3",
    "Ratchet-XEX-HMAC-RIPEMD160": "XEX-HMAC-RIPEMD160",
}

BASELINE_COLORS = {"AES-ECB": "#2a5d8f",
                   "AES-XTS-manual-sequential": "#cc6600",
                   "AES-XTS-OpenSSL-full-sector": "#cc6600"}
XEX_GREENS = ["#3f7d76", "#5a938a", "#356e6b", "#4f8a84", "#2f6b63",
              "#5f9a90", "#6fa79c", "#39766d", "#4a8880", "#2e6a62",
              "#679e92", "#437f75"]

T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365,
       8: 2.306, 9: 2.262, 10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160,
       14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093,
       20: 2.086, 21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060,
       26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042}


def t95(df_):
    return T95.get(df_, 1.96)


def display_name(impl):
    return IMPL_NAMES.get(impl, impl.replace("Ratchet-", ""))


ALIASES = {"ecb": "AES-ECB",
           "xts": "AES-XTS-manual-sequential",
           "xts-openssl": "AES-XTS-OpenSSL-full-sector"}


def resolve(token, available):
    """Map a --schemes token to an implementation name.

    Accepts the CSV implementation name, the display name, a drive alias
    (ecb, xts), or a ratchet slug like xex-blake3 / ctr-aes.
    """
    if token in available:
        return token
    low = token.lower()
    if low in ALIASES and ALIASES[low] in available:
        return ALIASES[low]
    for impl in available:
        if low in (impl.lower(), display_name(impl).lower()):
            return impl
    cand = "Ratchet-" + token.upper()
    return cand if cand in available else None


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", nargs="?", default="results/throughput.csv",
                   help="throughput CSV (default: results/throughput.csv)")
    p.add_argument("-o", "--output", default="figures/memory-linear.png")
    p.add_argument("--volume", type=int, default=33554432,
                   help="volume_bytes row to plot (default: 32 MiB)")
    p.add_argument("--sector", type=int, default=4096,
                   help="sector_bytes row to plot (default: 4096)")
    p.add_argument("--limit", type=int, default=0,
                   help="plot only the first N schemes (0 = all)")
    p.add_argument("--schemes",
                   help="comma-separated implementation names to plot "
                        "(overrides --limit ordering)")
    p.add_argument("--title")
    p.add_argument("--dpi", type=int, default=150)
    args = p.parse_args()

    df = pd.read_csv(args.csv)
    df = df[(df["volume_bytes"] == args.volume)
            & (df["sector_bytes"] == args.sector)]
    if df.empty:
        have = df.groupby(["volume_bytes", "sector_bytes"]).size()
        raise SystemExit(f"no rows for volume={args.volume} "
                         f"sector={args.sector} in {args.csv}")

    sectors_4k = args.volume / 4096
    # stats[impl][op] = (mean_ns_per_4k, half_width_ns_per_4k)
    stats = {}
    trials = int(df["trials"].iloc[0])
    t = t95(trials - 1)
    for _, row in df.iterrows():
        mean = row["mean_ns"] / sectors_4k
        half = t * (row["stdev_ns"] / math.sqrt(row["trials"])) / sectors_4k
        stats.setdefault(row["implementation"], {})[row["operation"]] = (mean, half)

    if args.schemes:
        wanted = [s.strip() for s in args.schemes.split(",") if s.strip()]
        resolved = [(s, resolve(s, stats)) for s in wanted]
        schemes = [(impl, stats[impl]) for _, impl in resolved if impl]
        missing = [s for s, impl in resolved if impl is None]
        if missing:
            print(f"warning: no data for {', '.join(missing)}")
    else:
        schemes = sorted(stats.items(),
                         key=lambda kv: (kv[1].get("encrypt")
                                         or kv[1].get("decrypt"))[0])
        if args.limit:
            schemes = schemes[: args.limit]
    if not schemes:
        raise SystemExit("no schemes matched")

    fig, ax = plt.subplots(figsize=(10.3, 0.55 * len(schemes) + 1.6))
    enc_h = dec_h = 0.4
    enc_y, dec_y = 0.2, -0.2

    xex_index = 0
    yticks = []
    for i, (impl, ops) in enumerate(schemes):
        y = len(schemes) - 1 - i
        color = BASELINE_COLORS.get(impl)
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
        yticks.append((y, display_name(impl)))

    ax.set_yticks([y for y, _ in yticks])
    ax.set_yticklabels([s for _, s in yticks], fontweight="bold")
    ax.set_xlabel("Mean time (ns per 4 KiB sector) \u00b7 linear scale",
                  fontweight="bold")
    title = args.title or f"{args.volume // (1 << 20)} MiB in memory"
    ax.set_title(title, loc="left", fontweight="bold", fontsize=16)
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
             f"Whiskers: 95% Student t intervals for the mean "
             f"across {trials} trials.",
             fontsize=8, color="0.35")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(args.output, dpi=args.dpi)
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
