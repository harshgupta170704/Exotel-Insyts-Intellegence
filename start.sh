#!/bin/bash

# Start CallerDesk API (Port 5106)
echo "Starting CallerDesk API..."
cd /app/callerdesk-api
export ASPNETCORE_URLS="http://+:5106"
dotnet CallerDeskConnector.dll &

# Start Nginx Reverse Proxy
echo "Starting Nginx Gateway on port 1903..."
service nginx start

# Start background AI fetcher
echo "Starting background AI fetcher (runs every 12 hours)..."
(
  while true; do
    python3 /app/download_and_analyze.py
    sleep 43200
  done
) &

# Start Streamlit UI (Port 1902) in foreground
echo "Starting CallerDesk UI..."
cd /app/callerdesk-ui
streamlit run portal.py --server.port=1902 --server.address=0.0.0.0
