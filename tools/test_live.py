"""Live verification test against connected HyperX Pulsefire Saga Pro."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from saga_pro.device.hid_win32 import SagaProDevice
from saga_pro.device.protocol import encode_dpi_table, parse_dpi_table
from saga_pro.ui.tray_icon import create_battery_hicon, user32


def main():
    # 1. Test GDI tray icon rendering & cleanup
    for lvl, chg, slp in [(100, False, False), (38, True, False), (12, False, False), (None, False, True), (None, False, False)]:
        hicon = create_battery_hicon(lvl, charging=chg, asleep=slp)
        assert hicon, f"Failed to create HICON for ({lvl}, {chg}, {slp})"
        assert user32.DestroyIcon(hicon), "Failed to destroy HICON"
    print("[PASS] Tray battery HICON rendering & cleanup")

    # 2. Test live HID connection, battery, and DPI table read
    dev = SagaProDevice()
    try:
        info = dev.ensure_connected()
        print(f"[PASS] Connected: {info.product_name} ({info.connection_label}, VID=0x{info.vid:04X}, PID=0x{info.pid:04X})")

        bat = dev.read_battery()
        print(f"[PASS] Battery: {bat.level}% ({bat.charge.label}), {bat.voltage_mv} mV, {bat.temperature_c} C")
        assert 0 <= bat.level <= 100

        table = dev.read_dpi_table(0)
        print(f"[PASS] Read DPI table: polling={table.polling_rate} Hz, active=Stage {table.active_stage + 1} ({table.active_dpi} DPI)")
        for i, s in enumerate(table.stages):
            state = "ON " if s.enabled else "OFF"
            active = " <-- ACTIVE" if i == table.active_stage else ""
            print(f"       Stage {i + 1}: [{state}] {s.dpi:5d} DPI  {s.hex_color}{active}")

        light = dev.read_lighting(0)
        print(f"[PASS] Lighting: mode {light.mode}, speed {light.speed}, brightness {light.brightness}%")

        # 3. Verify round-trip write with IDENTICAL settings (non-destructive!)
        confirmed = dev.write_dpi_table(table, save_to_onboard=False)
        assert confirmed.polling_rate == table.polling_rate
        assert confirmed.active_stage == table.active_stage
        assert [s.dpi for s in confirmed.stages] == [s.dpi for s in table.stages]
        assert [s.enabled for s in confirmed.stages] == [s.enabled for s in table.stages]
        print("[PASS] Verified live write & readback (unchanged settings ACKed cleanly)")
    finally:
        dev.close()


if __name__ == "__main__":
    main()
