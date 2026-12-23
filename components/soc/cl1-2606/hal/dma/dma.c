#include "ecos/hal/dma.h"
#include "ecos/hal/interrupt.h"
#include "cl1_2606_transfer.h"

#define REG(off) CL1_2606_MMIO32(CL1_2606_DMAC_BASE_ADDR + (off))
#define CH(n, off) REG((n) * 0x58u + (off))
#define ENABLE REG(0x3a0)
#define RAW_DONE REG(0x2c0)
#define RAW_ERROR REG(0x2e0)
#define CHANNELS 4u
#define ALL_FLAGS (HAL_DMA_FLAG_GLOBAL | HAL_DMA_FLAG_COMPLETE | HAL_DMA_FLAG_ERROR)

typedef struct {
    hal_dma_config_t config;
    hal_dma_callback_t callback;
    void *arg;
    bool initialized;
    volatile uint32_t events;
    /* Progress outlives W1C event flags. Once disabled, BLOCK_TS is not a
     * reliable indication of how many destination writes were committed. */
    volatile enum { DMA_READY, DMA_RUNNING, DMA_DONE, DMA_UNKNOWN } progress;
} channel_t;

static channel_t channels[CHANNELS];
static unsigned irq_priority;

/* Hardware handshake numbers. FIFO addresses are fixed, both ports are 32-bit. */
static int request(const hal_dma_config_t *c)
{
    bool rx = c->direction == HAL_DMA_DIRECTION_PERIPHERAL_TO_MEMORY;
    switch (c->peripheral_address) {
    case CL1_2606_UART0_BASE_ADDR: return rx ? 1 : 0;
    case CL1_2606_UART1_BASE_ADDR: return rx ? 3 : 2;
    case CL1_2606_I2C0_BASE_ADDR + 0x10: return rx ? 5 : 4;
    case CL1_2606_I2S_BASE_ADDR + 0x214: return rx ? -1 : 6;
    case CL1_2606_I2S_BASE_ADDR + 0x204: return rx ? 7 : -1;
    case CL1_2606_QSPI0_BASE_ADDR + 0x60: return rx ? 9 : 8;
    default: return -1;
    }
}

static ecos_err_t validate(const hal_dma_config_t *c)
{
    if (!c || !c->count || (unsigned)c->direction > HAL_DMA_DIRECTION_MEMORY_TO_MEMORY ||
        (unsigned)c->priority > HAL_DMA_PRIORITY_VERY_HIGH || c->memory_increment > 1 ||
        c->peripheral_increment > 1 || c->interrupt_complete > 1 || c->interrupt_error > 1)
        return ECOS_ERR_INVALID_ARGUMENT;
    /* CHx_STW/DTW are hardwired, BLOCK_TS is five bits. Never truncate. */
    if (c->memory_width != HAL_DMA_WIDTH_WORD || c->peripheral_width != HAL_DMA_WIDTH_WORD ||
        c->mode != HAL_DMA_MODE_NORMAL || c->interrupt_half || c->count > 31u)
        return ECOS_ERR_UNSUPPORTED;
    if (!cl1_dma_ram(c->memory_address, c->memory_increment ? 4u * c->count : 4u))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (c->direction == HAL_DMA_DIRECTION_MEMORY_TO_MEMORY) {
        if (!cl1_dma_ram(c->peripheral_address, c->peripheral_increment ? 4u * c->count : 4u))
            return ECOS_ERR_INVALID_ARGUMENT;
    } else if (c->peripheral_increment || request(c) < 0) {
        return ECOS_ERR_UNSUPPORTED;
    }
    return ECOS_OK;
}

static void mask_channel(unsigned n, bool enable)
{
    const hal_dma_config_t *c = &channels[n].config;
    uint32_t bit = 1u << n;
    REG(0x310) = (bit << 8) | (enable && c->interrupt_complete ? bit : 0);
    REG(0x330) = (bit << 8) | (enable && c->interrupt_error ? bit : 0);
}

static void clear(unsigned n, uint32_t flags)
{
    if (flags & (HAL_DMA_FLAG_GLOBAL | HAL_DMA_FLAG_COMPLETE)) {
        REG(0x338) = 1u << n;
        REG(0x340) = 1u << n;
    }
    if (flags & (HAL_DMA_FLAG_GLOBAL | HAL_DMA_FLAG_ERROR)) REG(0x358) = 1u << n;
}

