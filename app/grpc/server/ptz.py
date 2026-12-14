"""Camera PTZ tilt controller (ONVIF for Tapo C222 + extensible interface)."""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Literal

logger = logging.getLogger(__name__)

TiltDirection = Literal["up", "down"]

_SOAP_ENV_NS = "http://www.w3.org/2003/05/soap-envelope"
_WSSE_NS = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
_WSU_NS = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
_PWD_DIGEST_TYPE = (
    "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest"
)
_BASE64_ENC_TYPE = (
    "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary"
)


class CameraTiltController(ABC):
    """Abstract vertical tilt interface (ONVIF now; easily swappable for ESP32/servo later)."""

    @property
    @abstractmethod
    def is_enabled(self) -> bool:
        """Whether this controller actively moves the camera."""

    @abstractmethod
    def tilt(
        self,
        direction: TiltDirection,
        duration_seconds: float | None = None,
    ) -> bool:
        """Tilt camera up or down for a short step. Returns True if command succeeded."""

    @abstractmethod
    def stop(self) -> None:
        """Stop any ongoing tilt motion."""

    def close(self) -> None:
        """Release resources if any."""


class NoOpTiltController(CameraTiltController):
    """Disabled/dry-run tilt controller that performs no physical movement."""

    @property
    def is_enabled(self) -> bool:
        return False

    def tilt(
        self,
        direction: TiltDirection,
        duration_seconds: float | None = None,
    ) -> bool:
        return False

    def stop(self) -> None:
        return None


def parse_rtsp_credentials(camera_source: str) -> tuple[str, str, str]:
    """Extract (host, username, password) from an rtsp:// URL, or ('', '', '') if not RTSP."""
    source = camera_source.strip()
    if not source.lower().startswith("rtsp://"):
        return "", "", ""
    parsed = urllib.parse.urlparse(source)
    host = parsed.hostname or ""
    username = urllib.parse.unquote(parsed.username or "")
    password = urllib.parse.unquote(parsed.password or "")
    return host, username, password


def build_wsse_header(username: str, password: str) -> str:
    """Build ONVIF WS-Security UsernameToken SOAP header with PasswordDigest."""
    raw_nonce = os.urandom(16)
    created = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest_bytes = hashlib.sha1(
        raw_nonce + created.encode("utf-8") + password.encode("utf-8"),
        usedforsecurity=False,
    ).digest()
    nonce_b64 = base64.b64encode(raw_nonce).decode("ascii")
    digest_b64 = base64.b64encode(digest_bytes).decode("ascii")
    return (
        f'<wsse:Security s:mustUnderstand="true" xmlns:wsse="{_WSSE_NS}" xmlns:wsu="{_WSU_NS}">'
        "<wsse:UsernameToken>"
        f"<wsse:Username>{_xml_escape(username)}</wsse:Username>"
        f'<wsse:Password Type="{_PWD_DIGEST_TYPE}">{digest_b64}</wsse:Password>'
        f'<wsse:Nonce EncodingType="{_BASE64_ENC_TYPE}">{nonce_b64}</wsse:Nonce>'
        f"<wsu:Created>{created}</wsu:Created>"
        "</wsse:UsernameToken>"
        "</wsse:Security>"
    )


def _xml_escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


