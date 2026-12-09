"""
HyperX Pulsefire Saga Pro HID protocol encoder/decoder.
Based on the NGENUITY universal HID protocol (64-byte reports, UsagePage 0xFF13).
Verified live against HyperX Pulsefire Saga Pro (VID 0x03F0, PID 0x04BF).
"""

from dataclasses import dataclass, field
from enum import IntEnum
from typing import List, Optional, Tuple

VENDOR_ID = 0x03F0
# Confirmed via DeviceInfo (11 01) on HyperX Pulsefire Saga Pro:
# 0x04BF = Wired USB-C, 0x06BF = 2.4GHz Wireless Dongle, 0x05BF / 0x07BF = alternate/BT/dongle PIDs
SAGA_PRO_PIDS = (0x04BF, 0x06BF, 0x05BF, 0x07BF)
WIRED_PIDS = (0x04BF,)
WIRELESS_PIDS = (0x06BF, 0x05BF, 0x07BF)

REPORT_SIZE = 64
LIVE_SLOT = 0
SAVED_SLOT = 1

DPI_MIN = 200
DPI_MAX = 26000
DPI_STEP = 50
MAX_STAGES = 5
STAGE_SIZE = 5

ACK_REPORT = 0xFF
ACK_SUB = 0x01
ACK_CMD_OFFSET = 14
ACK_STATUS_OFFSET = 16

EVENT_REPORT = 0xFB
EVENT_DPI_STAGE = 0x08
EVENT_LINK = 0x0A


class Command:
    DEVICE_INFO = (0x10, 0x01)
    DPI_TABLE_WRITE = (0x32, 0x01)
    DPI_TABLE_READ = (0x32, 0x02)
    BRIGHTNESS_WRITE = (0x40, 0x01)
    BRIGHTNESS_READ = (0x40, 0x02)
    LIGHT_MODE_WRITE = (0x42, 0x02)
    LIGHT_MODE_READ = (0x42, 0x03)
    LIVE_COLOR_SETUP = (0x44, 0x01)
    LIVE_COLOR = (0x44, 0x02)
    FRAMES_HEADER = (0x44, 0x03)
    FRAME_DATA = (0x44, 0x04)
    BATTERY_ALERT = (0x50, 0x01)
    BATTERY_READ = (0x50, 0x02)
    CONNECTION_READ = (0x52, 0x01)


# ---- Lighting (one RGB zone) --------------------------------------------------------------
# The mouse plays a looped table of colors on its own ("frame light" mode, 6): the app renders
# one loop of an effect, uploads it frame by frame (44 03 header, 44 04 per frame), then
# switches the slot to frame light (42 02). Slot 0 is live, slot 1 survives power cycles.
# Mode 0 turns the LED off. 44 02 sets a live color that holds ~1.5 s unless resent.
# Reads (40 02, 42 03) ignore the slot and always return the live values, so a write to the
# saved slot cannot be read back.
LIGHT_MODE_OFF = 0x00
LIGHT_MODE_COLOR_CYCLE = 0x04   # firmware rainbow (factory default)
LIGHT_MODE_FRAMES = 0x06
MAX_FRAMES = 80                 # loop length NGENUITY uploads; the firmware plays it as is
LIGHT_REPLY_IDS = (0x41, 0x43)  # the Saga Pro answers 42 03 with report 41 (the Haste 2 with 43)
LIGHT_WRITE_COMMANDS = (Command.BRIGHTNESS_WRITE, Command.LIGHT_MODE_WRITE, Command.FRAMES_HEADER,
                        Command.FRAME_DATA)


POLLING_TO_CODE = {
    125: 0x40,
    250: 0x20,
    500: 0x10,
    1000: 0x08,
    2000: 0x04,
    4000: 0x02,
    8000: 0x01,
}
CODE_TO_POLLING = {v: k for k, v in POLLING_TO_CODE.items()}
SUPPORTED_POLLING_RATES = (125, 250, 500, 1000, 2000, 4000)


class ChargeStatus(IntEnum):
    NOT_CHARGING = 0x00
    CHARGING = 0x01
    FULLY_CHARGED = 0x02
    CHARGER_ERROR = 0x03
    UNKNOWN = 0xFF

    @classmethod
    def from_byte(cls, value: int) -> "ChargeStatus":
        try:
            return cls(value)
        except ValueError:
            return cls.UNKNOWN

    @property
    def label(self) -> str:
        return {
            ChargeStatus.NOT_CHARGING: "Discharging",
            ChargeStatus.CHARGING: "Charging",
            ChargeStatus.FULLY_CHARGED: "Full",
            ChargeStatus.CHARGER_ERROR: "Charger error",
            ChargeStatus.UNKNOWN: "Unknown",
        }[self]


@dataclass
class BatteryInfo:
    level: int
    charge: ChargeStatus
    temperature_c: int
    voltage_mv: int
    low_alert_pct: int = 10


@dataclass
class DpiStage:
    dpi: int
    color: Tuple[int, int, int] = (255, 0, 0)
    enabled: bool = True

    @property
    def hex_color(self) -> str:
        r, g, b = self.color
        return f"#{r:02X}{g:02X}{b:02X}"


