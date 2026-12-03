`timescale 1ns/1ps
module ecos2609_tb;
  bit clk = 0, audio_clk = 0, reset_n = 0;
  bit pll;
  logic spi_clk, mosi, miso, tx;
  logic [1:0] cs;
  wire [15:0] gpio0_in, gpio1_in;
  wire [15:0] gpio0_out, gpio1_out, gpio0_dir, gpio1_dir;
  tri [15:0] gpio0;
  integer core_index = 0;
  always #20 clk = ~clk;
  always #40.690104 audio_clk = ~audio_clk;
  initial begin
    pll = $test$plusargs("pll");
    if ($value$plusargs("core=%d", core_index)) begin end
    #1000 reset_n = 1;
    #500000000;
    $fatal(1, "SDK smoke timed out");
  end
  soc_top dut (
    .osc_clk_25m_i(clk), .osc_clk_12288k_i(audio_clk),
    .ext_rst_n_i(reset_n), .pll_en_i(pll), .clk_cfg_i(3'd2),
    .core_sel_i(core_index[4:0]), .clk_test_o(), .core_irq_i(1'b0),
    .old_ip_spi_flash_clk_o(spi_clk), .old_ip_spi_flash_cs_o(cs),
    .old_ip_spi_flash_mosi_o(mosi), .old_ip_spi_flash_miso_i(miso),
    .old_ip_uart_rx_i(1'b1), .old_ip_uart_tx_o(tx),
    .gpio_0_gpio_in_i(gpio0_in), .gpio_0_gpio_out_o(gpio0_out),
    .gpio_0_gpio_dir_o(gpio0_dir), .gpio_1_gpio_in_i(gpio1_in),
    .gpio_1_gpio_out_o(gpio1_out), .gpio_1_gpio_dir_o(gpio1_dir)
  );
  for (genvar i = 0; i < 16; i++) begin
    assign gpio0[i] = gpio0_dir[i] ? gpio0_out[i] : 1'bz;
    if (i == 1)
      assign gpio1_in[i] = gpio1_out[0]; // UART1 TX -> RX
    else
      assign gpio1_in[i] = gpio1_dir[i] ? gpio1_out[i] : 1'b1;
  end
  assign gpio0_in = gpio0;
  ESP_PSRAM64H #(0) psram(.sclk(gpio0[8]), .csn(gpio0[0]), .sio(gpio0[7:4]));
  ecos2609_boot_flash flash(.clk(spi_clk), .csn(cs[0]), .mosi(mosi), .miso(miso));
  // Standard SPI response fixture for FIFO streaming, including a partial word.
  // This controller launches the first data bit on its first falling edge.
  integer response_bits = -1;
  wire [7:0] response_byte = 8'h31 + 8'(response_bits / 8);
  assign gpio0[10] = gpio0_dir[10] ? 1'bz : response_byte[7 - response_bits % 8];
  always @(negedge gpio0[15] or posedge gpio0[13]) begin
    if (gpio0[13]) response_bits = -1;
    else response_bits = response_bits + 1;
  end

  // Decode real UART0 pin traffic (25 MHz / 16 / rounded divisor 14).
  initial begin
    byte ch;
    wait(reset_n);
    forever begin
      @(negedge tx);
      #13440;
      for (int i = 0; i < 8; i++) begin
        ch[i] = tx;
        #8960;
      end
      $write("%c", ch);
      $fflush();
    end
  end
  bit gpio_low, gpio_high, pwm_low, pwm_high, cs0_seen, cs1_seen;
  always @(posedge clk) if (reset_n) begin
    if (gpio1_dir[14]) begin
      if (gpio1_out[14]) gpio_high <= 1; else gpio_low <= 1;
    end
    if (dut.u_gpio_1_if.gpio_alt_0_out_i[10]) pwm_high <= 1; else pwm_low <= 1;
    if (dut.u_spi_0_if.spi_nss_o[0] == 0) cs0_seen <= 1;
    if (dut.u_spi_0_if.spi_nss_o[1] == 0) cs1_seen <= 1;
  end
  initial begin
    wait(reset_n);
    wait(dut.u_apb4_archinfo_0.s_arch_idh_q == 24'h050a55 ||
         dut.u_apb4_archinfo_0.s_arch_idh_q == 24'h0fa115);
    if (dut.u_apb4_archinfo_0.s_arch_idh_q != 24'h050a55)
      $fatal(1, "Firmware reported failure");
    if (!(gpio_low && gpio_high && pwm_low && pwm_high && cs0_seen && cs1_seen))
      $fatal(1, "Missing GPIO/PWM/QSPI pad activity");
    #200000;
    $display("[TB][SDK2609] PASS core=%0d pll=%0d", core_index, pll);
    $finish;
  end
endmodule

// Functional boot Flash model: standard 03h read, mode 0, 24-bit addresses.
// This tests the RTL SPI controller; erase/program and analog timing are omitted.
module ecos2609_boot_flash(input clk, csn, mosi, output reg miso = 1);
  byte unsigned memory[0:16*1024*1024-1];
  string firmware;
  reg [31:0] header;
  integer bits = 0, address = 0, output_bit = 7;
  initial begin
    if (!$value$plusargs("firmware=%s", firmware)) $fatal(1, "Missing firmware hex");
    $readmemh(firmware, memory);
  end
  always @(posedge clk or posedge csn) begin
    if (csn) begin
      bits = 0;
      header = 0;
      output_bit = 7;
    end else if (bits < 32) begin
      header = {header[30:0], mosi};
      bits = bits + 1;
      if (bits == 32) begin
        if (header[31:24] != 8'h03) $fatal(1, "Unsupported boot Flash command %x", header);
        address = {8'b0, header[23:0]};
      end
    end
  end
  always @(negedge clk) if (!csn && bits == 32) begin
    miso = memory[address][output_bit];
    if (output_bit == 0) begin
      output_bit = 7;
      address = (address + 1) & 'hffffff;
    end else output_bit = output_bit - 1;
  end
endmodule
