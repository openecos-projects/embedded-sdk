#include "ecos/device/sgp30.h"
#include "ecos/device/pcf8563.h"
#include "ecos/driver/timer.h"

#include <assert.h>
#include <string.h>

static uint8_t tx[8], rx[7];
static size_t tx_size;
static uint32_t delay;
static ecos_err_t status;

int ecos_i2c_probe(ecos_i2c_id_t id, uint8_t address)
{
    assert(id == ECOS_I2C_DEFAULT && (address == 0x58 || address == 0x51));
    return 1;
}

ecos_err_t ecos_i2c_write(ecos_i2c_id_t id, uint8_t address, const void *data, size_t size)
{
    assert(id == ECOS_I2C_DEFAULT && address == (size == 8 ? 0x51 : 0x58));
    assert(size <= sizeof(tx));
    memcpy(tx, data, size);
    tx_size = size;
    delay = 0;
    return status;
}

ecos_err_t ecos_timer_delay_ms(ecos_timer_id_t timer, uint32_t duration)
{
    assert(timer == ECOS_TIMER_DEFAULT);
    delay = duration;
    return ECOS_OK;
}

ecos_err_t ecos_i2c_read(ecos_i2c_id_t id, uint8_t address, void *data, size_t size)
{
    assert(id == ECOS_I2C_DEFAULT && address == 0x58 && size == 3);
    assert(tx_size == 2 && tx[0] == 0x20 && delay == (tx[1] == 0x32 ? 220u : 10u));
    memcpy(data, rx, size);
    return ECOS_OK;
}

ecos_err_t ecos_i2c_write_read(ecos_i2c_id_t id, uint8_t address, const void *reg,
                                size_t len, void *data, size_t size)
{
    assert(id == ECOS_I2C_DEFAULT && address == 0x51 && size == 7);
    assert(len == 1 && *(const uint8_t *)reg == 2);
    memcpy(data, rx, size);
    return ECOS_OK;
}

static void test_sgp30(void)
{
    ecos_sgp30_config_t config = ECOS_SGP30_CONFIG_DEFAULT;
    ecos_sgp30_t sensor = {0};
    uint16_t value = 0;

    assert(ecos_sgp30_measure_test(&sensor, &value) == ECOS_ERR_NOT_INITIALIZED);
    status = ECOS_ERR_IO;
    assert(ecos_sgp30_init(&sensor, &config) == ECOS_ERR_IO && !sensor.initialized);
    status = ECOS_OK;
    assert(ecos_sgp30_init(&sensor, &config) == ECOS_OK);
    assert(tx[0] == 0x20 && tx[1] == 3 && delay == 10);
    assert(ecos_sgp30_read_feature_set(&sensor, NULL) == ECOS_ERR_INVALID_ARGUMENT);
    memcpy(rx, (uint8_t[]){0, 0x22, 0x65}, 3);
    assert(ecos_sgp30_read_feature_set(&sensor, &value) == ECOS_OK);
    assert(tx[1] == 0x2F && value == 0x22);
    rx[2] ^= 1;
    assert(ecos_sgp30_measure_test(&sensor, &value) == ECOS_ERR_IO && value == 0x22);
    memcpy(rx, (uint8_t[]){0xD4, 0, 0xC6}, 3);
    assert(ecos_sgp30_measure_test(&sensor, &value) == ECOS_OK);
    assert(tx[1] == 0x32 && value == 0xD400);
    assert(ecos_sgp30_set_humidity(&sensor, 0x0F80) == ECOS_OK);
    assert(tx_size == 5 && delay == 10);
    assert(memcmp(tx, (uint8_t[]){0x20, 0x61, 0x0F, 0x80, 0x62}, 5) == 0);
    assert(ecos_sgp30_set_humidity(&sensor, 0) == ECOS_OK && tx[4] == 0x81);
    status = ECOS_ERR_IO;
    assert(ecos_sgp30_set_humidity(&sensor, 0) == ECOS_ERR_IO && delay == 0);
    status = ECOS_OK;
}

static void test_pcf8563(void)
{
    ecos_pcf8563_config_t config = ECOS_PCF8563_CONFIG_DEFAULT;
    ecos_pcf8563_t rtc = {0};
    ecos_pcf8563_time_t time = {59, 58, 23, 31, 6, 12, 99};
    const uint8_t expected[] = {2, 0x59, 0x58, 0x23, 0x31, 6, 0x12, 0x99};

    assert(ecos_pcf8563_init(&rtc, &config) == ECOS_OK);
    assert(ecos_pcf8563_set_time(&rtc, &time) == ECOS_OK);
    assert(tx_size == sizeof(expected) && memcmp(tx, expected, tx_size) == 0);
    memcpy(rx, tx + 1, 7);
    rx[0] |= 0x80;
    rx[5] |= 0x80;
    memset(&time, 0, sizeof(time));
    assert(ecos_pcf8563_get_time(&rtc, &time) == ECOS_OK);
    assert(time.second == 59 && time.minute == 58 && time.hour == 23);
    assert(time.day == 31 && time.weekday == 6 && time.month == 12 && time.year == 99);
    time.year = 100;
    assert(ecos_pcf8563_set_time(&rtc, &time) == ECOS_ERR_INVALID_ARGUMENT);
    time.year = 0;
    time.weekday = 7;
    assert(ecos_pcf8563_set_time(&rtc, &time) == ECOS_ERR_INVALID_ARGUMENT);
}

int main(void)
{
    test_sgp30();
    test_pcf8563();
    return 0;
}
