import os
import json
import requests
import io
from datetime import datetime
import boto3
import argparse
import io
import csv
import zipfile
import toml
from db_manager import upsert_analytics_to_postgres, init_db, check_call_exists, upsert_raw_metadata
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'callerdesk-audio-player'))
from call_analyzer import map_to_exotel
from semantic_mapper import semantically_map_product
import time

# Parse secrets.toml instead of .env
secrets_path = os.path.join(os.path.dirname(__file__), "callerdesk-audio-player", ".streamlit", "secrets.toml")
secrets = {}
if os.path.exists(secrets_path):
    with open(secrets_path, "r") as f:
        secrets = toml.load(f)

ELEVENLABS_API_KEY = secrets.get("elevenlabs_api_key", os.getenv("ELEVENLABS_API_KEY"))
DEEPSEEK_API_KEY = secrets.get("deepseek_api_key", os.getenv("DEEPSEEK_API_KEY"))

aws_secrets = secrets.get("aws", {})
S3_BUCKET_NAME = aws_secrets.get("bucket_name", os.getenv("S3_BUCKET_NAME", "bsc-file-automation"))
S3_PREFIX = aws_secrets.get("prefix", os.getenv("S3_PREFIX", "CallerDesk/"))

def get_s3_client():
    return boto3.client(
        's3',
        aws_access_key_id=aws_secrets.get("access_key_id", os.getenv("AWS_ACCESS_KEY_ID")),
        aws_secret_access_key=aws_secrets.get("secret_access_key", os.getenv("AWS_SECRET_ACCESS_KEY")),
        region_name=aws_secrets.get("region", os.getenv("AWS_REGION", "ap-south-1"))
    )



def fetch_metadata_from_s3(start_date: str, end_date: str):
    """
    Reads the JSON metadata file uploaded by the C# Connector.
    Returns (calls_list, actual_prefix)
    """
    s3_client = get_s3_client()
    dt = datetime.strptime(start_date, "%Y-%m-%d")
    year = dt.strftime("%Y")
    month = dt.strftime("%m")
    
    prefixes_to_try = [
        S3_PREFIX if S3_PREFIX.endswith("/") else f"{S3_PREFIX}/",
        "Exotel/",
        "exotel-processed/"
    ]
    
    for prefix in prefixes_to_try:
        s3_key = f"{prefix}metadata/year={year}/month={month}/{start_date}_to_{end_date}_calls.json"
        try:
            print(f"Trying to download metadata from S3: {s3_key}")
            response = s3_client.get_object(Bucket=S3_BUCKET_NAME, Key=s3_key)
            json_content = response['Body'].read().decode('utf-8')
            return json.loads(json_content), prefix, False
        except Exception:
            pass
            
        # If JSON not found, try finding Exotel's zip file with metadata.csv
        zip_key = f"{prefix}archives/year={year}/month={month}/{start_date}.zip"
        try:
            print(f"JSON not found. Trying to find Exotel zip archive: {zip_key}")
            response = s3_client.get_object(Bucket=S3_BUCKET_NAME, Key=zip_key)
            with zipfile.ZipFile(io.BytesIO(response['Body'].read())) as zf:
                if "metadata.csv" in zf.namelist():
                    csv_str = zf.read("metadata.csv").decode('utf-8')
                    reader = csv.DictReader(io.StringIO(csv_str))
                    calls = []
                    for row in reader:
                        # Exotel csv: CallSid,Filename,Duration,From,To,DateCreated,Status
                        # Map to JSON format for callerdesk
                        calls.append({
                            "Id": row.get("CallSid", ""),
                            "From": row.get("From", ""),
                            "To": row.get("To", ""),
                            "Duration": int(row.get("Duration", 0) or 0),
                            "DateCreated": row.get("DateCreated", ""),
                            "Status": "COMPLETED" if row.get("Status", "").lower() == "success" else row.get("Status", ""),
                            "Filename": row.get("Filename", ""),
                            "RecordingUrl": row.get("RecordingUrl", "") or row.get("Filename", "")
                        })
                    print(f"Successfully loaded {len(calls)} calls from metadata.csv inside Exotel Zip!")
                    return calls, prefix, True
        except Exception as e:
            print(f"Exception while parsing Exotel zip {zip_key}: {e}")
            continue
            
    print(f"Failed to fetch metadata from S3. Searched across {prefixes_to_try}.")
    return [], None, False
        

