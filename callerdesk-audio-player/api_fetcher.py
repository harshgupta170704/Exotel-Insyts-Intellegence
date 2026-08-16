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
LOCAL_CACHE_DIR = os.environ.get("RECORDING_CACHE_DIR", os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "cache")))
CALLERDESK_API_URL = "https://app.callerdesk.io/api/call_list_v2"

# ──────────────────────────────────────────────
# AWS & Secrets Setup
# ──────────────────────────────────────────────
try:
    aws_secrets = st.secrets["aws"]
    bucket_name = aws_secrets["bucket_name"]
    base_prefix = aws_secrets.get("prefix", "CallerDesk/")
    if not base_prefix.endswith('/'): base_prefix += '/'
    
    callerdesk_prefix = base_prefix
    exotel_prefix = aws_secrets.get("exotel_prefix", "exotel-processed/")
    if not exotel_prefix.endswith('/'): exotel_prefix += '/'
    
    # We'll default base_prefix to callerdesk for backward compatibility in some funcs
    base_prefix = callerdesk_prefix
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
                status_str = str(api_call.get("callstatus", "")).upper()
                if status_str not in ["ANSWER", "COMPLETED", "SUCCESS"]:
                    continue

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


def check_s3_prefix_exists(prefix_key):
    try:
        response = s3.list_objects_v2(Bucket=bucket_name, Prefix=prefix_key, MaxKeys=1)
        return 'Contents' in response and len(response['Contents']) > 0
    except Exception:
        return False

def check_postgres_has_data(date_str):
    try:
        import sys, os
        parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if parent_dir not in sys.path:
            sys.path.insert(0, parent_dir)
        from db_manager import get_db_connection
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM exotel_call_analytics WHERE date_str = %s", (date_str,))
        count = cur.fetchone()[0]
        cur.close()
        conn.close()
        return count > 0
    except Exception:
        return False


def generate_presigned_url(s3_key):
    try:
        return s3.generate_presigned_url('get_object', Params={'Bucket': bucket_name, 'Key': s3_key}, ExpiresIn=3600)
    except Exception:
        return None

