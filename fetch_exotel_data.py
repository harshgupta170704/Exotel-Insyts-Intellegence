import toml
import os
import argparse
import time
import requests
import urllib.parse
import json
import zipfile
import io
import boto3
from collections import defaultdict
from datetime import datetime

# Exotel API credentials
EXOTEL_API_KEY = "65ed3b67b584f8ccb9055eb12f6a4eab9e7972515dbe0f77"
EXOTEL_API_TOKEN = "4a0aa7b07293496787a82b44b30a03c97e7ae14d928fbd78"
EXOTEL_ACCOUNT_SID = "bombayshavingcompany"
BASE_URL = "https://api.exotel.com"

# AWS Config (Update if needed)
S3_BUCKET = "bsc-file-automation"
S3_PREFIX = "Exotel/"

def get_s3_client():
    return boto3.client('s3', region_name="ap-south-1")

def fetch_calls_from_exotel(start_date: str, end_date: str) -> list:
    print(f"Fetching calls from Exotel between {start_date} and {end_date}...")
    date_filter_raw = f"gte:{start_date} 00:00:00;lte:{end_date} 23:59:59"
    date_filter = urllib.parse.quote(date_filter_raw).replace("%20", "+")
    url = f"{BASE_URL}/v1/Accounts/{EXOTEL_ACCOUNT_SID}/Calls.json?DateCreated={date_filter}&PageSize=100"
    auth = (EXOTEL_API_KEY, EXOTEL_API_TOKEN)
    calls = []
    
    while url:
        resp = requests.get(url, auth=auth, timeout=30)
        if resp.status_code != 200:
            print(f"Exotel API failed: {resp.status_code} {resp.text}")
            break
            
        data = resp.json()
        page_calls = data.get("Calls", [])
        if not page_calls: break
        calls.extend(page_calls)
        print(f"  Fetched {len(calls)} calls so far...")
        
        metadata = data.get("Metadata", {})
        next_page_uri = metadata.get("NextPageUri")
        if not next_page_uri: break
            
        parsed_uri = urllib.parse.urlparse(next_page_uri)
        query_params = urllib.parse.parse_qs(parsed_uri.query)
        if "After" in query_params:
            after_enc = urllib.parse.quote(query_params["After"][0])
            url = f"{BASE_URL}/v1/Accounts/{EXOTEL_ACCOUNT_SID}/Calls.json?DateCreated={date_filter}&PageSize=100&After={after_enc}"
        else:
            break
            
    print(f"Total calls fetched: {len(calls)}")
    return calls

def download_recording_bytes(session, account_sid, call_sid):
    call_url = f"{BASE_URL}/v1/Accounts/{account_sid}/Calls/{call_sid}.json"
    try:
        resp = session.get(call_url, timeout=10)
        if resp.status_code == 200:
            rec_url = resp.json().get("Call", {}).get("RecordingUrl")
            if rec_url:
                rec_resp = session.get(rec_url, timeout=30)
                if rec_resp.status_code == 200 and len(rec_resp.content) > 1000:
                    return rec_resp.content
    except Exception as e:
        pass
    return None

def main():
    parser = argparse.ArgumentParser(description="Fetch missing Exotel data and upload to S3")
    parser.add_argument("--start-date", required=True, help="Start date YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="End date YYYY-MM-DD")
    args = parser.parse_args()

    calls = fetch_calls_from_exotel(args.start_date, args.end_date)
    if not calls:
        print("No calls found in this date range.")
        return

    # Group by day
    calls_by_day = defaultdict(list)
    for call in calls:
        day = call.get("DateCreated", "").split(" ")[0]
        if day: calls_by_day[day].append(call)

    session = requests.Session()
    session.auth = (EXOTEL_API_KEY, EXOTEL_API_TOKEN)
    s3 = get_s3_client()

    for day, daily_calls in calls_by_day.items():
        dt = datetime.strptime(day, "%Y-%m-%d")
        year, month = dt.strftime("%Y"), dt.strftime("%m")
        s3_key = f"{S3_PREFIX}archives/year={year}/month={month}/{day}.zip"
        
        print(f"\nProcessing {day} ({len(daily_calls)} calls)...")
        zip_buffer = io.BytesIO()
        csv_content = "CallSid,Filename,Duration,From,To,DateCreated,Status\n"
        
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for i, c in enumerate(daily_calls, 1):
                sid = c.get("Sid", "unknown")
                dur = c.get("Duration", 0)
                from_num = c.get("From", "")
                to_num = c.get("To", "")
                date_c = c.get("DateCreated", "")
                
                print(f"  [{i}/{len(daily_calls)}] Downloading {sid}...")
                status_str = str(c.get("Status", "")).lower()
                if status_str not in ["completed", "answered", "answer", "success"]:
                    continue

                audio = download_recording_bytes(session, EXOTEL_ACCOUNT_SID, sid)
                
                if audio:
                    fname = f"{sid}.mp3"
                    zf.writestr(fname, audio)
                    csv_content += f"{sid},{fname},{dur},{from_num},{to_num},{date_c},completed\n"
                else:
                    csv_content += f"{sid},,{dur},{from_num},{to_num},{date_c},failed\n"
                
                time.sleep(0.5)
                
            zf.writestr("metadata.csv", csv_content)
            
        zip_buffer.seek(0)
        print(f"Uploading {day}.zip to S3: s3://{S3_BUCKET}/{s3_key}")
        try:
            s3.upload_fileobj(zip_buffer, S3_BUCKET, s3_key)
            print("  [+] Upload successful!")
        except Exception as e:
            print(f"  [-] Upload failed: {e}")
            
    print("\n✅ All done! You can now run download_and_analyze.py to generate AI intelligence.")

if __name__ == "__main__":
    main()
