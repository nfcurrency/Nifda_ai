@echo off
cd /d "C:\Users\nf\Desktop\NIFDA_AI"

:: 1. Start the 5-minute background poller minimized
start "NIFDA Daemon" /min .venv\Scripts\python.exe daemon.py --interval 300

:: 2. Open the live desk dashboard in your default browser
start "" http://127.0.0.1:8050

:: 3. Run the web dashboard server
.venv\Scripts\python.exe dashboard.py --port 8050 --live