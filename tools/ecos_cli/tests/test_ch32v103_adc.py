"""Exercise the CH32V103 ADC polling driver in RV32 firmware without a TIM1 event."""

import importlib.util
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ecos_cli.artifacts import inspect_elf
from test_ch32v103_build import build_dependencies_ready

SDK = Path(__file__).resolve().parents[3]
PROBE = '''
#include "ecos/driver/adc.h"
#define CHECK(condition) do { if (!(condition)) return __LINE__; } while (0)
int main(void)
{
    ecos_adc_config_t config = ECOS_ADC_CONFIG_DEFAULT;
    uint16_t value = 0;
    for (unsigned channel = 0; channel <= 17; ++channel) {
        config.channel = channel;
        CHECK(ecos_adc_init(ECOS_ADC_DEFAULT, &config) == ECOS_OK);
        CHECK(ecos_adc_read(ECOS_ADC_DEFAULT, &value) == ECOS_OK && value == 1234);
        CHECK(ecos_adc_read(ECOS_ADC_DEFAULT, &value) == ECOS_OK && value == 2345);
        if (channel == 17) {
            CHECK(ecos_adc_read(ECOS_ADC_DEFAULT, &value) == ECOS_ERR_TIMEOUT);
            CHECK(value == 2345);
        }
        CHECK(ecos_adc_deinit(ECOS_ADC_DEFAULT) == ECOS_OK);
        CHECK(ecos_adc_read(ECOS_ADC_DEFAULT, &value) == ECOS_ERR_NOT_INITIALIZED);
    }
    return 0;
}
'''


@unittest.skipUnless(importlib.util.find_spec('unicorn') and build_dependencies_ready(),
                     'requires Unicorn and RISC-V SDK tools')
class AdcPollingTest(unittest.TestCase):
    def test_software_trigger_and_missing_eoc(self):
        from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32, UC_HOOK_MEM_READ

        workspace = SDK / 'testdir'
        workspace.mkdir(exist_ok=True)
        cli = [sys.executable, str(SDK / 'tools/ecos.py'), '--sdk', str(SDK)]
        with tempfile.TemporaryDirectory(dir=workspace) as tmp:
            app = Path(tmp) / 'adc-oneshot'
            subprocess.run([*cli, 'project', 'create', app.name, '--board', 'ch32v103c8t6',
                            '--path', tmp], check=True, timeout=60)
            (app / 'main.c').write_text(PROBE, encoding='utf-8')
            subprocess.run([*cli, 'build', '--project', app], check=True, timeout=120)
            elf = inspect_elf(app / 'build/retrosoc_fw.elf')
            image = (app / 'build/retrosoc_fw.bin').read_bytes()

        cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32)
        cpu.mem_map(0, 0x10000)
        cpu.mem_write(0, image)
        cpu.mem_map(0x20000000, 0x5000)  # SRAM
        cpu.mem_map(0x40010000, 0x3000)  # GPIO and ADC1
        cpu.mem_map(0x40021000, 0x1000)  # RCC
        status, control, sequence, data = 0x40012400, 0x40012408, 0x40012434, 0x4001244c
        conversions = []

        def read_word(address):
            return int.from_bytes(cpu.mem_read(address, 4), 'little')

        def write_word(address, value):
            cpu.mem_write(address, value.to_bytes(4, 'little'))

        def on_read(uc, access, address, size, value, user):
            if address == control:
                write_word(control, read_word(control) & ~0x0c)  # calibration completes
            elif address == status:
                bits = read_word(control)
                # WCH EVT: ADON, EXTSEL=111, EXTTRIG and SWSTART. No timer edge.
                if bits & 0x005e0001 == 0x005e0001:
                    write_word(control, bits & ~0x00400000)
                    conversions.append((read_word(sequence), bool(bits & 0x00800000)))
                    if len(conversions) <= 36:  # withhold EOC for the final read
                        write_word(data, 1234 if len(conversions) % 2 else 2345)
                        write_word(status, 2)
            elif address == data:
                write_word(status, 0)

        cpu.hook_add(UC_HOOK_MEM_READ, on_read, begin=status, end=data)
        cpu.emu_start(elf['entry'], 0xffffffff, count=4_000_000)
        code, reason = struct.unpack('<ii', cpu.mem_read(elf['symbols']['ecos_runtime_result'], 8))
        self.assertEqual(reason, 2, 'probe did not return from main')
        self.assertEqual(code, 0, f'ADC probe failed at line {code}, CTLR2={read_word(control):#010x}')
        expected = [(ch, ch >= 16) for ch in range(18) for _ in range(2)]
        self.assertEqual(conversions, expected + [(17, True)])
        self.assertEqual(read_word(control), 0)
