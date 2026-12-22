#ifndef CL1_2606_TIMER_INTERNAL_H
#define CL1_2606_TIMER_INTERNAL_H

#include <stdint.h>

#define CL1_2606_TIMER_CONTROL_MASK (1u << 2)

extern uint8_t cl1_2606_timer_initialized[CL1_2606_TIMER_COUNT];
extern uint8_t cl1_2606_timer_interrupt_active[CL1_2606_TIMER_COUNT];

#endif
