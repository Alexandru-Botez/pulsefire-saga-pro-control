"""Protocol encoders and decoders, checked against bytes captured from a real Saga Pro."""

import unittest

from saga_pro.device import protocol as P
from saga_pro.device.protocol import Command, DpiStage, DpiTable


def report(hex_bytes: str) -> bytes:
    """A 64-byte input report from its leading bytes."""
    return bytes.fromhex(hex_bytes).ljust(P.REPORT_SIZE, b"\x00")


def ack(cmd_hi: int, cmd_lo: int, status: int = 0) -> bytes:
    data = bytearray(P.REPORT_SIZE)
    data[0], data[1] = P.ACK_REPORT, P.ACK_SUB
    data[P.ACK_CMD_OFFSET], data[P.ACK_CMD_OFFSET + 1] = cmd_hi, cmd_lo
    data[P.ACK_STATUS_OFFSET] = status
    return bytes(data)


class PacketTests(unittest.TestCase):
    def test_packets_are_padded_to_the_report_size(self):
        pkt = P.build_packet(Command.BATTERY_READ)
        self.assertEqual(len(pkt), P.REPORT_SIZE)
        self.assertEqual(pkt[:2], b"\x50\x02")
        self.assertEqual(pkt[2:], bytes(P.REPORT_SIZE - 2))

    def test_oversized_payload_is_rejected(self):
        with self.assertRaises(ValueError):
            P.build_packet(Command.DPI_TABLE_WRITE, bytes(P.REPORT_SIZE))

    def test_reply_matching(self):
        self.assertTrue(P.is_reply_for(report("51 02 64"), Command.BATTERY_READ))
        self.assertFalse(P.is_reply_for(report("33 02"), Command.BATTERY_READ))
        self.assertTrue(P.is_ack_for(ack(0x32, 0x01), Command.DPI_TABLE_WRITE))
        self.assertFalse(P.is_ack_for(ack(0x32, 0x01), Command.LIGHT_MODE_WRITE))
        self.assertFalse(P.is_ack_for(b"\xff\x01", Command.DPI_TABLE_WRITE))   # too short


class DpiTests(unittest.TestCase):
    def test_dpi_codes(self):
        self.assertEqual(P.dpi_to_code(400), 7)
        self.assertEqual(P.code_to_dpi(7), 400)
        self.assertEqual(P.clamp_dpi(10), P.DPI_MIN)
        self.assertEqual(P.clamp_dpi(99999), P.DPI_MAX)
        self.assertEqual(P.clamp_dpi(1620), 1600)                  # rounded to steps of 50
        self.assertEqual(P.clamp_dpi(825), 850)                    # half way: up (also 875 -> 900)
        self.assertEqual(P.clamp_dpi(875), 900)
        for dpi in range(P.DPI_MIN, P.DPI_MAX + 1, P.DPI_STEP):
            self.assertEqual(P.code_to_dpi(P.dpi_to_code(dpi)), dpi)

    def test_parse_captured_dpi_table(self):
        # First 20 bytes captured from the mouse (1000 Hz, stages 1-4 on, stage 2 active);
        # stages 4 and 5 are filled in by hand.
        rep = report("33 02 08 0f 01 07 00 ff 00 00 0f 00 00 00 ff 1f 00 ff ff 00"
                     "3f 00 00 ff 00 7f 00 ff ff ff")
        table = P.parse_dpi_table(rep)
        self.assertEqual(table.polling_rate, 1000)
        self.assertEqual(table.active_stage, 1)
        self.assertEqual([s.dpi for s in table.stages], [400, 800, 1600, 3200, 6400])
        self.assertEqual([s.enabled for s in table.stages], [True, True, True, True, False])
        self.assertEqual(table.stages[0].color, (255, 0, 0))
        self.assertEqual(table.stages[1].hex_color, "#0000FF")
        self.assertEqual(table.active_dpi, 800)

    def test_encode_then_parse_round_trip(self):
        stages = [DpiStage(400, (255, 0, 0)), DpiStage(1250, (1, 2, 3)), DpiStage(26000, (0, 0, 255), False),
                  DpiStage(3200, (9, 9, 9)), DpiStage(200, (255, 255, 255), False)]
        table = DpiTable(polling_rate=4000, active_stage=3, stages=stages)
        pkt = P.encode_dpi_table(table, P.SAVED_SLOT)
        self.assertEqual(pkt[:4], b"\x32\x01\x01\x00")                  # command, slot 1
        # The mouse's reply carries the table where the write payload has it, minus the slot.
        back = P.parse_dpi_table(bytes([0x33, 0x02]) + pkt[4:])
        self.assertEqual(back.polling_rate, 4000)
        self.assertEqual(back.active_stage, 3)
        self.assertEqual([(s.dpi, s.color, s.enabled) for s in back.stages],
                         [(s.dpi, s.color, s.enabled) for s in stages])

    def test_disabled_active_stage_falls_back_to_first_enabled(self):
        stages = [DpiStage(400, enabled=False), DpiStage(800), DpiStage(1600), DpiStage(3200), DpiStage(6400)]
        pkt = P.encode_dpi_table(DpiTable(1000, 0, stages))
        self.assertEqual(pkt[6], 1)

    def test_invalid_tables_are_rejected(self):
        five = [DpiStage(800) for _ in range(5)]
        with self.assertRaises(ValueError):
            P.encode_dpi_table(DpiTable(1000, 0, five[:4]))
        with self.assertRaises(ValueError):
            P.encode_dpi_table(DpiTable(333, 0, five))
        with self.assertRaises(ValueError):
            P.encode_dpi_table(DpiTable(1000, 0, [DpiStage(800, enabled=False) for _ in range(5)]))

    def test_polling_rate_codes_are_a_bijection(self):
        self.assertEqual(len(set(P.POLLING_TO_CODE.values())), len(P.POLLING_TO_CODE))
        for hz in P.SUPPORTED_POLLING_RATES:
            self.assertEqual(P.CODE_TO_POLLING[P.POLLING_TO_CODE[hz]], hz)


