"""Exercise real trap prologues, PLIC completion ordering and mret in Unicorn."""
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

from ecos_cli import toolchain

SDK = Path(__file__).resolve().parents[3]
SOC = SDK / 'components/soc'
SP = 0x80000
STOP = 0x2000
ENABLE = 0x0c002000
THRESHOLD = 0x0c200000
CLAIM = THRESHOLD + 4


@unittest.skipUnless(importlib.util.find_spec('unicorn') and importlib.util.find_spec('elftools'),
                     'requires Unicorn and pyelftools')
class TrapTest(unittest.TestCase):
    def load(self, arch, abi, target=None):
        from elftools.elf.elffile import ELFFile
        from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32, UC_MODE_RISCV64
        status = toolchain.compatible_installation_status(
            toolchain.load_manifest(), toolchain.default_prefix(), toolchain.detect_host(),
            legacy_roots=(toolchain.legacy_prefix(),))
        if status['state'] != 'installed':
            self.skipTest('requires managed RISC-V GCC')
        self.word = 8 if arch.startswith('rv64') else 4
        self.count = 16 if arch.startswith('rv32e') else 32
        self.cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV64 if self.word == 8 else UC_MODE_RISCV32)
        self.cpu.mem_map(0x1000, SP - 0x1000)
        workspace = SDK / 'testdir'
        workspace.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=workspace) as tmp:
            elf = Path(tmp) / 'trap.elf'
            probe = Path(tmp) / 'probe.c'
            sources = [probe]
            if target:
                backend = 'cl1-common' if target.startswith('cl1') else target
                sources += [f'-I{SOC / target}/include', SOC / backend / 'hal/interrupt/interrupt.c',
                            SOC / target / 'hal/interrupt/trap.S']
                probe.write_text('''
#include "ecos/hal/interrupt.h"
volatile unsigned calls;
void callback(void *arg) {
    ++calls;
    hal_interrupt_free((uintptr_t)arg);
}
''', encoding='utf-8')
            else:
                stub = Path(tmp) / 'entry.S'
                stub.write_text('#include "ecos/arch/riscv_context.h"\n.text\n.globl entry\n'
                                'entry:\n    ecos_machine_trap dispatch, 1\n', encoding='utf-8')
                sources.append(stub)
                probe.write_text('''
#include "ecos/arch/riscv_context.h"
volatile unsigned valid;
void dispatch(unsigned long cause, unsigned long pc, unsigned long value,
              const ecos_riscv_trap_frame_t *frame) {
    valid = ecos_riscv_interrupted_sp(frame) == 0x80000 &&
            frame->mcause == cause && frame->mepc == pc && frame->mtval == value &&
            ecos_riscv_is_interrupt(cause) && ecos_riscv_cause_code(cause) == 11;
    __asm__ volatile("csrw mepc, zero; csrw mstatus, zero" ::: "memory");
}
''', encoding='utf-8')
            subprocess.run([status['compiler']['path'], f'-march={arch}', f'-mabi={abi}', '-Os',
                            '-Wall', '-Wextra', '-Werror', '-ffreestanding', '-nostdlib',
                            '-Wl,--no-relax,-e,0x10000,-Ttext=0x10000,-z,separate-code',
                            '-Iarch/riscv/include', '-Icomponents/core/include', '-Ihal/interrupt/include',
                            *sources, '-o', elf], cwd=SDK, check=True, timeout=60)
            with elf.open('rb') as stream:
                image = ELFFile(stream)
                for segment in image.iter_segments():
                    if segment['p_type'] == 'PT_LOAD' and segment['p_filesz']:
                        self.cpu.mem_write(segment['p_vaddr'], segment.data())
                self.symbols = {s.name: s['st_value'] for s in image.get_section_by_name('.symtab').iter_symbols()}

    def read(self, address, size=4):
        return int.from_bytes(self.cpu.mem_read(address, size), 'little')

    def call(self, name, *args):
        from unicorn import riscv_const as reg
        self.cpu.reg_write(reg.UC_RISCV_REG_SP, SP)
        self.cpu.reg_write(reg.UC_RISCV_REG_RA, STOP)
        for i, value in enumerate(args):
            self.cpu.reg_write(reg.UC_RISCV_REG_A0 + i, value)
        self.cpu.emu_start(self.symbols[name], STOP, count=10000)
        self.assertEqual(self.cpu.reg_read(reg.UC_RISCV_REG_PC), STOP)
        return int.from_bytes(self.cpu.reg_read(reg.UC_RISCV_REG_A0).to_bytes(4, 'little'), 'little', signed=True)

    def trap(self, entry, cause, value=0, fault=None):
        from unicorn import riscv_const as reg
        cpu = self.cpu
        registers = [((i + 1) << (self.word * 8 - 6)) | i for i in range(self.count)]
        registers[2] = SP
        for i in range(1, self.count):
            cpu.reg_write(reg.UC_RISCV_REG_X0 + i, registers[i])
        cpu.reg_write(reg.UC_RISCV_REG_MSTATUS, 0x1880)
        saved = cpu.reg_read(reg.UC_RISCV_REG_MSTATUS)
        cpu.reg_write(reg.UC_RISCV_REG_MEPC, STOP)
        cpu.reg_write(reg.UC_RISCV_REG_MCAUSE, cause)
        cpu.reg_write(reg.UC_RISCV_REG_MTVAL, value)
        stop = self.symbols[fault] if fault else STOP
        cpu.emu_start(self.symbols[entry], stop, count=10000)
        self.assertEqual(cpu.reg_read(reg.UC_RISCV_REG_PC), stop)
        words = [registers[1], *registers[3:], STOP, saved, cause, value]
        frame = SP - ((len(words) * self.word + 15) & ~15)
        self.assertEqual([self.read(frame + i * self.word, self.word) for i in range(len(words))], words)
        if fault:
            self.assertEqual(self.read(self.symbols['ecos_riscv_fault_frame']), frame)
        else:
            self.assertEqual([cpu.reg_read(reg.UC_RISCV_REG_X0 + i) for i in range(1, self.count)],
                             registers[1:])
            self.assertTrue(cpu.reg_read(reg.UC_RISCV_REG_MSTATUS) & 8)

    def test_integer_frames(self):
        for arch, abi in [('rv32e_zicsr', 'ilp32e'), ('rv32i_zicsr', 'ilp32'), ('rv64i_zicsr', 'lp64')]:
            with self.subTest(arch=arch):
                self.load(arch, abi)
                self.trap('entry', (1 << (self.word * 8 - 1)) | 11, 0x1234)
                self.assertEqual(self.read(self.symbols['valid']), 1)

    def test_plic_lifecycle(self):
        from unicorn import UC_HOOK_MEM_WRITE, riscv_const as reg
        for target in ('cl1-2512', 'cl1-2606'):
            with self.subTest(target=target):
                self.load('rv32imc_zicsr_zifencei', 'ilp32', target)
                entry = 'ecos_' + target.replace('-', '_') + '_machine_trap_entry'
                self.cpu.mem_map(0x0c000000, 0x3000)
                self.cpu.mem_map(THRESHOLD, 0x1000)
                completed = []

                def complete(cpu, access, address, size, value, user):
                    completed.append((value, self.read(ENABLE)))

                self.cpu.hook_add(UC_HOOK_MEM_WRITE, complete, begin=CLAIM, end=CLAIM)
                self.call('hal_interrupt_set_threshold', 10)
                self.assertEqual(self.read(THRESHOLD), 7 if target == 'cl1-2606' else 10)
                self.call('hal_interrupt_set_threshold', 1)
                self.assertEqual(self.call('hal_interrupt_alloc', 0, 1, self.symbols['callback'], 0), -1)
                self.assertEqual(self.call('hal_interrupt_alloc', 3, 0, self.symbols['callback'], 0), -1)
                if target == 'cl1-2606':
                    self.assertEqual(self.call('hal_interrupt_alloc', 3, 8, self.symbols['callback'], 0), -1)
                self.assertEqual(self.cpu.reg_read(reg.UC_RISCV_REG_MTVEC), self.symbols[entry])
                self.assertEqual(self.call('hal_interrupt_init'), 0)
                self.assertEqual(self.read(THRESHOLD), 1)
                for op in ('enable', 'disable', 'free'):
                    self.assertEqual(self.call('hal_interrupt_' + op, 3), -3)
                args = (3, 2, self.symbols['callback'], 3)
                self.assertEqual(self.call('hal_interrupt_alloc', *args), 0)
                self.assertEqual(self.call('hal_interrupt_alloc', *args), -6)
                self.assertEqual(self.call('hal_interrupt_enable', 3), 0)
                self.assertEqual(self.call('hal_interrupt_disable', 3), 0)
                self.assertEqual(self.read(ENABLE), 0)
                self.assertEqual(self.call('hal_interrupt_enable', 3), 0)
                self.trap(entry, 0x8000000b)  # claim zero
                self.assertEqual(completed, [])
                self.cpu.mem_write(CLAIM, (3).to_bytes(4, 'little'))
                self.trap(entry, 0x8000000b)
                self.assertEqual(completed, [(3, 8)])
                self.assertEqual(self.read(ENABLE), 0)
                self.assertEqual(self.read(0x0c00000c), 0)
                self.assertEqual(self.read(self.symbols['calls']), 1)
                self.assertEqual(self.call('hal_interrupt_free', 3), -3)
                self.assertEqual(self.call('hal_interrupt_alloc', *args), 0)
                self.assertEqual(self.read(ENABLE), 0)
                for cause in (2, 3, 5, 7, 0x80000007):
                    self.trap(entry, cause, fault='hal_exception_handler')
                self.assertEqual(completed, [(3, 8)])

    def test_pfic_fault_frame(self):
        self.load('rv32imac_zicsr_zifencei', 'ilp32', 'ch32v103')
        self.cpu.mem_map(0xe000e000, 0x1000)
        self.assertEqual(self.call('hal_interrupt_alloc', 14, 1, self.symbols['callback'], 14), 0)
        self.assertEqual(self.call('hal_interrupt_enable', 14), 0)
        self.trap('ecos_ch32v103_trap_entry', 0x8000000e)
        self.assertEqual(self.read(self.symbols['calls']), 1)
        self.assertEqual(self.call('hal_interrupt_free', 14), -3)
        self.trap('ecos_ch32v103_trap_entry', 2, 0xdead, 'ecos_ch32v103_exception_handler')
        address = self.symbols['ecos_ch32v103_last_fault']
        self.assertEqual([self.read(address + k) for k in (0, 4, 8)], [2, STOP, 0xdead])
