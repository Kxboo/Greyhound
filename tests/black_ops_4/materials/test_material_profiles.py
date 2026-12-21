"""Audit the checked-in profile contract without requiring a local game install.

Golden slot expectations come from BO3 techsetdefs, not image filenames.
Capture/file digest verification belongs to the retained D: evidence report.
"""

import json
from pathlib import Path
import re

import pytest


ROOT = Path(__file__).resolve().parents[3]
DOCUMENT = json.loads(
    (ROOT / "tools/black_ops_4/materials/bo3_material_profiles.json").read_text(
        encoding="utf-8"
    )
)
PROFILES = DOCUMENT["profiles"]
BY_ID = {p["id"]: p for p in PROFILES}


def test_schema_identity_and_auditable_evidence():
    assert DOCUMENT["schema"] == "greyhound-bo4-bo3-material-profiles"
    assert DOCUMENT["version"] == 1
    assert DOCUMENT["source_game"] == "black_ops_4"
    assert DOCUMENT["target_game"] == "black_ops_3"
    assert len(BY_ID) == len(PROFILES)
    for item in DOCUMENT["evidence"].values():
        assert item["path"] and item["locator"]
        assert re.fullmatch(r"[0-9a-f]{64}", item["sha256"])


@pytest.mark.parametrize("profile", PROFILES, ids=lambda p: p["id"])
def test_profiles_are_explicit_complete_binding_contracts(profile):
    match = profile["source_match"]
    assert match["techset_names"] or match["techset_hashes"]
    # Bare family matching would merge opaque and alpha-tested mc/lit variants.
    assert all("#" in name for name in match["techset_names"])
    assert not match.get("techset_families")
    assert all(re.fullmatch(r"0x[0-9a-f]+", h) for h in match["techset_hashes"])
    required = set(match["required_semantics"])
    forbidden = set(match["forbidden_semantics"])
    assert required and required.isdisjoint(forbidden)
    assert required | forbidden == set(DOCUMENT["semantic_registry"])
    bindings = profile["bindings"]
    assert set(match["allowed_semantics"]) == required
    assert match["ignored_semantics"] == []
    assert "category" not in profile["target"]
    assert profile["target"]["materialCategory"] in {"Geometry", "Geometry Plus", "Decal"}
    assert len(bindings) == len(required)
    assert {b["source_semantic"] for b in bindings} == required
    assert len({b["target_slot"] for b in bindings}) == len(bindings)
    assert profile["status"] in {"candidate", "verified_mapping"}
    assert profile["evidence"]
    assert set(profile["evidence"]) <= DOCUMENT["evidence"].keys()
    assert profile["unsupported"]
    if profile["status"] == "candidate":
        assert "needs_render_review" in profile["review_notes"]


def test_exact_opaque_and_alpha_variants_cannot_share_identity():
    opaque = BY_ID["lit_opaque_basic_candidate"]["source_match"]
    alpha = BY_ID["lit_alphatest_basic_candidate"]["source_match"]
    assert "mc/lit#cc85bc05" in opaque["techset_names"]
    assert "mc/lit#ab224967" in alpha["techset_names"]
    assert set(opaque["techset_hashes"]).isdisjoint(alpha["techset_hashes"])
    assert "0x199a03d3" in opaque["forbidden_semantics"]
    assert "0x199a03d3" in alpha["required_semantics"]
    assert "alpha_shader" in BY_ID["lit_alphatest_basic_candidate"]["evidence"]


def test_no_two_profiles_share_techset_identity():
    for index, left in enumerate(PROFILES):
        for right in PROFILES[index + 1 :]:
            for field in ("techset_names", "techset_hashes"):
                assert set(left["source_match"][field]).isdisjoint(
                    right["source_match"][field]
                )


