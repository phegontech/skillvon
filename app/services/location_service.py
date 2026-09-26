# app/services/location_service.py
from pathlib import Path
import geoip2.database
import geoip2.errors
import httpx
import phonenumbers as pnu
from phonenumbers import geocoder
from fastapi import Request
import re
from app.core.logging import my_logger

logger = my_logger(__name__)

DEFAULT_COUNTRY = "Global"
DEFAULT_CURRENCY = "USD"

# Path setup relative to this file: app/services/location_service.py -> app/geoip/GeoLite2-Country.mmdb
BASE_DIR = Path(__file__).resolve().parent.parent
MMDB_PATH = BASE_DIR / "geoip" / "GeoLite2-Country.mmdb"

REGION_COUNTRY_MAP: dict[str, tuple[str, str]] = {
    "NG": ("Nigeria", "NGN"),
    "US": ("United States", "USD"),
    "GB": ("United Kingdom", "GBP"),
    "CA": ("Canada", "CAD"),
    "GH": ("Ghana", "GHS"),
    "KE": ("Kenya", "KES"),
    "ZA": ("South Africa", "ZAR"),
    "IN": ("India", "INR"),
}

COUNTRY_TO_CURRENCY: dict[str, str] = {
    "Nigeria": "NGN",
    "United States": "USD",
    "United Kingdom": "GBP",
    "Canada": "CAD",
    "Ghana": "GHS",
    "Kenya": "KES",
    "South Africa": "ZAR",
    "India": "INR",
}

# Module-level reader handle
_reader: geoip2.database.Reader | None = None


def init_geoip_reader(db_path: Path = MMDB_PATH) -> None:
    """Initializes the GeoIP2 Reader if the database file exists."""
    global _reader

    if not db_path.exists():
        logger.warning(
            f"GeoIP database not found at {db_path}. Falling back to default settings."
        )
        return

    try:
        _reader = geoip2.database.Reader(str(db_path))
        logger.info(f"GeoIP database loaded successfully from {db_path}")
    except Exception as e:
        logger.error(f"Failed to load GeoIP database: {e}")


def close_geoip_reader() -> None:
    """Closes the GeoIP reader connection on shutdown."""
    global _reader
    if _reader:
        _reader.close()
        _reader = None


def get_client_ip(request: Request) -> str:
    """Extracts client IP checking proxy headers first."""
    x_forwarded_for = request.headers.get("x-forwarded-for")
    if x_forwarded_for:
        return x_forwarded_for.split(",")[0].strip()

    x_real_ip = request.headers.get("x-real-ip")
    if x_real_ip:
        return x_real_ip.strip()

    return request.client.host if request.client else "127.0.0.1"


def get_country_by_ip(ip: str) -> str:
    """Resolves country name from IP address using local GeoIP2 database."""
    if not _reader or not ip:
        return DEFAULT_COUNTRY

    if ip in ("127.0.0.1", "::1", "0:0:0:0:0:0:0:1") or ip.startswith(
        ("10.", "192.168.", "172.16.", "172.17.", "172.18.", "172.31.")
    ):
        return DEFAULT_COUNTRY

    try:
        response = _reader.country(ip)
        country_name = response.country.name
        return country_name if country_name else DEFAULT_COUNTRY
    except geoip2.errors.AddressNotFoundError:
        return DEFAULT_COUNTRY
    except Exception as e:
        logger.debug(f"Could not resolve country for IP {ip}: {e}")
        return DEFAULT_COUNTRY


def get_currency_by_country(country: str) -> str:
    """Maps country name to currency code."""
    if not country:
        return DEFAULT_CURRENCY
    return COUNTRY_TO_CURRENCY.get(country, DEFAULT_CURRENCY)


def clean_phone_number(phone: str | None) -> str | None:
    """Cleans and formats phone number using phonenumbers to E.164 without throwing exceptions."""
    if not phone or not phone.strip():
        return None

    cleaned_e164: str | None = None

    try:
        parsed = pnu.parse(phone, "ZZ")
        if pnu.is_valid_number(parsed):
            cleaned_e164 = pnu.format_number(parsed, pnu.PhoneNumberFormat.E164)
        else:
            logger.warning(
                f"⚠️ Phone number structure is invalid: {phone}. Proceeding to fallback check."
            )
    except Exception as e:
        logger.error(
            f"❌ Failed to parse phone number '{phone}': {e}. Proceeding to fallback check."
        )

    # Fallback check: If phonenumbers returned None, check for local Nigerian format (e.g. 08086152341)
    if cleaned_e164 is None:
        digits_only = re.sub(r"\D", "", phone)
        if digits_only.startswith("0") and len(digits_only) == 11:
            cleaned_e164 = "+234" + digits_only[1:]
            logger.info(
                f"ℹ️ Converted local Nigerian phone number '{phone}' to '{cleaned_e164}'"
            )

    return cleaned_e164


def get_country_and_currency_from_phone(
    phone: str | None,
) -> tuple[str | None, str | None]:
    """Extract country name and currency code from an E.164 phone number."""
    if not phone or not phone.strip():
        return None, None
    try:
        parsed = pnu.parse(phone, "ZZ")
        if pnu.is_valid_number(parsed):
            region_code = pnu.region_code_for_number(parsed)

            if region_code in REGION_COUNTRY_MAP:
                return REGION_COUNTRY_MAP[region_code]

            country_name = geocoder.country_name_for_number(parsed, "en")
            if country_name:
                currency = get_currency_by_country(country_name)
                return country_name, currency
    except Exception as e:
        logger.error(f"❌ Could not derive country from phone number: {e}")

    return None, None


def get_country_and_currency_from_locale(
    locale: str | None,
) -> tuple[str | None, str | None]:
    """Extract country and currency from a locale string (e.g., 'en-US' or 'en_NG')."""
    if not locale:
        return None, None

    normalized_locale = locale.replace("_", "-")
    if "-" in normalized_locale:
        region_code = normalized_locale.split("-")[-1].upper()
        return REGION_COUNTRY_MAP.get(region_code, (None, None))

    return None, None


async def resolve_location_from_request(
    request: Request | None = None,
) -> tuple[str | None, str | None]:
    """
    Resolves country and currency from FastAPI Request headers or remote IP lookup.
    Checks Cloudflare headers -> Local GeoIP database -> External API fallback.
    """
    if not request:
        return None, None

    # 1. Cloudflare header check
    cf_country = request.headers.get("cf-ipcountry")
    if cf_country and cf_country != "XX":
        country_info = REGION_COUNTRY_MAP.get(cf_country.upper())
        if country_info:
            return country_info

    # 2. Extract Client IP
    client_ip = get_client_ip(request)
    if client_ip in ("127.0.0.1", "localhost", "::1"):
        return None, None

    # 3. Local GeoIP database check
    local_country = get_country_by_ip(client_ip)
    if local_country and local_country != DEFAULT_COUNTRY:
        return local_country, get_currency_by_country(local_country)

    # 4. External IP API fallback
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(
                f"http://ip-api.com/json/{client_ip}?fields=country,currency"
            )
            if resp.status_code == 200:
                data = resp.json()
                return data.get("country"), data.get("currency")
    except Exception as e:
        logger.error(f"❌ GeoIP resolution failed for IP {client_ip}: {e}")

    return None, None


# Auto-initialize when the module is imported
init_geoip_reader()
