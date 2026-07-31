<h1 align="center">
  Exotel Insyts Intelligence 🚀
</h1>

<p align="center">
  <strong>An end-to-end Call Center Intelligence Platform extracting raw audio from Exotel, transcribing with AI, analyzing sentiment with DeepSeek, and visualizing actionable insights on a beautiful Streamlit dashboard.</strong>
</p>

---

## 🌟 Overview

Exotel Insyts Intelligence bridges the gap between raw call recordings and actionable business insights. It automates the extraction of call data, processes the audio using cutting-edge AI models, and provides a sleek dashboard to monitor agent performance, customer sentiment, and call resolutions.

![Dashboard Hero](assets/dashboard_overview.png)

## 🏗️ Architecture & Workflow

The platform consists of a **C# .NET API** for robust data ingestion and a **Python AI pipeline** for analysis and visualization.

1. **Extraction (C# API):** Fetches call records directly from the Exotel platform and stores the raw metadata and recordings safely in AWS S3.
2. **Transcription (AI):** Python scripts pull the `.mp3` files and pass them to **ElevenLabs** (or other highly accurate transcription models) to generate precise text transcripts.
3. **Intelligence (DeepSeek AI):** The transcripts are pushed to **DeepSeek** to extract key metrics:
   - Positive/Negative/Neutral Sentiment
   - Call Categorization (Order, Warranty, Shipment, etc.)
   - Agent Performance Grading
   - Customer Satisfaction & Resolution tracking
4. **Visualization (Streamlit):** The data is aggregated and visualized using Streamlit.
