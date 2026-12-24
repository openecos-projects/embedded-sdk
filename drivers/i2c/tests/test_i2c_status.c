/* Feed each real HAL a controlled SR sequence through the public driver. */
#include "ecos/driver/i2c.h"

#include <assert.h>

uint32_t i2c_test_registers[7];
static const uint8_t *samples;
static size_t count;
static size_t reads;

uint32_t i2c_test_status(void)
{
    size_t index = reads++;
    return samples[index < count ? index : count - 1u];
}

static void feed(const uint8_t *seq, size_t n)
{
    samples = seq;
    count = n;
    reads = 0u;
}

#define FEED(seq) feed(seq, sizeof(seq))

#if defined(TEST_I2C_DONE)
#define TRANSFER(end) ((end) | 0x01u) /* sticky IF */
#elif defined(TEST_I2C_DONE_TIP)
#define TRANSFER(end) 0x03u, ((end) | 0x01u) /* IF then TIP clear */
#else
#define TRANSFER(end) 0x02u, (end) /* TIP set then clear */
#endif

int main(void)
{
    const ecos_i2c_config_t config = ECOS_I2C_CONFIG_DEFAULT;
    const uint8_t ack[] = {0u, TRANSFER(0u), 0x40u, 0u};
    const uint8_t nack[] = {0u, TRANSFER(0x80u), 0u};
    const uint8_t lost[] = {0u, TRANSFER(0x20u), 0u};
    const uint8_t lost_early[] = {0u, 0x22u, 0u};
    const uint8_t lost_stop[] = {0u, TRANSFER(0u), 0x40u, 0x20u, 0u};
    const uint8_t lost_nack_stop[] = {0u, TRANSFER(0x80u), 0x20u, 0u};
    const uint8_t lost_data[] = {0u, TRANSFER(0u), TRANSFER(0x20u), 0u};
    const uint8_t lost_restart[] = {
        0u, TRANSFER(0u), TRANSFER(0u), TRANSFER(0x20u), 0u
    };
    const uint8_t busy[] = {0x40u};
    const uint8_t timeout[] = {0u};
    uint8_t data = 0x5Au;

    assert(ecos_i2c_init(0u, &config) == ECOS_OK);
    FEED(ack);
    assert(ecos_i2c_probe(0u, 0x55u) == 1 && reads == sizeof(ack));
    FEED(nack);
    assert(ecos_i2c_probe(0u, 0x55u) == 0 && reads == sizeof(nack));
    FEED(lost);
    assert(ecos_i2c_probe(0u, 0x55u) == ECOS_ERR_IO);
    FEED(lost_early);
    assert(ecos_i2c_probe(0u, 0x55u) == ECOS_ERR_IO);
    FEED(lost_stop);
    assert(ecos_i2c_probe(0u, 0x55u) == ECOS_ERR_IO);
    FEED(lost_nack_stop);
    assert(ecos_i2c_probe(0u, 0x55u) == ECOS_ERR_IO);
    FEED(lost_data);
    assert(ecos_i2c_write(0u, 0x55u, &data, 1u) == ECOS_ERR_IO);
    FEED(lost_data);
    assert(ecos_i2c_read(0u, 0x55u, &data, 1u) == ECOS_ERR_IO);
    assert(data == 0x5Au);
    FEED(lost_restart);
    assert(ecos_i2c_write_read(0u, 0x55u, &data, 1u, &data, 1u) == ECOS_ERR_IO);
    FEED(busy);
    assert(ecos_i2c_probe(0u, 0x55u) == ECOS_ERR_BUSY);
    FEED(timeout);
    assert(ecos_i2c_probe(0u, 0x55u) == ECOS_ERR_TIMEOUT);
    return 0;
}
