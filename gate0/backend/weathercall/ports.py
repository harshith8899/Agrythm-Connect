"""Ports: the sockets the core plugs into. Adapters implement these; the core never imports an adapter.

To join the final product, write a new adapter for FarmerSource and CallLedger (backed by Trust AI)
and CallRequest intake; weather, voice and telephony adapters carry over unchanged.
"""
from __future__ import annotations

from datetime import date
from typing import Protocol, runtime_checkable

from .contracts import (
    CallAttempt, CallStatusView, FarmerContext, FarmerDayResult, FarmerProfile, Language,
    ProviderCallResult, WeatherReport,
)


@runtime_checkable
class FarmerSource(Protocol):
    """Contract 2 provider: who may be called, with approved context."""
    def list_callable_ids(self, call_date: date) -> list[str]: ...
    def get_context(self, farmer_id: str) -> FarmerContext | None: ...


@runtime_checkable
class FarmerDataReader(Protocol):
    """The one way Agrythm Connect reads farmers, farms, crop cycles, visits and advisories (ACK-106).
    Today it is backed by Agrythm Connect's own tables; later by Trust AI. Never raises: a failed read gives nothing."""
    def list_farmer_ids(self, include_demo: bool = False) -> list[str]: ...
    def get_profile(self, farmer_id: str) -> FarmerProfile | None: ...


@runtime_checkable
class CallLedger(Protocol):
    """Contracts 3 and 4: write what happened, read operational status."""
    def record_attempt(self, attempt: CallAttempt) -> None: ...
    def record_day_result(self, result: FarmerDayResult) -> None: ...
    def has_final_result(self, farmer_id: str, call_date: date) -> bool: ...
    def status(self, call_date: date) -> CallStatusView: ...


@runtime_checkable
class WeatherProvider(Protocol):
    def get_weather(self, place_name: str, latitude: float, longitude: float, call_date: date) -> WeatherReport | None: ...


@runtime_checkable
class VoiceProvider(Protocol):
    """Text to speech. Returns an opaque audio reference the telephony adapter can play."""
    def synthesize(self, text: str, language: Language) -> str: ...


@runtime_checkable
class TelephonyProvider(Protocol):
    def place_call(self, phone: str, audio_ref: str) -> ProviderCallResult: ...
