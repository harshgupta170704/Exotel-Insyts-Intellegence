import boto3
import toml
import os

secrets_path = os.path.join("callerdesk-audio-player", ".streamlit", "secrets.toml")
with open(secrets_path, "r") as f:
    secrets = toml.load(f)

aws = secrets["aws"]
s3 = boto3.client("s3", aws_access_key_id=aws["access_key_id"], aws_secret_access_key=aws["secret_access_key"], region_name=aws["region"])
bucket = aws["bucket_name"]

def list_cd_analytics():
    try:
        paginator = s3.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=bucket, Prefix="CallerDesk/analytics/")
        for page in pages:
            if "Contents" in page:
                for obj in page["Contents"]:
                    print(f"Found: {obj['Key']}")
    except Exception as e:
        print(e)

list_cd_analytics()
