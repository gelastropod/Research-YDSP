# PC-SPAN ciphertext change map

This demo measures which ciphertext blocks change between two snapshots of a portfolio file in CME Group’s [PC-SPAN Standard Portfolio Data File Layout](https://cmegroupclientsite.atlassian.net/wiki/spaces/pubsub/pages/457083223/Standard%2BPortfolio%2BData%2BFile%2BLayout#Record-Type-3---Position-Record). It uses the LTR80 demo’s sector I/O and the project’s existing C implementations of AES-ECB-FDE, AES-XTS-FDE and XEXR-BLAKE3.

## Live demo in Ubuntu WSL

Download the ZIP and run the commands below from its download directory in the WSL terminal. The demo uses Python 3.10+, OpenSSL 3 and the bundled C and BLAKE3 sources. The `fonts-liberation` package supplies the fonts used by the figure.

```sh
sudo apt update
sudo apt install build-essential libssl-dev pkg-config python3-matplotlib fonts-liberation unzip
unzip PCSPAN_Live_Demo.zip
cd pcspan_snapshot_demo
python3 run_demo.py
```

The default run uses the bundled synthetic baseline and creates `results/`. It compiles the native executable, edits the .pos file, encrypts and verifies both snapshots and draws the figure. Use a fresh directory for a repeat run, for example `python3 run_demo.py --output results-2`. The bundled `reference/` contains a verified recording of the default run.

If WSL already has `fonts-liberation` installed and Matplotlib reports that it cannot find Liberation Sans or Liberation Mono, give this run a fresh font cache:

```sh
MPLCONFIGDIR="$(mktemp -d)" python3 run_demo.py
```

Use the same prefix with `plot_change_map.py` or a custom run if needed.

### Inspect the plaintext and ciphertext

```sh
ls -1 results/*.pos results/images/ results/hex/
cat results/diffs/portfolio.diff
cat results/diffs/ecb.diff
cat results/diffs/xts.diff
less results/diffs/xexr-blake3.diff
```

Press `q` to exit `less`. `portfolio.diff` shows the three edited fixed-width records. The ciphertext diffs show the full before and after 16-byte block values. The left column is the zero-based file byte offset in hexadecimal. `diffs/plaintext.diff` shows the corresponding complete plaintext block values.

In a VS Code window connected to WSL, these commands open the edited records side by side, compare the full XEXR ciphertext dumps and open the locally regenerated figure. Substitute `ecb` or `xts` for `xexr-blake3` to inspect either AES baseline.

```sh
code --diff results/portfolio_before.pos results/portfolio_after.pos
code --diff results/hex/xexr-blake3_before.hex results/hex/xexr-blake3_after.hex
python3 plot_change_map.py results
code -r results/pcspan_ciphertext_change_map.png
```

The replot command uses the saved ciphertext images. `hex/` contains all eight before/after dumps, including identical blocks, and `images/` contains their binary originals.

### Five native timings

The terminal shows five batch-mean encryption times in μs/sector and their arithmetic mean for each scheme and snapshot. By default, the C benchmark performs 256 untimed warm-up encryptions, then clocks five batches of 1,024 encryptions of the same 4 KiB sector. Each displayed trial value is the measured elapsed nanoseconds divided by 1,024 and by 1,000. This reduces sensitivity to the clock and scheduler interruptions during a single microsecond-scale call. `CLOCK_MONOTONIC` measures elapsed wall time. The timed interval excludes disk I/O, key setup, decryption, plotting and byte comparisons. `5/5` means the final ciphertext from each of the five timed batches matched the warm-up ciphertext byte for byte. The demo also verifies decryption for each exported sector and cross-checks the manual XTS implementation against OpenSSL.

`results/timings.csv` includes all measured sectors, each trial, the mean, the match count, the ciphertext SHA-256 digest, the number of encryptions per trial and the raw total elapsed nanoseconds for each batch. The build flags and repetition count are also recorded in `summary.json`.

#### Recommended WSL live run

Choose one allowed logical CPU for the whole run to reduce migration between guest CPUs. On WSL with CPU 0 available, use:

```sh
MPLCONFIGDIR="$(mktemp -d)" taskset -c 0 python3 run_demo.py --output results-stable
```

Use `taskset -pc $$` to list allowed CPU IDs. Pinning and batched timings can reduce variation, but WSL still shares physical CPU resources with Windows. All trials are retained in the mean. To reproduce the original single-encryption measurement with one untimed warm-up, use:

```sh
MPLCONFIGDIR="$(mktemp -d)" python3 run_demo.py --repetitions 1 --output results-single
```

#### Optional optimized native build

The standard build uses `-O2` as in the original demo. With GCC on WSL, `--native-build` uses `-O2 -march=native -flto` across the entire executable, including all three schemes and their shared code. This lets GCC target the local processor and perform link-time optimization while keeping the vendored C encryption and BLAKE3 source files identical.

```sh
MPLCONFIGDIR="$(mktemp -d)" taskset -c 0 python3 run_demo.py \
  --native-build --output results-native
```

In a controlled local comparison (GCC 14.2, OpenSSL 3.5.10, AMD EPYC 9V74, one eligible CPU), median elapsed times over 27 batch trials of 1,024 operations per scheme were:

| Scheme | Standard `-O2` (μs/sector) | Native build (μs/sector) |
| --- | ---: | ---: |
| AES-ECB-FDE | 4.569 | 4.283 |
| AES-XTS-FDE | 5.361 | 4.576 |
| XEXR-BLAKE3 | 44.313 | 34.001 |

These are local comparison measurements, with the scheme order rotated between trials and the build order alternated across three rounds of nine trials. The raw sample values and C comparison harness are in `reference/compiler_comparison.csv` and `reference/compiler_comparison.c`. Absolute times and speedups vary with the hardware and compiler. The native build was independently checked against all six original ciphertext images using the demo's default fixture.

#### Compare the two report benchmarks

| Measurement | AES-XTS-FDE | XEXR-BLAKE3 | XEXR / XTS time |
| --- | ---: | ---: | ---: |
| Report's 32 MiB in-memory encryption, one worker | 4.94 μs/sector | 28.25 μs/sector | 5.72× |
| Report's 1 GiB external SSD encryption pass | 12.427958 s | 18.352155 s | 1.48× |
| Read and write time within those SSD passes | 5.69 s | 5.82 s | |

The demo clocks repeated encryption of one preloaded sector, so its closest comparison is the 32 MiB in-memory test. XTS advances its tweak with a multiplication in GF(2¹²⁸). XEXR evaluates a keyed BLAKE3 mask for each of the 256 blocks and feeds the previous ciphertext block into that evaluation. The SSD passes also timed batched reads and writes and enabled component profiling inside the cryptographic routines. The final CSV samples were taken before `fsync()`. The nearly equal time spent in `pread()` and `pwrite()` adds a common cost to both passes and narrows the elapsed-time ratio. The exact ratio also depends on the workload, host and measurement boundaries.

The archived SSD values come from the final samples in `results/drive_encrypt_xts.csv` and `results/drive_encrypt_xex-blake3.csv` in the project's `latest-results.zip`.

For a live presentation, say: “This table measures one sector already in memory. Our 32 MiB memory benchmark measured the same kind of computation and found a 5.72× time ratio. The 1.48× figure is for the full 1 GiB SSD encryption pass, which also included reads and writes. The five live trials show how much a short measurement can vary.” `5/5` measures ciphertext agreement across trials. The time columns show the measured spread.

#### Measure fresh worker setup and first encryption

```sh
MPLCONFIGDIR="$(mktemp -d)" python3 run_demo.py --setup-timing --output results-setup
```

This adds a second table and `results-setup/timings_with_setup.csv`. Each of those five trials per mode and snapshot clocks a new `fde_worker_new()` call and its first 4 KiB encryption. Worker creation uses the same preset keys and shared context-setup routine for every mode. The input is already in RAM and the process is already running. Worker destruction and ciphertext checks occur after the timer stops. Every trial must produce the same ciphertext as the reused-worker trials. This measures the cost of creating a worker to encrypt one sector. In bulk processing, the worker is reused across sectors.

| C source | Role |
| --- | --- |
| `src/benchmark.c` | Native five-trial sector timer and byte-for-byte trial comparison |
| `src/encrypt_snapshot.c` | Reads padded snapshots, writes ciphertext, checks decryption and cross-checks XTS against OpenSSL |
| `vendor/src/fde.c` | Project encryption and decryption routines for ECB, XTS and XEXR |
| `vendor/third_party/blake3/` | Bundled BLAKE3 C source and license |

## Run your own snapshot pair

To apply one quantity to multiple records, list their zero-based Type 3 indices after `--records` and give the shared decimal value with `--quantity`. The default field is `long`, and the writer serializes quantities into eight characters. Header and portfolio lines do not count toward Type 3 numbering. This command sets records 3, 4, 5 and 6 in the bundled fixture to `05555555`:

```sh
MPLCONFIGDIR="$(mktemp -d)" python3 run_demo.py --records 3 4 5 6 \
  --quantity 05555555 --output results-custom
cat results-custom/diffs/portfolio.diff
```

Add `--before YOURFILE.pos` to start from your own fixed-width ASCII Standard Layout file. Use repeated `--edit` flags to give each record a different quantity.

```sh
python3 run_demo.py --before YOURFILE.pos --field long \
  --edit 2=1500 --edit 8=2000 --output my-trial
```

Use `--field long` for the gross long field in an omnibus or gross-margined portfolio. Use `--field net` for the net position in an ordinary non-omnibus account. Use `--field short` for the gross short field. The input file supplies the account and contract records.

To compare an existing pair, supply `--before` and `--after`. The selected field must contain the only byte differences. For a multi-sector file, the program encrypts the entire file and plots the first sector with a changed quantity by default. Use `--sector N` to plot another edited sector.

```sh
python3 run_demo.py --before BEFORE.pos --after AFTER.pos \
  --field long --sector 0 --output paired-trial
```

## Method and observed result

The bundled trial uses a synthetic portfolio with 18 Type 3 futures position records across nine omnibus accounts, with two contracts per account. We retain the file header, portfolio records, Type 3 lines and CRLF terminators as serialized. Each 3,973-byte snapshot is followed by 123 zero bytes in the disk image, making one 4 KiB sector of 256 AES blocks. We set Total Long Positions at character columns 64–71 to `09999999` in Type 3 records 2, 8 and 15. The field fits within one physical block in record 2 and crosses a block boundary in records 8 and 15. The edited snapshot is byte-for-byte identical to the previously validated 3,973-byte project fixture.

The byte lengths, including CRLF, are 31 for the Type 1 header, 116 for each Type 2 portfolio record and 161 for each Type 3 position record. Each account occupies `116 + 2 × 161 = 438` bytes. The long field begins 63 bytes into a Type 3 record, so the first byte of the field in zero-based record `i` lies at offset `210 + 161i + 116 floor(i/2)`. Each 16-byte block begins at an offset divisible by 16. An eight-byte field crosses a block boundary when its first byte has a remainder of at least 9 modulo 16.

| Type 3 record | Record start | Long field byte range | Field start mod 16 | Blocks containing changed bytes |
| ---: | ---: | ---: | ---: | --- |
| 2 | 585 | 648–655 | 8 | 40 |
| 8 | 1,899 | 1,962–1,969 | 10 | 122–123 |
| 15 | 3,374 | 3,437–3,444 | 13 | 214–215 |

Record 2 ends its field exactly at the last byte of block 40. Records 8 and 15 cross their respective next-block starts at offsets 1,968 and 3,440, and the changed digits occur on both sides. The account stride shifts the field alignment by `438 mod 16 = 6` bytes for the same position within successive accounts. The second Type 3 record starts `161 mod 16 = 1` byte later within a block than the first, modulo 16. The file length of `31 + 9 × 438 = 3,973` bytes determines the end padding. The cumulative lengths of preceding records determine each field's alignment.

The same test keys, sector number and block indices are used for both snapshots within each scheme. The six exported sectors pass byte-for-byte decryption checks over the whole sector, including padding. Both AES-XTS snapshots also match OpenSSL’s AES-XTS output.

| Scheme | Ciphertext blocks changed in sector 0 |
| --- | --- |
| AES-ECB-FDE | 40, 122, 123, 214, 215 |
| AES-XTS-FDE | 40, 122, 123, 214, 215 |
| XEXR-BLAKE3 | 40–255 inclusive |

An observer who knows the disk offsets of the position fields can identify all three modified position records from ECB or XTS block equality. XEXR-BLAKE3 still reveals the first changed block in the sector. Subsequently, 211 blocks whose plaintext stayed identical also changed in ciphertext. This continuous suffix prevents the change map alone from isolating the edits to records 8 and 15.

**Figure caption.** *Ciphertext change map for two PC-SPAN portfolio snapshots.* Red cells mark a difference between the full 16-byte ciphertext blocks. Cell text gives the first four hexadecimal characters of the edited snapshot’s ciphertext. The left panel displays XTS ciphertext and uses the change mask shared by ECB and XTS. Triangles mark the three positions edited in the experiment. Block and record indices start at zero. Each record row shows five nearby physical sector blocks.

## Outputs and source provenance

- `portfolio_before.pos` and `portfolio_after.pos` contain the two unpadded file snapshots.
- `images/` contains the padded plaintexts and both ciphertext disk images for all three modes.
- `hex/` contains complete 16-byte blocks from those images, and `diffs/` contains the before/after comparisons.
- `timings.csv` contains each sector's native timings and ciphertext digests.
- `block_vectors.csv` gives complete before and after 16-byte values and change flags for every block and mode.
- `summary.json` records quantities, exact byte offsets, sector-local change indices, padded plaintext SHA-256 hashes and verification status.
- `pcspan_ciphertext_change_map.png` contains the 300 dpi figure.

`src/disk.c` and `src/raw.c` come from the supplied LTR80 demo. `vendor/` contains the FDE and BLAKE3 sources from the project’s native-validation bundle. The demo builds the vendored source by default. Set `FDE_DIR` to use a compatible local `fde-drive-0` checkout. [BLAKE3 upstream source and licensing](https://github.com/BLAKE3-team/BLAKE3#license).
