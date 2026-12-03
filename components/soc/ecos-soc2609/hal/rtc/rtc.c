#include "ecos/hal/rtc.h"
#include "ecos_soc2609_soc.h"

#include <stddef.h>

#define RTC_CTRL_CONFIG 0x01u
#define RTC_CTRL_ENABLE 0x10u
#define RTC_CTRL_ALARM_ENABLE 0x04u
#define RTC_WRITE_READY 0x02u
#define RTC_ALARM_FLAG 0x02u

static uint8_t rtc_initialized;

static int rtc_id_is_valid(hal_rtc_id_t id)
{
    return id == HAL_RTC_ID_0;
}

static ecos_err_t rtc_wait_write_ready(void)
{
    for (uint32_t timeout = 100000u; timeout != 0u; --timeout)
        if ((REG_RTC_0_SSTA & RTC_WRITE_READY) != 0u)
            return ECOS_OK;
    return ECOS_ERR_TIMEOUT;
}

ecos_err_t hal_rtc_init(hal_rtc_id_t id, const hal_rtc_config_t *config)
{
    if (!rtc_id_is_valid(id) || config == NULL || config->prescaler == 0u)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (config->prescaler > 0x100000u)
        return ECOS_ERR_UNSUPPORTED;

    REG_RTC_0_CTRL = RTC_CTRL_CONFIG;
    ecos_err_t result = rtc_wait_write_ready();
    if (result != ECOS_OK)
        return result;
    REG_RTC_0_PSCR = config->prescaler - 1u;
    REG_RTC_0_ALRM = 0xffffffffu;
    (void)REG_RTC_0_ISTA;
    REG_RTC_0_CTRL = RTC_CTRL_ENABLE |
        (config->alarm_enabled ? RTC_CTRL_ALARM_ENABLE : 0u);
    rtc_initialized = 1u;
    return ECOS_OK;
}

ecos_err_t hal_rtc_deinit(hal_rtc_id_t id)
{
    if (!rtc_id_is_valid(id))
        return ECOS_ERR_INVALID_ARGUMENT;
    REG_RTC_0_CTRL = 0u;
    rtc_initialized = 0u;
    return ECOS_OK;
}

ecos_err_t hal_rtc_get_counter(hal_rtc_id_t id, uint32_t *counter)
{
    if (!rtc_id_is_valid(id) || counter == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (!rtc_initialized)
        return ECOS_ERR_NOT_INITIALIZED;
    /* The APB slave holds PREADY low during the RTC clock-domain crossing. */
    *counter = REG_RTC_0_CNT;
    return ECOS_OK;
}

static ecos_err_t rtc_write(volatile uint32_t *reg, uint32_t value)
{
    if (!rtc_initialized)
        return ECOS_ERR_NOT_INITIALIZED;
    uint32_t control = REG_RTC_0_CTRL;
    REG_RTC_0_CTRL = RTC_CTRL_CONFIG;
    ecos_err_t result = rtc_wait_write_ready();
    if (result == ECOS_OK) {
        *reg = value;
        result = rtc_wait_write_ready();
    }
    REG_RTC_0_CTRL = control;
    return result;
}

ecos_err_t hal_rtc_set_counter(hal_rtc_id_t id, uint32_t counter)
{
    if (!rtc_id_is_valid(id))
        return ECOS_ERR_INVALID_ARGUMENT;
    return rtc_write(&REG_RTC_0_CNT, counter);
}

ecos_err_t hal_rtc_set_alarm(hal_rtc_id_t id, uint32_t alarm)
{
    if (!rtc_id_is_valid(id))
        return ECOS_ERR_INVALID_ARGUMENT;
    ecos_err_t result = rtc_write(&REG_RTC_0_ALRM, alarm);
    if (result == ECOS_OK)
        (void)REG_RTC_0_ISTA;
    return result;
}

int hal_rtc_alarm_triggered(hal_rtc_id_t id)
{
    if (!rtc_id_is_valid(id))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (!rtc_initialized)
        return ECOS_ERR_NOT_INITIALIZED;
    return (REG_RTC_0_ISTA & RTC_ALARM_FLAG) != 0u;
}
