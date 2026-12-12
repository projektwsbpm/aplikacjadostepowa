"""Full duplex Opus over LAN, with signaling on the intercom control link."""
import asyncio
from collections import deque
from fractions import Fraction
import threading

import numpy as np

from .acoustic_echo import AcousticEcho


SAMPLE_RATE = 48000
BLOCK_SIZE = 960
BLOCK_BYTES = BLOCK_SIZE * 2
AUDIO_DEVICE_LOCK = threading.Lock()


class DuplexAudio:
    def __init__(self, sounddevice, echo_enabled):
        self.loop = asyncio.get_running_loop()
        self.captured = asyncio.Queue(maxsize=6)
        self.playback = deque(maxlen=6)
        self.reference = deque(maxlen=64)
        self.echo = AcousticEcho(SAMPLE_RATE, BLOCK_SIZE) if echo_enabled else None
        self.stream = None
        try:
            self.stream = sounddevice.Stream(samplerate=SAMPLE_RATE, blocksize=BLOCK_SIZE,
                                             channels=1, dtype='int16', latency='low', callback=self.callback)
            self.stream.start()
        except Exception:
            self.close()
            raise

    def callback(self, incoming, outgoing, frames, times, status):
        try:
            outgoing[:, 0] = self.playback.popleft()
        except IndexError:
            outgoing.fill(0)
        microphone = incoming[:, 0].copy()
        if self.echo:
            reference = np.zeros(BLOCK_SIZE, dtype=np.int16)
            # Build the reference from samples actually submitted to the DAC.
            # Leave a causal margin for driver timestamp jitter.
            start = times.inputBufferAdcTime - .010
            for dac_time, played in reversed(self.reference):
                offset = round((dac_time - start) * SAMPLE_RATE)
                if offset <= -BLOCK_SIZE:
                    break
                first = max(0, offset)
                last = min(BLOCK_SIZE, offset + BLOCK_SIZE)
                if last > first:
                    reference[first:last] = played[first-offset:last-offset]
            self.reference.append((times.outputBufferDacTime, outgoing[:, 0].copy()))
            microphone = self.echo.process(microphone, reference)
        self.loop.call_soon_threadsafe(self.enqueue, microphone)

    def enqueue(self, packet):
        if self.captured.full():
            self.captured.get_nowait()
        self.captured.put_nowait(packet)

    def close(self):
        try:
            if self.stream is not None:
                self.stream.close()
        finally:
            if self.echo:
                self.echo.close()


