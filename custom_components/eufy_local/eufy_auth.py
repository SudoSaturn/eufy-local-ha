from __future__ import annotations

import logging
import uuid
from typing import Any

import aiohttp

from .const import SERIAL_REGEX

_LOGGER = logging.getLogger(__name__)

EUFYLIFE_API_URL = "https://api.eufylife.com"
CLIENT_ID = "eufy-app"
CLIENT_SECRET = "8FHf22gaTKu7MZXqz5zytw"


class EufyAuthError(Exception):
    pass


class EufyPassportAuth:

    def __init__(
            self,
            session: aiohttp.ClientSession,
            country: str = "US",
            timezone: str = "UTC",
        ) -> None:
            self._session = session
            self._country = country.strip().upper() or "US"
            self._timezone = timezone or "UTC"
            self._openudid = uuid.uuid4().hex + uuid.uuid4().hex[:8]

    def _build_headers(self, access_token: str | None = None) -> dict[str, str]:
        headers = {
            "category": "Health",
            "Accept": "*/*",
            "http_user_agent": "EufyLife-iOS-3.3.12",
            "x-anker-selected-country-code": self._country,
            "openudid": self._openudid,
            "Accept-Language": "en-US,en;q=0.9",
            "Content-Type": "application/json",
            "language": "en",
            "User-Agent": "EufyLife-iOS-3.3.12",
            "timezone": self._timezone,
            "ab_code": self._country,
            "country": self._country,
        }
        if access_token:
            headers["token"] = access_token
            headers["Authorization"] = f"Bearer {access_token}"
        return headers

    def _extract_serials(self, raw_bytes: bytes) -> list[str]:
        serials: list[str] = []
        for match in SERIAL_REGEX.finditer(raw_bytes):
            sn = match.group(1).decode("ascii")
            if sn not in serials:
                serials.append(sn)
        return serials

    async def async_get_device_serials(
        self,
        access_token: str,
        request_host: str = "https://appliances-api-eu.eufylife.com",
    ) -> list[str]:
        serials: list[str] = []
        if not access_token:
            return serials

        headers = self._build_headers(access_token)
        hosts = [EUFYLIFE_API_URL]
        if request_host and request_host not in hosts:
            hosts.append(request_host.rstrip("/"))

        for host in hosts:
            for endpoint in ("/v1/device/list", "/v1/app/get_devs_list"):
                try:
                    async with self._session.get(
                        f"{host}{endpoint}",
                        headers=headers,
                        timeout=aiohttp.ClientTimeout(total=10),
                    ) as d_resp:
                        raw_bytes = await d_resp.read()
                        for sn in self._extract_serials(raw_bytes):
                            if sn not in serials:
                                serials.append(sn)
                except Exception as err:
                    _LOGGER.debug(
                        "Failed fetching device serials from %s%s: %s",
                        host,
                        endpoint,
                        err,
                    )
        return serials

    async def async_login(
        self,
        email: str,
        password: str,
    ) -> dict[str, Any]:
        payload = {
            "email": email,
            "password": password,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        }
        headers = self._build_headers()

        async with self._session.post(
            f"{EUFYLIFE_API_URL}/v1/user/v2/email/login",
            json=payload,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            raw_bytes = await resp.read()
            data = await resp.json(content_type=None)

            res_code = data.get("res_code")
            if res_code == 1:
                user_id = data.get("user_id") or data.get("user_info", {}).get("id", "")
                access_token = data.get("access_token", "")
                request_host = data.get("user_info", {}).get(
                    "request_host", "https://appliances-api-eu.eufylife.com"
                )

                # Extract any serial numbers already present in the login response
                serials = self._extract_serials(raw_bytes)

                # If none in login response, try querying device endpoints
                if not serials and access_token:
                    serials = await self.async_get_device_serials(
                        access_token, request_host
                    )

                return {
                    "code": 0,
                    "data": {
                        "user_id": user_id,
                        "access_token": access_token,
                        "serials": serials,
                    },
                }

            _LOGGER.warning(
                "EufyLife login failed: res_code=%s message=%s",
                res_code,
                data.get("message"),
            )
            return {
                "code": res_code or -1,
                "msg": data.get("message", "Login failed"),
            }