static void dma_irq(void *unused)
{
    (void)unused;
    uint32_t done = REG(0x2e8), error = REG(0x308);
    for (unsigned n = 0; n < CHANNELS; ++n) {
        channel_t *s = &channels[n];
        uint32_t bit = 1u << n;
        if (!((done | error) & bit) || !s->callback) continue;
        uint32_t flags = (done & bit ? HAL_DMA_FLAG_COMPLETE : 0u) |
                         (error & bit ? HAL_DMA_FLAG_ERROR : 0u);
        s->progress = flags & HAL_DMA_FLAG_ERROR ? DMA_UNKNOWN : DMA_DONE;
        clear(n, flags);
        cl1_dma_sync();
        s->events |= flags;
        s->callback(n, flags | HAL_DMA_FLAG_GLOBAL, s->arg);
    }
}

int hal_dma_get_instance_count(void) { return CHANNELS; }

ecos_err_t hal_dma_init(hal_dma_channel_t n, const hal_dma_config_t *config)
{
    if (n >= CHANNELS) return ECOS_ERR_INVALID_ARGUMENT;
    ECOS_RETURN_ON_ERROR(validate(config));
    if (channels[n].initialized || (ENABLE & (1u << n))) return ECOS_ERR_BUSY;
    REG(0x398) = 1;
    mask_channel(n, false);
    clear(n, ALL_FLAGS);
    channels[n].config = *config;
    channels[n].progress = DMA_READY;
    channels[n].initialized = true;
    return ECOS_OK;
}

static ecos_err_t check(unsigned n)
{
    if (n >= CHANNELS) return ECOS_ERR_INVALID_ARGUMENT;
    return channels[n].initialized ? ECOS_OK : ECOS_ERR_NOT_INITIALIZED;
}

ecos_err_t hal_dma_get_flags(hal_dma_channel_t n, uint32_t *flags)
{
    ECOS_RETURN_ON_ERROR(check(n));
    if (!flags) return ECOS_ERR_INVALID_ARGUMENT;
    uint32_t bit = 1u << n;
    uint32_t value = (RAW_DONE & bit ? HAL_DMA_FLAG_COMPLETE : 0u) |
                     (RAW_ERROR & bit ? HAL_DMA_FLAG_ERROR : 0u) | channels[n].events;
    if (value) cl1_dma_sync();
    *flags = value ? value | HAL_DMA_FLAG_GLOBAL : 0;
    return ECOS_OK;
}

ecos_err_t hal_dma_clear_flags(hal_dma_channel_t n, uint32_t flags)
{
    ECOS_RETURN_ON_ERROR(check(n));
    if (!flags || (flags & ~ALL_FLAGS)) return ECOS_ERR_INVALID_ARGUMENT;
    uint32_t status;
    __asm__ volatile("csrrci %0, mstatus, 8" : "=r"(status) :: "memory");
    /* A polling client may acknowledge completion without reading count. */
    if (channels[n].progress == DMA_RUNNING) {
        uint32_t bit = 1u << n;
        if (RAW_ERROR & bit) channels[n].progress = DMA_UNKNOWN;
        else if (RAW_DONE & bit) channels[n].progress = DMA_DONE;
    }
    clear(n, flags);
    channels[n].events &= ~(flags & HAL_DMA_FLAG_GLOBAL ? ALL_FLAGS : flags);
    if (status & 8u) __asm__ volatile("csrsi mstatus, 8" ::: "memory");
    return ECOS_OK;
}

ecos_err_t hal_dma_set_count(hal_dma_channel_t n, uint16_t count)
{
    ECOS_RETURN_ON_ERROR(check(n));
    if (ENABLE & (1u << n)) return ECOS_ERR_BUSY;
    hal_dma_config_t config = channels[n].config;
    config.count = count;
    ECOS_RETURN_ON_ERROR(validate(&config));
    channels[n].config.count = count;
    channels[n].progress = DMA_READY;
    return ECOS_OK;
}

ecos_err_t hal_dma_get_count(hal_dma_channel_t n, uint16_t *count)
{
    ECOS_RETURN_ON_ERROR(check(n));
    if (!count) return ECOS_ERR_INVALID_ARGUMENT;
    const channel_t *s = &channels[n];
    uint16_t total = s->config.count;
    if (s->progress == DMA_READY) {
        *count = total;
        return ECOS_OK;
    }
    uint32_t active = ENABLE & (1u << n);
    uint32_t transferred = CH(n, 0x1c) & 31u;
    uint32_t flags;
    ECOS_RETURN_ON_ERROR(hal_dma_get_flags(n, &flags));
    if ((flags & HAL_DMA_FLAG_ERROR) || s->progress == DMA_UNKNOWN)
        return ECOS_ERR_INVALID_STATE;
    if ((flags & HAL_DMA_FLAG_COMPLETE) || s->progress == DMA_DONE)
        *count = 0;
    else if (!active)
        return ECOS_ERR_INVALID_STATE;
    else
        *count = transferred < total ? total - transferred : 0;
    return ECOS_OK;
}