class RtcCall:
    """Run one call in a worker. Qt never runs ICE or opens audio devices."""
    def __init__(self, signal, failed, *, initiator, echo_enabled):
        self.signal = signal
        self.failed = failed
        self.initiator = initiator
        self.echo_enabled = echo_enabled
        self.loop = asyncio.new_event_loop()
        self.messages = asyncio.Queue(maxsize=4)
        self.task = None
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.run, name='intercom-rtc', daemon=True)

    def start(self):
        self.thread.start()

    def receive(self, message):
        def enqueue():
            if not self.messages.full():
                self.messages.put_nowait(message)
        try:
            self.loop.call_soon_threadsafe(enqueue)
        except RuntimeError:
            pass

    def stop(self):
        self.stopping.set()
        try:
            self.loop.call_soon_threadsafe(self.cancel)
        except RuntimeError:
            pass

    def cancel(self):
        if self.task:
            self.task.cancel()

    def run(self):
        try:
            if not self.stopping.is_set():
                self.task = self.loop.create_task(self.with_audio_device())
                self.loop.run_until_complete(self.task)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if not self.stopping.is_set():
                self.failed(str(exc))
        finally:
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
            self.loop.close()

    async def with_audio_device(self):
        while not AUDIO_DEVICE_LOCK.acquire(blocking=False):
            await asyncio.sleep(.025)
        try:
            await self.session()
        finally:
            AUDIO_DEVICE_LOCK.release()

    async def session(self):
        import sounddevice
        from aiortc import (MediaStreamTrack, RTCConfiguration, RTCPeerConnection,
                            RTCRtpSender, RTCSessionDescription)
        from aiortc.mediastreams import MediaStreamError
        from av import AudioFrame, AudioResampler

        audio = DuplexAudio(sounddevice, self.echo_enabled)
        peer = None
        playback_task = None
        terminal = asyncio.Event()
        connected = asyncio.Event()
        receiving = asyncio.Event()
        failure = None

        class Microphone(MediaStreamTrack):
            kind = 'audio'
            pts = 0

            async def recv(self):
                if self.pts == 0:
                    # Drop frames recorded before the transport started.
                    while not audio.captured.empty():
                        audio.captured.get_nowait()
                packet = await audio.captured.get()
                frame = AudioFrame.from_ndarray(packet.reshape(1, -1), format='s16', layout='mono')
                frame.sample_rate = SAMPLE_RATE
                frame.time_base = Fraction(1, SAMPLE_RATE)
                frame.pts = self.pts
                self.pts += BLOCK_SIZE
                return frame

        async def play(track):
            nonlocal failure
            resampler = AudioResampler(format='s16', layout='mono', rate=SAMPLE_RATE)
            pending = bytearray()
            try:
                while True:
                    for frame in resampler.resample(await track.recv()):
                        pending.extend(frame.to_ndarray().tobytes())
                        while len(pending) >= BLOCK_BYTES:
                            audio.playback.append(np.frombuffer(bytes(pending[:BLOCK_BYTES]), dtype=np.int16))
                            del pending[:BLOCK_BYTES]
                            if not receiving.is_set():
                                receiving.set()
                                self.signal('rtc_audio_ready', '')
            except MediaStreamError:
                failure = 'Druga strona zakończyła przesyłanie głosu.'
                terminal.set()
            except Exception as exc:
                failure = str(exc)
                terminal.set()

        async def negotiate():
            if self.initiator:
                await peer.setLocalDescription(await peer.createOffer())
                self.signal('rtc_offer', peer.localDescription.sdp)
            message = await self.messages.get()
            expected = 'rtc_answer' if self.initiator else 'rtc_offer'
            if message.get('type') != expected:
                raise RuntimeError('Nieoczekiwana odpowiedź WebRTC.')
            sdp_type = 'answer' if self.initiator else 'offer'
            await peer.setRemoteDescription(RTCSessionDescription(message['sdp'], sdp_type))
            if not self.initiator:
                await peer.setLocalDescription(await peer.createAnswer())
                self.signal('rtc_answer', peer.localDescription.sdp)

        try:
            peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
            transceiver = peer.addTransceiver(Microphone(), direction='sendrecv')
            opus = [codec for codec in RTCRtpSender.getCapabilities('audio').codecs
                    if codec.mimeType.lower() == 'audio/opus']
            transceiver.setCodecPreferences(opus)

            @peer.on('track')
            def on_track(track):
                nonlocal playback_task
                if track.kind == 'audio':
                    playback_task = asyncio.create_task(play(track))

            @peer.on('connectionstatechange')
            def on_connection_state():
                nonlocal failure
                if peer.connectionState == 'connected':
                    connected.set()
                elif peer.connectionState == 'failed':
                    failure = 'Nie udało się zestawić połączenia głosowego WebRTC w LAN.'
                    terminal.set()
                    connected.set()

            await asyncio.wait_for(negotiate(), timeout=12)
            await asyncio.wait_for(connected.wait(), timeout=12)
            ready = asyncio.create_task(receiving.wait())
            ended = asyncio.create_task(terminal.wait())
            try:
                done, _ = await asyncio.wait((ready, ended), timeout=5,
                                             return_when=asyncio.FIRST_COMPLETED)
                if not done:
                    raise RuntimeError('Połączono z interkomem, ale nie odebrano dźwięku.')
            finally:
                for task in (ready, ended):
                    task.cancel()
                await asyncio.gather(ready, ended, return_exceptions=True)
            await terminal.wait()
            if failure:
                raise RuntimeError(failure)
        except asyncio.TimeoutError as exc:
            raise RuntimeError('Przekroczono czas zestawiania połączenia głosowego WebRTC.') from exc
        finally:
            if playback_task:
                playback_task.cancel()
                await asyncio.gather(playback_task, return_exceptions=True)
            try:
                if peer:
                    await peer.close()
            finally:
                audio.close()


def smoke_test():
    from aiortc import RTCRtpSender
    from sounddevice import get_portaudio_version
    from av import Codec

    get_portaudio_version()
    assert any(codec.mimeType == 'audio/opus' for codec in RTCRtpSender.getCapabilities('audio').codecs)
    Codec('libopus', 'w')
    echo = AcousticEcho(SAMPLE_RATE, BLOCK_SIZE)
    try:
        silence = np.zeros(BLOCK_SIZE, dtype=np.int16)
        assert not echo.process(silence, silence).any()
    finally:
        echo.close()
