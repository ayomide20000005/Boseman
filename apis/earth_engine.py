# apis/earth_engine.py

import math
import struct
import zlib
import requests

TILE_BASE_URL = "https://tiles.globalforestwatch.org/umd_tree_cover_loss/latest/tcd_30"

HEADERS = {
    "User-Agent": "Boseman/1.0 (urban snake displacement search engine)",
}


def _latlon_to_tile(lat: float, lon: float, zoom: int) -> tuple[int, int]:
    """Convert latitude/longitude to XYZ slippy map tile coordinates."""
    lat = max(min(lat, 85.0511), -85.0511)
    n = 2 ** zoom
    x = int((lon + 180.0) / 360.0 * n) % n
    lat_rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    y = max(0, min(y, n - 1))
    return x, y


def _tile_area_ha(lat: float, zoom: int) -> float:
    """Approximate ground area of one Web Mercator tile in hectares."""
    earth_circumference_m = 40075016.686
    tile_width_m = (earth_circumference_m * math.cos(math.radians(lat))) / (2 ** zoom)
    return (tile_width_m * tile_width_m) / 10000.0


def _count_loss_pixels(png_bytes: bytes) -> tuple[int, int]:
    """
    Pure-stdlib PNG decoder for GFW umd_tree_cover_loss RGBA tiles.
    Returns (loss_pixels, total_pixels).
    """
    if len(png_bytes) < 8 or png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG response from Global Forest Watch tiles")

    pos = 8
    idat = bytearray()
    width = height = bit_depth = color_type = 0

    while pos < len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos:pos + 4])[0]
        ctype = png_bytes[pos + 4:pos + 8]
        chunk = png_bytes[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type = struct.unpack(">IIBB", chunk[:10])
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break

    if width == 0 or height == 0:
        return 0, 0

    raw = zlib.decompress(bytes(idat))
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color_type)
    if channels is None or bit_depth != 8:
        raise ValueError(f"Unsupported PNG format (color_type={color_type}, bit_depth={bit_depth})")

    bpp = channels
    stride = width * bpp
    prev = bytearray(stride)
    loss_px = 0
    i = 0

    for _ in range(height):
        filt = raw[i]
        i += 1
        row = bytearray(raw[i:i + stride])
        i += stride

        if filt == 1:  # Sub
            for x in range(bpp, stride):
                row[x] = (row[x] + row[x - bpp]) & 0xFF
        elif filt == 2:  # Up
            for x in range(stride):
                row[x] = (row[x] + prev[x]) & 0xFF
        elif filt == 3:  # Average
            for x in range(stride):
                a = row[x - bpp] if x >= bpp else 0
                row[x] = (row[x] + ((a + prev[x]) >> 1)) & 0xFF
        elif filt == 4:  # Paeth
            for x in range(stride):
                a = row[x - bpp] if x >= bpp else 0
                b = prev[x]
                c = prev[x - bpp] if x >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[x] = (row[x] + pr) & 0xFF

        if bpp == 4:
            for p in range(3, stride, 4):
                if row[p] > 0:
                    loss_px += 1
        elif bpp == 3:
            for p in range(0, stride, 3):
                if row[p] or row[p + 1] or row[p + 2]:
                    loss_px += 1
        else:
            for p in range(0, stride, bpp):
                if row[p] > 0:
                    loss_px += 1

        prev = row

    return loss_px, width * height


def get_earth_engine_data(query: str, bbox: dict = None) -> dict | None:
    """
    Fetch Hansen/UMD tree cover loss data from the public keyless
    Global Forest Watch tile service (tcd_30) covering the location bbox.
    """
    try:
        if not bbox:
            return None

        center_lat = (bbox["min_lat"] + bbox["max_lat"]) / 2.0
        center_lng = (bbox["min_lng"] + bbox["max_lng"]) / 2.0
        zoom = 10  # ~38 km x 38 km tile capturing city + surrounding habitat

        x, y = _latlon_to_tile(center_lat, center_lng, zoom)
        url = f"{TILE_BASE_URL}/{zoom}/{x}/{y}.png"

        response = requests.get(url, headers=HEADERS, timeout=15)

        # 404 or 204 means no tree cover loss data in this tile (e.g., desert/ocean)
        if response.status_code in (204, 404):
            return {
                "source":              "GlobalForestWatch",
                "description":         "Hansen/UMD tree cover loss data (GFW public tiles)",
                "forest_loss_percent": 0.0,
                "total_loss_ha":       0.0,
                "total_cover_ha":      0.0,
            }

        response.raise_for_status()
        loss_px, total_px = _count_loss_pixels(response.content)

        if total_px == 0:
            forest_loss_percent = 0.0
        else:
            forest_loss_percent = round(min((loss_px / total_px) * 100.0, 100.0), 2)

        tile_ha = _tile_area_ha(center_lat, zoom)
        total_loss_ha = round(tile_ha * (forest_loss_percent / 100.0), 2)

        return {
            "source":              "GlobalForestWatch",
            "description":         "Hansen/UMD tree cover loss data (GFW public tiles)",
            "forest_loss_percent": forest_loss_percent,
            "total_loss_ha":       total_loss_ha,
            "total_cover_ha":      round(tile_ha, 2),
        }

    except requests.exceptions.Timeout:
        raise Exception("Global Forest Watch request timed out")
    except requests.exceptions.ConnectionError:
        raise Exception("Could not connect to Global Forest Watch API")
    except requests.exceptions.HTTPError as e:
        raise Exception(f"Global Forest Watch HTTP error: {str(e)}")
    except Exception as e:
        raise Exception(f"Global Forest Watch error: {str(e)}")
