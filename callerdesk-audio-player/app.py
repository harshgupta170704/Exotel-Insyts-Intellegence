"""
CallerDesk Audio Player — Streamlit page for browsing, playing, and AI-analyzing call recordings.

Key differences from Exotel:
  - No ZIP archives — audio is downloaded directly from RecordingUrl
  - Metadata comes from CallerDesk JSON files on S3 (not metadata.csv inside ZIPs)
  - 5-field AI analysis schema (not 9-field)
"""

import os
import io
import json
import threading
from datetime import datetime, timedelta

import boto3
import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components

from call_analyzer import analyze_call, load_analysis, save_analysis
import data_loader

# ──────────────────────────────────────────────
# Page Config
# ──────────────────────────────────────────────
st.title("InsytCX Audio Player 🎵")

# ──────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────
LOCAL_CACHE_DIR = os.environ.get("RECORDING_CACHE_DIR", os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "cache")))
os.makedirs(LOCAL_CACHE_DIR, exist_ok=True)

# ──────────────────────────────────────────────
# Load Secrets
# ──────────────────────────────────────────────
try:
    aws_secrets = st.secrets["aws"]
    bucket_name = aws_secrets["bucket_name"]
    exotel_prefix = aws_secrets.get("exotel_s3_prefix", "exotel-processed/")
    callerdesk_prefix = aws_secrets.get("callerdesk_s3_prefix", "CallerDesk/")
    s3_prefix = callerdesk_prefix # fallback
except KeyError as e:
    st.error(f"Missing required configuration in secrets.toml: {e}")
    st.stop()

access_key = aws_secrets.get("access_key_id")
secret_key = aws_secrets.get("secret_access_key")
region = aws_secrets.get("region")

elevenlabs_api_key = st.secrets.get("elevenlabs_api_key")
deepseek_api_key = st.secrets.get("deepseek_api_key")

# ──────────────────────────────────────────────
# S3 Client
# ──────────────────────────────────────────────
@st.cache_resource
def get_s3_client():
    if access_key and secret_key and region:
        return boto3.client(
            's3',
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region
        )
    else:
        return boto3.client('s3')

try:
    s3 = get_s3_client()
except Exception as e:
    st.error(f"Failed to create S3 client: {e}")
    st.stop()

# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────
def get_base_prefix(prefix):
    return prefix if prefix.endswith('/') else f"{prefix}/"

def build_s3_metadata_key(date_str, year, month):
    base = get_base_prefix(s3_prefix)
    return f"{base}metadata/year={year}/month={month}/{date_str}_to_{date_str}_calls.json"

def get_available_dates(year, month):
    # Cache busted
    s3_dates = data_loader.scan_s3_dates(s3, bucket_name, exotel_prefix, callerdesk_prefix)
    local_dates_info = data_loader.scan_local_dates(LOCAL_CACHE_DIR)
    local_dates = [d['date'] for d in local_dates_info]
    
    all_dates = sorted(list(set(local_dates + s3_dates)))
    prefix_filter = f"{year}-{month}"
    return [d for d in all_dates if d.startswith(prefix_filter)]

def get_local_batch_folder(date_str):
    return os.path.join(LOCAL_CACHE_DIR, date_str)

def get_local_zip_path(date_str):
    return os.path.join(LOCAL_CACHE_DIR, f"{date_str}.zip")

def is_extracted_locally(date_str):
    folder = get_local_batch_folder(date_str)
    if os.path.exists(folder):
        return any(f.endswith('.mp3') or f.endswith('.wav') for f in os.listdir(folder))
    return False

def ensure_recordings_local(date_str, year, month):
    return data_loader.ensure_date_local(s3, bucket_name, exotel_prefix, callerdesk_prefix, date_str, LOCAL_CACHE_DIR)

def load_metadata_from_local(batch_folder):
    json_path = os.path.join(batch_folder, "metadata.json")
    csv_path = os.path.join(batch_folder, "metadata.csv")
    if os.path.exists(json_path):
        return data_loader.load_metadata_callerdesk(batch_folder)
    elif os.path.exists(csv_path):
        return data_loader.load_metadata_exotel(batch_folder)
    return []

