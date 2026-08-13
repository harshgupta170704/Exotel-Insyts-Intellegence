import os
import sys
import boto3
import toml
from datetime import datetime
from data_loader import get_db_connection

# Load secrets
secrets_path = os.path.join(os.path.dirname(__file__), ".streamlit", "secrets.toml")
secrets = toml.load(secrets_path)
aws_secrets = secrets["aws"]

bucket_name = aws_secrets["bucket_name"]
exotel_prefix = aws_secrets.get("exotel_s3_prefix", "exotel-processed/")
callerdesk_prefix = aws_secrets.get("callerdesk_s3_prefix", "CallerDesk/")
region = aws_secrets.get("region", "ap-south-1")

s3 = boto3.client(
    's3',
    aws_access_key_id=aws_secrets.get("access_key_id"),
    aws_secret_access_key=aws_secrets.get("secret_access_key"),
    region_name=region
)

LOCAL_CACHE_DIR = os.environ.get("RECORDING_CACHE_DIR", os.path.abspath(os.path.join(os.path.dirname(__file__), "cache")))
os.makedirs(LOCAL_CACHE_DIR, exist_ok=True)

def get_missing_dates():
    """Find dates that exist in DB but aren't downloaded locally."""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT date_str FROM raw_call_metadata;")
    db_dates = [r[0].strftime("%Y-%m-%d") for r in cur.fetchall() if r[0]]
    cur.close()
    conn.close()
    
    missing = []
    for date_str in sorted(db_dates):
        # Check if zip exists
        zip_path = os.path.join(LOCAL_CACHE_DIR, f"{date_str}.zip")
        folder_path = os.path.join(LOCAL_CACHE_DIR, date_str)
        
        # If neither the zip nor the extracted folder exists, we need to download it
        if not os.path.exists(zip_path) and not os.path.exists(folder_path):
            missing.append(date_str)
    
    return missing

def sync_data():
    missing_dates = get_missing_dates()
    if not missing_dates:
        print("All dates are already synced locally!")
        return

    print(f"Found {len(missing_dates)} dates missing locally. Starting sync...")
    
    from data_loader import ensure_date_local
    
    for i, date_str in enumerate(missing_dates, 1):
        print(f"[{i}/{len(missing_dates)}] Syncing {date_str} from S3...")
        parts = date_str.split('-')
        ensure_date_local(s3, bucket_name, exotel_prefix, callerdesk_prefix, date_str, LOCAL_CACHE_DIR)
        print(f"    Finished {date_str}")
        
    print("Sync complete!")

if __name__ == "__main__":
    sync_data()
