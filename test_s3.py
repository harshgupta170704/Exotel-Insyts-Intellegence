import boto3
import toml

secrets = toml.load(r'C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player\.streamlit\secrets.toml')['aws']
s3 = boto3.client('s3',
    aws_access_key_id=secrets['access_key_id'],
    aws_secret_access_key=secrets['secret_access_key'],
    region_name=secrets['region']
)

try:
    obj = s3.get_object(Bucket=secrets['bucket_name'], Key=f"{secrets['prefix']}transcripts/year=2026/month=01/7cf8048d00d0b71e6f3d1ad01eda1a1t_transcript.txt")
    print("Found in S3:", obj['Body'].read().decode('utf-8')[:100])
except Exception as e:
    print("Not found in S3:", str(e))
