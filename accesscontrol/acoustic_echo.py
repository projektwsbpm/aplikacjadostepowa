"""SpeexDSP acoustic echo cancellation on 20 ms mono PCM blocks."""
import ctypes
from ctypes.util import find_library
from pathlib import Path
import sys

import numpy as np


class AcousticEcho:
    def __init__(self, sample_rate, block_size):
        bundled = Path(getattr(sys, '_MEIPASS', Path(sys.executable).parent))
        names = ('speexdsp.dll', 'libspeexdsp.dll', 'libspeexdsp.so.1')
        path = next((str(bundled / name) for name in names if (bundled / name).is_file()), None)
        library = path or find_library('speexdsp')
        if not library:
            raise RuntimeError('Brak biblioteki SpeexDSP do eliminacji echa.')
        self.lib = ctypes.CDLL(library)
        lib = self.lib
        pcm = np.ctypeslib.ndpointer(dtype=np.int16, flags='C_CONTIGUOUS')
        lib.speex_echo_state_init.argtypes = [ctypes.c_int, ctypes.c_int]
        lib.speex_echo_state_init.restype = ctypes.c_void_p
        lib.speex_echo_state_destroy.argtypes = [ctypes.c_void_p]
        lib.speex_echo_state_destroy.restype = None
        lib.speex_echo_ctl.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        lib.speex_echo_ctl.restype = ctypes.c_int
        lib.speex_echo_cancellation.argtypes = [ctypes.c_void_p, pcm, pcm, pcm]
        lib.speex_echo_cancellation.restype = None
        self.state = lib.speex_echo_state_init(block_size, sample_rate // 4)
        if not self.state:
            raise RuntimeError('Nie można uruchomić eliminacji echa.')
        if lib.speex_echo_ctl(self.state, 24, ctypes.byref(ctypes.c_int(sample_rate))):
            self.close()
            raise RuntimeError('Nie można ustawić częstotliwości próbkowania SpeexDSP.')

    def process(self, microphone, playback):
        result = np.empty_like(microphone)
        self.lib.speex_echo_cancellation(self.state, microphone, playback, result)
        return result

    def close(self):
        if self.state:
            self.lib.speex_echo_state_destroy(self.state)
            self.state = None
