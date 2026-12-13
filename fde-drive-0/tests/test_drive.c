#define _GNU_SOURCE 200809L
#include "fde.h"
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <linux/fs.h>
#include <time.h>

#define SECTOR_BYTES 4096
#define BATCH_BYTES (1024 * 1024)
#define DEFAULT_SCHEME FDE_RATCHET_CTR_AES
#define DEFAULT_RANDOM_OPS UINT64_C(10000)
#define DEFAULT_RANDOM_SEED UINT64_C(0x9e3779b97f4a7c15)
#define BAR_WIDTH 40

static volatile uint8_t drive_sink = 0;

static uint64_t now_ns(void) {
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (uint64_t)ts.tv_sec * UINT64_C(1000000000) + (uint64_t)ts.tv_nsec;
}

static uint64_t next_u64(uint64_t *state) {
	uint64_t x = *state;
	x ^= x >> 12;
	x ^= x << 25;
	x ^= x >> 27;
	*state = x;
	return x * UINT64_C(0x2545F4914F6CDD1D);
}

double now_seconds(void) {
	return (double)now_ns() / 1e9;
}

int fd;
fde_worker *worker;
uint32_t *indices;
void *in_buf, *out_buf;
FILE *csv_file = NULL;

void cleanup() {
	free(in_buf);
	free(out_buf);
	free(indices);
	fde_worker_free(worker);
	close(fd);
	if (csv_file != NULL) fclose(csv_file);
	exit(1);
}

void print_progress(uint64_t written, uint64_t total, double cumulative_mbps) {
	double frac = total ? (double)written / (double)total : 1.0;
	if (frac > 1.0) frac = 1.0;
	int filled = (int)(frac * BAR_WIDTH);

	printf("\r[");
	for (int i = 0; i < BAR_WIDTH; i++)
		putchar(i < filled ? '#' : '.');
	printf("] %6.1f%% (%llu / %llu MB), %.2f MB/s",
		frac * 100.0,
		(unsigned long long)(written / (1024 * 1024)),
		(unsigned long long)(total / (1024 * 1024)),
		cumulative_mbps);
	fflush(stdout);
}

static void print_progress_ops(uint64_t done, uint64_t total, double cumulative_ops_s) {
	double frac = total ? (double)done / (double)total : 1.0;
	if (frac > 1.0) frac = 1.0;
	int filled = (int)(frac * BAR_WIDTH);

	printf("\r[");
	for (int i = 0; i < BAR_WIDTH; i++)
		putchar(i < filled ? '#' : '.');
	printf("] %6.1f%% (%llu / %llu ops), %.1f ops/s",
		frac * 100.0,
		(unsigned long long)done,
		(unsigned long long)total,
		cumulative_ops_s);
	fflush(stdout);
}

static const struct {
	const char *alias;
	fde_scheme scheme;
} scheme_aliases[] = {
	{"ecb", FDE_ECB},
	{"xts", FDE_XTS},
	{"ctr-aes", FDE_RATCHET_CTR_AES},
	{"ctr-blake3", FDE_RATCHET_CTR_BLAKE3},
	{"cbc-aes", FDE_RATCHET_CBC_AES},
	{"cbc-blake3", FDE_RATCHET_CBC_BLAKE3},
	{"xex-sha3", FDE_RATCHET_XEX_SHA3},
	{"xex-blake2b", FDE_RATCHET_XEX_BLAKE2B},
	{"xex-blake3", FDE_RATCHET_XEX_BLAKE3},
	{"xex-siphash", FDE_RATCHET_XEX_SIPHASH},
	{"xex-kmac", FDE_RATCHET_XEX_KMAC},
	{"xex-blake2s", FDE_RATCHET_XEX_BLAKE2S},
#define FDE_XEX_HMAC_DRIVE_ALIAS(ID, NAME, DISPLAY, DIGEST) {NAME, FDE_RATCHET_XEX_HMAC_##ID},
	FDE_XEX_HMAC_INSTANCES(FDE_XEX_HMAC_DRIVE_ALIAS)
#undef FDE_XEX_HMAC_DRIVE_ALIAS
	{"xex-cmac", FDE_RATCHET_XEX_CMAC},
	{"xex-ghash", FDE_RATCHET_XEX_GHASH}
};

