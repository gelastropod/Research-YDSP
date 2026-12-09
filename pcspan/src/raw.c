#include "raw.h"

#include <stdio.h>
#include <string.h>

int raw_create(const char *path, uint64_t sectors) {
    uint8_t zeros[DB_SECTOR_BYTES];
    FILE *fp;
    int rc;
    memset(zeros, 0, sizeof(zeros));
    fp = fopen(path, "wb");
    if (fp == NULL) {
        return -1;
    }
    for (uint64_t s = 0; s < sectors; ++s) {
        if (fwrite(zeros, 1, DB_SECTOR_BYTES, fp) != DB_SECTOR_BYTES) {
            fclose(fp);
            return -1;
        }
    }
    rc = fclose(fp);
    return rc == 0 ? 0 : -1;
}

int raw_sector_count(const char *path, uint64_t *sectors) {
    FILE *fp;
    long size;
    if (sectors == NULL) {
        return -1;
    }
    fp = fopen(path, "rb");
    if (fp == NULL) {
        return -1;
    }
    if (fseek(fp, 0, SEEK_END) != 0) {
        fclose(fp);
        return -1;
    }
    size = ftell(fp);
    fclose(fp);
    if (size < 0 || (unsigned long)size % DB_SECTOR_BYTES != 0) {
        return -1;
    }
    *sectors = (uint64_t)size / DB_SECTOR_BYTES;
    return 0;
}

static int raw_io(const char *path, const char *mode, int is_write,
                  uint64_t byte_offset, uint8_t *buf, size_t len) {
    FILE *fp;
    size_t done;
    int rc;
    fp = fopen(path, mode);
    if (fp == NULL) {
        return -1;
    }
    if (fseek(fp, (long)byte_offset, SEEK_SET) != 0) {
        fclose(fp);
        return -1;
    }
    done = is_write ? fwrite(buf, 1, len, fp) : fread(buf, 1, len, fp);
    rc = fclose(fp);
    return done == len && rc == 0 ? 0 : -1;
}

int raw_read(const char *path, uint64_t byte_offset, uint8_t *buf, size_t len) {
    return raw_io(path, "rb", 0, byte_offset, buf, len);
}

int raw_write(const char *path, uint64_t byte_offset, const uint8_t *buf,
              size_t len) {
    return raw_io(path, "r+b", 1, byte_offset, (uint8_t *)buf, len);
}

int raw_read_sector(const char *path, uint64_t sector,
                    uint8_t buf[DB_SECTOR_BYTES]) {
    return raw_read(path, sector * DB_SECTOR_BYTES, buf, DB_SECTOR_BYTES);
}

int raw_write_sector(const char *path, uint64_t sector,
                     const uint8_t buf[DB_SECTOR_BYTES]) {
    return raw_write(path, sector * DB_SECTOR_BYTES, buf, DB_SECTOR_BYTES);
}

int raw_read_block(const char *path, uint64_t block,
                   uint8_t buf[DB_BLOCK_BYTES]) {
    return raw_read(path, block * DB_BLOCK_BYTES, buf, DB_BLOCK_BYTES);
}

int raw_write_block(const char *path, uint64_t block,
                    const uint8_t buf[DB_BLOCK_BYTES]) {
    return raw_write(path, block * DB_BLOCK_BYTES, buf, DB_BLOCK_BYTES);
}

int raw_copy(const char *src, const char *dst) {
    uint8_t buf[DB_SECTOR_BYTES];
    FILE *in, *out;
    size_t n;
    int rc;
    in = fopen(src, "rb");
    if (in == NULL) {
        return -1;
    }
    out = fopen(dst, "wb");
    if (out == NULL) {
        fclose(in);
        return -1;
    }
    while ((n = fread(buf, 1, sizeof(buf), in)) > 0) {
        if (fwrite(buf, 1, n, out) != n) {
            fclose(in);
            fclose(out);
            return -1;
        }
    }
    rc = ferror(in) ? -1 : 0;
    fclose(in);
    return fclose(out) == 0 ? rc : -1;
}
