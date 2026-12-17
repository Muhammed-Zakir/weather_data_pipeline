from pathlib import Path
import random
import requests
import json, os
from datetime import datetime, timezone
import time

BASE_DIR = Path(__file__).resolve().parent
LANDING_DIR = BASE_DIR / "landing"

url = 'https://api.open-meteo.com/v1/forecast'
params = {
    'latitude': 6.9271,
    'longitude': 79.8612,
    'timezone': 'auto',
    'current': 'temperature_2m,relative_humidity_2m,apparent_temperature,is_day,'
    'wind_speed_10m,wind_direction_10m,wind_gusts_10m,precipitation,rain,showers,'
    'snowfall,weather_code,cloud_cover,pressure_msl,surface_pressure'
}


def save_raw(data: dict, landing_dir: Path = LANDING_DIR) -> Path:
    os.makedirs(landing_dir, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    final_path = landing_dir / f"weather_{ts}.json"
    tmp_path = final_path.with_suffix(".tmp")

    with open(tmp_path, "w") as f:
        json.dump(data, f)

    os.replace(tmp_path, final_path)  # atomic on POSIX systems
    return final_path


def is_retryable(exc):
    if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        return True
    if isinstance(exc, requests.HTTPError):
        status = exc.response.status_code
        return status == 429 or 500 <= status < 600
    return False


def fetch_with_retry(url, params=None, max_attempts=3):
    attempt = 0
    while attempt < max_attempts:
        try:
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()  # Raise an exception for HTTP errors
            return response
        except requests.RequestException as e:
            if not is_retryable(e):
                raise  # fail fast, no point retrying
            attempt += 1
            if attempt >= max_attempts:
                raise  # Re-raise the last exception if max attempts reached
            else:
                retry_after = getattr(e, "response", None)
                if retry_after and retry_after.headers.get("Retry-After"):
                    wait_time = int(retry_after.headers["Retry-After"])
                else:
                    wait_time = (2 ** attempt) + random.uniform(0, 1)  # Exponential backoff with jitter
                print(f"Attempt {attempt} failed: {e}. Retrying in {wait_time:.2f} seconds...")
                time.sleep(wait_time)


try:
    r = fetch_with_retry(url, params=params, max_attempts=5)
except requests.RequestException as e:
    print(f"Fetch failed: {e}")
else:
    data = r.json()
    saved_path = save_raw(data)
    print(f"Weather data saved to {saved_path}")