@dataclass
class DpiTable:
    polling_rate: int
    active_stage: int
    stages: List[DpiStage] = field(default_factory=list)

    @property
    def active_dpi(self) -> int:
        if 0 <= self.active_stage < len(self.stages):
            return self.stages[self.active_stage].dpi
        return 800


def build_packet(cmd: Tuple[int, int], payload: bytes = b"") -> bytes:
    header = bytes([cmd[0], cmd[1]]) + payload
    if len(header) > REPORT_SIZE:
        raise ValueError(f"Packet payload too large: {len(header)} > {REPORT_SIZE}")
    return header.ljust(REPORT_SIZE, b"\x00")


def is_ack_for(report: bytes, cmd: Tuple[int, int]) -> bool:
    return (
        len(report) > ACK_STATUS_OFFSET
        and report[0] == ACK_REPORT
        and report[1] == ACK_SUB
        and report[ACK_CMD_OFFSET] == cmd[0]
        and report[ACK_CMD_OFFSET + 1] == cmd[1]
    )


def is_light_write_ack(report: bytes) -> bool:
    """ACK of any lighting write (brightness, mode, frame header, frame). Writes to the saved
    slot are ACKed with the ID of the previous saved-slot write (the Saga Pro answers a frame
    with "42 02", the following 42 02 with "44 04"), so for those only the status can be trusted.
    The live-color ACKs (44 01 / 44 02, sent ~15 times a second while previewing) never count."""
    return any(is_ack_for(report, cmd) for cmd in LIGHT_WRITE_COMMANDS)


def is_reply_for(report: bytes, cmd: Tuple[int, int]) -> bool:
    return len(report) >= 2 and report[0] == (cmd[0] + 1) and report[1] == cmd[1]


