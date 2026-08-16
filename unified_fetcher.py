import argparse
from datetime import datetime, timedelta
import os
import sys

# Add callerdesk-audio-player to path so we can import api_fetcher functions
sys.path.append(os.path.join(os.path.dirname(__file__), 'callerdesk-audio-player'))

import toml
import requests
import urllib.parse
import io
import zipfile
import json
import boto3

SEC_PATH = os.path.join(os.path.dirname(__file__), "callerdesk-audio-player", ".streamlit", "secrets.toml")
sec = toml.load(SEC_PATH)

callerdesk_api_key = sec.get("callerdesk_api_key", "")
aws_secrets = sec.get("aws", {})
bucket_name = aws_secrets.get("bucket_name", "")
base_prefix = aws_secrets.get("prefix", "CallerDesk/")
if not base_prefix.endswith('/'): base_prefix += '/'

def get_s3_client():
    ak = aws_secrets.get("access_key_id")
    sk = aws_secrets.get("secret_access_key")
    rg = aws_secrets.get("region")
    if ak and sk and rg:
        return boto3.client('s3', aws_access_key_id=ak, aws_secret_access_key=sk, region_name=rg)
    return boto3.client('s3')

s3 = get_s3_client()

def fetch_calls_from_callerdesk(start_date_str, end_date_str):
    all_calls = []
    page = 1
    total_pages = 1
    while page <= total_pages:
        form_data = {
            "authcode": callerdesk_api_key,
            "start_date": start_date_str,
            "end_date": end_date_str,
            "current_page": str(page),
        }
        try:
            resp = requests.post("https://app.callerdesk.io/api/call_list_v2", data=form_data, timeout=60)
            resp.raise_for_status()
            result = resp.json()
            if result.get("type") not in ["success", "Success"]:
                if not result.get("result"): break
            calls_on_page = result.get("result", [])
            if not calls_on_page: break
            for api_call in calls_on_page:
                status_str = str(api_call.get("callstatus", "")).upper()
                if status_str not in ["ANSWER", "COMPLETED", "SUCCESS"]:
                    continue
                duration = 0
                try: duration = int(api_call.get("total_duration", 0))
                except: pass
                all_calls.append({
                    "Id": api_call.get("id", ""),
                    "From": api_call.get("caller_num", ""),
                    "To": api_call.get("deskphone", ""),
                    "Duration": duration,
                    "Status": api_call.get("callstatus", ""),
                    "RecordingUrl": api_call.get("file", ""),
                    "CreatedAt": api_call.get("call_date", ""),
                })
            tp = result.get("total_page", 0)
            if tp and int(tp) > 0: total_pages = int(tp)
            page += 1
        except Exception as e:
            return None, str(e)
    return all_calls, None

def upload_metadata_to_s3(calls, date_str, year, month):
    s3_key = f"{base_prefix}metadata/year={year}/month={month}/{date_str}_to_{date_str}_calls.json"
    try:
        body = json.dumps(calls, indent=2, ensure_ascii=False).encode('utf-8')
        s3.put_object(Bucket=bucket_name, Key=s3_key, Body=body, ContentType='application/json')
        return True, s3_key
    except Exception as e:
        return False, str(e)