def get_audio_files(batch_folder):
    return data_loader.get_audio_files(batch_folder)

def find_next_available_date(current_date_str, max_scan_days=60):
    from datetime import datetime, timedelta
    try:
        base = datetime.strptime(current_date_str, "%Y-%m-%d")
    except ValueError:
        return None

    for i in range(1, max_scan_days + 1):
        nd = base + timedelta(days=i)
        ns = nd.strftime("%Y-%m-%d")
        
        if is_extracted_locally(ns):
            return ns
            
        ny, nm = str(nd.year), f"{nd.month:02d}"
        dates = get_available_dates(ny, nm)
        if ns in dates:
            return ns
    return None

def prefetch_days(date_str, count=3):
    pass

# ──────────────────────────────────────────────
# AI Helpers
# ──────────────────────────────────────────────
def transcribe_audio(file_path):
    if not elevenlabs_api_key:
        return "ElevenLabs API key missing."
    url = "https://api.elevenlabs.io/v1/speech-to-text"
    headers = {"xi-api-key": elevenlabs_api_key}
    data = {"model_id": "scribe_v2"}
    try:
        with open(file_path, "rb") as f:
            files = {"file": f}
            response = requests.post(url, headers=headers, data=data, files=files)
        if response.status_code == 200:
            return response.json().get("text", "")
        elif response.status_code in [401, 402, 429] or "credit" in response.text.lower() or "quota" in response.text.lower():
            return "API credits over"
        else:
            return f"Error {response.status_code}: {response.text}"
    except Exception as e:
        return f"Request failed: {e}"


def summarize_text(text):
    if not deepseek_api_key:
        return "DeepSeek API key missing."
    url = "https://api.deepseek.com/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {deepseek_api_key}"
    }
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": "You are a helpful assistant analyzing a call transcript. Please provide a summary structured exactly as follows:\n1. What was the problem\n2. Was it solved\n3. Summary of the conversation"},
            {"role": "user", "content": text}
        ],
        "stream": False
    }
    try:
        response = requests.post(url, headers=headers, json=payload)
        if response.status_code == 200:
            return response.json()["choices"][0]["message"]["content"]
        elif response.status_code in [401, 402, 429] or "balance" in response.text.lower() or "credit" in response.text.lower():
            return "API credits over"
        else:
            return f"Error {response.status_code}: {response.text}"
    except Exception as e:
        return f"Request failed: {e}"


# ──────────────────────────────────────────────
# Daily Summary Helpers
# ──────────────────────────────────────────────
def get_daily_summary_s3_key(date_str, year, month):
    base = get_base_prefix(s3_prefix)
    return f"{base}summaries/year={year}/month={month}/{date_str}_daily_summary.txt"


def get_daily_summary_local_path(batch_folder):
    return os.path.join(batch_folder, "daily_summary.txt")


def load_daily_summary_from_s3(date_str, year, month):
    try:
        s3_key = get_daily_summary_s3_key(date_str, year, month)
        response = s3.get_object(Bucket=bucket_name, Key=s3_key)
        return response['Body'].read().decode('utf-8')
    except Exception:
        return None


