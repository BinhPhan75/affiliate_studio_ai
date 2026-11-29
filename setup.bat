@echo off
cd /d "%~dp0"
where ffmpeg >nul 2>nul || (echo Install FFmpeg with libass and add it to PATH. & pause & exit /b 1)
if not exist .venv\Scripts\python.exe py -3.11 -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install torch==2.5.1 torchaudio==2.5.1 --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Setup complete.
pause
exit /b 0
:fail
echo Setup failed. Review errors above.
pause
exit /b 1