def fetch_exotel_day(date_str, year, month):
    print(f"\n[Exotel] Fetching calls for {date_str}...")
    exotel_key = sec.get("exotel", {}).get("api_key", "")
    exotel_token = sec.get("exotel", {}).get("api_token", "")
    exotel_sid = sec.get("exotel", {}).get("account_sid", "")
    session = requests.Session()
    session.auth = (exotel_key, exotel_token)
    
    date_filter = urllib.parse.quote(f"gte:{date_str} 00:00:00;lte:{date_str} 23:59:59").replace("%20", "+")
    url = f"https://api.exotel.com/v1/Accounts/{exotel_sid}/Calls.json?DateCreated={date_filter}&PageSize=100"
    
    calls = []
    while url:
        try:
            resp = session.get(url, timeout=30)
            data = resp.json()
            if resp.status_code != 200:
                print(f"Exotel API error: {data}")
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
            print(f"Request failed: {e}")
            break
            
    if not calls:
        print("No calls found in Exotel for this date.")
        return True
        
    print(f"Found {len(calls)} raw calls. Filtering for answered calls and downloading audio...")
    zip_buffer = io.BytesIO()
    csv_content = "CallSid,Filename,Duration,From,To,DateCreated,Status\n"
    
    success_audio = 0
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx, c in enumerate(calls, 1):
            status_str = str(c.get("Status", "")).lower()
            if status_str not in ["completed", "answered", "answer", "success"]:
                continue
                
            sid = c.get("Sid", "unknown")
            dur = c.get("Duration", 0)
            from_num = c.get("From", "")
            to_num = c.get("To", "")
            date_c = c.get("DateCreated", "")
            
            audio_bytes = None
            try:
                c_resp = session.get(f"https://api.exotel.com/v1/Accounts/{exotel_sid}/Calls/{sid}.json", timeout=10)
                if c_resp.status_code == 200:
                    rec_url = c_resp.json().get("Call", {}).get("RecordingUrl")
                    if rec_url:
                        r_resp = session.get(rec_url, timeout=30)
                        if r_resp.status_code == 200 and len(r_resp.content) > 1000:
                            audio_bytes = r_resp.content
            except Exception:
                pass
                
            if audio_bytes:
                fname = f"{sid}.mp3"
                zf.writestr(fname, audio_bytes)
                csv_content += f"{sid},{fname},{dur},{from_num},{to_num},{date_c},completed\n"
                success_audio += 1
            else:
                csv_content += f"{sid},,{dur},{from_num},{to_num},{date_c},failed\n"
                
        zf.writestr("metadata.csv", csv_content)
        
    if success_audio > 0:
        zip_buffer.seek(0)
        zip_key = f"{base_prefix}archives/year={year}/month={month}/{date_str}.zip"
        s3 = get_s3_client()
        print(f"Uploading ZIP with {success_audio} audio files to {zip_key}...")
        s3.upload_fileobj(zip_buffer, bucket_name, zip_key)
        
        # Insert into DB
        from db_manager import upsert_raw_metadata
        # We need to structure the list for db_manager similar to CallerDesk
        db_calls = []
        for c in calls:
            # Re-check status for DB
            st = str(c.get("Status", "")).lower()
            if st in ["completed", "answered", "answer", "success"]:
                db_calls.append({
                    "Id": c.get("Sid", ""),
                    "Duration": c.get("Duration", 0),
                    "From": c.get("From", ""),
                    "To": c.get("To", ""),
                    "CreatedAt": c.get("DateCreated", ""),
                    "Status": "COMPLETED",
                    "RecordingUrl": "zip" # placeholder to ensure DB doesn't reject it
                })
        upsert_raw_metadata(date_str, db_calls)
        print("Done!")
    else:
        print("No answered calls with recordings found.")
        
    return True

def fetch_callerdesk_day(date_str, year, month):
    print(f"\n[CallerDesk] Fetching calls for {date_str}...")
    calls, error = fetch_calls_from_callerdesk(date_str, date_str)
    if error:
        print(f"Error fetching CallerDesk: {error}")
        return False
    
    if not calls:
        print("No calls found in CallerDesk for this date.")
        return True
        
    print(f"Found {len(calls)} answered calls. Uploading to S3...")
    success, res = upload_metadata_to_s3(calls, date_str, year, month)
    if success:
        from db_manager import upsert_raw_metadata
        upsert_raw_metadata(date_str, calls)
        print("Done!")
    else:
        print(f"Error uploading metadata: {res}")
        return False
        
    return True

def main():
    parser = argparse.ArgumentParser(description="Unified Call Fetcher (Exotel < July 1, CallerDesk >= July 1)")
    parser.add_argument("--start-date", required=True, help="Start Date (YYYY-MM-DD)")
    parser.add_argument("--end-date", required=True, help="End Date (YYYY-MM-DD)")
    args = parser.parse_args()

    try:
        start_date = datetime.strptime(args.start_date, "%Y-%m-%d").date()
        end_date = datetime.strptime(args.end_date, "%Y-%m-%d").date()
    except ValueError:
        print("Error: Dates must be in YYYY-MM-DD format.")
        sys.exit(1)

    if start_date > end_date:
        print("Error: Start date must be before end date.")
        sys.exit(1)

    cutoff_date = datetime.strptime("2026-07-01", "%Y-%m-%d").date()
    current_date = start_date

    while current_date <= end_date:
        date_str = current_date.strftime("%Y-%m-%d")
        year = current_date.strftime("%Y")
        month = current_date.strftime("%m")
        
        if current_date < cutoff_date:
            fetch_exotel_day(date_str, year, month)
        else:
            fetch_callerdesk_day(date_str, year, month)
            
        current_date += timedelta(days=1)

if __name__ == "__main__":
    main()
