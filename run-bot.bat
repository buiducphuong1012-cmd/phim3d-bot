@echo off
REM Chay bot tren Windows (polling, khong can Render)
cd /d "%~dp0"
if not exist .env (
  echo Chua co .env. Copy .env.example thanh .env roi dien.
  pause
  exit /b 1
)
if not exist .venv python -m venv .venv
call .venv\Scripts\activate
pip install -q -r requirements.txt
python -m bot.poll
pause
