#include "ecos/cl1_2606/mshc.h"
#include "cl1_2606_transfer.h"

#define SD8(off)  CL1_2606_MMIO8(CL1_2606_MSHC_BASE_ADDR + (off))
#define SD16(off) CL1_2606_MMIO16(CL1_2606_MSHC_BASE_ADDR + (off))
#define SD32(off) CL1_2606_MMIO32(CL1_2606_MSHC_BASE_ADDR + (off))
#define PRESENT SD32(0x24)
#define HOST SD8(0x28)
#define CLOCK SD16(0x2c)
#define RESET SD8(0x2f)
#define NORMAL SD16(0x30)
#define ERROR SD16(0x32)
#define CMD_DONE 1u
#define DATA_DONE 2u
#define WRITE_READY 0x10u
#define READ_READY 0x20u
#define R1 0x1au
#define R1B 0x1bu
#define R2 0x09u
#define R3 0x02u
#define DATA 0x20u
#define R1_ERRORS 0xfdffe008u
#define BLOCK 512u
#define CCCR_BUS_IF 0x07u
#define CCCR_WIDTH_MASK 3u

static cl1_sd_status_t sd;
#ifdef CONFIG_BOARD_SD_WRITE_1BIT
static unsigned read_width;
#endif

cl1_sd_status_t cl1_sd_status(void) { return sd; }

static ecos_err_t fail(ecos_err_t err)
{
    sd.present = PRESENT;
    sd.normal = NORMAL;
    sd.error = ERROR;
    sd.ready = false;
    sd.operation_error = err;
    sd.reset_pending = true;
    /* Preserve evidence and require re-identification after an uncertain write. */
    if (!(RESET & 7u)) RESET = 6u;
    ecos_err_t recovery = cl1_sd_deinit();
    return recovery != ECOS_OK ? recovery : err;
}

static ecos_err_t wait_event(uint16_t mask)
{
    uint32_t start = REG_CLINT_MTIME_LOW;
    do {
        uint16_t status = NORMAL;
        if (status & 0x8000u)
            return fail((ERROR & 0x11u) ? ECOS_ERR_TIMEOUT : ECOS_ERR_IO);
        if (status & mask) {
            NORMAL = mask;
            return ECOS_OK;
        }
    } while (!cl1_elapsed_ms(start, 1000));
    return fail(ECOS_ERR_TIMEOUT);
}

static ecos_err_t command(unsigned cmd, uint32_t arg, unsigned flags, uint16_t mode)
{
    sd.command = cmd;
    sd.argument = arg;
    sd.response = 0;
    uint32_t start = REG_CLINT_MTIME_LOW;
    unsigned inhibit = (flags & DATA) || flags == R1B ? 3u : 1u;
    while (PRESENT & inhibit)
        if (cl1_elapsed_ms(start, 500)) return fail(ECOS_ERR_TIMEOUT);
    NORMAL = 0xffffu;
    ERROR = 0xffffu;
    while ((NORMAL & 0x803bu) || ERROR)
        if (cl1_elapsed_ms(start, 500)) return fail(ECOS_ERR_TIMEOUT);
    SD32(0x08) = arg;
    SD16(0x0c) = mode;
    SD16(0x0e) = (cmd << 8) | flags;
    ECOS_RETURN_ON_ERROR(wait_event(CMD_DONE));
    if (flags) sd.response = SD32(0x10);
    if (cmd == 52 || cmd == 53) {
        if (sd.response & 0xcb00u) return fail(ECOS_ERR_IO); /* R5 */
    } else if ((flags & 0x1fu) == R1 && cmd != 3 && cmd != 8 && (sd.response & R1_ERRORS))
        return fail(ECOS_ERR_IO);
    if (flags == R1B) {
        if (sd.response & R1_ERRORS) return fail(ECOS_ERR_IO);
        return wait_event(DATA_DONE);
    }
    return ECOS_OK;
}

