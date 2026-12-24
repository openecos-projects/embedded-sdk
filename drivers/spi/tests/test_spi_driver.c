#include "ecos/driver/gpio.h"
#include "ecos/driver/spi.h"
#include "ecos/hal/spi.h"

#include <assert.h>

static const ecos_spi_config_t config = ECOS_SPI_CONFIG_DEFAULT;
static ecos_err_t init_result;
static ecos_err_t deinit_result;
static ecos_err_t configure_result;
static ecos_err_t write_result;
static ecos_gpio_level_t cs;
static int init_calls;
static int deinit_calls;
static int write_calls;

int hal_spi_get_instance_count(void)
{
    return 1;
}

ecos_err_t hal_spi_init(hal_spi_id_t spi, const hal_spi_config_t *hal_config)
{
    assert(spi == 0u && hal_config->clock_hz == config.clock_hz);
    ++init_calls;
    return init_result;
}

ecos_err_t hal_spi_deinit(hal_spi_id_t spi)
{
    assert(spi == 0u);
    ++deinit_calls;
    return deinit_result;
}

ecos_err_t hal_spi_transfer_byte(hal_spi_id_t spi, uint8_t tx, uint8_t *rx)
{
    assert(spi == 0u && cs == ECOS_GPIO_LEVEL_LOW);
    *rx = tx;
    return ECOS_OK;
}

ecos_err_t ecos_gpio_configure(ecos_gpio_port_t port, uint8_t pin,
                               const ecos_gpio_config_t *gpio)
{
    assert(port == config.cs_port && pin == config.cs_pin);
    assert(gpio->direction == ECOS_GPIO_DIRECTION_OUTPUT);
    return configure_result;
}

ecos_err_t ecos_gpio_set_level(ecos_gpio_port_t port, uint8_t pin,
                               ecos_gpio_level_t level)
{
    assert(port == config.cs_port && pin == config.cs_pin);
    ++write_calls;
    if (write_result == ECOS_OK)
        cs = level;
    return write_result;
}

static void test_init_rollback(void)
{
    init_result = ECOS_ERR_UNSUPPORTED;
    assert(ecos_spi_init(0u, &config) == ECOS_ERR_UNSUPPORTED);
    init_result = ECOS_ERR_IO;
    assert(ecos_spi_init(0u, &config) == ECOS_ERR_IO);
    assert(deinit_calls == 0 && write_calls == 0);
    init_result = ECOS_OK;

    configure_result = ECOS_ERR_IO;
    assert(ecos_spi_init(0u, &config) == ECOS_ERR_IO);
    assert(deinit_calls == 1 && write_calls == 0);
    assert(ecos_spi_select(0u) == ECOS_ERR_NOT_INITIALIZED);
    configure_result = ECOS_OK;

    assert(ecos_spi_init(0u, &config) == ECOS_OK);
    write_result = ECOS_ERR_IO;
    assert(ecos_spi_init(0u, &config) == ECOS_ERR_IO);
    assert(deinit_calls == 2);
    assert(ecos_spi_select(0u) == ECOS_ERR_NOT_INITIALIZED);
    write_result = ECOS_OK;
}

static void test_cs_retry(void)
{
    uint8_t tx = 0x5Au;
    uint8_t rx = 0u;

    assert(ecos_spi_init(0u, &config) == ECOS_OK);
    write_result = ECOS_ERR_TIMEOUT;
    assert(ecos_spi_select(0u) == ECOS_ERR_TIMEOUT);
    assert(cs == ECOS_GPIO_LEVEL_HIGH);
    write_result = ECOS_OK;
    assert(ecos_spi_select(0u) == ECOS_OK);
    assert(ecos_spi_transfer(0u, &tx, &rx, 1u) == ECOS_OK && rx == tx);

    write_result = ECOS_ERR_TIMEOUT;
    assert(ecos_spi_deselect(0u) == ECOS_ERR_TIMEOUT);
    assert(cs == ECOS_GPIO_LEVEL_LOW);
    int calls = init_calls;
    assert(ecos_spi_init(0u, &config) == ECOS_ERR_BUSY && init_calls == calls);
    assert(ecos_spi_select(0u) == ECOS_ERR_BUSY);
    write_result = ECOS_OK;
    assert(ecos_spi_deselect(0u) == ECOS_OK && cs == ECOS_GPIO_LEVEL_HIGH);
    assert(ecos_spi_deinit(0u) == ECOS_OK);
}

static void test_deinit_retry(void)
{
    int calls = deinit_calls;

    assert(ecos_spi_init(0u, &config) == ECOS_OK);
    assert(ecos_spi_select(0u) == ECOS_OK);
    write_result = ECOS_ERR_IO;
    assert(ecos_spi_deinit(0u) == ECOS_ERR_IO && deinit_calls == calls);
    assert(ecos_spi_select(0u) == ECOS_ERR_BUSY);
    write_result = ECOS_OK;
    deinit_result = ECOS_ERR_TIMEOUT;
    assert(ecos_spi_deinit(0u) == ECOS_ERR_TIMEOUT && cs == ECOS_GPIO_LEVEL_HIGH);
    deinit_result = ECOS_OK;
    assert(ecos_spi_deinit(0u) == ECOS_OK);
    assert(ecos_spi_deinit(0u) == ECOS_ERR_NOT_INITIALIZED);
}

int main(void)
{
    test_init_rollback();
    test_cs_retry();
    test_deinit_retry();
    return 0;
}