class BatteryTests(unittest.TestCase):
    def test_parse_captured_battery_reply(self):
        info = P.parse_battery(report("51 02 64 02 17 00 d3 10 01 00 0a"))
        self.assertEqual(info.level, 100)
        self.assertEqual(info.charge, P.ChargeStatus.FULLY_CHARGED)
        self.assertEqual(info.temperature_c, 23)
        self.assertEqual(info.voltage_mv, 4307)
        self.assertEqual(info.low_alert_pct, 10)

    def test_unknown_charge_byte(self):
        self.assertEqual(P.ChargeStatus.from_byte(0x42), P.ChargeStatus.UNKNOWN)
        self.assertEqual(P.ChargeStatus.CHARGING.label, "Charging")

    def test_link_events(self):
        # Captured from the 2.4 GHz dongle: link lost, then back ~1.6 s later.
        self.assertIs(P.parse_link_event(report("fb 0a 00 00 00 00 00 00")), False)
        self.assertIs(P.parse_link_event(report("fb 0a 01 00 00 00 00 00")), True)
        self.assertIsNone(P.parse_link_event(report("fb 01 01 00 01")))          # a button press
        self.assertIsNone(P.parse_link_event(report("fb 0a 07")))
        self.assertIsNone(P.parse_link_event(report("51 02 64")))
        self.assertIsNone(P.parse_link_event(bytes([0xFB])))
        self.assertTrue(P.is_dpi_stage_event(report("fb 08 02")))
        self.assertFalse(P.is_dpi_stage_event(report("fb 0a 00")))

    def test_dpi_stage_event_carries_stage_and_dpi(self):
        self.assertEqual(P.parse_dpi_stage_event(report("fb 08 00 07")), (0, 400))
        self.assertEqual(P.parse_dpi_stage_event(report("fb 08 01 0f 00")), (1, 800))
        self.assertEqual(P.parse_dpi_stage_event(report("fb 08 04 07 02")), (4, 26000))
        self.assertEqual(P.parse_dpi_stage_event(bytes.fromhex("fb08")), (None, None))      # short
        self.assertEqual(P.parse_dpi_stage_event(report("fb 08 02")), (2, None))            # no DPI code
        self.assertEqual(P.parse_dpi_stage_event(report("fb 08 09 ff ff")), (None, None))   # out of range

    def test_connection(self):
        self.assertTrue(P.parse_connection(report("53 01 01")))
        self.assertFalse(P.parse_connection(report("53 01 00")))


