#include "ecos/device/at24c64.h"
#include "ecos/device/sgp30.h"
#include "ecos/driver/timer.h"

#include <assert.h>
#include <string.h>

static int probe_result = 1;
static unsigned transactions;
static unsigned writes;
static unsigned delays;
static uint8_t frames[2][2 + ECOS_AT24C64_PAGE_BYTES];
static size_t frame_sizes[2];
static ecos_err_t write_result;
static uint8_t expected_command = 0x03u;

int ecos_i2c_probe(ecos_i2c_id_t i2c, uint8_t address)
{
    assert(i2c == ECOS_I2C_DEFAULT);
    assert(address == ECOS_AT24C64_I2C_ADDRESS || address == ECOS_SGP30_I2C_ADDRESS);
    ++transactions;
    return probe_result;
}

ecos_err_t ecos_i2c_write(ecos_i2c_id_t i2c, uint8_t address,
                          const void *data, size_t size)
{
    assert(i2c == ECOS_I2C_DEFAULT);
    ++transactions;
    if (address == ECOS_SGP30_I2C_ADDRESS) {
        const uint8_t *command = data;
        assert(size == 2u && command[0] == 0x20u && command[1] == expected_command);
    } else {
        assert(address == ECOS_AT24C64_I2C_ADDRESS);
        assert(writes < 2u && size <= sizeof(frames[0]));
        memcpy(frames[writes], data, size);
        frame_sizes[writes++] = size;
    }
    return write_result;
}

ecos_err_t ecos_i2c_read(ecos_i2c_id_t i2c, uint8_t address,
                         void *data, size_t size)
{
    /* 400 ppm CO2eq and 0 ppb TVOC, each followed by its CRC-8. */
    const uint8_t sample[] = {0x01u, 0x90u, 0x4Cu, 0u, 0u, 0x81u};
    assert(i2c == ECOS_I2C_DEFAULT && address == ECOS_SGP30_I2C_ADDRESS);
    assert(size == sizeof(sample));
    ++transactions;
    memcpy(data, sample, size);
    return ECOS_OK;
}

ecos_err_t ecos_i2c_write_read(ecos_i2c_id_t i2c, uint8_t address,
                               const void *write_data, size_t write_size,
                               void *read_data, size_t read_size)
{
    const uint8_t *word = write_data;
    assert(i2c == ECOS_I2C_DEFAULT && address == ECOS_AT24C64_I2C_ADDRESS);
    ++transactions;
    assert(write_size == 2u && word[0] == 0x1Fu && word[1] == 0xFFu);
    assert(read_size == 1u);
    *(uint8_t *)read_data = 0xABu;
    return ECOS_OK;
}

ecos_err_t ecos_timer_delay_ms(ecos_timer_id_t timer, uint32_t duration_ms)
{
    assert(timer == ECOS_TIMER_DEFAULT && (duration_ms == 5u || duration_ms == 12u));
    ++delays;
    return ECOS_OK;
}

static void test_eeprom(void)
{
    const ecos_at24c64_config_t config = ECOS_AT24C64_CONFIG_DEFAULT;
    ecos_at24c64_t eeprom = {0};
    uint8_t data[ECOS_AT24C64_PAGE_BYTES] = {0};
    const uint16_t last = ECOS_AT24C64_CAPACITY_BYTES - 1u;
    const struct { uint16_t address; size_t size; } invalid[] = {
        {1u, UINT32_MAX}, {1u, SIZE_MAX}, {last, 2u},
        {ECOS_AT24C64_CAPACITY_BYTES, 1u}, {UINT16_MAX, 1u},
#if SIZE_MAX > UINT32_MAX
        {0u, (size_t)UINT32_MAX + 1u},
#endif
    };

    assert(ecos_at24c64_init(&eeprom, &config) == ECOS_OK);
    transactions = 0u;
    write_result = ECOS_ERR_IO; /* Stop even a bad page request after one frame. */
    assert(ecos_at24c64_read(&eeprom, UINT16_MAX, data, 0u) == ECOS_OK);
    assert(ecos_at24c64_write(&eeprom, UINT16_MAX, data, 0u) == ECOS_OK);
    for (size_t i = 0u; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        assert(ecos_at24c64_read(&eeprom, invalid[i].address, data, invalid[i].size)
               == ECOS_ERR_INVALID_ARGUMENT);
        assert(ecos_at24c64_write(&eeprom, invalid[i].address, data, invalid[i].size)
               == ECOS_ERR_INVALID_ARGUMENT);
    }
    assert(transactions == 0u && delays == 0u);
    write_result = ECOS_OK;

    assert(ecos_at24c64_read(&eeprom, last, data, 1u) == ECOS_OK);
    assert(data[0] == 0xABu);
    data[1] = 0xCDu;
    assert(ecos_at24c64_write(&eeprom, 31u, data, 2u) == ECOS_OK);
    assert(transactions == 3u && writes == 2u && delays == 2u);
    assert(frame_sizes[0] == 3u && frame_sizes[1] == 3u);
    assert(frames[0][0] == 0u && frames[0][1] == 31u && frames[0][2] == 0xABu);
    assert(frames[1][0] == 0u && frames[1][1] == 32u && frames[1][2] == 0xCDu);
    writes = 0u;
    assert(ecos_at24c64_write(&eeprom, last, data, 1u) == ECOS_OK);
    assert(frame_sizes[0] == 3u && frames[0][0] == 0x1Fu && frames[0][1] == 0xFFu);
}

static void check_uninitialized(ecos_sgp30_t *sensor)
{
    ecos_sgp30_air_quality_t quality;
    unsigned before = transactions;
    assert(sensor->initialized == 0u);
    assert(ecos_sgp30_measure_air_quality(sensor, &quality) == ECOS_ERR_NOT_INITIALIZED);
    assert(transactions == before);
}

static void test_sensor(void)
{
    const ecos_sgp30_config_t config = ECOS_SGP30_CONFIG_DEFAULT;
    ecos_sgp30_t sensor = {0};
    ecos_sgp30_air_quality_t quality;

    transactions = 0u;
    write_result = ECOS_ERR_IO;
    assert(ecos_sgp30_init(&sensor, &config) == ECOS_ERR_IO);
    assert(transactions == 2u);
    check_uninitialized(&sensor);

    write_result = ECOS_OK;
    assert(ecos_sgp30_init(&sensor, &config) == ECOS_OK);
    assert(sensor.initialized == 1u && transactions == 4u);
    probe_result = 0;
    assert(ecos_sgp30_init(&sensor, &config) == ECOS_ERR_NOT_FOUND);
    assert(transactions == 5u);
    check_uninitialized(&sensor);

    probe_result = 1;
    assert(ecos_sgp30_init(&sensor, &config) == ECOS_OK);
    write_result = ECOS_ERR_TIMEOUT;
    assert(ecos_sgp30_init(&sensor, &sensor.config) == ECOS_ERR_TIMEOUT);
    assert(transactions == 9u);
    check_uninitialized(&sensor);

    write_result = ECOS_OK;
    assert(ecos_sgp30_init(&sensor, &config) == ECOS_OK);
    expected_command = 0x08u;
    assert(ecos_sgp30_measure_air_quality(&sensor, &quality) == ECOS_OK);
    assert(transactions == 13u);
    assert(quality.co2_eq_ppm == 400u && quality.tvoc_ppb == 0u);
}

int main(void)
{
    test_eeprom();
    test_sensor();
    return 0;
}
