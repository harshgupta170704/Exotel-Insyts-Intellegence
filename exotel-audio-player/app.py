import os
import io
import zipfile
import threading
from datetime import datetime, timedelta

import boto3
import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components

from call_analyzer import analyze_call, load_analysis, save_analysis

# ──────────────────────────────────────────────
# Page Config
# ──────────────────────────────────────────────
# st.set_page_config(page_title="Exotel Audio Player", layout="wide")
st.title("Exotel Audio Player 🎵")

# ──────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────
LOCAL_CACHE_DIR = os.environ.get("RECORDING_CACHE_DIR", r"C:\Users\harsh\Downloads\Harsh-exotel")
os.makedirs(LOCAL_CACHE_DIR, exist_ok=True)

# ──────────────────────────────────────────────
# Load Secrets
# ──────────────────────────────────────────────
try:
    aws_secrets = st.secrets["aws"]
    bucket_name = aws_secrets["bucket_name"]
    s3_prefix = aws_secrets.get("s3_prefix", "exotel-processed/")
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
    if "year=" in prefix:
        return prefix.split("year=")[0]
    return prefix if prefix.endswith('/') else f"{prefix}/"

def build_s3_prefix(year, month):
    base = get_base_prefix(s3_prefix)
    return f"{base}year={year}/month={month}/"

@st.cache_data(ttl=300, show_spinner=False)
def list_zip_files_s3(prefix):
    """List zip files from S3. Cached for 5 minutes to avoid repeated calls."""
    try:
        all_zips = []
        paginator = s3.get_paginator('list_objects_v2')
        for page in paginator.paginate(Bucket=bucket_name, Prefix=prefix):
            if 'Contents' not in page:
                continue
            for obj in page['Contents']:
                key = obj['Key']
                if key.endswith('.zip'):
                    all_zips.append(key.split('/')[-1])
        return all_zips
    except Exception as e:
        return []

def list_local_dates():
    """Scan local cache folder for available dates (extracted folders and zip files)."""
    dates = set()
    if not os.path.exists(LOCAL_CACHE_DIR):
        return dates
    for entry in os.listdir(LOCAL_CACHE_DIR):
        # Check for extracted folders (e.g., '2026-01-12')
        full_path = os.path.join(LOCAL_CACHE_DIR, entry)
        if os.path.isdir(full_path) and len(entry) == 10 and entry[4] == '-':
            if any(f.endswith('.mp3') for f in os.listdir(full_path)):
                dates.add(entry)
        # Check for zip files (e.g., '2026-01-12.zip')
        elif entry.endswith('.zip') and len(entry) == 14:
            dates.add(entry.replace('.zip', ''))
    return dates

def get_available_dates(year, month):
    """Get available dates: check local disk first, then S3 (cached).
    Returns sorted list of date strings."""
    prefix_filter = f"{year}-{month}"

    # 1. Local dates (instant)
    local_dates = {d for d in list_local_dates() if d.startswith(prefix_filter)}

    # 2. S3 dates (cached, only fetched once per 5 min)
    s3_prefix = build_s3_prefix(year, month)
    s3_zips = list_zip_files_s3(s3_prefix)
    s3_dates = {z.replace('.zip', '') for z in s3_zips}

    # Merge
    all_dates = sorted(local_dates | s3_dates)
    return all_dates

def get_local_batch_folder(date_str):
    return os.path.join(LOCAL_CACHE_DIR, date_str)

def get_local_zip_path(date_str):
    return os.path.join(LOCAL_CACHE_DIR, f"{date_str}.zip")

def is_extracted_locally(date_str):
    folder = get_local_batch_folder(date_str)
    if os.path.exists(folder):
        return any(f.endswith('.mp3') for f in os.listdir(folder))
    return False