int parse_scheme(const char *arg, fde_scheme *out) {
	for (size_t i = 0; i < sizeof(scheme_aliases) / sizeof(scheme_aliases[0]); i++) {
		if (strcasecmp(arg, scheme_aliases[i].alias) == 0) {
			*out = scheme_aliases[i].scheme;
			return 0;
		}
	}
	for (int i = 0; i < FDE_SCHEME_COUNT; i++) {
		if (strcasecmp(arg, fde_scheme_name((fde_scheme)i)) == 0) {
			*out = (fde_scheme)i;
			return 0;
		}
	}
	return -1;
}

void print_usage(const char *prog) {
	fprintf(stderr,
			"Usage: %s [--scheme <name>] [--ops <count>] [--seed <seed>] "
			"<encrypt|decrypt|random-access> <device> [offset_bytes] [count_bytes] [csv_path] [direct]\n"
			"  --ops, -n <count>  Number of random block accesses for random-access mode (default %llu)\n"
			"  --seed <seed>      64-bit PRNG seed for random-access mode\n"
			"Schemes (default %s):\n",
			prog, (unsigned long long)DEFAULT_RANDOM_OPS, fde_scheme_name(DEFAULT_SCHEME));
	for (size_t i = 0; i < sizeof(scheme_aliases) / sizeof(scheme_aliases[0]); i++)
		fprintf(stderr, "  %-11s %s\n", scheme_aliases[i].alias,
				fde_scheme_name(scheme_aliases[i].scheme));
}

