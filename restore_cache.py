import os
import shutil
import json

source_dirs = [
    r"C:\Users\harsh\Downloads\Insyt-Unified-Cache",
    r"C:\Users\harsh\Downloads\Harsh-exotel",
    r"C:\Users\harsh\Downloads\Harsh-callerdesk"
]

dest_dir = r"C:\Users\harsh\OneDrive\Desktop\test-both\cache"

print("Scanning Downloads for valid transcripts and analysis...")

transcripts_copied = 0
analysis_copied = 0
metadata_copied = 0

for s_dir in source_dirs:
    if not os.path.exists(s_dir):
        continue
    for root, dirs, files in os.walk(s_dir):
        # Determine the date folder name (e.g., "2026-01-02")
        date_folder = os.path.basename(root)
        if not (date_folder.startswith("2026-") and len(date_folder) == 10):
            continue
            
        target_date_dir = os.path.join(dest_dir, date_folder)
        os.makedirs(target_date_dir, exist_ok=True)
        
        for file in files:
            source_path = os.path.join(root, file)
            target_path = os.path.join(target_date_dir, file)
            
            if file == "metadata.csv":
                if not os.path.exists(target_path):
                    shutil.copy2(source_path, target_path)
                    metadata_copied += 1
                continue
                
            if file.endswith("_transcript.txt"):
                try:
                    with open(source_path, 'r', encoding='utf-8') as f:
                        content = f.read().strip()
                    if content and content != "API credits over" and not content.startswith("Error"):
                        shutil.copy2(source_path, target_path)
                        transcripts_copied += 1
                except Exception:
                    pass
                    
            elif file.endswith("_analysis.json"):
                try:
                    with open(source_path, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    brief = data.get("brief_summary", "")
                    if brief and brief != "Call too short or unintelligible" and brief != "Failed to parse AI response" and brief != "No summary available":
                        shutil.copy2(source_path, target_path)
                        analysis_copied += 1
                except Exception:
                    pass

print(f"Restore Complete!")
print(f"Transcripts Restored: {transcripts_copied}")
print(f"AI Analysis Restored: {analysis_copied}")
print(f"Metadata Restored: {metadata_copied}")
