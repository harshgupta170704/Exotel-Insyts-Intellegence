import streamlit as st
import boto3
import json
import toml

with open(".streamlit/secrets.toml", "r") as f:
    secrets = toml.load(f)

aws_creds = secrets["aws"]
sm_client = boto3.client(
    'secretsmanager',
    aws_access_key_id=aws_creds["access_key_id"],
    aws_secret_access_key=aws_creds["secret_access_key"],
    region_name=aws_creds.get("region", "ap-south-1")
)
response = sm_client.get_secret_value(SecretId="insyt-intelligence-vault-development")
secrets_dict = json.loads(response['SecretString'])

for k, v in secrets_dict.items():
    print(f"Key: {k}")
