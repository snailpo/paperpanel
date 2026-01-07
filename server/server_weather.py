#!/usr/bin/env python3
"""
Server-side weather fetching
Extracted from task_manager.py
"""

import json
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import Dict, Optional, Tuple


def get_location_from_ip() -> Optional[Tuple[float, float]]:
    """Get location (lat, lon) from IP address using free IP geolocation service"""
    try:
        # Use ip-api.com (free, no API key required, 45 requests/minute)
        url = "http://ip-api.com/json/?fields=status,lat,lon"
        with urllib.request.urlopen(url, timeout=5) as response:
            data = json.loads(response.read().decode())
            if data.get("status") == "success":
                lat = data.get("lat")
                lon = data.get("lon")
                if lat and lon:
                    print(f"📍 Location detected from IP: {lat}, {lon}")
                    return (lat, lon)
    except Exception as e:
        print(f"Warning: Could not get location from IP: {e}")
    return None


def get_timezone_from_ip() -> Optional[str]:
    """Get timezone from IP address using free IP geolocation service"""
    try:
        # Use ip-api.com (free, no API key required, 45 requests/minute)
        # Request timezone field
        url = "http://ip-api.com/json/?fields=status,timezone"
        with urllib.request.urlopen(url, timeout=5) as response:
            data = json.loads(response.read().decode())
            if data.get("status") == "success":
                timezone = data.get("timezone")
                if timezone:
                    print(f"🕐 Timezone detected from IP: {timezone}")
                    return timezone
    except Exception as e:
        print(f"Warning: Could not get timezone from IP: {e}")
    return None


def get_weather_data(api_key: str, city: str = "", units: str = "imperial", 
                     cache_file: Optional[Path] = None) -> Optional[Dict]:
    """
    Fetch weather data from OpenWeatherMap API
    
    Args:
        api_key: OpenWeatherMap API key
        city: City name (optional, uses IP geolocation if not provided)
        units: Temperature units ("imperial" for Fahrenheit, "metric" for Celsius)
        cache_file: Optional path to cache file
    
    Returns:
        Dictionary with weather data or None if error
    """
    if not api_key:
        return None
    
    # Check cache first (weather updates every 10 minutes)
    if cache_file and cache_file.exists():
        try:
            cache_data = json.loads(cache_file.read_text(encoding="utf-8"))
            cache_time = cache_data.get("timestamp", 0)
            # Use cached data if less than 10 minutes old
            if time.time() - cache_time < 600:
                return cache_data.get("data")
        except:
            pass
    
    try:
        from urllib.parse import quote_plus
        
        # Build API URL - use city if provided, otherwise use IP geolocation
        if city:
            # Use city name
            city_encoded = quote_plus(city)
            url = f"http://api.openweathermap.org/data/2.5/weather?q={city_encoded}&appid={api_key}&units={units}"
        else:
            # Use IP-based geolocation
            location = get_location_from_ip()
            if not location:
                print("Warning: No city configured and could not get location from IP")
                return None
            lat, lon = location
            url = f"http://api.openweathermap.org/data/2.5/weather?lat={lat}&lon={lon}&appid={api_key}&units={units}"
        
        # Get current weather
        with urllib.request.urlopen(url, timeout=5) as response:
            current_data = json.loads(response.read().decode())
            
            # Get coordinates from current weather response
            coord = current_data.get("coord", {})
            lat = coord.get("lat")
            lon = coord.get("lon")
            
            # Get forecast for daily high/low temperatures
            forecast_data = None
            if lat and lon:
                try:
                    forecast_url = f"http://api.openweathermap.org/data/2.5/forecast?lat={lat}&lon={lon}&appid={api_key}&units={units}"
                    with urllib.request.urlopen(forecast_url, timeout=5) as forecast_response:
                        forecast_data = json.loads(forecast_response.read().decode())
                except Exception as e:
                    print(f"Warning: Could not fetch forecast: {e}")
            
            # Combine current weather with forecast data
            combined_data = current_data.copy()
            if forecast_data:
                combined_data["forecast"] = forecast_data
            
            # Cache the result
            if cache_file:
                cache_data = {
                    "timestamp": time.time(),
                    "data": combined_data
                }
                cache_file.write_text(json.dumps(cache_data, indent=2), encoding="utf-8")
            
            return combined_data
    except Exception as e:
        print(f"Warning: Could not fetch weather: {e}")
        return None

