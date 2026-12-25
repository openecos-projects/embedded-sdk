#include <stddef.h>
#include "ecos/arch/riscv.h"
#include "ecos/hal/rcu.h"
#include "cl1_2606_transfer.h"
#include "include/ecos/cl1_2606/clock.h"

#define MAIN_SELECT_MASK  0x1111u
#define FLASH_UART_MASK   0x110000u
#define AUX_SELECT_MASK   0x11111u
#define PLL_READY         (1u << 2)
#define PLL_ENABLE        1u
#define PLL_BYPASS        (1u << 4)

ecos_err_t hal_rcu_init(hal_rcu_id_t id, const hal_rcu_config_t *config)
{
    return id == HAL_RCU_ID_0 && config ? ECOS_ERR_UNSUPPORTED : ECOS_ERR_INVALID_ARGUMENT;
}

ecos_err_t hal_rcu_deinit(hal_rcu_id_t id)
{
    return id == HAL_RCU_ID_0 ? ECOS_ERR_UNSUPPORTED : ECOS_ERR_INVALID_ARGUMENT;
}

ecos_err_t hal_rcu_get_status(hal_rcu_id_t id, uint32_t *status)
{
    if (id != HAL_RCU_ID_0 || !status)
        return ECOS_ERR_INVALID_ARGUMENT;
    *status = REG_CRU_CLK_STATUS;
    return ECOS_OK;
}

ecos_err_t hal_rcu_pll_get_freq(hal_rcu_id_t id, hal_rcu_clock_domain_t domain,
                                uint32_t *freq_hz)
{
    if (id != HAL_RCU_ID_0 || !freq_hz || (unsigned)domain > HAL_RCU_CLOCK_APB)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (domain == HAL_RCU_CLOCK_PLL) {
        *freq_hz = cl1_2606_pll_hz();
        return ECOS_OK;
    }
    unsigned index = domain - HAL_RCU_CLOCK_CPU;
    *freq_hz = cl1_2606_clock_hz(REG_CRU_CLK_STATUS & (1u << (index * 4u)),
                                 REG_CRU_CLK_DIV0 >> (index * 8u));
    return *freq_hz ? ECOS_OK : ECOS_ERR_INVALID_STATE;
}

#define RAM __attribute__((section(".isram.text"), noinline))
#define APB_REF      (1u << 12)
#define UART_REF     (1u << 20)
#define FORCE_REF    (1u << 7)
#define ALL_REF      (MAIN_SELECT_MASK | FLASH_UART_MASK)
#define SD_REF       (1u << 16)
#define I2S_REF      (1u << 8)
#define PLL_WRITABLE 0x11111u
#define GUARD_TICKS  ((CL1_2606_CLINT_MTIME_FREQ_HZ + 49999u) / 50000u + 1u)
#define PLL_MAX_HZ   384000000u
#define BUS_MAX_HZ   192000000u
#define APB_MAX_HZ    96000000u

static uint32_t owners;

static inline __attribute__((always_inline)) uint32_t irq_save(void)
{
    return ecos_riscv_irq_save();
}

static inline __attribute__((always_inline)) void irq_restore(uint32_t status)
{
    ecos_riscv_io_fence();
    ecos_riscv_fence_i();
    ecos_riscv_irq_restore(status);
}

static RAM bool delay(uint32_t ticks)
{
    return cl1_delay_ticks(ticks);
}

static RAM bool write_checked(volatile uint32_t *reg, uint32_t value)
{
    *reg = value;
    ecos_riscv_io_fence();
    return delay(GUARD_TICKS) && *reg == value;
}

/* CLK_STATUS mirrors the request. Only the counters observe mux outputs.
 * Discard old samples and the first (partial) 1024-reference-cycle window.
 * CLINT increments once every four reference clocks. */