static ecos_err_t set_clock(uint32_t hz)
{
    if (PRESENT & 3u) return ECOS_ERR_BUSY;
    CLOCK = 0;
    uint32_t actual;
    int rc = cl1_aux_clock(true, hz, &actual);
    if (rc != ECOS_OK) {
        sd.operation_error = rc;
        ecos_err_t recovery = cl1_sd_deinit();
        return recovery != ECOS_OK ? recovery : rc;
    }
    sd.clock_hz = actual;
    /* Pad CLK is driven by CRU, not by the SDHCI frequency-select field. */
    CLOCK = 1;
    uint32_t start = REG_CLINT_MTIME_LOW;
    while (!(CLOCK & 2u))
        if (cl1_elapsed_ms(start, 100)) return fail(ECOS_ERR_TIMEOUT);
    CLOCK = 7;
    return ECOS_OK;
}

ecos_err_t cl1_sd_set_clock(uint32_t hz)
{
    if (!sd.ready) return ECOS_ERR_NOT_INITIALIZED;
    if (hz < 100000u || hz > 25000000u) return ECOS_ERR_INVALID_ARGUMENT;
    if ((sd.io_caps & 0x40u) && hz > 400000u) hz = 400000u;
    return set_clock(hz);
}

/* Internal callers have validated the function and address. Only set_width
 * may change the card's bus width, in lockstep with HOST and sd.width. */
static ecos_err_t write_cmd52(unsigned fn, uint32_t addr, uint8_t value)
{
    return command(52, 0x80000000u | (fn << 28) | (addr << 9) | value, R1, 0);
}

static ecos_err_t set_width(unsigned width)
{
    if (!sd.ready) return ECOS_ERR_NOT_INITIALIZED;
    if (width != 1 && width != 4) return ECOS_ERR_INVALID_ARGUMENT;
    if (sd.io_functions) {
        if (width == 4 && (sd.io_caps & 0xc0u) == 0x40u) return ECOS_ERR_UNSUPPORTED;
        uint8_t control;
        ECOS_RETURN_ON_ERROR(cl1_sdio_readb(0, CCCR_BUS_IF, &control));
        control = (control & ~CCCR_WIDTH_MASK) | (width == 4 ? 2u : 0u);
        ECOS_RETURN_ON_ERROR(write_cmd52(0, CCCR_BUS_IF, control));
    } else {
        if (sd.width == width) return ECOS_OK;
        ECOS_RETURN_ON_ERROR(command(55, sd.rca, R1, 0));
#ifdef CONFIG_BOARD_SD_WRITE_1BIT
        if (!(sd.response & (1u << 5))) return fail(ECOS_ERR_IO); /* APP_CMD */
#endif
        ECOS_RETURN_ON_ERROR(command(6, width == 4 ? 2 : 0, R1, 0));
    }
    HOST = (HOST & ~2u) | (width == 4 ? 2u : 0u);
    if (!!(HOST & 2u) != (width == 4)) return fail(ECOS_ERR_IO);
    sd.width = width;
    return ECOS_OK;
}

ecos_err_t cl1_sd_set_width(unsigned width)
{
    ECOS_RETURN_ON_ERROR(set_width(width));
#ifdef CONFIG_BOARD_SD_WRITE_1BIT
    read_width = width;
#endif
    return ECOS_OK;
}

#ifdef CONFIG_BOARD_SD_WRITE_1BIT
/* Switch before the next data command. Never retry a completed write to
 * restore the read width. CMD52 uses the command line only. */
static ecos_err_t prepare_width(bool writing)
{
    unsigned width = writing ? 1u : read_width;
    if (sd.width != width) ECOS_RETURN_ON_ERROR(set_width(width));
    return !!(HOST & 2u) == (width == 4) ? ECOS_OK : fail(ECOS_ERR_IO);
}

static ecos_err_t wait_card_ready(void)
{
    const uint32_t dat0 = 1u << 20;
    uint32_t start = REG_CLINT_MTIME_LOW;
    while ((PRESENT & (dat0 | 2u)) != dat0)
        if (cl1_elapsed_ms(start, 1000)) return fail(ECOS_ERR_TIMEOUT);
    do {
        ECOS_RETURN_ON_ERROR(command(13, sd.rca, R1, 0));
        /* READY_FOR_DATA and CURRENT_STATE == TRAN. */
        if ((sd.response & 0x1f00u) == 0x900u) return ECOS_OK;
    } while (!cl1_elapsed_ms(start, 1000));
    return fail(ECOS_ERR_TIMEOUT);
}
#endif

