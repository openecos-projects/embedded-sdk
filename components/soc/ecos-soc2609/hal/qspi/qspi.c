#include "ecos/hal/qspi.h"
#include "ecos_soc2609_soc.h"

#define QSPI_GPIO0_MASK           ((uint32_t)0x7fu << 9)
#define QSPI_DONE_STATUS          1u
#define QSPI_WRITE_START          2u
#define QSPI_TIMEOUT              100000u
#define QSPI_FIFO_WORDS           32u

static inline uint32_t get_hw_cs(hal_qspi_cs_t cs) {
    if (cs == HAL_QSPI_CS_0) return 1 << 8;
    if (cs == HAL_QSPI_CS_1) return 2 << 8;
    return 1 << 8;
}

static void qspi_gpio_init(void)
{
    /* GPIO0[12:9]=IO, [13:14]=CS0/1, [15]=SCK; FUNC0 only. */
    REG_GPIO_0_IOFCFG |= QSPI_GPIO0_MASK;
    REG_GPIO_0_PINMUX &= ~QSPI_GPIO0_MASK;
}

static int qspi_wait_done(void)
{
    uint32_t timeout = QSPI_TIMEOUT;

    /* Upper status fields hold FIFO levels, even while the FSM is idle. */
    while ((REG_QSPI_0_STATUS & 1u) != QSPI_DONE_STATUS) {
        if (timeout-- == 0u) {
            return ECOS_ERR_TIMEOUT;
        }
    }

    return 0;
}

int hal_qspi_init(hal_qspi_port_t port, const hal_qspi_config_t *config){
    if (port != HAL_QSPI_PORT_0 || !config) return ECOS_ERR_INVALID_ARGUMENT;
    qspi_gpio_init();
    REG_QSPI_0_STATUS = 0x10u;
    REG_QSPI_0_STATUS = 0u;
    REG_QSPI_0_INTCFG = 0u;
    REG_QSPI_0_DUM = (uint32_t)0;
    REG_QSPI_0_CLKDIV = config->clkdiv; // sck = apb_clk/2(div+1)
    return 0;
}

int hal_qspi_deinit(hal_qspi_port_t port) {
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    REG_QSPI_0_STATUS = 0x10u;
    return 0;
}

/* 旧API */