class LightingProtocolTests(unittest.TestCase):
    # Expected bytes are what the app sent to the mouse during the live tests.
    def test_light_mode_frames(self):
        self.assertEqual(P.encode_light_mode(P.LIGHT_MODE_FRAMES, P.SAVED_SLOT, 50)[:8],
                         bytes.fromhex("42 02 01 00 06 32 00 00"))

    def test_light_mode_off_has_no_speed(self):
        self.assertEqual(P.encode_light_mode(P.LIGHT_MODE_OFF, P.LIVE_SLOT, 50)[:6], bytes.fromhex("42 02 00 00 00 00"))

    def test_light_mode_speed_is_clamped(self):
        self.assertEqual(P.encode_light_mode(P.LIGHT_MODE_FRAMES, 0, 0)[5], 1)
        self.assertEqual(P.encode_light_mode(P.LIGHT_MODE_FRAMES, 0, 500)[5], 100)

    def test_frames_header_and_frame(self):
        self.assertEqual(P.encode_frames_header(1, P.SAVED_SLOT)[:8], bytes.fromhex("44 03 01 01 00 01 00 00"))
        self.assertEqual(P.encode_frames_header(80)[2:5], bytes([80, 80, 0]))
        self.assertEqual(P.encode_frame(0, (0xE3, 0x18, 0x37))[:8], bytes.fromhex("44 04 00 00 e3 18 37 00"))
        self.assertEqual(P.encode_frame(79, (300, -5, 10))[2:7], bytes([79, 0, 255, 0, 10]))   # clamped
        for bad in (0, P.MAX_FRAMES + 1):
            with self.assertRaises(ValueError):
                P.encode_frames_header(bad)

    def test_brightness(self):
        self.assertEqual(P.encode_brightness(5, P.SAVED_SLOT)[:5], bytes.fromhex("40 01 01 00 0d"))
        self.assertEqual(P.percent_to_brightness(100), 255)
        self.assertEqual(P.percent_to_brightness(-3), 0)
        for pct in range(0, 101):
            self.assertEqual(P.brightness_to_percent(P.percent_to_brightness(pct)), pct)
        self.assertEqual(P.parse_brightness(report("41 02 ff")), 100)

    def test_parse_factory_light_mode(self):
        rep = report("41 03 04 2b 00 00 fe")              # factory state: color cycle, speed 43
        self.assertTrue(P.is_light_mode_reply(rep))
        self.assertEqual(P.parse_light_mode(rep), (P.LIGHT_MODE_COLOR_CYCLE, 43))
        self.assertFalse(P.is_light_mode_reply(report("41 02 ff")))

    def test_frame_reply(self):
        self.assertTrue(P.is_frame_reply(report("45 04 1b 00"), 27))
        self.assertFalse(P.is_frame_reply(report("45 04 1b 00"), 28))
        self.assertFalse(P.is_frame_reply(report("45 02 1b 00"), 27))

    def test_saved_slot_acks_with_a_stale_command_id_still_count(self):
        # Captured during Save to mouse: the frame was ACKed as "42 02", the 42 02 as "44 04".
        self.assertTrue(P.is_light_write_ack(ack(0x42, 0x02)))
        self.assertTrue(P.is_light_write_ack(ack(0x44, 0x04)))
        self.assertTrue(P.is_light_write_ack(ack(0x44, 0x03)))
        self.assertTrue(P.is_light_write_ack(ack(0x40, 0x01)))

    def test_live_color_and_other_acks_never_count_as_light_writes(self):
        for cmd in (Command.LIVE_COLOR_SETUP, Command.LIVE_COLOR, Command.DPI_TABLE_WRITE, Command.LIGHT_MODE_READ):
            self.assertFalse(P.is_light_write_ack(ack(*cmd)), cmd)

    def test_live_color(self):
        self.assertEqual(P.encode_live_setup()[:4], bytes.fromhex("44 01 01 00"))
        self.assertEqual(P.encode_live_color((1, 2, 3))[:7], bytes.fromhex("44 02 00 00 01 02 03"))


if __name__ == "__main__":
    unittest.main()
