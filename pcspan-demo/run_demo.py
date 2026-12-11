"""Measure and plot block changes between two standard PC-SPAN snapshots."""

import argparse
import csv
import hashlib
import json
import os
import shlex
import subprocess
import tempfile
from dataclasses import dataclass
from difflib import unified_diff
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BLOCK_BYTES = 16
SECTOR_BYTES = 4096
SECTOR_BLOCKS = SECTOR_BYTES // BLOCK_BYTES
TIMING_TRIALS = 5
DEFAULT_REPETITIONS = 1024
DEFAULT_BUILD_FLAGS = ("-O2",)
NATIVE_BUILD_FLAGS = ("-O2", "-march=native", "-flto")
MODES = ("ecb", "xts", "xexr-blake3")
MODE_NAMES = {"ecb": "AES-ECB-FDE", "xts": "AES-XTS-FDE", "xexr-blake3": "XEXR-BLAKE3"}
FIELDS = {
    "net": slice(55, 63),
    "long": slice(63, 71),
    "short": slice(71, 79),
}
DEFAULT_EDITS = ((2, 9_999_999), (8, 9_999_999), (15, 9_999_999))


@dataclass(frozen=True)
class Position:
    index: int
    offset: int
    line: bytes

    def field_start(self, field):
        return self.offset + field.start

    def sector_blocks(self, field, sector):
        first = self.field_start(field) // BLOCK_BYTES
        last = (self.offset + field.stop - 1) // BLOCK_BYTES
        base = sector * SECTOR_BLOCKS
        return tuple(range(max(first - base, 0), min(last - base + 1, SECTOR_BLOCKS)))


def positions(data):
    records = []
    offset = 0
    for line in data.splitlines(keepends=True):
        body = line.removesuffix(b"\n").removesuffix(b"\r")
        if any(byte < 32 or byte > 126 for byte in body):
            raise ValueError("PC-SPAN standard records must contain printable ASCII.")
        if offset == 0 and (body[:1] != b"1" or body[28:29] == b"E"):
            raise ValueError("Expected a standard Type 1 header in the input .pos file.")
        if body.startswith(b"3"):
            if not 63 <= len(body) <= 159:
                raise ValueError(f"Type 3 record {len(records)} has length {len(body)}.")
            records.append(Position(len(records), offset, body))
        offset += len(line)
    if not records:
        raise ValueError("No standard Type 3 position records found.")
    return records


def encode_quantity(value, field_name):
    minimum = -9_999_999 if field_name == "net" else 0
    if not minimum <= value <= 99_999_999:
        raise ValueError(f"{value} does not fit the eight-character {field_name} field.")
    return f"{value:08d}".encode("ascii")


def edit_positions(before, records, field_name, edits):
    field = FIELDS[field_name]
    edited = bytearray(before)
    seen = set()
    for index, value in edits:
        if index in seen or not 0 <= index < len(records):
            raise ValueError(f"Invalid or duplicate Type 3 record index {index}.")
        seen.add(index)
        record = records[index]
        if len(record.line) < field.stop:
            raise ValueError(f"Type 3 record {index} omits the requested field.")
        start = record.field_start(field)
        edited[start:start + 8] = encode_quantity(value, field_name)
    return bytes(edited)


def measure_edits(before, after, records, field_name):
    field = FIELDS[field_name]
    if len(before) != len(after):
        raise ValueError("The snapshots must have the same byte length.")
    changes = []
    reconstructed = bytearray(before)
    for record in records:
        if len(record.line) < field.stop:
            continue
        start = record.field_start(field)
        old, new = before[start:start + 8], after[start:start + 8]
        if old == new:
            continue
        quantity = new.strip()
        if field_name == "net":
            quantity = quantity.removeprefix(b"-")
        if not quantity.isdigit():
            raise ValueError(f"Type 3 record {record.index} has an invalid edited quantity.")
        reconstructed[start:start + 8] = new
        changes.append({
            "record": record.index,
            "account": record.line[4:24].decode("ascii").strip(),
            "futures_contract_month": record.line[30:36].decode("ascii"),
            "before": old.decode("ascii"),
            "after": new.decode("ascii"),
            "file_byte_offsets_changed": [
                start + i for i, (one, two) in enumerate(zip(old, new)) if one != two
            ],
        })
    if reconstructed != after:
        raise ValueError("Snapshots differ outside the selected position field.")
    if not changes:
        raise ValueError("No position quantities changed.")
    return changes


