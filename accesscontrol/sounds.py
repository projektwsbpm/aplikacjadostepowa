"""WAV validation and asynchronous playback for the controller doorbell."""
from pathlib import Path
import wave
from .config import model_directory


def sound_directory():
    return model_directory().parent / 'sounds'


def sound_reference(value):
    """Store a portable sounds/filename.wav reference, even before the file arrives."""
    path=Path(str(value).strip().replace('\\','/'))
    if path.is_absolute():
        if path.resolve().parent!=sound_directory().resolve():
            raise ValueError('Umieść plik w folderze sounds obok aplikacji, a następnie wybierz go ponownie.')
        name=path.name
    elif len(path.parts)==1:
        name=path.name
    elif len(path.parts)==2 and path.parts[0].lower()=='sounds':
        name=path.parts[1]
    else:
        raise ValueError('Podaj nazwę pliku WAV z folderu sounds obok aplikacji.')
    if not name or Path(name).suffix.lower()!='.wav':
        raise ValueError('Podaj nazwę pliku z rozszerzeniem .wav.')
    return 'sounds/'+name


def sound_path(value):
    path=Path(value)
    if path.is_absolute():return path  # Also used by the received WAV cache.
    return sound_directory().parent / sound_reference(value)


def validate_sound(path):
    source = sound_path(path)
    if not source.is_file() or source.suffix.lower() != '.wav':
        raise ValueError('Wybierz istniejący plik WAV (PCM).')
    try:
        with wave.open(str(source), 'rb') as sound:
            if sound.getnframes() == 0:
                raise ValueError('Plik WAV jest pusty.')
    except (wave.Error, EOFError) as exc:
        raise ValueError('Wybierz poprawny plik WAV w formacie PCM.') from exc
    return str(source.resolve())


def play_sound(path):
    source = validate_sound(path)
    import winsound
    winsound.PlaySound(source, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