static RAM bool sample(uint32_t mask, uint32_t *lo, uint32_t *hi)
{
    uint32_t saved = REG_CRU_MEASURE_EN;
    REG_CRU_MEASURE_EN = saved & ~mask;
    if (!delay(GUARD_TICKS)) {
        REG_CRU_MEASURE_EN = saved;
        return false;
    }
    bool cleared = mask == UART_REF ? !(REG_CRU_FLASH_UART_RATIO >> 16) :
                   !(REG_CRU_CPU_AXI_RATIO | REG_CRU_AHB_APB_RATIO);
    REG_CRU_MEASURE_EN = saved | mask;
    if (!delay(3u * 256u + GUARD_TICKS)) {
        REG_CRU_MEASURE_EN = saved;
        return false;
    }
    if (mask == UART_REF) {
        *lo = REG_CRU_FLASH_UART_RATIO >> 16;
    } else {
        *lo = REG_CRU_CPU_AXI_RATIO;
        *hi = REG_CRU_AHB_APB_RATIO;
    }
    REG_CRU_MEASURE_EN = saved;
    return cleared;
}

static uint32_t ratio_hz(uint16_t ratio)
{
    return (CL1_2606_OSC_HZ >> 10) * ratio + (((CL1_2606_OSC_HZ & 1023u) * ratio) >> 10);
}

ecos_err_t cl1_clock_measure(cl1_clock_rates_t *rates)
{
    if (!rates) return ECOS_ERR_INVALID_ARGUMENT;
    uint32_t lo, hi, irq = irq_save();
    bool valid = sample(MAIN_SELECT_MASK, &lo, &hi);
    irq_restore(irq);
    if (!valid || !(uint16_t)lo || !(lo >> 16) || !(uint16_t)hi || !(hi >> 16))
        return ECOS_ERR_IO;
    rates->cpu_hz = ratio_hz(lo);
    rates->axi_hz = ratio_hz(lo >> 16);
    rates->ahb_hz = ratio_hz(hi);
    rates->apb_hz = ratio_hz(hi >> 16);
    return ECOS_OK;
}

static RAM bool matches(uint16_t ratio, uint32_t target)
{
    return ratio && ratio + 2u >= target && ratio <= target + 2u;
}

static RAM bool select_main(uint32_t select, uint32_t pll_ratio, uint32_t div)
{
    uint32_t lo, hi;
    if (!write_checked(&REG_CRU_CLK_CTRL, select) || REG_CRU_CLK_STATUS != select ||
        !sample(MAIN_SELECT_MASK, &lo, &hi)) return false;
    for (unsigned i = 0; i < 4; ++i) {
        uint32_t d = (div >> (8u * i)) & 0xffu;
        uint32_t expected = select & (1u << (4u * i)) ? 1024u : (pll_ratio + d/2u) / d;
        if (!matches((i < 2 ? lo : hi) >> (16u * (i & 1u)), expected)) return false;
    }
    return select == ALL_REF || !(REG_CRU_RESET_STATUS & FORCE_REF);
}

static RAM bool uart_busy(uintptr_t base)
{
    /* CL1 ties USR[4:1] low. USR[0] includes TX/RX activity and FIFO data. */
    return (CL1_2606_MMIO32(base + 0x7cu) & 1u) != 0u;
}

static RAM bool busy(uint32_t allowed_owner)
{
    /* The unused SDRAM port may read zero; an initialized controller has
     * non-reset refresh, timing or command state and must not be retimed. */
    uint32_t refresh = REG_SDRAM_REFRESH;
    return (owners & ~allowed_owner) || (REG_CRU_CLK_STATUS & FLASH_UART_MASK) != FLASH_UART_MASK ||
           REG_CRU_CLK_STATUS1 != AUX_SELECT_MASK ||
           (CL1_2606_MMIO32(CL1_2606_DMAC_BASE_ADDR + 0x3a0u) & 15u) ||
           (CL1_2606_MMIO32(CL1_2606_MSHC_BASE_ADDR + 0x24u) & 0x307u) ||
           (CL1_2606_MMIO16(CL1_2606_MSHC_BASE_ADDR + 0x2cu) & 4u) ||
           (CL1_2606_MMIO32(CL1_2606_I2S_BASE_ADDR) & 1u) ||
           (CL1_2606_MMIO32(CL1_2606_I2S_BASE_ADDR + 0xcu) & 1u) ||
           (REG_QSPI_0_SR & 1u) || REG_QSPI_0_SER ||
           CL1_2606_MMIO32(CL1_2606_QSPI0_BASE_ADDR + 0x20u) ||
           CL1_2606_MMIO32(CL1_2606_QSPI0_BASE_ADDR + 0x24u) ||
           (CL1_2606_MMIO32(CL1_2606_I2C0_BASE_ADDR + 0x70u) & 1u) ||
           CL1_2606_MMIO32(CL1_2606_I2C0_BASE_ADDR + 0x74u) ||
           uart_busy(CL1_2606_UART0_BASE_ADDR) || uart_busy(CL1_2606_UART1_BASE_ADDR) ||
           (refresh && refresh != 0x80u) || (REG_SDRAM_CONTROL & 0x7ffffu) ||
           /* PL170 CFG1[3:2] enable buffers at reset. Only EngineBusy
            * and the two command bits indicate activity here. */
           (REG_SDRAM_COMMAND & 0x23u);
}

