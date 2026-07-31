import json
import boto3
import urllib.request
import io
import zipfile
import traceback

s3 = boto3.client('s3', aws_access_key_id='YOUR_AWS_ACCESS_KEY_ID', aws_secret_access_key='YOUR_AWS_SECRET_ACCESS_KEY', region_name='ap-south-1')
bucket_name = 'bsc-file-automation'
json_key = 'exotel-processed/year=2026/month=06/196205607099486d8351aac2fdafe551_20260614_20260614.json'
date_str = '2026-06-14'
year = '2026'
month = '06'
base_prefix = 'exotel-processed/'

def build_s3_zip_key(date_str, year, month):
    return f"{base_prefix}year={year}/month={month}/{date_str}.zip"

try:
    # 1. Get JSON from S3
    resp = s3.get_object(Bucket=bucket_name, Key=json_key)
    records = json.loads(resp['Body'].read().decode('utf-8'))
    
    # Filter records with RecordingUrl
    records_with_audio = [r for r in records if r.get('RecordingUrl')]
    print(f"Found {len(records_with_audio)} records with audio.")
    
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
        for idx, r in enumerate(records_with_audio, 1):
            sid = r.get('Sid')
            url = r.get('RecordingUrl')
            try:
                req = urllib.request.Request(url)
                with urllib.request.urlopen(req, timeout=30) as response:
                    audio_data = response.read()
                    zf.writestr(f"{sid}.mp3", audio_data)
                    print(f"Successfully downloaded {sid}")
            except Exception as e:
                print(f"Failed to download audio for {sid}: {e}")
                
    # Upload zip to S3
    zip_key = build_s3_zip_key(date_str, year, month)
    zip_buffer.seek(0)
    s3.put_object(Bucket=bucket_name, Key=zip_key, Body=zip_buffer.getvalue())
    print(f"Successfully uploaded zip to {zip_key}")
except Exception as e:
    print(f"Exception occurred: {e}")
    traceback.print_exc()
