import os
import sys
import json
import boto3
from collections import defaultdict
from datetime import datetime
import toml

# Add callerdesk-audio-player so we can import db_manager if needed
sys.path.append(os.path.join(os.path.dirname(__file__), 'callerdesk-audio-player'))

# Read secrets directly
secrets_path = os.path.join(os.path.dirname(__file__), "callerdesk-audio-player", ".streamlit", "secrets.toml")
with open(secrets_path, "r") as f:
    secrets = toml.load(f)

aws_secrets = secrets.get("aws", {})
bucket_name = aws_secrets.get("bucket_name", "bsc-file-automation")
callerdesk_prefix = aws_secrets.get("prefix", "CallerDesk/")
exotel_prefix = aws_secrets.get("exotel_prefix", "exotel-processed/")

if not callerdesk_prefix.endswith('/'): callerdesk_prefix += '/'
if not exotel_prefix.endswith('/'): exotel_prefix += '/'

s3 = boto3.client(
    's3',
    aws_access_key_id=aws_secrets.get("access_key_id"),
    aws_secret_access_key=aws_secrets.get("secret_access_key"),
    region_name=aws_secrets.get("region", "ap-south-1")
)

import psycopg2
db_config = secrets["postgres"]
conn = psycopg2.connect(
    host=db_config["host"],
    port=db_config["port"],
    user=db_config["user"],
    password=db_config["password"],
    dbname=db_config["dbname"]
)

def sync_table_to_s3(table_name, prefix):
    print(f"Syncing Postgres table '{table_name}' to S3 Prefix '{prefix}'...")
    cur = conn.cursor()
    
    # Query all data
    cur.execute(f"SELECT date_str, data FROM {table_name}")
    rows = cur.fetchall()
    
    # Group by date
    grouped = defaultdict(list)
    for date_val, data in rows:
        if not date_val: continue
        # Handle date object vs string
        date_str = date_val.strftime("%Y-%m-%d") if hasattr(date_val, 'strftime') else str(date_val)
        grouped[date_str].append(data)
        
    print(f"Found {len(grouped)} distinct dates in {table_name}.")
    
    for date_str, analytics_list in grouped.items():
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        year = dt.strftime("%Y")
        month = dt.strftime("%m")
        
        s3_analytics_key = f"{prefix}analytics/year={year}/month={month}/{date_str}_call_analytics.json"
        
        try:
            s3.put_object(
                Bucket=bucket_name,
                Key=s3_analytics_key,
                Body=json.dumps(analytics_list, indent=2).encode('utf-8'),
                ContentType="application/json"
            )
            print(f"  [+] Uploaded {date_str} ({len(analytics_list)} calls) -> s3://{bucket_name}/{s3_analytics_key}")
        except Exception as e:
            print(f"  [-] Failed to upload {date_str}: {e}")
            
    cur.close()

if __name__ == "__main__":
    # 1. Sync Callerdesk
    sync_table_to_s3("call_analytics", callerdesk_prefix)
    
    # 2. Sync Exotel
    sync_table_to_s3("exotel_call_analytics", exotel_prefix)
    
    conn.close()
    print("\nAll corrected Postgres data has been forcefully synced back to S3!")
