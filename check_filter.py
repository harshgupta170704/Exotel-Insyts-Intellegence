import sys
sys.path.append(r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player")
sys.path.append(r"C:\Users\harsh\OneDrive\Desktop\test-both")
import datetime
from data_loader import load_all_analytics, scan_local_dates, scan_s3_dates
import boto3
import toml
import os

cache_dir = r"C:\Users\harsh\OneDrive\Desktop\test-both\cache"
APP_DIR = r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player"
secrets_path = os.path.join(APP_DIR, ".streamlit", "secrets.toml")
secrets = toml.load(secrets_path)
aws = secrets["aws"]
s3 = boto3.client('s3', aws_access_key_id=aws["access_key_id"], aws_secret_access_key=aws["secret_access_key"], region_name=aws["region"])

local_dates = scan_local_dates(cache_dir)
s3_dates = scan_s3_dates(s3, aws["bucket_name"], "exotel-processed/", "CallerDesk/")
date_strings = sorted(list(set([d["date"] for d in local_dates] + s3_dates)))

start_date = datetime.date(2026, 1, 1)
end_date = datetime.date(2026, 8, 7)

filtered_dates = [d for d in date_strings if start_date <= datetime.datetime.strptime(d, "%Y-%m-%d").date() <= end_date]
print(f"Filtered dates count: {len(filtered_dates)}")

df = load_all_analytics(cache_dir, date_filter=filtered_dates)
print(f"Total rows in df (filtered): {len(df)}")

df_no_filter = load_all_analytics(cache_dir)
print(f"Total rows in df (no filter): {len(df_no_filter)}")

# Show which dates are in df_no_filter but not in df
if not df_no_filter.empty and not df.empty:
    filtered_df_dates = set(df['date_str'].unique())
    all_df_dates = set(df_no_filter['date_str'].unique())
    missing = all_df_dates - filtered_df_dates
    print(f"Dates in DB but missing from filtered result: {missing}")

