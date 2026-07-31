# Exotel Audio Player & Call Intelligence

A comprehensive suite for analyzing, transcribing, and visualizing Exotel call records and recordings.

## 📊 dashboard.py — Call Analytics Dashboard
A data analysis dashboard fed by uploading an Exotel JSON export.

| Feature | Details |
|---------|---------|
| **Input** | User uploads an Exotel call records JSON file via sidebar |
| **KPIs** | Total Calls, Total Recordings (cross-referenced with local cache via metadata.csv), Picked Calls, Missed/No Record, % Answered, Avg Duration, Repeat Callers |
| **Charts** | Stacked bar chart of Picked vs Missed by time bucket (12AM-10AM / 10AM-7PM / 7PM-12AM), line chart of picked call density over time |
| **Filters** | Date range picker, Exotel number prefix filter |
| **Tables** | Top repeat callers, recent calls data |

## 🏗️ Infrastructure

| File | Purpose |
|------|---------|
| `Dockerfile` | Python 3.11-slim, runs `app.py` on port 1905 |
| `docker-compose.yml` | Mounts local cache dir + `.streamlit/secrets.toml` as read-only |
| `.streamlit/secrets.toml` | Stores sensitive API keys and credentials. Includes: **AWS credentials** (access key, secret, region, bucket, prefix), **ElevenLabs API key** (for AI transcription), and **DeepSeek API key** (for AI classification). |

## 🧠 AI Call Intelligence Pipeline

In addition to the basic dashboard, the project includes an AI processing pipeline:

- **`batch_transcribe.py`**: A CLI tool that batch processes downloaded `.mp3` files, transcribing them via ElevenLabs Scribe v2 API.
- **`call_analyzer.py`**: A DeepSeek-powered engine that analyzes each transcript for Sentiment, Category (Order, Warranty, Shipment), Subcategory, Resolution, and Call Quality.
- **`analytics.py`**: A premium Streamlit dashboard that visualizes the AI classification data, Agent Performance, and Call Logs in a unified, modern interface.
- **`data_loader.py`**: Aggregates the daily JSON analysis data and automatically pushes the results to an AWS S3 bucket for permanent storage.