def download_audio(recording_url: str) -> bytes:
    if not recording_url:
        return None
    for _ in range(3):
        try:
            resp = requests.get(recording_url, timeout=30)
            if resp.status_code == 200 and len(resp.content) > 1000:
                return resp.content
        except Exception:
            time.sleep(1)
            continue
    return None

def transcribe_audio(audio_bytes: bytes, filename: str) -> str:
    if not ELEVENLABS_API_KEY:
        print("Warning: No ElevenLabs API Key. Skipping transcription.")
        return ""
    url = "https://api.elevenlabs.io/v1/speech-to-text"
    headers = {"xi-api-key": ELEVENLABS_API_KEY}
    data = {"model_id": "scribe_v2"}
    
    mime_type = "audio/wav" if filename.endswith(".wav") else "audio/mpeg"
    files = {"file": (filename, audio_bytes, mime_type)}
    
    try:
        resp = requests.post(url, headers=headers, data=data, files=files, timeout=60)
        if resp.status_code == 200:
            return resp.json().get("text", "")
        else:
            print(f"ElevenLabs API Error: {resp.status_code} - {resp.text}")
            return ""
    except Exception as e:
        print(f"Error calling ElevenLabs: {e}")
        return ""

def analyze_call_with_deepseek(transcript: str, call: dict) -> dict:
    if not DEEPSEEK_API_KEY or not transcript.strip():
        return {}
        
    url = "https://api.deepseek.com/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}"
    }
    
    context = f"Duration: {call.get('Duration')}s\nFrom: {call.get('From')}\nTo: {call.get('To')}\n\nTranscript:\n{transcript}"
    
    prompt = f"""
    Analyze the following phone call transcript between an agent and a customer.
    Provide your output STRICTLY as a JSON object with these exact fields:

    1. "sentiment": One of "positive", "negative", "neutral"

    2 & 3. "category" and "subcategory": Choose the most appropriate Level 1 category and its corresponding Level 2 subcategory from the following hierarchical list. You MUST pick a valid pair. If a category has no subcategories listed, set "subcategory" to null.

    - "Shipped but Not Delivered" (Valid Subcategories: "Stuck in Transit", "RTO in Transit", "Courier Delay - Delhivery", "Courier Delay - Blitz", "Courier Delay - Ekart", "Courier Delay - Sky Air")
    - "Order related help" (Valid Subcategories: "Stuck in Transit", "RTO in Transit", "Order shipped timely, as...", null)
    - "Product Quality Issue" (Valid Subcategories: "Product Damaged", "Product Defective", "Product Expired", "Skin allergy", "used product received", "Cool mode complaint")
    - "Item Missing" (Valid Subcategories: "Less Quantity")
    - "Warranty Registration" (Valid Subcategories: "Warranty Claim")
    - Other valid categories (subcategory MUST be null): "Order Not Yet Shipped", "Delivery Marked but Not Received", "Wrong Product Received", "Cancellation Request", "Refund Not Received", "Payment Issues", "Coupon Not Working", "Website / App Issue", "Address / Phone Update", "Invoice Required", "Want to buy - FBT SE ha", "Asking for Shipping Fee", "Wants to buy / Need Cc", "Wants to buy Attachme", "Pincode not serviceable", "Consumer Forum Escala", "Requesting for Return", "Snapmint EMI Query", "Order Modification", "Feedback / Suggestions", "Queries", "Marketing", "Inbound Calls", "Others"

    4. "product_mentioned": Map the customer's mentioned product to EXACTLY ONE of the following 11 categories (or "No Product Mentioned" if none fit):
       1. Shaving Products
       2. Beard Care
       3. Trimmers & Grooming Devices
       4. Face Care / Skincare
       5. Bath & Body
       6. Fragrances
       7. Hair Care
       8. Hair Removal
       9. Grooming Kits & Gift Sets
       10. Men's Grooming Combos
       11. Women's Products

    5. "customer_satisfied": true if the customer seemed satisfied at the END of the call, false if not, null if unclear or call was too short

    6. "resolution_given": true if the agent provided a clear resolution/answer/next-step, false if not

    7. "resolution_satisfactory": true if the resolution appeared to satisfy the customer, false if not, null if no resolution was given or unclear

    8. "call_quality": One of "good", "average", "poor"

    9. "brief_summary": A one-line summary of what the call was about (max 100 chars)

    Call Data:
    {context}
    """
    
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": "You are a helpful call center analytics AI. Always return valid JSON."},
            {"role": "user", "content": prompt}
        ],
        "response_format": {"type": "json_object"}
    }
    
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=60)
        if resp.status_code == 200:
            result = resp.json()
            content = result['choices'][0]['message']['content']
            content = content.replace('```json', '').replace('```', '').strip()
            parsed = json.loads(content)
            
            raw_cat = parsed.get("category", "")
            raw_subcat = parsed.get("subcategory", "")
            new_cat, new_subcat = map_to_exotel(raw_cat, raw_subcat)
            parsed["category"] = new_cat
            parsed["subcategory"] = new_subcat
            parsed["product_mentioned"] = semantically_map_product(parsed.get("product_mentioned", ""))
            
            parsed['raw_ai_response'] = content
            return parsed
        else:
            print(f"DeepSeek API Error: {resp.status_code} - {resp.text}")
            return {}
    except Exception as e:
        print(f"Error calling DeepSeek: {e}")
        return {}

