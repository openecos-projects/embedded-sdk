#include "ecos/hal/i2c.h"
#include "ecos/hal/internal/i2c_poll.h"
#include "ysyx_2611_soc.h"

#include <stddef.h>
#include <stdint.h>

#define ECOS_YSYX_2611_I2C_COUNT 1u
#define I2C_GPIO1_SCL_PIN 2u
#define I2C_GPIO1_SDA_PIN 3u
#define I2C_GPIO1_PINS (((uint32_t)1u << I2C_GPIO1_SCL_PIN) | \
                        ((uint32_t)1u << I2C_GPIO1_SDA_PIN))
#define I2C_CONTROL_ENABLE 0x80u
#define I2C_COMMAND_START_WRITE 0x90u
#define I2C_COMMAND_WRITE 0x10u
#define I2C_COMMAND_READ 0x20u
#define I2C_COMMAND_STOP 0x40u
#define I2C_COMMAND_STOP_READ 0x68u
#define I2C_COMMAND_ACK_STATUS 0x01u
#define I2C_TRANSFER_TIMEOUT 100000u

static uint8_t i2c_initialized[ECOS_YSYX_2611_I2C_COUNT];

static int i2c_id_is_valid(hal_i2c_id_t i2c)
{
    return i2c < ECOS_YSYX_2611_I2C_COUNT;
}

static void i2c_configure_pins(void)
{
    REG_GPIO_1_IOFCFG |= I2C_GPIO1_PINS;
    REG_GPIO_1_PINMUX &= ~I2C_GPIO1_PINS;
}

static uint32_t i2c_read_status(void)
{
    return REG_I2C_0_SR;
}

static ecos_err_t i2c_wait_for_transfer(int check_ack)
{
    /* IF is sticky, even when the first read follows completion. */
    return i2c_poll_status(i2c_read_status, I2C_STATUS_COMPLETE,
                           I2C_STATUS_COMPLETE, I2C_TRANSFER_TIMEOUT, check_ack);
}

static ecos_err_t i2c_wait_idle(void)
{
    return i2c_poll_status(i2c_read_status, I2C_STATUS_BUSY,
                           0u, I2C_TRANSFER_TIMEOUT, 0);
}

static ecos_err_t i2c_stop(void)
{
    REG_I2C_0_CMD = I2C_COMMAND_STOP | I2C_COMMAND_ACK_STATUS;
    return i2c_wait_idle();
}

static ecos_err_t i2c_send_byte(uint8_t value, uint8_t command)
{
    REG_I2C_0_TXR = value;
    REG_I2C_0_CMD = I2C_COMMAND_ACK_STATUS;
    REG_I2C_0_CMD = command;
    return i2c_wait_for_transfer(1);
}

