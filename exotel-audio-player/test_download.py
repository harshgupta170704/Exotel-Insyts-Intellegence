import json
import boto3
import urllib.request

s3 = boto3.client('s3', region_name='ap-south-1')
bucket_name = 'bsc-file-automation'
json_key = 'exotel-processed/year=2026/month=06/196205607099486d8351aac2fdafe551_20260614_20260614.json'

resp = s3.get_object(Bucket=bucket_name, Key=json_key)
records = json.loads(resp['Body'].read().decode('utf-8'))
records_with_audio = [r for r in records if r.get('RecordingUrl')]

print(f"Total records with audio: {len(records_with_audio)}")
for r in records_with_audio:
    url = r['RecordingUrl']
    sid = r['Sid']
    print(f"URL for {sid}: {url}")
    try:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=10) as response:
            audio_data = response.read()
            print(f"Downloaded {len(audio_data)} bytes for {sid}")
    except Exception as e:
        print(f"Failed to download audio for {sid}: {e}")
