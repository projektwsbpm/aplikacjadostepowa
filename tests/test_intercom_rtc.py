import asyncio
from collections import deque
from types import SimpleNamespace
import sys

import numpy as np

from accesscontrol import intercom_rtc as rtc


def test_opus_flows_in_both_directions(monkeypatch):
    """Use real ICE, DTLS-SRTP and Opus with virtual audio devices."""
    import aioice.ice

    sources = iter((440, 780))
    devices = []
    ready = set()

    class VirtualAudio:
        def __init__(self, _sounddevice, _echo):
            self.captured = asyncio.Queue(maxsize=6)
            self.playback = deque(maxlen=10)
            self.frequency = next(sources)
            self.task = asyncio.create_task(self.capture())
            devices.append(self)

        async def capture(self):
            index = 0
            while True:
                positions = np.arange(rtc.BLOCK_SIZE) + index
                samples = np.sin(2 * np.pi * self.frequency * positions / rtc.SAMPLE_RATE)
                if self.captured.full():
                    self.captured.get_nowait()
                self.captured.put_nowait((8000 * samples).astype(np.int16))
                index += rtc.BLOCK_SIZE
                await asyncio.sleep(.02)

        def close(self):
            self.task.cancel()

    def send(destination, kind, sdp):
        if kind == 'rtc_audio_ready':
            ready.add(destination)
        else:
            destination.messages.put_nowait(dict(type=kind, sdp=sdp))

    async def verify():
        # Both endpoints bind real ephemeral UDP sockets. Avoid depending on the
        # test runner's network adapters or the presence of a physical soundcard.
        monkeypatch.setattr(aioice.ice, 'get_host_addresses', lambda **_: ['127.0.0.1'])
        monkeypatch.setattr(rtc, 'DuplexAudio', VirtualAudio)
        monkeypatch.setitem(sys.modules, 'sounddevice', SimpleNamespace())
        controller = rtc.RtcCall(lambda *msg: send(station, *msg), None,
                                 initiator=True, echo_enabled=False)
        station = rtc.RtcCall(lambda *msg: send(controller, *msg), None,
                              initiator=False, echo_enabled=False)
        sessions = [asyncio.create_task(call.session()) for call in (controller, station)]
        try:
            async with asyncio.timeout(10):
                while len(devices) != 2 or any(len(device.playback) < 10 for device in devices):
                    for session in sessions:
                        if session.done():
                            session.result()
                            raise AssertionError('The call ended before audio arrived')
                    await asyncio.sleep(.05)
            assert ready == {controller, station}
            for device, expected in zip(devices, (780, 440)):
                samples = np.concatenate(list(device.playback)[-5:])
                spectrum = np.fft.rfft(samples * np.hanning(len(samples)))
                peak_hz = np.argmax(abs(spectrum)) * rtc.SAMPLE_RATE / len(samples)
                assert abs(peak_hz - expected) < 20
        finally:
            for session in sessions:
                session.cancel()
            await asyncio.gather(*sessions, return_exceptions=True)
            for call in (controller, station):
                call.loop.close()

    asyncio.run(verify())
