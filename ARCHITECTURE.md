# Exotel & CallerDesk — Architecture & Flow Reference

Both projects are **call center intelligence platforms** that follow the same pipeline: **Extract → Store (ZIP) → Transcribe → Analyze → Visualize**. They differ in the telephony provider (Exotel vs CallerDesk) but now share the same ZIP-based architecture.

---

## High-Level Comparison

| Aspect | **Exotel** (exotel-backup) | **CallerDesk** (callerdesk) |
|---|---|---|
| Telephony API | Exotel REST API | CallerDesk API (`callerdesk.io`) |
| Data Extraction | C# .NET API (`insyt-intelligence`) | C# .NET API (`CallerDeskConnector`) |
| Audio Storage | S3 (zipped MP3s per day) | S3 (zipped MP3s per day) |
| Transcription | ElevenLabs (Scribe v2) | ElevenLabs (Scribe v2) |
| AI Analysis | DeepSeek | DeepSeek |
| Dashboard | Streamlit (multi-page: player + analytics) | Streamlit (multi-page: player + analytics) |
| Database | PostgreSQL (via `db_manager.py`) | PostgreSQL (same `db_manager.py`) |
| Unified Portal | Port **1902** (entry point) | Port **1903** (linked from Exotel portal) |

---

## Unified Portal System

Both platforms run as separate Streamlit apps but are **cross-linked** via navigation buttons:

| Component | Port | Entry File | Purpose |
|---|---|---|---|
| Exotel Portal | `1902` | `exotel-audio-player/portal.py` | Main entry point. Has "Switch to CallerDesk" button |
| CallerDesk Portal | `1903` | `callerdesk-audio-player/portal.py` | Has "Switch to Exotel" button |

