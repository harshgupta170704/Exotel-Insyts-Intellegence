import requests
import urllib.parse
from db_manager import upsert_raw_exotel_data

# Exotel API credentials retrieved from AWS Secrets
EXOTEL_API_KEY = "65ed3b67b584f8ccb9055eb12f6a4eab9e7972515dbe0f77"
EXOTEL_API_TOKEN = "4a0aa7b07293496787a82b44b30a03c97e7ae14d928fbd78"
EXOTEL_ACCOUNT_SID = "bombayshavingcompany"

def fetch_calls_from_exotel(start_date: str, end_date: str) -> list:
    """
    Fetches raw call JSONs from Exotel API for a specific date range.
    start_date, end_date should be strings in 'YYYY-MM-DD' format.
    """
    base_url = "https://api.exotel.com"
    
    # Format the Date Filter (Exotel uses 'gte' and 'lte' separated by ';')
    date_filter_raw = f"gte:{start_date} 00:00:00;lte:{end_date} 23:59:59"
    date_filter = urllib.parse.quote(date_filter_raw).replace("%20", "+")
    
    url = f"{base_url}/v1/Accounts/{EXOTEL_ACCOUNT_SID}/Calls.json?DateCreated={date_filter}&PageSize=100"
    
    auth = (EXOTEL_API_KEY, EXOTEL_API_TOKEN)
    calls = []
    
    while url:
        resp = requests.get(url, auth=auth, timeout=30)
        
        if resp.status_code != 200:
            raise Exception(f"Exotel API failed: {resp.status_code} {resp.text}")
            
        data = resp.json()
        page_calls = data.get("Calls", [])
        
        if not page_calls:
            break
            
        calls.extend(page_calls)
        
        # Check for pagination
        metadata = data.get("Metadata", {})
        next_page_uri = metadata.get("NextPageUri")
        
        if not next_page_uri:
            break
            
        # Parse 'After' from the next page uri to construct the next URL properly
        parsed_uri = urllib.parse.urlparse(next_page_uri)
        query_params = urllib.parse.parse_qs(parsed_uri.query)
        
        if "After" in query_params:
            after = query_params["After"][0]
            after_enc = urllib.parse.quote(after)
            url = f"{base_url}/v1/Accounts/{EXOTEL_ACCOUNT_SID}/Calls.json?DateCreated={date_filter}&PageSize=100&After={after_enc}"
        else:
            break

    return calls

def fetch_and_upsert_exotel_data(start_date: str, end_date: str):
    """
    Fetches data directly from Exotel and inserts it into PostgreSQL.
    """
    calls = fetch_calls_from_exotel(start_date, end_date)
    if calls:
        success, err = upsert_raw_exotel_data(calls)
        if not success:
            raise Exception(f"Failed to save data to PostgreSQL: {err}")
    return calls
