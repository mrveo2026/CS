import csv
import os

bin_database = {}

def load_bin_data(filename='bins.csv'):
    global bin_database
    if bin_database:
        return

    if not os.path.exists(filename):
        print(f"Error: {filename} file not found.")
        return

    try:
        with open(filename, mode='r', encoding='utf-8') as file:
            reader = csv.reader(file)
            for row in reader:
                if row:
                    bin_database[row[0]] = row
    except Exception as e:
        print(f"Error loading CSV: {e}")

def get_flag_emoji(country_code):
    if not country_code: return "🌐"
    try:
        return "".join(chr(127397 + ord(c)) for c in country_code.upper())
    except:
        return "🌐"

def bin_result(cc: str) -> str:
    if not bin_database:
        load_bin_data()

    bin_code = cc[:6]
    data = bin_database.get(bin_code)

    if not data:
        return "Unknown BIN"

    brand = data[1] if len(data) > 1 else "unknown"
    card_type = data[2] if len(data) > 2 else "unknown"
    level = data[3] if len(data) > 3 else ""
    bank_name = data[4] if len(data) > 4 else "unknown"
    country_code = data[7] if len(data) > 7 else ""
    country_name = data[9] if len(data) > 9 else "unknown"
    
    country_flag = get_flag_emoji(country_code)
    full_type = f"{brand} - {card_type} ({level})".strip()

    return f"{bank_name} - {country_name} ({country_flag})\n{full_type}\n"
