"""
CallerDesk Data Pipeline — Streamlit page for:
1. Fetching call data DIRECTLY from CallerDesk API (no C# connector needed)
2. Checking S3 data availability
3. Generating AI Intelligence (transcribe + analyze)

Same user-facing workflow as the Exotel Fetcher:
  - "Check Data Availability" scans S3 day-by-day
  - "Fetch Missing Data" calls CallerDesk API, uploads metadata JSON to S3
  - "Generate AI Intelligence" downloads audio, transcribes, analyzes, uploads results
"""

import streamlit as st
import requests
import json
import os
import io
import boto3
import pandas as pd
from datetime import datetime, time, timedelta

from call_analyzer import analyze_call, save_analysis, save_daily_analytics, upload_daily_analytics_to_s3

# ──────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────
LOCAL_CACHE_DIR = os.environ.get("RECORDING_CACHE_DIR", r"C:\Users\harsh\Downloads\Harsh-callerdesk")
CALLERDESK_API_URL = "https://app.callerdesk.io/api/call_list_v2"

# ──────────────────────────────────────────────
# AWS & Secrets Setup
# ──────────────────────────────────────────────
try:
    aws_secrets = st.secrets["aws"]
    bucket_name = aws_secrets["bucket_name"]
    s3_prefix = aws_secrets.get("s3_prefix", "CallerDesk/")
    base_prefix = s3_prefix if s3_prefix.endswith('/') else f"{s3_prefix}/"
except KeyError as e:
    st.error(f"Missing AWS config in secrets.toml: {e}")
    st.stop()

elevenlabs_api_key = st.secrets.get("elevenlabs_api_key")
deepseek_api_key = st.secrets.get("deepseek_api_key")
callerdesk_api_key = st.secrets.get("callerdesk_api_key")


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


# ──────────────────────────────────────────────
# CallerDesk API — Direct Fetch (replaces C# Connector)
# ──────────────────────────────────────────────
def fetch_calls_from_callerdesk(start_date_str, end_date_str, progress_placeholder=None):
    """
    Directly call CallerDesk API to fetch call records.
    Mirrors CallerDeskService.cs FetchCallsAsync() logic in Python.

    Returns: list of normalized call dicts
    """
    if not callerdesk_api_key:
        return None, "CallerDesk API key not configured in environment"

    all_calls = []
    page = 1
    total_pages = 1

    while page <= total_pages:
        if progress_placeholder:
            progress_placeholder.info(f"📞 Fetching page {page}/{total_pages} from CallerDesk API...")

        form_data = {
            "authcode": callerdesk_api_key,
            "start_date": start_date_str,
            "end_date": end_date_str,
            "current_page": str(page),
        }

        try:
            resp = requests.post(CALLERDESK_API_URL, data=form_data, timeout=60)
            resp.raise_for_status()
            result = resp.json()

            if result.get("type") != "success" and result.get("type") != "Success":
                # Some API responses might not have "type", check for "result" directly
                if not result.get("result"):
                    break

            calls_on_page = result.get("result", [])
            if not calls_on_page:
                break

            for api_call in calls_on_page:
                duration = 0
                try:
                    duration = int(api_call.get("total_duration", 0))
                except (ValueError, TypeError):
                    pass

                all_calls.append({
                    "Id": api_call.get("id", ""),
                    "From": api_call.get("caller_num", ""),
                    "To": api_call.get("deskphone", ""),
                    "Duration": duration,
                    "Status": api_call.get("callstatus", ""),
                    "RecordingUrl": api_call.get("file", ""),
                    "CreatedAt": api_call.get("call_date", ""),
                })

            # Update total pages
            tp = result.get("total_page", 0)
            if tp and int(tp) > 0:
                total_pages = int(tp)

            page += 1

        except requests.exceptions.RequestException as e:
            return None, f"API request failed on page {page}: {e}"
        except Exception as e:
            return None, f"Error processing page {page}: {e}"

    return all_calls, None


def upload_metadata_to_s3(calls, date_str, year, month):
    """Upload fetched call metadata JSON to S3 (same path as C# Connector)."""
    s3_key = f"{base_prefix}metadata/year={year}/month={month}/{date_str}_to_{date_str}_calls.json"
    try:
        body = json.dumps(calls, indent=2, ensure_ascii=False).encode('utf-8')
        s3.put_object(Bucket=bucket_name, Key=s3_key, Body=body, ContentType='application/json')
        return True, s3_key
    except Exception as e:
        return False, str(e)


# ──────────────────────────────────────────────
# S3 Check Helpers
# ──────────────────────────────────────────────
def build_s3_metadata_key(date_str, year, month):
    return f"{base_prefix}metadata/year={year}/month={month}/{date_str}_to_{date_str}_calls.json"


