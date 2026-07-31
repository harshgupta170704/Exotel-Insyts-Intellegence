import requests, tomllib, os

with open('.streamlit/secrets.toml', 'rb') as f:
    s = tomllib.load(f)

key = s.get('elevenlabs_api_key')

# Try transcription on one untranscribed MP3
batch = '/app/downloads/2026-01-02'
untranscribed = []
for mp3 in sorted(os.listdir(batch)):
    if mp3.endswith('.mp3'):
        t_path = os.path.join(batch, f"{mp3}_transcript.txt")
        if not os.path.exists(t_path):
            untranscribed.append(mp3)

print(f"Total MP3 without transcript: {len(untranscribed)}")
print(f"Testing with: {untranscribed[0]}")

file_path = os.path.join(batch, untranscribed[0])
url = 'https://api.elevenlabs.io/v1/speech-to-text'
headers = {'xi-api-key': key}
data = {'model_id': 'scribe_v2'}
with open(file_path, 'rb') as audio_f:
    files = {'file': audio_f}
    resp = requests.post(url, headers=headers, data=data, files=files, timeout=30)

print(f"Status: {resp.status_code}")
print(f"Response: {resp.text[:500]}")
