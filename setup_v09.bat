@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run setup.bat first. & pause & exit /b 1)
.venv\Scripts\python.exe -m pip install "transformers==4.48.3" "safetensors>=0.4.5" 
if errorlevel 1 (echo Installation failed. & pause & exit /b 1)
echo V0.9 dependencies installed.
pause