ecos_err_t hal_dma_register_callback(hal_dma_channel_t n, hal_dma_callback_t cb,
                                      void *arg, uint32_t priority)
{
    ECOS_RETURN_ON_ERROR(check(n));
    if (!cb || !priority || priority > 7) return ECOS_ERR_INVALID_ARGUMENT;
    if (channels[n].callback || (ENABLE & (1u << n))) return ECOS_ERR_BUSY;
    if (irq_priority && priority != irq_priority) return ECOS_ERR_BUSY;
    if (!irq_priority) {
        ECOS_RETURN_ON_ERROR(hal_interrupt_alloc(CL1_2606_IRQ_DMAC, priority, dma_irq, NULL));
        int rc = hal_interrupt_enable(CL1_2606_IRQ_DMAC);
        if (rc) {
            hal_interrupt_free(CL1_2606_IRQ_DMAC);
            return rc;
        }
        irq_priority = priority;
    }
    channels[n].arg = arg;
    channels[n].callback = cb;
    return ECOS_OK;
}

ecos_err_t hal_dma_start(hal_dma_channel_t n)
{
    ECOS_RETURN_ON_ERROR(check(n));
    channel_t *s = &channels[n];
    const hal_dma_config_t *c = &s->config;
    uint32_t bit = 1u << n;
    if (ENABLE & bit) return ECOS_ERR_BUSY;
    if ((c->interrupt_error || c->interrupt_complete) && !s->callback)
        return ECOS_ERR_NOT_INITIALIZED;
    bool tx = c->direction == HAL_DMA_DIRECTION_MEMORY_TO_PERIPHERAL;
    bool rx = c->direction == HAL_DMA_DIRECTION_PERIPHERAL_TO_MEMORY;
    uint32_t ctl = 1u | (2u << 1) | (2u << 4);
    if (!(tx ? c->memory_increment : c->peripheral_increment)) ctl |= 2u << 9;
    if (!(tx ? c->peripheral_increment : c->memory_increment)) ctl |= 2u << 7;
    ctl |= (tx ? 1u : rx ? 2u : 0u) << 20;
    mask_channel(n, false);
    clear(n, ALL_FLAGS);
    s->events = 0;
    s->progress = DMA_RUNNING;
    CH(n, 0x00) = tx ? c->memory_address : c->peripheral_address;
    CH(n, 0x08) = tx ? c->peripheral_address : c->memory_address;
    CH(n, 0x18) = ctl;
    CH(n, 0x1c) = c->count;
    CH(n, 0x40) = (uint32_t)c->priority << 5; /* active-high hardware handshakes */
    CH(n, 0x44) = tx || rx ? (uint32_t)request(c) << (tx ? 11 : 7) : 0;
    mask_channel(n, true);
    cl1_dma_sync();
    ENABLE = (bit << 8) | bit;
    return ECOS_OK;
}

ecos_err_t hal_dma_stop(hal_dma_channel_t n)
{
    ECOS_RETURN_ON_ERROR(check(n));
    mask_channel(n, false);
    ENABLE = 1u << (n + 8);
    uint32_t start = REG_CLINT_MTIME_LOW;
    while (ENABLE & (1u << n))
        if (cl1_elapsed_ms(start, 100)) return ECOS_ERR_TIMEOUT;
    cl1_dma_sync();
    if (channels[n].progress == DMA_RUNNING) {
        uint32_t bit = 1u << n;
        channels[n].progress = (RAW_DONE & bit) && !(RAW_ERROR & bit) ? DMA_DONE : DMA_UNKNOWN;
    }
    return ECOS_OK;
}

ecos_err_t hal_dma_deinit(hal_dma_channel_t n)
{
    ECOS_RETURN_ON_ERROR(hal_dma_stop(n));
    clear(n, ALL_FLAGS);
    channels[n].callback = NULL;
    channels[n].initialized = false;
    channels[n].events = 0;
    for (unsigned i = 0; i < CHANNELS; ++i)
        if (channels[i].callback) return ECOS_OK;
    if (irq_priority) {
        irq_priority = 0;
        return hal_interrupt_free(CL1_2606_IRQ_DMAC);
    }
    return ECOS_OK;
}
