import os
import json

desktop = r"C:\Users\harsh\OneDrive\Desktop"
valid_found = []
total_found = 0

print("Scanning for valid transcripts & analysis on Desktop...")

for root, dirs, files in os.walk(desktop):
    if ".git" in root or "node_modules" in root or "postgres" in root:
        continue
    for file in files:
        if file.endswith("_analysis.json") or file == "call_analytics.json":
            total_found += 1
            path = os.path.join(root, file)
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                
                # Check if it's a valid analysis (not the empty placeholder)
                if isinstance(data, dict):
                    brief = data.get("brief_summary", "")
                    if brief and brief != "Call too short or unintelligible" and brief != "Failed to parse AI response" and brief != "No summary available":
                        valid_found.append(path)
            except Exception:
                pass
        
        elif file.endswith("_transcript.txt"):
            path = os.path.join(root, file)
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                if content and content != "API credits over" and not content.startswith("Error"):
                    valid_found.append(path)
            except Exception:
                pass

print(f"Total analysis/transcript files found: {total_found}")
print(f"Total VALID (non-corrupted) files found: {len(valid_found)}")

if valid_found:
    print("Example valid files:")
    for v in valid_found[:10]:
        print(v)
