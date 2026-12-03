#include "ecos/hal/crc.h"
#include "hal_crc.h"
#include "ecos_soc2609_soc.h"

#include <stddef.h>

#define CRC_CTRL_ENABLE         ((uint32_t)0x1u << 0)
#define CRC_CTRL_WORD_SIZE      ((uint32_t)0x3u << 5)
#define CRC_CTRL_MODE_SHIFT     3u
#define CRC_MODE_MAX            3u

static uint32_t crc_accumulator;
static uint32_t crc_xor_out;
static uint32_t crc_mask;
static uint8_t crc_initialized;

static int crc_id_is_valid(hal_crc_id_t id)
{
    return id == HAL_CRC_ID_0;
}

ecos_err_t hal_crc_init(hal_crc_id_t id, const hal_crc_config_t *config)
{
    if (!crc_id_is_valid(id) || config == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (config->mode > CRC_MODE_MAX)
        return ECOS_ERR_INVALID_ARGUMENT;

    REG_CRC_0_CTRL = 0u;
    REG_CRC_0_INIT = config->init_value;
    REG_CRC_0_XORV = config->xor_out;
    crc_accumulator = config->init_value;
    crc_xor_out = config->xor_out;
    crc_mask = config->mode == 0u ? 0xffu :
               config->mode == 3u ? 0xffffffffu : 0xffffu;
    crc_initialized = 1u;
    REG_CRC_0_CTRL = CRC_CTRL_ENABLE | CRC_CTRL_WORD_SIZE |
                     ((uint32_t)config->mode << CRC_CTRL_MODE_SHIFT);
    return ECOS_OK;
}

ecos_err_t hal_crc_deinit(hal_crc_id_t id)
{
    if (!crc_id_is_valid(id))
        return ECOS_ERR_INVALID_ARGUMENT;

    REG_CRC_0_CTRL = 0u;
    crc_initialized = 0u;
    return ECOS_OK;
}

ecos_err_t hal_crc_feed(hal_crc_id_t id, uint32_t word)
{
    if (!crc_id_is_valid(id))
        return ECOS_ERR_INVALID_ARGUMENT;

    if (!crc_initialized)
        return ECOS_ERR_NOT_INITIALIZED;
    /* RTL reloads INIT on every word. Carry the unfinalized CRC in software. */
    (void)REG_CRC_0_STAT;
    REG_CRC_0_INIT = crc_accumulator;
    REG_CRC_0_DATA = word;
    for (uint32_t timeout = 100000u; timeout != 0u; --timeout) {
        if ((REG_CRC_0_STAT & 1u) != 0u) {
            crc_accumulator = (REG_CRC_0_DATA ^ crc_xor_out) & crc_mask;
            return ECOS_OK;
        }
    }
    return ECOS_ERR_TIMEOUT;
}

ecos_err_t hal_crc_read(hal_crc_id_t id, uint32_t *result)
{
    if (!crc_id_is_valid(id) || result == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;

    if (!crc_initialized)
        return ECOS_ERR_NOT_INITIALIZED;
    *result = REG_CRC_0_DATA & crc_mask;
    return ECOS_OK;
}

/* ---- SDK 2.x compatibility API ---- */

void hal_crc_set_ctrl(uint32_t val) {
    REG_CRC_0_CTRL = val;
}

void hal_crc_set_init(uint32_t val) {
    REG_CRC_0_INIT = val;
}

void hal_crc_set_xorv(uint32_t val) {
    REG_CRC_0_XORV = val;
}

void hal_crc_set_data(uint32_t val) {
    REG_CRC_0_DATA = val;
}

uint32_t hal_crc_get_val(void) {
    return REG_CRC_0_DATA;
}
