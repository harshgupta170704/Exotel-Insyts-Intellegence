import sys
sys.path.append(r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player")
from api_fetcher import transcribe_audio
import toml
secrets = toml.load(r'C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player\.streamlit\secrets.toml')
print("Testing transcription API...")
print(transcribe_audio(r"C:\Users\harsh\OneDrive\Desktop\test-both\cache\2026-01-29\2026-01-29_09-59-59_inbound_09618648818_to_09870380739_7cf8048d00d0b71e6f3d1ad01eda1a1t.mp3"))
