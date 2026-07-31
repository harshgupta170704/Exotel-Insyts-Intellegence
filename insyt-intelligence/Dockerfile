FROM mcr.microsoft.com/dotnet/sdk:8.0 AS build
WORKDIR /src

COPY insyt-intelligence/insyt-intelligence.csproj .
RUN dotnet restore

COPY insyt-intelligence/ .
RUN dotnet publish -c Release -o /app/publish

FROM mcr.microsoft.com/dotnet/aspnet:8.0 AS runtime
WORKDIR /app

# Install Python for the audio download script
RUN apt-get update && apt-get install -y python3 python3-pip python3-venv && \
    python3 -m venv /opt/venv && \
    /opt/venv/bin/pip install requests boto3 && \
    ln -sf /opt/venv/bin/python3 /usr/local/bin/python && \
    rm -rf /var/lib/apt/lists/*

COPY --from=build /app/publish .

# Copy the Python download script
COPY download_exotel_recordings.py /app/scripts/download_exotel_recordings.py

EXPOSE 5105

ENTRYPOINT ["dotnet", "insyt-intelligence.dll"]
