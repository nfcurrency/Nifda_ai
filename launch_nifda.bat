@echo off
cd /d "C:\Users\nf\Desktop\NIFDA_AI"

if exist ".venv\Scripts\python.exe" (
    start "NIFDA Poller" /min cmd /k .venv\Scripts\python.exe daemon.py --interval 300 --alert
    start "NIFDA Server" cmd /k .venv\Scripts\python.exe dashboard.py --port 8050 --live
) else (
    start "NIFDA Poller" /min cmd /k py daemon.py --interval 300 --alert
    start "NIFDA Server" cmd /k py dashboard.py --port 8050 --live
)

timeout /t 3 /nobreak >nul
start "" http://127.0.0.1:8050