RAM ecos_err_t cl1_clock_use_reference(void)
{
    uint32_t irq = irq_save();
    ecos_err_t rc = busy(0) ? ECOS_ERR_BUSY :
                    select_main(ALL_REF, 0, 0) ? ECOS_OK : ECOS_ERR_IO;
    irq_restore(irq);
    return rc;
}

typedef struct {
    uint32_t od, n, control;
} pll_state_t;

static RAM void snapshot(pll_state_t *s)
{
    s->od = REG_CRU_PLL_CTRL0;
    s->n = REG_CRU_PLL_CTRL2;
    s->control = REG_CRU_PLL_CTRL3 & PLL_WRITABLE;
}

static RAM ecos_err_t wait_ready(uint32_t ticks)
{
    cl1_wait_t wait = cl1_wait_ticks(CL1_2606_CLINT_MTIME_FREQ_HZ / 100u);
    while (!(REG_CRU_PLL_STATUS & PLL_READY)) {
        if (cl1_wait_expired(&wait))
            return ECOS_ERR_TIMEOUT;
    }
    if (!delay(ticks < GUARD_TICKS ? GUARD_TICKS : ticks)) return ECOS_ERR_TIMEOUT;
    return REG_CRU_PLL_STATUS & PLL_READY ? ECOS_OK : ECOS_ERR_IO;
}

/* Only called with every consumer on reference. READY is a timer, not LOCK. */
static RAM ecos_err_t program(const pll_state_t *s, uint32_t ticks)
{
    REG_CRU_PLL_CTRL3 = (REG_CRU_PLL_CTRL3 & PLL_WRITABLE) & ~PLL_ENABLE;
    if (!delay(GUARD_TICKS)) return ECOS_ERR_TIMEOUT;
    if (REG_CRU_PLL_CTRL3 & PLL_ENABLE) return ECOS_ERR_IO;
    REG_CRU_PLL_CTRL0 = s->od;
    REG_CRU_PLL_CTRL2 = s->n;
    if (REG_CRU_PLL_CTRL0 != s->od || REG_CRU_PLL_CTRL2 != s->n) return ECOS_ERR_IO;
    REG_CRU_PLL_CTRL3 = s->control;
    if ((REG_CRU_PLL_CTRL3 & PLL_WRITABLE) != s->control) return ECOS_ERR_IO;
    return s->control & PLL_ENABLE ? wait_ready(ticks) : ECOS_OK;
}

/* CKOUT1 has no direct counter. Test it through the idle UART0 divider
 * before exposing the CPU to it. Avoid a probe frequency equal to REF. */
static RAM bool probe_pll(uint32_t ratio)
{
    uint32_t saved = REG_CRU_CLK_DIV1, count;
    uint32_t d = ratio == 8192u ? 10u : 8u;
    if (uart_busy(CL1_2606_UART0_BASE_ADDR)) return false;
    bool ok = write_checked(&REG_CRU_CLK_DIV1, (saved & ~0xff00u) | (d << 8)) &&
              write_checked(&REG_CRU_CLK_CTRL, ALL_REF & ~UART_REF) &&
              sample(UART_REF, &count, NULL) && matches(count, (ratio + d/2u) / d);
    bool parked = write_checked(&REG_CRU_CLK_CTRL, ALL_REF) &&
                  sample(UART_REF, &count, NULL) && matches(count, 1024u);
    bool restored = write_checked(&REG_CRU_CLK_DIV1, saved);
    return parked && restored && ok;
}

static RAM bool valid_divider(uint8_t d, uint32_t hz, uint32_t max)
{
    return d >= 2u && !(d & 1u) && (hz - 1u) / d < max;
}

