"""Driver-advertised camera modes and verified OpenCV configuration.

DirectShow is queried without starting a second video stream. Missing/blocked
interfaces mean unknown capability, never an inferred absence of autofocus.
"""
import math
import sys
import cv2


DEFAULT_MODE = {'width': 640, 'height': 480, 'fps': 30.0}


def normalize_formats(formats):
    modes = {}
    for item in formats:
        width, height = int(item['width']), abs(int(item['height']))
        # pygrabber 0.2 reverses the min/max FPS names. Intermediate values
        # are candidates within this format's range, not guaranteed discrete modes.
        endpoints=[float(item['min_framerate']),float(item['max_framerate'])]
        if width<=0 or height<=0 or any(not math.isfinite(f) or f<=0 for f in endpoints):
            continue
        low,high=sorted(endpoints)
        candidates=set(round(f,3) for f in endpoints)
        candidates.update(f for f in (5,10,15,20,24,25,30,50,60,90,100,120) if low<=f<=high)
        subtype=item['media_type_str'].removeprefix('MEDIASUBTYPE_')
        for fps in candidates:
            key=width,height,fps,subtype
            mode=dict(width=width,height=height,fps=fps,subtype=subtype)
            if all(abs(fps-endpoint)>0.001 for endpoint in endpoints):
                mode['range_candidate']=True
            # Prefer an exact endpoint if another driver format advertises it.
            if key not in modes or not mode.get('range_candidate'):
                modes[key]=mode
    return sorted(modes.values(), key=lambda m: (m['width'], m['height'], m['fps'], m['subtype']))


def _focus_capability(source):
    from ctypes import POINTER, c_long
    from comtypes import IUnknown, GUID, COMMETHOD, HRESULT

    class IAMCameraControl(IUnknown):
        _iid_ = GUID('{C6E13370-30AC-11D0-A18C-00A0C9118956}')
        _methods_ = [
            COMMETHOD([], HRESULT, 'GetRange', (['in'], c_long, 'Property'),
                      *[(['out'], POINTER(c_long), name) for name in ('minimum','maximum','step','default','flags')]),
            COMMETHOD([], HRESULT, 'Set', (['in'], c_long, 'Property'),
                      (['in'], c_long, 'value'), (['in'], c_long, 'flags')),
            COMMETHOD([], HRESULT, 'Get', (['in'], c_long, 'Property'),
                      (['out'], POINTER(c_long), 'value'), (['out'], POINTER(c_long), 'flags')),
        ]
    control = source.QueryInterface(IAMCameraControl)
    minimum, maximum, step, default, flags = control.GetRange(6)  # CameraControl_Focus
    result = dict(supported=bool(flags & 1), manual=bool(flags & 2), current=None)
    try:
        _, current_flags = control.Get(6)
        result['current'] = bool(current_flags & 1)
    except Exception:
        pass
    return result


def probe_capabilities(device):
    result = dict(modes=[], autofocus={'supported': None, 'current': None}, error='')
    if sys.platform != 'win32':
        result['error'] = 'Odczyt możliwości sterownika jest dostępny w Windows (DirectShow).'
        return result
    import comtypes
    from pygrabber.dshow_graph import FilterGraph
    comtypes.CoInitialize()
    graph = source = None
    try:
        graph = FilterGraph()
        names = graph.get_input_devices()
        candidates = [i for i, name in enumerate(names)
                      if f'{name}::{names[:i].count(name)}' == device['identifier']]
        if not candidates:
            raise RuntimeError('Kamera nie jest podłączona.')
        graph.add_video_input_device(candidates[0])
        source = graph.get_input_device()
        try:
            result['modes'] = normalize_formats(source.get_formats())
        except Exception as exc:
            result['error'] = 'Sterownik nie udostępnił listy trybów (' + type(exc).__name__ + ').'
        try:
            result['autofocus'] = _focus_capability(source.instance)
        except Exception:
            pass
    except Exception as exc:
        result['error'] = 'Nie można odczytać możliwości kamery; może być zajęta lub odłączona (' + type(exc).__name__ + ').'
    finally:
        source = None
        if graph is not None:
            try:
                graph.remove_filters()
            except Exception:
                pass
        graph = None
        comtypes.CoUninitialize()
    return result


def mode_text(mode):
    if not mode:
        return 'Domyślny: 640 × 480 / 30 FPS (żądane)'
    return f"{mode['width']} × {mode['height']} / {mode['fps']:g} FPS" + (' · ' + mode['subtype'] if mode.get('subtype') else '') + (' (pośredni FPS — do sprawdzenia)' if mode.get('range_candidate') else '')


def read_mode(cap, frame=None):
    value = int(cap.get(cv2.CAP_PROP_FOURCC))
    subtype = ''.join(chr((value >> (8*i)) & 255) for i in range(4)).strip('\x00')
    return dict(width=int(frame.shape[1] if frame is not None else cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                height=int(frame.shape[0] if frame is not None else cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                fps=float(cap.get(cv2.CAP_PROP_FPS)), subtype=subtype)


def configure_capture(cap, requested, fallback=None):
    """Called only by the owning capture thread. Verify a real frame, roll back on failure."""
    mode = requested.get('mode') or DEFAULT_MODE
    previous = fallback or read_mode(cap)

    def apply(target):
        subtype = target.get('subtype', '')
        # OpenCV accepts FOURCC media subtypes; RGB24 etc. are negotiated by the
        # backend. Actual output is always read back and shown separately.
        if len(subtype) == 4:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*subtype))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, target['width'])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, target['height'])
        cap.set(cv2.CAP_PROP_FPS, target['fps'])

    warning = ''
    try:
        apply(mode)
        ok, frame = cap.read()
    except Exception:
        ok, frame = False, None
    if not ok or frame is None or not frame.size:
        try:
            apply(previous if previous.get('width', 0) > 0 else DEFAULT_MODE)
            ok, frame = cap.read()
        except Exception:
            ok, frame = False, None
        warning = 'Nie udało się zastosować trybu; przywrócono poprzednie parametry.'
    if not ok or frame is None or not frame.size:
        raise RuntimeError('Kamera nie zwróciła obrazu po zmianie ani przywróceniu parametrów.')
    actual = read_mode(cap, frame)
    if not warning and (actual['width'] != mode['width'] or actual['height'] != mode['height']
                        or abs(actual['fps'] - mode['fps']) > 0.5
                        or (len(mode.get('subtype','')) == 4 and actual['subtype'] != mode['subtype'])):
        warning = 'Sterownik przyjął inne parametry niż wybrane — sprawdź odczyt rzeczywisty.'
    focus = None
    if requested.get('autofocus') is not None:
        desired = bool(requested['autofocus'])
        try:
            accepted = cap.set(cv2.CAP_PROP_AUTOFOCUS, int(desired))
            readback = cap.get(cv2.CAP_PROP_AUTOFOCUS)
        except Exception:
            accepted, readback = False, None
        if accepted and readback in (0, 1) and bool(readback) == desired:
            focus = desired
        else:
            warning += ' Sterownik nie potwierdził zmiany autofokusa.'
    return actual, focus, warning.strip()
