# Load with `source report.gdb` after connecting to the halted target.
# The command only reads target memory. All addresses refer to the test image.
define cl1-pll-report
  set $cl1_status = (unsigned int *)0x01803fd8
  printf "ref=%u Hz  result=0x%08x  row=%u  phase=%u\n", $cl1_status[0], $cl1_status[6], $cl1_status[2] >> 8, $cl1_status[2] & 255
  if $cl1_status[6] == 0xdeadc0de
    printf "failure line=%u  expected=0x%08x  got=0x%08x  recovery=%d\n", $cl1_status[5], $cl1_status[4], $cl1_status[3], (int)$cl1_status[1]
  end
  printf "row    target        CPU        AXI        AHB        APB   SELECT      DIV0  RAM\n"
  set $cl1_i = 0
  while $cl1_i < 5
    set $cl1_row = (unsigned int *)(0x01803f00 + $cl1_i * 32)
    printf "%3u %10u %10u %10u %10u %10u %08x  %08x  %u\n", $cl1_i, $cl1_row[0], $cl1_row[1], $cl1_row[2], $cl1_row[3], $cl1_row[4], $cl1_row[5], $cl1_row[6], $cl1_row[7]
    set $cl1_i = $cl1_i + 1
  end
end
document cl1-pll-report
Display the CL1-2606 pll_sweep DSRAM mailbox and per-step clock measurements in Hz.
The selected target must be stopped. See the SoC README for result and phase codes.
end
