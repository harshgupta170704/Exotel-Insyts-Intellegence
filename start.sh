#!/bin/bash

# Start CallerDesk API (Port 5106)
echo "Starting CallerDesk API..."
cd /app/callerdesk-api
export ASPNETCORE_URLS="http://+:5106"
dotnet CallerDeskConnector.dll &

# Start Nginx Reverse Proxy
echo "Starting Nginx Gateway on port 1903..."
service nginx start

# Start Streamlit UI (Port 1902) in foreground
echo "Starting CallerDesk UI..."
cd /app/callerdesk-ui
streamlit run portal.py --server.port=1902 --server.address=0.0.0.0
