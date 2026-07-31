import toml
with open(".streamlit/secrets.toml", "r") as f:
    secrets = toml.load(f)

aws = secrets.get("aws", {})
with open(".env", "w") as f:
    f.write(f"AWS_ACCESS_KEY_ID={aws.get('access_key_id', '')}\n")
    f.write(f"AWS_SECRET_ACCESS_KEY={aws.get('secret_access_key', '')}\n")
    f.write(f"AWS_REGION={aws.get('region', 'ap-south-1')}\n")
    f.write(f"ASPNETCORE_ENVIRONMENT=Production\n")