static RAM ecos_err_t apply_locked(const hal_rcu_pll_config_t *c, uint32_t hz)
{
    if (busy(0) || (c->keep_apb && !(REG_CRU_CLK_STATUS & APB_REF))) return ECOS_ERR_BUSY;
    if (REG_CRU_RESET_STATUS & FORCE_REF) return ECOS_ERR_INVALID_STATE;
    uint32_t old_div = REG_CRU_CLK_DIV0;
    if (!c->keep_apb && !valid_divider(old_div >> 24, hz, APB_MAX_HZ))
        return ECOS_ERR_INVALID_STATE;
    uint32_t div = (old_div & 0xff000000u) | ((uint32_t)c->ahb_div << 16) |
                   ((uint32_t)c->axi_div << 8) | c->cpu_div;
    uint32_t select = FLASH_UART_MASK | (c->keep_apb ? APB_REF : 0u);
    uint32_t ratio = (1024u * c->n) >> c->od;
    uint32_t settle = c->settle_ticks ? c->settle_ticks : 200u;
    pll_state_t saved, next;
    snapshot(&saved);
    next.od = (saved.od & ~(3u << 12)) | ((uint32_t)c->od << 12);
    next.n = (saved.n & ~(63u << 8)) | ((uint32_t)c->n << 8);
    next.control = (saved.control & ~PLL_BYPASS) | PLL_ENABLE;
    if (!select_main(ALL_REF, 0, 0)) return ECOS_ERR_IO;
    ecos_err_t rc = program(&next, settle);
    if (rc == ECOS_OK) {
        if (probe_pll(ratio) && write_checked(&REG_CRU_CLK_DIV0, div) &&
            select_main(select, ratio, div)) return ECOS_OK;
        rc = ECOS_ERR_IO;
    }
    /* Never stop a PLL that could still be driving a main clock. */
    if (!select_main(ALL_REF, 0, 0) || !write_checked(&REG_CRU_CLK_DIV0, old_div))
        return ECOS_ERR_IO;
    ecos_err_t restore = program(&saved, 200u);
    return restore == ECOS_OK ? rc : restore;
}

RAM ecos_err_t hal_rcu_pll_apply(hal_rcu_id_t id, const hal_rcu_pll_config_t *config)
{
    if (id != HAL_RCU_ID_0 || !config || config->n <= 16u || config->n > 63u ||
        (unsigned)config->od > HAL_RCU_PLL_OD_8 ||
        config->settle_ticks > CL1_2606_CLINT_MTIME_FREQ_HZ / 100u)
        return ECOS_ERR_INVALID_ARGUMENT;
#ifdef CONFIG_CL1_2606_SIM_PLL_PASSTHROUGH
    return ECOS_ERR_UNSUPPORTED;
#endif
    if (config->select != HAL_RCU_PLL_SELECT_X1 || CL1_2606_OSC_HZ > 24000000u)
        return ECOS_ERR_UNSUPPORTED;
    uint32_t vco = CL1_2606_OSC_HZ * config->n;
    uint32_t hz = vco >> config->od;
    if (vco < 500000000u || vco > 1200000000u || hz > PLL_MAX_HZ ||
        !valid_divider(config->cpu_div, hz, BUS_MAX_HZ) ||
        !valid_divider(config->axi_div, hz, BUS_MAX_HZ) ||
        !valid_divider(config->ahb_div, hz, BUS_MAX_HZ)) return ECOS_ERR_INVALID_ARGUMENT;
    uint32_t irq = irq_save();
    ecos_err_t rc = apply_locked(config, hz);
    irq_restore(irq);
    return rc;
}

/* A card may need OD=/8 to reach 400 kHz with the 8-bit even divider.
 * Keep that loan exclusive until the card releases the PLL. */
static pll_state_t before_sd;
static bool borrowed;
static uint8_t saved_div[2];

static RAM ecos_err_t return_pll(void)
{
    if (!borrowed) return ECOS_OK;
    if (REG_CRU_CLK_STATUS != ALL_REF || REG_CRU_CLK_STATUS1 != AUX_SELECT_MASK)
        return ECOS_ERR_BUSY;
    ecos_err_t rc = program(&before_sd, 200u);
    if (rc == ECOS_OK) borrowed = false;
    return rc;
}