def ensure_recordings_local(date_str, year, month):
    batch_folder = get_local_batch_folder(date_str)
    zip_path = get_local_zip_path(date_str)

    if is_extracted_locally(date_str):
        return batch_folder

    if os.path.exists(zip_path):
        try:
            os.makedirs(batch_folder, exist_ok=True)
            with zipfile.ZipFile(zip_path, 'r') as zf:
                zf.extractall(batch_folder)
            return batch_folder
        except zipfile.BadZipFile:
            os.remove(zip_path)
        except Exception:
            return None

    try:
        prefix = build_s3_prefix(year, month)
        s3_key = f"{prefix}{date_str}.zip"
        os.makedirs(batch_folder, exist_ok=True)
        s3.download_file(bucket_name, s3_key, zip_path)
        with zipfile.ZipFile(zip_path, 'r') as zf:
            zf.extractall(batch_folder)
        return batch_folder
    except Exception:
        if os.path.exists(zip_path):
            try: os.remove(zip_path)
            except: pass
        return None

def prefetch_days(date_str, count=3):
    """Download and extract the next `count` days from S3 to local disk.
    Checks disk first; skips days already cached.
    Works across month boundaries."""
    try:
        base_date = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        return
    fetched = 0
    day_offset = 1
    max_scan = 60  # scan up to 60 days ahead to find `count` available zips
    while fetched < count and day_offset <= max_scan:
        nd = base_date + timedelta(days=day_offset)
        ns = nd.strftime("%Y-%m-%d")
        ny, nm = str(nd.year), f"{nd.month:02d}"
        day_offset += 1

        if is_extracted_locally(ns):
            fetched += 1
            continue

        zp = get_local_zip_path(ns)
        bf = get_local_batch_folder(ns)

        # Download zip from S3 if not on disk
        if not os.path.exists(zp):
            try:
                prefix = build_s3_prefix(ny, nm)
                s3.download_file(bucket_name, f"{prefix}{ns}.zip", zp)
            except Exception:
                # No zip for this day in S3 — skip
                continue

        # Extract
        try:
            os.makedirs(bf, exist_ok=True)
            with zipfile.ZipFile(zp, 'r') as zf:
                zf.extractall(bf)
            fetched += 1
        except Exception:
            pass


def find_next_available_date(current_date_str, max_scan_days=60):
    """Find the next date with recordings available.
    Checks local disk first, then S3 across month boundaries.
    Returns the date string or None."""
    try:
        base = datetime.strptime(current_date_str, "%Y-%m-%d")
    except ValueError:
        return None

    for i in range(1, max_scan_days + 1):
        nd = base + timedelta(days=i)
        ns = nd.strftime("%Y-%m-%d")
        ny, nm = str(nd.year), f"{nd.month:02d}"

        # Check 1: already extracted on disk?
        if is_extracted_locally(ns):
            return ns

        # Check 2: zip downloaded but not extracted?
        if os.path.exists(get_local_zip_path(ns)):
            return ns

        # Check 3: exists in S3?
        try:
            prefix = build_s3_prefix(ny, nm)
            s3_key = f"{prefix}{ns}.zip"
            s3.head_object(Bucket=bucket_name, Key=s3_key)
            return ns
        except Exception:
            continue

    return None

def get_mp3_files(batch_folder):
    if not os.path.exists(batch_folder):
        return []
    return sorted([f for f in os.listdir(batch_folder) if f.endswith('.mp3')])

def load_metadata(batch_folder):
    csv_path = os.path.join(batch_folder, "metadata.csv")
    if not os.path.exists(csv_path):
        return {}
    try:
        df = pd.read_csv(csv_path)
        meta = {}
        for _, row in df.iterrows():
            fname = str(row.get('Filename', ''))
            if fname and fname != 'nan':
                meta[fname] = {
                    'from': str(row.get('From', 'Unknown')),
                    'to': str(row.get('To', 'Unknown')),
                    'date': str(row.get('DateCreated', '')),
                    'duration': int(row.get('Duration', 0)),
                    'status': str(row.get('Status', '')),
                }
        return meta
    except Exception:
        return {}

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
        else:
            return f"Error {response.status_code}: {response.text}"
    except Exception as e:
        return f"Request failed: {e}"

