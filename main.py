# INSTALL: py -m pip install -r requirements.txt && py download_models.py
# BUILD: powershell -ExecutionPolicy Bypass -File build.ps1
if __name__ == '__main__':
    from multiprocessing import freeze_support
    freeze_support()
    import sys
    if '--maintenance-smoke-test' in sys.argv:
        from accesscontrol.maintenance import smoke_test
        smoke_test()
    else:
        from accesscontrol.crash_log import install
        install()
        from accesscontrol.gui import main
        raise SystemExit(main())