def test_gloss_and_alpha_mask_have_different_roles_in_same_target_slot():
    glass = BY_ID["glass_textured_candidate"]
    decal = BY_ID["lit_decal_normal_candidate"]
    glass_slot = next(b for b in glass["bindings"] if b["target_slot"] == "cosinePowerMap")
    decal_slot = next(b for b in decal["bindings"] if b["target_slot"] == "cosinePowerMap")
    assert glass_slot["source_semantic"] == "0x6d0a6c98"
    assert glass_slot["image_fields"]["semantic"] == "glossMap"
    assert decal_slot["source_semantic"] == "0x338272bc"
    assert decal_slot["image_fields"]["semantic"] == "revealMap"
    assert glass["target"]["materialCategory"] == "Geometry"
    assert decal["target"]["materialCategory"] == "Decal"


def test_water_keeps_normal_and_noise_interpretations_without_tint_guess():
    water = BY_ID["orange_offshore_water_candidate"]
    assert water["source_match"]["techset_hashes"] == ["0x4b0b1287b7c00170"]
    assert water["target"]["materialType"] == "water_shore_nonflat"
    assert water["constants"] == []
    slots = {b["source_semantic"]: b for b in water["bindings"]}
    assert slots["0x1aca7f0e"]["target_slot"] == "detailMap"
    assert slots["0x59d30d0f"]["target_slot"] == "normalMap"
    assert slots["0x73502222"]["target_slot"] == "colorMap03"
    assert slots["0x73502222"]["image_fields"]["coreSemantic"] == "Linear4ch"
    assert all(b["target_slot"] != "colorMap" for b in water["bindings"])
    assert "water_pixels" in water["evidence"]


def test_fresh_flow_water_uses_ramps_and_linear_flow_without_constant_guesses():
    water = BY_ID["lit_water_sim_flow_normal_candidate"]
    assert water["source_match"]["techset_hashes"] == ["0xc5bf4cbd42af83e"]
    assert water["constants"] == []
    bindings = {b["source_semantic"]: b for b in water["bindings"]}
    assert bindings["0x4e82bd61"]["target_slot"] == "colorMap01"
    flow = bindings["0x6592a6e"]
    assert flow["target_slot"] == "colorMap02"
    assert flow["image_fields"]["semantic"] == "multipleMask"
    assert flow["image_fields"]["coreSemantic"] == "Linear4ch"


@pytest.mark.parametrize("profile", PROFILES, ids=lambda p: p["id"])
def test_image_interpretation_is_consistent_with_bo3_enum(profile):
    expected = {
        "diffuseMap": "sRGB3chAlpha",
        "normalMap": "Normal",
        "glossMap": "Linear1ch",
        "revealMap": "Linear1ch",
        "occlusionMap": "Linear1ch",
        "One Channel": "Linear1ch",
        "multipleMask": "Linear4ch",
    }
    for binding in profile["bindings"]:
        fields = binding["image_fields"]
        assert fields["coreSemantic"] == expected[fields["semantic"]]
        assert fields["imageType"] == "Texture"
        assert fields["type"] == "image"
        assert fields["compressionMethod"] in {"compressed", "compressed high color"}
        if fields["semantic"] == "diffuseMap":
            # image.awi selects compMethodSRGB for diffuse/effect; the static
            # DB enum omits these contextual choices. High color maps BC7_SRGB.
            assert fields["compressionMethod"] == "compressed high color"
            assert "compression_contextual_awi" in profile["evidence"]
            assert "compression_static_metadata" in profile["evidence"]
        else:
            assert fields["compressionMethod"] == "compressed"


def test_only_supported_constant_transfers_and_actual_component_indices():
    for profile in PROFILES:
        targets = []
        for constant in profile["constants"]:
            targets.append(constant["target_field"])
            if constant["source_name"] in {"colorTint", "emissiveTint1"}:
                assert constant["conversion"] == "linear_to_srgb"
                assert "source_component" not in constant
                assert constant["target_width"] == 4
                assert constant["alpha_default"] == 1
            else:
                assert constant["source_name"] == "glossRange"
                assert constant["conversion"] == "identity"
                assert constant["source_component"] in (0, 1)
                assert constant["target_field"] == (
                    "glossRangeMin", "glossRangeMax"
                )[constant["source_component"]]
        assert len(targets) == len(set(targets))
