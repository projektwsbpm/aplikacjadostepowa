"""Run SQL schema maintenance outside the GUI process (including frozen builds)."""
import faulthandler
import multiprocessing
import time
from datetime import datetime
from .config import APP_DIR


def _initialize_worker(channel, config, password, operator, create_database):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    with (APP_DIR/'sql-initialization.log').open('a', encoding='utf-8', buffering=1) as trace:
        faulthandler.enable(trace, all_threads=True)
        def progress(message):
            trace.write(f'{datetime.now().isoformat(sep=" ",timespec="seconds")} {message}\n')
            trace.flush()
            channel.send(('progress', message))
        try:
            progress('SQL: uruchomiono osobny proces inicjalizacji.')
            from .database import Database
            from .polish import error_text
            Database(config, password).initialize(operator, create_database, progress=progress)
            progress('SQL: inicjalizacja zakończona i zatwierdzona.')
            channel.send(('ok', None))
        except Exception as exc:
            message=error_text(exc) if 'error_text' in locals() else type(exc).__name__
            if password: message=message.replace(password, '[redacted]')
            progress('SQL: błąd inicjalizacji — '+message)
            channel.send(('error', message))
        finally:
            faulthandler.disable()
            channel.close()


def run_isolated(target, args=(), progress=None, timeout=120):
    """Credentials travel only over multiprocessing IPC, never in command-line arguments."""
    ctx=multiprocessing.get_context('spawn')
    receiver, sender=ctx.Pipe(duplex=False)
    process=ctx.Process(target=target, args=(sender, *args), daemon=True)
    deadline=time.monotonic()+timeout
    result=None
    last_stage='uruchamianie procesu SQL'
    try:
        process.start()
        sender.close()
        while True:
            try:
                ready=receiver.poll(0.1)
            except (EOFError, BrokenPipeError):
                break  # Windows PeekNamedPipe reports a closed writer as broken pipe.
            if ready:
                try:
                    kind, message=receiver.recv()
                except (EOFError, BrokenPipeError):
                    break
                if kind=='progress':
                    last_stage=message
                    if progress: progress(message)
                elif kind in ('ok','error'):
                    result=(kind,message)
            if not process.is_alive():
                # Drain the final result already written to the pipe before exit.
                try:
                    if receiver.poll(): continue
                except (EOFError, BrokenPipeError):
                    pass
                break
            if time.monotonic()>=deadline:
                raise TimeoutError('Przekroczono czas inicjalizacji SQL. Nie ponawiaj operacji, dopóki serwer nie zakończy wycofywania transakcji. Ostatni etap: '+last_stage)
        process.join(timeout=max(0,deadline-time.monotonic()))
        if process.exitcode != 0:
            code=process.exitcode
            formatted=f'0x{code & 0xffffffff:08X}' if code is not None else 'brak'
            raise RuntimeError('Proces inicjalizacji SQL zakończył się awaryjnie (kod '+formatted+'). Aplikacja pozostaje uruchomiona. Ostatni etap: '+last_stage+'. Szczegóły: sql-initialization.log.')
        if result is None:
            raise RuntimeError('Proces SQL nie zwrócił wyniku. Sprawdź sql-initialization.log przed ponowną próbą.')
        if result[0]=='error': raise RuntimeError(result[1])
    finally:
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
            process.close()
        receiver.close()
        sender.close()


def initialize_database(config, password, operator=None, create_database=False, progress=None):
    return run_isolated(_initialize_worker, (config,password,operator,create_database), progress)


def _ping_worker(channel):
    channel.send(('ok', None))
    channel.close()


def smoke_test():
    run_isolated(_ping_worker, timeout=30)
