@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ===== Clipping v2 - ekbar setup (package install) =====
where python >nul 2>nul || (echo [!] Python nai - python.org theke 3.12 install koro "Add to PATH" tick diye. & pause & exit /b 1)
python -m pip install -q -U -r engine\requirements.txt
python -m pip install -q -U playwright "yt-dlp[default]"
python -m playwright install chromium
python -m pip install -q nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*" || echo GPU libs skip (CPU te cholbe).
where ffmpeg >nul 2>nul || winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
where deno >nul 2>nul || winget install -e --id DenoLand.Deno --accept-source-agreements --accept-package-agreements
python engine\config.py
echo.
echo ===== Setup shesh. Ekhon START.bat double-click koro. =====
pause
