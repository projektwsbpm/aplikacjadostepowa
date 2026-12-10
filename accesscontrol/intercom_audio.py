"""Live PCM audio through the default Windows microphone and speaker devices."""
import numpy as np
from .echo_guard import EchoGuard
from .audio_codec import NotchFilter,VoiceCodec
from PySide6 import QtCore as C
from PySide6.QtMultimedia import QAudioFormat,QAudioSource,QAudioSink,QMediaDevices


class IntercomAudio(C.QObject):
    def __init__(self,send,parent=None):
        super().__init__(parent)
        self.send=send
        self.source=self.sink=self.reader=self.writer=None
        self.pending=bytearray()
        self.input_format=self.output_format=None
        self.echo_guard=EchoGuard()
        self.codec=VoiceCodec()
        self.notch=NotchFilter()

    @property
    def active(self):
        return self.source is not None

    def start(self):
        if self.active: return
        fmt=QAudioFormat()
        fmt.setSampleRate(48000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.Int16)
        microphone=QMediaDevices.defaultAudioInput()
        speaker=QMediaDevices.defaultAudioOutput()
        if microphone.isNull() or speaker.isNull():
            raise ValueError('Brak mikrofonu lub urządzenia wyjściowego audio.')
        self.input_format=fmt if microphone.isFormatSupported(fmt) else microphone.preferredFormat()
        self.output_format=fmt if speaker.isFormatSupported(fmt) else speaker.preferredFormat()
        self.sink=QAudioSink(speaker,self.output_format,self)
        self.source=QAudioSource(microphone,self.input_format,self)
        # Keep enough buffering for 20 ms packets while avoiding the old
        # quarter-second feeling before speech reached the other station.
        self.sink.setBufferSize(self.output_format.bytesForDuration(80000))
        self.source.setBufferSize(self.input_format.bytesForDuration(20000))
        self.writer=self.sink.start()
        self.reader=self.source.start()
        if self.reader is None or self.writer is None:
            self.stop()
            raise ValueError('Nie udało się otworzyć mikrofonu lub głośnika. Sprawdź uprawnienia Windows.')
        self.reader.readyRead.connect(self.capture)

    def capture(self):
        if self.reader is None: return
        self.pending.extend(bytes(self.reader.readAll()))
        size=self.input_format.bytesForFrames(max(1,round(self.input_format.sampleRate()*.02)))
        while len(self.pending)>=size:
            data=bytes(self.pending[:size])
            del self.pending[:size]
            pcm=to_wire(data,self.input_format,self.notch)
            self.send(self.codec.encode(self.echo_guard.capture(pcm)))

    def receive(self,data):
        if self.writer is not None and len(data)%2==0:
            output=from_wire(self.codec.decode(data),self.output_format)
            queued=max(0,self.sink.bufferSize()-self.sink.bytesFree())
            delay=queued/max(1,self.output_format.bytesForDuration(1000000))
            written=self.writer.write(output)
            if written>0:self.echo_guard.observe_playback(data,delay)

    def stop(self):
        if self.source:
            self.source.stop()
            self.source.deleteLater()
        if self.sink:
            self.sink.stop()
            self.sink.deleteLater()
        self.source=self.sink=self.reader=self.writer=None
        self.pending.clear()
        self.echo_guard.reset()


def sample_type(fmt):
    return {QAudioFormat.UInt8:('u1',128.),QAudioFormat.Int16:('<i2',32768.),
            QAudioFormat.Int32:('<i4',2147483648.),QAudioFormat.Float:('<f4',1.)}[fmt.sampleFormat()]


def resample(samples,count):
    if len(samples)==count:return samples
    if not len(samples) or count<=0:return np.zeros(max(0,count),dtype=np.float32)
    return np.interp(np.arange(count)*len(samples)/count,np.arange(len(samples)),samples)


def to_wire(data,fmt,notch=None):
    dtype,scale=sample_type(fmt)
    samples=np.frombuffer(data,dtype=dtype).astype(np.float32)
    if dtype=='u1':samples-=128
    samples=(samples/scale).reshape(-1,fmt.channelCount()).mean(axis=1)
    mono=resample(samples,round(len(samples)*48000/fmt.sampleRate()))
    if notch is not None:
        mono=notch.process(mono)
    return (np.clip(mono,-1,32767/32768)*32768).astype('<i2').tobytes()


def from_wire(data,fmt):
    samples=np.frombuffer(data,dtype='<i2').astype(np.float32)/32768
    samples=resample(samples,round(len(samples)*fmt.sampleRate()/48000))
    samples=np.repeat(samples[:,None],fmt.channelCount(),axis=1).reshape(-1)
    dtype,scale=sample_type(fmt)
    if dtype=='<f4':return samples.astype(dtype).tobytes()
    scaled=samples*scale+(128 if dtype=='u1' else 0)
    limits=np.iinfo(np.dtype(dtype))
    return np.clip(scaled,limits.min,limits.max).astype(dtype).tobytes()
