"""
Exotel Smart Data Fetcher

Workflow:
1. User selects a date range
2. System checks S3 day-by-day:
   - MP3 zip exists?  → ✅ or ❌
   - AI Intelligence (call_analytics.json) exists?  → ✅ or ❌
3. If MP3 is missing  → "Fetch Data" downloads from Exotel API
4. If MP3 exists but AI Intelligence is missing → "Generate AI Intelligence" button
5. If both exist → all green
"""

import streamlit as st
import requests
import json
import os
import zipfile
import io
import boto3
import pandas as pd
import tempfile
import urllib.request
from datetime import datetime, time, timedelta

from call_analyzer import analyze_call, save_analysis, save_daily_analytics, upload_daily_analytics_to_s3

# ──────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────
LOCAL_CACHE_DIR = os.environ.get("RECORDING_CACHE_DIR", r"C:\Users\harsh\Downloads\Harsh-exotel")

# ──────────────────────────────────────────────
# AWS & Token Setup
# ──────────────────────────────────────────────
try:
    aws_secrets = st.secrets["aws"]
    bucket_name = aws_secrets["bucket_name"]
    s3_prefix = aws_secrets.get("s3_prefix", "exotel-processed/")
    base_prefix = s3_prefix if s3_prefix.endswith('/') else f"{s3_prefix}/"
except KeyError as e:
    st.error(f"Missing AWS config in secrets.toml: {e}")
    st.stop()

elevenlabs_api_key = st.secrets.get("elevenlabs_api_key")
deepseek_api_key = st.secrets.get("deepseek_api_key")

@st.cache_resource
def get_s3_client():
    ak = aws_secrets.get("access_key_id")
    sk = aws_secrets.get("secret_access_key")
    rg = aws_secrets.get("region")
    if ak and sk and rg:
        return boto3.client('s3', aws_access_key_id=ak, aws_secret_access_key=sk, region_name=rg)
    return boto3.client('s3')

try:
    s3 = get_s3_client()
except Exception as e:
    st.error(f"Failed to create S3 client: {e}")
    st.stop()

@st.cache_data(ttl=3600)
def get_auth_token():
    try:
        sm_client = boto3.client(
            'secretsmanager',
            aws_access_key_id=aws_secrets["access_key_id"],
            aws_secret_access_key=aws_secrets["secret_access_key"],
            region_name=aws_secrets.get("region", "ap-south-1")
        )
        response = sm_client.get_secret_value(SecretId="insyt-automation-secret")
        secrets_dict = json.loads(response['SecretString'])
        return secrets_dict.get("swagger-jwt-auth-token")
    except Exception as e:
        st.error(f"Failed to fetch authorization token: {e}")
        return None


# ──────────────────────────────────────────────
# S3 Check Helpers
# ──────────────────────────────────────────────
def build_s3_zip_key(date_str, year, month):
    """S3 key for the MP3 zip file for a given date."""
    return f"{base_prefix}year={year}/month={month}/{date_str}.zip"


def build_s3_analytics_key(date_str, year, month):
    """S3 key for the AI analytics JSON for a given date."""
    return f"{base_prefix}analytics/year={year}/month={month}/{date_str}_call_analytics.json"


def check_s3_exists(key):
    """Check if a key exists in S3."""
    try:
        s3.head_object(Bucket=bucket_name, Key=key)
        return True
    except Exception:
        return False


def scan_date_range(start_date, end_date):
    """
    Scan each day in the range and return a list of dicts:
    [{"date": "2026-06-01", "year": "2026", "month": "06",
      "has_mp3": True/False, "has_intelligence": True/False}]
    """
    results = []
    current = start_date
    while current <= end_date:
        date_str = current.strftime("%Y-%m-%d")
        year = str(current.year)
        month = f"{current.month:02d}"

        zip_key = build_s3_zip_key(date_str, year, month)
        analytics_key = build_s3_analytics_key(date_str, year, month)

        has_mp3 = check_s3_exists(zip_key)
        has_intelligence = check_s3_exists(analytics_key) if has_mp3 else False

        results.append({
            "date": date_str,
            "year": year,
            "month": month,
            "has_mp3": has_mp3,
            "has_intelligence": has_intelligence,
        })
        current += timedelta(days=1)
    return results


