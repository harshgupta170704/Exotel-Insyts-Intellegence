FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Cache dir inside container (mounted as volume for persistence)
ENV RECORDING_CACHE_DIR=/app/downloads

EXPOSE 1905 1906 1907

CMD ["streamlit", "run", "portal.py", "--server.port=1905", "--server.address=0.0.0.0"]