int main(int argc, char *argv[]) {
	fde_scheme scheme = DEFAULT_SCHEME;
	uint64_t random_ops = DEFAULT_RANDOM_OPS;
	uint64_t random_seed = DEFAULT_RANDOM_SEED;
	int nargs = 1;
	for (int i = 1; i < argc; i++) {
		if (strcmp(argv[i], "--scheme") == 0 || strcmp(argv[i], "-s") == 0) {
			if (i + 1 >= argc || parse_scheme(argv[i + 1], &scheme) != 0) {
				fprintf(stderr, "Unknown or missing scheme%s%s\n",
						i + 1 < argc ? ": " : "", i + 1 < argc ? argv[i + 1] : "");
				print_usage(argv[0]);
				return 1;
			}
			i++;
		}
		else if (strcmp(argv[i], "--ops") == 0 || strcmp(argv[i], "-n") == 0) {
			if (i + 1 >= argc) {
				fprintf(stderr, "Missing value for %s\n", argv[i]);
				print_usage(argv[0]);
				return 1;
			}
			random_ops = strtoull(argv[++i], NULL, 0);
			if (random_ops == 0) {
				fprintf(stderr, "--ops must be positive\n");
				return 1;
			}
		}
		else if (strcmp(argv[i], "--seed") == 0) {
			if (i + 1 >= argc) {
				fprintf(stderr, "Missing value for --seed\n");
				print_usage(argv[0]);
				return 1;
			}
			random_seed = strtoull(argv[++i], NULL, 0);
			if (random_seed == 0) {
				fprintf(stderr, "--seed must be non-zero\n");
				return 1;
			}
		}
		else {
			argv[nargs++] = argv[i];
		}
	}
	argc = nargs;

	if (argc < 3) {
		print_usage(argv[0]);
		return 1;
	}

	int do_encrypt = strcmp(argv[1], "encrypt") == 0;
	int do_decrypt = strcmp(argv[1], "decrypt") == 0;
	int do_random = strcmp(argv[1], "random-access") == 0;
	if (!do_encrypt && !do_decrypt && !do_random) {
		fprintf(stderr, "First argument must be 'encrypt', 'decrypt', or 'random-access'\n");
		return 1;
	}

	const char *device = argv[2];
	off_t offset = (argc > 3) ? (off_t)strtoull(argv[3], NULL, 10) : 0;
	uint64_t requested_count = (argc > 4) ? (off_t)strtoull(argv[4], NULL, 10) : 0;
	const char *csv_path = (argc > 5) ? argv[5] : NULL;
	int use_direct = (argc > 6) && (strcmp(argv[6], "direct") == 0);

	if (offset % SECTOR_BYTES != 0) {
		fprintf(stderr, "Offset must be a multiple of %d\n", SECTOR_BYTES);
		return 1;
	}

	int open_flags = (do_random ? O_RDONLY : O_RDWR) | (use_direct ? O_DIRECT : 0);
	fd = open(device, open_flags);
	if (fd < 0) {
		perror(use_direct ? "open (with O_DIRECT)" : "open");
		return 1;
	}

	size_t io_bytes = (!do_random && use_direct) ? BATCH_BYTES : SECTOR_BYTES;
	uint64_t io_sectors = io_bytes / SECTOR_BYTES;
	printf("Scheme: %s\n", fde_scheme_name(scheme));
	if (use_direct) {
		printf("Using O_DIRECT with %s size of %zu KB\n",
			   do_random ? "read" : "batch", io_bytes / 1024);
	}

	uint64_t dev_size = 0;
	if (ioctl(fd, BLKGETSIZE64, &dev_size) < 0) {
		struct stat st;
		if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode)) {
			dev_size = (uint64_t)st.st_size;
		} else {
			perror("ioctl(BLKGETSIZE64)");
			close(fd);
			return 1;
		}
	}

	if ((uint64_t)offset > dev_size) {
		fprintf(stderr, "Offset (%lld) is beyond device size (%llu)\n",
				(long long)offset, (unsigned long long)dev_size);
		close(fd);
		return 1;
	}

	uint64_t max_remaining = dev_size - (uint64_t)offset;
	uint64_t total_bytes = requested_count ? requested_count : max_remaining;
	if (total_bytes > max_remaining) {
		fprintf(stderr, "Requested count (%llu) exceeds remaining device space (%llu); clamping\n",
				(unsigned long long)total_bytes, (unsigned long long)max_remaining);
		total_bytes = max_remaining;
	}
	if (total_bytes % SECTOR_BYTES != 0) {
		fprintf(stderr, "Bytes to write (%llu) not a multiple of %d; rounding\n",
				(unsigned long long)total_bytes, SECTOR_BYTES);
		total_bytes -= total_bytes % SECTOR_BYTES;
	}

	fde_keys keys;
	fde_default_keys(&keys);
	worker = fde_worker_new(&keys);
	if (worker == NULL) {
		fprintf(stderr, "fde_worker_new failed\n");
		close(fd);
		return 1;
	}

	size_t blocks = SECTOR_BYTES / FDE_BLOCK_BYTES;
	indices = malloc(blocks * sizeof(*indices));
	if (indices == NULL) {
		fde_worker_free(worker);
		close(fd);
		return 1;
	}
	for (size_t j = 0; j < blocks; j++) indices[j] = (uint32_t)j;

	in_buf = NULL, out_buf = NULL;
	if (posix_memalign(&in_buf, 4096, io_bytes) != 0 ||
		posix_memalign(&out_buf, 4096, io_bytes) != 0) {
		fprintf(stderr, "posix_memalign failed\n");
		cleanup();
	}

	if (lseek(fd, offset, SEEK_SET) < 0) {
		perror("lseek");
		cleanup();
	}

	uint64_t total_sectors = total_bytes / SECTOR_BYTES;
	uint64_t first_sector = (uint64_t)offset / SECTOR_BYTES;

	if (do_random) {
		if (total_sectors == 0) {
			fprintf(stderr, "Region must contain at least one %d-byte sector\n", SECTOR_BYTES);
			cleanup();
		}
		uint64_t update_interval = random_ops / 1000;
		if (update_interval == 0) update_interval = 1;

		if (csv_path != NULL) {
			csv_file = fopen(csv_path, "w");
			if (csv_file == NULL) {
				perror("fopen (csv_path)");
				cleanup();
			}
			fprintf(csv_file, "elapsed_s,accesses_done,sector,target_block,"
							  "instant_ops_s,cumulative_ops_s,crypto_ns,io_ns\n");
		}

		double start_time = now_seconds();
		double last_sample_time = start_time;
		uint64_t last_sample_ops = 0;
		uint64_t total_crypto_ns = 0, total_io_ns = 0;
		uint64_t rng = random_seed;

		print_progress_ops(0, random_ops, 0.0);

		for (uint64_t op = 1; op <= random_ops; op++) {
			uint64_t s = next_u64(&rng) % total_sectors;
			size_t target = (size_t)(next_u64(&rng) % blocks);
			uint64_t sector_number = first_sector + s;
			off_t sector_offset = offset + (off_t)(s * SECTOR_BYTES);
			uint8_t recovered[FDE_BLOCK_BYTES];

			uint64_t io_start = now_ns();
			if (pread(fd, in_buf, SECTOR_BYTES, sector_offset) != (ssize_t)SECTOR_BYTES) {
				perror("pread");
				cleanup();
			}
			total_io_ns += now_ns() - io_start;

			uint64_t crypto_start = now_ns();
			if (fde_decrypt_target(worker, scheme, in_buf, indices,
								   sector_number, blocks, target,
								   recovered) != 0) {
				fprintf(stderr, "fde_decrypt_target failed at sector %llu block %zu\n",
						(unsigned long long)sector_number, target);
				cleanup();
			}
			total_crypto_ns += now_ns() - crypto_start;
			drive_sink ^= recovered[0];

			if (op - last_sample_ops >= update_interval || op == random_ops) {
				double now = now_seconds();
				double total_elapsed = now - start_time;
				double elapsed = now - last_sample_time;
				uint64_t ops_since_last = op - last_sample_ops;

				double instant_ops_s = (elapsed > 0.0) ? ((double)ops_since_last / elapsed) : 0.0;
				double cumulative_ops_s = (total_elapsed > 0.0) ? ((double)op / total_elapsed) : 0.0;

				print_progress_ops(op, random_ops, cumulative_ops_s);

				if (csv_file != NULL)
					fprintf(csv_file, "%.6f,%llu,%llu,%zu,%.3f,%.3f,%llu,%llu\n",
							total_elapsed, (unsigned long long)op,
							(unsigned long long)sector_number, target + 1,
							instant_ops_s, cumulative_ops_s,
							(unsigned long long)total_crypto_ns,
							(unsigned long long)total_io_ns);

				last_sample_time = now;
				last_sample_ops = op;
			}
		}
		printf("\n");

		double total_elapsed = now_seconds() - start_time;
		double crypto_s = (double)total_crypto_ns / 1e9;
		double io_s = (double)total_io_ns / 1e9;
		double overhead_s = total_elapsed - crypto_s - io_s;
		if (overhead_s < 0.0) overhead_s = 0.0;

		printf("Random access complete, %llu accesses across %llu sectors "
			   "(%d-byte sectors, %u-byte target blocks, sink=%u)\n",
			   (unsigned long long)random_ops,
			   (unsigned long long)total_sectors,
			   SECTOR_BYTES, (unsigned)FDE_BLOCK_BYTES,
			   (unsigned)drive_sink);
		if (total_elapsed > 0.0) {
			printf("Mean latency: %.1f ns/access (crypto %.1f ns, disk I/O %.1f ns), %.1f ops/s\n",
				   (total_elapsed * 1e9) / (double)random_ops,
				   (double)total_crypto_ns / (double)random_ops,
				   (double)total_io_ns / (double)random_ops,
				   (double)random_ops / total_elapsed);
			printf("Time breakdown: crypto %.1f%% (%.3fs), disk I/O %.1f%% (%.3fs), other overhead %.1f%% (%.3fs) -- %.3fs total\n",
				   100.0 * crypto_s / total_elapsed, crypto_s,
				   100.0 * io_s / total_elapsed, io_s,
				   100.0 * overhead_s / total_elapsed, overhead_s,
				   total_elapsed);
		}
		if (csv_file != NULL) {
			fclose(csv_file);
			printf("Random access data written to %s\n", csv_path);
		}

		free(in_buf);
		free(out_buf);
		free(indices);
		fde_worker_free(worker);
		close(fd);
		return 0;
	}

	uint64_t update_interval = total_sectors / 1000;
	if (update_interval == 0) update_interval = 1;

	if (csv_path != NULL) {
		csv_file = fopen(csv_path, "w");
		if (csv_file == NULL) {
			perror("fopen (csv_path)");
			cleanup();
		}
		fprintf(csv_file, "elapsed_s,sector,bytes_done,instant_MBps,cumulative_MBps,"
						  "seed_ns,data_n,sevolution_ns,io_ns\n");
	}

	double start_time = now_seconds();
	double last_sample_time = start_time;
	uint64_t last_sample_bytes = 0;
	uint64_t last_update_sector = 0;

	fde_profile sector_profile;
	uint64_t total_seed_ns = 0, total_data_ns = 0, total_evolution_ns = 0, total_io_ns = 0;

	print_progress(0, total_bytes, 0.0);

	for (uint64_t s = 0; s < total_sectors; ) {
		uint64_t batch_sectors = total_sectors - s;
		if (batch_sectors > io_sectors) batch_sectors = io_sectors;
		size_t batch_bytes = (size_t)(batch_sectors * SECTOR_BYTES);
		off_t batch_offset = offset + (off_t)(s * SECTOR_BYTES);

		double io_start = now_seconds();
		if (pread(fd, in_buf, batch_bytes, batch_offset) != (ssize_t)batch_bytes) {
			perror("pread");
			cleanup();
		}
		total_io_ns += (uint64_t)((now_seconds() - io_start) * 1e9);

		for (uint64_t i = 0; i < batch_sectors; i++) {
			uint64_t sector_number = (uint64_t)offset / SECTOR_BYTES + s + i;
			const void *src = (const char*)in_buf + i * SECTOR_BYTES;
			void *dst = (char*)out_buf + i * SECTOR_BYTES;
			int rc;

			if (do_encrypt)
				rc = fde_encrypt(worker, scheme, src, indices, sector_number, blocks, dst, &sector_profile);
			else
				rc = fde_decrypt(worker, scheme, src, indices, sector_number, blocks, dst, &sector_profile);

			if (rc != 0) {
				fprintf(stderr, "%s failed at sector %llu",
						do_encrypt ? "fde_encrypt" : "fde_decrypt",
						(unsigned long long)sector_number);
				cleanup();
			}
			total_seed_ns += sector_profile.seed_ns;
			total_data_ns += sector_profile.data_ns;
			total_evolution_ns += sector_profile.evolution_ns;
		}

		io_start = now_seconds();
		if (pwrite(fd, out_buf, batch_bytes, batch_offset) != (ssize_t)batch_bytes) {
			perror("pwrite");
			cleanup();
		}
		total_io_ns += (uint64_t)((now_seconds() - io_start) * 1e9);

		s += batch_sectors;

		if (s - last_update_sector >= update_interval || s == total_sectors) {
			uint64_t bytes_done = (s + 1) * SECTOR_BYTES;

			double now = now_seconds();
			double total_elapsed = now - start_time;
			double elapsed = now - last_sample_time;
			uint64_t bytes_since_last = bytes_done - last_sample_bytes;

			double instant_mbps = (elapsed > 0.0) ? ((double)bytes_since_last / elapsed) / 1e6 : 0.0;
			double cumulative_mbps = (total_elapsed > 0.0) ? ((double)bytes_done / total_elapsed) / 1e6 : 0.0;

			print_progress(bytes_done, total_bytes, cumulative_mbps);

			if (csv_file != NULL)
				fprintf(csv_file, "%.6f,%llu,%llu,%.3f,%.3f,%llu,%llu,%llu,%llu\n",
						total_elapsed, (unsigned long long)(first_sector + s), (unsigned long long)bytes_done,
						instant_mbps, cumulative_mbps,
						(unsigned long long)total_seed_ns, (unsigned long long)total_data_ns, (unsigned long long)total_evolution_ns, (unsigned long long)total_io_ns);

			last_sample_time = now;
			last_sample_bytes = bytes_done;
			last_update_sector = s;
		}
	}
	printf("\n");

	fsync(fd);
	printf("%s complete, %llu sectors (%llu bytes)\n",
		   do_encrypt ? "Encrypt" : "Decrypt",
		   (unsigned long long)total_sectors,
		   (unsigned long long)(total_sectors * SECTOR_BYTES));

	double total_crypto_ns = (double)(total_seed_ns + total_data_ns + total_evolution_ns);
	if (total_crypto_ns > 0) {
		printf("Crypto time breakdown: seed %.1f%%, data %.1f%%, evolution %.1f%% "
			   "(%.3fs total crypto time)\n",
			   100.0 * (double)total_seed_ns / total_crypto_ns,
			   100.0 * (double)total_data_ns / total_crypto_ns,
			   100.0 * (double)total_evolution_ns / total_crypto_ns,
			   total_crypto_ns / 1e9);
	}

	double total_elapsed = now_seconds() - start_time;
	double crypto_s = total_crypto_ns / 1e9;
	double io_s = (double)total_io_ns / 1e9;
	double overhead_s = total_elapsed - crypto_s - io_s;
	if (overhead_s < 0.0) overhead_s = 0.0;

	if (total_elapsed > 0.0) {
		printf("Time breakdown: crypto %.1f%% (%.3fs), disk I/O %.1f%% (%.3fs), other overhead %.1f%% (%.3fs) -- %.3fs total\n",
			   100.0 * crypto_s / total_elapsed, crypto_s, 100.0 * io_s / total_elapsed, io_s,
			   100.0 * overhead_s / total_elapsed, overhead_s, total_elapsed);
	}
	if (csv_file != NULL) {
		fclose(csv_file);
		printf("Throughput data written to %s\n", csv_path);
	}

	free(in_buf);
	free(out_buf);
	free(indices);
	fde_worker_free(worker);
	close(fd);
	return 0;
}
