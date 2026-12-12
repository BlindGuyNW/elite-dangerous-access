@echo off
setlocal
set "ROOT=%~dp0"
if exist "%ROOT%python\pythonw.exe" (
    set "PYTHONPATH="
    set "PYTHONNOUSERSITE=1"
    set "PYTHONUTF8=1"
    start "" "%ROOT%python\pythonw.exe" "%ROOT%access_gui.py" --project "%ROOT%." %*
    exit /b 0
)
if exist "%ROOT%.venv\Scripts\access-gui.exe" (
    start "" "%ROOT%.venv\Scripts\access-gui.exe" --project "%ROOT%." %*
    exit /b 0
)
pushd "%ROOT%"
uv sync --python 3.11
if errorlevel 1 (
    popd
    exit /b 1
)
start "" "%ROOT%.venv\Scripts\access-gui.exe" --project "%ROOT%." %*
popd
exit /b 0
