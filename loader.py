import json
import os
from pathlib import Path
from datetime import datetime
import sqlite3
from importlib.metadata import files

http_status = 200

BASE_DIR = Path(__file__).resolve().parent
LANDING_DIR = BASE_DIR / "landing"
DB_PATH = BASE_DIR / "weather.db"

location_insert_query = """
    INSERT OR IGNORE INTO locations (location_id, latitude, longitude, elevation, timezone, timezone_abbreviation, utc_offset) 
    VALUES (?, ?, ?, ?, ?, ?, ?)
"""
weather_data_insert_query = """
    INSERT OR IGNORE INTO weather_data (observation_time, location_id, temperature, apparent_temperature, relative_humidity, is_day, wind_speed, wind_direction, wind_gusts, precipitation, rain, showers, snowfall, weather_code, cloud_cover, pressure_msl, surface_pressure)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""
loaded_files_insert_query = """
    INSERT INTO loaded_files (filename, loaded_at) VALUES (?, ?)
"""
audit_log_insert_query = """
    INSERT INTO audit_log (fetch_time, filename, generation_time_ms, observation_interval, http_status) VALUES (?, ?, ?, ?, ?)
"""


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def list_files_not_loaded(LANDING_DIR, loaded_files):
    files = []
    for item in Path(LANDING_DIR).glob("*.json"):
        files.append(item.name)
    db_files = {row[0] for row in loaded_files}
    files_not_in_db = [f for f in files if f not in db_files]
    return files_not_in_db


def insert_loaded_file(conn, files_not_in_db):
    for file_name in files_not_in_db:
        file_path = LANDING_DIR / file_name

        if file_path.exists():
            base_name, _ = os.path.splitext(file_name)
            timestamp_str = base_name.split("_")[1]
            fetch_time = datetime.strptime(timestamp_str, "%Y%m%dT%H%M%SZ")
            loaded_at = datetime.now().isoformat()
            
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)

                    location_id = (f"{data.get('latitude', 0):.4f}_{data.get('longitude', 0):.4f}")
                    current = data["current"]
                    
                    try:
                        cursor = conn.cursor()
                        conn.execute("BEGIN TRANSACTION;")

                        location_record_values = (
                            location_id,
                            data.get("latitude", 0),
                            data.get("longitude", 0),
                            data.get("elevation", 0),
                            data.get("timezone"),
                            data.get("timezone_abbreviation"),
                            data.get("utc_offset_seconds"),
                        )
                        cursor.execute(location_insert_query, location_record_values)

                        weather_record_values = (
                            current.get("time"),
                            location_id,
                            current.get("temperature_2m"),
                            current.get("apparent_temperature"),
                            current.get("relative_humidity_2m"),
                            current.get("is_day"),
                            current.get("wind_speed_10m"),
                            current.get("wind_direction_10m"),
                            current.get("wind_gusts_10m"),
                            current.get("precipitation"),
                            current.get("rain"),
                            current.get("showers"),
                            current.get("snowfall"),
                            current.get("weather_code"),
                            current.get("cloud_cover"),
                            current.get("pressure_msl"),
                            current.get("surface_pressure"),
                        )
                        cursor.execute(weather_data_insert_query, weather_record_values)

                        loaded_files_record_values = (file_name, loaded_at)
                        cursor.execute(loaded_files_insert_query, loaded_files_record_values)

                        audit_log_record_values = (
                            fetch_time,
                            file_name,
                            data.get("generationtime_ms"),
                            current.get("interval"),
                            http_status,
                        )
                        cursor.execute(audit_log_insert_query, audit_log_record_values)

                        conn.commit()
                        print("Transaction committed successfully. All 4 tables updated.")

                    except sqlite3.Error as e:
                        conn.rollback()
                        print(f"Transaction failed! Rolling back all changes. Error: {e}")

                    print(f"Successfully opened: {file_name}")
                
            except json.JSONDecodeError:
                print(f"Error: {file_name} is not a valid JSON file.")


def main():
    try:
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT filename FROM loaded_files")
        loaded_files = cursor.fetchall()

        files_not_in_db = list_files_not_loaded(LANDING_DIR, loaded_files)
        insert_loaded_file(conn, files_not_in_db)
        if not files_not_in_db:
            print("No new files to load.")
    except sqlite3.Error as e:
        print(f"Database error: {e}")
    finally:
        cursor.close()
        conn.close()
        
        
if __name__ == "__main__":
    main()