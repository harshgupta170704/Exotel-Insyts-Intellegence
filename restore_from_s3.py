from db_manager import get_db_connection
import os
import json
import boto3
import toml
import zipfile
import psycopg2
from datetime import datetime

# Load Secrets
secrets_path = os.path.join(os.path.dirname(__file__), "callerdesk-audio-player", ".streamlit", "secrets.toml")
secrets = {}
if os.path.exists(secrets_path):
    with open(secrets_path, "r") as f:
        secrets = toml.load(f)

aws_secrets = secrets.get("aws", {})
S3_BUCKET_NAME = aws_secrets.get("bucket_name", os.getenv("S3_BUCKET_NAME", "bsc-file-automation"))
CALLERDESK_PREFIX = aws_secrets.get("prefix", "CallerDesk/")
EXOTEL_PREFIX = "exotel-processed/"

pg_config = secrets.get("postgres", {})
DB_HOST = pg_config.get("host", os.getenv("POSTGRES_HOST", "localhost"))
DB_PORT = int(pg_config.get("port", os.getenv("POSTGRES_PORT", 5432)))
DB_USER = pg_config.get("user", os.getenv("POSTGRES_USER", "exotel_user"))
DB_PASS = pg_config.get("password", os.getenv("POSTGRES_PASSWORD", "exotel_password"))
DB_NAME = pg_config.get("dbname", os.getenv("POSTGRES_DB", "exotel_db"))

s3 = boto3.client(
    's3',
    aws_access_key_id=aws_secrets.get("access_key_id"),
    aws_secret_access_key=aws_secrets.get("secret_access_key"),
    region_name=aws_secrets.get("region", "ap-south-1")
)

def get_db_connection():
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASS,
        dbname=DB_NAME
    )

def init_dbs():
    conn = get_db_connection()
    cur = conn.cursor()
    # Exotel Table
    cur.execute('''
        CREATE TABLE IF NOT EXISTS exotel_call_analytics (
            id SERIAL PRIMARY KEY,
            filename VARCHAR(255) UNIQUE NOT NULL,
            date_str DATE NOT NULL,
            data JSONB NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    # CallerDesk Table
    cur.execute('''
        CREATE TABLE IF NOT EXISTS call_analytics (
            id SERIAL PRIMARY KEY,
            call_id VARCHAR(255) UNIQUE NOT NULL,
            date_str DATE NOT NULL,
            data JSONB NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    cur.close()
    conn.close()

def extract_zip(zip_path, extract_to):
    try:
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(extract_to)
        print(f"Extracted {zip_path} to {extract_to}")
    except Exception as e:
        print(f"Failed to extract {zip_path}: {e}")

def restore_callerdesk():
    print("--- Restoring CallerDesk ---")
    os.makedirs("downloaded_data", exist_ok=True)
    
    # 1. Download Analytics JSONs
    analytics_prefix = f"{CALLERDESK_PREFIX}analytics/"
    res = s3.list_objects_v2(Bucket=S3_BUCKET_NAME, Prefix=analytics_prefix)
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    for obj in res.get('Contents', []):
        key = obj['Key']
        if key.endswith('.json'):
            date_str = key.split('/')[-1].split('_')[0]
            print(f"Processing CallerDesk Analytics for {date_str}...")
            
            # Download JSON
            json_obj = s3.get_object(Bucket=S3_BUCKET_NAME, Key=key)
            data = json.loads(json_obj['Body'].read().decode('utf-8'))
            
            # Insert into Postgres
            for record in data:
                call_id = record.get('call_id')
                if call_id:
                    cur.execute('''
                        INSERT INTO call_analytics (call_id, date_str, data)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (call_id) DO UPDATE SET data = EXCLUDED.data
                    ''', (call_id, date_str, json.dumps(record)))
            conn.commit()
    
    # 2. Download ZIPs
    archives_prefix = f"{CALLERDESK_PREFIX}archives/"
    res = s3.list_objects_v2(Bucket=S3_BUCKET_NAME, Prefix=archives_prefix)
    for obj in res.get('Contents', []):
        key = obj['Key']
        if key.endswith('.zip'):
            filename = os.path.basename(key)
            date_str = filename.split('_')[0]
            
            folder = os.path.join("downloaded_data", date_str)
            os.makedirs(folder, exist_ok=True)
            local_zip = os.path.join(folder, filename)
            
            if not os.path.exists(local_zip):
                print(f"Downloading CallerDesk ZIP for {date_str}...")
                s3.download_file(S3_BUCKET_NAME, key, local_zip)
                extract_zip(local_zip, folder)
            else:
                print(f"CallerDesk ZIP for {date_str} already exists. Skipping download.")

    cur.close()
    conn.close()


def restore_exotel():
    print("\n--- Restoring Exotel ---")
    os.makedirs("cache", exist_ok=True)
    
    # 1. Download Analytics JSONs
    analytics_prefix = f"{EXOTEL_PREFIX}analytics/"
    res = s3.list_objects_v2(Bucket=S3_BUCKET_NAME, Prefix=analytics_prefix)
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    for obj in res.get('Contents', []):
        key = obj['Key']
        if key.endswith('.json'):
            date_str = key.split('/')[-1].split('_')[0]
            print(f"Processing Exotel Analytics for {date_str}...")
            
            # Download JSON
            json_obj = s3.get_object(Bucket=S3_BUCKET_NAME, Key=key)
            data = json.loads(json_obj['Body'].read().decode('utf-8'))
            
            # Insert into Postgres
            for record in data:
                filename = record.get('filename')
                if filename:
                    cur.execute('''
                        INSERT INTO exotel_call_analytics (filename, date_str, data)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (filename) DO UPDATE SET data = EXCLUDED.data
                    ''', (filename, date_str, json.dumps(record)))
            conn.commit()
            
    # 2. Download ZIPs
    # Exotel structure: exotel-processed/year=YYYY/month=MM/YYYY-MM-DD.zip
    res = s3.list_objects_v2(Bucket=S3_BUCKET_NAME, Prefix=EXOTEL_PREFIX)
    for obj in res.get('Contents', []):
        key = obj['Key']
        if key.endswith('.zip') and "year=" in key:
            filename = os.path.basename(key)
            date_str = filename.replace('.zip', '')
            
            folder = os.path.join("cache", date_str)
            os.makedirs(folder, exist_ok=True)
            local_zip = os.path.join("cache", filename)
            
            if not os.path.exists(local_zip):
                print(f"Downloading Exotel ZIP for {date_str}...")
                s3.download_file(S3_BUCKET_NAME, key, local_zip)
                extract_zip(local_zip, folder)
            else:
                print(f"Exotel ZIP for {date_str} already exists. Skipping download.")

    cur.close()
    conn.close()


if __name__ == "__main__":
    print("Starting restoration from S3...")
    init_dbs()
    restore_callerdesk()
    restore_exotel()
    print("\nRestoration complete! All ZIPs are downloaded/extracted, and PostgreSQL is fully populated with historical AI intelligence.")
