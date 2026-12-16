/* Minimal register model for target HAL tests. */
#include <stdint.h>

extern uint32_t i2c_test_status(void);
extern uint32_t i2c_test_registers[7];
#define REG_GPIO_0_IOFCFG i2c_test_registers[0]
#define REG_GPIO_0_PINMUX i2c_test_registers[1]
#define REG_GPIO_1_IOFCFG REG_GPIO_0_IOFCFG
#define REG_GPIO_1_PINMUX REG_GPIO_0_PINMUX
#define LEGACY_HAS_GPIO_MUX 1
#define REG_I2C_0_CTRL i2c_test_registers[2]
#define REG_I2C_0_PSCR i2c_test_registers[3]
#define REG_I2C_0_CMD i2c_test_registers[4]
#define REG_I2C_0_TXR i2c_test_registers[5]
#define REG_I2C_0_RXR i2c_test_registers[6]
#define REG_I2C_0_SR i2c_test_status()
