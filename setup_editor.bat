@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run setup.bat first. & pause & exit /b 1)
.venv\Scripts\python.exe -m pip install "PySide6>=6.7,<7"
if errorlevel 1 (echo Qt installation failed. & pause & exit /b 1)
echo Timeline editor ready.
pause
