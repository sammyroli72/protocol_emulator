; SPI controller, mode 0, full duplex. SCK = clk / (4 * divider).
; OUT pin = MOSI, IN pin 0 = MISO, side-set pin = SCK.
; Autopull and autopush at 8 bits, shift left (MSB first): the host writes the
; byte in bits 15:8 and reads the reply from bits 7:0.
; Needs divider >= 2, because inputs pass through a 2-stage synchronizer.
.program spi_mode0
.side_set 1
.wrap_target
    out pins, 1  side 0 [1]   ; data out while SCK is low; stalls here when idle
    in  pins, 1  side 1 [1]   ; rising edge: both sides sample
.wrap