# ──────────────────────────────────────────────
# Daily Summary Helpers
# ──────────────────────────────────────────────
def get_daily_summary_s3_key(date_str, year, month):
    """S3 key for the combined daily summary."""
    base = get_base_prefix(s3_prefix)
    return f"{base}summaries/year={year}/month={month}/{date_str}_daily_summary.txt"

def get_daily_summary_local_path(batch_folder):
    """Local path for the combined daily summary."""
    return os.path.join(batch_folder, "daily_summary.txt")

def load_daily_summary_from_s3(date_str, year, month):
    """Try to download daily summary from S3. Returns text or None."""
    try:
        s3_key = get_daily_summary_s3_key(date_str, year, month)
        response = s3.get_object(Bucket=bucket_name, Key=s3_key)
        return response['Body'].read().decode('utf-8')
    except Exception:
        return None

def generate_combined_summary(batch_folder, mp3_files, meta_dict):
    """Combine all transcripts for a day and generate a unified summary via DeepSeek."""
    all_transcripts = []
    for mp3 in mp3_files:
        transcript_path = os.path.join(batch_folder, f"{mp3}_transcript.txt")
        if os.path.exists(transcript_path):
            with open(transcript_path, "r", encoding="utf-8") as f:
                text = f.read().strip()
            if text and not text.startswith("Error") and not text.startswith("Request failed") and not text.startswith("ElevenLabs API key missing."):
                meta = meta_dict.get(mp3, {})
                caller_info = f"From: {meta.get('from', 'Unknown')} → To: {meta.get('to', 'Unknown')}" if meta else f"File: {mp3}"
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
    """Save daily summary locally and upload to S3."""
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
if auto_play_param == "1":
    st.session_state.auto_play = True

# Handle pending next-day navigation (set by Next Day button on previous rerun)
# Must happen BEFORE the selectbox widget is instantiated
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
    default_year, default_month = "2026", "01"

year_options = ["2024", "2025", "2026", "2027"]
month_labels = {f"{i:02d}": name for i, name in enumerate(
    ["", "January", "February", "March", "April", "May", "June",
     "July", "August", "September", "October", "November", "December"]
) if i > 0}

with col1:
    year = st.selectbox("Select Year", year_options,
                        index=year_options.index(default_year) if default_year in year_options else 2)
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
        # Set widget value from auto_date (only before widget is instantiated)
        if auto_date and auto_date in date_options:
            st.session_state.date_selector = auto_date
        selected_date = st.selectbox("Select Date", date_options,
                                     key="date_selector")

st.divider()

if not date_options or not selected_date:
    st.info(f"No recordings found for **{month_labels[month]} {year}**.")
    st.stop()

# Reset track index when date changes
if 'current_date' not in st.session_state or st.session_state.current_date != selected_date:
    st.session_state.current_date = selected_date
    st.session_state.track_index = 0

# Find next available date (works across months)
# First check within current month's options (fast)
next_date = None
for d in date_options:
    try:
        if datetime.strptime(d, "%Y-%m-%d") > datetime.strptime(selected_date, "%Y-%m-%d"):
            next_date = d
            break
    except:
        pass

# If no next date in current month, search across months
if not next_date:
    next_date = find_next_available_date(selected_date)

# ──────────────────────────────────────────────
# Load Recordings
# ──────────────────────────────────────────────
with st.spinner(f"Loading **{selected_date}** (local cache → S3)..."):
    batch_folder = ensure_recordings_local(selected_date, year, month)

if not batch_folder:
    st.error(f"Could not load recordings for {selected_date}.")
    st.stop()

# Pre-fetch next 3 available days in background
threading.Thread(target=prefetch_days, args=(selected_date, 3), daemon=True).start()

mp3_files = get_mp3_files(batch_folder)
if not mp3_files:
    st.warning("No mp3 files found.")
    st.stop()



