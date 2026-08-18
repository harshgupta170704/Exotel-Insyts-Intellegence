<div align="center">
  <img src="https://upload.wikimedia.org/wikipedia/commons/e/e0/Exotel_Logo.png" alt="Exotel Logo" width="150" />
  
  <h1>📞 Exotel Insyts Intelligence</h1>
  <p><strong>A Next-Generation Call Analytics & Conversation Intelligence Dashboard</strong></p>
  
  <p>
    <a href="#features"><img src="https://img.shields.io/badge/Features-✨-blue?style=for-the-badge&color=007ec6" alt="Features"></a>
    <a href="#architecture"><img src="https://img.shields.io/badge/Architecture-🏗️-blue?style=for-the-badge&color=2ea44f" alt="Architecture"></a>
    <a href="#quick-start"><img src="https://img.shields.io/badge/Quick_Start-🚀-blue?style=for-the-badge&color=f48225" alt="Quick Start"></a>
    <img src="https://img.shields.io/badge/Streamlit-FF4B4B?style=for-the-badge&logo=Streamlit&logoColor=white" alt="Streamlit">
    <img src="https://img.shields.io/badge/PostgreSQL-316192?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL">
  </p>
</div>

---

> Transform unstructured telecom audio into deep, actionable business intelligence. Exotel Insyts seamlessly ingests call records, transcribes conversations using state-of-the-art LLMs, and maps semantics to track customer sentiment, resolution rates, and agent efficiency.

---

<details open>
  <summary><h2>📖 Table of Contents</h2></summary>
  
  - [Overview](#overview)
  - [Interactive Gallery](#interactive-gallery)
  - [Key Features](#key-features)
  - [Architecture & Tech Stack](#architecture--tech-stack)
  - [Quick Start Guide](#quick-start-guide)
</details>

---

## 🌟 Overview

**Exotel Insyts Intelligence** is a unified data pipeline and interactive visualization dashboard designed to ingest, process, and analyze audio call records from multiple sources (Exotel, CallerDesk).

By leveraging LLM-based speech transcription (DeepSeek/ElevenLabs) and semantic mapping, the system transforms unstructured audio into deep business intelligence—generating insights such as customer sentiment, resolution rates, and agent performance.

---

## 📸 Interactive Gallery

Explore the platform's core views and capabilities through the screenshots below.

### 📊 1. The Call Analytics Dashboard
*A birds-eye view of your entire telecom operation. Track total volume, sentiment distribution, and resolution success rates.*
<div align="center">
  <img src="assets/screenshot_1.png" width="800" alt="Dashboard View" style="border-radius: 8px; box-shadow: 0 4px 8px rgba(0,0,0,0.1);">
</div>

---

### 🎙️ 2. Integrated Audio Player & Transcription
*Listen to individual call recordings while following along with the AI-generated transcription in real-time.*
<div align="center">
  <img src="assets/screenshot_2.png" width="800" alt="Audio Player View" style="border-radius: 8px; box-shadow: 0 4px 8px rgba(0,0,0,0.1);">
</div>

---

### 🧠 3. Semantic Mapping & Insight Extraction
*The LLM automatically grades calls—determining customer satisfaction and summarizing the core issue instantly.*
<div align="center">
  <img src="assets/screenshot_3.png" width="800" alt="Analytics Metrics" style="border-radius: 8px; box-shadow: 0 4px 8px rgba(0,0,0,0.1);">
</div>

---

### 🚀 4. System Operations & Data Pipelines
*Robust backend visualizations for syncing S3 audio, processing batch transcriptions, and managing the database.*
<div align="center">
  <img src="assets/screenshot_4.png" width="800" alt="Semantic Mapping" style="border-radius: 8px; box-shadow: 0 4px 8px rgba(0,0,0,0.1);">
</div>

<br/>

<details>
  <summary><b>🖼️ Click here to expand and view 6 additional system screenshots!</b></summary>
  <br/>
  
  <div align="center">
    <img src="assets/screenshot_5.png" width="600" style="margin-bottom: 10px;">
    <br>
    <img src="assets/screenshot_6.png" width="600" style="margin-bottom: 10px;">
    <br>
    <img src="assets/screenshot_7.png" width="600" style="margin-bottom: 10px;">
    <br>
    <img src="assets/screenshot_8.png" width="600" style="margin-bottom: 10px;">
    <br>
    <img src="assets/screenshot_9.png" width="600" style="margin-bottom: 10px;">
    <br>
    <img src="assets/screenshot_10.png" width="600" style="margin-bottom: 10px;">
  </div>
</details>

---

## ✨ Key Features

- **📊 Centralized Dashboard:** A beautiful Streamlit interface to visualize call volume, distribution, and critical business KPIs.
- **🎙️ Unified Audio Player:** Listen to call recordings directly within the app while reading side-by-side transcriptions.
- **🧠 Semantic Intelligence:** Powered by LLMs to determine if a caller's issue was resolved, extract customer sentiment, and summarize calls.
- **☁️ S3 Fallback Resiliency:** Automatically fails over to AWS S3 storage if the primary PostgreSQL database becomes unreachable, ensuring zero downtime for your dashboard.
- **🔗 Multi-Provider Ingestion:** Seamlessly connects to Exotel and CallerDesk via a robust C# API Connector.

---

## 🏗️ Architecture & Tech Stack

The platform is designed as a distributed, containerized application with clear separation of concerns.

### 🛠️ Tech Stack
*   **Frontend:** [Streamlit](https://streamlit.io/) (Python)
*   **API Gateway:** [Nginx](https://www.nginx.com/) & [ASP.NET Core](https://dotnet.microsoft.com/) (C#)
*   **Data Processing:** Python, Pandas, Psycopg2
*   **Database:** PostgreSQL 
*   **Storage:** AWS S3 (with dynamic failover)

### 🧩 Components
1.  **CallerDesk UI (`callerdesk-audio-player`):** The interactive web app hosting the dashboard and audio player.
2.  **API Connector (`CallerDeskConnector`):** A robust .NET backend that handles authenticated requests to telecom providers.
3.  **Data Loader Pipeline:** Python scripts that download audio, run transcriptions, apply LLM semantic mapping, and insert records into Postgres & S3.

---

## 🚀 Quick Start Guide

Deploying the entire stack is incredibly easy using Docker Compose.

### Prerequisites
*   [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed.
*   AWS CLI credentials configured (for S3 storage access).

### 1. Setup Environment
Ensure your `.streamlit/secrets.toml` and `CallerDeskConnector/appsettings.json` are properly configured with your database and API keys.

### 2. Build & Run
Spin up the entire architecture (Streamlit, API Gateway, and Nginx) using a single command:

```bash
docker compose up --build -d
```

### 3. Access the Dashboard
Once the container states `Started`, simply open your browser and navigate to:
👉 **[http://localhost:1902](http://localhost:1902)**

---

<div align="center">
  <i>Built with ❤️ for advanced Call Analytics</i>
</div>