static RAM ecos_err_t borrow_pll(void)
{
    if (busy(SD_REF) || REG_CRU_CLK_STATUS != ALL_REF)
        return ECOS_ERR_BUSY;
    snapshot(&before_sd);
    uint32_t vco = CL1_2606_OSC_HZ * ((before_sd.n >> 8) & 63u);
    if (vco < 500000000u || vco > 812800000u) return ECOS_ERR_UNSUPPORTED;
    if (!select_main(ALL_REF, 0, 0)) return ECOS_ERR_IO;
    pll_state_t next;
    next.od = before_sd.od | (3u << 12);
    next.n = before_sd.n;
    next.control = before_sd.control;
    borrowed = true;
    ecos_err_t rc = program(&next, 200u);
    if (rc != ECOS_OK) return rc;
    return probe_pll(((next.n >> 8) & 63u) * 128u) ? ECOS_OK : ECOS_ERR_IO;
}

static RAM ecos_err_t aux_locked(bool sd, uint32_t limit, uint32_t *actual)
{
    uint32_t sel = sd ? SD_REF : I2S_REF;
    unsigned shift = sd ? 24 : 16;
    volatile uint32_t *reg = sd ? &REG_CRU_CLK_DIV1 : &REG_CRU_CLK_DIV2;
    if (!(owners & sel)) {
        if (!limit) return ECOS_OK;
        if (!(REG_CRU_CLK_STATUS1 & sel) || (!sd && borrowed)) return ECOS_ERR_BUSY;
        saved_div[sd] = *reg >> shift;
        owners |= sel;
    }
    if (!write_checked(&REG_CRU_CLK_CTRL1, REG_CRU_CLK_STATUS1 | sel) ||
        !(REG_CRU_CLK_STATUS1 & sel)) return ECOS_ERR_IO;
    if (limit && limit < CL1_2606_OSC_HZ) {
        if (REG_CRU_RESET_STATUS & FORCE_REF) return ECOS_ERR_INVALID_STATE;
        uint32_t src = cl1_2606_pll_hz();
        if (sd && (limit == 400000u || limit == CL1_2606_SD_IDENT_HZ) &&
            src > 254u * limit) {
            ecos_err_t rc = borrow_pll();
            if (rc != ECOS_OK) return rc;
            src = cl1_2606_pll_hz();
        }
        if (!src || src > PLL_MAX_HZ) return ECOS_ERR_INVALID_STATE;
        uint32_t d = ((src - 1u) / limit + 2u) & ~1u;
        if (d > 254u) return ECOS_ERR_UNSUPPORTED;
        ecos_err_t rc = wait_ready(GUARD_TICKS);
        if (rc != ECOS_OK) return rc;
        if (!write_checked(reg, (*reg & ~(0xffu << shift)) | (d << shift)) ||
            !write_checked(&REG_CRU_CLK_CTRL1, REG_CRU_CLK_STATUS1 & ~sel) ||
            (REG_CRU_CLK_STATUS1 & sel) || (REG_CRU_RESET_STATUS & FORCE_REF))
            return ECOS_ERR_IO;
        *actual = src / d;
    } else {
        if (!write_checked(reg, (*reg & ~(0xffu << shift)) | ((uint32_t)saved_div[sd] << shift)))
            return ECOS_ERR_IO;
        if (sd) {
            ecos_err_t rc = return_pll();
            if (rc != ECOS_OK) return rc;
        }
        if (!limit) {
            owners &= ~sel;
            return ECOS_OK;
        }
        *actual = CL1_2606_OSC_HZ;
    }
    return ECOS_OK;
}

ecos_err_t cl1_aux_clock(bool sd, uint32_t limit, uint32_t *actual)
{
    if (!actual || !limit) return ECOS_ERR_INVALID_ARGUMENT;
    if (CL1_2606_OSC_HZ > 24000000u) return ECOS_ERR_UNSUPPORTED;
    uint32_t irq = irq_save();
    ecos_err_t rc = aux_locked(sd, limit, actual);
    if (rc != ECOS_OK) {
        ecos_err_t restore = aux_locked(sd, 0, NULL);
        if (restore != ECOS_OK) rc = restore;
    }
    irq_restore(irq);
    return rc;
}

ecos_err_t cl1_aux_release(bool sd)
{
    uint32_t irq = irq_save();
    ecos_err_t rc = aux_locked(sd, 0, NULL);
    irq_restore(irq);
    return rc;
}
