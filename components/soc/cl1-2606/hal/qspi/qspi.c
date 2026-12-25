#include "ecos/hal/qspi.h"
#include "ecos/hal/spi.h"
#include "cl1_2606_soc.h"

#include <stddef.h>

/* A single DW SSI provides both APIs. QSPI frame calls use the native
 * single-lane frame size and preload the FIFO before asserting CS. */

#define QSPI_DFS_8_BIT          (7u << 16)
#define QSPI_TMOD_TX_ONLY       (1u << 8)
#define QSPI_TMOD_EEPROM_READ   (3u << 8)
#define QSPI_STATUS_BUSY        (1u << 0)
#define QSPI_STATUS_TX_NOT_FULL (1u << 1)
#define QSPI_STATUS_TX_EMPTY    (1u << 2)
#define QSPI_STATUS_RX_NOT_EMPTY (1u << 3)
#define QSPI_RISR_RX_OVERFLOW   (1u << 3)
#define QSPI_TIMEOUT            1000000u
#define QSPI_SER_CS0            (1u << 0)

/* The public driver uses zero to request the Target default. */
#define QSPI_DEFAULT_DIVIDER 10u
static uint32_t qspi_clock_divider = QSPI_DEFAULT_DIVIDER;
static enum { SSI_FREE, SSI_SPI, SSI_QSPI } owner;
static bool lsb_first;

static int qspi_port_is_valid(hal_qspi_port_t port)
{
    return port == HAL_QSPI_PORT_0;
}

/* 禁用控制器、取消片选并清除历史中断状态。 */
static void qspi_reset(void)
{
    REG_QSPI_0_SSIENR = 0u;
    REG_QSPI_0_SER = 0u;
    REG_QSPI_0_IMR = 0u;
    (void)REG_QSPI_0_ICR;
}

/* 复位后写入传输格式并重新使能控制器。 */
static void qspi_configure(uint32_t ctrlr0, uint32_t receive_frames)
{
    qspi_reset();

    REG_QSPI_0_CTRLR0 = ctrlr0;
    REG_QSPI_0_CTRLR1 = receive_frames;
    REG_QSPI_0_SPI_CTRLR0 = 0u;
    REG_QSPI_0_BAUDR = qspi_clock_divider;
    REG_QSPI_0_TXFTLR = 0u;
    REG_QSPI_0_RXFTLR = 0u;
    REG_QSPI_0_SSIENR = 1u;
}

static int qspi_wait_tx_space(void)
{
    uint32_t timeout = QSPI_TIMEOUT;

    while ((REG_QSPI_0_SR & QSPI_STATUS_TX_NOT_FULL) == 0u) {
        if (timeout-- == 0u) {
            qspi_reset();
            return ECOS_ERR_TIMEOUT;
        }
    }
    return ECOS_OK;
}

static int qspi_wait_idle(void)
{
    uint32_t timeout = QSPI_TIMEOUT;

    while (timeout != 0u) {
        uint32_t status = REG_QSPI_0_SR;

        if ((status & QSPI_STATUS_BUSY) == 0u &&
            (status & QSPI_STATUS_TX_EMPTY) != 0u)
            return ECOS_OK;
        --timeout;
    }
    qspi_reset();
    return ECOS_ERR_TIMEOUT;
}

static int qspi_wait_rx_data(void)
{
    uint32_t timeout = QSPI_TIMEOUT;

    while (timeout != 0u) {
        if ((REG_QSPI_0_RISR & QSPI_RISR_RX_OVERFLOW) != 0u) {
            qspi_reset();
            return ECOS_ERR_IO;
        }
        if ((REG_QSPI_0_SR & QSPI_STATUS_RX_NOT_EMPTY) != 0u)
            return ECOS_OK;
        --timeout;
    }
    qspi_reset();
    return ECOS_ERR_TIMEOUT;
}

/* 命令字节后跟零至四个地址字节，高字节优先写入发送 FIFO。 */
static int qspi_write_header(uint8_t cmd, uint8_t cmd_len,
                             uint32_t addr, uint8_t addr_len)
{
    uint8_t remaining;

    /* 当前轮询实现只接受一个完整命令字节。 */
    if (cmd_len != 8u)
        return ECOS_ERR_INVALID_ARGUMENT;

    REG_QSPI_0_DR = cmd;
    for (remaining = addr_len; remaining != 0u; remaining -= 8u) {
        if (qspi_wait_tx_space() != ECOS_OK)
            return ECOS_ERR_TIMEOUT;
        REG_QSPI_0_DR = (addr >> (remaining - 8u)) & 0xFFu;
    }
    return ECOS_OK;
}

