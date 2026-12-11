#include "benchmark.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

enum { TRIALS = 5 };

static int monotonic_ns(uint64_t *nanoseconds) {
    struct timespec stamp;
    if (clock_gettime(CLOCK_MONOTONIC, &stamp) != 0) {
        perror("clock_gettime(CLOCK_MONOTONIC)");
        return -1;
    }
    *nanoseconds = (uint64_t)stamp.tv_sec * UINT64_C(1000000000) +
                   (uint64_t)stamp.tv_nsec;
    return 0;
}

static int measure_fresh_worker(const fde_keys *keys, fde_scheme scheme,
                                uint64_t sector, const uint8_t *plaintext,
                                uint8_t *output, uint64_t *elapsed) {
    uint64_t start, end;
    if (monotonic_ns(&start) != 0) {
        return -1;
    }
    fde_worker *worker = fde_worker_new(keys);
    if (worker == NULL) {
        return -1;
    }
    int status = fde_encrypt(worker, scheme, plaintext, NULL, sector,
                             DB_SECTOR_BLOCKS, output, NULL);
    int clock_status = monotonic_ns(&end);
    fde_worker_free(worker);
    if (clock_status != 0 || status != 0) {
        return -1;
    }
    *elapsed = end - start;
    return 0;
}

int benchmark_encrypt_sector(fde_worker *worker, fde_scheme scheme,
                             uint64_t sector, const uint8_t *plaintext,
                             uint8_t *ciphertext, size_t repetitions,
                             const fde_keys *setup_keys) {
    uint8_t trial_output[DB_SECTOR_BYTES];
    uint64_t elapsed[TRIALS];
    uint64_t setup_elapsed[TRIALS];

    /* Warm the path before measuring repeated encryptions of the same sector. */
    size_t warmups = repetitions < 256 ? repetitions : 256;
    for (size_t i = 0; i < warmups; ++i) {
        if (fde_encrypt(worker, scheme, plaintext, NULL, sector, DB_SECTOR_BLOCKS,
                        trial_output, NULL) != 0) {
            return -1;
        }
    }
    memcpy(ciphertext, trial_output, DB_SECTOR_BYTES);
    for (size_t trial = 0; trial < TRIALS; ++trial) {
        uint64_t start, end;
        if (monotonic_ns(&start) != 0) {
            return -1;
        }
        for (size_t i = 0; i < repetitions; ++i) {
            if (fde_encrypt(worker, scheme, plaintext, NULL, sector,
                            DB_SECTOR_BLOCKS, trial_output, NULL) != 0) {
                return -1;
            }
        }
        if (monotonic_ns(&end) != 0) {
            return -1;
        }
        elapsed[trial] = end - start;
        if (memcmp(ciphertext, trial_output, DB_SECTOR_BYTES) != 0) {
            fprintf(stderr, "Sector %" PRIu64 ": trial %zu produced different ciphertext.\n",
                    sector, trial + 1);
            return -1;
        }
    }

    if (setup_keys != NULL) {
        for (size_t trial = 0; trial < TRIALS; ++trial) {
            if (measure_fresh_worker(setup_keys, scheme, sector, plaintext,
                                     trial_output, &setup_elapsed[trial]) != 0) {
                return -1;
            }
            if (memcmp(ciphertext, trial_output, DB_SECTOR_BYTES) != 0) {
                fprintf(stderr, "Sector %" PRIu64 ": fresh-worker trial %zu produced different ciphertext.\n",
                        sector, trial + 1);
                return -1;
            }
        }
    }

    printf("%" PRIu64, sector);
    for (size_t trial = 0; trial < TRIALS; ++trial) {
        printf(",%" PRIu64, elapsed[trial]);
    }
    if (setup_keys != NULL) {
        for (size_t trial = 0; trial < TRIALS; ++trial) {
            printf(",%" PRIu64, setup_elapsed[trial]);
        }
    }
    putchar('\n');
    return 0;
}
