from datetime import datetime
from zoneinfo import ZoneInfo

STATIONS = {
    "VSKP": "Visakhapatnam",
    "HYB": "Hyderabad",
    "NDLS": "New Delhi",
    "MMCT": "Mumbai Central",
    "HWH": "Howrah",
    "MAS": "Chennai Central",
    "SBC": "Bengaluru",
}

# Simulation schedules are expressed in Indian Standard Time.
TRAINS = {
    "12727": ("Godavari Express", "VSKP", "HYB", "17:20", "06:15", 1, {"SL": (30, 450), "3AC": (20, 1180)}),
    "12739": ("Garib Rath Express", "VSKP", "HYB", "20:40", "08:10", 1, {"3AC": (15, 890)}),
    "12951": ("Mumbai Rajdhani", "NDLS", "MMCT", "16:55", "08:35", 1, {"3AC": (20, 2450)}),
    "12301": ("Howrah Rajdhani", "NDLS", "HWH", "16:50", "09:55", 1, {"3AC": (20, 2550)}),
    "12007": ("Shatabdi Express", "MAS", "SBC", "06:00", "10:50", 0, {"CC": (20, 1050)}),
    "12841": ("Coromandel Express", "VSKP", "MAS", "13:00", "04:50", 1, {"SL": (12, 520), "3AC": (8, 1320)}),
}

CLASSES = {"SL": "Sleeper", "3AC": "AC 3 Tier", "CC": "AC Chair Car"}
BERTHS = {"SL": ("Lower", "Middle", "Upper", "Side lower"), "3AC": ("Lower", "Middle", "Upper", "Side lower"), "CC": ("Window", "Aisle")}


def today():
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()
