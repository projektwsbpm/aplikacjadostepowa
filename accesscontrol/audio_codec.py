"""Low-latency voice codec and a small mains-tone notch filter."""
import math
import numpy as np


class NotchFilter:
    """Stateful biquad notch filters for the common 50/100 Hz hum."""
    def __init__(self, sample_rate=48000, frequencies=(50.0, 100.0), q=10.0):
        self.sections=[]
        for frequency in frequencies:
            w=2*math.pi*frequency/sample_rate
            alpha=math.sin(w)/(2*q)
            c=math.cos(w)
            a0=1+alpha
            self.sections.append(((1/a0,-2*c/a0,1/a0),(-2*c/a0,(1-alpha)/a0),[0.0,0.0,0.0,0.0]))

    def process(self, samples):
        values=np.asarray(samples,dtype=np.float32)
        result=values.copy()
        for b,a,state in self.sections:
            x1,x2,y1,y2=state
            out=np.empty_like(result)
            for index,x in enumerate(result):
                y=b[0]*x+b[1]*x1+b[2]*x2-a[0]*y1-a[1]*y2
                out[index]=y
                x2,x1=x1,float(x)
                y2,y1=y1,float(y)
            state[:]=[x1,x2,y1,y2]
            result=out
        return result


class VoiceCodec:
    """Opus voice frames with a PCM fallback for development environments."""
    marker=b'OPUS1'
    pcm_marker=b'PCM1'
    frame_size=960

    def __init__(self):
        self.encoder=self.decoder=None
        self.available=False
        try:
            from opuslib import Encoder,Decoder
            self.encoder=Encoder(48000,1,'voip')
            self.encoder.bitrate=24000
            self.decoder=Decoder(48000,1)
            self.available=True
        except Exception:
            # The application remains usable with PCM if libopus is absent.
            self.encoder=self.decoder=None

    def encode(self, pcm):
        if self.available:
            return self.marker+self.encoder.encode(pcm,self.frame_size)
        return self.pcm_marker+pcm

    def decode(self, packet):
        if packet.startswith(self.marker):
            if not self.available:
                return b''
            return self.decoder.decode(packet[len(self.marker):],self.frame_size)
        if packet.startswith(self.pcm_marker):
            return packet[len(self.pcm_marker):]
        # Backwards compatibility with pre-codec stations.
        return packet
