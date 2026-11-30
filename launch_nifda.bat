@echo off
cd /d "C:\Users\nf\Desktop\NIFDA_AI"

start "NIFDA Poller" /min python daemon.py --interval 300
start "NIFDA Server" /min python dashboard.py --port 8050 --live

timeout /t 2 /nobreak >nul
start "" http://127.0.0.1:8050
