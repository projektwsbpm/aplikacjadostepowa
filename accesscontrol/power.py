"""Laptop AC status supplies the demonstrator's emergency-power signal."""
import ctypes
import sys


class SystemPowerStatus(ctypes.Structure):
    _fields_ = [('ACLineStatus', ctypes.c_ubyte),
                ('BatteryFlag', ctypes.c_ubyte),
                ('BatteryLifePercent', ctypes.c_ubyte),
                ('SystemStatusFlag', ctypes.c_ubyte),
                ('BatteryLifeTime', ctypes.c_uint32),
                ('BatteryFullLifeTime', ctypes.c_uint32)]


def read_ac_power():
    """Return True for AC, False for battery, None for unavailable status."""
    if sys.platform != 'win32':
        return None
    status = SystemPowerStatus()
    try:
        read = ctypes.WinDLL('kernel32', use_last_error=True).GetSystemPowerStatus
        read.argtypes = [ctypes.POINTER(SystemPowerStatus)]
        read.restype = ctypes.c_int
        if not read(ctypes.byref(status)) or status.ACLineStatus not in (0, 1):
            return None
        return bool(status.ACLineStatus)
    except (OSError, AttributeError):
        return None


class PowerMonitor:
    def __init__(self):
        self.previous = None

    def update(self, on_ac):
        if on_ac is None or on_ac == self.previous:
            return None
        previous = self.previous
        self.previous = on_ac
        if not on_ac:
            return 'emergency_power'
        if previous is False:
            return 'primary_power_restored'
        return None
