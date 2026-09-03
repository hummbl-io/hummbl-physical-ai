"""Tests for the MHS reference-file compiler."""

from __future__ import annotations

import json

import pytest

from drivers.arm import ArmDriver, MockArmBackend
from drivers.camera import CameraDriver, MockCameraBackend
from drivers.gpio import GPIODriver, MockGPIOBackend
from drivers.reference_files import (
    compile_reference_manifest,
    manifest_to_json,
    manifest_to_markdown,
)


@pytest.fixture
def fleet():
    gpio = GPIODriver(backend=MockGPIOBackend())
    camera = CameraDriver(backend=MockCameraBackend())
    arm = ArmDriver(backend=MockArmBackend())
    for d in (gpio, camera, arm):
        d.connect()
    return [gpio, camera, arm]


class TestReferenceManifest:
    def test_manifest_has_all_drivers(self, fleet):
        manifest = compile_reference_manifest(fleet)
        assert manifest["driver_count"] == 3
        assert "gpio" in manifest["drivers"]
        assert "camera" in manifest["drivers"]
        assert "arm" in manifest["drivers"]

    def test_manifest_has_safety_architecture(self, fleet):
        manifest = compile_reference_manifest(fleet)
        assert "layers" in manifest["safety_architecture"]
        assert "principles" in manifest["safety_architecture"]
        assert len(manifest["safety_architecture"]["layers"]) == 5

    def test_manifest_has_timestamp(self, fleet):
        manifest = compile_reference_manifest(fleet)
        assert "generated_at" in manifest
        assert "T" in manifest["generated_at"]  # ISO format

    def test_each_driver_has_reference(self, fleet):
        manifest = compile_reference_manifest(fleet)
        for name, ref in manifest["drivers"].items():
            assert "capabilities" in ref
            assert "safety_tags" in ref
            assert "schema" in ref
            assert "connected" in ref

    def test_empty_driver_list(self):
        manifest = compile_reference_manifest([])
        assert manifest["driver_count"] == 0
        assert manifest["drivers"] == {}


class TestManifestSerialization:
    def test_to_json_valid(self, fleet):
        manifest = compile_reference_manifest(fleet)
        js = manifest_to_json(manifest)
        parsed = json.loads(js)
        assert parsed["driver_count"] == 3

    def test_to_markdown_has_all_drivers(self, fleet):
        manifest = compile_reference_manifest(fleet)
        md = manifest_to_markdown(manifest)
        assert "# MHS Reference Manifest" in md
        assert "## Driver: gpio" in md
        assert "## Driver: camera" in md
        assert "## Driver: arm" in md

    def test_to_markdown_has_safety_tags(self, fleet):
        manifest = compile_reference_manifest(fleet)
        md = manifest_to_markdown(manifest)
        assert "### Safety Tags" in md
        assert "HITL" in md  # arm or gpio mentions HITL

    def test_to_markdown_has_estop(self, fleet):
        manifest = compile_reference_manifest(fleet)
        md = manifest_to_markdown(manifest)
        assert "E-stop action" in md
        assert "stop" in md

    def test_to_markdown_has_layers(self, fleet):
        manifest = compile_reference_manifest(fleet)
        md = manifest_to_markdown(manifest)
        assert "Layer 0" in md
        assert "Layer 4" in md