> **IMPORTANT**: The Exotel portal on port 1902 may be running from `C:\Users\harsh\OneDrive\Desktop\insyt-intelegence\exotel-audio-player\` (NOT `exotel-backup`). Always check the running process to confirm the working directory.

### Portal Pages (Both Platforms)
Each portal has 4 navigation tabs + a platform switcher:
1. **🎵 Audio Player** (`app.py`) — Play recordings, trigger transcription + AI analysis
2. **📊 Analytics** (`analytics.py`) — AI Intelligence dashboard with KPIs and charts
3. **⚙️ Data Pipeline** (`api_fetcher.py`) — Fetch data from telephony API
4. **🚀 Switch to [Other Platform]** — Cross-navigation between Exotel ↔ CallerDesk

---

## S3 Bucket Structure

**Bucket**: `bsc-file-automation` | **Region**: `ap-south-1`

```
bsc-file-automation/
├── CallerDesk/
│   ├── metadata/year=YYYY/month=MM/
│   │   └── YYYY-MM-DD_to_YYYY-MM-DD_calls.json    ← Raw API metadata (from C# Connector)
│   └── archives/year=YYYY/month=MM/
│       └── YYYY-MM-DD.zip                           ← ZIP with metadata.json + audio files
│
└── exotel-processed/year=YYYY/month=MM/             ← (Exotel uses similar structure)
    └── YYYY-MM-DD.zip
```

### ZIP Archive Contents
Each `YYYY-MM-DD.zip` contains:
- `metadata.json` — Filtered call metadata (answered calls only)
- `{call_id}.mp3` or `{call_id}.wav` — Individual audio recordings

---

## CallerDesk Project — Detailed Flow

```mermaid
flowchart TD
    subgraph "1. Data Extraction - C# .NET"
        A["CallerDeskController<br/><i>GET /api/CallerDesk/fetch</i>"] --> B["CallerDeskService"]
        B --> C["CallerDesk API<br/><i>app.callerdesk.io/api/call_list_v2</i>"]
        C --> B
        B --> D["S3Utility.UploadJsonMetadataAsync"]
        D --> E["S3<br/><i>CallerDesk/metadata/year=YYYY/month=MM/</i>"]
    end

    subgraph "2. Download and AI Analysis - Python"
        F["download_and_analyze.py"] --> G["fetch_metadata_from_s3()<br/><i>or load local JSON</i>"]
        G --> H["Filter: Status == ANSWER only"]
        H --> I["Create in-memory ZIP archive"]
        I --> I2["download_audio() → write to ZIP"]
        I2 --> J["transcribe_audio()<br/><i>ElevenLabs Scribe v2</i>"]
        J --> K["analyze_call_with_deepseek()<br/><i>Sentiment, Category, Score</i>"]
        K --> L["upsert_analytics_to_postgres()"]
        I --> M["Upload ZIP to S3<br/><i>CallerDesk/archives/year=YYYY/month=MM/</i>"]
    end

    subgraph "3. Streamlit UI - Audio Player"
        N["app.py"] --> O["List ZIP files from S3"]
        O --> P["Download ZIP → extract locally"]
        P --> Q["Read metadata.json from ZIP"]
        Q --> R["Play audio files from extracted folder"]
        R --> S["On-demand transcription + AI analysis"]
    end

    subgraph "4. Streamlit UI - Analytics Dashboard"
        T["analytics.py"] --> T2["Two views: AI Intelligence OR Raw Data"]
        T2 --> U["AI Intelligence: reads from PostgreSQL<br/><i>KPIs, charts, drill-down</i>"]
        T2 --> V["Raw Data JSON: reads from S3 metadata<br/><i>Total Calls, Picked, Missed</i>"]
    end

    E -.-> F
    M -.-> N
    L -.-> T

    style A fill:#1a1a2e,stroke:#eb3349,color:#fff
    style F fill:#1a1a2e,stroke:#11998e,color:#fff
    style N fill:#1a1a2e,stroke:#3a7bd5,color:#fff
    style T fill:#1a1a2e,stroke:#f7971e,color:#fff
```

### Key Files

| File | Purpose |
|---|---|
| [CallerDeskController.cs](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/CallerDeskConnector/Controllers/CallerDeskController.cs) | API endpoint: fetches calls and uploads metadata JSON to S3 |
| [CallerDeskService.cs](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/CallerDeskConnector/Services/CallerDeskService.cs) | Paginates through CallerDesk API, maps to unified `CallerDeskCall` model |
| [CallerDeskCall.cs](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/CallerDeskConnector/Models/CallerDeskCall.cs) | Data model: `Id, From, To, Duration, Status, RecordingUrl, CreatedAt` |
| [S3Utility.cs](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/CallerDeskConnector/Utils/S3Utility.cs) | Uploads JSON to S3 with year/month partitioned path |
| [download_and_analyze.py](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/download_and_analyze.py) | End-to-end: fetch metadata → download audio → bundle ZIP → transcribe → analyze → upload ZIP to S3 → save to DB |
| [db_manager.py](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/db_manager.py) | PostgreSQL connection and upsert (shared schema with Exotel project) |
| [portal.py](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/callerdesk-audio-player/portal.py) | Streamlit multi-page portal (port 1903) with navigation tabs |
| [app.py](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/callerdesk-audio-player/app.py) | Audio player — downloads ZIP from S3, extracts, plays audio, runs transcription + AI |
| [analytics.py](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/callerdesk-audio-player/analytics.py) | Full analytics dashboard: AI Intelligence view (from DB) + Raw Data view (from S3 metadata) |
| [data_loader.py](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/callerdesk-audio-player/data_loader.py) | Aggregates analytics from local cache + S3 into a unified DataFrame |
| [call_analyzer.py](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/callerdesk-audio-player/call_analyzer.py) | DeepSeek-powered call classification (sentiment, category, agent score, resolution) |
| [api_fetcher.py](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/callerdesk-audio-player/api_fetcher.py) | "Data Pipeline" page — fetches data from CallerDesk API and uploads to S3 |
| [batch_transcribe.py](file:///c:/Users/harsh/OneDrive/Desktop/callerdesk/callerdesk-audio-player/batch_transcribe.py) | Batch transcription of audio files using ElevenLabs |

---

## Exotel Project — Detailed Flow

```mermaid
flowchart TD
    subgraph "1. Data Extraction - C# .NET"
        A["ExotelController<br/><i>POST /Exotel/export-calls</i>"] --> B["ExotelService"]
        B --> C["Exotel REST API<br/><i>api.exotel.com</i>"]
        C --> B
        B --> D["S3 Upload<br/><i>exotel/raw/year=YYYY/month=MM/</i>"]
    end

    subgraph "2. Recording Download - Python"
        E["download_exotel_recordings.py"] --> F["Load JSON from local file"]
        F --> G["Fetch RecordingUrl per call<br/><i>via Exotel API</i>"]
        G --> H["Download MP3 bytes"]
        H --> I["Package into daily ZIP"]
        I --> J["Upload ZIP to S3<br/><i>exotel-processed/YYYY-MM-DD.zip</i>"]
    end

    subgraph "3. AI Pipeline - Streamlit App"
        K["app.py<br/><i>Audio Player</i>"] --> L["Download ZIP from S3"]
        L --> M["Extract MP3s to local cache"]
        M --> N["ElevenLabs Transcription<br/><i>speech-to-text Scribe v2</i>"]
        N --> O["DeepSeek Analysis<br/><i>Sentiment, Category, Resolution</i>"]
        O --> P["Save per-call _analysis.json"]
        P --> Q["Aggregate daily analytics"]
    end

    subgraph "4. Visualization"
        R["analytics.py<br/><i>Call Intelligence Dashboard</i>"] --> S["KPIs: Sentiment, Resolution,<br/>Agent Performance, Satisfaction"]
        R --> T["Charts: Category breakdown,<br/>Time trends, Agent ranking"]
    end

    D -.-> E
    J -.-> K
    Q -.-> R

    style A fill:#1a1a2e,stroke:#3a7bd5,color:#fff
    style K fill:#1a1a2e,stroke:#11998e,color:#fff
    style R fill:#1a1a2e,stroke:#f7971e,color:#fff
```

### Key Files

| File | Purpose |
|---|---|
| [ExotelController.cs](file:///c:/Users/harsh/OneDrive/Desktop/exotel-backup/insyt-intelligence/Controllers/ExotelController.cs) | JWT-protected API endpoint to export call records from Exotel to S3 |
| [Program.cs](file:///c:/Users/harsh/OneDrive/Desktop/exotel-backup/insyt-intelligence/Program.cs) | ASP.NET host with AWS Secrets Manager, Sentry, Serilog, JWT auth |
| [download_exotel_recordings.py](file:///c:/Users/harsh/OneDrive/Desktop/exotel-backup/download_exotel_recordings.py) | Fetches MP3 recordings per call SID, zips by day, uploads to S3 |
| [app.py](file:///c:/Users/harsh/OneDrive/Desktop/exotel-backup/exotel-audio-player/app.py) | Streamlit app — downloads ZIPs from S3, plays audio, triggers transcription + AI |
| [call_analyzer.py](file:///c:/Users/harsh/OneDrive/Desktop/exotel-backup/exotel-audio-player/call_analyzer.py) | DeepSeek-powered call classification (sentiment, category, subcategory, product, resolution) |
| [analytics.py](file:///c:/Users/harsh/OneDrive/Desktop/exotel-backup/exotel-audio-player/analytics.py) | Full analytics dashboard with KPIs, charts, and drill-down |
| [data_loader.py](file:///c:/Users/harsh/OneDrive/Desktop/exotel-backup/exotel-audio-player/data_loader.py) | Aggregates analytics from local cache + S3 into a unified DataFrame |
| [dashboard.py](file:///c:/Users/harsh/OneDrive/Desktop/exotel-backup/dashboard.py) | Simpler dashboard — upload JSON, see time-bucket analysis and repeat callers |
| [db_manager.py](file:///c:/Users/harsh/OneDrive/Desktop/exotel-backup/exotel-audio-player/db_manager.py) | PostgreSQL upsert for `exotel_call_analytics` and `raw_exotel_data` tables |

---

## Critical Business Logic & Gotchas

> **IMPORTANT: These are lessons learned from debugging sessions. Future AI must know these.**

### 1. "Picked" / "Answered" Definition
- **Picked calls** = calls where `Status == "ANSWER"` (case-insensitive)
- Do **NOT** use `Duration > 0` — many "Not Connected" calls still have non-zero durations (14s, 18s etc.)
- For Aug 5th: 572 total calls, but only **34** were ANSWER. The other 538 were NOT CONNECTED / CANCEL.

### 2. CallerDesk Call Statuses
The CallerDesk API returns these statuses:
- `ANSWER` — Call was answered (has recording)
- `NOT CONNECTED` — Call rang but nobody picked up
- `CANCEL-CUSTOMER` — Customer hung up before answer
- `CANCEL-AGENT` — Agent cancelled the call
- `CANCEL` — Generic cancellation

### 3. ZIP Architecture (Both Platforms)
- **Both** Exotel and CallerDesk now use **ZIP files** stored in S3
- CallerDesk ZIP path: `CallerDesk/archives/year=YYYY/month=MM/YYYY-MM-DD.zip`
- The UI downloads the ZIP once, extracts locally to `LOCAL_CACHE_DIR/YYYY-MM-DD/`, and reuses the cache
- The `download_and_analyze.py` pipeline creates the ZIP in-memory using `zipfile` + `io.BytesIO`, then uploads to S3
- Old metadata-only path still exists at `CallerDesk/metadata/...` but the **UI now reads from `archives/`**

### 4. Audio File Handling
- CallerDesk audio is mostly `.mp3` files (some `.wav`)
- Recording URLs come directly from the CallerDesk API `file` field
- Audio files are only included in the ZIP for calls with `Status == "ANSWER"` and a valid `RecordingUrl`
- The ZIP `metadata.json` contains only the filtered (answered) calls

### 5. Port Assignments
- **Port 1902**: Exotel portal (main entry point)
- **Port 1903**: CallerDesk portal
- Users can switch between platforms via navigation buttons in the top tab bar

### 6. Process Location Gotcha
- The Exotel Streamlit process on port 1902 may run from **`insyt-intelegence`** directory (NOT `exotel-backup`)
- Always check `Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "1902" }` to confirm
- If edits don't appear in the browser, you may be editing the wrong copy of the file

### 7. Analytics Dashboard — Two Views
The `analytics.py` file has two radio-button views:
- **AI Intelligence** — Reads analyzed data from PostgreSQL (sentiment, categories, agent scores)
- **Raw Data (JSON)** — Reads raw metadata from S3 (`_calls.json` files) and shows Total/Picked/Missed KPIs

---

## Credentials & Configuration

### CallerDesk Environment (`.env` and `.streamlit/secrets.toml`)
| Key | Purpose |
|---|---|
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | S3 access for `bsc-file-automation` bucket |
| `AWS_REGION` | `ap-south-1` |
| `ELEVENLABS_API_KEY` | ElevenLabs Scribe v2 transcription |
| `DEEPSEEK_API_KEY` | DeepSeek chat API for call analysis |
| `S3_BUCKET_NAME` | `bsc-file-automation` |
| `S3_PREFIX` | `CallerDesk/` |
| `callerdesk_api_key` | CallerDesk API authentication |

### PostgreSQL Database
| Field | Value |
|---|---|
| Host | `p.vrs5dgbq3bf7vhius27jdg6rhu.db.postgresbridge.com` |
| Port | `5432` |
| Database | `insyt_audit` |
| Table | `exotel_call_analytics` (shared between Exotel and CallerDesk) |

---

## Running the Platform

```bash
# Start Exotel portal (port 1902)
cd exotel-backup/exotel-audio-player
streamlit run portal.py --server.port 1902

# Start CallerDesk portal (port 1903)  
cd callerdesk/callerdesk-audio-player
streamlit run portal.py --server.port 1903

# Run CallerDesk data pipeline (generates ZIP + AI analysis)
cd callerdesk
python download_and_analyze.py --start-date 2026-08-06 --end-date 2026-08-06
```

---

## Shared Components

Both projects share identical patterns:
- **Same PostgreSQL schema** — both use `exotel_call_analytics` table via the same `db_manager.py`
- **Same AI providers** — ElevenLabs for transcription, DeepSeek for analysis
- **Same S3 bucket** — `bsc-file-automation` with `year=YYYY/month=MM/` partitioning
- **Same AWS region** — `ap-south-1`
- **Same ZIP architecture** — Daily ZIP files containing metadata + audio recordings