def scan_date_range(start_date, end_date):
    """
    Scan each day in the range and return a list of dicts:
    [{"date": "2026-06-01", "year": "2026", "month": "06",
      "has_metadata": True/False, "has_intelligence": True/False}]
    """
    results = []
    current = start_date
    end = end_date

    while current <= end:
        date_str = current.strftime("%Y-%m-%d")
        year = current.strftime("%Y")
        month = current.strftime("%m")

        # We will check CallerDesk first, then the Exotel prefixes
        has_metadata = False
        has_intelligence = False
        has_zip = False
        has_intelligence_s3 = False
        zip_url = None
        analytics_url = None
        used_prefix = None

        # 1. Check CallerDesk format
        cd_prefix = "CallerDesk/"
        cd_meta_key = f"{cd_prefix}metadata/year={year}/month={month}/{date_str}_to_{date_str}_calls.json"
        cd_zip_key = f"{cd_prefix}archives/year={year}/month={month}/{date_str}.zip"
        cd_analytics_key = f"{cd_prefix}analytics/year={year}/month={month}/{date_str}_call_analytics.json"
        
        is_cd_zip = check_s3_exists(cd_zip_key)
        is_cd_intel = check_s3_exists(cd_analytics_key)
        is_cd_meta = check_s3_exists(cd_meta_key) or is_cd_zip or is_cd_intel

        if is_cd_meta:
            used_prefix = cd_prefix
            has_metadata = True
            has_zip = is_cd_zip
            if has_zip:
                zip_url = generate_presigned_url(cd_zip_key)
            has_intelligence_s3 = is_cd_intel
            has_intelligence = has_intelligence_s3
            if has_intelligence_s3:
                analytics_url = generate_presigned_url(cd_analytics_key)

        # 2. Check Exotel formats if not found in CallerDesk
        if not has_metadata:
            for ex_prefix in ["exotel-processed/", "Exotel/"]:
                # Exotel zip archive
                ex_zip_key = f"{ex_prefix}archives/year={year}/month={month}/{date_str}.zip"
                is_zip_exist = check_s3_exists(ex_zip_key)
                
                # Exotel loose MP3s
                loose_mp3_prefix = f"{ex_prefix}year={year}/month={month}/{date_str}"
                has_loose_mp3s = check_s3_prefix_exists(loose_mp3_prefix)
                
                # Exotel Analytics (check both suffixes)
                ex_analytics_key_1 = f"{ex_prefix}analytics/year={year}/month={month}/{date_str}_call_analytics.json"
                ex_analytics_key_2 = f"{ex_prefix}analytics/year={year}/month={month}/{date_str}_analytics.json"
                
                is_intel_1 = check_s3_exists(ex_analytics_key_1)
                is_intel_2 = check_s3_exists(ex_analytics_key_2)
                is_intel_s3 = is_intel_1 or is_intel_2
                ex_analytics_key = ex_analytics_key_1 if is_intel_1 else ex_analytics_key_2
                
                is_intel_db = check_postgres_has_data(date_str)
                is_intel = is_intel_s3 or is_intel_db
                
                is_meta = is_zip_exist or has_loose_mp3s or is_intel
                
                if is_meta:
                    used_prefix = ex_prefix
                    has_metadata = True
                    has_zip = is_zip_exist
                    if has_zip:
                        zip_url = generate_presigned_url(ex_zip_key)
                    has_intelligence_s3 = is_intel_s3
                    has_intelligence = is_intel
                    if has_intelligence_s3:
                        analytics_url = generate_presigned_url(ex_analytics_key)
                    break # Found data in this prefix, stop checking others

        results.append({
            "date": date_str,
            "year": year,
            "month": month,
            "has_metadata": has_metadata,
            "has_intelligence": has_intelligence,
            "has_zip": has_zip,
            "has_intelligence_s3": has_intelligence_s3,
            "zip_url": zip_url,
            "analytics_url": analytics_url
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
    prefix = exotel_prefix if date_str <= "2026-07-01" else callerdesk_prefix
    meta_key = f"{prefix}metadata/year={year}/month={month}/{date_str}_to_{date_str}_calls.json"
    batch_folder = os.path.join(LOCAL_CACHE_DIR, date_str)
    metadata_path = os.path.join(batch_folder, "metadata.json")

    # Step 1: Download metadata from Postgres
    progress_placeholder.info(f"📥 Loading metadata for {date_str} from Database...")
    try:
        import sys, os
        parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if parent_dir not in sys.path:
            sys.path.insert(0, parent_dir)
        from db_manager import get_db_connection
        
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT data FROM raw_call_metadata WHERE date_str = %s;", (date_str,))
        rows = cur.fetchall()
        cur.close()
        conn.close()
        
        raw_calls = [r[0] for r in rows]
        
        # Filter calls immediately: only answered calls with recording URLs
        calls = [
            c for c in raw_calls
            if c.get("RecordingUrl") and str(c.get("Status", "")).upper() in ["ANSWER", "COMPLETED"]
        ]
        
        os.makedirs(batch_folder, exist_ok=True)
        with open(metadata_path, "w", encoding="utf-8") as f:
            json.dump(calls, f, indent=2, ensure_ascii=False)
    except Exception as e:
        return False, f"Failed to download metadata from DB: {e}"

    if not calls:
        return False, "No answered calls with recording URLs found."

    calls_with_audio = calls
    total = len(calls_with_audio)
    analytics_list = []

    import zipfile
    zip_buffer = io.BytesIO()
    zip_file = zipfile.ZipFile(zip_buffer, "a", zipfile.ZIP_DEFLATED, False)
    zip_file.writestr("metadata.json", json.dumps(calls_with_audio, indent=2, ensure_ascii=False))

    # Pre-fetch S3 Analytics JSON
    s3_analytics_key = f"{prefix}analytics/year={year}/month={month}/{date_str}_call_analytics.json"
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
        s3_transcript_key = f"{prefix}transcripts/year={year}/month={month}/{call_id}_transcript.txt"

        progress_placeholder.progress(i / total, text=f"Processing {i}/{total}: {call_id}...")

        # 1. AUDIO DOWNLOAD (Only if missing locally)
        if not os.path.exists(file_path) or os.path.getsize(file_path) < 1000:
            download_audio(recording_url, file_path)

        # Add to ZIP if audio exists
        if os.path.exists(file_path):
            with open(file_path, "rb") as f:
                zip_file.writestr(filename, f.read())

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
            if transcript and not transcript.startswith("Error") and not transcript.startswith("Request failed") and not transcript.startswith("ElevenLabs") and transcript != "API credits over":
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

        # Check Postgres
        if not analysis:
            try:
                import sys
                parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                if parent_dir not in sys.path:
                    sys.path.insert(0, parent_dir)
                from db_manager import check_call_exists
                existing_data = check_call_exists(filename)
                if existing_data:
                    analysis = existing_data
            except Exception:
                pass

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
    upload_daily_analytics_to_s3(s3, bucket_name, prefix, date_str, year, month, analytics_list)

    # Upload ZIP to S3
    zip_file.close()
    zip_buffer.seek(0)
    zip_key = f"{prefix}archives/year={year}/month={month}/{date_str}.zip"
    try:
        s3.put_object(Bucket=bucket_name, Key=zip_key, Body=zip_buffer.getvalue(), ContentType="application/zip")
    except Exception as e:
        pass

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
        elif not r.get("has_zip") or not r.get("has_intelligence_s3"):
            action = "🔄 Rebuild S3 ZIP"
        else:
            action = "✅ Complete"

        table_data.append({
            "Date": r["date"],
            "Call Data": meta_status,
            "AI Intelligence": intel_status,
            "Action Required": action,
            "Download ZIP": r.get("zip_url"),
            "Download JSON": r.get("analytics_url")
        })

    st.dataframe(pd.DataFrame(table_data), use_container_width=True, hide_index=True, column_config={
        "Download ZIP": st.column_config.LinkColumn("Download ZIP", display_text="Download ZIP"),
        "Download JSON": st.column_config.LinkColumn("Download JSON", display_text="Download JSON")
    })

    st.divider()

    # ──────────────────────────────────────────
    # Action Buttons
    # ──────────────────────────────────────────
    force_fetch = st.checkbox("⚠️ Force Re-download (Overwrite existing data in S3 for the selected dates)")
    
    if force_fetch:
        missing_meta_dates = results
        missing_intel_dates = results
    else:
        missing_meta_dates = [r for r in results if not r["has_metadata"]]
        missing_intel_dates = [r for r in results if r["has_metadata"] and not r["has_intelligence"]]

    # --- Separate Exotel and CallerDesk ---
    missing_callerdesk_meta = [d for d in missing_meta_dates if d["date"] > "2026-07-01"]
    missing_exotel_meta = [d for d in missing_meta_dates if d["date"] <= "2026-07-01"]
    
    missing_callerdesk_intel = [d for d in missing_intel_dates if d["date"] > "2026-07-01"]
    missing_exotel_intel = [d for d in missing_intel_dates if d["date"] <= "2026-07-01"]

    # --- Fetch Missing Exotel Data ---
    if missing_exotel_meta:
        st.subheader(f"🔽 Fetch Missing Exotel Data ({len(missing_exotel_meta)} days)")
        st.caption("This will connect directly to the legacy Exotel API to download call records, download the raw MP3 recordings, and package them to S3.")
        
        if st.button("🔽 Fetch Exotel Data", type="primary", use_container_width=True, key="btn_exotel"):
            progress = st.progress(0, text="Starting Exotel fetch...")
            total = len(missing_exotel_meta)
            
            import toml
            exotel_key = st.secrets.get("exotel", {}).get("api_key", "")
            exotel_token = st.secrets.get("exotel", {}).get("api_token", "")
            exotel_sid = st.secrets.get("exotel", {}).get("account_sid", "")
            
            import urllib.parse, time, io, zipfile
            from collections import defaultdict
            session = requests.Session()
            session.auth = (exotel_key, exotel_token)
            
            for i, day in enumerate(missing_exotel_meta, 1):
                progress.progress(i / total, text=f"Fetching Exotel {day['date']} ({i}/{total})...")
                fetch_progress = st.empty()
                fetch_progress.info("Querying Exotel API...")
                
                date_filter = urllib.parse.quote(f"gte:{day['date']} 00:00:00;lte:{day['date']} 23:59:59").replace("%20", "+")
                url = f"https://api.exotel.com/v1/Accounts/{exotel_sid}/Calls.json?DateCreated={date_filter}&PageSize=100"
                
                calls = []
                error_msg = None
                while url:
                    try:
                        resp = session.get(url, timeout=30)
                        data = resp.json()
                        if resp.status_code != 200: 
                            if "RestException" in data and isinstance(data["RestException"], list):
                                error_msg = data["RestException"][0].get("Description", "Unknown API error")
                            break
                        
                        page_calls = data.get("Calls", [])
                        if not page_calls: break
                        calls.extend(page_calls)
                        
                        next_page = data.get("Metadata", {}).get("NextPageUri")
                        if not next_page: break
                        
                        parsed = urllib.parse.urlparse(next_page)
                        q_params = urllib.parse.parse_qs(parsed.query)
                        if "After" in q_params:
                            after_enc = urllib.parse.quote(q_params["After"][0])
                            url = f"https://api.exotel.com/v1/Accounts/{exotel_sid}/Calls.json?DateCreated={date_filter}&PageSize=100&After={after_enc}"
                        else:
                            break
                    except Exception as e:
                        error_msg = str(e)
                        break
                        
                if not calls:
                    if error_msg:
                        st.warning(f"⚠️ {day['date']}: Exotel API Error: {error_msg}")
                    else:
                        st.warning(f"⚠️ {day['date']}: No calls returned by Exotel API.")
                    fetch_progress.empty()
                    continue
                    
                fetch_progress.info(f"Downloading audio for {len(calls)} calls...")
                zip_buffer = io.BytesIO()
                csv_content = "CallSid,Filename,Duration,From,To,DateCreated,Status\\n"
                
                success_audio = 0
                with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
                    for idx, c in enumerate(calls, 1):
                        sid = c.get("Sid", "unknown")
                        dur = c.get("Duration", 0)
                        from_num = c.get("From", "")
                        to_num = c.get("To", "")
                        date_c = c.get("DateCreated", "")
                        
                        status_str = str(c.get("Status", "")).lower()
                        if status_str not in ["completed", "answered", "answer", "success"]:
                            continue
                            
                        audio_bytes = None
                        try:
                            c_resp = session.get(f"https://api.exotel.com/v1/Accounts/{exotel_sid}/Calls/{sid}.json", timeout=10)
                            if c_resp.status_code == 200:
                                rec_url = c_resp.json().get("Call", {}).get("RecordingUrl")
                                if rec_url:
                                    r_resp = session.get(rec_url, timeout=30)
                                    if r_resp.status_code == 200 and len(r_resp.content) > 1000:
                                        audio_bytes = r_resp.content
                        except:
                            pass
                            
                        if audio_bytes:
                            fname = f"{sid}.mp3"
                            zf.writestr(fname, audio_bytes)
                            csv_content += f"{sid},{fname},{dur},{from_num},{to_num},{date_c},completed\\n"
                            success_audio += 1
                        else:
                            csv_content += f"{sid},,{dur},{from_num},{to_num},{date_c},failed\\n"
                            
                    zf.writestr("metadata.csv", csv_content)
                    
                zip_buffer.seek(0)
                zip_key = f"{base_prefix}archives/year={day['year']}/month={day['month']}/{day['date']}.zip"
                
                fetch_progress.info(f"Uploading to S3...")
                try:
                    s3.upload_fileobj(zip_buffer, bucket_name, zip_key)
                    
                    # Ensure status logic matches the recording presence
                    for c in calls:
                        # For Exotel, we checked audio_bytes inside the loop, 
                        # but we can rely on if we successfully fetched RecordingUrl or just use the logic
                        # Since we don't have the audio_bytes here easily, we'll map status based on what Exotel returned in API
                        # The db_manager will enforce "COMPLETED" if RecordingUrl is present.
                        pass
                        
                    try:
                        import sys, os
                        parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                        if parent_dir not in sys.path:
                            sys.path.insert(0, parent_dir)
                        from db_manager import upsert_raw_metadata
                        
                        pg_success, pg_msg = upsert_raw_metadata(day["date"], calls)
                        if not pg_success:
                            st.warning(f"⚠️ {day['date']}: S3 OK, but Postgres insert failed: {pg_msg}")
                        else:
                            st.success(f"✅ {day['date']}: Downloaded and zipped {success_audio}/{len(calls)} recordings to S3 & Postgres.")
                    except Exception as e:
                        st.warning(f"⚠️ {day['date']}: S3 OK, but DB Error: {e}")
                        
                except Exception as e:
                    st.error(f"❌ {day['date']}: S3 upload failed: {e}")
                    
                fetch_progress.empty()
                
            progress.progress(1.0, text="Exotel fetch complete!")
            st.info("Re-click '🔍 Check Data Availability' to refresh the status.")
            if "scan_results" in st.session_state:
                del st.session_state["scan_results"]

    if missing_exotel_intel:
        st.warning(f"⚠️ AI Generation for Exotel dates ({len(missing_exotel_intel)} days) is not supported via this UI yet. Please run `download_and_analyze.py` via the command line.")

    # --- Fetch Missing Call Data ---
    if missing_callerdesk_meta:
        st.subheader(f"🔽 Fetch Missing Call Data ({len(missing_callerdesk_meta)} days)")
        st.caption("This will call the CallerDesk API directly to download call records and upload them to S3.")

        if not callerdesk_api_key:
            st.error("❌ CallerDesk API key not configured in secrets.toml. Add `callerdesk_api_key` to proceed.")
        else:
            if st.button("🔽 Fetch All Missing Call Data", type="primary", use_container_width=True):
                progress = st.progress(0, text="Starting fetch...")
                total = len(missing_callerdesk_meta)

                for i, day in enumerate(missing_callerdesk_meta, 1):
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
                        # Insert into Postgres for Dashboard
                        try:
                            import sys, os
                            parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                            if parent_dir not in sys.path:
                                sys.path.insert(0, parent_dir)
                            from db_manager import upsert_raw_metadata
                            
                            pg_success, pg_msg = upsert_raw_metadata(day["date"], calls)
                            if not pg_success:
                                st.warning(f"⚠️ {day['date']}: S3 OK, but Postgres insert failed: {pg_msg}")
                            else:
                                st.success(
                                    f"✅ {day['date']}: Fetched {len(calls)} calls "
                                    f"({calls_with_recording} with recordings) → S3 & Postgres"
                                )
                        except Exception as e:
                            st.warning(f"⚠️ {day['date']}: S3 OK, but DB Error: {e}")
                    else:
                        st.error(f"❌ {day['date']}: S3 upload failed: {result}")

                    fetch_progress.empty()

                progress.progress(1.0, text="Fetch complete!")
                st.info("Re-click '🔍 Check Data Availability' to refresh the status.")
                if "scan_results" in st.session_state:
                    del st.session_state["scan_results"]

    # --- Generate AI Intelligence ---
    missing_intel_all = missing_callerdesk_intel + missing_exotel_intel
    
    if missing_intel_all:
        st.subheader(f"🧠 Generate AI Intelligence ({len(missing_intel_all)} days)")
        st.caption("Call data exists for these dates but AI Intelligence has not been generated yet. Click below to download audio, transcribe, and analyze all calls.")

        if st.button("🧠 Generate AI Intelligence for All", type="primary", use_container_width=True):
            total = len(missing_intel_all)
            overall_progress = st.progress(0, text="Starting AI analysis...")

            for i, day in enumerate(missing_intel_all, 1):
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

    # --- Rebuild Missing S3 Data ---
    rebuild_dates = [r for r in results if r["has_intelligence"] and (not r.get("has_zip") or not r.get("has_intelligence_s3"))]
    if rebuild_dates:
        st.subheader(f"🔄 Rebuild S3 Zips ({len(rebuild_dates)} days)")
        st.caption("Data is safely in Postgres, but missing from S3 (ZIPs or JSON). Click below to rebuild them to S3.")

        if st.button("🔄 Rebuild S3 Data for All", type="primary", use_container_width=True):
            total = len(rebuild_dates)
            overall_progress = st.progress(0, text="Starting rebuild...")

            for i, day in enumerate(rebuild_dates, 1):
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

            overall_progress.progress(1.0, text="S3 Rebuild complete!")
            st.info("Re-click '🔍 Check Data Availability' to refresh the status.")
            if "scan_results" in st.session_state:
                del st.session_state["scan_results"]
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
                        st.warning(f"⚠️ {day['date']}: AI Gen Failed. {message}")
                        
                    day_progress.empty()

                progress.progress(1.0, text="Re-sync complete!")

    st.divider()
    st.subheader("⚠️ Force Re-Fetch Entire Range")
    st.caption("WARNING: This will forcefully re-download all audio and metadata directly from Exotel/CallerDesk for every day in your selected date range and overwrite existing S3 ZIPs and database records.")
    
    if st.button("🚨 Force Fetch Selected Range", type="primary", use_container_width=True):
        total = len(results)
        progress = st.progress(0, text="Starting Force Fetch...")
        
        for i, day in enumerate(results, 1):
            date_str = day["date"]
            progress.progress((i - 1) / total, text=f"Force fetching {date_str} ({i}/{total})...")
            
            try:
                import sys, os
                parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                if parent_dir not in sys.path:
                    sys.path.insert(0, parent_dir)
                from download_and_analyze import process_and_analyze
                
                # By passing force_rewrite=True, we bypass checks and overwrite everything
                process_and_analyze(date_str, date_str, local_json_file=None, force_rewrite=True)
                st.success(f"✅ {date_str}: Force fetch completed.")
            except Exception as e:
                st.error(f"❌ {date_str}: Error during force fetch: {e}")
                
        progress.progress(1.0, text="Force Fetch Complete!")
        st.info("Re-click '🔍 Check Data Availability' to refresh the status.")

    st.divider()
    st.subheader("🐘 Bulk Load Historical Data to Postgres (Jan - August)")
    st.caption("Use this to fast-load all existing S3 JSON/ZIP metadata directly into the new unified Postgres `raw_call_metadata` table. Uses 20 threads for maximum speed.")
    
    if st.button("🚀 Start Bulk Postgres Load", type="primary", use_container_width=True):
        st.info("Starting multithreaded bulk load (Jan 1st - Aug 10th)...")
        
        import io, csv, zipfile
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from datetime import timedelta
        try:
            import sys, os
            parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            if parent_dir not in sys.path:
                sys.path.insert(0, parent_dir)
            from db_manager import get_db_connection
            import psycopg2.extras
            
            # Setup dates
            start_d = datetime(2026, 1, 1)
            end_d = datetime.now()
            dates = []
            curr = start_d
            while curr <= end_d:
                dates.append(curr)
                curr += timedelta(days=1)
                
            def process_date(date_obj):
                s3 = boto3.client('s3', region_name='ap-south-1')
                date_str = date_obj.strftime("%Y-%m-%d")
                year = date_obj.strftime("%Y")
                month = date_obj.strftime("%m")
                calls = []
                
                if date_obj < datetime(2026, 7, 1):
                    # Exotel
                    for prefix in ["Exotel/", "exotel-processed/"]:
                        zip_key = f"{prefix}archives/year={year}/month={month}/{date_str}.zip"
                        try:
                            response = s3.get_object(Bucket=bucket_name, Key=zip_key)
                            with zipfile.ZipFile(io.BytesIO(response['Body'].read())) as zf:
                                if "metadata.csv" in zf.namelist():
                                    csv_str = zf.read("metadata.csv").decode('utf-8')
                                    reader = csv.DictReader(io.StringIO(csv_str))
                                    for row in reader:
                                        calls.append({
                                            "Id": row.get("CallSid", ""),
                                            "From": row.get("From", ""),
                                            "To": row.get("To", ""),
                                            "Duration": row.get("Duration", 0),
                                            "DateCreated": row.get("DateCreated", ""),
                                            "RecordingUrl": row.get("RecordingUrl", ""),
                                            "Filename": row.get("Filename", ""),
                                            "Status": row.get("Status", "")
                                        })
                                    return date_str, calls
                        except Exception:
                            continue
                        
                        json_key = f"{prefix}metadata/year={year}/month={month}/{date_str}_to_{date_str}_calls.json"
                        try:
                            response = s3.get_object(Bucket=bucket_name, Key=json_key)
                            calls = json.loads(response['Body'].read().decode('utf-8'))
                            return date_str, calls
                        except Exception:
                            continue
                else:
                    # Callerdesk
                    json_key = f"CallerDesk/metadata/year={year}/month={month}/{date_str}_to_{date_str}_calls.json"
                    try:
                        response = s3.get_object(Bucket=bucket_name, Key=json_key)
                        calls = json.loads(response['Body'].read().decode('utf-8'))
                        return date_str, calls
                    except Exception:
                        pass
                        
                return date_str, calls
                
            prog = st.progress(0, text="Fetching from S3...")
            all_records = []
            
            with ThreadPoolExecutor(max_workers=20) as executor:
                futures = {executor.submit(process_date, d): d for d in dates}
                completed = 0
                for future in as_completed(futures):
                    completed += 1
                    prog.progress(completed / len(dates), text=f"Fetching S3... ({completed}/{len(dates)})")
                    try:
                        d_str, day_calls = future.result()
                        if day_calls:
                            for record in day_calls:
                                call_id = record.get("Sid") or record.get("Id")
                                if not call_id: continue
                                
                                # Enforce status logic based on audio presence
                                recording_url = record.get("RecordingUrl") or record.get("file") or ""
                                filename = record.get("Filename", "")
                                rec_status = record.get("Status", "").lower()
                                
                                if (recording_url and str(recording_url).strip() and str(recording_url).strip() != "None") or filename or (rec_status == "success"):
                                    status = "COMPLETED"
                                else:
                                    status = "MISSED"
                                record["Status"] = status
                                
                                try: dur = int(record.get("Duration", 0))
                                except: dur = 0
                                
                                all_records.append((
                                    call_id, d_str, record.get("From", ""), record.get("To", ""),
                                    dur, status, json.dumps(record)
                                ))
                    except Exception:
                        pass
                        
            st.success(f"Fetched {len(all_records)} total records from S3.")
            
            if all_records:
                st.info("Connecting to remote Postgres and truncating old data...")
                conn = get_db_connection()
                cur = conn.cursor()
                cur.execute("TRUNCATE TABLE raw_call_metadata;")
                
                st.info("Executing bulk insert to Postgres...")
                query = "INSERT INTO raw_call_metadata (call_id, date_str, from_num, to_num, duration, status, data) VALUES %s ON CONFLICT (call_id) DO NOTHING;"
                psycopg2.extras.execute_values(cur, query, all_records, page_size=5000)
                
                conn.commit()
                cur.close()
                conn.close()
                st.success("✅ Postgres bulk load completely finished!")
                st.balloons()
            else:
                st.warning("No records found to insert.")
                
        except Exception as e:
            st.error(f"Bulk load error: {e}")
