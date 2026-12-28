from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from vozata.audio.devices import (
    DeviceInfo,
    default_input,
    default_loopback,
    find_device,
    list_input_devices,
    list_loopback_devices,
    resolve_devices,
)
from vozata.domain import Channel

WASAPI = 2


def _device(index: int, name: str, host: int, inputs: int, loopback: bool = False) -> dict:
    return {
        "index": index,
        "name": name,
        "hostApi": host,
        "maxInputChannels": inputs,
        "defaultSampleRate": 48000.0,
        "isLoopbackDevice": loopback,
    }


class FakePyAudio:
    def __init__(self, default_wasapi_input: int = 2) -> None:
        self.devices = [
            _device(0, "MME mic", 0, 2),
            _device(1, "Speakers", WASAPI, 0),
            _device(2, "Headset mic", WASAPI, 1),
            _device(3, "Speakers [Loopback]", WASAPI, 2, loopback=True),
            _device(4, "USB mic", WASAPI, 2),
        ]
        self.default_wasapi_input = default_wasapi_input

    def get_host_api_info_by_type(self, host_type: int) -> dict[str, Any]:
        return {"index": WASAPI, "defaultInputDevice": self.default_wasapi_input}

    def get_device_count(self) -> int:
        return len(self.devices)

    def get_device_info_by_index(self, index: int) -> dict[str, Any]:
        if not 0 <= index < len(self.devices):
            raise OSError("Invalid device index")
        return self.devices[index]

    def get_loopback_device_info_generator(self) -> Iterator[dict[str, Any]]:
        return (device for device in self.devices if device["isLoopbackDevice"])

    def get_default_wasapi_loopback(self) -> dict[str, Any]:
        return self.devices[3]

    def get_default_input_device_info(self) -> dict[str, Any]:
        return self.devices[0]


def test_input_devices_are_wasapi_inputs_without_loopbacks() -> None:
    devices = list_input_devices(FakePyAudio())

    assert [device.name for device in devices] == ["Headset mic", "USB mic"]
    assert devices[0] == DeviceInfo(
        id=2, name="Headset mic", channels=1, sample_rate=48000, is_loopback=False
    )


def test_loopback_devices_are_listed() -> None:
    devices = list_loopback_devices(FakePyAudio())

    assert [(device.id, device.is_loopback) for device in devices] == [(3, True)]


def _with_a_dead_device(loopback: bool) -> FakePyAudio:
    """A Bluetooth speaker out of reach: Windows lists it without a name, channels or rate."""
    pa = FakePyAudio(default_wasapi_input=5)
    dead = _device(5, "", WASAPI, 0 if loopback else 1, loopback=loopback)
    pa.devices.append({**dead, "defaultSampleRate": 0.0})
    return pa


def test_devices_that_cannot_record_are_not_listed() -> None:
    assert [d.id for d in list_loopback_devices(_with_a_dead_device(loopback=True))] == [3]
    assert [d.id for d in list_input_devices(_with_a_dead_device(loopback=False))] == [2, 4]


def test_a_dead_device_is_refused_as_the_choice_or_the_default() -> None:
    pa = _with_a_dead_device(loopback=False)
    with pytest.raises(LookupError):
        find_device(5, pa)
    with pytest.raises(LookupError):
        default_input(pa)
    pa.get_default_wasapi_loopback = lambda: pa.devices[5]  # type: ignore[method-assign]
    with pytest.raises(LookupError):
        default_loopback(pa)


def test_default_input_is_the_wasapi_default() -> None:
    assert default_input(FakePyAudio()).id == 2


def test_default_input_falls_back_to_the_system_default_without_a_wasapi_one() -> None:
    assert default_input(FakePyAudio(default_wasapi_input=-1)).id == 0


def test_default_loopback() -> None:
    assert default_loopback(FakePyAudio()).name == "Speakers [Loopback]"


def test_find_device_by_id() -> None:
    assert find_device(4, FakePyAudio()).channels == 2


def test_find_device_with_an_unknown_id_raises_lookup_error() -> None:
    with pytest.raises(LookupError):
        find_device(99, FakePyAudio())


def test_device_without_input_channels_is_rejected() -> None:
    with pytest.raises(LookupError):
        find_device(1, FakePyAudio())


def _direct(function: Any) -> Any:
    return function()


def test_resolve_devices_uses_the_defaults_when_no_id_is_chosen() -> None:
    devices = resolve_devices(_direct, FakePyAudio(), None, None)

    assert devices[Channel.MIC].name == "Headset mic"
    assert devices[Channel.SYSTEM].name == "Speakers [Loopback]"


def test_resolve_devices_uses_the_chosen_ids() -> None:
    devices = resolve_devices(_direct, FakePyAudio(), 4, 3)

    assert (devices[Channel.MIC].id, devices[Channel.SYSTEM].id) == (4, 3)


def test_resolve_devices_runs_every_lookup_through_call() -> None:
    calls: list[object] = []

    def call(function: Any) -> Any:
        calls.append(function)
        return function()

    resolve_devices(call, FakePyAudio(), None, 3)

    assert len(calls) == 2


def test_resolve_devices_reports_a_missing_device() -> None:
    with pytest.raises(LookupError):
        resolve_devices(_direct, FakePyAudio(), 99, None)


class _NoDefaults(FakePyAudio):
    def get_default_wasapi_loopback(self) -> dict[str, Any]:
        raise LookupError("no default output")


def test_resolve_devices_optional_gives_none_for_a_missing_default() -> None:
    devices = resolve_devices(_direct, _NoDefaults(), None, None, optional=True)
    assert devices[Channel.MIC].id == 2
    assert devices[Channel.SYSTEM] is None


def test_resolve_devices_optional_still_raises_for_a_missing_chosen_id() -> None:
    with pytest.raises(LookupError):
        resolve_devices(_direct, FakePyAudio(), 99, None, optional=True)