ecos_err_t cl1_sd_deinit(void)
{
    sd.ready = false;
    if (sd.reset_pending) {
        uint32_t start = REG_CLINT_MTIME_LOW;
        while (RESET & 7u) {
            if (cl1_elapsed_ms(start, 100)) {
                /* Keep the clock and ownership until reset is confirmed. */
                sd.recovery_error = ECOS_ERR_TIMEOUT;
                return sd.recovery_error;
            }
        }
        cl1_dma_sync();
        sd.reset_pending = false;
    }
    CLOCK = 0;
    SD8(0x29) = 0;
    sd.clock_hz = 0;
    sd.recovery_error = cl1_aux_release(true);
    return sd.recovery_error;
}

static ecos_err_t host_init(uint32_t transfer_hz, unsigned width)
{
    if ((width != 1 && width != 4) || transfer_hz < 100000u || transfer_hz > 25000000u)
        return ECOS_ERR_INVALID_ARGUMENT;
    ECOS_RETURN_ON_ERROR(cl1_sd_deinit());
    sd = (cl1_sd_status_t){ .width = 1 };
    RESET = 7u;
    uint32_t start = REG_CLINT_MTIME_LOW;
    while (RESET & 7u)
        if (cl1_elapsed_ms(start, 100)) return fail(ECOS_ERR_TIMEOUT);
    SD8(0x29) = 0x0fu;
    SD8(0x2e) = 0x0eu;
    SD16(0x3e) = 0;
    HOST = 0xc0u; /* No removable-card detect pad on this integration. */
    SD16(0x38) = SD16(0x3a) = 0;
    SD16(0x34) = 0x3bu;
    SD16(0x36) = 0xffffu;
    ECOS_RETURN_ON_ERROR(set_clock(CL1_2606_SD_IDENT_HZ));
    start = REG_CLINT_MTIME_LOW;
    while (!cl1_elapsed_ms(start, 1)) {}
    return command(0, 0, 0, 0);
}

static ecos_err_t select_card(uint32_t transfer_hz, unsigned width)
{
    ECOS_RETURN_ON_ERROR(command(3, 0, R1, 0));
    sd.rca = sd.response & 0xffff0000u;
    if (!sd.rca || (sd.response & 0xe000u)) return fail(ECOS_ERR_IO);
    ECOS_RETURN_ON_ERROR(command(7, sd.rca, R1B, 0));
    if (!sd.io_functions && !(sd.ocr & 0x40000000u))
        ECOS_RETURN_ON_ERROR(command(16, BLOCK, R1, 0));
    sd.ready = true;
    if (sd.io_functions) ECOS_RETURN_ON_ERROR(cl1_sdio_readb(0, 8, &sd.io_caps));
    ecos_err_t rc = cl1_sd_set_width(width);
    if (!rc) rc = cl1_sd_set_clock(transfer_hz);
    if (rc != ECOS_OK && sd.ready) {
        sd.operation_error = rc;
        ECOS_RETURN_ON_ERROR(cl1_sd_deinit());
    }
    return rc;
}

ecos_err_t cl1_sd_init(uint32_t transfer_hz, unsigned width)
{
    ECOS_RETURN_ON_ERROR(host_init(transfer_hz, width));
    ECOS_RETURN_ON_ERROR(command(8, 0x1aau, R1, 0));
    if ((sd.response & 0xfffu) != 0x1aau) return fail(ECOS_ERR_UNSUPPORTED);
    uint32_t start = REG_CLINT_MTIME_LOW;
    do {
        ECOS_RETURN_ON_ERROR(command(55, 0, R1, 0));
        ECOS_RETURN_ON_ERROR(command(41, 0x40ff8000u, R3, 0));
        sd.ocr = sd.response;
        if (cl1_elapsed_ms(start, 1500)) return fail(ECOS_ERR_TIMEOUT);
    } while (!(sd.ocr & 0x80000000u));
    ECOS_RETURN_ON_ERROR(command(2, 0, R2, 0));
    return select_card(transfer_hz, width);
}