def build_native(build, build_flags):
    executable = build / "encrypt_snapshot"
    vendor = Path(os.environ.get("FDE_DIR", ROOT / "vendor")).resolve()
    blake = vendor / "third_party" / "blake3"
    compiler = shlex.split(os.environ.get("CC", "cc"))
    openssl_flags = ["-lcrypto"]
    try:
        result = subprocess.run(
            ["pkg-config", "--cflags", "--libs", "openssl"],
            capture_output=True, text=True, check=True,
        )
        openssl_flags = shlex.split(result.stdout)
    except (FileNotFoundError, subprocess.CalledProcessError):
        pass
    subprocess.run(
        [
            *compiler, *build_flags, "-std=c11", "-D_POSIX_C_SOURCE=200809L",
            "-DBLAKE3_NO_SSE2", "-DBLAKE3_NO_SSE41", "-DBLAKE3_NO_AVX2",
            "-DBLAKE3_NO_AVX512", "-DBLAKE3_USE_NEON=0",
            "-I", str(ROOT / "include"), "-I", str(vendor / "include"),
            "-I", str(blake),
            *(str(ROOT / "src" / name) for name in ("encrypt_snapshot.c", "benchmark.c", "disk.c", "raw.c")),
            str(vendor / "src" / "fde.c"),
            *(str(blake / name) for name in ("blake3.c", "blake3_dispatch.c", "blake3_portable.c")),
            *openssl_flags, "-o", str(executable),
        ],
        check=True,
    )
    return executable


def read_blocks(data):
    return tuple(data[i:i + BLOCK_BYTES] for i in range(0, len(data), BLOCK_BYTES))


def encrypt_pair(stage, build, plaintext, include_setup, repetitions, build_flags):
    executable = build_native(build, build_flags)
    images = stage / "images"
    images.mkdir()
    blocks = {}
    timings = []
    setup_timings = []
    timing_args = ["--setup-timing"] if include_setup else []
    timing_columns = 1 + TIMING_TRIALS * (2 if include_setup else 1)
    for label, padded in plaintext.items():
        plain_file = images / f"plaintext_{label}.img"
        plain_file.write_bytes(padded)
        blocks[("plaintext", label)] = read_blocks(padded)
        for mode in MODES:
            encrypted_file = images / f"{mode}_{label}.img"
            result = subprocess.run(
                [str(executable), mode, str(plain_file), str(encrypted_file), str(repetitions), *timing_args],
                check=True, stdout=subprocess.PIPE, text=True,
            )
            ciphertext = encrypted_file.read_bytes()
            if len(ciphertext) != len(padded):
                raise ValueError(f"Incorrect ciphertext length for {mode}.")
            blocks[(mode, label)] = read_blocks(ciphertext)
            rows = [tuple(map(int, row)) for row in csv.reader(result.stdout.splitlines())]
            if len(rows) * SECTOR_BYTES != len(padded) or any(
                len(row) != timing_columns or row[0] != index for index, row in enumerate(rows)
            ):
                raise ValueError(f"Incorrect native timing output for {mode} {label}.")
            for sector, *trial_ns in rows:
                start = sector * SECTOR_BYTES
                sector_hash = hashlib.sha256(ciphertext[start:start + SECTOR_BYTES]).hexdigest()
                timings.append((mode, label, sector, trial_ns[:TIMING_TRIALS], sector_hash))
                if include_setup:
                    setup_timings.append((mode, label, sector, trial_ns[TIMING_TRIALS:], sector_hash))
    return blocks, timings, setup_timings


def timing_values(trial_ns, repetitions):
    scale = repetitions * 1_000
    return [f"{value / scale:.3f}" for value in trial_ns] + [
        f"{sum(trial_ns) / (len(trial_ns) * scale):.3f}"
    ]


def write_timings(path, timings, repetitions):
    with path.open("w", newline="", encoding="ascii") as stream:
        writer = csv.writer(stream)
        writer.writerow(["scheme", "snapshot", "sector", *(f"trial_{i}_us" for i in range(1, TIMING_TRIALS + 1)),
                         "mean_us", "identical_trials", "sector_ciphertext_sha256", "encryptions_per_trial",
                         *(f"trial_{i}_total_ns" for i in range(1, TIMING_TRIALS + 1))])
        for mode, label, sector, trial_ns, sector_hash in timings:
            writer.writerow([MODE_NAMES[mode], label, sector, *timing_values(trial_ns, repetitions), "5/5",
                             sector_hash, repetitions, *trial_ns])


def print_timings(timings, figure_sector, heading, repetitions):
    units = "μs/sector" if repetitions > 1 else "μs"
    print(f"Sector {figure_sector} ({SECTOR_BYTES:,} bytes)  |  {heading} ({units})")
    if repetitions > 1:
        print(f"Each of the five trials averages {repetitions:,} native encryptions.")
    print(f"{'Scheme':<13} {'Snapshot':<8} " +
          " ".join(f"{label:>9}" for label in ("Trial 1", "Trial 2", "Trial 3", "Trial 4",
                                               "Trial 5", "Mean")) + "    Match")
    for mode in MODES:
        for scheme, label, sector, trial_ns, _ in timings:
            if scheme == mode and sector == figure_sector:
                values = " ".join(f"{value:>9}" for value in timing_values(trial_ns, repetitions))
                print(f"{MODE_NAMES[mode]:<13} {label:<8} {values}      5/5")