# If we're near end of day (last 5 tracks), also ensure next day is ready NOW
idx = st.session_state.track_index
if idx >= len(mp3_files) - 5 and next_date:
    nd_obj = datetime.strptime(next_date, "%Y-%m-%d")
    ensure_recordings_local(next_date, str(nd_obj.year), f"{nd_obj.month:02d}")

metadata = load_metadata(batch_folder)

# Clamp track index
idx = st.session_state.track_index
if idx >= len(mp3_files):
    idx = len(mp3_files) - 1
    st.session_state.track_index = idx

# ──────────────────────────────────────────────
# Player UI
# ──────────────────────────────────────────────
st.subheader(f"🎵 {selected_date} — Track {idx + 1} of {len(mp3_files)}")

# Cache status
cache_info = []
try:
    bdt = datetime.strptime(selected_date, "%Y-%m-%d")
    for i in range(1, 4):
        nd = bdt + timedelta(days=i)
        ns = nd.strftime("%Y-%m-%d")
        if is_extracted_locally(ns):
            cache_info.append(f"✅ {ns}")
        elif os.path.exists(get_local_zip_path(ns)):
            cache_info.append(f"📦 {ns}")
        else:
            cache_info.append(f"⏳ {ns}")
except:
    pass

if cache_info:
    st.caption("Next 3 days: " + "  |  ".join(cache_info))

# Progress bar
st.progress((idx + 1) / len(mp3_files), text=f"Track {idx + 1} / {len(mp3_files)}")

# Current track info
current_mp3 = mp3_files[idx]
meta = metadata.get(current_mp3, None)
if meta and meta.get('status') == 'success':
    st.markdown(f"📞 **{meta['from']}** → **{meta['to']}**  |  {meta['date']}  |  Duration: {meta['duration']}s")
else:
    st.markdown(f"🎧 **{current_mp3}**")

# Audio player — only loads ONE file at a time (fast!)
file_path = os.path.join(batch_folder, current_mp3)
with open(file_path, "rb") as f:
    audio_bytes = f.read()
st.audio(audio_bytes, format="audio/mp3", autoplay=st.session_state.auto_play)

# ── Controls ───────────────────────────────────
c1, c2, c3, c4, c5 = st.columns([1, 1, 1, 1, 1])

with c1:
    if st.button("⏮ Prev", disabled=(idx == 0), use_container_width=True):
        st.session_state.track_index = max(0, idx - 1)
        st.rerun()

with c2:
    if st.button("⏭ Next", disabled=(idx >= len(mp3_files) - 1), use_container_width=True):
        st.session_state.track_index = min(len(mp3_files) - 1, idx + 1)
        st.rerun()

with c3:
    auto_label = "🔄 Auto: ON" if st.session_state.auto_play else "🔄 Auto: OFF"
    if st.button(auto_label, use_container_width=True):
        st.session_state.auto_play = not st.session_state.auto_play
        st.rerun()

with c4:
    skip = st.number_input("Jump to track", min_value=1, max_value=len(mp3_files),
                           value=idx + 1, step=1, label_visibility="collapsed")
    if skip != idx + 1:
        st.session_state.track_index = skip - 1
        st.rerun()

with c5:
    if next_date:
        if st.button(f"📅 Next Day ({next_date})", use_container_width=True):
            # Ensure next day is downloaded before navigating
            nd_obj = datetime.strptime(next_date, "%Y-%m-%d")
            ensure_recordings_local(next_date, str(nd_obj.year), f"{nd_obj.month:02d}")
            # Set pending flag — consumed on next rerun BEFORE selectbox renders
            st.session_state.pending_next_date = next_date
            st.query_params["auto_date"] = next_date
            st.query_params["auto_play"] = "1"
            st.session_state.track_index = 0
            st.session_state.auto_play = True
            st.rerun()
    else:
        st.button("📅 No More Days", disabled=True, use_container_width=True)

