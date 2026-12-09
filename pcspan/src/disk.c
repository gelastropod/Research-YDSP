#include "disk.h"

#include <stdint.h>

int ydisk_read_sector(fde_worker *worker, fde_scheme scheme, const char *path,
                      uint64_t sector, uint8_t pt[DB_SECTOR_BYTES]) {
    uint8_t ct[DB_SECTOR_BYTES];
    if (raw_read_sector(path, sector, ct) != 0) {
        return -1;
    }
    return fde_decrypt(worker, scheme, ct, NULL, sector, DB_SECTOR_BLOCKS, pt,
                       NULL);
}

int ydisk_write_sector(fde_worker *worker, fde_scheme scheme, const char *path,
                       uint64_t sector, const uint8_t pt[DB_SECTOR_BYTES]) {
    uint8_t ct[DB_SECTOR_BYTES];
    if (fde_encrypt(worker, scheme, pt, NULL, sector, DB_SECTOR_BLOCKS, ct,
                    NULL) != 0) {
        return -1;
    }
    return raw_write_sector(path, sector, ct);
}
