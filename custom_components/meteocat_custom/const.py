"""Constants for the Meteocat Custom integration."""

DOMAIN = "meteocat_custom"
VERSION = "1.2.1"

# API Base URLs
API_BASE_URL = "https://api.meteo.cat"
API_XEMA_URL = f"{API_BASE_URL}/xema/v1"
API_FORECAST_URL = f"{API_BASE_URL}/pronostic/v1"
API_FORECAST_DAILY_URL = f"{API_BASE_URL}/pronostic/v1/municipal"
API_QUOTA_URL = f"{API_BASE_URL}/quotes/v1/consum-actual"

# Config Keys
CONF_API_KEY = "api_key"
CONF_STATION_ID = "station_id"
CONF_TOWN_ID = "town_id"
CONF_STATION_NAME = "station_name"

# Update intervals (minutes)
# Monthly Meteocat limits: XEMA=750, Predicció=100, Quota=300
UPDATE_INTERVAL_XEMA = 90        # Observations every 90 min (~496/month <= 750)
UPDATE_INTERVAL_FORECAST = 960   # Hourly forecast every 16 hours (~47/month)
UPDATE_INTERVAL_DAILY = 1440     # Daily forecast every 24 hours (~31/month; total Predicció ~78/month <= 100)
QUOTA_CHECK_INTERVAL = 360       # Check quota every 6 hours (~124/month <= 300)

# Quota minimums (reserve tokens)
MIN_QUOTA_XEMA = 20
MIN_QUOTA_FORECAST = 5

# XEMA Variable Codes -> (name_es, unit, icon, device_class)
XEMA_VARIABLES = {
    32: ("Temperatura", "°C", "mdi:thermometer", "temperature"),
    33: ("Humedad Relativa", "%", "mdi:water-percent", "humidity"),
    34: ("Presión Atmosférica", "hPa", "mdi:gauge", "atmospheric_pressure"),
    35: ("Precipitación", "mm", "mdi:weather-rainy", "precipitation"),
    36: ("Irradiación Solar Global", "W/m²", "mdi:white-balance-sunny", "irradiance"),
    40: ("Temperatura Máxima", "°C", "mdi:thermometer-chevron-up", "temperature"),
    42: ("Temperatura Mínima", "°C", "mdi:thermometer-chevron-down", "temperature"),
    46: ("Velocidad del viento (escalar)", "m/s", "mdi:weather-windy", "wind_speed"),
    47: ("Dirección del viento (escalar)", "°", "mdi:compass", None),
    26: ("Velocidad del Viento", "m/s", "mdi:weather-windy", "wind_speed"),
    27: ("Dirección del Viento", "°", "mdi:compass", None),
    28: ("Racha de Viento", "m/s", "mdi:weather-windy-variant", None),
    56: ("Racha de Viento (10m)", "m/s", "mdi:weather-windy-variant", None),
    64: ("Nubosidad", "octas", "mdi:cloud", None),
}

# Forecast variable mapping
FORECAST_VARIABLES = {
    "temp": ("Temperatura Prevista", "°C", "mdi:thermometer", "temperature"),
    "tempXafogor": ("Sensación Térmica", "°C", "mdi:thermometer-lines", "temperature"),
    "humitat": ("Humedad Prevista", "%", "mdi:water-percent", "humidity"),
    "precipitacio": ("Precipitación Prevista", "mm", "mdi:weather-pouring", "precipitation"),
    "velVent": ("Viento Previsto", "km/h", "mdi:weather-windy", "wind_speed"),
    "dirVent": ("Dirección Viento Prevista", "°", "mdi:compass", None),
    "estatCel": ("Estado del Cielo", None, "mdi:weather-partly-cloudy", None),
}

# Sky state codes -> text and HA condition
SKY_STATES = {
    1: ("Cel serè", "sunny"),
    2: ("Cel serè nit", "clear-night"),
    3: ("Cel poc ennuvolat", "partlycloudy"),
    4: ("Cel poc ennuvolat nit", "partlycloudy"),
    5: ("Cel mig ennuvolat", "partlycloudy"),
    6: ("Cel mig ennuvolat nit", "partlycloudy"),
    7: ("Cel molt ennuvolat", "cloudy"),
    8: ("Cel molt ennuvolat nit", "cloudy"),
    9: ("Cel cobert", "cloudy"),
    10: ("Cel cobert nit", "cloudy"),
    11: ("Pluja feble", "rainy"),
    12: ("Pluja feble nit", "rainy"),
    13: ("Pluja moderada", "rainy"),
    14: ("Pluja moderada nit", "rainy"),
    15: ("Pluja forta", "pouring"),
    16: ("Pluja forta nit", "pouring"),
    17: ("Tempesta", "lightning-rainy"),
    18: ("Tempesta nit", "lightning-rainy"),
    19: ("Neu", "snowy"),
    20: ("Intervals de núvols", "partlycloudy"),
    21: ("Intervals de núvols nit", "partlycloudy"),
    22: ("Intervals de núvols amb pluja", "rainy"),
    23: ("Intervals de núvols amb pluja nit", "rainy"),
    24: ("Intervals de núvols amb tempesta", "lightning-rainy"),
    25: ("Boira", "fog"),
    26: ("Boirina", "fog"),
}