def generate_combined_summary(batch_folder, audio_files, meta_lookup):
    """Combine all transcripts for a day and generate a unified summary via DeepSeek."""
    all_transcripts = []
    for af in audio_files:
        transcript_path = os.path.join(batch_folder, f"{af}_transcript.txt")
        if os.path.exists(transcript_path):
            with open(transcript_path, "r", encoding="utf-8") as f:
                text = f.read().strip()
            if text and not text.startswith("Error") and not text.startswith("Request failed") and not text.startswith("ElevenLabs API key missing."):
                meta = meta_lookup.get(af, {})
                caller_info = f"From: {meta.get('From', 'Unknown')} → To: {meta.get('To', 'Unknown')}" if meta else f"File: {af}"
                all_transcripts.append(f"--- Call: {caller_info} ---\n{text}")

    if not all_transcripts:
        return None, "No transcripts available for this day."

    combined_text = "\n\n".join(all_transcripts)

    if not deepseek_api_key:
        return None, "DeepSeek API key missing."

    url = "https://api.deepseek.com/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {deepseek_api_key}"
    }
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": """You are a helpful assistant analyzing multiple call transcripts from a single day.
Please provide a comprehensive daily summary structured as follows:
1. **Total Calls Analyzed**: Count of calls
2. **Common Issues**: Recurring problems or themes across calls
3. **Resolution Rate**: How many issues were resolved vs unresolved
4. **Key Highlights**: Notable calls or important information
5. **Call-by-Call Summary**: Brief one-line summary of each call
6. **Recommendations**: Any patterns that suggest improvements needed"""},
            {"role": "user", "content": f"Here are all the call transcripts for today:\n\n{combined_text}"}
        ],
        "stream": False
    }
    try:
        response = requests.post(url, headers=headers, json=payload)
        if response.status_code == 200:
            summary = response.json()["choices"][0]["message"]["content"]
            return summary, None
        else:
            return None, f"Error {response.status_code}: {response.text}"
    except Exception as e:
        return None, f"Request failed: {e}"


def upload_daily_summary_to_s3(summary_text, date_str, year, month, batch_folder):
    # Save locally
    local_path = get_daily_summary_local_path(batch_folder)
    with open(local_path, "w", encoding="utf-8") as f:
        f.write(summary_text)
    # Upload to S3
    try:
        s3_key = get_daily_summary_s3_key(date_str, year, month)
        s3.put_object(
            Bucket=bucket_name,
            Key=s3_key,
            Body=summary_text.encode('utf-8'),
            ContentType='text/plain'
        )
        return True, None
    except Exception as e:
        return False, str(e)


# ──────────────────────────────────────────────
# Session State Init
# ──────────────────────────────────────────────
if 'track_index' not in st.session_state:
    st.session_state.track_index = 0
if 'auto_play' not in st.session_state:
    st.session_state.auto_play = True

# ──────────────────────────────────────────────
# Check for auto-advance query params
# ──────────────────────────────────────────────
auto_date = st.query_params.get("auto_date", None)
auto_play_param = st.query_params.get("auto_play", None)

if "auto_date" in st.query_params:
    del st.query_params["auto_date"]
if "auto_play" in st.query_params:
    del st.query_params["auto_play"]

if auto_play_param == "1":
    st.session_state.auto_play = True

# Handle pending next-day navigation
if 'pending_next_date' in st.session_state:
    pending = st.session_state.pending_next_date
    del st.session_state.pending_next_date
    st.session_state.date_selector = pending
    auto_date = pending

# ──────────────────────────────────────────────
# UI — Selectors
# ──────────────────────────────────────────────
st.subheader("Filter Recordings")
col1, col2, col3 = st.columns(3)

if auto_date:
    try:
        adt = datetime.strptime(auto_date, "%Y-%m-%d")
        default_year, default_month = str(adt.year), f"{adt.month:02d}"
    except ValueError:
        default_year, default_month = "2026", "01"
        auto_date = None
else:
    current_year = int(datetime.now().strftime("%Y"))
    default_year, default_month = str(current_year), datetime.now().strftime("%m")

year_options = [str(y) for y in range(2024, current_year + 2)]
month_labels = {f"{i:02d}": name for i, name in enumerate(
    ["", "January", "February", "March", "April", "May", "June",
     "July", "August", "September", "October", "November", "December"]
) if i > 0}

with col1:
    year = st.selectbox("Select Year", year_options,
                        index=year_options.index(default_year) if default_year in year_options else 0)
with col2:
    month_keys = list(month_labels.keys())
    month = st.selectbox("Select Month", month_keys,
                         format_func=lambda m: f"{m} - {month_labels[m]}",
                         index=month_keys.index(default_month) if default_month in month_keys else 0)

# Get available dates: local disk first, then cached S3
date_options = get_available_dates(year, month)

# Handle cross-month auto_date
if auto_date and auto_date not in date_options:
    try:
        adt = datetime.strptime(auto_date, "%Y-%m-%d")
        year, month = str(adt.year), f"{adt.month:02d}"
        date_options = get_available_dates(year, month)
    except ValueError:
        pass

with col3:
    if not date_options:
        st.selectbox("Select Date", ["No recordings available"], disabled=True)
        selected_date = None
    else:
        if auto_date and auto_date in date_options:
            st.session_state.date_selector = auto_date
        selected_date = st.selectbox("Select Date", date_options,
                                     key="date_selector")

st.divider()

def check_audio_exists(call_id, audio_list):
    if not call_id: return False
    call_id_str = str(call_id)
    for a in audio_list:
        if call_id_str in a:
            return True
    return False

if not date_options or not selected_date:
    st.info(f"No recordings found for **{month_labels[month]} {year}**.")
    st.stop()

# Reset track index when date changes
if 'current_date' not in st.session_state or st.session_state.current_date != selected_date:
    st.session_state.current_date = selected_date
    st.session_state.track_index = 0
    st.session_state.auto_play = False

# 1. Ensure recordings (zip) are downloaded and extracted
with st.spinner(f"Downloading recordings for {selected_date}..."):
    batch_folder = ensure_recordings_local(selected_date, year, month)

if not batch_folder:
    st.error(f"Failed to load recordings for {selected_date}.")
    st.stop()

# 2. Load metadata from the extracted folder
metadata_list = load_metadata_from_local(batch_folder)

# If no metadata found, try to synthesize it from call_analytics.json (fallback for missing zips)
if not metadata_list:
    analytics_path = os.path.join(batch_folder, "call_analytics.json")
    if os.path.exists(analytics_path):
        try:
            with open(analytics_path, "r", encoding="utf-8") as f:
                analytics_data = json.load(f)
            for rec in analytics_data:
                metadata_list.append({
                    "Id": rec.get("filename", "").replace(".mp3", "").replace(".wav", ""),
                    "From": rec.get("from_phone", "Unknown"),
                    "To": rec.get("to_phone", "Unknown"),
                    "CreatedAt": rec.get("date", ""),
                    "Duration": rec.get("duration", 0),
                    "Status": "ANSWER",
                    "RecordingUrl": "local"
                })
        except:
            pass

if not metadata_list:
    st.error("No metadata found for this date. (JSON may be missing from the zip)")
    st.stop()

# Get audio files (MP3s) from the extracted folder
audio_files = get_audio_files(batch_folder)

def check_audio_exists(call_id, audio_list):
    if not call_id: return False
    call_id_str = str(call_id)
    for a in audio_list:
        if call_id_str in a:
            return True
    return False

# Filter answered calls with recordings OR if the audio file physically exists
metadata_list = [c for c in metadata_list if c.get("RecordingUrl") and (str(c.get("Status", "")).upper() == "ANSWER" or check_audio_exists(c.get("Id", ""), audio_files))]

# Ensure all answered calls from metadata are in the audio_files list, even if not yet downloaded
if metadata_list:
    for c in metadata_list:
        ext = ".wav" if c.get("RecordingUrl", "").endswith(".wav") else ".mp3"
        expected = c["Id"] + ext
        if expected not in audio_files:
            audio_files.append(expected)

if not audio_files:
    st.warning("No audio files found for this date.")
    st.stop()

# Build lookup by matching ID
meta_lookup = {}
for call in metadata_list:
    call_id = call.get('Id')
    if call_id:
        meta_lookup[call_id] = call

# Pre-fetch next days in background
threading.Thread(target=prefetch_days, args=(selected_date, 3), daemon=True).start()

# Clamp track index
idx = st.session_state.track_index
if idx >= len(audio_files):
    idx = len(audio_files) - 1
    st.session_state.track_index = idx

# ──────────────────────────────────────────────
# Player UI
# ──────────────────────────────────────────────
st.subheader(f"🎵 {selected_date} — Track {idx + 1} of {len(audio_files)}")

# Cache status
cache_info = []
try:
    bdt = datetime.strptime(selected_date, "%Y-%m-%d")
    for i in range(1, 4):
        nd = bdt + timedelta(days=i)
        ns = nd.strftime("%Y-%m-%d")
        bf = get_local_batch_folder(ns)
        if os.path.exists(os.path.join(bf, "metadata.json")):
            cache_info.append(f"✅ {ns}")
        else:
            cache_info.append(f"⏳ {ns}")
except Exception:
    pass

if cache_info:
    st.caption("Next 3 days: " + "  |  ".join(cache_info))

# Progress bar
st.progress((idx + 1) / len(audio_files), text=f"Track {idx + 1} / {len(audio_files)}")

# Current track info
current_audio = audio_files[idx]
meta = None
for call_id, c in meta_lookup.items():
    if str(call_id) in current_audio:
        meta = c
        break

if meta:
    duration = meta.get('Duration', 0)
    st.markdown(f"📞 **{meta.get('From', 'Unknown')}** → **{meta.get('To', 'Unknown')}**  |  {meta.get('CreatedAt', '')}  |  Duration: {duration}s  |  Status: {meta.get('Status', '')}")
else:
    st.markdown(f"🎧 **{current_audio}**")

# Audio player
file_path = os.path.join(batch_folder, current_audio)

if not os.path.exists(file_path) and meta and meta.get("RecordingUrl", "").startswith("http"):
    with st.spinner("Downloading audio from CallerDesk..."):
        try:
            r = requests.get(meta["RecordingUrl"], timeout=10)
            if r.status_code == 200:
                with open(file_path, "wb") as f:
                    f.write(r.content)
        except Exception as e:
            st.error(f"Failed to download audio: {e}")

try:
    with open(file_path, "rb") as f:
        audio_bytes = f.read()
    audio_format = "audio/wav" if current_audio.endswith(".wav") else "audio/mp3"
    st.audio(audio_bytes, format=audio_format, autoplay=st.session_state.auto_play)
except FileNotFoundError:
    st.warning(f"Audio recording missing for {current_audio}. Transcripts and AI Insights are still available below.")
    audio_bytes = b""

# ── Controls ───────────────────────────────────
c1, c2, c3, c4, c5 = st.columns([1, 1, 1, 1, 1])

with c1:
    if st.button("⏮ Prev", disabled=(idx == 0), use_container_width=True):
        st.session_state.track_index = max(0, idx - 1)
        st.rerun()

with c2:
    if st.button("⏭ Next", disabled=(idx >= len(audio_files) - 1), use_container_width=True):
        st.session_state.track_index = min(len(audio_files) - 1, idx + 1)
        st.rerun()

with c3:
    auto_label = "🔄 Auto: ON" if st.session_state.auto_play else "🔄 Auto: OFF"
    if st.button(auto_label, use_container_width=True):
        st.session_state.auto_play = not st.session_state.auto_play
        st.rerun()

with c4:
    skip = st.number_input("Jump to track", min_value=1, max_value=len(audio_files),
                           value=idx + 1, step=1, label_visibility="collapsed")
    if skip != idx + 1:
        st.session_state.track_index = skip - 1
        st.rerun()

with c5:
    # Find next available date
    next_date = find_next_available_date(selected_date)
    if next_date:
        if st.button(f"📅 Next Day ({next_date})", use_container_width=True):
            nd_obj = datetime.strptime(next_date, "%Y-%m-%d")
            ensure_recordings_local(next_date, str(nd_obj.year), f"{nd_obj.month:02d}")
            st.session_state.pending_next_date = next_date
            st.query_params["auto_date"] = next_date
            st.query_params["auto_play"] = "1"
            st.session_state.track_index = 0
            st.session_state.auto_play = True
            st.rerun()
    else:
        st.button("📅 No More Days", disabled=True, use_container_width=True)

# ── AI Auto-Processing ────────────────────────
transcript_path = os.path.join(batch_folder, f"{current_audio}_transcript.txt")
summary_path = os.path.join(batch_folder, f"{current_audio}_summary.txt")

transcript = ""
summary = ""

if os.path.exists(transcript_path):
    with open(transcript_path, "r", encoding="utf-8") as f:
        transcript = f.read()
    if transcript.startswith("ElevenLabs API key missing.") or transcript.startswith("Error") or transcript.startswith("Request failed"):
        transcript = ""
        os.remove(transcript_path)

if not transcript:
    # Try fetching from Postgres first to avoid API costs
    import psycopg2
    try:
        pg_config = st.secrets.get("postgres", {})
        conn = psycopg2.connect(
            host = pg_config.get("host", os.environ.get("POSTGRES_HOST")),
            port = int(pg_config.get("port", os.environ.get("POSTGRES_PORT", 5432))),
            user = pg_config.get("user", os.environ.get("POSTGRES_USER")),
            password = pg_config.get("password", os.environ.get("POSTGRES_PASSWORD")),
            dbname = pg_config.get("dbname", os.environ.get("POSTGRES_DB"))
        )
        cur = conn.cursor()
        
        # Determine the database filename which is just CallSid.mp3 or CallSid.wav
        db_filename = current_audio
        if meta and meta.get("Id"):
            ext = ".wav" if current_audio.endswith(".wav") else ".mp3"
            db_filename = str(meta.get("Id")) + ext
            
        cur.execute("SELECT data->>'transcript', data FROM exotel_call_analytics WHERE filename = %s", (db_filename,))
        row = cur.fetchone()
        if not row and db_filename != current_audio:
            # Fallback to current_audio just in case
            cur.execute("SELECT data->>'transcript', data FROM exotel_call_analytics WHERE filename = %s", (current_audio,))
            row = cur.fetchone()
            
        if row and row[0]:
            transcript = row[0]
            with open(transcript_path, "w", encoding="utf-8") as f:
                f.write(transcript)
            
            # Also save analysis/summary if available
            if row[1]:
                with open(summary_path, "w", encoding="utf-8") as f:
                    f.write(json.dumps(row[1], indent=2))
        cur.close()
        conn.close()
    except Exception as e:
        pass

    if not transcript:
        if not os.path.exists(file_path):
            transcript = "Audio file not available for transcription."
        else:
            with st.spinner("Transcribing with ElevenLabs..."):
                transcript = transcribe_audio(file_path)
                if not transcript.startswith("Error") and not transcript.startswith("Request failed") and not transcript.startswith("ElevenLabs API key missing.") and transcript != "API credits over":
                    with open(transcript_path, "w", encoding="utf-8") as f:
                        f.write(transcript)

if transcript and not transcript.startswith("Error") and not transcript.startswith("Request failed") and transcript != "API credits over" and transcript != "Audio file not available for transcription.":
    if os.path.exists(summary_path):
        with open(summary_path, "r", encoding="utf-8") as f:
            summary = f.read()
        if summary.startswith("DeepSeek API key missing.") or summary.startswith("Error") or summary.startswith("Request failed"):
            summary = ""
            os.remove(summary_path)

    if not summary:
        with st.spinner("Summarizing with DeepSeek..."):
            summary = summarize_text(transcript)
            if not summary.startswith("Error") and not summary.startswith("Request failed") and not summary.startswith("DeepSeek API key missing."):
                with open(summary_path, "w", encoding="utf-8") as f:
                    f.write(summary)

st.divider()
st.subheader("AI Insights")

# ── Per-Call Classification ───────────────────
call_analysis = None
if transcript and not transcript.startswith("Error") and not transcript.startswith("Request failed"):
    call_analysis = load_analysis(batch_folder, current_audio)
    if not call_analysis:
        caller_info = f"From: {meta.get('From', 'Unknown') if meta else 'Unknown'} → To: {meta.get('To', 'Unknown') if meta else 'Unknown'}"
        with st.spinner("Classifying call..."):
            call_analysis, analysis_err = analyze_call(transcript, caller_info, deepseek_api_key)
            if call_analysis:
                save_analysis(batch_folder, current_audio, call_analysis)

if call_analysis:
    # Sentiment badge
    sent = call_analysis.get('sentiment', 'neutral')
    sent_colors = {'positive': '🟢', 'negative': '🔴', 'neutral': '🟡'}
    sent_icon = sent_colors.get(sent, '⚪')

    cat = call_analysis.get('category', 'other')
    cat = cat.replace('_', ' ').title() if isinstance(cat, str) else str(cat)

    subcat = call_analysis.get('subcategory', 'other')
    subcat = subcat.replace('_', ' ').title() if isinstance(subcat, str) and subcat else str(subcat) if subcat else '—'

    quality = call_analysis.get('call_quality', 'average')
    quality = quality.replace('_', ' ').title() if isinstance(quality, str) else str(quality)

    res = '✅ Yes' if call_analysis.get('resolution_given') else '❌ No'
    sat = call_analysis.get('customer_satisfied')
    sat_text = '😊 Yes' if sat is True else ('😞 No' if sat is False else '—')
    brief = call_analysis.get('brief_summary', '')

    bc1, bc2, bc3, bc4, bc5, bc6 = st.columns(6)
    bc1.metric("Sentiment", f"{sent_icon} {sent.replace('_', ' ').title() if isinstance(sent, str) else sent}")
    bc2.metric("Category", cat)
    bc3.metric("Subcategory", subcat)
    bc4.metric("Resolution", res)
    bc5.metric("Satisfied", sat_text)
    bc6.metric("Quality", quality)

    if brief:
        st.caption(f"💬 {brief}")

    product = call_analysis.get('product_mentioned')
    if product and isinstance(product, str):
        product = product.replace('_', ' ').title()
    if product:
        st.caption(f"📦 Product: {product}")


st.markdown("")

if transcript:
    if transcript == "API credits over":
        st.error("🚨 **ElevenLabs API quota exceeded.** Please add credits or update the API key to transcribe new calls.")
    elif transcript == "Audio file not available for transcription.":
        st.warning("⚠️ **Audio missing.** Cannot generate transcript.")
    elif transcript.startswith("Error") or transcript.startswith("Request failed") or transcript.startswith("ElevenLabs API key missing"):
        st.error(f"❌ **Transcription failed:** {transcript}")
    else:
        with st.expander("📝 Transcript", expanded=False):
            st.write(transcript)
if summary:
    with st.expander("🧠 Summary", expanded=True):
        st.write(summary)

# ── Combined Daily Summary ────────────────────
st.divider()
st.subheader("📊 Combined Daily Summary")

daily_summary_local_path = get_daily_summary_local_path(batch_folder)
daily_summary = None

if os.path.exists(daily_summary_local_path):
    with open(daily_summary_local_path, "r", encoding="utf-8") as f:
        daily_summary = f.read()

if not daily_summary:
    s3_summary = load_daily_summary_from_s3(selected_date, year, month)
    if s3_summary:
        daily_summary = s3_summary
        with open(daily_summary_local_path, "w", encoding="utf-8") as f:
            f.write(daily_summary)

if daily_summary:
    st.success("✅ Daily summary available (cached on S3)")
    st.markdown(daily_summary)

    if st.button("🔄 Regenerate Daily Summary", use_container_width=True):
        with st.spinner("Regenerating combined daily summary..."):
            new_summary, error = generate_combined_summary(batch_folder, audio_files, meta_lookup)
            if new_summary:
                uploaded, upload_err = upload_daily_summary_to_s3(new_summary, selected_date, year, month, batch_folder)
                if uploaded:
                    st.success("✅ Summary regenerated and uploaded to S3!")
                else:
                    st.warning(f"Summary saved locally but S3 upload failed: {upload_err}")
                st.rerun()
            else:
                st.error(f"Failed to regenerate: {error}")
else:
    available_transcripts = sum(
        1 for af in audio_files
        if os.path.exists(os.path.join(batch_folder, f"{af}_transcript.txt"))
    )

    st.info(f"📝 **{available_transcripts} / {len(audio_files)}** call transcripts available for this day.")

    if available_transcripts == 0:
        st.warning("No transcripts available yet. Play through the recordings first to generate transcripts.")
    else:
        if st.button("🧠 Generate Combined Daily Summary", use_container_width=True, type="primary"):
            with st.spinner(f"Generating combined summary from {available_transcripts} transcripts..."):
                new_summary, error = generate_combined_summary(batch_folder, audio_files, meta_lookup)
                if new_summary:
                    uploaded, upload_err = upload_daily_summary_to_s3(new_summary, selected_date, year, month, batch_folder)
                    if uploaded:
                        st.success("✅ Summary generated and uploaded to S3!")
                    else:
                        st.warning(f"Summary saved locally but S3 upload failed: {upload_err}")
                    st.rerun()
                else:
                    st.error(f"Failed to generate summary: {error}")

# ── Auto-advance ──────────────────────────────
if st.session_state.auto_play:
    is_last_track = idx >= len(audio_files) - 1

    if meta and meta.get('Duration') and meta['Duration'] > 0:
        duration_s = meta['Duration'] + 10
    else:
        audio_file_size = len(audio_bytes)
        duration_s = max(audio_file_size / 1000, 30) + 10

    duration_ms = int(duration_s * 1000)

    if is_last_track and next_date:
        btn_match = "Next Day"
    else:
        btn_match = "Next"
    exclude_match = "" if is_last_track and next_date else "Day"

    components.html(f"""
    <script>
    (function() {{
        var advanced = false;

        function findAudio() {{
            var a = window.parent.document.querySelector('audio');
            if (a) return a;
            var iframes = window.parent.document.querySelectorAll('iframe');
            for (var i = 0; i < iframes.length; i++) {{
                try {{
                    var doc = iframes[i].contentDocument || iframes[i].contentWindow.document;
                    if (doc) {{
                        a = doc.querySelector('audio');
                        if (a) return a;
                    }}
                }} catch(e) {{}}
            }}
            return null;
        }}

        function clickTargetButton() {{
            if (advanced) return false;
            var buttons = window.parent.document.querySelectorAll('button');
            var matchText = "{btn_match}";
            var excludeText = "{exclude_match}";
            for (var i = 0; i < buttons.length; i++) {{
                var btn = buttons[i];
                var txt = btn.textContent;
                if (txt.indexOf(matchText) !== -1 && !btn.disabled) {{
                    if (excludeText && txt.indexOf(excludeText) !== -1) continue;
                    advanced = true;
                    btn.click();
                    return true;
                }}
            }}
            return false;
        }}

        function attachEnded() {{
            var audio = findAudio();
            if (audio && !audio._aaAttached) {{
                audio._aaAttached = true;
                audio.addEventListener('ended', function() {{
                    clickTargetButton();
                }});
                if (audio.ended) {{
                    clickTargetButton();
                }}
            }}
        }}

        setTimeout(function() {{
            if (advanced) return;
            var audio = findAudio();
            if (audio && audio.paused && !audio.ended) {{
                return;
            }}
            clickTargetButton();
        }}, {duration_ms});

        var pollId = setInterval(function() {{
            if (advanced) {{ clearInterval(pollId); return; }}
            var audio = findAudio();
            if (audio && audio.ended) {{
                clickTargetButton();
                clearInterval(pollId);
            }}
        }}, 3000);

        attachEnded();
        var attachId = setInterval(function() {{
            if (advanced) {{ clearInterval(attachId); return; }}
            attachEnded();
        }}, 1500);

        setTimeout(function() {{
            clearInterval(pollId);
            clearInterval(attachId);
        }}, {duration_ms} + 60000);
    }})();
    </script>
    """, height=0)

# ── Track List (collapsible) ──────────────────
with st.expander(f"📋 All {len(audio_files)} tracks", expanded=False):
    track_data = []
    for i, af in enumerate(audio_files):
        m = meta_lookup.get(af, None)
        playing = "▶️" if i == idx else ""
        if m:
            track_data.append({
                "#": i + 1,
                "▶": playing,
                "From": m.get('From', '-'),
                "To": m.get('To', '-'),
                "Date": m.get('CreatedAt', '-'),
                "Duration": f"{m.get('Duration', 0)}s",
                "Status": m.get('Status', '-'),
            })
        else:
            track_data.append({
                "#": i + 1,
                "▶": playing,
                "From": "-",
                "To": "-",
                "Date": "-",
                "Duration": "-",
                "Status": "-",
            })
    st.dataframe(pd.DataFrame(track_data), hide_index=True, use_container_width=True)