class OnvifTiltController(CameraTiltController):
    """Pure-Python ONVIF SOAP PTZ tilt controller tailored for Tapo C222 (port 2020)."""

    def __init__(
        self,
        host: str,
        port: int = 2020,
        username: str = "",
        password: str = "",
        profile_token: str = "",
        tilt_speed: float = 0.5,
        move_duration_seconds: float = 0.25,
        http_timeout_seconds: float = 1.5,
    ) -> None:
        self.host = host.strip()
        self.port = port
        self.username = username
        self.password = password
        self.tilt_speed = max(0.05, min(1.0, abs(tilt_speed)))
        self.move_duration_seconds = max(0.05, move_duration_seconds)
        self.http_timeout_seconds = max(0.2, http_timeout_seconds)
        self._profile_token = profile_token.strip()
        self._media_url = f"http://{self.host}:{self.port}/onvif/media_service"
        self._ptz_url = f"http://{self.host}:{self.port}/onvif/ptz_service"

    @property
    def is_enabled(self) -> bool:
        return bool(self.host)

    def _post_soap(self, url: str, body_xml: str, soap_action: str) -> bytes:
        header_xml = (
            build_wsse_header(self.username, self.password)
            if self.username
            else ""
        )
        envelope = (
            '<?xml version="1.0" encoding="utf-8"?>'
            f'<s:Envelope xmlns:s="{_SOAP_ENV_NS}">'
            f"<s:Header>{header_xml}</s:Header>"
            f"<s:Body>{body_xml}</s:Body>"
            "</s:Envelope>"
        ).encode("utf-8")

        req = urllib.request.Request(
            url=url,
            data=envelope,
            headers={
                "Content-Type": (
                    f'application/soap+xml; charset=utf-8; action="{soap_action}"'
                ),
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.http_timeout_seconds) as resp:
            return resp.read()

    def _resolve_profile_token(self) -> str:
        if self._profile_token:
            return self._profile_token
        body = '<GetProfiles xmlns="http://www.onvif.org/ver10/media/wsdl"/>'
        try:
            raw = self._post_soap(
                self._media_url,
                body,
                "http://www.onvif.org/ver10/media/wsdl/GetProfiles",
            )
            root = ET.fromstring(raw)
            for elem in root.iter():
                if elem.tag.endswith("Profiles") and "token" in elem.attrib:
                    self._profile_token = elem.attrib["token"]
                    logger.info(
                        "Discovered ONVIF profile token '%s' on %s:%d",
                        self._profile_token,
                        self.host,
                        self.port,
                    )
                    return self._profile_token
        except Exception as exc:
            logger.warning(
                "ONVIF GetProfiles failed on %s:%d (%s); falling back to 'profile_1'",
                self.host,
                self.port,
                exc,
            )
        self._profile_token = "profile_1"
        return self._profile_token

    def tilt(
        self,
        direction: TiltDirection,
        duration_seconds: float | None = None,
    ) -> bool:
        if not self.is_enabled:
            return False

        token = self._resolve_profile_token()
        y_vel = self.tilt_speed if direction == "up" else -self.tilt_speed
        move_dur = (
            self.move_duration_seconds
            if duration_seconds is None
            else max(0.05, duration_seconds)
        )
        body = (
            '<ContinuousMove xmlns="http://www.onvif.org/ver20/ptz/wsdl">'
            f"<ProfileToken>{_xml_escape(token)}</ProfileToken>"
            "<Velocity>"
            f'<PanTilt x="0.0" y="{y_vel:.3f}" xmlns="http://www.onvif.org/ver10/schema"/>'
            "</Velocity>"
            "</ContinuousMove>"
        )
        try:
            self._post_soap(
                self._ptz_url,
                body,
                "http://www.onvif.org/ver20/ptz/wsdl/ContinuousMove",
            )
            time.sleep(move_dur)
            self.stop()
            logger.info(
                "ONVIF tilt %s (y=%.2f, duration=%.2fs) on %s:%d",
                direction,
                y_vel,
                move_dur,
                self.host,
                self.port,
            )
            return True
        except (urllib.error.URLError, TimeoutError, OSError, Exception) as exc:
            logger.warning(
                "ONVIF tilt %s failed on %s:%d: %s",
                direction,
                self.host,
                self.port,
                exc,
            )
            return False

    def stop(self) -> None:
        if not self.is_enabled:
            return
        token = self._profile_token or "profile_1"
        body = (
            '<Stop xmlns="http://www.onvif.org/ver20/ptz/wsdl">'
            f"<ProfileToken>{_xml_escape(token)}</ProfileToken>"
            "<PanTilt>true</PanTilt>"
            "<Zoom>false</Zoom>"
            "</Stop>"
        )
        try:
            self._post_soap(
                self._ptz_url,
                body,
                "http://www.onvif.org/ver20/ptz/wsdl/Stop",
            )
        except Exception as exc:
            logger.debug("ONVIF Stop warning on %s:%d: %s", self.host, self.port, exc)
