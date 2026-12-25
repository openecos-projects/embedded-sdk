#include "ecos/arch/riscv.h"
#include "ecos/hal/i2c.h"
#include "cl1_2606_soc.h"

#define IC_REG(offset)    CL1_2606_MMIO32(CL1_2606_I2C0_BASE_ADDR + (offset))
#define IC_CON            IC_REG(0x00u)
#define IC_TAR            IC_REG(0x04u)
#define IC_DATA_CMD       IC_REG(0x10u)
#define IC_SS_SCL_HCNT    IC_REG(0x14u)
#define IC_SS_SCL_LCNT    IC_REG(0x18u)
#define IC_INTR_MASK      IC_REG(0x30u)
#define IC_RAW_INTR_STAT  IC_REG(0x34u)
#define IC_CLR_INTR       IC_REG(0x40u)
#define IC_ENABLE         IC_REG(0x6cu)
#define IC_STATUS         IC_REG(0x70u)
#define IC_RXFLR          IC_REG(0x78u)
#define IC_TX_ABRT_SOURCE IC_REG(0x80u)
#define IC_ENABLE_STATUS  IC_REG(0x9cu)
#define IC_TX_ABRT        (1u << 6)
#define IC_STOP_DET       (1u << 9)
#define IC_READ           (1u << 8)
#define IC_FIFO_DEPTH     64u
#define IC_POLL_LIMIT     1000000u

static bool initialized;

static ecos_err_t set_enabled(uint32_t enable)
{
    IC_ENABLE = enable;
    for (uint32_t remaining = IC_POLL_LIMIT; remaining; --remaining)
        if ((IC_ENABLE_STATUS & 1u) == enable)
            return ECOS_OK;
    return ECOS_ERR_TIMEOUT;
}

int hal_i2c_get_instance_count(void)
{
    return 1;
}

ecos_err_t hal_i2c_init(hal_i2c_id_t i2c, const hal_i2c_config_t *config)
{
    if (i2c != 0u || !config || config->clock_divider < 8u ||
        config->clock_divider > 0xffffu)
        return ECOS_ERR_INVALID_ARGUMENT;
    initialized = false;
    ecos_err_t result = set_enabled(0u);
    if (result != ECOS_OK)
        return result;
    IC_INTR_MASK = 0u;
    IC_CON = 0x63u;
    IC_SS_SCL_HCNT = config->clock_divider;
    IC_SS_SCL_LCNT = config->clock_divider;
    initialized = true;
    return ECOS_OK;
}

ecos_err_t hal_i2c_deinit(hal_i2c_id_t i2c)
{
    if (i2c != 0u)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (!initialized)
        return ECOS_ERR_NOT_INITIALIZED;
    initialized = false;
    return set_enabled(0u);
}

__attribute__((section(".isram.text"), noinline))
static void queue_commands(const uint16_t *commands, size_t count)
{
    ecos_riscv_irq_state_t status = ecos_riscv_irq_save();
    for (size_t index = 0; index < count; ++index)
        IC_DATA_CMD = commands[index];
    ecos_riscv_irq_restore(status);
}

static ecos_err_t transfer(hal_i2c_id_t i2c, uint8_t address,
                           const uint8_t *tx, size_t tx_size,
                           uint8_t *rx, size_t rx_size)
{
    uint16_t commands[IC_FIFO_DEPTH];
    if (i2c != 0u || address > 0x7fu)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (!initialized)
        return ECOS_ERR_NOT_INITIALIZED;
    if (tx_size > IC_FIFO_DEPTH || rx_size > IC_FIFO_DEPTH - tx_size)
        return ECOS_ERR_UNSUPPORTED;
    if (IC_STATUS & 1u)
        return ECOS_ERR_BUSY;
    for (size_t index = 0; index < tx_size; ++index)
        commands[index] = tx[index];
    for (size_t index = 0; index < rx_size; ++index)
        commands[tx_size + index] = IC_READ;
    IC_TAR = address;
    (void)IC_CLR_INTR;
    ecos_err_t result = set_enabled(1u);
    if (result == ECOS_OK) {
        queue_commands(commands, tx_size + rx_size);
        result = ECOS_ERR_TIMEOUT;
        for (uint32_t remaining = IC_POLL_LIMIT; remaining; --remaining) {
            uint32_t raw = IC_RAW_INTR_STAT;
            if (raw & IC_TX_ABRT) {
                /* Only a lone 7-bit address NACK means absent. The upper
                 * bits count flushed FIFO entries, not abort causes. */
                uint32_t causes = IC_TX_ABRT_SOURCE & 0x1ffffu;
                result = causes == 1u ? ECOS_ERR_NOT_FOUND : ECOS_ERR_IO;
                break;
            }
            if ((raw & IC_STOP_DET) && !(IC_STATUS & 1u)) {
                if (IC_RXFLR != rx_size || (raw & 0x0au)) {
                    result = ECOS_ERR_IO;
                    break;
                }
                for (size_t index = 0; index < rx_size; ++index)
                    rx[index] = (uint8_t)IC_DATA_CMD;
                result = ECOS_OK;
                break;
            }
        }
    }
    if (set_enabled(0u) != ECOS_OK) {
        initialized = false;
        return ECOS_ERR_TIMEOUT;
    }
    return result;
}

int hal_i2c_probe(hal_i2c_id_t i2c, uint8_t address)
{
    uint8_t byte;
    int result = transfer(i2c, address, NULL, 0u, &byte, 1u);
    if (result == ECOS_ERR_NOT_FOUND)
        return 0;
    return result == ECOS_OK ? 1 : result;
}

ecos_err_t hal_i2c_write(hal_i2c_id_t i2c, uint8_t address,
                         const uint8_t *data, size_t size)
{
    if (!data || !size)
        return ECOS_ERR_INVALID_ARGUMENT;
    return transfer(i2c, address, data, size, NULL, 0u);
}

ecos_err_t hal_i2c_read(hal_i2c_id_t i2c, uint8_t address,
                        uint8_t *data, size_t size)
{
    if (!data || !size)
        return ECOS_ERR_INVALID_ARGUMENT;
    return transfer(i2c, address, NULL, 0u, data, size);
}

ecos_err_t hal_i2c_write_read(hal_i2c_id_t i2c, uint8_t address,
                              const uint8_t *tx, size_t tx_size,
                              uint8_t *rx, size_t rx_size)
{
    if (!tx || !tx_size || !rx || !rx_size)
        return ECOS_ERR_INVALID_ARGUMENT;
    return transfer(i2c, address, tx, tx_size, rx, rx_size);
}