# ── AI Auto-Processing ────────────────────────
transcript_path = os.path.join(batch_folder, f"{current_mp3}_transcript.txt")
summary_path = os.path.join(batch_folder, f"{current_mp3}_summary.txt")

transcript = ""
summary = ""

if os.path.exists(transcript_path):
    with open(transcript_path, "r", encoding="utf-8") as f:
        transcript = f.read()
    if transcript.startswith("ElevenLabs API key missing.") or transcript.startswith("Error") or transcript.startswith("Request failed"):
        transcript = ""
        os.remove(transcript_path)

if not transcript:
    with st.spinner("Transcribing with ElevenLabs..."):
        transcript = transcribe_audio(file_path)
        if not transcript.startswith("Error") and not transcript.startswith("Request failed") and not transcript.startswith("ElevenLabs API key missing."):
            with open(transcript_path, "w", encoding="utf-8") as f:
                f.write(transcript)

if transcript and not transcript.startswith("Error") and not transcript.startswith("Request failed"):
    if os.path.exists(summary_path):
        with open(summary_path, "r", encoding="utf-8") as f:
            summary = f.read()
        if summary.startswith("DeepSeek API key missing.") or summary.startswith("Error") or summary.startswith("Request failed") or summary.startswith("Summary:\nThe call transcript indicates that the ElevenLabs API key is missing"):
            summary = ""
            os.remove(summary_path)

    if not summary:
        with st.spinner("Summarizing with DeepSeek..."):
            summary = summarize_text(transcript)
            if not summary.startswith("Error") and not summary.startswith("Request failed") and not summary.startswith("DeepSeek API key missing.") and not summary.startswith("ElevenLabs API key missing."):
                with open(summary_path, "w", encoding="utf-8") as f:
                    f.write(summary)

st.divider()
st.subheader("AI Insights")

# ── Per-Call Classification ───────────────────
call_analysis = None
if transcript and not transcript.startswith("Error") and not transcript.startswith("Request failed"):
    # Load or generate classification
    call_analysis = load_analysis(batch_folder, current_mp3)
    if not call_analysis:
        caller_info = f"From: {meta.get('from', 'Unknown') if meta else 'Unknown'} → To: {meta.get('to', 'Unknown') if meta else 'Unknown'}"
        with st.spinner("Classifying call..."):
            call_analysis, analysis_err = analyze_call(transcript, caller_info, deepseek_api_key)
            if call_analysis:
                save_analysis(batch_folder, current_mp3, call_analysis)

if call_analysis:
    # Sentiment badge
    sent = call_analysis.get('sentiment', 'neutral')
    sent_colors = {'positive': '🟢', 'negative': '🔴', 'neutral': '🟡'}
    sent_icon = sent_colors.get(sent, '⚪')

    cat = call_analysis.get('category', 'other')
    cat = cat.replace('_', ' ').title() if isinstance(cat, str) else str(cat)

    subcat = call_analysis.get('subcategory', 'other')
    subcat = subcat.replace('_', ' ').title() if isinstance(subcat, str) else str(subcat)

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

# 1. Check local cache
if os.path.exists(daily_summary_local_path):
    with open(daily_summary_local_path, "r", encoding="utf-8") as f:
        daily_summary = f.read()

# 2. Check S3 if not cached locally
if not daily_summary:
    s3_summary = load_daily_summary_from_s3(selected_date, year, month)
    if s3_summary:
        daily_summary = s3_summary
        # Cache locally for next time
        with open(daily_summary_local_path, "w", encoding="utf-8") as f:
            f.write(daily_summary)

