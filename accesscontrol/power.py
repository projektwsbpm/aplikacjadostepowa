"""Read Windows power status and issue one notification per outage/threshold."""
import ctypes
import sys
import time

POWER_EVENTS={'emergency_power':'warning','primary_power_restored':'info',
              'battery_monitoring':'warning','battery_critical':'error'}

class SystemPowerStatus(ctypes.Structure):
    _fields_ = [('ACLineStatus', ctypes.c_ubyte),
                ('BatteryFlag', ctypes.c_ubyte),
                ('BatteryLifePercent', ctypes.c_ubyte),
                ('SystemStatusFlag', ctypes.c_ubyte),
                ('BatteryLifeTime', ctypes.c_uint32),
                ('BatteryFullLifeTime', ctypes.c_uint32)]


def read_power_status():
    """Return (AC status, actual charge percentage); None means unknown."""
    if sys.platform != 'win32':
        return None,None
    status=SystemPowerStatus()
    try:
        read=ctypes.WinDLL('kernel32',use_last_error=True).GetSystemPowerStatus
        read.argtypes=[ctypes.POINTER(SystemPowerStatus)]
        read.restype=ctypes.c_int
        if not read(ctypes.byref(status)):
            return None,None
        ac=bool(status.ACLineStatus) if status.ACLineStatus in (0,1) else None
        percent=int(status.BatteryLifePercent) if status.BatteryLifePercent<=100 and not (status.BatteryFlag&128) else None
        return ac,percent
    except (OSError,AttributeError):
        return None,None


def read_ac_power():
    """Backward-compatible AC-only reader."""
    return read_power_status()[0]


def power_event_details(kind,observed_at,percent=None,simulated=False):
    if kind not in POWER_EVENTS:
        raise ValueError('Unknown power event')
    if percent is not None and (type(percent) is not int or not 0<=percent<=100):
        raise ValueError('Invalid battery percentage')
    if simulated and kind not in ('battery_monitoring','battery_critical'):
        raise ValueError('Only battery threshold events may be simulated')
    details={'observed_at':observed_at,'battery_percent':percent}
    if simulated: details['simulation']=True
    return details


class PowerMonitor:
    def __init__(self):
        self.previous=None
        self.monitor_sent=False
        self.critical_sent=False
        self.simulation_started=None

    def update(self,on_ac):
        if on_ac is None or on_ac==self.previous:
            return None
        previous=self.previous
        self.previous=on_ac
        if not on_ac: return 'emergency_power'
        if previous is False: return 'primary_power_restored'
        return None

    def poll(self,on_ac,percent,monitor=50,critical=20,simulate=False,now=None):
        now=time.monotonic() if now is None else now
        result=[]
        transition=self.update(on_ac)
        if transition:
            self.monitor_sent=self.critical_sent=False
            self.simulation_started=None
            result.append((transition,percent,False))
        if on_ac is not False:
            return result
        if simulate:
            if self.simulation_started is None:
                self.simulation_started=now
            if not self.monitor_sent:
                self.monitor_sent=True
                result.append(('battery_monitoring',monitor,True))
            if not self.critical_sent and now-self.simulation_started>=5:
                self.critical_sent=True
                result.append(('battery_critical',critical,True))
        else:
            self.simulation_started=None
            if percent is not None and not self.monitor_sent and percent<=monitor:
                self.monitor_sent=True
                result.append(('battery_monitoring',percent,False))
            if percent is not None and not self.critical_sent and percent<=critical:
                self.critical_sent=True
                result.append(('battery_critical',percent,False))
        return result
