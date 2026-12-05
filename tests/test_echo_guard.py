import numpy as np
from accesscontrol.echo_guard import EchoGuard


def voice():
    return (np.sin(np.arange(960)*2*np.pi*440/48000)*8000).astype('<i2').tobytes()


def test_playback_mutes_capture_until_buffer_and_tail_expire():
    now=[10.];guard=EchoGuard(clock=lambda:now[0],tail_seconds=.2);pcm=voice()
    assert guard.capture(pcm)==pcm
    guard.observe_playback(pcm,.1)
    assert guard.capture(pcm)==bytes(len(pcm))
    now[0]=10.31;assert guard.capture(pcm)==bytes(len(pcm))
    now[0]=10.33;assert guard.capture(pcm)==pcm


def test_silence_low_noise_and_dc_do_not_hold_microphone():
    guard=EchoGuard(clock=lambda:1.)
    for pcm in (bytes(1920),np.full(960,10000,dtype='<i2').tobytes(),
                np.random.default_rng(1).integers(-50,50,960,dtype=np.int16).tobytes()):
        guard.observe_playback(pcm,.1)
        assert guard.muted_until==0
    assert guard.capture(voice())==voice()


def test_disabled_and_stopped_guard_never_mute_next_call():
    guard=EchoGuard(clock=lambda:1.);pcm=voice()
    guard.observe_playback(pcm);assert guard.capture(pcm)!=pcm
    guard.enabled=False;assert guard.capture(pcm)==pcm
    guard.enabled=True;guard.reset();assert guard.capture(pcm)==pcm


def test_simultaneous_talk_reception_resumes_before_controller():
    now=[1.];pcm=voice()
    reception=EchoGuard(clock=lambda:now[0],tail_seconds=.2)
    controller=EchoGuard(clock=lambda:now[0],tail_seconds=.4)
    for guard in (reception,controller):guard.observe_playback(pcm,.1)
    now[0]=1.34
    assert reception.capture(pcm)==pcm
    assert controller.capture(pcm)==bytes(len(pcm))
    controller.observe_playback(pcm,.1)
    now[0]=1.55
    assert controller.capture(pcm)==bytes(len(pcm))
