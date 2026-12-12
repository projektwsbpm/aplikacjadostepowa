# INSTALL: py -m pip install -r requirements.txt && py download_models.py
# BUILD: powershell -ExecutionPolicy Bypass -File build.ps1
if __name__ == '__main__':
    import os
    import sys
    # Windowed executables have no standard streams; spawned helpers need safe handles.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'w')
    if sys.stderr is None:
        sys.stderr = open(os.devnull, 'w')
    from accesscontrol.crash_log import install
    install()
    try:
        from multiprocessing import freeze_support
        freeze_support()
        if '--intercom-smoke-test' in sys.argv:
            from accesscontrol.intercom_rtc import smoke_test
            smoke_test()
        elif '--maintenance-smoke-test' in sys.argv:
            from accesscontrol.maintenance import smoke_test
            smoke_test()
        elif '--sql-diagnostics-smoke-test' in sys.argv:
            from accesscontrol.database import write_sql_diagnostic
            write_sql_diagnostic({},'packaged-startup',status='smoke-test')
        else:
            if sys.platform=='win32':
                # Load the DirectShow COM bindings before starting workers.
                import comtypes
            from accesscontrol.gui import main
            raise SystemExit(main())
    except Exception:
        # Avoid an invisible bootloader error dialog blocking unattended startup checks.
        sys.excepthook(*sys.exc_info())
        raise SystemExit(1)