int hal_qspi_write_8(hal_qspi_port_t port, uint8_t data){
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    uint32_t wdat = ((uint32_t)data) << 24;
    REG_QSPI_0_TXFIFO = wdat;
    REG_QSPI_0_LEN = 0x80000;
    REG_QSPI_0_STATUS = get_hw_cs(HAL_QSPI_CS_0) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_8_cs(hal_qspi_port_t port, uint8_t data, hal_qspi_cs_t cs){
    if (cs != HAL_QSPI_CS_0 && cs != HAL_QSPI_CS_1)
        return ECOS_ERR_UNSUPPORTED;
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    uint32_t wdat = ((uint32_t)data) << 24;
    REG_QSPI_0_TXFIFO = wdat;
    REG_QSPI_0_LEN = 0x80000;
    REG_QSPI_0_STATUS = get_hw_cs(cs) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_16(hal_qspi_port_t port, uint16_t data){
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    uint32_t wdat = ((uint32_t)data) << 16;
    REG_QSPI_0_TXFIFO = wdat;
    REG_QSPI_0_LEN = 0x100000;
    REG_QSPI_0_STATUS = get_hw_cs(HAL_QSPI_CS_0) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_16_cs(hal_qspi_port_t port, uint16_t data, hal_qspi_cs_t cs){
    if (cs != HAL_QSPI_CS_0 && cs != HAL_QSPI_CS_1)
        return ECOS_ERR_UNSUPPORTED;
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    uint32_t wdat = ((uint32_t)data) << 16;
    REG_QSPI_0_TXFIFO = wdat;
    REG_QSPI_0_LEN = 0x100000;
    REG_QSPI_0_STATUS = get_hw_cs(cs) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_32(hal_qspi_port_t port, uint32_t data){
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    REG_QSPI_0_TXFIFO = data;
    REG_QSPI_0_LEN = 0x200000;
    REG_QSPI_0_STATUS = get_hw_cs(HAL_QSPI_CS_0) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_32_repeat(hal_qspi_port_t port, uint32_t data,
                             uint32_t words)
{
    if (port != HAL_QSPI_PORT_0 || words == 0u || words > QSPI_FIFO_WORDS)
        return ECOS_ERR_INVALID_ARGUMENT;

    for (uint32_t i = 0u; i < words; i++)
        REG_QSPI_0_TXFIFO = data;

    REG_QSPI_0_LEN = (words * 32u) << 16;
    REG_QSPI_0_STATUS = get_hw_cs(HAL_QSPI_CS_0) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_32_cs(hal_qspi_port_t port, uint32_t data, hal_qspi_cs_t cs){
    if (cs != HAL_QSPI_CS_0 && cs != HAL_QSPI_CS_1)
        return ECOS_ERR_UNSUPPORTED;
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    REG_QSPI_0_TXFIFO = data;
    REG_QSPI_0_LEN = 0x200000;
    REG_QSPI_0_STATUS = get_hw_cs(cs) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_32x2(hal_qspi_port_t port, uint32_t data1, uint32_t data2){
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    REG_QSPI_0_TXFIFO = data1;
    REG_QSPI_0_TXFIFO = data2;
    REG_QSPI_0_LEN = 0x400000;
    REG_QSPI_0_STATUS = get_hw_cs(HAL_QSPI_CS_0) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_32x2_cs(hal_qspi_port_t port, uint32_t data1, uint32_t data2, hal_qspi_cs_t cs){
    if (cs != HAL_QSPI_CS_0 && cs != HAL_QSPI_CS_1)
        return ECOS_ERR_UNSUPPORTED;
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    REG_QSPI_0_TXFIFO = data1;
    REG_QSPI_0_TXFIFO = data2;
    REG_QSPI_0_LEN = 0x400000;
    REG_QSPI_0_STATUS = get_hw_cs(cs) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_32x8(hal_qspi_port_t port, uint32_t data1, uint32_t data2, uint32_t data3, uint32_t data4, uint32_t data5, uint32_t data6, uint32_t data7, uint32_t data8){
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    REG_QSPI_0_TXFIFO = data1;
    REG_QSPI_0_TXFIFO = data2;
    REG_QSPI_0_TXFIFO = data3;
    REG_QSPI_0_TXFIFO = data4;
    REG_QSPI_0_TXFIFO = data5;
    REG_QSPI_0_TXFIFO = data6;
    REG_QSPI_0_TXFIFO = data7;
    REG_QSPI_0_TXFIFO = data8;
    REG_QSPI_0_LEN = 0x1000000;
    REG_QSPI_0_STATUS = get_hw_cs(HAL_QSPI_CS_0) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_32x8_cs(hal_qspi_port_t port, uint32_t data1, uint32_t data2, uint32_t data3, uint32_t data4, uint32_t data5, uint32_t data6, uint32_t data7, uint32_t data8, hal_qspi_cs_t cs){
    if (cs != HAL_QSPI_CS_0 && cs != HAL_QSPI_CS_1)
        return ECOS_ERR_UNSUPPORTED;
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    REG_QSPI_0_TXFIFO = data1;
    REG_QSPI_0_TXFIFO = data2;
    REG_QSPI_0_TXFIFO = data3;
    REG_QSPI_0_TXFIFO = data4;
    REG_QSPI_0_TXFIFO = data5;
    REG_QSPI_0_TXFIFO = data6;
    REG_QSPI_0_TXFIFO = data7;
    REG_QSPI_0_TXFIFO = data8;
    REG_QSPI_0_LEN = 0x1000000;
    REG_QSPI_0_STATUS = get_hw_cs(cs) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_32x16(hal_qspi_port_t port, uint32_t data1, uint32_t data2, uint32_t data3, uint32_t data4, uint32_t data5, uint32_t data6, uint32_t data7, uint32_t data8,
     uint32_t data9, uint32_t data10, uint32_t data11, uint32_t data12, uint32_t data13, uint32_t data14, uint32_t data15, uint32_t data16){
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    REG_QSPI_0_TXFIFO = data1;
    REG_QSPI_0_TXFIFO = data2;
    REG_QSPI_0_TXFIFO = data3;
    REG_QSPI_0_TXFIFO = data4;
    REG_QSPI_0_TXFIFO = data5;
    REG_QSPI_0_TXFIFO = data6;
    REG_QSPI_0_TXFIFO = data7;
    REG_QSPI_0_TXFIFO = data8;
    REG_QSPI_0_TXFIFO = data9;
    REG_QSPI_0_TXFIFO = data10;
    REG_QSPI_0_TXFIFO = data11;
    REG_QSPI_0_TXFIFO = data12;
    REG_QSPI_0_TXFIFO = data13;
    REG_QSPI_0_TXFIFO = data14;
    REG_QSPI_0_TXFIFO = data15;
    REG_QSPI_0_TXFIFO = data16;
    REG_QSPI_0_LEN = 0x2000000;
    REG_QSPI_0_STATUS = get_hw_cs(HAL_QSPI_CS_0) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_32x16_cs(hal_qspi_port_t port, uint32_t data1, uint32_t data2, uint32_t data3, uint32_t data4, uint32_t data5, uint32_t data6, uint32_t data7, uint32_t data8,
     uint32_t data9, uint32_t data10, uint32_t data11, uint32_t data12, uint32_t data13, uint32_t data14, uint32_t data15, uint32_t data16, hal_qspi_cs_t cs){
    if (cs != HAL_QSPI_CS_0 && cs != HAL_QSPI_CS_1)
        return ECOS_ERR_UNSUPPORTED;
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    REG_QSPI_0_TXFIFO = data1;
    REG_QSPI_0_TXFIFO = data2;
    REG_QSPI_0_TXFIFO = data3;
    REG_QSPI_0_TXFIFO = data4;
    REG_QSPI_0_TXFIFO = data5;
    REG_QSPI_0_TXFIFO = data6;
    REG_QSPI_0_TXFIFO = data7;
    REG_QSPI_0_TXFIFO = data8;
    REG_QSPI_0_TXFIFO = data9;
    REG_QSPI_0_TXFIFO = data10;
    REG_QSPI_0_TXFIFO = data11;
    REG_QSPI_0_TXFIFO = data12;
    REG_QSPI_0_TXFIFO = data13;
    REG_QSPI_0_TXFIFO = data14;
    REG_QSPI_0_TXFIFO = data15;
    REG_QSPI_0_TXFIFO = data16;
    REG_QSPI_0_LEN = 0x2000000;
    REG_QSPI_0_STATUS = get_hw_cs(cs) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_32x32(hal_qspi_port_t port, uint32_t data1, uint32_t data2, uint32_t data3, uint32_t data4, uint32_t data5, uint32_t data6, uint32_t data7, uint32_t data8,
     uint32_t data9, uint32_t data10, uint32_t data11, uint32_t data12, uint32_t data13, uint32_t data14, uint32_t data15, uint32_t data16,
     uint32_t data17, uint32_t data18, uint32_t data19, uint32_t data20, uint32_t data21, uint32_t data22, uint32_t data23, uint32_t data24,
     uint32_t data25, uint32_t data26, uint32_t data27, uint32_t data28, uint32_t data29, uint32_t data30, uint32_t data31, uint32_t data32){
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    REG_QSPI_0_TXFIFO = data1; REG_QSPI_0_TXFIFO = data2; REG_QSPI_0_TXFIFO = data3; REG_QSPI_0_TXFIFO = data4;
    REG_QSPI_0_TXFIFO = data5; REG_QSPI_0_TXFIFO = data6; REG_QSPI_0_TXFIFO = data7; REG_QSPI_0_TXFIFO = data8;
    REG_QSPI_0_TXFIFO = data9; REG_QSPI_0_TXFIFO = data10; REG_QSPI_0_TXFIFO = data11; REG_QSPI_0_TXFIFO = data12;
    REG_QSPI_0_TXFIFO = data13; REG_QSPI_0_TXFIFO = data14; REG_QSPI_0_TXFIFO = data15; REG_QSPI_0_TXFIFO = data16;
    REG_QSPI_0_TXFIFO = data17; REG_QSPI_0_TXFIFO = data18; REG_QSPI_0_TXFIFO = data19; REG_QSPI_0_TXFIFO = data20;
    REG_QSPI_0_TXFIFO = data21; REG_QSPI_0_TXFIFO = data22; REG_QSPI_0_TXFIFO = data23; REG_QSPI_0_TXFIFO = data24;
    REG_QSPI_0_TXFIFO = data25; REG_QSPI_0_TXFIFO = data26; REG_QSPI_0_TXFIFO = data27; REG_QSPI_0_TXFIFO = data28;
    REG_QSPI_0_TXFIFO = data29; REG_QSPI_0_TXFIFO = data30; REG_QSPI_0_TXFIFO = data31; REG_QSPI_0_TXFIFO = data32;
    REG_QSPI_0_LEN = 0x4000000;
    REG_QSPI_0_STATUS = get_hw_cs(HAL_QSPI_CS_0) | QSPI_WRITE_START;
    return qspi_wait_done();
}

int hal_qspi_write_32x32_cs(hal_qspi_port_t port, uint32_t data1, uint32_t data2, uint32_t data3, uint32_t data4, uint32_t data5, uint32_t data6, uint32_t data7, uint32_t data8,
     uint32_t data9, uint32_t data10, uint32_t data11, uint32_t data12, uint32_t data13, uint32_t data14, uint32_t data15, uint32_t data16,
     uint32_t data17, uint32_t data18, uint32_t data19, uint32_t data20, uint32_t data21, uint32_t data22, uint32_t data23, uint32_t data24,
     uint32_t data25, uint32_t data26, uint32_t data27, uint32_t data28, uint32_t data29, uint32_t data30, uint32_t data31, uint32_t data32, hal_qspi_cs_t cs){
    if (cs != HAL_QSPI_CS_0 && cs != HAL_QSPI_CS_1)
        return ECOS_ERR_UNSUPPORTED;
    if (port != HAL_QSPI_PORT_0) return ECOS_ERR_INVALID_ARGUMENT;
    REG_QSPI_0_TXFIFO = data1; REG_QSPI_0_TXFIFO = data2; REG_QSPI_0_TXFIFO = data3; REG_QSPI_0_TXFIFO = data4;
    REG_QSPI_0_TXFIFO = data5; REG_QSPI_0_TXFIFO = data6; REG_QSPI_0_TXFIFO = data7; REG_QSPI_0_TXFIFO = data8;
    REG_QSPI_0_TXFIFO = data9; REG_QSPI_0_TXFIFO = data10; REG_QSPI_0_TXFIFO = data11; REG_QSPI_0_TXFIFO = data12;
    REG_QSPI_0_TXFIFO = data13; REG_QSPI_0_TXFIFO = data14; REG_QSPI_0_TXFIFO = data15; REG_QSPI_0_TXFIFO = data16;
    REG_QSPI_0_TXFIFO = data17; REG_QSPI_0_TXFIFO = data18; REG_QSPI_0_TXFIFO = data19; REG_QSPI_0_TXFIFO = data20;
    REG_QSPI_0_TXFIFO = data21; REG_QSPI_0_TXFIFO = data22; REG_QSPI_0_TXFIFO = data23; REG_QSPI_0_TXFIFO = data24;
    REG_QSPI_0_TXFIFO = data25; REG_QSPI_0_TXFIFO = data26; REG_QSPI_0_TXFIFO = data27; REG_QSPI_0_TXFIFO = data28;
    REG_QSPI_0_TXFIFO = data29; REG_QSPI_0_TXFIFO = data30; REG_QSPI_0_TXFIFO = data31; REG_QSPI_0_TXFIFO = data32;
    REG_QSPI_0_LEN = 0x4000000;
    REG_QSPI_0_STATUS = get_hw_cs(cs) | QSPI_WRITE_START;
    return qspi_wait_done();
}


/* Command/address/data operations use one CS0 transaction per call. */
#define QSPI_READ_START 1u
#define QSPI_MAX_BYTES 8191u /* SPILEN data length is a 16-bit bit count. */

static void qspi_setup(uint8_t cmd, uint8_t cmd_len, uint32_t addr,
                       uint8_t addr_len, uint16_t size, uint8_t dummy)
{
    REG_QSPI_0_CMD = cmd_len ? (uint32_t)cmd << (32u - cmd_len) : 0u;
    REG_QSPI_0_ADR = addr_len ? addr << (32u - addr_len) : 0u;
    REG_QSPI_0_LEN = ((uint32_t)size * 8u << 16) |
                     ((uint32_t)addr_len << 8) | cmd_len;
    REG_QSPI_0_DUM = dummy;
}

static int qspi_args_valid(hal_qspi_port_t port, uint8_t cmd_len,
                           uint8_t addr_len, uint16_t size)
{
    return port == HAL_QSPI_PORT_0 && cmd_len <= 8u && addr_len <= 32u &&
           size <= QSPI_MAX_BYTES;
}

int hal_qspi_send_cmd(hal_qspi_port_t port, uint8_t cmd, uint8_t cmd_len,
                      uint32_t addr, uint8_t addr_len)
{
    if (!qspi_args_valid(port, cmd_len, addr_len, 0u))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (cmd_len == 0u && addr_len == 0u)
        return ECOS_OK;
    int result = qspi_wait_done();
    if (result != ECOS_OK)
        return result;
    qspi_setup(cmd, cmd_len, addr, addr_len, 0u, 0u);
    REG_QSPI_0_STATUS = get_hw_cs(HAL_QSPI_CS_0) | QSPI_READ_START;
    return qspi_wait_done();
}

/* FIFO accepts complete words; an incomplete final word is left aligned. */
static uint16_t qspi_push(const uint8_t *data, uint16_t size)
{
    uint16_t count = size < 4u ? size : 4u;
    uint32_t word = 0u;
    for (unsigned i = 0; i < count; ++i)
        word |= (uint32_t)data[i] << (24u - 8u * i);
    REG_QSPI_0_TXFIFO = word;
    return count;
}

int hal_qspi_write(hal_qspi_port_t port, uint8_t cmd, uint8_t cmd_len,
                   uint32_t addr, uint8_t addr_len,
                   const uint8_t *tx_buf, uint16_t tx_len)
{
    if (!qspi_args_valid(port, cmd_len, addr_len, tx_len) ||
        (tx_buf == NULL && tx_len != 0u))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (tx_len == 0u)
        return hal_qspi_send_cmd(port, cmd, cmd_len, addr, addr_len);
    int result = qspi_wait_done();
    if (result != ECOS_OK)
        return result;

    uint16_t sent = 0u;
    for (unsigned i = 0; i < QSPI_FIFO_WORDS && sent < tx_len; ++i)
        sent += qspi_push(tx_buf + sent, tx_len - sent);
    qspi_setup(cmd, cmd_len, addr, addr_len, tx_len, 0u);
    REG_QSPI_0_STATUS = get_hw_cs(HAL_QSPI_CS_0) | QSPI_WRITE_START;
    uint32_t timeout = QSPI_TIMEOUT;
    while (sent < tx_len) {
        /* TX element count is bits 29:24, including the full value 32. */
        if (((REG_QSPI_0_STATUS >> 24) & 0x3fu) < QSPI_FIFO_WORDS) {
            sent += qspi_push(tx_buf + sent, tx_len - sent);
            timeout = QSPI_TIMEOUT;
        } else if (--timeout == 0u) {
            return ECOS_ERR_TIMEOUT;
        }
    }
    return qspi_wait_done();
}

int hal_qspi_read(hal_qspi_port_t port, uint8_t cmd, uint8_t cmd_len,
                  uint32_t addr, uint8_t addr_len, uint8_t dummy_cycles,
                  uint8_t *rx_buf, uint16_t rx_len)
{
    if (!qspi_args_valid(port, cmd_len, addr_len, rx_len) ||
        (rx_buf == NULL && rx_len != 0u))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (rx_len == 0u)
        return ECOS_OK;
    int result = qspi_wait_done();
    if (result != ECOS_OK)
        return result;
    qspi_setup(cmd, cmd_len, addr, addr_len, rx_len, dummy_cycles);
    REG_QSPI_0_STATUS = get_hw_cs(HAL_QSPI_CS_0) | QSPI_READ_START;
    uint32_t timeout = QSPI_TIMEOUT;
    while (rx_len != 0u) {
        /* Drain during transfer, including when all 32 RX words are full. */
        if (((REG_QSPI_0_STATUS >> 16) & 0x3fu) != 0u) {
            uint32_t word = REG_QSPI_0_RXFIFO;
            uint16_t count = rx_len < 4u ? rx_len : 4u;
            /* The final partial word is right aligned by the RTL shifter. */
            for (unsigned i = 0; i < count; ++i)
                *rx_buf++ = (uint8_t)(word >> (8u * (count - 1u - i)));
            rx_len -= count;
            timeout = QSPI_TIMEOUT;
        } else if (--timeout == 0u) {
            return ECOS_ERR_TIMEOUT;
        }
    }
    return qspi_wait_done();
}
