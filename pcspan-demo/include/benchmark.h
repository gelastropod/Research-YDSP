#ifndef PCSPAN_BENCHMARK_H
#define PCSPAN_BENCHMARK_H

#include "disk.h"

/* Writes the sector and five total batch times in ns. With setup_keys, appends
 * five single-encryption times that include creating a fresh worker. */
int benchmark_encrypt_sector(fde_worker *worker, fde_scheme scheme,
                             uint64_t sector, const uint8_t *plaintext,
                             uint8_t *ciphertext, size_t repetitions,
                             const fde_keys *setup_keys);

#endif
