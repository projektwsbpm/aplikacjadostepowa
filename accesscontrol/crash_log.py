"""Keep a native stack trace even when Windows terminates a windowed EXE."""
import faulthandler
import sys
import threading
import traceback
from datetime import datetime
from .config import APP_DIR

_trace=None


def install():
    global _trace
    if _trace is not None: return
    APP_DIR.mkdir(parents=True, exist_ok=True)
    _trace=(APP_DIR/'crash.log').open('a', encoding='utf-8', buffering=1)
    _trace.write('\nSTART '+datetime.now().isoformat(sep=' ',timespec='seconds')+'\n')
    faulthandler.enable(_trace, all_threads=True)
    original=sys.excepthook
    def exception_hook(kind, value, tb):
        # Do not dump exception values or locals: ODBC errors can contain credentials.
        _trace.write('Unhandled exception: '+kind.__name__+'\n')
        traceback.print_tb(tb, file=_trace)
        _trace.flush()
        if sys.stderr is not None: original(kind,value,tb)
    sys.excepthook=exception_hook
    threading.excepthook=lambda args:exception_hook(args.exc_type,args.exc_value,args.exc_traceback)