static ecos_err_t pio_block(uint8_t *rx, const uint8_t *tx, unsigned bytes)
{
    ECOS_RETURN_ON_ERROR(wait_event(rx ? READ_READY : WRITE_READY));
    while (bytes) {
        unsigned n = bytes < 4 ? bytes : 4;
        if (rx) {
            uint32_t value = SD32(0x20);
            for (unsigned i = 0; i < n; ++i) *rx++ = value >> (8 * i);
        } else {
            uint32_t value = 0;
            for (unsigned i = 0; i < n; ++i) value |= (uint32_t)*tx++ << (8 * i);
            SD32(0x20) = value;
        }
        bytes -= n;
    }
    return ECOS_OK;
}

static ecos_err_t transfer(uint32_t lba, uint8_t *rx, const uint8_t *tx,
                           uint16_t blocks, cl1_sd_mode_t mode)
{
    if (!sd.ready) return ECOS_ERR_NOT_INITIALIZED;
    if (sd.io_functions) return ECOS_ERR_INVALID_STATE;
    if (!blocks || (!rx && !tx) || (unsigned)mode > CL1_SD_SDMA)
        return ECOS_ERR_INVALID_ARGUMENT;
    bool sector_addressed = sd.ocr & 0x40000000u;
    uint32_t last = sector_addressed ? UINT32_MAX : UINT32_MAX / BLOCK;
    if (lba > last - (blocks - 1u)) return ECOS_ERR_INVALID_ARGUMENT;
    unsigned cmd = rx ? 17 : 24;
    unsigned xfer = rx ? 0x10u : 0;
    if (blocks > 1) {
        ++cmd;
        xfer |= 0x26u; /* multiblock, block count, auto CMD12 */
    }
    uintptr_t addr = (uintptr_t)(rx ? rx : tx);
    if (mode == CL1_SD_SDMA) {
        /* One physical SRAM bank cannot cross a 512 KiB SDMA boundary. */
        if (!cl1_dma_ram(addr, blocks * BLOCK) || (addr & 15u))
            return ECOS_ERR_INVALID_ARGUMENT;
    }
#ifdef CONFIG_BOARD_SD_WRITE_1BIT
    ECOS_RETURN_ON_ERROR(prepare_width(tx != 0));
#endif
    if (mode == CL1_SD_SDMA) {
        cl1_dma_sync();
        SD32(0) = addr;
        xfer |= 1u;
    }
    SD16(4) = BLOCK | (mode == CL1_SD_SDMA ? 0x7000u : 0);
    SD16(6) = blocks;
    int rc = command(cmd, sector_addressed ? lba : lba * BLOCK, R1 | DATA, xfer);
    if (mode == CL1_SD_PIO) {
        for (unsigned b = 0; !rc && b < blocks; ++b) {
            rc = pio_block(rx, tx, BLOCK);
            if (rx) rx += BLOCK;
            else tx += BLOCK;
        }
    }
    if (!rc) rc = wait_event(DATA_DONE);
    if (mode == CL1_SD_SDMA) cl1_dma_sync();
    if (!rc && blocks > 1 && SD16(6)) return fail(ECOS_ERR_IO);
#ifdef CONFIG_BOARD_SD_WRITE_1BIT
    if (!rc && tx) return wait_card_ready();
#endif
    return rc;
}

ecos_err_t cl1_sd_read(uint32_t lba, void *buffer, uint16_t blocks, cl1_sd_mode_t mode)
{
    return transfer(lba, buffer, 0, blocks, mode);
}

ecos_err_t cl1_sd_write(uint32_t lba, const void *buffer, uint16_t blocks, cl1_sd_mode_t mode)
{
    return transfer(lba, 0, buffer, blocks, mode);
}

ecos_err_t cl1_sdio_init(uint32_t transfer_hz, unsigned width)
{
    ECOS_RETURN_ON_ERROR(host_init(transfer_hz, width));
    ECOS_RETURN_ON_ERROR(command(5, 0, R3, 0)); /* R4 has no CRC or index */
    uint32_t voltage = sd.response & 0x00ff8000u;
    sd.io_functions = (sd.response >> 28) & 7u;
    if (!voltage || !sd.io_functions || (sd.response & (1u << 27)))
        return fail(ECOS_ERR_UNSUPPORTED); /* no combo card negotiation */
    uint32_t start = REG_CLINT_MTIME_LOW;
    do {
        ECOS_RETURN_ON_ERROR(command(5, voltage, R3, 0));
        sd.ocr = sd.response;
        if (cl1_elapsed_ms(start, 1500)) return fail(ECOS_ERR_TIMEOUT);
    } while (!(sd.ocr & 0x80000000u));
    return select_card(transfer_hz, width);
}

