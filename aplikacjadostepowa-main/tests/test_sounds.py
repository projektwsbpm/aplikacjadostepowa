import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from accesscontrol.sounds import validate_sound, play_sound


class DoorbellSoundTests(unittest.TestCase):
    def test_missing_and_invalid_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'alarm.wav'
            with self.assertRaises(ValueError): validate_sound(str(path))
            path.write_bytes(b'not wave')
            with self.assertRaises(ValueError): validate_sound(str(path))

    def test_valid_wave_plays_asynchronously_once(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'alarm.wav'
            with wave.open(str(path),'wb') as sound:
                sound.setparams((1,2,8000,0,'NONE','not compressed'))
                sound.writeframes(b'\x00\x00'*80)
            played=[]
            fake=SimpleNamespace(SND_FILENAME=1,SND_ASYNC=2,SND_NODEFAULT=4,
                                 PlaySound=lambda *args:played.append(args))
            with patch.dict(sys.modules,winsound=fake): play_sound(str(path))
            self.assertEqual(played,[(str(path.resolve()),7)])


if __name__=='__main__': unittest.main()


def test_portable_reference_works_after_moving_app(tmp_path,monkeypatch):
    from accesscontrol import sounds
    first=tmp_path/'first'/'sounds';second=tmp_path/'second'/'sounds'
    first.mkdir(parents=True);second.mkdir(parents=True)
    monkeypatch.setattr(sounds,'sound_directory',lambda:first)
    assert sounds.sound_reference('bell.wav')=='sounds/bell.wav'
    assert sounds.sound_reference(str(first/'bell.wav'))=='sounds/bell.wav'
    reference=sounds.sound_reference('sounds/bell.wav')
    monkeypatch.setattr(sounds,'sound_directory',lambda:second)
    with wave.open(str(second/'bell.wav'),'wb') as sound:
        sound.setparams((1,2,8000,0,'NONE','not compressed'));sound.writeframes(b'\0\0'*80)
    assert sounds.validate_sound(reference)==str(second/'bell.wav')


def test_reference_rejects_files_outside_sounds(tmp_path,monkeypatch):
    import pytest
    from accesscontrol import sounds
    monkeypatch.setattr(sounds,'sound_directory',lambda:tmp_path/'sounds')
    for value in ('../bell.wav','sounds/../bell.wav',str(tmp_path/'outside.wav'),'bell.mp3',''):
        with pytest.raises(ValueError):sounds.sound_reference(value)
