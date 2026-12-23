#include <stdint.h>
extern uint32_t __mulsi3(uint32_t, uint32_t);
extern uint64_t __muldi3(uint64_t, uint64_t);
extern uint64_t __lshrdi3(uint64_t, int);
extern int32_t __divsi3(int32_t, int32_t);
extern int32_t __modsi3(int32_t, int32_t);
extern uint32_t __udivsi3(uint32_t, uint32_t);
extern uint32_t __umodsi3(uint32_t, uint32_t);
#define CHECK(c) do { if (!(c)) return __LINE__; } while (0)
int main(void)
{
    CHECK(__mulsi3(0xffffffffu, 3) == 0xfffffffdu);
    CHECK(__muldi3(0xffffffffULL, 0xffffffffULL) == 0xfffffffe00000001ULL);
    CHECK(__muldi3(0x100000003ULL, 0x200000004ULL) == 0xa0000000cULL);
    CHECK(__muldi3(UINT64_MAX, 2) == UINT64_MAX - 1);
    CHECK(__lshrdi3(UINT64_MAX, 0) == UINT64_MAX);
    CHECK(__lshrdi3(0x8000000000000000ULL, 31) == 0x100000000ULL);
    CHECK(__lshrdi3(UINT64_MAX, 32) == UINT32_MAX);
    CHECK(__lshrdi3(UINT64_MAX, 63) == 1);
    CHECK(__divsi3(INT32_MIN, -1) == INT32_MIN);
    CHECK(__divsi3(-17, 5) == -3 && __modsi3(-17, 5) == -2);
    CHECK(__divsi3(17, -5) == -3 && __modsi3(17, -5) == 2);
    CHECK(__udivsi3(UINT32_MAX, 7) == 613566756u);
    CHECK(__umodsi3(UINT32_MAX, 7) == 3);
    CHECK(__udivsi3(9, 0) == UINT32_MAX && __umodsi3(9, 0) == 9);
    return 0;
}