static ecos_err_t io_address(unsigned fn, uint32_t addr)
{
    if (!sd.ready) return ECOS_ERR_NOT_INITIALIZED;
    if (!sd.io_functions) return ECOS_ERR_INVALID_STATE;
    if (fn > sd.io_functions || addr > 0x1ffffu) return ECOS_ERR_INVALID_ARGUMENT;
    return ECOS_OK;
}

ecos_err_t cl1_sdio_readb(unsigned fn, uint32_t addr, uint8_t *value)
{
    if (!value) return ECOS_ERR_INVALID_ARGUMENT;
    ECOS_RETURN_ON_ERROR(io_address(fn, addr));
    ECOS_RETURN_ON_ERROR(command(52, (fn << 28) | (addr << 9), R1, 0));
    *value = sd.response;
    return ECOS_OK;
}

ecos_err_t cl1_sdio_writeb(unsigned fn, uint32_t addr, uint8_t value)
{
    ECOS_RETURN_ON_ERROR(io_address(fn, addr));
    if (fn == 0 && addr == CCCR_BUS_IF &&
        (value & CCCR_WIDTH_MASK) != (sd.width == 4 ? 2u : 0u))
        return ECOS_ERR_INVALID_ARGUMENT;
    return write_cmd52(fn, addr, value);
}

ecos_err_t cl1_sdio_enable(unsigned fn, bool enable)
{
    if (!fn) return ECOS_ERR_INVALID_ARGUMENT;
    ECOS_RETURN_ON_ERROR(io_address(fn, 0));
    uint8_t control, bit = 1u << fn;
    ECOS_RETURN_ON_ERROR(cl1_sdio_readb(0, 2, &control));
    ECOS_RETURN_ON_ERROR(cl1_sdio_writeb(0, 2, enable ? control | bit : control & ~bit));
    uint32_t start = REG_CLINT_MTIME_LOW;
    do {
        ECOS_RETURN_ON_ERROR(cl1_sdio_readb(0, 3, &control));
        if (!!(control & bit) == enable) return ECOS_OK;
    } while (!cl1_elapsed_ms(start, 1000));
    return fail(ECOS_ERR_TIMEOUT);
}

static ecos_err_t io_bytes(unsigned fn, uint32_t addr, bool inc, uint8_t *rx,
                            const uint8_t *tx, uint16_t bytes)
{
    ECOS_RETURN_ON_ERROR(io_address(fn, addr));
    if ((!rx && !tx) || !bytes || bytes > BLOCK || (inc && addr + bytes > 0x20000u))
        return ECOS_ERR_INVALID_ARGUMENT;
    /* Reject both fixed-address and incrementing writes covering BUS_IF
     * before a transfer can switch width or send any command. */
    if (tx && fn == 0 && addr <= CCCR_BUS_IF &&
        (addr == CCCR_BUS_IF || (inc && addr + bytes > CCCR_BUS_IF)))
        return ECOS_ERR_INVALID_ARGUMENT;
#ifdef CONFIG_BOARD_SD_WRITE_1BIT
    ECOS_RETURN_ON_ERROR(prepare_width(tx != 0));
#endif
    uint32_t arg = (tx ? 0x80000000u : 0u) | (fn << 28) | (inc ? 1u << 26 : 0u) |
                   (addr << 9) | (bytes & 0x1ffu);
    SD16(4) = bytes;
    SD16(6) = 1;
    ECOS_RETURN_ON_ERROR(command(53, arg, R1 | DATA, rx ? 0x10u : 0u));
    ECOS_RETURN_ON_ERROR(pio_block(rx, tx, bytes));
    return wait_event(DATA_DONE);
}

ecos_err_t cl1_sdio_read(unsigned fn, uint32_t addr, bool inc, void *buf, uint16_t bytes)
{
    return io_bytes(fn, addr, inc, buf, 0, bytes);
}

ecos_err_t cl1_sdio_write(unsigned fn, uint32_t addr, bool inc, const void *buf, uint16_t bytes)
{
    return io_bytes(fn, addr, inc, 0, buf, bytes);
}
