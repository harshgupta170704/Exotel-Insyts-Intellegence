import boto3, json

s3 = boto3.client('s3',
    aws_access_key_id='YOUR_AWS_ACCESS_KEY_ID',
    aws_secret_access_key='YOUR_AWS_SECRET_ACCESS_KEY',
    region_name='ap-south-1'
)

resp = s3.get_object(Bucket='bsc-file-automation',
    Key='exotel-processed/year=2026/month=06/4a90eabe411348efb55ff0855abb2338_20260611_20260611.json')
data = json.loads(resp['Body'].read())

durations = [r['Duration'] for r in data]
print(f"Total records: {len(data)}")
print(f"Avg duration: {sum(durations)/len(durations):.1f}s")
print(f"Max duration: {max(durations)}s")
print(f"Calls > 10s: {sum(1 for d in durations if d > 10)}")
print(f"Calls > 30s: {sum(1 for d in durations if d > 30)}")
print(f"Calls = 0s: {sum(1 for d in durations if d == 0)}")
print(f"RecordingUrl empty: {sum(1 for r in data if not r.get('RecordingUrl'))}")
print(f"RecordingUrl present: {sum(1 for r in data if r.get('RecordingUrl'))}")

# Check the Exotel recording API pattern - maybe we need to construct the URL
for r in data[:3]:
    print(f"\nSid: {r['Sid']}, Duration: {r['Duration']}s, RecordingUrl: '{r.get('RecordingUrl', '')}'")
    # Exotel recording URL pattern
    sid = r['Sid']
    print(f"  Expected URL: https://api.exotel.com/v1/Accounts/bombayshavingcompany/Calls/{sid}/Recordings.json")
