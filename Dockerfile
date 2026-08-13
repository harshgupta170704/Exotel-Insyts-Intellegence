# Stage 1: Build C# Apps
FROM mcr.microsoft.com/dotnet/sdk:9.0 AS build
WORKDIR /src

# Build CallerDesk API
COPY CallerDeskConnector ./CallerDeskConnector
WORKDIR /src/CallerDeskConnector
RUN dotnet restore
RUN dotnet publish -c Release -o /app/callerdesk-api



# Stage 2: Final Image (ASP.NET + Python)
FROM mcr.microsoft.com/dotnet/aspnet:9.0 AS final
WORKDIR /app

# Install Python and Nginx
RUN apt-get update && apt-get install -y python3 python3-pip python3-venv nginx dos2unix && rm -rf /var/lib/apt/lists/*

# Create virtual environment for Python
RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copy C# Binaries
COPY --from=build /app/callerdesk-api /app/callerdesk-api

# Copy Python Apps
COPY callerdesk-audio-player /app/callerdesk-ui
COPY db_manager.py /app/db_manager.py
COPY download_and_analyze.py /app/download_and_analyze.py

# Install Python dependencies
RUN pip install --no-cache-dir -r /app/callerdesk-ui/requirements.txt

# Copy start script & Nginx config
COPY nginx.conf /etc/nginx/sites-available/default
COPY start.sh /app/start.sh
RUN dos2unix /app/start.sh && chmod +x /app/start.sh

# Environment variables
ENV RECORDING_CACHE_DIR=/app/downloads

# Expose ports:
# 1902: Streamlit Unified UI
# 1903: Nginx Gateway (routes to 5106)
EXPOSE 1902 1903

ENTRYPOINT ["/bin/bash", "/app/start.sh"]
