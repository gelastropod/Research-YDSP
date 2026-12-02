import argparse
import colorsys

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import pandas as pd

"""
Usage:
    python plot_thread_linear.py [csv] [-o OUT] [--limit N] [--schemes a,b,c]

Horizontal nested bars of encryption speedup relative to one thread,
per implementation: light tint = 2 threads, hatched = 4 threads,
solid dark = 8 threads; dashed line at 1x — matching
figures/thread-scaling.png with a linear axis.

Reads results/parallel_scaling.csv by default.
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

THREAD_LEVELS = [2, 4, 8]


def lighten(hex_color, f):
    """Blend a hex color toward white by fraction f."""
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb(h, l + (1 - l) * f, s)
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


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
    p.add_argument("csv", nargs="?", default="results/parallel_scaling.csv",
                   help="scaling CSV (default: results/parallel_scaling.csv)")
    p.add_argument("-o", "--output", default="figures/thread-linear.png")
    p.add_argument("--volume", type=int, default=67108864,
                   help="volume_bytes row to plot (default: 64 MiB)")
    p.add_argument("--sector", type=int, default=4096,
                   help="sector_bytes row to plot (default: 4096)")
    p.add_argument("--limit", type=int, default=0,
                   help="plot only the first N schemes (0 = all)")
    p.add_argument("--schemes",
                   help="comma-separated implementation names to plot")
    p.add_argument("--title", default="Thread scaling in memory")
    p.add_argument("--dpi", type=int, default=150)
    args = p.parse_args()

    df = pd.read_csv(args.csv)
    df = df[(df["volume_bytes"] == args.volume)
            & (df["sector_bytes"] == args.sector)]
    if df.empty:
        raise SystemExit(f"no rows for volume={args.volume} "
                         f"sector={args.sector} in {args.csv}")

    # speed[impl][threads] = speedup ; base_ns[impl] = 1-thread mean_ns
    speed, base_ns = {}, {}
    for _, row in df.iterrows():
        impl, th = row["implementation"], int(row["threads"])
        speed.setdefault(impl, {})[th] = row["speedup"]
        if th == 1:
            base_ns[impl] = row["mean_ns"]

    if args.schemes:
        wanted = [s.strip() for s in args.schemes.split(",") if s.strip()]
        resolved = [(s, resolve(s, speed)) for s in wanted]
        impls = [impl for _, impl in resolved if impl]
        missing = [s for s, impl in resolved if impl is None]
        if missing:
            print(f"warning: no data for {', '.join(missing)}")
    else:
        impls = sorted(speed, key=lambda s: base_ns.get(s, float("inf")))
        if args.limit:
            impls = impls[: args.limit]
    if not impls:
        raise SystemExit("no schemes matched")

    trials = int(df["trials"].iloc[0])

    fig, ax = plt.subplots(figsize=(10.3, 0.62 * len(impls) + 1.8))
    # Three contiguous slices per row, equal thickness (like the paired
    # encrypt/decrypt bars): 2T light top, 4T hatched middle, 8T dark bottom.
    slice_h = 0.8 / 3
    y2, y4, y8 = slice_h, 0.0, -slice_h

    xex_index = 0
    yticks = []
    for i, impl in enumerate(impls):
        y = len(impls) - 1 - i
        base = BASELINE_COLORS.get(impl)
        if base is None:
            base = XEX_GREENS[xex_index % len(XEX_GREENS)]
            xex_index += 1
        s = speed[impl]
        ax.axhspan(y - 0.5, y + 0.5,
                   color="#eef5f7" if i % 2 == 0 else "white", zorder=0)
        if 2 in s:
            ax.barh(y + y2, s[2], height=slice_h, color=lighten(base, 0.55),
                    edgecolor=lighten(base, 0.55), lw=0, zorder=3)
        if 4 in s:
            ax.barh(y + y4, s[4], height=slice_h, color=base,
                    edgecolor="white", lw=0, hatch="//", zorder=3)
        if 8 in s:
            ax.barh(y + y8, s[8], height=slice_h, color=base,
                    edgecolor=base, lw=0, zorder=3)
            ax.text(s[8] + 0.08, y + y8,
                    f"{s[8]:.2f}\u00d7", va="center", ha="left",
                    fontweight="bold", fontsize=10)
        yticks.append((y, display_name(impl)))

    ax.axvline(1.0, color="0.25", ls="--", lw=1, zorder=5)

    ax.set_yticks([y for y, _ in yticks])
    ax.set_yticklabels([s for _, s in yticks], fontweight="bold")
    ax.set_xlabel("Encryption speedup relative to one thread",
                  fontweight="bold")
    ax.set_title(args.title, loc="left", fontweight="bold", fontsize=16)
    ax.set_xlim(left=0)
    ax.set_ylim(-0.5, len(impls) - 0.5)
    ax.grid(axis="x", alpha=0.3, zorder=0)
    ax.set_axisbelow(True)
    ax.xaxis.set_major_formatter(
        plt.FuncFormatter(lambda v, _: f"{v:.0f}\u00d7"))
    ax.legend(handles=[
        Line2D([0], [0], color="0.25", ls="--", lw=1, label="1 thread"),
        Patch(facecolor="0.75", label="2 threads"),
        Patch(facecolor="0.55", edgecolor="white", hatch="//",
              label="4 threads"),
        Patch(facecolor="0.3", label="8 threads")],
        loc="upper right", ncol=4, frameon=False,
        handlelength=1.6, columnspacing=1.2, fontsize=9)

    fig.text(0.01, 0.01,
             f"{args.volume // (1 << 20)} MiB per trial \u00b7 "
             f"{args.sector // 1024} KiB sectors \u00b7 "
             f"ratios of {trials}-trial means. "
             f"The CSV does not report trial variability.",
             fontsize=8, color="0.35")
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(args.output, dpi=args.dpi)
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
