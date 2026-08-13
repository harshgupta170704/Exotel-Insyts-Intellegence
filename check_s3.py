import boto3
import toml
import os

secrets_path = os.path.join("callerdesk-audio-player", ".streamlit", "secrets.toml")
with open(secrets_path, "r") as f:
    secrets = toml.load(f)

aws = secrets["aws"]
s3 = boto3.client("s3", aws_access_key_id=aws["access_key_id"], aws_secret_access_key=aws["secret_access_key"], region_name=aws["region"])
bucket = aws["bucket_name"]

try:
    response = s3.list_objects_v2(Bucket=bucket, Prefix="exotel-processed/analytics/year=2026/month=01/")
    print("S3 files for Jan 2026:")
    if "Contents" in response:
        for obj in response["Contents"]:
            print(obj["Key"])
    else:
        print("No files found in S3 for Jan 2026")
        
    response = s3.list_objects_v2(Bucket=bucket, Prefix="Exotel/analytics/")
    if "Contents" in response:
        print("\nS3 files under Exotel/:")
        for obj in response["Contents"]:
            print(obj["Key"])
except Exception as e:
    print(e)