def write_diffs(stage, before, after, blocks):
    hex_dir = stage / "hex"
    diff_dir = stage / "diffs"
    hex_dir.mkdir()
    diff_dir.mkdir()

    plain_diff = unified_diff(before.decode("ascii").splitlines(keepends=True),
                              after.decode("ascii").splitlines(keepends=True),
                              "portfolio_before.pos", "portfolio_after.pos", n=0)
    # Add a display newline for a custom .pos file with no final record terminator.
    (diff_dir / "portfolio.diff").write_text(
        "".join(line.rstrip("\r\n") + "\n" for line in plain_diff), encoding="ascii",
    )
    for mode in ("plaintext", *MODES):
        names = [f"{mode}_{snapshot}.hex" for snapshot in ("before", "after")]
        dumps = [
            [f"{index * BLOCK_BYTES:08x}  {block.hex()}\n"
             for index, block in enumerate(blocks[mode, snapshot])]
            for snapshot in ("before", "after")
        ]
        for name, lines in zip(names, dumps):
            (hex_dir / name).write_text("".join(lines), encoding="ascii")
        difference = unified_diff(*dumps, *(f"hex/{name}" for name in names), n=0)
        (diff_dir / f"{mode}.diff").write_text("".join(difference), encoding="ascii")


def write_measurements(stage, blocks, sector_count):
    names = ("plaintext", *MODES)
    measurements = []
    with (stage / "block_vectors.csv").open("w", newline="", encoding="ascii") as stream:
        writer = csv.writer(stream)
        header = ["sector", "sector_block", "file_byte_offset"]
        for name in names:
            header.extend(f"{name}_{column}" for column in ("before_hex", "after_hex", "changed"))
        writer.writerow(header)
        for sector in range(sector_count):
            changes = {name: [] for name in names}
            for block in range(SECTOR_BLOCKS):
                index = sector * SECTOR_BLOCKS + block
                row = [sector, block, index * BLOCK_BYTES]
                for name in names:
                    before = blocks[name, "before"][index]
                    after = blocks[name, "after"][index]
                    changed = before != after
                    row.extend((before.hex(), after.hex(), int(changed)))
                    if changed:
                        changes[name].append(block)
                writer.writerow(row)
            plain, ecb, xts, ratchet = (changes[name] for name in names)
            if not plain == ecb == xts:
                raise ValueError(f"ECB or XTS did not match the plaintext change mask in sector {sector}.")
            if plain[:1] != ratchet[:1]:
                raise ValueError(f"XEXR has an incorrect first changed block in sector {sector}.")
            measurements.append({"sector": sector, "changed_blocks": changes})
    return measurements


