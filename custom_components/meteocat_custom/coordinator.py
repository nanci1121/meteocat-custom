"""DataUpdateCoordinator for Meteocat Custom integration."""
import asyncio
from datetime import timedelta, datetime, timezone
import logging
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DOMAIN,
    API_XEMA_URL,
    API_FORECAST_URL,
    API_FORECAST_DAILY_URL,
    API_QUOTA_URL,
    CONF_API_KEY,
    CONF_STATION_ID,
    CONF_TOWN_ID,
    CONF_STATION_NAME,
    UPDATE_INTERVAL_XEMA,
    UPDATE_INTERVAL_FORECAST,
    UPDATE_INTERVAL_DAILY,
    QUOTA_CHECK_INTERVAL,
    XEMA_VARIABLES,
    MIN_QUOTA_FORECAST,
)

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
RATE_LIMIT_BACKOFF_HOURS = 6


def _parse_dt(value: str | None) -> datetime | None:
    """Parse an ISO timestamp into a timezone-aware UTC datetime."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class MeteocatCoordinator(DataUpdateCoordinator):
    """Coordinator to manage fetching data from Meteocat API."""

    def __init__(self, hass: HomeAssistant, entry) -> None:
        """Initialize the coordinator."""
        self.api_key = entry.data[CONF_API_KEY]
        self.station_id = entry.data[CONF_STATION_ID]
        self.town_id = entry.data[CONF_TOWN_ID]
        self.station_name = entry.data.get(CONF_STATION_NAME, self.station_id)
        self.headers = {"x-api-key": self.api_key, "Accept": "application/json"}

        # Persistent cache so HA restarts do not burn quota or reset entities to unknown
        self._store: Store = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}_{entry.entry_id}_cache"
        )
        self._cache_loaded = False

        # Quota tracking
        self._quotas: dict[str, dict] = {}
        self._last_quota_check: datetime | None = None

        # Forecast cache (to avoid burning tokens)
        self._forecast_data: dict | None = None
        self._last_forecast_fetch: datetime | None = None
        self._forecast_retry_after: datetime | None = None

        # Daily forecast cache (8 days)
        self._daily_forecast_data: dict | None = None
        self._last_daily_forecast_fetch: datetime | None = None
        self._daily_retry_after: datetime | None = None

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.station_id}",
            update_interval=timedelta(minutes=UPDATE_INTERVAL_XEMA),
        )

    async def _async_load_cache(self) -> None:
        """Load cached forecast and quota data from HA storage once on startup."""
        if self._cache_loaded:
            return
        self._cache_loaded = True
        try:
            cached = await self._store.async_load()
            if not isinstance(cached, dict):
                return
            self._quotas = cached.get("quotas") or {}
            self._last_quota_check = _parse_dt(cached.get("last_quota_check"))
            self._forecast_data = cached.get("forecast")
            self._last_forecast_fetch = _parse_dt(cached.get("last_forecast_fetch"))
            self._daily_forecast_data = cached.get("daily_forecast")
            self._last_daily_forecast_fetch = _parse_dt(
                cached.get("last_daily_forecast_fetch")
            )
            _LOGGER.debug(
                "Caché persistente cargada para Meteocat %s (cuotas=%s, horaria=%s, diaria=%s)",
                self.station_id,
                bool(self._quotas),
                bool(self._forecast_data),
                bool(self._daily_forecast_data),
            )
        except Exception as err:
            _LOGGER.warning("No se pudo cargar la caché de Meteocat: %s", err)

    async def _async_save_cache(self) -> None:
        """Persist forecast and quota data to HA storage."""
        try:
            await self._store.async_save(
                {
                    "quotas": self._quotas,
                    "last_quota_check": (
                        self._last_quota_check.isoformat()
                        if self._last_quota_check
                        else None
                    ),
                    "forecast": self._forecast_data,
                    "last_forecast_fetch": (
                        self._last_forecast_fetch.isoformat()
                        if self._last_forecast_fetch
                        else None
                    ),
                    "daily_forecast": self._daily_forecast_data,
                    "last_daily_forecast_fetch": (
                        self._last_daily_forecast_fetch.isoformat()
                        if self._last_daily_forecast_fetch
                        else None
                    ),
                }
            )
        except Exception as err:
            _LOGGER.warning("No se pudo guardar la caché de Meteocat: %s", err)

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from Meteocat API with quota protection."""
        await self._async_load_cache()

        data: dict[str, Any] = {
            "observations": {},
            "forecast": self._forecast_data,
            "daily_forecast": self._daily_forecast_data,
            "quotas": dict(self._quotas),
            "station_id": self.station_id,
            "town_id": self.town_id,
            "station_name": self.station_name,
        }
        cache_dirty = False

        try:
            async with aiohttp.ClientSession() as session:
                # 1. Check quotas (respecting QUOTA_CHECK_INTERVAL)
                if await self._update_quotas(session, data):
                    cache_dirty = True

                # 2. Fetch XEMA observations (if quota allows)
                await self._fetch_observations(session, data)

                # 3. Fetch hourly forecast (respecting UPDATE_INTERVAL_FORECAST)
                if await self._fetch_forecast(session, data):
                    cache_dirty = True

                # 4. Fetch daily/weekly forecast (respecting UPDATE_INTERVAL_DAILY)
                if await self._fetch_daily_forecast(session, data):
                    cache_dirty = True

        except aiohttp.ClientError as err:
            raise UpdateFailed(f"Error de conexión con Meteocat: {err}") from err
        except Exception as err:
            _LOGGER.error("Error inesperado actualizando Meteocat: %s", err)
            raise UpdateFailed(f"Error inesperado: {err}") from err

        if cache_dirty:
            await self._async_save_cache()

        return data

    async def _update_quotas(self, session: aiohttp.ClientSession, data: dict) -> bool:
        """Fetch current quota usage respecting QUOTA_CHECK_INTERVAL."""
        now = datetime.now(timezone.utc)

        if self._last_quota_check:
            minutes_since = (now - self._last_quota_check).total_seconds() / 60
            if minutes_since < QUOTA_CHECK_INTERVAL:
                data["quotas"] = dict(self._quotas)
                _LOGGER.debug(
                    "Usando cuotas en caché (hace %.0f min; intervalo: %d min)",
                    minutes_since,
                    QUOTA_CHECK_INTERVAL,
                )
                return False

        try:
            async with session.get(
                API_QUOTA_URL,
                headers=self.headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status == 200:
                    quota_data = await resp.json()
                    plans = quota_data.get("plans", [])
                    new_quotas: dict[str, dict] = {}
                    for plan in plans:
                        name = plan.get("nom", "")
                        new_quotas[name] = {
                            "max": plan.get("maxConsultes", 0),
                            "remaining": plan.get("consultesRestants", 0),
                            "used": plan.get("consultesRealitzades", 0),
                        }
                    self._quotas = new_quotas
                    self._last_quota_check = now
                    if self._has_quota("Predicció", MIN_QUOTA_FORECAST):
                        self._forecast_retry_after = None
                        self._daily_retry_after = None
                    data["quotas"] = dict(self._quotas)
                    _LOGGER.debug("Cuotas actualizadas: %s", data["quotas"])
                    return True

                if resp.status == 429:
                    _LOGGER.warning(
                        "Rate limit (429) consultando cuotas; reintentando en %d min y manteniendo caché",
                        QUOTA_CHECK_INTERVAL,
                    )
                    self._last_quota_check = now
                    data["quotas"] = dict(self._quotas)
                    return False

                _LOGGER.warning(
                    "No se pudieron obtener cuotas (HTTP %s), manteniendo caché",
                    resp.status,
                )
                data["quotas"] = dict(self._quotas)
        except Exception as err:
            _LOGGER.warning(
                "Error obteniendo cuotas: %s. Manteniendo datos en caché.", err
            )
            data["quotas"] = dict(self._quotas)
        return False

    def _has_quota(self, plan_prefix: str, minimum: int) -> bool:
        """Check if we have enough quota for a given plan."""
        for name, info in self._quotas.items():
            if plan_prefix.lower() in name.lower():
                remaining = info.get("remaining", 0)
                if remaining < minimum:
                    _LOGGER.warning(
                        "Cuota baja para %s: %d restantes (mínimo: %d)",
                        name,
                        remaining,
                        minimum,
                    )
                    return False
                return True
        # If we can't find the plan, allow (optimistic)
        return True

    async def _fetch_observations(self, session: aiohttp.ClientSession, data: dict) -> None:
        """Fetch all XEMA observations in a single bulk request (saves massive quota)."""
        if not self._has_quota("XEMA", 1):
            _LOGGER.warning("Cuota XEMA insuficiente, omitiendo observaciones")
            return

        now = datetime.now()
        today_str = now.strftime("%Y/%m/%d")

        try:
            # This endpoint returns ALL variables for the day in one single call (1 token!).
            # Response structure: [{codi: "WP", variables: [{codi: 32, lectures: [{data, valor}]}]}]
            url = f"{API_XEMA_URL}/estacions/mesurades/{self.station_id}/{today_str}"
            async with session.get(
                url, headers=self.headers, timeout=aiohttp.ClientTimeout(total=20)
            ) as resp:
                if resp.status == 200:
                    all_stations = await resp.json()
                    if not all_stations:
                        _LOGGER.debug(
                            "No hay lecturas para hoy en la estación %s",
                            self.station_id,
                        )
                        return

                    latest_by_var: dict[int, dict] = {}

                    for station_item in all_stations:
                        variables = station_item.get("variables", [])
                        for var in variables:
                            v_code = var.get("codi")

                            if v_code not in XEMA_VARIABLES:
                                continue

                            lectures = var.get("lectures", [])
                            if not lectures:
                                continue

                            latest = lectures[-1]
                            v_value = latest.get("valor")
                            v_date = latest.get("data")

                            if v_value is not None:
                                latest_by_var[v_code] = {
                                    "value": v_value,
                                    "timestamp": v_date,
                                }
                                _LOGGER.debug(
                                    "Variable %d (%s): %s",
                                    v_code,
                                    XEMA_VARIABLES.get(v_code, ("?",))[0],
                                    v_value,
                                )

                    data["observations"] = latest_by_var
                    _LOGGER.info(
                        "Actualizadas %d variables XEMA para la estación %s (Consulta Única)",
                        len(latest_by_var),
                        self.station_id,
                    )

                elif resp.status == 429:
                    _LOGGER.warning("Rate limit alcanzado (429) en consulta masiva XEMA.")
                    for key in self._quotas:
                        if "xema" in key.lower():
                            self._quotas[key]["remaining"] = 0
                else:
                    _LOGGER.warning("Error en consulta masiva XEMA: HTTP %s", resp.status)

        except asyncio.TimeoutError:
            _LOGGER.warning("Timeout en consulta masiva XEMA")
        except Exception as err:
            _LOGGER.error("Error inesperado en consulta masiva XEMA: %s", err)

    async def _fetch_forecast(self, session: aiohttp.ClientSession, data: dict) -> bool:
        """Fetch municipal hourly forecast respecting UPDATE_INTERVAL_FORECAST."""
        now = datetime.now(timezone.utc)

        if self._forecast_data and self._last_forecast_fetch:
            minutes_since = (now - self._last_forecast_fetch).total_seconds() / 60
            if minutes_since < UPDATE_INTERVAL_FORECAST:
                data["forecast"] = self._forecast_data
                _LOGGER.debug(
                    "Usando predicción horaria en caché (hace %.1f h; intervalo: %.1f h)",
                    minutes_since / 60,
                    UPDATE_INTERVAL_FORECAST / 60,
                )
                return False

        if self._forecast_retry_after and now < self._forecast_retry_after:
            data["forecast"] = self._forecast_data
            return False

        if not self._has_quota("Predicció", MIN_QUOTA_FORECAST):
            _LOGGER.warning("Cuota de predicción insuficiente, usando caché")
            data["forecast"] = self._forecast_data
            return False

        try:
            url = f"{API_FORECAST_URL}/municipalHoraria/{self.town_id}"
            async with session.get(
                url, headers=self.headers, timeout=aiohttp.ClientTimeout(total=15)
            ) as resp:
                if resp.status == 200:
                    forecast = await resp.json()
                    self._forecast_data = forecast
                    self._last_forecast_fetch = now
                    self._forecast_retry_after = None
                    data["forecast"] = forecast
                    _LOGGER.info("Predicción municipal actualizada para %s", self.town_id)
                    return True
                if resp.status == 429:
                    _LOGGER.warning(
                        "Rate limit (429) en predicción horaria; pausa de %d h y usando caché",
                        RATE_LIMIT_BACKOFF_HOURS,
                    )
                    self._forecast_retry_after = now + timedelta(
                        hours=RATE_LIMIT_BACKOFF_HOURS
                    )
                    data["forecast"] = self._forecast_data
                else:
                    _LOGGER.warning("Error obteniendo predicción: HTTP %s", resp.status)
                    data["forecast"] = self._forecast_data
        except Exception as err:
            _LOGGER.warning("Error obteniendo predicción: %s, usando caché", err)
            data["forecast"] = self._forecast_data
        return False

    async def _fetch_daily_forecast(
        self, session: aiohttp.ClientSession, data: dict
    ) -> bool:
        """Fetch daily municipal forecast (8 days) respecting UPDATE_INTERVAL_DAILY."""
        now = datetime.now(timezone.utc)

        if self._daily_forecast_data and self._last_daily_forecast_fetch:
            minutes_since = (now - self._last_daily_forecast_fetch).total_seconds() / 60
            if minutes_since < UPDATE_INTERVAL_DAILY:
                data["daily_forecast"] = self._daily_forecast_data
                _LOGGER.debug(
                    "Usando predicción diaria en caché (hace %.1f h; intervalo: %.1f h)",
                    minutes_since / 60,
                    UPDATE_INTERVAL_DAILY / 60,
                )
                return False

        if self._daily_retry_after and now < self._daily_retry_after:
            data["daily_forecast"] = self._daily_forecast_data
            return False

        if not self._has_quota("Predicció", MIN_QUOTA_FORECAST):
            _LOGGER.warning("Cuota de predicción insuficiente para diaria, usando caché")
            data["daily_forecast"] = self._daily_forecast_data
            return False

        try:
            url = f"{API_FORECAST_DAILY_URL}/{self.town_id}"
            async with session.get(
                url, headers=self.headers, timeout=aiohttp.ClientTimeout(total=15)
            ) as resp:
                if resp.status == 200:
                    forecast = await resp.json()
                    self._daily_forecast_data = forecast
                    self._last_daily_forecast_fetch = now
                    self._daily_retry_after = None
                    data["daily_forecast"] = forecast
                    _LOGGER.info(
                        "Predicción diaria (8 días) actualizada para %s", self.town_id
                    )
                    return True
                if resp.status == 429:
                    _LOGGER.warning(
                        "Rate limit (429) en predicción diaria; pausa de %d h y usando caché",
                        RATE_LIMIT_BACKOFF_HOURS,
                    )
                    self._daily_retry_after = now + timedelta(
                        hours=RATE_LIMIT_BACKOFF_HOURS
                    )
                    data["daily_forecast"] = self._daily_forecast_data
                else:
                    _LOGGER.warning(
                        "Error obteniendo predicción diaria: HTTP %s", resp.status
                    )
                    data["daily_forecast"] = self._daily_forecast_data
        except Exception as err:
            _LOGGER.warning("Error obteniendo predicción diaria: %s, usando caché", err)
            data["daily_forecast"] = self._daily_forecast_data
        return False
