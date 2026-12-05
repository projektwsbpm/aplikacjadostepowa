"""Simple half-duplex echo suppression, not adaptive echo cancellation."""
import time
import numpy as np


class EchoGuard:
    def __init__(self,enabled=True,tail_seconds=.2,threshold=.012,clock=time.monotonic):
        self.enabled=enabled
        self.tail_seconds=tail_seconds
        self.threshold=threshold
        self.clock=clock
        self.muted_until=0.0

    def reset(self):
        self.muted_until=0.0

    def observe_playback(self,pcm,queued_seconds=0):
        if not self.enabled or not pcm or len(pcm)%2:return
        samples=np.frombuffer(pcm,dtype='<i2').astype(np.float32)/32768
        samples-=samples.mean()  # Ignore DC offset and silence.
        if float(np.sqrt(np.mean(samples*samples)))<self.threshold:return
        duration=len(pcm)/96000  # Mono PCM, 48 kHz, 16 bit.
        delay=min(.5,max(0,queued_seconds))
        self.muted_until=max(self.muted_until,self.clock()+delay+duration+self.tail_seconds)

    def capture(self,pcm):
        if self.enabled and self.clock()<self.muted_until:
            return bytes(len(pcm))  # Keep timing, but never feed loudspeaker audio back.
        return pcm
