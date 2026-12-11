#ifndef YDSP_RAW_H
#define YDSP_RAW_H

#include "db.h"

/*
 * Raw image I/O: the attacker view. Reads and writes the ciphertext image
 * directly. This header deliberately knows nothing about the FDE layer —
 * an attacker holding the encrypted volume sees only bytes at offsets.
 */
int raw_create(const char *path, uint64_t sectors);
int raw_sector_count(const char *path, uint64_t *sectors);
int raw_read(const char *path, uint64_t byte_offset, uint8_t *buf, size_t len);
int raw_write(const char *path, uint64_t byte_offset, const uint8_t *buf,
              size_t len);
int raw_read_sector(const char *path, uint64_t sector,
                    uint8_t buf[DB_SECTOR_BYTES]);
int raw_write_sector(const char *path, uint64_t sector,
                     const uint8_t buf[DB_SECTOR_BYTES]);
int raw_read_block(const char *path, uint64_t block,
                   uint8_t buf[DB_BLOCK_BYTES]);
int raw_write_block(const char *path, uint64_t block,
                    const uint8_t buf[DB_BLOCK_BYTES]);
int raw_copy(const char *src, const char *dst);

#endif
