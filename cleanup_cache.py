import os
import json

cache_dir = r"C:\Users\harsh\OneDrive\Desktop\test-both\cache"
deleted_transcripts = 0
deleted_analysis = 0

print("Cleaning up corrupted files in cache...")

for root, dirs, files in os.walk(cache_dir):
    for file in files:
        path = os.path.join(root, file)
        
        if file.endswith("_transcript.txt"):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                if content == "API credits over" or content.startswith("Error") or content.startswith("Request failed"):
                    os.remove(path)
                    deleted_transcripts += 1
            except Exception:
                pass
                
        elif file.endswith("_analysis.json"):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                brief = data.get("brief_summary", "")
                if brief == "Call too short or unintelligible" or brief == "Failed to parse AI response" or not brief:
                    os.remove(path)
                    deleted_analysis += 1
            except Exception:
                pass

print(f"Cleanup Complete!")
print(f"Deleted Corrupted Transcripts: {deleted_transcripts}")
print(f"Deleted Corrupted AI Analysis: {deleted_analysis}")
