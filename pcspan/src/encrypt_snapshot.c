#include "disk.h"

#include <stdio.h>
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
                              const char *input, const char *output) {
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
            ydisk_write_sector(worker, scheme, output, sector, plaintext) != 0 ||
            ydisk_read_sector(worker, scheme, output, sector, recovered) != 0 ||
            memcmp(plaintext, recovered, sizeof(plaintext)) != 0) {
            fprintf(stderr, "Sector %llu failed encryption or round-trip verification.\n",
                    (unsigned long long)sector);
            return 1;
        }
        if (scheme == FDE_XTS &&
            (raw_read_sector(output, sector, ciphertext) != 0 ||
             fde_xts_openssl_encrypt(worker, plaintext, sector,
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

    if (argc != 4 || select_scheme(argv[1], &scheme) != 0 ||
        strcmp(argv[2], argv[3]) == 0) {
        fprintf(stderr, "Usage: encrypt_snapshot {ecb|xts|xexr-blake3} INPUT OUTPUT\n");
        return 2;
    }
    fde_default_keys(&keys);
    worker = fde_worker_new(&keys);
    if (worker == NULL) {
        fprintf(stderr, "Could not initialise the project FDE worker.\n");
        return 1;
    }
    int result = encrypt_and_verify(worker, scheme, argv[2], argv[3]);
    fde_worker_free(worker);
    return result;
}
