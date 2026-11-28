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
    BATTERY_ALERT = (0x50, 0x01)
    BATTERY_READ = (0x50, 0x02)
    CONNECTION_READ = (0x52, 0x01)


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
            ChargeStatus.CHARGER_ERROR: "Charger Error",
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


def is_reply_for(report: bytes, cmd: Tuple[int, int]) -> bool:
    return len(report) >= 2 and report[0] == (cmd[0] + 1) and report[1] == cmd[1]


def clamp_dpi(dpi: int) -> int:
    dpi = max(DPI_MIN, min(DPI_MAX, int(dpi)))
    return round(dpi / DPI_STEP) * DPI_STEP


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
