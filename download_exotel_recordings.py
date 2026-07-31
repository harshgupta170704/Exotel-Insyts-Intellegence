import json
import argparse
import time
import csv
import io
import zipfile
import requests
import boto3
from collections import defaultdict

# Exotel base URL
BASE_URL = "https://api.exotel.com"

# Minimum call duration (seconds) to attempt downloading a recording.
MIN_DURATION_SECONDS = 0
REQUEST_DELAY = 0.5
MAX_RETRIES = 3

def load_calls(json_path: str) -> list[dict]:
    print(f"Loading calls from: {json_path}")
    with open(json_path, "r", encoding="utf-8") as f:
        calls = json.load(f)
    print(f"  Total calls loaded: {len(calls)}")
    return calls

def download_recording_bytes(session: requests.Session, account_sid: str, call_sid: str) -> bytes:
    call_url = f"{BASE_URL}/v1/Accounts/{account_sid}/Calls/{call_sid}.json"
    recording_url = None
    
    # Step 1: Fetch Call Details to get the RecordingUrl
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.get(call_url, timeout=10)
            if resp.status_code == 200:
                call_data = resp.json()
                recording_url = call_data.get("Call", {}).get("RecordingUrl")
                break
            elif resp.status_code == 429:
                wait = 2 ** attempt
                time.sleep(wait)
                continue
            else:
                if attempt < MAX_RETRIES:
                    time.sleep(1)
                    continue
                return None
        except requests.RequestException:
            if attempt < MAX_RETRIES:
                time.sleep(1)
                continue
            return None
            
    if not recording_url:
        return None

    # Step 2: Download the recording bytes
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.get(recording_url, timeout=30)
            if resp.status_code == 200:
                content_type = resp.headers.get("Content-Type", "")
                if "audio" in content_type or "octet-stream" in content_type:
                    audio_bytes = resp.content
                    if len(audio_bytes) > 1000:
                        return audio_bytes
                    else:
                        return None
                else:
                    return None
            elif resp.status_code == 404:
                return None
            elif resp.status_code == 429:
                wait = 2 ** attempt
                time.sleep(wait)
                continue
            else:
                if attempt < MAX_RETRIES:
                    time.sleep(1)
                    continue
                return None
        except requests.RequestException:
            if attempt < MAX_RETRIES:
                time.sleep(1)
                continue
            return None

    return None

def main():
    parser = argparse.ArgumentParser(description="Download and zip Exotel recordings to S3.")
    parser.add_argument("--json-path", required=True, help="Path to the JSON file with call records.")
    parser.add_argument("--bucket", required=True, help="S3 bucket name.")
    parser.add_argument("--prefix", required=True, help="S3 prefix for the zip files.")
    parser.add_argument("--api-key", required=True, help="Exotel API Key.")
    parser.add_argument("--api-token", required=True, help="Exotel API Token.")
    args = parser.parse_args()

    s3_client = boto3.client('s3')

    calls = load_calls(args.json_path)
    eligible = [c for c in calls if c.get("Duration", 0) > MIN_DURATION_SECONDS]
    
    if not eligible:
        print("No eligible calls found.")
        return

    # Group calls by day
    calls_by_day = defaultdict(list)
    for call in eligible:
        date_created = call.get("DateCreated", "")
        # Format is usually something like "2026-03-01 10:15:20"
        day = date_created.split(" ")[0] if date_created else "unknown_date"
        calls_by_day[day].append(call)

    session = requests.Session()
    session.auth = (args.api_key, args.api_token)

    for day, daily_calls in calls_by_day.items():
        zip_name = f"{day}.zip"
        prefix = args.prefix if args.prefix.endswith('/') else f"{args.prefix}/"
        s3_key = f"{prefix}{zip_name}"

        # Check if the zip file already exists in S3
        try:
            s3_client.head_object(Bucket=args.bucket, Key=s3_key)
            print(f"\nSkipping {day}.zip as it already exists in S3.")
            
            # Touch the object to trigger downstream AI Intelligence S3 events
            try:
                s3_client.copy_object(
                    Bucket=args.bucket,
                    CopySource={'Bucket': args.bucket, 'Key': s3_key},
                    Key=s3_key,
                    MetadataDirective='REPLACE',
                    Metadata={'last-triggered': str(time.time())}
                )
                print("  [+] Successfully triggered AI Intelligence for existing MP3 data.")
            except Exception as e:
                print(f"  [-] Failed to trigger AI Intelligence: {e}")
                
            continue
        except Exception:
            pass  # File doesn't exist, proceed with download

        print(f"\nProcessing day: {day} ({len(daily_calls)} calls)")
        
        zip_buffer = io.BytesIO()
        metadata_rows = []

        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for i, call in enumerate(daily_calls, start=1):
                sid = call.get("Sid", "unknown")
                account_sid = call.get("AccountSid", "unknown")
                duration = call.get("Duration", 0)
                direction = call.get("Direction", "")
                from_num = call.get("From", "")
                to_num = call.get("To", "")
                date_created = call.get("DateCreated", "")

                safe_date = date_created.replace(" ", "_").replace(":", "-") if date_created else "unknown"
                filename = f"{safe_date}_{direction}_{from_num}_to_{to_num}_{sid}.mp3"

                print(f"  [{i}/{len(daily_calls)}] Fetching: {sid}")
                audio_bytes = download_recording_bytes(session, account_sid, sid)
                
                if audio_bytes:
                    zf.writestr(filename, audio_bytes)
                    size_kb = len(audio_bytes) / 1024
                    print(f"    [+] Downloaded ({size_kb:.1f} KB)")
                    metadata_rows.append({
                        "CallSid": sid,
                        "Filename": filename,
                        "Duration": duration,
                        "From": from_num,
                        "To": to_num,
                        "DateCreated": date_created,
                        "Status": "success"
                    })
                else:
                    print(f"    [-] No recording available")
                    metadata_rows.append({
                        "CallSid": sid,
                        "Filename": "",
                        "Duration": duration,
                        "From": from_num,
                        "To": to_num,
                        "DateCreated": date_created,
                        "Status": "failed_or_missing"
                    })
                
                time.sleep(REQUEST_DELAY)

            # Write metadata.csv to the zip
            if metadata_rows:
                csv_buffer = io.StringIO()
                writer = csv.DictWriter(csv_buffer, fieldnames=["CallSid", "Filename", "Duration", "From", "To", "DateCreated", "Status"])
                writer.writeheader()
                writer.writerows(metadata_rows)
                zf.writestr("metadata.csv", csv_buffer.getvalue())

        # Upload the zip to S3
        zip_buffer.seek(0)

        print(f"\nUploading zip for {day} to S3: s3://{args.bucket}/{s3_key}")
        try:
            s3_client.upload_fileobj(zip_buffer, args.bucket, s3_key)
            print("  [+] Upload successful.")
        except Exception as e:
            print(f"  [-] Upload failed: {e}")

if __name__ == "__main__":
    main()
