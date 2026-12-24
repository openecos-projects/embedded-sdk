#ifndef CH32V103_CLOCK_INTERNAL_H
#define CH32V103_CLOCK_INTERNAL_H

#include <stdint.h>

#define CH32V103_HSI_HZ 8000000u
#define CH32V103_RCC_CFGR0 0x40021004u
#define CH32V103_APB1_SHIFT 8u
#define CH32V103_APB2_SHIFT 11u

uint32_t ch32v103_get_ahb_clock_hz(void);
uint32_t ch32v103_get_apb1_clock_hz(void);
uint32_t ch32v103_get_apb2_clock_hz(void);

/* USART, SPI and I2C must also work in builds without the RCU driver.
 * Decode one live clock snapshot rather than caching the last RCU request. */
#ifdef ECOS_CH32V103_CLOCK_TEST
volatile uint16_t *ch32v103_test_reg16(uintptr_t address);
volatile uint32_t *ch32v103_test_reg32(uintptr_t address);
#define CH32V103_REG16(address) (*ch32v103_test_reg16(address))
#define CH32V103_REG32(address) (*ch32v103_test_reg32(address))
#else
#define CH32V103_REG16(address) (*(volatile uint16_t *)(uintptr_t)(address))
#define CH32V103_REG32(address) (*(volatile uint32_t *)(uintptr_t)(address))
#endif

static inline uint32_t ch32v103_hclk(uint32_t cfgr)
{
    static const uint8_t shifts[16] = {
        0u, 0u, 0u, 0u, 0u, 0u, 0u, 0u,
        1u, 2u, 3u, 4u, 6u, 7u, 8u, 9u
    };
    /* Reject unknown clocks and pending switches. SW and SWS must both be HSI. */
    if ((cfgr & 0x0Fu) != 0u)
        return 0u;
    return CH32V103_HSI_HZ >> shifts[(cfgr >> 4) & 15u];
}

static inline uint32_t ch32v103_apb_divider(uint32_t cfgr, uint32_t shift)
{
    uint32_t code = (cfgr >> shift) & 7u;
    return code < 4u ? 1u : (1u << (code - 3u));
}

static inline uint32_t ch32v103_pclk(uint32_t shift)
{
    uint32_t cfgr = CH32V103_REG32(CH32V103_RCC_CFGR0);
    return ch32v103_hclk(cfgr) / ch32v103_apb_divider(cfgr, shift);
}

#endif
