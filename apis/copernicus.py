# apis/copernicus.py

import requests

OVERPASS_MIRRORS = [
    "https://overpass.openstreetmap.fr/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

HEADERS = {
    "User-Agent": "Boseman/1.0 (https://github.com/ayomide20000005/Boseman)",
    "Accept": "application/json",
    "Content-Type": "application/x-www-form-urlencoded",
}


def _sample_bbox(bbox: dict) -> dict:
    """
    Create a bounded ~16km x 16km sampling box centered on the location
    so Overpass queries stay fast and consistent across small and large cities.
    """
    center_lat = (bbox["min_lat"] + bbox["max_lat"]) / 2.0
    center_lng = (bbox["min_lng"] + bbox["max_lng"]) / 2.0

    half_lat = min(max(abs(bbox["max_lat"] - bbox["min_lat"]) / 2.0, 0.05), 0.08)
    half_lng = min(max(abs(bbox["max_lng"] - bbox["min_lng"]) / 2.0, 0.05), 0.08)

    return {
        "min_lat": center_lat - half_lat,
        "max_lat": center_lat + half_lat,
        "min_lng": center_lng - half_lng,
        "max_lng": center_lng + half_lng,
    }


def get_copernicus_data(query: str, bbox: dict = None) -> dict | None:
    try:
        if not bbox:
            return {
                "source":        "OSM Overpass",
                "query":         query,
                "message":       "No bounding box provided",
                "features":      [],
                "urban_percent": 0.0,
            }

        adjusted = _sample_bbox(bbox)

        min_lat = adjusted["min_lat"]
        min_lng = adjusted["min_lng"]
        max_lat = adjusted["max_lat"]
        max_lng = adjusted["max_lng"]

        overpass_query = f"""
        [out:json][timeout:15];
        (
          way["landuse"="residential"]({min_lat},{min_lng},{max_lat},{max_lng});
          way["landuse"="commercial"]({min_lat},{min_lng},{max_lat},{max_lng});
          way["landuse"="industrial"]({min_lat},{min_lng},{max_lat},{max_lng});
          way["landuse"="retail"]({min_lat},{min_lng},{max_lat},{max_lng});
          way["landuse"="construction"]({min_lat},{min_lng},{max_lat},{max_lng});
        );
        out count;
        """

        data = None
        last_error = None

        for mirror in OVERPASS_MIRRORS:
            try:
                response = requests.post(
                    mirror,
                    headers=HEADERS,
                    data={"data": overpass_query},
                    timeout=15,
                )
                response.raise_for_status()
                content_type = response.headers.get("Content-Type", "")
                if "json" not in content_type and not response.text.lstrip().startswith("{"):
                    last_error = f"Non-JSON response from {mirror}"
                    continue
                data = response.json()
                break
            except Exception as e:
                last_error = str(e)
                continue

        if data is None:
            raise Exception(f"All OSM Overpass mirrors failed ({last_error})")

        total_count = 0
        elements = data.get("elements", [])

        for element in elements:
            if element.get("type") == "count":
                tags = element.get("tags", {})
                total_count = int(tags.get("total", 0))
                break

        if total_count == 0 and elements:
            total_count = len([e for e in elements if e.get("type") in ("way", "node", "relation")])

        # Scale: 0 = 0%, 500+ urban landuse polygons = 100%
        urban_percent = round(min(total_count / 500 * 100, 100), 2)

        return {
            "source":        "OSM Overpass",
            "query":         query,
            "description":   "OpenStreetMap urban land use and density data",
            "features":      elements,
            "total_count":   total_count,
            "urban_percent": urban_percent,
        }

    except requests.exceptions.Timeout:
        raise Exception("OSM Overpass request timed out")
    except requests.exceptions.ConnectionError:
        raise Exception("Could not connect to OSM Overpass API")
    except requests.exceptions.HTTPError as e:
        raise Exception(f"OSM Overpass HTTP error: {str(e)}")
    except Exception as e:
        raise Exception(f"OSM Overpass error: {str(e)}")
