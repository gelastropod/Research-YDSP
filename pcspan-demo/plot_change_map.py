"""Render five-block windows from the measured ciphertext snapshots."""

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyBboxPatch


BLOCKS_PER_SECTOR = 256
CELL_COUNT = 5
INK = "#172431"
MUTED = "#566575"
CRIMSON = "#dc143c"
SILVER = "#e8e8e8"
FONT_FAMILY = "Liberation Sans"
CELL_FONT = "Liberation Mono"


def display_rows(sector, records, field, edits):
    first_byte = sector * BLOCKS_PER_SECTOR * 16
    end_byte = first_byte + BLOCKS_PER_SECTOR * 16
    edited = {
        edit["record"] for edit in edits
        if any(first_byte <= offset < end_byte for offset in edit["file_byte_offsets_changed"])
    }
    selected = edited | {index + 1 for index in edited} | {min(edited) - 1}
    visible = [record for record in records if record.index in selected and record.sector_blocks(field, sector)]
    rows = []
    for record in visible:
        if rows and record.index > previous + 1:
            rows.append(None)
        blocks = record.sector_blocks(field, sector)
        start = min(max(blocks[0] - 2, 0), BLOCKS_PER_SECTOR - CELL_COUNT)
        rows.append((str(record.index), range(start, start + CELL_COUNT), record.index in edited))
        previous = record.index
    if rows[-1][1].stop < BLOCKS_PER_SECTOR:
        if rows[-1][1].stop < BLOCKS_PER_SECTOR - CELL_COUNT:
            rows.append(None)
        rows.append(("End", range(BLOCKS_PER_SECTOR - CELL_COUNT, BLOCKS_PER_SECTOR), False))
    return rows


def draw_panel(ax, title, rows, ciphertext, changed):
    ax.set_axis_off()
    ax.set_xlim(0, 6.18)
    xs = [1.45 + 1.01 * cell for cell in range(CELL_COUNT)]
    ax.text(3.16, 0, title, ha="center", va="center", color=INK, fontsize=14, weight="bold")
    ax.text(0.87, 0.67, "Record", ha="right", va="center", color=MUTED, fontsize=8.3, weight="bold")
    ax.text(3.47, 0.67, "Blocks", ha="center", va="center", color=MUTED, fontsize=8.3, weight="bold")
    y = 1.20
    for row in rows:
        if row is None:
            ax.plot([xs[2]] * 3, [y - 0.207, y - 0.117, y - 0.027],
                    linestyle="none", marker=".", markersize=2.5, color=MUTED)
            y += 0.36
            continue
        label, indices, edited = row
        if edited:
            ax.plot(0.27, y, marker=">", markersize=4, color=CRIMSON)
        ax.text(0.82, y, label, ha="right", va="center", color=CRIMSON if edited else MUTED,
                fontsize=9.2, weight="bold" if edited else "normal")
        for x, block in zip(xs, indices):
            red = block in changed
            ax.add_patch(FancyBboxPatch(
                (x - 0.463, y - 0.293), 0.926, 0.586,
                boxstyle="round,pad=0,rounding_size=0.075",
                facecolor=CRIMSON if red else SILVER, edgecolor="none", linewidth=0,
            ))
            ax.text(x, y - 0.127, f"b{block:03d}", ha="center", va="center",
                    color="white" if red else MUTED, fontsize=7, family=CELL_FONT,
                    weight="bold" if red else "normal")
            ax.text(x, y + 0.095, ciphertext[block].hex()[:4], ha="center", va="center",
                    color="white" if red else INK, fontsize=10.6, weight="bold",
                    family=CELL_FONT)
        y += 0.685
    ax.set_ylim(y - 0.26, -0.32)


def plot_change_map(path, sector, records, field, edits, blocks, changes):
    for family in (FONT_FAMILY, CELL_FONT):
        try:
            font_manager.findfont(family, fallback_to_default=False)
        except ValueError as error:
            raise ValueError(
                f"Matplotlib could not find {family}. Install fonts-liberation on Ubuntu/WSL. "
                'If it is already installed, rerun with MPLCONFIGDIR="$(mktemp -d)" before python3.'
            ) from error
    rows = display_rows(sector, records, field, edits)
    count = sum(row is not None for row in rows)
    gaps = len(rows) - count
    start = sector * BLOCKS_PER_SECTOR
    end = start + BLOCKS_PER_SECTOR
    with plt.rc_context({"font.family": FONT_FAMILY}):
        fig, axes = plt.subplots(1, 2, figsize=(8.65, 1.12 + count * 0.462 + gaps * 0.24))
        for ax, title, mode in zip(axes, ("ECB / XTS", "XEXR-BLAKE3"), ("xts", "xexr-blake3")):
            draw_panel(ax, title, rows, blocks[mode, "after"][start:end], set(changes[mode]))
        fig.subplots_adjust(left=0.025, right=0.985, top=0.975, bottom=0.032, wspace=0.073)
        fig.savefig(path, dpi=300, facecolor="white")
        plt.close(fig)


def replot(results):
    """Regenerate the figure from the saved native ciphertext images."""
    import json

    from run_demo import FIELDS, positions, read_blocks

    summary = json.loads((results / "summary.json").read_text(encoding="ascii"))
    records = positions((results / "portfolio_before.pos").read_bytes())
    sector = summary["figure_sector"]
    start = sector * BLOCKS_PER_SECTOR
    end = start + BLOCKS_PER_SECTOR
    blocks = {}
    changes = {}
    for mode in ("xts", "xexr-blake3"):
        for snapshot in ("before", "after"):
            image = results / "images" / f"{mode}_{snapshot}.img"
            blocks[mode, snapshot] = read_blocks(image.read_bytes())
        before, after = (blocks[mode, snapshot][start:end] for snapshot in ("before", "after"))
        if len(before) != BLOCKS_PER_SECTOR or len(after) != BLOCKS_PER_SECTOR:
            raise ValueError(f"Ciphertext images are too short for sector {sector}.")
        changes[mode] = [index for index, pair in enumerate(zip(before, after)) if pair[0] != pair[1]]

    path = results / "pcspan_ciphertext_change_map.png"
    plot_change_map(path, sector, records, FIELDS[summary["field"]], summary["edits"], blocks, changes)
    return path


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=replot.__doc__)
    parser.add_argument("results", type=Path, help="Directory created by run_demo.py.")
    args = parser.parse_args()
    try:
        print(f"Wrote {replot(args.results)}")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")
