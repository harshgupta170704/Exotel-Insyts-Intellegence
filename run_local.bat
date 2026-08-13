@echo off
echo =======================================================
echo Starting CallerDesk Streamlit Application (Local Mode)
echo =======================================================

echo.
echo [1/3] Checking/Creating Python virtual environment...
if not exist "venv" (
    echo Creating virtual environment...
    python -m venv venv
) else (
    echo Virtual environment already exists.
)

echo.
echo [2/3] Activating virtual environment and installing dependencies...
call venv\Scripts\activate
pip install -r callerdesk-audio-player\requirements.txt

echo.
echo [3/3] Starting Streamlit on port 1903...
cd callerdesk-audio-player
streamlit run portal.py --server.port 1903

pause