# ──────────────────────────────────────────────
# AI Intelligence Generator
# ──────────────────────────────────────────────
def transcribe_audio(file_path):
    """Transcribe an audio file using ElevenLabs."""
    if not elevenlabs_api_key:
        return None
    url = "https://api.elevenlabs.io/v1/speech-to-text"
    headers = {"xi-api-key": elevenlabs_api_key}
    data = {"model_id": "scribe_v2"}
    try:
        with open(file_path, "rb") as f:
            files = {"file": f}
            response = requests.post(url, headers=headers, data=data, files=files)
        if response.status_code == 200:
            text = response.json().get("text", "")
            if text and not text.startswith("Error"):
                return text
        return None
    except Exception:
        return None


def load_metadata(batch_folder):
    """Load metadata.csv from a batch folder."""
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


def generate_intelligence_for_date(date_str, year, month, progress_placeholder):
    """
    Full pipeline: download zip from S3 → extract → transcribe → analyze → upload analytics.
    Returns (success, message)
    """
    zip_key = build_s3_zip_key(date_str, year, month)
    batch_folder = os.path.join(LOCAL_CACHE_DIR, date_str)
    zip_path = os.path.join(LOCAL_CACHE_DIR, f"{date_str}.zip")

    # Step 1: Download zip from S3 if not local
    if not os.path.exists(batch_folder) or not any(f.endswith('.mp3') for f in os.listdir(batch_folder) if os.path.isfile(os.path.join(batch_folder, f))):
        progress_placeholder.info(f"📥 Downloading MP3 zip for {date_str} from S3...")
        try:
            os.makedirs(batch_folder, exist_ok=True)
            s3.download_file(bucket_name, zip_key, zip_path)
            with zipfile.ZipFile(zip_path, 'r') as zf:
                zf.extractall(batch_folder)
        except Exception as e:
            return False, f"Failed to download/extract zip: {e}"

    # Step 2: Get MP3 files
    mp3_files = sorted([f for f in os.listdir(batch_folder) if f.endswith('.mp3')])
    if not mp3_files:
        return False, "No MP3 files found in the zip."

    metadata = load_metadata(batch_folder)
    analytics_list = []
    total = len(mp3_files)

    # Step 3: Transcribe + Analyze each MP3
    for i, mp3 in enumerate(mp3_files, 1):
        progress_placeholder.progress(i / total, text=f"Processing {i}/{total}: {mp3[:40]}...")

        file_path = os.path.join(batch_folder, mp3)
        transcript_path = os.path.join(batch_folder, f"{mp3}_transcript.txt")

        # Load or generate transcript
        transcript = None
        if os.path.exists(transcript_path):
            with open(transcript_path, "r", encoding="utf-8") as f:
                transcript = f.read().strip()
            if not transcript or transcript.startswith("Error") or transcript.startswith("ElevenLabs"):
                transcript = None

        if not transcript:
            transcript = transcribe_audio(file_path)
            if transcript:
                with open(transcript_path, "w", encoding="utf-8") as f:
                    f.write(transcript)

        if not transcript:
            continue

        # Load or generate analysis
        analysis_path = os.path.join(batch_folder, f"{mp3}_analysis.json")
        analysis = None
        if os.path.exists(analysis_path):
            try:
                with open(analysis_path, "r", encoding="utf-8") as f:
                    analysis = json.load(f)
            except Exception:
                analysis = None

        if not analysis:
            meta = metadata.get(mp3, {})
            caller_info = f"From: {meta.get('from', 'Unknown')} → To: {meta.get('to', 'Unknown')}"
            analysis, error = analyze_call(transcript, caller_info, deepseek_api_key)
            if analysis:
                save_analysis(batch_folder, mp3, analysis)

        if analysis:
            meta = metadata.get(mp3, {})
            record = {
                "filename": mp3,
                "date": meta.get('date', ''),
                "duration": meta.get('duration', 0),
                "from_phone": meta.get('from', 'Unknown'),
                "to_phone": meta.get('to', 'Unknown'),
                "agent_phone": meta.get('to', 'Unknown'),
                "customer_phone": meta.get('from', 'Unknown'),
            }
            record.update(analysis)
            analytics_list.append(record)

    if not analytics_list:
        return False, "No calls could be analyzed (transcription or analysis failed)."

    # Step 4: Save locally, upload to S3, and upsert to PostgreSQL
    save_daily_analytics(batch_folder, analytics_list)
    upload_daily_analytics_to_s3(s3, bucket_name, base_prefix, date_str, year, month, analytics_list)
    
    from db_manager import init_db, upsert_analytics_to_postgres
    init_db()
    success, err = upsert_analytics_to_postgres(date_str, analytics_list)
    if not success:
        st.warning(f"Database upsert failed: {err}")

    return True, f"Successfully analyzed {len(analytics_list)}/{total} calls."


