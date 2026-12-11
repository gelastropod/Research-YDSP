#include "benchmark.h"

#include <sys/stat.h>

#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int select_scheme(const char *name, fde_scheme *scheme) {
    if (strcmp(name, "ecb") == 0) {
        *scheme = FDE_ECB;
    } else if (strcmp(name, "xts") == 0) {
        *scheme = FDE_XTS;
    } else if (strcmp(name, "xexr-blake3") == 0) {
        *scheme = FDE_RATCHET_XEX_BLAKE3;
    } else {
        return -1;
    }
    return 0;
}

static int encrypt_and_verify(fde_worker *worker, fde_scheme scheme,
                              const char *input, const char *output,
                              size_t repetitions, const fde_keys *setup_keys) {
    uint64_t sectors;
    uint8_t plaintext[DB_SECTOR_BYTES];
    uint8_t ciphertext[DB_SECTOR_BYTES];
    uint8_t recovered[DB_SECTOR_BYTES];
    uint8_t reference[DB_SECTOR_BYTES];

    if (raw_sector_count(input, &sectors) != 0 || sectors == 0) {
        fprintf(stderr, "Input must be a nonempty, sector-aligned disk image.\n");
        return 1;
    }
    if (raw_create(output, sectors) != 0) {
        perror(output);
        return 1;
    }
    for (uint64_t sector = 0; sector < sectors; ++sector) {
        if (raw_read_sector(input, sector, plaintext) != 0 ||
            benchmark_encrypt_sector(worker, scheme, sector, plaintext, ciphertext, repetitions, setup_keys) != 0 ||
            raw_write_sector(output, sector, ciphertext) != 0 ||
            ydisk_read_sector(worker, scheme, output, sector, recovered) != 0 ||
            memcmp(plaintext, recovered, sizeof(plaintext)) != 0) {
            fprintf(stderr, "Sector %llu failed encryption or round-trip verification.\n",
                    (unsigned long long)sector);
            return 1;
        }
        if (scheme == FDE_XTS &&
            (fde_xts_openssl_encrypt(worker, plaintext, sector,
                                     sizeof(plaintext), reference) != 0 ||
             memcmp(ciphertext, reference, sizeof(ciphertext)) != 0)) {
            fprintf(stderr, "Sector %llu differs from the OpenSSL AES-XTS reference.\n",
                    (unsigned long long)sector);
            return 1;
        }
    }
    return 0;
}

int main(int argc, char **argv) {
    fde_scheme scheme;
    fde_keys keys;
    fde_worker *worker;
    struct stat input, output;
    bool setup_timing = argc >= 5 && strcmp(argv[argc - 1], "--setup-timing") == 0;
    int positional = argc - (setup_timing ? 1 : 0);
    size_t repetitions = 1;

    if ((positional != 4 && positional != 5) || select_scheme(argv[1], &scheme) != 0 ||
        strcmp(argv[2], argv[3]) == 0) {
        fprintf(stderr, "Usage: encrypt_snapshot {ecb|xts|xexr-blake3} INPUT OUTPUT [REPETITIONS] [--setup-timing]\n");
        return 2;
    }
    if (positional == 5) {
        char *end;
        errno = 0;
        unsigned long long count = strtoull(argv[4], &end, 10);
        if (errno != 0 || argv[4][0] < '0' || argv[4][0] > '9' || *end != '\0' ||
            count == 0 || count > SIZE_MAX) {
            fprintf(stderr, "REPETITIONS must be a positive integer.\n");
            return 2;
        }
        repetitions = (size_t)count;
    }
    if (stat(argv[2], &input) == 0 && stat(argv[3], &output) == 0 &&
        input.st_dev == output.st_dev && input.st_ino == output.st_ino) {
        fprintf(stderr, "Choose an output file separate from the input image.\n");
        return 2;
    }
    fde_default_keys(&keys);
    worker = fde_worker_new(&keys);
    if (worker == NULL) {
        fprintf(stderr, "Could not initialise the project FDE worker.\n");
        return 1;
    }
    int result = encrypt_and_verify(worker, scheme, argv[2], argv[3], repetitions,
                                    setup_timing ? &keys : NULL);
    fde_worker_free(worker);
    return result;
}
