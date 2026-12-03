#ifndef ECOS_HAL_CRC_H
#define ECOS_HAL_CRC_H

#include "ecos/error.h"

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    HAL_CRC_ID_0 = 0,
    HAL_CRC_ID_COUNT
} hal_crc_id_t;

/* mode 对应的多项式/位宽及寄存器布局由 SoC 定义；
 * 应用传递逻辑模式编号，具体 CTRL 位由 Target HAL 编码。 */
typedef struct {
    uint32_t init_value;
    uint32_t xor_out;
    uint8_t mode;
} hal_crc_config_t;

ecos_err_t hal_crc_init(hal_crc_id_t id, const hal_crc_config_t *config);
ecos_err_t hal_crc_deinit(hal_crc_id_t id);
ecos_err_t hal_crc_feed(hal_crc_id_t id, uint32_t word);
ecos_err_t hal_crc_read(hal_crc_id_t id, uint32_t *result);

#ifdef __cplusplus
}
#endif

#endif
