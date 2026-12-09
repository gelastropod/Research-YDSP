# PC-SPAN ciphertext change map

This demo measures which ciphertext blocks change between two snapshots of a portfolio file in CME Group’s [PC-SPAN Standard Portfolio Data File Layout](https://cmegroupclientsite.atlassian.net/wiki/spaces/pubsub/pages/457083223/Standard%2BPortfolio%2BData%2BFile%2BLayout#Record-Type-3---Position-Record). It uses the LTR80 demo’s sector I/O and the project’s existing C implementations of AES-ECB-FDE, AES-XTS-FDE and XEXR-BLAKE3.

## Run

Use Python 3.10+, Matplotlib, a C compiler and OpenSSL 3 development headers. The commands were verified on Linux. Windows users can run them in WSL. If needed on Ubuntu, install the native dependencies with `sudo apt install build-essential libssl-dev pkg-config python3-venv`.

```sh
python3 -m pip install matplotlib
python3 run_demo.py
```

The default run uses the bundled synthetic baseline and creates `results/`. Use a fresh directory name with `--output` for another run. The bundled `reference/` contains the verified output from the default run.

To generate a second snapshot from your own fixed-width ASCII Standard Layout file, give zero-based Type 3 record numbers and new quantities. Header and portfolio lines do not count toward Type 3 numbering.

```sh
python3 run_demo.py --before YOURFILE.pos --field long \
  --edit 2=1500 --edit 8=2000 --output my-trial
```

Use `--field long` for the gross long field in an omnibus or gross-margined portfolio. Use `--field net` for the net position in an ordinary non-omnibus account. Use `--field short` for the gross short field. The input file supplies the account and contract records.

To compare an existing pair, supply `--after` in place of `--edit`. This comparison expects an in-place edit to the selected field with all other file bytes identical. For a multi-sector file, the program encrypts the entire file and plots the first sector with a changed quantity by default. Use `--sector N` to plot another edited sector.

```sh
python3 run_demo.py --before BEFORE.pos --after AFTER.pos \
  --field long --sector 0 --output paired-trial
```

## Method and observed result

The bundled trial uses a synthetic portfolio with 18 Type 3 futures position records across nine omnibus accounts, with two contracts per account. We retain the file header, portfolio records, Type 3 lines and CRLF terminators as serialized. Each 3,973-byte snapshot is followed by 123 zero bytes in the disk image, making one 4 KiB sector of 256 AES blocks. We set Total Long Positions at character columns 64–71 to `09999999` in Type 3 records 2, 8 and 15. The field fits within one physical block in record 2 and crosses a block boundary in records 8 and 15. The edited snapshot is byte-for-byte identical to the previously validated 3,973-byte project fixture.

The same test keys, sector number and block indices are used for both snapshots within each scheme. All six native encryptions pass byte-for-byte decryption checks over the whole sector, including padding. Both AES-XTS snapshots also match OpenSSL’s AES-XTS output.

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
- `block_vectors.csv` gives complete before and after 16-byte values and change flags for every block and mode.
- `summary.json` records quantities, exact byte offsets, sector-local change indices, padded plaintext SHA-256 hashes and verification status.
- `pcspan_ciphertext_change_map.png` contains the 300 dpi figure.

`src/disk.c` and `src/raw.c` come from the supplied LTR80 demo. `vendor/` contains the FDE and BLAKE3 sources from the project’s native-validation bundle. The demo builds the vendored source by default. Set `FDE_DIR` to use a compatible local `fde-drive-0` checkout. [BLAKE3 upstream source and licensing](https://github.com/BLAKE3-team/BLAKE3#license).
