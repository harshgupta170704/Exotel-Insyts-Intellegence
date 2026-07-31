import os
import boto3
from datetime import datetime, timedelta

from db_manager import init_db, upsert_analytics_to_postgres
from call_analyzer import download_daily_analytics_from_s3

def migrate_historical_data(days_back=60):
    print("Initializing Database...")
    init_db()
    
    try:
        import toml
        secrets = toml.load(".streamlit/secrets.toml")
        aws = secrets["aws"]
        s3 = boto3.client('s3', 
            aws_access_key_id=aws["access_key_id"], 
            aws_secret_access_key=aws["secret_access_key"],
            region_name=aws["region"]
        )
        bucket = aws["bucket_name"]
        prefix = aws["s3_prefix"]
        if not prefix.endswith('/'):
            prefix += '/'
    except Exception as e:
        print(f"Failed to load AWS secrets: {e}")
        return
        
    start_date = datetime.now() - timedelta(days=days_back)
    end_date = datetime.now()
    
    print(f"Starting migration from {start_date.strftime('%Y-%m-%d')} to {end_date.strftime('%Y-%m-%d')}...")
    
    current = start_date
    total_migrated = 0
    while current <= end_date:
        date_str = current.strftime("%Y-%m-%d")
        year = str(current.year)
        month = f"{current.month:02d}"
        
        analytics_list = download_daily_analytics_from_s3(s3, bucket, prefix, date_str, year, month)
        if analytics_list:
            success, err = upsert_analytics_to_postgres(date_str, analytics_list)
            if success:
                print(f"[{date_str}] ✅ Successfully migrated {len(analytics_list)} records.")
                total_migrated += len(analytics_list)
            else:
                print(f"[{date_str}] ❌ Failed to upsert: {err}")
        else:
            print(f"[{date_str}] ⏭️  No data found on S3.")
            
        current += timedelta(days=1)
        
    print(f"\n🎉 Migration Complete! Total records migrated: {total_migrated}")

if __name__ == "__main__":
    # We might need to install toml if not present
    try:
        import toml
    except ImportError:
        print("Please install toml to read secrets: pip install toml")
        exit(1)
        
    migrate_historical_data()
