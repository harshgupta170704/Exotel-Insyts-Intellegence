import json
import re

# The definitive list of the 11 Product Categories
PRODUCT_CATEGORIES = [
    "Shaving Products",
    "Beard Care",
    "Trimmers & Grooming Devices",
    "Face Care / Skincare",
    "Bath & Body",
    "Fragrances",
    "Hair Care",
    "Hair Removal",
    "Grooming Kits & Gift Sets",
    "Men's Grooming Combos",
    "Women's Products",
    "No Product Mentioned"
]

# Semantic Keyword Mapping for fast categorization
SEMANTIC_MAP = {
    "Shaving Products": ["shave", "shaving", "razor", "blade", "foam", "gel", "aftershave", "senzi", "cartridge"],
    "Beard Care": ["beard", "oil", "balm", "growth", "mustache"],
    "Trimmers & Grooming Devices": ["trimmer", "clipper", "shaver", "machine", "groomer", "power play", "legend", "omniblade"],
    "Face Care / Skincare": ["face wash", "scrub", "skincare", "skin", "moisturizer", "acne", "pimple", "coffee face wash"],
    "Bath & Body": ["soap", "body wash", "lotion", "shower", "bath"],
    "Fragrances": ["perfume", "fragrance", "cologne", "deo", "deodorant", "veleno", "mexico", "amber"],
    "Hair Care": ["shampoo", "conditioner", "hair oil", "hair mask", "hair fall"],
    "Hair Removal": ["hair removal", "wax", "strip", "depilatory", "epilator"],
    "Grooming Kits & Gift Sets": ["kit", "gift", "set", "combo box", "gift set"],
    "Men's Grooming Combos": ["combo", "bundle", "pack of"],
    "Women's Products": ["women", "lady", "female", "defuzz", "bikini"],
}

def clean_text(text):
    if not text:
        return ""
    # Remove special characters, convert to lowercase
    text = re.sub(r'[^a-zA-Z0-9\s]', ' ', text.lower())
    return text.strip()

def semantically_map_product(raw_product_string):
    """
    Takes any raw, messy product mention (e.g., "Power Play Nexa Beard Trimmer", "Coffee Face Wash")
    and maps it to one of the 11 definitive categories using semantic keyword mapping.
    """
    if not raw_product_string or raw_product_string.strip().lower() in ["none", "null", "no product mentioned", "n/a", "others", "cant classify"]:
        return "No Product Mentioned"

    # 1. Exact match check (if it's already one of the 11 categories)
    for category in PRODUCT_CATEGORIES:
        if raw_product_string.lower() == category.lower():
            return category

    cleaned_product = clean_text(raw_product_string)
    words = set(cleaned_product.split())

    # 2. Semantic Keyword Matching (weighted score based on keyword hits)
    best_match = "No Product Mentioned"
    highest_score = 0

    for category, keywords in SEMANTIC_MAP.items():
        score = 0
        for keyword in keywords:
            if keyword in cleaned_product:
                # If exact word match, give higher score
                if keyword in words:
                    score += 2
                else:
                    score += 1
        
        if score > highest_score:
            highest_score = score
            best_match = category

    # 3. Specific overrides based on common complex inputs
    if "trimmer" in cleaned_product and "combo" in cleaned_product:
        return "Men's Grooming Combos"
    if "perfume" in cleaned_product and "trimmer" in cleaned_product:
        return "Grooming Kits & Gift Sets"

    # Return the best semantic match, or default to No Product Mentioned if no keywords hit
    if highest_score > 0:
        return best_match
    
    return "No Product Mentioned"

# ==========================================
# Example Usage / Test Cases
# ==========================================
if __name__ == "__main__":
    test_cases = [
        "Power Groomer 11 in 1 trimmer",
        "Coffee Face Wash",
        "Veleno perfume",
        "Head Shaver Pro trimmer head",
        "Bum Bum Amber Perfume and Power Groomer Full Body Trimmer",
        "Senzi Smart Razor cartridge",
        "my package is missing",
        "trimmer"
    ]

    print(f"{'RAW PRODUCT INPUT':<60} | {'MAPPED CATEGORY'}")
    print("-" * 100)
    for raw in test_cases:
        mapped = semantically_map_product(raw)
        print(f"{raw:<60} | {mapped}")
