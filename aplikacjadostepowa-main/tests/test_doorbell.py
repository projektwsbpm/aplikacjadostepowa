import io
import wave
from pathlib import Path
import pytest
from accesscontrol.doorbell import RemoteBell,reception_selected,pack_bell,unpack_bell


def wav():
    stream=io.BytesIO()
    with wave.open(stream,'wb') as sound:
        sound.setparams((1,2,8000,0,'NONE','not compressed'))
        sound.writeframes(b'\x00\x01'*80)
    return stream.getvalue()


def test_exact_reception_role_only():
    roles=[dict(id=1,role_name='Administrator'),dict(id=2,role_name='Reception'),
           dict(id=3,role_name='Security'),dict(id=4,role_name='Service')]
    assert reception_selected(roles,2)
    assert all(not reception_selected(roles,x) for x in (None,1,3,4,99))


def test_same_wave_once_per_press_and_no_late_replay(tmp_path,monkeypatch):
    played=[]
    monkeypatch.setattr('accesscontrol.sounds.play_sound',lambda path:played.append(Path(path).read_bytes()))
    sound=wav();payload=pack_bell('reception-session',sound);player=RemoteBell()
    assert not player.receive(payload,'reception-session',False,tmp_path)
    assert not played
    assert not player.receive(payload,'new-role-session',True,tmp_path)
    assert player.receive(payload,'reception-session',True,tmp_path)
    assert played==[sound]
    assert not player.receive(payload,'reception-session',True,tmp_path)
    assert player.receive(pack_bell('reception-session',sound),'reception-session',True,tmp_path)
    assert played==[sound,sound]
    assert len(list(tmp_path.glob('*.wav')))==1


def test_bad_wave_never_plays(tmp_path,monkeypatch):
    played=[]
    monkeypatch.setattr('accesscontrol.sounds.play_sound',lambda path:played.append(path))
    with pytest.raises(ValueError):RemoteBell().receive(pack_bell('s',b'not a wave'),'s',True,tmp_path)
    assert not played and not list(tmp_path.iterdir())
    with pytest.raises(ValueError):unpack_bell(b'x')
