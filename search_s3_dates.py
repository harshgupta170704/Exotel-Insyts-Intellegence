import boto3
import toml
import os

secrets_path = os.path.join("callerdesk-audio-player", ".streamlit", "secrets.toml")
with open(secrets_path, "r") as f:
    secrets = toml.load(f)

aws = secrets["aws"]
s3 = boto3.client("s3", aws_access_key_id=aws["access_key_id"], aws_secret_access_key=aws["secret_access_key"], region_name=aws["region"])
bucket = aws["bucket_name"]

def list_s3(prefix):
    print(f"\nListing {prefix}:")
    try:
        paginator = s3.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=bucket, Prefix=prefix)
        found = False
        for page in pages:
            if "Contents" in page:
                found = True
                for obj in page["Contents"]:
                    if "2026-06-21" in obj["Key"] or "2026-01-12" in obj["Key"]:
                        print(obj["Key"])
        if not found:
            print("No matching files found.")
    except Exception as e:
        print(e)

list_s3("Exotel/")
list_s3("exotel-processed/")
list_s3("CallerDesk/")