def clamp_dpi(dpi: int) -> int:
    dpi = max(DPI_MIN, min(DPI_MAX, int(dpi)))
    return (dpi + DPI_STEP // 2) // DPI_STEP * DPI_STEP          # half way goes up: 825 -> 850


def dpi_to_code(dpi: int) -> int:
    dpi = clamp_dpi(dpi)
    return (dpi // DPI_STEP) - 1


def code_to_dpi(code: int) -> int:
    return (code + 1) * DPI_STEP


def parse_battery(report: bytes) -> BatteryInfo:
    level = report[2]
    charge = ChargeStatus.from_byte(report[3])
    temp = int.from_bytes(report[4:6], "little", signed=True)
    voltage = int.from_bytes(report[6:8], "little", signed=False)
    alert = report[10] if len(report) > 10 else 10
    return BatteryInfo(
        level=level,
        charge=charge,
        temperature_c=temp,
        voltage_mv=voltage,
        low_alert_pct=alert,
    )


def parse_connection(report: bytes) -> bool:
    return len(report) > 2 and report[2] == 1


def parse_link_event(report: bytes) -> Optional[bool]:
    """The 2.4 GHz dongle reports its radio link on its own: fb 0a 00 = lost (the mouse went to
    sleep, or the link is re-syncing, which takes ~1.6 s), fb 0a 01 = back. None for any other report."""
    if len(report) >= 3 and report[0] == EVENT_REPORT and report[1] == EVENT_LINK and report[2] in (0, 1):
        return report[2] == 1
    return None


def is_dpi_stage_event(report: bytes) -> bool:
    """fb 08 ...: the DPI button on the mouse switched the stage."""
    return len(report) >= 2 and report[0] == EVENT_REPORT and report[1] == EVENT_DPI_STAGE


def parse_dpi_stage_event(report: bytes) -> Tuple[Optional[int], Optional[int]]:
    """fb 08 <stage> <DPI code, u16 little endian>: (stage index, DPI). Either is None when the
    report does not carry a usable value (short report, stage or DPI out of range)."""
    stage = report[2] if len(report) > 2 and report[2] < MAX_STAGES else None
    dpi = None
    if len(report) > 3:
        code = report[3] | ((report[4] << 8) if len(report) > 4 else 0)
        value = code_to_dpi(code)
        if DPI_MIN <= value <= DPI_MAX:
            dpi = value
    return stage, dpi


def parse_dpi_table(report: bytes) -> DpiTable:
    polling_code = report[2]
    polling_rate = CODE_TO_POLLING.get(polling_code, 1000)
    mask = report[3]
    active_stage = report[4]

    stages: List[DpiStage] = []
    default_colors = [
        (255, 0, 0),
        (0, 0, 255),
        (255, 255, 0),
        (0, 255, 0),
        (255, 255, 255),
    ]
    default_dpis = [400, 800, 1600, 3200, 6400]

    for i in range(MAX_STAGES):
        offset = 5 + i * STAGE_SIZE
        code = int.from_bytes(report[offset : offset + 2], "little")
        dpi = code_to_dpi(code)
        r, g, b = report[offset + 2], report[offset + 3], report[offset + 4]
        enabled = bool((mask >> i) & 1)
        if dpi < DPI_MIN or dpi > DPI_MAX:
            dpi = default_dpis[i]
            r, g, b = default_colors[i]
        stages.append(DpiStage(dpi=dpi, color=(r, g, b), enabled=enabled))

    if not any(s.enabled for s in stages):
        stages[0].enabled = True
    if not (0 <= active_stage < MAX_STAGES) or not stages[active_stage].enabled:
        active_stage = next(i for i, s in enumerate(stages) if s.enabled)

    return DpiTable(polling_rate=polling_rate, active_stage=active_stage, stages=stages)


def encode_dpi_table(table: DpiTable, slot: int = LIVE_SLOT) -> bytes:
    if len(table.stages) != MAX_STAGES:
        raise ValueError(f"Expected {MAX_STAGES} DPI stages, got {len(table.stages)}")
    if table.polling_rate not in POLLING_TO_CODE:
        raise ValueError(f"Unsupported polling rate: {table.polling_rate} Hz")

    mask = 0
    for i, stage in enumerate(table.stages):
        if stage.enabled:
            mask |= 1 << i
    if mask == 0:
        raise ValueError("At least one DPI stage must be enabled")

    active = table.active_stage
    if not ((mask >> active) & 1):
        active = next(i for i, s in enumerate(table.stages) if s.enabled)

    payload = bytearray()
    payload += int(slot).to_bytes(2, "little")
    payload.append(POLLING_TO_CODE[table.polling_rate])
    payload.append(mask)
    payload.append(active)
    for stage in table.stages:
        code = dpi_to_code(stage.dpi)
        payload += code.to_bytes(2, "little")
        r, g, b = stage.color
        payload += bytes([r & 0xFF, g & 0xFF, b & 0xFF])

    return build_packet(Command.DPI_TABLE_WRITE, bytes(payload))


# ---- lighting encoders / decoders ------------------------------------------------------------

def _rgb_bytes(color: Tuple[int, int, int]) -> bytes:
    return bytes(max(0, min(255, int(c))) for c in color[:3])


def percent_to_brightness(percent: int) -> int:
    return round(max(0, min(100, int(percent))) * 255 / 100)


def brightness_to_percent(value: int) -> int:
    return round(max(0, min(255, int(value))) * 100 / 255)


def encode_brightness(percent: int, slot: int = LIVE_SLOT) -> bytes:
    payload = int(slot).to_bytes(2, "little") + bytes([percent_to_brightness(percent)])
    return build_packet(Command.BRIGHTNESS_WRITE, payload)


def parse_brightness(report: bytes) -> int:
    """Reply 41 02 <0..255> -> percent."""
    return brightness_to_percent(report[2])


def encode_light_mode(mode: int, slot: int = LIVE_SLOT, speed: int = 50) -> bytes:
    """42 02: switch a slot to `mode` (0 off, 6 frame light) with `speed` 1..100."""
    payload = int(slot).to_bytes(2, "little") + bytes([mode & 0xFF])
    if mode != LIGHT_MODE_OFF:
        payload += max(1, min(100, int(speed))).to_bytes(2, "little")
    return build_packet(Command.LIGHT_MODE_WRITE, payload)


def is_light_mode_reply(report: bytes) -> bool:
    return len(report) >= 3 and report[0] in LIGHT_REPLY_IDS and report[1] == Command.LIGHT_MODE_READ[1]


def parse_light_mode(report: bytes) -> Tuple[int, int]:
    """Reply <41|43> 03 <mode> <speed u16> ... -> (mode, speed)."""
    return report[2], int.from_bytes(report[3:5], "little")


def encode_frames_header(frame_count: int, slot: int = LIVE_SLOT) -> bytes:
    """44 03 <frames u8> <packets u16> <slot u16> 00 — one packet per frame (one LED)."""
    if not 1 <= frame_count <= MAX_FRAMES:
        raise ValueError(f"Frame count must be 1..{MAX_FRAMES}, got {frame_count}")
    payload = bytes([frame_count]) + frame_count.to_bytes(2, "little") + int(slot).to_bytes(2, "little") + b"\x00"
    return build_packet(Command.FRAMES_HEADER, payload)


def encode_frame(index: int, color: Tuple[int, int, int]) -> bytes:
    return build_packet(Command.FRAME_DATA, int(index).to_bytes(2, "little") + _rgb_bytes(color))


def is_frame_reply(report: bytes, index: int) -> bool:
    """The mouse confirms each frame with 45 04 <index u16>."""
    return (len(report) >= 4 and report[0] == Command.FRAME_DATA[0] + 1 and report[1] == Command.FRAME_DATA[1]
            and int.from_bytes(report[2:4], "little") == index)


def encode_live_setup() -> bytes:
    return build_packet(Command.LIVE_COLOR_SETUP, b"\x01\x00")   # one page of LED data


def encode_live_color(color: Tuple[int, int, int]) -> bytes:
    return build_packet(Command.LIVE_COLOR, b"\x00\x00" + _rgb_bytes(color))
