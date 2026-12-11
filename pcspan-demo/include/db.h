#ifndef YDSP_DB_H
#define YDSP_DB_H

#include <stddef.h>
#include <stdint.h>

/*
 * Block-aligned document layout.
 *
 * The database image is a sequence of 4 KiB "sectors", each processed by the
 * FDE constructions as one data unit of 256 AES blocks (fde_encrypt with
 * indices 0..255, matching the drive model in fde-drive-0).
 *
 * Each sector holds 32 record slots of exactly 8 blocks (128 B). Slot 31 is a
 * reserved sector trailer; slots 0..30 are data records. Every document field
 * is exactly one 16-byte block, so a field value always occupies one whole
 * ciphertext block and nothing ever straddles a block boundary.
 *
 *   sector S (4 KiB = 256 blocks)              record (128 B = 8 blocks)
 *   +-----+-----+--- -+------+                +-------+----+------+------+
 *   |rec 0|rec 1| ... |rec 30| TRLR           | magic | id | user | role |
 *   +-----+-----+--- -+------+                +-------+----+------+------+
 *   32 slots x 8 blocks                       +------+-----+------+------+
 *                                             | bal  | ctry| note | tail |
 *                                             +------+-----+------+------+
 *                                             each cell = one AES block
 */

#define DB_BLOCK_BYTES      16u
#define DB_SECTOR_BLOCKS    256u
#define DB_SECTOR_BYTES     (DB_SECTOR_BLOCKS * DB_BLOCK_BYTES)   /* 4096 */
#define DB_REC_BLOCKS       8u
#define DB_REC_BYTES        (DB_REC_BLOCKS * DB_BLOCK_BYTES)      /* 128  */
#define DB_SLOTS_PER_SECTOR (DB_SECTOR_BLOCKS / DB_REC_BLOCKS)    /* 32   */
#define DB_TRAILER_SLOT     (DB_SLOTS_PER_SECTOR - 1u)            /* 31   */
#define DB_DATA_SLOTS       DB_TRAILER_SLOT                       /* 31   */

/* Block offset of each field inside a record. */
enum {
    DB_F_MAGIC = 0,
    DB_F_ID,
    DB_F_USER,
    DB_F_ROLE,
    DB_F_BALANCE,
    DB_F_COUNTRY,
    DB_F_NOTE,
    DB_F_TAIL,
    DB_FIELD_COUNT
};

/* Canary bit flags returned by db_check_record. */
#define DB_CANARY_MAGIC_OK 0x1
#define DB_CANARY_TAIL_OK  0x2
#define DB_CANARY_OK       (DB_CANARY_MAGIC_OK | DB_CANARY_TAIL_OK)

typedef struct {
    uint8_t id[DB_BLOCK_BYTES];
    uint8_t user[DB_BLOCK_BYTES];
    uint8_t role[DB_BLOCK_BYTES];
    uint8_t balance[DB_BLOCK_BYTES];
    uint8_t country[DB_BLOCK_BYTES];
    uint8_t note[DB_BLOCK_BYTES];
} db_record;

extern const uint8_t db_rec_magic[DB_BLOCK_BYTES];
extern const uint8_t db_rec_tail[DB_BLOCK_BYTES];
extern const uint8_t db_sect_end[DB_BLOCK_BYTES];

const char *db_field_name(int field);
int db_field_from_name(const char *name);

/* Copy a NUL-terminated string into a field block (zero padded, truncated). */
void db_str_field(uint8_t out[DB_BLOCK_BYTES], const char *value);

/* Render a field block for display: non-printable bytes become '.',
 * trailing empty bytes are trimmed. */
void db_field_string(const uint8_t field[DB_BLOCK_BYTES],
                     char out[DB_BLOCK_BYTES + 1]);

void db_record_pack(const db_record *rec, uint8_t out[DB_REC_BYTES]);
void db_record_unpack(const uint8_t buf[DB_REC_BYTES], db_record *rec);
int db_check_record(const uint8_t buf[DB_REC_BYTES]);
int db_record_empty(const uint8_t buf[DB_REC_BYTES]);

void db_trailer_write(uint8_t out[DB_REC_BYTES]);
int db_check_trailer(const uint8_t buf[DB_REC_BYTES]);

/* Global record number <-> (sector, slot) mapping. */
static inline uint64_t db_rec_sector(uint64_t rec) {
    return rec / DB_DATA_SLOTS;
}
static inline uint32_t db_rec_slot(uint64_t rec) {
    return (uint32_t)(rec % DB_DATA_SLOTS);
}
static inline uint64_t db_capacity(uint64_t sectors) {
    return sectors * DB_DATA_SLOTS;
}
/* Absolute block index of `field` in record `rec`. */
static inline uint64_t db_block_of(uint64_t rec, uint32_t field) {
    return db_rec_sector(rec) * DB_SECTOR_BLOCKS
         + db_rec_slot(rec) * DB_REC_BLOCKS + field;
}
/* Absolute byte offset of record `rec`. */
static inline uint64_t db_offset_of(uint64_t rec) {
    return db_rec_sector(rec) * DB_SECTOR_BYTES
         + (uint64_t)db_rec_slot(rec) * DB_REC_BYTES;
}
/* Decompose an absolute block index into sector / slot / field. */
static inline void db_block_loc(uint64_t block, uint64_t *sector,
                                uint32_t *slot, uint32_t *field) {
    uint64_t within;
    if (sector != NULL) {
        *sector = block / DB_SECTOR_BLOCKS;
    }
    within = block % DB_SECTOR_BLOCKS;
    if (slot != NULL) {
        *slot = (uint32_t)(within / DB_REC_BLOCKS);
    }
    if (field != NULL) {
        *field = (uint32_t)(within % DB_REC_BLOCKS);
    }
}

#endif
