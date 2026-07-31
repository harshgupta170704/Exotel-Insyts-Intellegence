import os
import json
import argparse
import psycopg2
import boto3

from db_manager import upsert_raw_exotel_data, init_db

def load_json_from_s3_to_postgres(bucket, key, aws_config):
    s3 = boto3.client('s3',
        aws_access_key_id=aws_config["access_key_id"],
        aws_secret_access_key=aws_config["secret_access_key"],
        region_name=aws_config["region"]
    )
    print(f"Downloading s3://{bucket}/{key}...")
    try:
        resp = s3.get_object(Bucket=bucket, Key=key)
        data = json.loads(resp['Body'].read().decode('utf-8'))
    except Exception as e:
        print(f"Error fetching from S3: {e}")
        return

    calls = []
    # Handle different Exotel JSON formats
    if isinstance(data, dict):
        if "Calls" in data:
            calls = data["Calls"]
        elif "Call" in data:
            calls = [data["Call"]]
        else:
            calls = [data]
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and "Call" in item:
                calls.append(item["Call"])
            else:
                calls.append(item)
                
    print(f"Found {len(calls)} calls in JSON. Upserting to PostgreSQL...")
    success, err = upsert_raw_exotel_data(calls)
    
    if success:
        print(f"✅ Successfully loaded {len(calls)} raw calls into PostgreSQL.")
    else:
        print(f"❌ Failed to load raw calls: {err}")

def load_local_json_to_postgres(json_path):
    print(f"Initializing database...")
    init_db()
    
    print(f"Loading raw data from: {json_path}")
    if not os.path.exists(json_path):
        print(f"Error: File {json_path} does not exist.")
        return
        
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
        
    calls = []
    if isinstance(data, dict):
        if "Calls" in data:
            calls = data["Calls"]
        elif "Call" in data:
            calls = [data["Call"]]
        else:
            calls = [data]
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and "Call" in item:
                calls.append(item["Call"])
            else:
                calls.append(item)
                
    print(f"Found {len(calls)} calls in JSON. Upserting to PostgreSQL...")
    success, err = upsert_raw_exotel_data(calls)
    
    if success:
        print(f"✅ Successfully loaded {len(calls)} raw calls into PostgreSQL.")
    else:
        print(f"❌ Failed to load raw calls: {err}")

def load_all_json_from_s3_prefix(bucket, prefix, aws_config):
    s3 = boto3.client('s3',
        aws_access_key_id=aws_config["access_key_id"],
        aws_secret_access_key=aws_config["secret_access_key"],
        region_name=aws_config["region"]
    )
    print(f"Listing objects in s3://{bucket}/{prefix}...")
    try:
        paginator = s3.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=bucket, Prefix=prefix)
        keys = []
        for page in pages:
            for obj in page.get('Contents', []):
                if obj['Key'].endswith('.json'):
                    keys.append(obj['Key'])
    except Exception as e:
        print(f"Error listing S3: {e}")
        return
        
    print(f"Found {len(keys)} JSON files. Starting import...")
    for key in keys:
        load_json_from_s3_to_postgres(bucket, key, aws_config)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Load raw Exotel JSON into Postgres.")
    parser.add_argument("--file", help="Path to local raw JSON file.")
    parser.add_argument("--s3-key", help="S3 Key for a single raw JSON file.")
    parser.add_argument("--s3-prefix", help="S3 Prefix to load all JSON files.")
    args = parser.parse_args()
    
    # Load secrets to set env vars for DB connection when not running in streamlit
    import tomllib
    try:
        with open(".streamlit/secrets.toml", "rb") as f:
            secrets = tomllib.load(f)
        if "postgres" in secrets:
            os.environ["POSTGRES_HOST"] = secrets["postgres"].get("host", "postgres")
            os.environ["POSTGRES_PORT"] = str(secrets["postgres"].get("port", 5432))
            os.environ["POSTGRES_DB"] = secrets["postgres"].get("dbname", "insyt_audit")
            os.environ["POSTGRES_USER"] = secrets["postgres"].get("user", "postgres")
            os.environ["POSTGRES_PASSWORD"] = secrets["postgres"].get("password", "")
    except Exception as e:
        print(f"Failed to load secrets.toml: {e}")

    init_db()
    
    if args.file:
        load_local_json_to_postgres(args.file)
    elif args.s3_key or args.s3_prefix:
        import tomllib
        try:
            with open(".streamlit/secrets.toml", "rb") as f:
                secrets = tomllib.load(f)
            aws = secrets["aws"]
            if args.s3_key:
                load_json_from_s3_to_postgres(aws["bucket_name"], args.s3_key, aws)
            elif args.s3_prefix:
                load_all_json_from_s3_prefix(aws["bucket_name"], args.s3_prefix, aws)
        except Exception as e:
            print(f"Failed to read AWS secrets: {e}")
    else:
        print("Please provide --file, --s3-key, or --s3-prefix")
