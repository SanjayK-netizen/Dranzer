@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "main.py"
) else (
    echo Virtual environment not found. Run: python -m venv .venv ^&^& .\.venv\Scripts\pip install -r requirements.txt
    pause
)