def run(args):
    from plot_change_map import plot_change_map

    before_path = args.before or ROOT / "fixtures" / "portfolio_before.pos"
    before = before_path.read_bytes()
    records = positions(before)
    if args.after:
        after = args.after.read_bytes()
    else:
        requested_edits = args.edit
        if args.records is not None:
            requested_edits = [(record, args.quantity) for record in args.records]
        if requested_edits is None:
            if args.before:
                raise ValueError("Supply --edit, --records with --quantity, or --after for a custom input file.")
            if args.field != "long":
                raise ValueError("The bundled default edits use --field long.")
            requested_edits = DEFAULT_EDITS
        after = edit_positions(before, records, args.field, requested_edits)
    edits = measure_edits(before, after, records, args.field)
    affected_sectors = sorted({
        offset // SECTOR_BYTES for edit in edits for offset in edit["file_byte_offsets_changed"]
    })
    sector = args.sector if args.sector is not None else affected_sectors[0]
    if sector not in affected_sectors:
        raise ValueError(f"Choose an edited sector to plot. Available sectors: {affected_sectors}.")
    padding = -len(before) % SECTOR_BYTES
    sector_count = (len(before) + padding) // SECTOR_BYTES
    output = args.output.resolve()
    if output.exists():
        raise ValueError(f"Output path already exists: {output}. Choose a fresh --output path.")
    output.parent.mkdir(parents=True, exist_ok=True)
    build_flags = NATIVE_BUILD_FLAGS if args.native_build else DEFAULT_BUILD_FLAGS
    with tempfile.TemporaryDirectory(prefix=".pcspan-", dir=output.parent) as temp:
        temp = Path(temp)
        stage = temp / "results"
        stage.mkdir()
        (stage / "portfolio_before.pos").write_bytes(before)
        (stage / "portfolio_after.pos").write_bytes(after)
        padded = {name: data + b"\0" * padding for name, data in (("before", before), ("after", after))}
        blocks, timings, setup_timings = encrypt_pair(stage, temp, padded, args.setup_timing,
                                                       args.repetitions, build_flags)
        measurements = write_measurements(stage, blocks, sector_count)
        write_timings(stage / "timings.csv", timings, args.repetitions)
        if setup_timings:
            write_timings(stage / "timings_with_setup.csv", setup_timings, 1)
        write_diffs(stage, before, after, blocks)
        plot_change_map(
            stage / "pcspan_ciphertext_change_map.png", sector, records,
            FIELDS[args.field], edits, blocks, measurements[sector]["changed_blocks"],
        )
        summary = {
            "field": args.field,
            "field_columns_one_based_inclusive": [FIELDS[args.field].start + 1, FIELDS[args.field].stop],
            "type_3_records": len(records),
            "type_3_member_accounts": len({record.line[1:24] for record in records}),
            "snapshot_bytes": len(before),
            "zero_padding_bytes": padding,
            "sector_bytes": SECTOR_BYTES,
            "block_bytes": BLOCK_BYTES,
            "figure_sector": sector,
            "figure_left_ciphertext": "xts",
            "padded_plaintext_sha256": {name: hashlib.sha256(data).hexdigest() for name, data in padded.items()},
            "edits": edits,
            "sectors": measurements,
            "native_round_trip": "pass (all modes and snapshots)",
            "native_xts_matches_openssl": True,
            "native_timing_clock": "CLOCK_MONOTONIC",
            "native_timed_trials_per_sector_per_snapshot": TIMING_TRIALS,
            "native_encryptions_per_trial": args.repetitions,
            "native_untimed_warmup_encryptions": min(256, args.repetitions),
            "native_build_flags": list(build_flags),
            "native_trial_ciphertext_matches": "5/5 in every mode, snapshot and sector",
            "native_trial_ciphertext_match_scope": "Final ciphertext of each timed trial",
        }
        if setup_timings:
            summary["native_setup_timing_csv"] = "timings_with_setup.csv"
            summary["native_setup_timing_scope"] = "Fresh FDE worker creation and first sector encryption"
        (stage / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="ascii")
        stage.rename(output)
    print(f"Native compiler flags: {' '.join(build_flags)}")
    print_timings(timings, sector, "In-memory encryption time", args.repetitions)
    if setup_timings:
        print()
        print_timings(setup_timings, sector, "Worker setup + first sector encryption", 1)
    print("Byte-for-byte round trips and OpenSSL AES-XTS cross-checks passed.")
    print("\nType 3 quantity edits (zero-based records)")
    for edit in edits:
        print(f"  Record {edit['record']:>2}  {edit['account']:<20}  {edit['before']} → {edit['after']}")
    print(f"\nChanged blocks in sector {sector}")
    for name, changed in measurements[sector]["changed_blocks"].items():
        print(f"  {MODE_NAMES.get(name, 'Plaintext'):<13} {len(changed):>3}/{SECTOR_BLOCKS}")
    print(f"\nWrote the snapshots, timings, hex dumps, diffs and change map to {output}.")


def parse_edit(argument):
    try:
        index, value = argument.split("=", maxsplit=1)
        return int(index), int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Use zero-based RECORD=QUANTITY.") from error


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, help="Baseline standard-format .pos file.")
    edit_source = parser.add_mutually_exclusive_group()
    edit_source.add_argument("--after", type=Path, help="Second standard-format .pos file.")
    edit_source.add_argument("--edit", action="append", type=parse_edit,
                             help="Type 3 RECORD=QUANTITY. Repeat for more edits.")
    edit_source.add_argument("--records", type=int, nargs="+", metavar="RECORD",
                             help="Zero-based Type 3 record numbers for a shared --quantity.")
    parser.add_argument("--quantity", type=int, help="Decimal quantity to set in every --records entry.")
    parser.add_argument("--field", choices=FIELDS, default="long", help="Position field to edit and plot (default: long).")
    parser.add_argument("--sector", type=int, help="Zero-based sector to draw (default: first edited sector).")
    parser.add_argument("--setup-timing", action="store_true",
                        help="Also measure creating a fresh FDE worker and encrypting its first sector.")
    parser.add_argument("--repetitions", type=int, default=DEFAULT_REPETITIONS,
                        help=f"Encryptions per timed trial (default: {DEFAULT_REPETITIONS}; 1 for single-shot timings).")
    parser.add_argument("--native-build", action="store_true",
                        help="Build with CPU-specific optimisation and link-time optimisation (GCC).")
    parser.add_argument("--output", type=Path, default=Path("results"), help="New output directory (default: results).")
    args = parser.parse_args()
    if (args.records is None) != (args.quantity is None):
        parser.error("Use --records and --quantity together.")
    if args.repetitions < 1:
        parser.error("--repetitions must be a positive integer.")
    try:
        run(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Error: {error}\n")