static int qspi_validate_transaction(hal_qspi_port_t port,
                                     uint8_t cmd_len, uint8_t addr_len)
{
    if (!qspi_port_is_valid(port) || cmd_len != 8u ||
        addr_len > 32u || (addr_len % 8u) != 0u)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (owner == SSI_SPI) return ECOS_ERR_BUSY;
    return owner == SSI_QSPI ? ECOS_OK : ECOS_ERR_NOT_INITIALIZED;
}

int hal_qspi_init(hal_qspi_port_t port, const hal_qspi_config_t *config)
{
    if (!qspi_port_is_valid(port) || config == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    /* DesignWare BAUDR 只接受 >= 2 的偶数分频。 */
    if (config->clkdiv > 65534u || (config->clkdiv & 1u) != 0u)
        return ECOS_ERR_INVALID_ARGUMENT;

    if (owner == SSI_SPI) return ECOS_ERR_BUSY;
    owner = SSI_QSPI;
    qspi_clock_divider = config->clkdiv ? config->clkdiv : QSPI_DEFAULT_DIVIDER;
    qspi_configure(QSPI_DFS_8_BIT | QSPI_TMOD_TX_ONLY, 0u);
    return ECOS_OK;
}

int hal_qspi_deinit(hal_qspi_port_t port)
{
    if (!qspi_port_is_valid(port))
        return ECOS_ERR_INVALID_ARGUMENT;

    if (owner == SSI_SPI) return ECOS_ERR_BUSY;
    qspi_reset();
    owner = SSI_FREE;
    return ECOS_OK;
}

/* The SDK SPI driver holds a separate GPIO CS across byte transfers. SSI
 * still needs SER to start its shift engine; do not wire both CS to a slave. */
int hal_spi_get_instance_count(void) { return 1; }

ecos_err_t hal_spi_init(hal_spi_id_t id, const hal_spi_config_t *config)
{
    if (id || !config || !config->clock_hz || (unsigned)config->mode > HAL_SPI_MODE_3 ||
        (unsigned)config->bit_order > HAL_SPI_BIT_ORDER_LSB_FIRST)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (owner == SSI_QSPI) return ECOS_ERR_BUSY;
    uint32_t clock = cl1_2606_clock_hz(REG_CRU_CLK_STATUS1 & (1u << 12), REG_CRU_CLK_DIV2 >> 24);
    if (!clock) return ECOS_ERR_INVALID_STATE;
    uint32_t div = ((clock - 1u) / config->clock_hz + 2u) & ~1u;
    if (div > 65534u) return ECOS_ERR_UNSUPPORTED;
    qspi_clock_divider = div;
    lsb_first = config->bit_order == HAL_SPI_BIT_ORDER_LSB_FIRST;
    qspi_configure(QSPI_DFS_8_BIT | ((uint32_t)config->mode << 6), 0);
    owner = SSI_SPI;
    return ECOS_OK;
}

ecos_err_t hal_spi_deinit(hal_spi_id_t id)
{
    if (id) return ECOS_ERR_INVALID_ARGUMENT;
    if (owner != SSI_SPI) return ECOS_ERR_NOT_INITIALIZED;
    qspi_reset();
    owner = SSI_FREE;
    return ECOS_OK;
}

static uint8_t wire_byte(uint8_t value)
{
    if (!lsb_first) return value;
    value = (value >> 4) | (value << 4);
    value = ((value & 0xccu) >> 2) | ((value & 0x33u) << 2);
    return ((value & 0xaau) >> 1) | ((value & 0x55u) << 1);
}

ecos_err_t hal_spi_transfer_byte(hal_spi_id_t id, uint8_t tx, uint8_t *rx)
{
    if (id || !rx) return ECOS_ERR_INVALID_ARGUMENT;
    if (owner != SSI_SPI) return ECOS_ERR_NOT_INITIALIZED;
    int rc = qspi_wait_tx_space();
    if (rc) {
        qspi_configure(REG_QSPI_0_CTRLR0, 0);
        return rc;
    }
    REG_QSPI_0_DR = wire_byte(tx);
    REG_QSPI_0_SER = QSPI_SER_CS0;
    rc = qspi_wait_rx_data();
    if (!rc) {
        uint8_t byte = wire_byte(REG_QSPI_0_DR);
        rc = qspi_wait_idle();
        if (!rc) *rx = byte;
    }
    REG_QSPI_0_SER = 0;
    if (rc) qspi_configure(REG_QSPI_0_CTRLR0, 0);
    return rc;
}

/* The synthesized FIFO holds 128 frames. Streaming past its end could
 * deassert CS if software cannot refill it fast enough, especially from XIP. */
#define SSI_FIFO_DEPTH 128u
static int qspi_frames(hal_qspi_port_t port, hal_qspi_cs_t cs, unsigned bits,
                       const uint32_t *data, unsigned count, bool repeat)
{
    int rc = qspi_validate_transaction(port, 8, 0);
    if (rc) return rc;
    if (!count) return ECOS_ERR_INVALID_ARGUMENT;
    if (count > SSI_FIFO_DEPTH || (cs != HAL_QSPI_CS_0 && cs != HAL_QSPI_CS_1))
        return ECOS_ERR_UNSUPPORTED;
    qspi_configure(((bits - 1u) << 16) | QSPI_TMOD_TX_ONLY, 0);
    for (unsigned i = 0; i < count; ++i) {
        rc = qspi_wait_tx_space();
        if (rc) return rc;
        REG_QSPI_0_DR = data[repeat ? 0 : i];
    }
    REG_QSPI_0_SER = cs == HAL_QSPI_CS_0 ? 1u : 2u;
    rc = qspi_wait_idle();
    REG_QSPI_0_SER = 0;
    return rc;
}

int hal_qspi_write_8(hal_qspi_port_t port, uint8_t data)
{
    const uint32_t frame = data;
    return qspi_frames(port, HAL_QSPI_CS_0, 8, &frame, 1, false);
}

int hal_qspi_write_16(hal_qspi_port_t port, uint16_t data)
{
    const uint32_t frame = data;
    return qspi_frames(port, HAL_QSPI_CS_0, 16, &frame, 1, false);
}

int hal_qspi_write_32(hal_qspi_port_t port, uint32_t data)
{
    const uint32_t frame = data;
    return qspi_frames(port, HAL_QSPI_CS_0, 32, &frame, 1, false);
}

int hal_qspi_write_32_repeat(hal_qspi_port_t port, uint32_t data,
                             uint32_t words)
{
    const uint32_t frame = data;
    return qspi_frames(port, HAL_QSPI_CS_0, 32, &frame, words, true);
}

int hal_qspi_write_32x2(hal_qspi_port_t port, uint32_t data1, uint32_t data2)
{
    const uint32_t frames[] = {
        data1, data2
    };
    return qspi_frames(port, HAL_QSPI_CS_0, 32, frames, 2, false);
}

int hal_qspi_write_32x8(hal_qspi_port_t port, uint32_t data1, uint32_t data2,
                        uint32_t data3, uint32_t data4, uint32_t data5,
                        uint32_t data6, uint32_t data7, uint32_t data8)
{
    const uint32_t frames[] = {
        data1, data2, data3, data4, data5, data6, data7, data8
    };
    return qspi_frames(port, HAL_QSPI_CS_0, 32, frames, 8, false);
}

int hal_qspi_write_32x16(hal_qspi_port_t port, uint32_t data1, uint32_t data2,
                         uint32_t data3, uint32_t data4, uint32_t data5,
                         uint32_t data6, uint32_t data7, uint32_t data8,
                         uint32_t data9, uint32_t data10, uint32_t data11,
                         uint32_t data12, uint32_t data13, uint32_t data14,
                         uint32_t data15, uint32_t data16)
{
    const uint32_t frames[] = {
        data1, data2, data3, data4, data5, data6, data7, data8,
        data9, data10, data11, data12, data13, data14, data15, data16
    };
    return qspi_frames(port, HAL_QSPI_CS_0, 32, frames, 16, false);
}

int hal_qspi_write_32x32(hal_qspi_port_t port, uint32_t data1, uint32_t data2,
                         uint32_t data3, uint32_t data4, uint32_t data5,
                         uint32_t data6, uint32_t data7, uint32_t data8,
                         uint32_t data9, uint32_t data10, uint32_t data11,
                         uint32_t data12, uint32_t data13, uint32_t data14,
                         uint32_t data15, uint32_t data16, uint32_t data17,
                         uint32_t data18, uint32_t data19, uint32_t data20,
                         uint32_t data21, uint32_t data22, uint32_t data23,
                         uint32_t data24, uint32_t data25, uint32_t data26,
                         uint32_t data27, uint32_t data28, uint32_t data29,
                         uint32_t data30, uint32_t data31, uint32_t data32)
{
    const uint32_t frames[] = {
        data1, data2, data3, data4, data5, data6, data7, data8,
        data9, data10, data11, data12, data13, data14, data15, data16,
        data17, data18, data19, data20, data21, data22, data23, data24,
        data25, data26, data27, data28, data29, data30, data31, data32
    };
    return qspi_frames(port, HAL_QSPI_CS_0, 32, frames, 32, false);
}

int hal_qspi_write_8_cs(hal_qspi_port_t port, uint8_t data, hal_qspi_cs_t cs)
{
    const uint32_t frame = data;
    return qspi_frames(port, cs, 8, &frame, 1, false);
}

int hal_qspi_write_16_cs(hal_qspi_port_t port, uint16_t data,
                         hal_qspi_cs_t cs)
{
    const uint32_t frame = data;
    return qspi_frames(port, cs, 16, &frame, 1, false);
}

int hal_qspi_write_32_cs(hal_qspi_port_t port, uint32_t data,
                         hal_qspi_cs_t cs)
{
    const uint32_t frame = data;
    return qspi_frames(port, cs, 32, &frame, 1, false);
}

int hal_qspi_write_32x2_cs(hal_qspi_port_t port, uint32_t data1,
                           uint32_t data2, hal_qspi_cs_t cs)
{
    const uint32_t frames[] = {
        data1, data2
    };
    return qspi_frames(port, cs, 32, frames, 2, false);
}

int hal_qspi_write_32x8_cs(hal_qspi_port_t port, uint32_t data1,
                           uint32_t data2, uint32_t data3, uint32_t data4,
                           uint32_t data5, uint32_t data6, uint32_t data7,
                           uint32_t data8, hal_qspi_cs_t cs)
{
    const uint32_t frames[] = {
        data1, data2, data3, data4, data5, data6, data7, data8
    };
    return qspi_frames(port, cs, 32, frames, 8, false);
}

int hal_qspi_write_32x16_cs(hal_qspi_port_t port, uint32_t data1,
                            uint32_t data2, uint32_t data3, uint32_t data4,
                            uint32_t data5, uint32_t data6, uint32_t data7,
                            uint32_t data8, uint32_t data9, uint32_t data10,
                            uint32_t data11, uint32_t data12, uint32_t data13,
                            uint32_t data14, uint32_t data15, uint32_t data16,
                            hal_qspi_cs_t cs)
{
    const uint32_t frames[] = {
        data1, data2, data3, data4, data5, data6, data7, data8,
        data9, data10, data11, data12, data13, data14, data15, data16
    };
    return qspi_frames(port, cs, 32, frames, 16, false);
}

int hal_qspi_write_32x32_cs(hal_qspi_port_t port, uint32_t data1,
                            uint32_t data2, uint32_t data3, uint32_t data4,
                            uint32_t data5, uint32_t data6, uint32_t data7,
                            uint32_t data8, uint32_t data9, uint32_t data10,
                            uint32_t data11, uint32_t data12, uint32_t data13,
                            uint32_t data14, uint32_t data15, uint32_t data16,
                            uint32_t data17, uint32_t data18, uint32_t data19,
                            uint32_t data20, uint32_t data21, uint32_t data22,
                            uint32_t data23, uint32_t data24, uint32_t data25,
                            uint32_t data26, uint32_t data27, uint32_t data28,
                            uint32_t data29, uint32_t data30, uint32_t data31,
                            uint32_t data32, hal_qspi_cs_t cs)
{
    const uint32_t frames[] = {
        data1, data2, data3, data4, data5, data6, data7, data8,
        data9, data10, data11, data12, data13, data14, data15, data16,
        data17, data18, data19, data20, data21, data22, data23, data24,
        data25, data26, data27, data28, data29, data30, data31, data32
    };
    return qspi_frames(port, cs, 32, frames, 32, false);
}

/* ---- 命令/地址事务（QSPI 协议族）---- */

int hal_qspi_send_cmd(hal_qspi_port_t port,
                      uint8_t cmd, uint8_t cmd_len,
                      uint32_t addr, uint8_t addr_len)
{
    int result;

    result = qspi_validate_transaction(port, cmd_len, addr_len);
    if (result != ECOS_OK)
        return result;

    qspi_configure(QSPI_DFS_8_BIT | QSPI_TMOD_TX_ONLY, 0u);
    result = qspi_write_header(cmd, cmd_len, addr, addr_len);
    if (result != ECOS_OK)
        return result;

    REG_QSPI_0_SER = QSPI_SER_CS0;
    result = qspi_wait_idle();
    REG_QSPI_0_SER = 0u;
    return result;
}

int hal_qspi_write(hal_qspi_port_t port,
                   uint8_t cmd, uint8_t cmd_len,
                   uint32_t addr, uint8_t addr_len,
                   const uint8_t *tx_buf, uint16_t tx_len)
{
    uint16_t index;
    int result;

    result = qspi_validate_transaction(port, cmd_len, addr_len);
    if (result != ECOS_OK)
        return result;
    if (tx_len != 0u && tx_buf == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (tx_len == 0u)
        return hal_qspi_send_cmd(port, cmd, cmd_len, addr, addr_len);
    if (tx_len > SSI_FIFO_DEPTH - 1u - addr_len / 8u) return ECOS_ERR_UNSUPPORTED;

    qspi_configure(QSPI_DFS_8_BIT | QSPI_TMOD_TX_ONLY, 0u);
    result = qspi_write_header(cmd, cmd_len, addr, addr_len);
    if (result != ECOS_OK)
        return result;

    for (index = 0u; index < tx_len; ++index) {
        result = qspi_wait_tx_space();
        if (result != ECOS_OK) {
            REG_QSPI_0_SER = 0u;
            return result;
        }
        REG_QSPI_0_DR = tx_buf[index];
    }
    REG_QSPI_0_SER = QSPI_SER_CS0;
    result = qspi_wait_idle();
    REG_QSPI_0_SER = 0u;
    return result;
}

int hal_qspi_read(hal_qspi_port_t port,
                  uint8_t cmd, uint8_t cmd_len,
                  uint32_t addr, uint8_t addr_len,
                  uint8_t dummy_cycles,
                  uint8_t *rx_buf, uint16_t rx_len)
{
    uint16_t index;
    uint8_t cycles;
    int result;

    result = qspi_validate_transaction(port, cmd_len, addr_len);
    if (result != ECOS_OK)
        return result;
    if (rx_buf == NULL || rx_len == 0u || (dummy_cycles % 8u) != 0u)
        return ECOS_ERR_INVALID_ARGUMENT;

    qspi_configure(QSPI_DFS_8_BIT | QSPI_TMOD_EEPROM_READ,
                   (uint32_t)rx_len - 1u);
    result = qspi_write_header(cmd, cmd_len, addr, addr_len);
    if (result != ECOS_OK)
        return result;

    /* 用零字节产生调用方要求的完整 dummy 字节。 */
    for (cycles = dummy_cycles; cycles != 0u; cycles -= 8u) {
        result = qspi_wait_tx_space();
        if (result != ECOS_OK)
            return result;
        REG_QSPI_0_DR = 0u;
    }

    REG_QSPI_0_SER = QSPI_SER_CS0;
    for (index = 0u; index < rx_len; ++index) {
        result = qspi_wait_rx_data();
        if (result != ECOS_OK) {
            REG_QSPI_0_SER = 0u;
            return result;
        }
        rx_buf[index] = (uint8_t)REG_QSPI_0_DR;
    }

    result = qspi_wait_idle();
    REG_QSPI_0_SER = 0u;
    return result;
}
