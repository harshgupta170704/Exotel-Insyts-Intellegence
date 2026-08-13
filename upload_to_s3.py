import os
import sys
import zipfile
import boto3
import toml
from datetime import datetime

# Setup paths
APP_DIR = r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player"
CACHE_DIR = r"C:\Users\harsh\OneDrive\Desktop\test-both\cache"

# Load AWS credentials from Streamlit secrets
secrets_path = os.path.join(APP_DIR, ".streamlit", "secrets.toml")
try:
    secrets = toml.load(secrets_path)
    aws_secrets = secrets.get("aws", {})
    bucket_name = aws_secrets.get("bucket_name")
    ak = aws_secrets.get("access_key_id")
    sk = aws_secrets.get("secret_access_key")
    rg = aws_secrets.get("region")
    callerdesk_prefix = aws_secrets.get("prefix", "CallerDesk/")
    exotel_prefix = aws_secrets.get("exotel_prefix", "exotel-processed/")
    
    if not callerdesk_prefix.endswith('/'): callerdesk_prefix += '/'
    if not exotel_prefix.endswith('/'): exotel_prefix += '/'
    
except Exception as e:
    print(f"Error loading secrets: {e}")
    sys.exit(1)

# Initialize S3 client
s3 = boto3.client('s3', aws_access_key_id=ak, aws_secret_access_key=sk, region_name=rg)

def create_zip_for_folder(folder_path, date_str):
    zip_filename = f"{date_str}.zip"
    zip_path = os.path.join(CACHE_DIR, zip_filename)
    
    # Compress the folder
    print(f"  Zipping {date_str} to {zip_path}...")
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, _, files in os.walk(folder_path):
            for file in files:
                file_path = os.path.join(root, file)
                # Keep the files at the root of the zip (not inside a nested date folder)
                arcname = os.path.relpath(file_path, folder_path)
                zipf.write(file_path, arcname)
    return zip_path

def upload_zip_to_s3(zip_path, date_str, prefix):
    year, month = date_str.split('-')[0], date_str.split('-')[1]
    s3_key = f"{prefix}archives/year={year}/month={month}/{date_str}.zip"
    
    print(f"  Uploading {date_str}.zip to S3 at {s3_key}...")
    try:
        s3.upload_file(zip_path, bucket_name, s3_key)
        print(f"  -> Successfully uploaded {date_str} to S3!")
        return True
    except Exception as e:
        print(f"  -> Failed to upload: {e}")
        return False

# Main execution
total_uploaded = 0
dates = sorted([d for d in os.listdir(CACHE_DIR) if len(d) == 10 and d[4] == '-'])

print(f"Found {len(dates)} dates in local cache to sync with S3.")

for date_str in dates:
    folder_path = os.path.join(CACHE_DIR, date_str)
    if not os.path.isdir(folder_path):
        continue
        
    print(f"\nProcessing {date_str}...")
    
    # Determine if it's Exotel or CallerDesk based on metadata file
    has_csv = os.path.exists(os.path.join(folder_path, "metadata.csv"))
    has_json = os.path.exists(os.path.join(folder_path, "metadata.json"))
    
    if has_csv:
        prefix = exotel_prefix
    elif has_json:
        prefix = callerdesk_prefix
    else:
        # If neither, we'll try callerdesk_prefix as fallback
        prefix = callerdesk_prefix
        
    try:
        # 1. Zip the folder
        zip_path = create_zip_for_folder(folder_path, date_str)
        
        # 2. Upload to S3
        success = upload_zip_to_s3(zip_path, date_str, prefix)
        
        if success:
            total_uploaded += 1
            
        # 3. Clean up the zip file locally to save disk space
        if os.path.exists(zip_path):
            os.remove(zip_path)
            
    except Exception as e:
        print(f"  -> Error processing {date_str}: {e}")

print(f"\nFinished! Successfully backed up {total_uploaded} out of {len(dates)} dates to S3.")
