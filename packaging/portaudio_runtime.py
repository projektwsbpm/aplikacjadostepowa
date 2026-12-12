"""Resolve the bundled Linux PortAudio library before sounddevice imports."""
from ctypes import util
from pathlib import Path
import sys


bundled_portaudio = Path(sys._MEIPASS) / 'libportaudio.so.2'
if bundled_portaudio.is_file():
    system_find_library = util.find_library

    def find_library(name):
        if name == 'portaudio':
            return str(bundled_portaudio)
        return system_find_library(name)

    util.find_library = find_library