def process_and_analyze(start_date: str, end_date: str, local_json_file: str = None, force_rewrite: bool = False):
    init_db()
    
    dt = datetime.strptime(start_date, "%Y-%m-%d")
    year = dt.strftime("%Y")
    month = dt.strftime("%m")
    s3_client = get_s3_client()
    
    if local_json_file and os.path.exists(local_json_file):
        print(f"Loading metadata from local file: {local_json_file}")
        with open(local_json_file, 'r', encoding='utf-8') as f:
            calls = json.load(f)
        prefix = S3_PREFIX if S3_PREFIX.endswith("/") else f"{S3_PREFIX}/"
        fetched_from_zip = False
    else:
        calls, prefix, fetched_from_zip = fetch_metadata_from_s3(start_date, end_date)
    
    if not calls:
        return
        
    print(f"Upserting {len(calls)} raw metadata records to Postgres...")
    success, msg = upsert_raw_metadata(start_date, calls)
    if not success:
        print(f"Warning: Failed to save raw metadata to Postgres: {msg}")
        
    # Filter immediately to only include answered calls with recordings
    calls = [
        c for c in calls
        if c.get("RecordingUrl") and str(c.get("Status", "")).upper() in ["ANSWER", "COMPLETED"]
    ]
        
    print(f"Found {len(calls)} answered calls with recordings in metadata. Starting sync and AI analysis...")
    analytics_list = []
    
    # 1. PRE-FETCH S3 ANALYTICS JSON
    s3_analytics_key = f"{prefix}analytics/year={year}/month={month}/{start_date}_call_analytics.json"
    s3_analytics = {}
    try:
        obj = s3_client.get_object(Bucket=S3_BUCKET_NAME, Key=s3_analytics_key)
        s3_analytics_list = json.loads(obj['Body'].read().decode('utf-8'))
        for record in s3_analytics_list:
            s3_analytics[record['call_id']] = record
        print(f"Loaded {len(s3_analytics)} analyzed records from S3 JSON.")
    except Exception:
        pass

    # 2. PRE-FETCH S3 AUDIO ARCHIVE
    import zipfile
    s3_archive_key = f"{prefix}archives/year={year}/month={month}/{start_date}.zip"
    s3_zip = None
    try:
        obj = s3_client.get_object(Bucket=S3_BUCKET_NAME, Key=s3_archive_key)
        s3_zip = zipfile.ZipFile(io.BytesIO(obj['Body'].read()))
        print(f"Loaded S3 audio archive: {s3_archive_key}")
    except Exception:
        pass
        
    local_cache_dir = os.environ.get("RECORDING_CACHE_DIR", os.path.join(os.getcwd(), "cache"))
    if not os.path.exists(local_cache_dir):
        os.makedirs(local_cache_dir)
    
    zip_path = os.path.join(local_cache_dir, f"{start_date}.zip")
    files_to_cleanup = []
    
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, False) as zip_file:
        # Add metadata.json to zip
        zip_file.writestr("metadata.json", json.dumps(calls, indent=2))
        
        for idx, call in enumerate(calls, 1):
            call_id = call.get('Id', f"unknown_{idx}")
            recording_url = call.get('RecordingUrl')
            
            print(f"  [{idx}/{len(calls)}] Processing Call {call_id}...")
            
            ext = ".wav" if ".wav" in recording_url.lower() else ".mp3"
            filename = f"{call_id}{ext}"
            local_audio_path = os.path.join(local_cache_dir, filename)
            files_to_cleanup.append(local_audio_path)
            
            # --- Tier 1: Check Local DB and Cache ---
            existing_data = None if force_rewrite else check_call_exists(filename)
            local_audio_exists = False if force_rewrite else os.path.exists(local_audio_path)
            
            if existing_data and local_audio_exists:
                print(f"    [+] Found in Postgres AND local cache. Skipping.")
                analytics_list.append(existing_data)
                # Ensure it's in the zip we are building
                with open(local_audio_path, 'rb') as f:
                    zip_file.writestr(filename, f.read())
                continue
            
            # --- Tier 2: Check S3 Backup ---
            audio_bytes = None
            if not local_audio_exists:
                if s3_zip and filename in s3_zip.namelist():
                    audio_bytes = s3_zip.read(filename)
                    with open(local_audio_path, 'wb') as f:
                        f.write(audio_bytes)
                    print("    [+] Extracted audio from S3 archive to local cache.")
                    
            if not existing_data and call_id in s3_analytics:
                record = s3_analytics[call_id]
                transcript = str(record.get('transcript', '')).lower()
                summary = str(record.get('brief_summary', '')).lower()
                
                # Separate handling for failed vs junk calls
                if "api credits over" in transcript:
                    print("    [-] Found API credits over in S3 JSON. Ignoring so it can be re-run.")
                elif "short" in summary or "empty" in summary or "voicemail" in summary or "unintelligible" in summary:
                    print("    [-] Found junk call in S3 JSON. Purging completely.")
                    continue
                else:
                    print("    [+] Found analytics in S3 JSON. Restoring...")
                    analytics_list.append(record)
                    existing_data = record
            if existing_data and (local_audio_exists or audio_bytes):
                # We have everything from local or S3
                if audio_bytes:
                    zip_file.writestr(filename, audio_bytes)
                else:
                    with open(local_audio_path, 'rb') as f:
                        zip_file.writestr(filename, f.read())
                continue
            
            # --- Tier 3: Fetch from APIs ---
            if not audio_bytes and not local_audio_exists:
                audio_bytes = download_audio(recording_url)
                if not audio_bytes:
                    print(f"    [-] Failed to download audio from {recording_url}")
                    continue
                # Save to local cache
                with open(local_audio_path, 'wb') as f:
                    f.write(audio_bytes)
                    
            if audio_bytes:
                zip_file.writestr(filename, audio_bytes)
            else:
                with open(local_audio_path, 'rb') as f:
                    audio_bytes = f.read()
                    zip_file.writestr(filename, audio_bytes)

            # Check individual S3 transcript cache (if it somehow exists without full analytics)
            transcript = None
            s3_transcript_key = f"{prefix}transcripts/year={year}/month={month}/{call_id}_transcript.txt"
            if not force_rewrite:
                try:
                    obj = s3_client.get_object(Bucket=S3_BUCKET_NAME, Key=s3_transcript_key)
                    transcript = obj['Body'].read().decode('utf-8')
                    print("    [+] Found transcript in S3 cache. Skipping ElevenLabs.")
                except Exception:
                    pass
                
            if not transcript:
                print("    [+] Transcribing audio...")
                transcript = transcribe_audio(audio_bytes, filename)
                
                # Save new transcript to S3
                if transcript and transcript != "API credits over":
                    try:
                        s3_client.put_object(
                            Bucket=S3_BUCKET_NAME,
                            Key=s3_transcript_key,
                            Body=transcript.encode('utf-8')
                        )
                    except Exception as e:
                        print(f"    [-] Failed to cache transcript to S3: {e}")
            
            if not transcript or transcript == "API credits over":
                print("    [-] Invalid or empty transcript. Skipping AI analysis.")
                continue

            if existing_data:
                print("    [+] Data already fully restored. Skipping DeepSeek.")
                continue

            print("    [+] Analyzing with DeepSeek...")
            analysis = analyze_call_with_deepseek(transcript, call)
            
            # Map raw AI output to strict Exotel schema
            mapped_cat, mapped_subcat = map_to_exotel(
                analysis.get('category', ''), 
                analysis.get('subcategory', '')
            )
            
            record = {
                "filename": filename,
                "call_id": call_id,
                "date_str": call.get('CreatedAt', start_date)[:10],
                "customer_phone": call.get('From', ''),
                "agent_phone": call.get('To', ''),
                "duration": call.get('Duration', 0),
                "recording_url": recording_url,
                "transcript": transcript,
                "sentiment": analysis.get('sentiment', 'Unknown'),
                "category": mapped_cat,
                "subcategory": mapped_subcat,
                "agent_performance_score": analysis.get('agent_performance_score', 0),
                "resolution_status": analysis.get('resolution_status', 'Unknown'),
                "customer_satisfied": analysis.get('customer_satisfied', None),
                "resolution_given": analysis.get('resolution_given', False),
                "resolution_satisfactory": analysis.get('resolution_satisfactory', None),
                "call_quality": analysis.get('call_quality', 'Unknown'),
                "brief_summary": analysis.get('brief_summary', ''),
                "product_mentioned": analysis.get('product_mentioned', 'No Product Mentioned'),
                "ai_reasoning": analysis.get('ai_reasoning', ''),
                "raw_ai_response": analysis.get('raw_ai_response', '')
            }
            analytics_list.append(record)
            
    print(f"Saving {len(analytics_list)} analyzed calls to PostgreSQL database...")
    if analytics_list:
        success, msg = upsert_analytics_to_postgres(start_date, analytics_list)
        print(msg if success else f"Error saving to DB: {msg}")

    if not fetched_from_zip:
        print(f"Uploading {start_date}.zip archive to S3...")
        try:
            s3_client.upload_file(
                Filename=zip_path,
                Bucket=S3_BUCKET_NAME,
                Key=s3_archive_key,
                ExtraArgs={"ContentType": "application/zip"}
            )
            print(f"Successfully uploaded archive to s3://{S3_BUCKET_NAME}/{s3_archive_key}")
        except Exception as e:
            print(f"Failed to upload zip archive to S3: {e}")
    else:
        print(f"Skipping ZIP upload because {start_date}.zip already perfectly exists on S3 from Exotel.")

    if analytics_list:
        print("Uploading analytics JSON to S3...")
        try:
            s3_client.put_object(
                Bucket=S3_BUCKET_NAME,
                Key=s3_analytics_key,
                Body=json.dumps(analytics_list, indent=2).encode('utf-8'),
                ContentType="application/json"
            )
            print(f"Successfully uploaded analytics JSON to s3://{S3_BUCKET_NAME}/{s3_analytics_key}")
        except Exception as e:
            print(f"Failed to upload analytics JSON to S3: {e}")

    # Clean up local cache files to prevent 'No space left on device' errors
    print("Cleaning up temporary audio files and archives...")
    for fpath in files_to_cleanup:
        if os.path.exists(fpath):
            try:
                os.remove(fpath)
            except Exception:
                pass
    if os.path.exists(zip_path):
        try:
            os.remove(zip_path)
        except Exception:
            pass
    print("Cleanup complete.")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--start-date", help="Start date (YYYY-MM-DD)", default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--end-date", help="End date (YYYY-MM-DD)", default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--file", help="Path to a local JSON file (bypasses S3)", default=None)
    parser.add_argument("--force", action="store_true", help="Force redownload and bypass existing data checks")
    args = parser.parse_args()
    
    process_and_analyze(args.start_date, args.end_date, args.file, args.force)
