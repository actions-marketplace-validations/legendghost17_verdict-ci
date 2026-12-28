from enum import IntEnum


class ExitCode(IntEnum):
    PASS = 0
    GATE_FAILED = 1
    CONFIG_OR_IO_ERROR = 2