def build_s3_analytics_key(date_str, year, month):
    return f"{base_prefix}analytics/year={year}/month={month}/{date_str}_call_analytics.json"


def check_s3_exists(key):
    try:
        s3.head_object(Bucket=bucket_name, Key=key)
        return True
    except Exception:
        return False


def scan_date_range(start_date, end_date):
    """
    Scan each day in the range and return a list of dicts:
    [{"date": "2026-06-01", "year": "2026", "month": "06",
      "has_metadata": True/False, "has_intelligence": True/False}]
    """
    results = []
    current = start_date
    while current <= end_date:
        date_str = current.strftime("%Y-%m-%d")
        year = str(current.year)
        month = f"{current.month:02d}"

        meta_key = build_s3_metadata_key(date_str, year, month)
        analytics_key = build_s3_analytics_key(date_str, year, month)

        has_metadata = check_s3_exists(meta_key)
        has_intelligence = check_s3_exists(analytics_key) if has_metadata else False

        results.append({
            "date": date_str,
            "year": year,
            "month": month,
            "has_metadata": has_metadata,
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
        elif response.status_code in [401, 402, 429] or "credit" in response.text.lower() or "quota" in response.text.lower():
            return "API credits over"
        return None
    except Exception:
        return None


def download_audio(recording_url, save_path):
    """Download audio from a direct URL."""
    if not recording_url:
        return False
    try:
        resp = requests.get(recording_url, timeout=30)
        if resp.status_code == 200 and len(resp.content) > 1000:
            with open(save_path, "wb") as f:
                f.write(resp.content)
            return True
    except Exception:
        pass
    return False


def generate_intelligence_for_date(date_str, year, month, progress_placeholder):
    """
    Full pipeline: download metadata from S3 → download audio → transcribe → analyze → upload analytics.
    Returns (success, message)
    """
    meta_key = build_s3_metadata_key(date_str, year, month)
    batch_folder = os.path.join(LOCAL_CACHE_DIR, date_str)
    metadata_path = os.path.join(batch_folder, "metadata.json")

    # Step 1: Download metadata from S3
    progress_placeholder.info(f"📥 Downloading metadata for {date_str} from S3...")
    try:
        response = s3.get_object(Bucket=bucket_name, Key=meta_key)
        raw_calls = json.loads(response['Body'].read().decode('utf-8'))
        
        # Filter calls immediately: only answered calls with recording URLs
        calls = [
            c for c in raw_calls
            if c.get("RecordingUrl") and str(c.get("Status", "")).upper() in ["ANSWER", "COMPLETED"]
        ]
        
        os.makedirs(batch_folder, exist_ok=True)
        with open(metadata_path, "w", encoding="utf-8") as f:
            json.dump(calls, f, indent=2, ensure_ascii=False)
    except Exception as e:
        return False, f"Failed to download metadata: {e}"

    if not calls:
        return False, "No answered calls with recording URLs found."

    calls_with_audio = calls
    total = len(calls_with_audio)
    analytics_list = []

    # Pre-fetch S3 Analytics JSON
    s3_analytics_key = build_s3_analytics_key(date_str, year, month)
    s3_analytics = {}
    try:
        obj = s3.get_object(Bucket=bucket_name, Key=s3_analytics_key)
        s3_analytics_list = json.loads(obj['Body'].read().decode('utf-8'))
        for record in s3_analytics_list:
            s3_analytics[record['call_id']] = record
    except Exception:
        pass

    # Step 2: Download, Transcribe, Analyze each call
    for i, call in enumerate(calls_with_audio, 1):
        call_id = call.get("Id", f"unknown_{i}")
        recording_url = call.get("RecordingUrl", "")
        ext = ".wav" if ".wav" in recording_url.lower() else ".mp3"
        filename = f"{call_id}{ext}"
        file_path = os.path.join(batch_folder, filename)
        transcript_path = os.path.join(batch_folder, f"{filename}_transcript.txt")
        s3_transcript_key = f"{base_prefix}transcripts/year={year}/month={month}/{call_id}_transcript.txt"

        progress_placeholder.progress(i / total, text=f"Processing {i}/{total}: {call_id}...")

        # 1. AUDIO DOWNLOAD (Only if missing locally)
        if not os.path.exists(file_path) or os.path.getsize(file_path) < 1000:
            download_audio(recording_url, file_path)

        # 2. TRANSCRIPT FETCH / GENERATE
        transcript = None
        if os.path.exists(transcript_path):
            with open(transcript_path, "r", encoding="utf-8") as f:
                transcript = f.read().strip()
            if not transcript or transcript.startswith("Error") or transcript.startswith("ElevenLabs"):
                transcript = None

        if not transcript:
            # Check S3 for Transcript
            try:
                obj = s3.get_object(Bucket=bucket_name, Key=s3_transcript_key)
                transcript = obj['Body'].read().decode('utf-8')
                with open(transcript_path, "w", encoding="utf-8") as f:
                    f.write(transcript)
            except Exception:
                pass

        if not transcript:
            # Fallback to ElevenLabs
            transcript = transcribe_audio(file_path)
            if transcript:
                with open(transcript_path, "w", encoding="utf-8") as f:
                    f.write(transcript)
                # Upload to S3 immediately
                if transcript != "API credits over":
                    try:
                        s3.put_object(Bucket=bucket_name, Key=s3_transcript_key, Body=transcript.encode('utf-8'))
                    except Exception:
                        pass

        if not transcript:
            continue

        # 3. AI ANALYSIS FETCH / GENERATE
        analysis = None
        
        # Check S3 JSON pre-fetch
        if call_id in s3_analytics:
            analysis = s3_analytics[call_id]
        
        # Check local cache
        if not analysis:
            analysis_path = os.path.join(batch_folder, f"{filename}_analysis.json")
            if os.path.exists(analysis_path):
                try:
                    with open(analysis_path, "r", encoding="utf-8") as f:
                        analysis = json.load(f)
                except Exception:
                    analysis = None

        # Fallback to DeepSeek
        if not analysis:
            caller_info = f"From: {call.get('From', 'Unknown')} → To: {call.get('To', 'Unknown')}"
            analysis, error = analyze_call(transcript, caller_info, deepseek_api_key)
            if analysis:
                save_analysis(batch_folder, filename, analysis)

        if analysis:
            record = {
                "filename": filename,
                "call_id": call_id,
                "date": call.get('CreatedAt', ''),
                "duration": call.get('Duration', 0),
                "from_phone": call.get('From', 'Unknown'),
                "to_phone": call.get('To', 'Unknown'),
                "agent_phone": call.get('To', 'Unknown'),
                "customer_phone": call.get('From', 'Unknown'),
                "recording_url": recording_url,
            }
            record.update(analysis)
            analytics_list.append(record)

    if not analytics_list:
        return False, "No calls could be analyzed (transcription or analysis failed)."

    # Step 3: Save locally, upload to S3, and upsert to PostgreSQL
    save_daily_analytics(batch_folder, analytics_list)
    upload_daily_analytics_to_s3(s3, bucket_name, base_prefix, date_str, year, month, analytics_list)

    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
    try:
        from db_manager import init_db, upsert_analytics_to_postgres
        init_db()
        success, err = upsert_analytics_to_postgres(date_str, analytics_list)
        if not success:
            st.warning(f"Database upsert failed: {err}")
    except ImportError:
        st.warning("db_manager.py not found in parent directory. Skipping database save.")

    return True, f"Successfully analyzed {len(analytics_list)}/{total} calls."


# ──────────────────────────────────────────────
# Page UI
# ──────────────────────────────────────────────
st.title("⚙️ CallerDesk Data Pipeline")
st.markdown("Select a date range to check data availability, fetch missing call data from CallerDesk, or generate AI Intelligence.")

st.header("📅 Select Date Range")
col1, col2 = st.columns(2)
with col1:
    start_date = st.date_input("Start Date")
with col2:
    end_date = st.date_input("End Date")

if start_date > end_date:
    st.error("Start date must be before end date.")
    st.stop()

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

    total_days = len(results)
    days_with_meta = sum(1 for r in results if r["has_metadata"])
    days_with_intel = sum(1 for r in results if r["has_intelligence"])
    days_missing_meta = total_days - days_with_meta
    days_missing_intel = days_with_meta - days_with_intel

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Days", total_days)
    c2.metric("Call Data ✅", days_with_meta)
    c3.metric("Data Missing ❌", days_missing_meta)
    c4.metric("AI Intelligence ✅", days_with_intel)

    st.divider()

    # Build table
    table_data = []
    for r in results:
        meta_status = "✅ Present" if r["has_metadata"] else "❌ Missing"
        intel_status = "✅ Present" if r["has_intelligence"] else ("⏳ Not Generated" if r["has_metadata"] else "—")
        action = ""
        if not r["has_metadata"]:
            action = "🔽 Fetch Needed"
        elif not r["has_intelligence"]:
            action = "🧠 Generate AI"
        else:
            action = "✅ Complete"

        table_data.append({
            "Date": r["date"],
            "Call Data": meta_status,
            "AI Intelligence": intel_status,
            "Action Required": action,
        })

    st.dataframe(pd.DataFrame(table_data), use_container_width=True, hide_index=True)

    st.divider()

    # ──────────────────────────────────────────
    # Action Buttons
    # ──────────────────────────────────────────
    missing_meta_dates = [r for r in results if not r["has_metadata"]]
    missing_intel_dates = [r for r in results if r["has_metadata"] and not r["has_intelligence"]]

    # --- Fetch Missing Call Data ---
    if missing_meta_dates:
        st.subheader(f"🔽 Fetch Missing Call Data ({len(missing_meta_dates)} days)")
        st.caption("This will call the CallerDesk API directly to download call records and upload them to S3.")

        if not callerdesk_api_key:
            st.error("❌ CallerDesk API key not configured in secrets.toml. Add `callerdesk_api_key` to proceed.")
        else:
            if st.button("🔽 Fetch All Missing Call Data", type="primary", use_container_width=True):
                progress = st.progress(0, text="Starting fetch...")
                total = len(missing_meta_dates)

                for i, day in enumerate(missing_meta_dates, 1):
                    progress.progress(i / total, text=f"Fetching {day['date']} ({i}/{total})...")
                    fetch_progress = st.empty()

                    # Call CallerDesk API directly
                    calls, error = fetch_calls_from_callerdesk(
                        day["date"], day["date"], fetch_progress
                    )

                    if error:
                        st.error(f"❌ {day['date']}: {error}")
                        fetch_progress.empty()
                        continue

                    if not calls:
                        st.warning(f"⚠️ {day['date']}: No calls returned by CallerDesk API.")
                        fetch_progress.empty()
                        continue

                    # Count calls with recordings
                    calls_with_recording = len([c for c in calls if c.get("RecordingUrl")])

                    # Upload metadata to S3
                    fetch_progress.info(f"📤 Uploading {len(calls)} call records to S3...")
                    success, result = upload_metadata_to_s3(calls, day["date"], day["year"], day["month"])

                    if success:
                        st.success(
                            f"✅ {day['date']}: Fetched {len(calls)} calls "
                            f"({calls_with_recording} with recordings) → S3"
                        )
                    else:
                        st.error(f"❌ {day['date']}: S3 upload failed: {result}")

                    fetch_progress.empty()

                progress.progress(1.0, text="Fetch complete!")
                st.info("Re-click '🔍 Check Data Availability' to refresh the status.")
                if "scan_results" in st.session_state:
                    del st.session_state["scan_results"]

    # --- Generate AI Intelligence ---
    if missing_intel_dates:
        st.subheader(f"🧠 Generate AI Intelligence ({len(missing_intel_dates)} days)")
        st.caption("Call data exists for these dates but AI Intelligence has not been generated yet. Click below to download audio, transcribe, and analyze all calls.")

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
    if not missing_meta_dates and not missing_intel_dates:
        st.success("🎉 All data is complete! Call data and AI Intelligence are present for every day in the selected range.")
        st.markdown("Head over to the **📊 Analytics** tab to view the intelligence dashboard.")
    
    st.divider()

    # --- Force Re-Sync / Resume ---
    completed_dates = [r for r in results if r["has_metadata"] and r["has_intelligence"]]
    if completed_dates:
        st.subheader("🔄 Force Re-Sync / Resume Partial Runs")
        st.caption("If more calls came in later in the day, or a previous run failed halfway, you can re-run the pipeline. It will seamlessly fetch the new calls and only analyze the missing ones.")
        
        if st.button("🔄 Fetch New Calls & Resume AI", type="secondary", use_container_width=True):
            if not callerdesk_api_key:
                st.error("❌ CallerDesk API key not configured in secrets.toml.")
            else:
                progress = st.progress(0, text="Starting re-sync...")
                total = len(completed_dates)

                for i, day in enumerate(completed_dates, 1):
                    progress.progress((i - 0.5) / total, text=f"Fetching {day['date']} ({i}/{total})...")
                    day_progress = st.empty()

                    # 1. Fetch new metadata
                    calls, error = fetch_calls_from_callerdesk(day["date"], day["date"], day_progress)
                    if error:
                        st.error(f"❌ {day['date']} Fetch Error: {error}")
                        day_progress.empty()
                        continue
                    
                    if calls:
                        upload_metadata_to_s3(calls, day["date"], day["year"], day["month"])
                    
                    # 2. Generate/Resume AI Intelligence
                    progress.progress(i / total, text=f"Analyzing {day['date']} ({i}/{total})...")
                    success, message = generate_intelligence_for_date(
                        day["date"], day["year"], day["month"], day_progress
                    )
                    
                    if success:
                        st.success(f"✅ {day['date']}: Re-synced successfully. {message}")
                    else:
                        st.warning(f"⚠️ {day['date']}: {message}")
                        
                    day_progress.empty()

                progress.progress(1.0, text="Re-sync complete!")
                st.balloons()