if daily_summary:
    st.success("✅ Daily summary available (cached on S3)")
    st.markdown(daily_summary)

    if st.button("🔄 Regenerate Daily Summary", use_container_width=True):
        with st.spinner("Regenerating combined daily summary..."):
            new_summary, error = generate_combined_summary(batch_folder, mp3_files, metadata)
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
    # Count how many transcripts exist for this day
    available_transcripts = sum(
        1 for mp3 in mp3_files
        if os.path.exists(os.path.join(batch_folder, f"{mp3}_transcript.txt"))
    )

    st.info(f"📝 **{available_transcripts} / {len(mp3_files)}** call transcripts available for this day.")

    if available_transcripts == 0:
        st.warning("No transcripts available yet. Play through the recordings first to generate transcripts.")
    else:
        if st.button("🧠 Generate Combined Daily Summary", use_container_width=True, type="primary"):
            with st.spinner(f"Generating combined summary from {available_transcripts} transcripts..."):
                new_summary, error = generate_combined_summary(batch_folder, mp3_files, metadata)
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
# Uses audio 'ended' event + timer backup to auto-advance tracks.
# Respects user pause: checks live audio state before advancing.
if st.session_state.auto_play:
    is_last_track = idx >= len(mp3_files) - 1

    # Determine how long to wait before auto-advancing.
    if meta and meta.get('duration') and meta['duration'] > 0:
        duration_s = meta['duration'] + 10
    else:
        audio_file_size = len(audio_bytes)
        duration_s = max(audio_file_size / 1000, 30) + 10

    duration_ms = int(duration_s * 1000)

    # Button text to match — use button clicking for both cases
    if is_last_track and next_date:
        btn_match = "Next Day"
    else:
        btn_match = "Next"
    # For "Next" we must exclude "Next Day" button
    exclude_match = "" if is_last_track and next_date else "Day"

    components.html(f"""
    <script>
    (function() {{
        var advanced = false;

        function findAudio() {{
            // Check parent document
            var a = window.parent.document.querySelector('audio');
            if (a) return a;
            // Check iframes in parent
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

        // 1) PRIMARY: Listen for audio 'ended' event
        function attachEnded() {{
            var audio = findAudio();
            if (audio && !audio._aaAttached) {{
                audio._aaAttached = true;
                audio.addEventListener('ended', function() {{
                    clickTargetButton();
                }});
                // If audio already ended before we attached
                if (audio.ended) {{
                    clickTargetButton();
                }}
            }}
        }}

        // 2) BACKUP TIMER: fires after estimated duration
        //    Only advances if audio is not paused by user
        setTimeout(function() {{
            if (advanced) return;
            var audio = findAudio();
            if (audio && audio.paused && !audio.ended) {{
                // User has paused — don't advance
                return;
            }}
            clickTargetButton();
        }}, {duration_ms});

        // 3) POLLING: check every 3s if audio ended (catches missed events)
        var pollId = setInterval(function() {{
            if (advanced) {{ clearInterval(pollId); return; }}
            var audio = findAudio();
            if (audio && audio.ended) {{
                clickTargetButton();
                clearInterval(pollId);
            }}
        }}, 3000);

        // Try attaching ended listener immediately and periodically
        attachEnded();
        var attachId = setInterval(function() {{
            if (advanced) {{ clearInterval(attachId); return; }}
            attachEnded();
        }}, 1500);

        // Cleanup intervals after max duration + 60s
        setTimeout(function() {{
            clearInterval(pollId);
            clearInterval(attachId);
        }}, {duration_ms} + 60000);
    }})();
    </script>
    """, height=0)

# ── Track List (collapsible) ──────────────────
with st.expander(f"📋 All {len(mp3_files)} tracks", expanded=False):
    track_data = []
    for i, mp3 in enumerate(mp3_files):
        m = metadata.get(mp3, None)
        playing = "▶️" if i == idx else ""
        if m and m.get('status') == 'success':
            track_data.append({
                "#": i + 1,
                "▶": playing,
                "From": m['from'],
                "To": m['to'],
                "Date": m['date'],
                "Duration": f"{m['duration']}s",
            })
        else:
            track_data.append({
                "#": i + 1,
                "▶": playing,
                "From": "-",
                "To": "-",
                "Date": "-",
                "Duration": "-",
            })
    st.dataframe(pd.DataFrame(track_data), hide_index=True, use_container_width=True)
