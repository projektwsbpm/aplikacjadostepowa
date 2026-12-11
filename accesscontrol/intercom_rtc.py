"""Optional low-latency Opus/SRTP audio transport for the LAN intercom.

The existing Qt audio path remains the compatibility fallback.  This module
contains the real aiortc/sounddevice transport so it can be selected by a
release build without making import of the rest of the GUI depend on native
audio devices.  aiortc negotiates Opus and protects media with DTLS-SRTP.
Signalling is deliberately supplied by the caller (the application's
authenticated TCP control channel is the signalling channel).
"""
import asyncio
import threading
from typing import Awaitable, Callable, Optional

try:
    import numpy as np
    import sounddevice as sd
    from av import AudioFrame
    from aiortc import MediaStreamTrack, RTCPeerConnection, RTCSessionDescription
    RTC_AVAILABLE = True
    RTC_IMPORT_ERROR = None
except Exception as exc:  # optional until the RTC backend is selected
    np = sd = AudioFrame = MediaStreamTrack = RTCPeerConnection = RTCSessionDescription = None
    RTC_AVAILABLE = False
    RTC_IMPORT_ERROR = exc


def require_rtc():
    if not RTC_AVAILABLE:
        raise RuntimeError('Backend audio aiortc/sounddevice jest niedostępny: '+str(RTC_IMPORT_ERROR))


class SoundDeviceAudioTrack(MediaStreamTrack if RTC_AVAILABLE else object):
    """48 kHz mono signed-16 microphone track with 20 ms packets."""
    kind = 'audio'

    def __init__(self, samplerate=48000, channels=1, packet_ms=20):
        require_rtc()
        super().__init__()
        self.samplerate = int(samplerate)
        self.channels = int(channels)
        self.frames = max(1, self.samplerate*int(packet_ms)//1000)
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue(maxsize=8)
        self.stream = sd.InputStream(samplerate=self.samplerate, channels=self.channels,
                                     dtype='int16', blocksize=self.frames,
                                     callback=self._callback)
        self.stream.start()

    def _callback(self, data, frame_count, time_info, status):
        if not RTC_AVAILABLE or self.loop.is_closed():
            return
        packet = np.asarray(data, dtype=np.int16).copy()
        try:
            self.loop.call_soon_threadsafe(self._enqueue, packet)
        except RuntimeError:
            pass

    def _enqueue(self, packet):
        if self.queue.full():
            try: self.queue.get_nowait()
            except asyncio.QueueEmpty: pass
        try: self.queue.put_nowait(packet)
        except asyncio.QueueFull: pass

    async def recv(self):
        packet = await self.queue.get()
        if self.channels == 1:
            packet = packet.reshape(1, -1)
            layout = 'mono'
        else:
            packet = packet.T
            layout = 'stereo'
        frame = AudioFrame.from_ndarray(packet, format='s16', layout=layout)
        frame.sample_rate = self.samplerate
        frame.pts = 0
        frame.time_base = __import__('fractions').Fraction(1, self.samplerate)
        return frame

    def stop(self):
        if getattr(self, 'stream', None) is not None:
            self.stream.stop(); self.stream.close(); self.stream = None
        super().stop()


class SoundDeviceAudioSink:
    """Sounddevice output sink for frames received from an aiortc track."""
    def __init__(self, samplerate=48000, channels=1):
        require_rtc()
        self.samplerate=int(samplerate); self.channels=int(channels)
        self.stream=sd.OutputStream(samplerate=self.samplerate, channels=self.channels,
                                    dtype='int16', blocksize=self.samplerate//50)
        self.stream.start()

    async def consume(self, track):
        while True:
            frame=await track.recv()
            data=frame.to_ndarray()
            if data.ndim==2 and data.shape[0] <= 2:
                data=data.T
            self.stream.write(np.asarray(data,dtype=np.int16))

    def close(self):
        if self.stream is not None:
            self.stream.stop(); self.stream.close(); self.stream=None


class RtcIntercom:
    """One aiortc peer; offer/answer and ICE are passed to ``signal``.

    ``signal`` receives JSON-serialisable dictionaries and may return an
    awaitable.  The caller sends these dictionaries over the already
    authenticated IntercomLink control channel.
    """
    def __init__(self, signal: Callable[[dict], Optional[Awaitable[None]]], *, initiator=False):
        require_rtc()
        self.signal=signal; self.initiator=bool(initiator)
        self.peer=RTCPeerConnection(); self.track=None; self.sink=None; self._tasks=[]
        self.peer.on('icecandidate', self._ice)
        self.peer.on('track', self._track)

    async def start(self):
        self.track=SoundDeviceAudioTrack(); self.peer.addTrack(self.track)
        if self.initiator:
            offer=await self.peer.createOffer(); await self.peer.setLocalDescription(offer)
            await self._send({'type':'rtc_offer','sdp':self.peer.localDescription.sdp,
                              'description_type':self.peer.localDescription.type})

    async def _send(self, message):
        result=self.signal(message)
        if asyncio.iscoroutine(result): await result

    async def _ice(self, candidate):
        if candidate is not None:
            await self._send({'type':'rtc_candidate','candidate':candidate.to_sdp(),
                              'sdp_mid':candidate.sdpMid,'sdp_mline_index':candidate.sdpMLineIndex})

    async def _track(self, track):
        if track.kind == 'audio':
            self.sink=SoundDeviceAudioSink()
            await self.sink.consume(track)

    async def receive(self, message):
        kind=message.get('type')
        if kind in ('rtc_offer','rtc_answer'):
            await self.peer.setRemoteDescription(RTCSessionDescription(message['sdp'],message['description_type']))
            if kind=='rtc_offer':
                answer=await self.peer.createAnswer(); await self.peer.setLocalDescription(answer)
                await self._send({'type':'rtc_answer','sdp':self.peer.localDescription.sdp,
                                  'description_type':self.peer.localDescription.type})
        elif kind=='rtc_candidate':
            # Candidate parsing is intentionally delegated to aiortc's SDP
            # helper by the application when trickle ICE is enabled.
            from aiortc.sdp import candidate_from_sdp
            candidate=candidate_from_sdp(message['candidate'])
            candidate.sdpMid=message.get('sdp_mid'); candidate.sdpMLineIndex=message.get('sdp_mline_index')
            await self.peer.addIceCandidate(candidate)

    async def close(self):
        if self.track: self.track.stop()
        if self.sink: self.sink.close()
        await self.peer.close()

