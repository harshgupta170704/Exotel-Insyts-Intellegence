import os
import toml
import boto3
import psycopg2
import json
from datetime import datetime
from psycopg2.extras import RealDictCursor

# --- 1. Load Configurations ---
secrets_path = os.path.join("callerdesk-audio-player", ".streamlit", "secrets.toml")
if not os.path.exists(secrets_path):
    print(f"Error: Secrets file not found at {secrets_path}")
    exit(1)

with open(secrets_path, "r") as f:
    secrets = toml.load(f)

aws = secrets["aws"]
db_config = secrets["postgres"]

# --- 2. Initialize Clients ---
s3 = boto3.client(
    "s3",
    aws_access_key_id=aws["access_key_id"],
    aws_secret_access_key=aws["secret_access_key"],
    region_name=aws["region"]
)
bucket_name = aws["bucket_name"]

conn = psycopg2.connect(
    host=db_config["host"],
    port=db_config["port"],
    user=db_config["user"],
    password=db_config["password"],
    dbname=db_config["dbname"]
)

# --- 3. Create Output Directory ---
OUTPUT_DIR = "downloaded_data"
os.makedirs(OUTPUT_DIR, exist_ok=True)
print(f"Output directory set to: {OUTPUT_DIR}/")

def download_s3_file(s3_key, local_path):
    try:
        if not os.path.exists(local_path):
            print(f"  Downloading {s3_key}...")
            s3.download_file(bucket_name, s3_key, local_path)
            return True
        else:
            print(f"  Already downloaded: {local_path}")
            return True
    except Exception as e:
        print(f"  Failed to download {s3_key}: {e}")
        return False

def check_s3_exists(s3_key):
    try:
        s3.head_object(Bucket=bucket_name, Key=s3_key)
        return True
    except Exception:
        return False

# --- 4. Fetch All Analytics from Postgres ---
print("Fetching all stored AI Intelligence from PostgreSQL...")
cur = conn.cursor(cursor_factory=RealDictCursor)
cur.execute("SELECT date_str, COUNT(*) as call_count FROM exotel_call_analytics GROUP BY date_str ORDER BY date_str DESC;")
db_dates = cur.fetchall()

processed_dates = set()

for record in db_dates:
    date_str = record["date_str"]
    if not date_str or not isinstance(date_str, str):
        continue
        
    try:
        date_obj = datetime.strptime(date_str, "%Y-%m-%d").date()
    except Exception:
        continue
        
    year = date_obj.strftime("%Y")
    month = date_obj.strftime("%m")
    processed_dates.add(date_str)
    
    print(f"\nProcessing Date: {date_str} ({record['call_count']} calls in DB)")
    date_dir = os.path.join(OUTPUT_DIR, date_str)
    os.makedirs(date_dir, exist_ok=True)
    
    # 1. Save Postgres Data to JSON
    db_json_path = os.path.join(date_dir, f"{date_str}_db_analytics.json")
    if not os.path.exists(db_json_path):
        cur.execute("SELECT * FROM exotel_call_analytics WHERE date_str = %s", (date_str,))
        daily_analytics = cur.fetchall()
        # Convert datetime/dates to string for JSON serialization
        for row in daily_analytics:
            for k, v in row.items():
                if hasattr(v, "isoformat"):
                    row[k] = v.isoformat()
        with open(db_json_path, "w") as jf:
            json.dump(daily_analytics, jf, indent=4)
        print(f"  Saved PostgreSQL analytics to {db_json_path}")
    else:
        print(f"  DB analytics already saved.")

    # 2. Find and Download S3 ZIP Audio
    cd_zip_key = f"CallerDesk/archives/year={year}/month={month}/{date_str}.zip"
    ex_zip_key1 = f"exotel-processed/archives/year={year}/month={month}/{date_str}.zip"
    ex_zip_key2 = f"Exotel/archives/year={year}/month={month}/{date_str}.zip"
    
    zip_found = False
    for zip_key in [cd_zip_key, ex_zip_key1, ex_zip_key2]:
        if check_s3_exists(zip_key):
            local_zip = os.path.join(date_dir, f"{date_str}_audio.zip")
            download_s3_file(zip_key, local_zip)
            zip_found = True
            break
            
    if not zip_found:
        print(f"  No audio ZIP found in S3 for {date_str}")
        
    # 3. Find and Download S3 Analytics JSON
    cd_intel_key = f"CallerDesk/analytics/year={year}/month={month}/{date_str}_call_analytics.json"
    ex_intel_key1 = f"exotel-processed/analytics/year={year}/month={month}/{date_str}_call_analytics.json"
    ex_intel_key2 = f"Exotel/analytics/year={year}/month={month}/{date_str}_analytics.json"
    
    for intel_key in [cd_intel_key, ex_intel_key1, ex_intel_key2]:
        if check_s3_exists(intel_key):
            local_intel = os.path.join(date_dir, f"{date_str}_s3_analytics.json")
            download_s3_file(intel_key, local_intel)
            break

# --- 5. Find Any Other ZIPS in S3 not in Postgres ---
print("\nScanning S3 for any other Audio ZIPs (Call Data) not in PostgreSQL...")
for prefix in ["CallerDesk/archives/", "exotel-processed/archives/", "Exotel/archives/"]:
    try:
        paginator = s3.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=bucket_name, Prefix=prefix)
        for page in pages:
            if "Contents" in page:
                for obj in page["Contents"]:
                    key = obj["Key"]
                    if key.endswith(".zip"):
                        # Extract date from filename (e.g., 2026-06-21.zip)
                        filename = os.path.basename(key)
                        date_str = filename.replace(".zip", "")
                        if date_str not in processed_dates:
                            print(f"\nFound missing ZIP in S3 for date: {date_str}")
                            date_dir = os.path.join(OUTPUT_DIR, date_str)
                            os.makedirs(date_dir, exist_ok=True)
                            local_zip = os.path.join(date_dir, f"{date_str}_audio.zip")
                            download_s3_file(key, local_zip)
                            processed_dates.add(date_str)
    except Exception as e:
        print(f"Error listing S3 prefix {prefix}: {e}")

print("\nAll available data has been downloaded successfully to the 'downloaded_data' folder!")
cur.close()
conn.close()
