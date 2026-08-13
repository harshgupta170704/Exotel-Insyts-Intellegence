#!/bin/bash

echo "======================================================="
echo "Starting CallerDesk Streamlit Application (Local Mode)"
echo "======================================================="
echo ""

echo "[1/3] Checking/Creating Python virtual environment..."
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
else
    echo "Virtual environment already exists."
fi

echo ""
echo "[2/3] Activating virtual environment and installing dependencies..."
source venv/bin/activate
pip install -r callerdesk-audio-player/requirements.txt

echo ""
echo "[3/3] Starting Streamlit on port 1903..."
cd callerdesk-audio-player
streamlit run portal.py --server.port 1903