static ecos_err_t i2c_receive_byte(uint8_t command, uint8_t *value)
{
    ecos_err_t result;

    if (value == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;

    REG_I2C_0_CMD = I2C_COMMAND_ACK_STATUS;
    REG_I2C_0_CMD = command;
    result = i2c_wait_for_transfer(0);
    if (result != ECOS_OK)
        return result;
    *value = REG_I2C_0_RXR;
    return ECOS_OK;
}

static ecos_err_t i2c_start(uint8_t address, uint8_t read_direction)
{
    return i2c_send_byte(
        (uint8_t)((address << 1) | (read_direction != 0u ? 1u : 0u)),
        I2C_COMMAND_START_WRITE
    );
}

int hal_i2c_get_instance_count(void)
{
    return (int)ECOS_YSYX_2611_I2C_COUNT;
}

ecos_err_t hal_i2c_init(hal_i2c_id_t i2c,
                        const hal_i2c_config_t *config)
{
    if (!i2c_id_is_valid(i2c) || config == NULL ||
        config->clock_divider == 0u)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (config->clock_divider > 65536u)
        return ECOS_ERR_UNSUPPORTED;

    i2c_configure_pins();
    REG_I2C_0_CTRL = 0u;
    REG_I2C_0_PSCR = config->clock_divider - 1u;
    REG_I2C_0_CTRL = I2C_CONTROL_ENABLE;
    i2c_initialized[i2c] = 1u;
    return ECOS_OK;
}

ecos_err_t hal_i2c_deinit(hal_i2c_id_t i2c)
{
    ecos_err_t result;

    if (!i2c_id_is_valid(i2c))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (i2c_initialized[i2c] == 0u)
        return ECOS_ERR_NOT_INITIALIZED;

    result = i2c_stop();
    REG_I2C_0_CTRL = 0u;
    i2c_initialized[i2c] = 0u;
    return result;
}

int hal_i2c_probe(hal_i2c_id_t i2c, uint8_t address)
{
    ecos_err_t result;

    if (!i2c_id_is_valid(i2c) || address > 0x7fu)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (i2c_initialized[i2c] == 0u)
        return ECOS_ERR_NOT_INITIALIZED;
    if ((REG_I2C_0_SR & I2C_STATUS_BUSY) != 0u)
        return ECOS_ERR_BUSY;

    result = i2c_start(address, 0u);
    if (result == ECOS_ERR_NOT_FOUND) {
        result = i2c_stop();
        return result == ECOS_OK ? 0 : result;
    }
    if (result != ECOS_OK) {
        (void)i2c_stop();
        return result;
    }
    result = i2c_stop();
    return result == ECOS_OK ? 1 : result;
}

static ecos_err_t i2c_check_transfer_args(hal_i2c_id_t i2c,
                                          uint8_t address)
{
    if (!i2c_id_is_valid(i2c) || address > 0x7fu)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (i2c_initialized[i2c] == 0u)
        return ECOS_ERR_NOT_INITIALIZED;
    if ((REG_I2C_0_SR & I2C_STATUS_BUSY) != 0u)
        return ECOS_ERR_BUSY;
    return ECOS_OK;
}

ecos_err_t hal_i2c_write(hal_i2c_id_t i2c,
                         uint8_t address,
                         const uint8_t *data,
                         size_t size)
{
    ecos_err_t result;
    size_t index;

    if (data == NULL || size == 0u)
        return ECOS_ERR_INVALID_ARGUMENT;
    result = i2c_check_transfer_args(i2c, address);
    if (result != ECOS_OK)
        return result;

    result = i2c_start(address, 0u);
    if (result != ECOS_OK)
        goto fail;
    for (index = 0u; index < size; ++index) {
        result = i2c_send_byte(data[index], I2C_COMMAND_WRITE);
        if (result != ECOS_OK)
            goto fail;
    }
    return i2c_stop();

fail:
    (void)i2c_stop();
    return result;
}

ecos_err_t hal_i2c_read(hal_i2c_id_t i2c,
                        uint8_t address,
                        uint8_t *data,
                        size_t size)
{
    ecos_err_t result;
    size_t index;

    if (data == NULL || size == 0u)
        return ECOS_ERR_INVALID_ARGUMENT;
    result = i2c_check_transfer_args(i2c, address);
    if (result != ECOS_OK)
        return result;

    result = i2c_start(address, 1u);
    if (result != ECOS_OK)
        goto fail;
    for (index = 0u; index < size; ++index) {
        const uint8_t command = index + 1u == size ?
                                I2C_COMMAND_STOP_READ : I2C_COMMAND_READ;
        result = i2c_receive_byte(command, &data[index]);
        if (result != ECOS_OK)
            goto fail;
    }
    return i2c_wait_idle();

fail:
    (void)i2c_stop();
    return result;
}

ecos_err_t hal_i2c_write_read(hal_i2c_id_t i2c,
                              uint8_t address,
                              const uint8_t *write_data,
                              size_t write_size,
                              uint8_t *read_data,
                              size_t read_size)
{
    ecos_err_t result;
    size_t index;

    if (write_data == NULL || write_size == 0u ||
        read_data == NULL || read_size == 0u)
        return ECOS_ERR_INVALID_ARGUMENT;
    result = i2c_check_transfer_args(i2c, address);
    if (result != ECOS_OK)
        return result;

    result = i2c_start(address, 0u);
    if (result != ECOS_OK)
        goto fail;
    for (index = 0u; index < write_size; ++index) {
        result = i2c_send_byte(write_data[index], I2C_COMMAND_WRITE);
        if (result != ECOS_OK)
            goto fail;
    }

    result = i2c_start(address, 1u);
    if (result != ECOS_OK)
        goto fail;
    for (index = 0u; index < read_size; ++index) {
        const uint8_t command = index + 1u == read_size ?
                                I2C_COMMAND_STOP_READ : I2C_COMMAND_READ;
        result = i2c_receive_byte(command, &read_data[index]);
        if (result != ECOS_OK)
            goto fail;
    }
    return i2c_wait_idle();

fail:
    (void)i2c_stop();
    return result;
}
