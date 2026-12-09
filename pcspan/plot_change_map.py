"""Render five-block windows from the measured ciphertext snapshots."""

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch


BLOCKS_PER_SECTOR = 256
CELL_COUNT = 5
INK = "#172431"
MUTED = "#566575"
RED = "#992e27"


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
    ax.text(3.47, 0.67, "Sector blocks", ha="center", va="center", color=MUTED, fontsize=8.3, weight="bold")
    y = 1.20
    for row in rows:
        if row is None:
            for x in xs:
                ax.text(x, y - 0.12, "⋮", ha="center", va="center", color=MUTED, fontsize=10)
            y += 0.36
            continue
        label, indices, edited = row
        if edited:
            ax.plot(0.27, y, marker=">", markersize=4, color=RED)
        ax.text(0.82, y, label, ha="right", va="center", color=RED if edited else MUTED,
                fontsize=9.2, weight="bold" if edited else "normal")
        for x, block in zip(xs, indices):
            red = block in changed
            fill = "#fbe8e5" if red else "#f7f9fb"
            edge = "#cb655d" if red else "#dbe3eb"
            ax.add_patch(FancyBboxPatch(
                (x - 0.441, y - 0.274), 0.882, 0.548,
                boxstyle="round,pad=0.023,rounding_size=0.067", linewidth=0.9,
                facecolor=fill, edgecolor=edge,
            ))
            ax.text(x, y - 0.122, f"b{block}", ha="center", va="center",
                    color=RED if red else MUTED, fontsize=6.5)
            ax.text(x, y + 0.092, ciphertext[block].hex()[:4], ha="center", va="center",
                    color=RED if red else INK, family="DejaVu Sans Mono", fontsize=9.7,
                    weight="bold" if red else "normal")
        y += 0.685
    ax.set_ylim(y - 0.26, -0.32)


def plot_change_map(path, sector, records, field, edits, blocks, changes):
    rows = display_rows(sector, records, field, edits)
    count = sum(row is not None for row in rows)
    gaps = len(rows) - count
    fig, axes = plt.subplots(1, 2, figsize=(8.65, 1.12 + count * 0.462 + gaps * 0.24))
    start = sector * BLOCKS_PER_SECTOR
    end = start + BLOCKS_PER_SECTOR
    for ax, title, mode in zip(axes, ("ECB / XTS", "XEXR-BLAKE3"), ("xts", "xexr-blake3")):
        draw_panel(ax, title, rows, blocks[mode, "after"][start:end], set(changes[mode]))
    fig.subplots_adjust(left=0.025, right=0.985, top=0.975, bottom=0.032, wspace=0.073)
    fig.savefig(path, dpi=300, facecolor="white")
    plt.close(fig)