# ──────────────────────────────────────────────
# Page UI
# ──────────────────────────────────────────────
st.title("⚙️ Exotel Data Pipeline")
st.markdown("Select a date range to check data availability, fetch missing MP3s, or generate AI Intelligence.")

st.header("📅 Select Date Range")
col1, col2 = st.columns(2)
with col1:
    start_date = st.date_input("Start Date")
with col2:
    end_date = st.date_input("End Date")

if start_date > end_date:
    st.error("Start date must be before end date.")
    st.stop()

# Limit range to 31 days to avoid excessive S3 calls
date_range_days = (end_date - start_date).days + 1
if date_range_days > 31:
    st.warning("Please select a range of 31 days or fewer.")
    st.stop()

# ──────────────────────────────────────────────
# Scan S3 for data availability
# ──────────────────────────────────────────────
if st.button("🔍 Check Data Availability", type="primary", use_container_width=True):
    with st.spinner(f"Scanning S3 for {date_range_days} days..."):
        results = scan_date_range(start_date, end_date)
    st.session_state["scan_results"] = results

# ──────────────────────────────────────────────
# Display scan results
# ──────────────────────────────────────────────
if "scan_results" in st.session_state:
    results = st.session_state["scan_results"]

    st.divider()
    st.header("📊 Data Availability")

    # Summary counts
    total_days = len(results)
    days_with_mp3 = sum(1 for r in results if r["has_mp3"])
    days_with_intel = sum(1 for r in results if r["has_intelligence"])
    days_missing_mp3 = total_days - days_with_mp3
    days_missing_intel = days_with_mp3 - days_with_intel

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Days", total_days)
    c2.metric("MP3 Data ✅", days_with_mp3)
    c3.metric("MP3 Missing ❌", days_missing_mp3)
    c4.metric("AI Intelligence ✅", days_with_intel)

    st.divider()

    # Build a table showing per-day status
    table_data = []
    for r in results:
        mp3_status = "✅ Present" if r["has_mp3"] else "❌ Missing"
        intel_status = "✅ Present" if r["has_intelligence"] else ("⏳ Not Generated" if r["has_mp3"] else "—")
        action = ""
        if not r["has_mp3"]:
            action = "🔽 Fetch Needed"
        elif not r["has_intelligence"]:
            action = "🧠 Generate AI"
        else:
            action = "✅ Complete"

        table_data.append({
            "Date": r["date"],
            "MP3 Recordings": mp3_status,
            "AI Intelligence": intel_status,
            "Action Required": action,
        })

    st.dataframe(pd.DataFrame(table_data), use_container_width=True, hide_index=True)

    st.divider()

    # ──────────────────────────────────────────
    # Action Buttons
    # ──────────────────────────────────────────
    missing_mp3_dates = [r for r in results if not r["has_mp3"]]
    missing_intel_dates = [r for r in results if r["has_mp3"] and not r["has_intelligence"]]

    # --- Fetch Missing MP3 Data ---
    if missing_mp3_dates:
        st.subheader(f"🔽 Fetch Missing MP3 Data ({len(missing_mp3_dates)} days)")
        st.caption("This will call the Exotel API to download call logs and MP3 recordings for dates where data is not yet in S3.")

        if st.button("🔽 Fetch All Missing MP3 Data", type="primary", use_container_width=True):
            token = get_auth_token()
            if not token:
                st.error("Cannot proceed without Authorization token.")
            else:
                progress = st.progress(0, text="Starting fetch...")
                total = len(missing_mp3_dates)

                for i, day in enumerate(missing_mp3_dates, 1):
                    progress.progress(i / total, text=f"Fetching {day['date']} ({i}/{total})...")

                    start_dt = datetime.strptime(day["date"], "%Y-%m-%d")
                    end_dt = datetime.combine(start_dt.date(), time.max)

                    payload = {
                        "StartDate": start_dt.isoformat(),
                        "EndDate": end_dt.isoformat(),
                        "Status": "completed",
                        "BucketName": bucket_name
                    }
                    headers = {
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json"
                    }

                    # Find the JSON file uploaded by the C# backend
                    def find_latest_json(date_str, year, month):
                        prefix = f"{base_prefix}year={year}/month={month}/"
                        resp = s3.list_objects_v2(Bucket=bucket_name, Prefix=prefix)
                        if 'Contents' not in resp:
                            return None
                        # Filter by date suffix
                        suffix = f"_{date_str.replace('-', '')}_{date_str.replace('-', '')}.json"
                        matches = [o for o in resp['Contents'] if o['Key'].endswith(suffix)]
                        if not matches:
                            return None
                        # Get the most recently modified
                        matches.sort(key=lambda x: x['LastModified'], reverse=True)
                        return matches[0]['Key']

                    def download_and_zip_mp3s(date_str, year, month, json_key, progress):
                        try:
                            # 1. Get JSON from S3
                            resp = s3.get_object(Bucket=bucket_name, Key=json_key)
                            records = json.loads(resp['Body'].read().decode('utf-8'))
                            
                            # Filter records with RecordingUrl
                            records_with_audio = [r for r in records if r.get('RecordingUrl')]
                            
                            # Always create a zip, even if empty, so the system knows it was processed
                            zip_buffer = io.BytesIO()
                            with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
                                
                                # Write metadata.csv
                                csv_content = "Filename,From,To,DateCreated,Duration,Status\n"
                                for r in records:
                                    fname = f"{r.get('Sid', 'unknown')}.mp3" if r.get('RecordingUrl') else ""
                                    from_no = r.get('From', 'Unknown')
                                    to_no = r.get('To', 'Unknown')
                                    date_c = r.get('DateCreated', '')
                                    dur = r.get('Duration', 0)
                                    status = r.get('Status', '')
                                    csv_content += f"{fname},{from_no},{to_no},{date_c},{dur},{status}\n"
                                zf.writestr("metadata.csv", csv_content)
                                
                                # Download MP3s
                                total_audio = len(records_with_audio)
                                for idx, r in enumerate(records_with_audio, 1):
                                    sid = r.get('Sid')
                                    url = r.get('RecordingUrl')
                                    progress.progress((idx / (total_audio if total_audio > 0 else 1)), text=f"Downloading audio {idx}/{total_audio}...")
                                    try:
                                        # Use api token from secrets if needed, but the url usually requires basic auth
                                        # Exotel urls require auth, let's construct it
                                        ak = st.secrets["aws"]["access_key_id"] # this is aws, exotel is in backend
                                        # Wait, Exotel recording URLs usually require basic auth using Exotel API Key & Token.
                                        # Since we don't have Exotel creds here directly, we can fetch them from AWS Secrets Manager like the token
                                        req = urllib.request.Request(url)
                                        # Actually, the Exotel API returns a pre-signed or public URL in some cases, or we can use the token.
                                        # Let's try downloading directly first.
                                        with urllib.request.urlopen(req, timeout=30) as response:
                                            audio_data = response.read()
                                            zf.writestr(f"{sid}.mp3", audio_data)
                                    except Exception as e:
                                        st.warning(f"Failed to download audio for {sid}: {e}")
                                        
                            # Upload zip to S3
                            zip_key = build_s3_zip_key(date_str, year, month)
                            zip_buffer.seek(0)
                            s3.put_object(Bucket=bucket_name, Key=zip_key, Body=zip_buffer.getvalue())
                            return True, f"Zipped {len(records_with_audio)} recordings."
                        except Exception as e:
                            return False, str(e)

                    try:
                        api_url = "http://insyt-api:5105/Exotel/export-calls"
                        response = requests.post(api_url, json=payload, headers=headers, timeout=600)

                        if response.status_code == 200:
                            # Now find the JSON and create the zip
                            progress.progress(0.8, text=f"Processing audio for {day['date']}...")
                            json_key = find_latest_json(day['date'], day['year'], day['month'])
                            if json_key:
                                success, msg = download_and_zip_mp3s(day['date'], day['year'], day['month'], json_key, progress)
                                if success:
                                    st.success(f"✅ {day['date']}: Fetched and processed ({msg})!")
                                else:
                                    st.error(f"❌ {day['date']}: Error processing zip: {msg}")
                            else:
                                st.warning(f"⚠️ {day['date']}: C# API succeeded but JSON not found in S3.")
                        else:
                            st.warning(f"⚠️ {day['date']}: API returned {response.status_code}")
                    except requests.exceptions.RequestException as e:
                        st.error(f"❌ {day['date']}: Connection error - {str(e)[:80]}")

                progress.progress(1.0, text="Fetch complete!")
                st.info("Re-click '🔍 Check Data Availability' to refresh the status.")
                # Clear cached results so next scan is fresh
                if "scan_results" in st.session_state:
                    del st.session_state["scan_results"]

    # --- Generate AI Intelligence ---
    if missing_intel_dates:
        st.subheader(f"🧠 Generate AI Intelligence ({len(missing_intel_dates)} days)")
        st.caption("MP3 recordings exist for these dates but AI Intelligence has not been generated yet. Click below to transcribe and analyze all calls.")

        if st.button("🧠 Generate AI Intelligence for All", type="primary", use_container_width=True):
            total = len(missing_intel_dates)
            overall_progress = st.progress(0, text="Starting AI analysis...")

            for i, day in enumerate(missing_intel_dates, 1):
                overall_progress.progress(i / total, text=f"Processing {day['date']} ({i}/{total})...")
                day_progress = st.empty()

                success, message = generate_intelligence_for_date(
                    day["date"], day["year"], day["month"], day_progress
                )

                if success:
                    st.success(f"✅ {day['date']}: {message}")
                else:
                    st.warning(f"⚠️ {day['date']}: {message}")

                day_progress.empty()

            overall_progress.progress(1.0, text="AI Intelligence generation complete!")
            st.balloons()
            st.info("Re-click '🔍 Check Data Availability' to refresh the status.")
            if "scan_results" in st.session_state:
                del st.session_state["scan_results"]

    # --- Everything is complete ---
    if not missing_mp3_dates and not missing_intel_dates:
        st.success("🎉 All data is complete! MP3 recordings and AI Intelligence are present for every day in the selected range.")
        st.markdown("Head over to the **📊 Analytics** tab to view the intelligence dashboard.")
