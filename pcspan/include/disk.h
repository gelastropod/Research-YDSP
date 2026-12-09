#ifndef YDSP_DISK_H
#define YDSP_DISK_H

#include "db.h"
#include "fde.h"
#include "raw.h"

/*
 * Device view: one 4 KiB sector per FDE data unit. The sector number is the
 * tweak/seed input and block indices run 0..255 inside it, matching the
 * sector model in fde-drive-0.
 */
int ydisk_read_sector(fde_worker *worker, fde_scheme scheme, const char *path,
                      uint64_t sector, uint8_t pt[DB_SECTOR_BYTES]);
int ydisk_write_sector(fde_worker *worker, fde_scheme scheme, const char *path,
                       uint64_t sector, const uint8_t pt[DB_SECTOR_BYTES]);

#endif
