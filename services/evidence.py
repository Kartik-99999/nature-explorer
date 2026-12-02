"""Evidence evaluation service for Nature Explorer.

This module evaluates normalized Place records against verifiable OpenStreetMap
evidence dimensions:
- Classification certainty (fact vs inference vs missing information vs conflict)
- Spatial precision and boundary approximation
- Accessibility verification and safety disclaimers
- Feature prominence and natural amenity scale

Does not collapse dimensions into an uncalibrated scalar percentage; preserves
discrete tiers, explicit flags, and deterministic reason codes.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Set, Tuple

from models.evidence import (
    AccessEvidence,
    AccessVerificationTier,
    ClassificationEvidence,
    EligibilityDecision,
    EligibilityStatus,
    EvidenceCertaintyTier,
    PlaceEvidenceProfile,
    ProminenceEvidence,
    ProminenceTier,
    SpatialEvidence,
    SpatialPrecisionTier,
)
from models.place import Place
from services.presentation_diversity import is_generic_name

logger = logging.getLogger(__name__)

# Tags indicating industrial, utility, or artificial contexts that conflict with natural features
CONFLICT_TAG_PAIRS: Tuple[Tuple[str, Set[str]], ...] = (
    ("landuse", {"industrial", "quarry", "landfill", "sewage_treatment", "aquaculture"}),
    ("amenity", {"waste_transfer_station", "recycling", "wastewater_plant"}),
    ("industrial", {"wastewater_plant", "factory", "oil_mill", "mine"}),
    ("water", {"wastewater", "cooling_pond", "settling_pond"}),
)

# Tags indicating artificial drainage or culverts rather than natural streams
ARTIFICIAL_WATERWAY_VALUES: Set[str] = {"drain", "ditch"}
ARTIFICIAL_TUNNEL_VALUES: Set[str] = {"yes", "culvert"}


def evaluate_classification_evidence(place: Place) -> Tuple[ClassificationEvidence, List[str]]:
    """Evaluate classification certainty and detect conflicting or ambiguous tagging."""
    tags = place.tags
    reason_codes: List[str] = []
    category = place.terrain_category

    # 1. Check for conflicting industrial, quarry, or waste tags
    conflicted = False
    conflict_details: Optional[str] = None
    for key, values in CONFLICT_TAG_PAIRS:
        v = tags.get(key, "").lower()
        if v in values:
            conflicted = True
            conflict_details = f"Tag '{key}={v}' indicates industrial/commercial utility context."
            reason_codes.append(f"CONFLICT_{key.upper()}_{v.upper()}")
            break

    if conflicted:
        return (
            ClassificationEvidence(
                tier=EvidenceCertaintyTier.CONFLICTING_EVIDENCE,
                matched_category=category,
                primary_tags={k: tags[k] for k in tags if k in ("natural", "waterway", "landuse")},
                sub_tags=tags,
                rule_id="conflict_detector",
                is_conflicted=True,
                conflict_details=conflict_details,
            ),
            reason_codes,
        )

    # 2. Check for artificial drainage waterways
    waterway_val = tags.get("waterway", "").lower()
    tunnel_val = tags.get("tunnel", "").lower()
    if waterway_val in ARTIFICIAL_WATERWAY_VALUES or tunnel_val in ARTIFICIAL_TUNNEL_VALUES:
        reason_codes.append("INFERRED_ARTIFICIAL_WATERWAY")
        return (
            ClassificationEvidence(
                tier=EvidenceCertaintyTier.REASONABLE_INFERENCE,
                matched_category=category,
                primary_tags={"waterway": waterway_val} if waterway_val else {"tunnel": tunnel_val},
                sub_tags=tags,
                rule_id="artificial_waterway_rule",
                is_conflicted=False,
            ),
            reason_codes,
        )

    # 3. Check for natural water bodies
    if category in ("lakes", "ponds"):
        water_val = tags.get("water", "").lower()
        if water_val in ("lake", "reservoir", "pond"):
            reason_codes.append(f"TAG_EXPLICIT_WATER_{water_val.upper()}")
            return (
                ClassificationEvidence(
                    tier=EvidenceCertaintyTier.STRONGLY_SUPPORTED_FACT,
                    matched_category=category,
                    primary_tags={"natural": "water", "water": water_val},
                    sub_tags=tags,
                    rule_id="explicit_water_subtype",
                    is_conflicted=False,
                ),
                reason_codes,
            )
        elif tags.get("natural") == "water" and not water_val:
            reason_codes.append("TAG_WATER_MISSING_SUBTYPE")
            return (
                ClassificationEvidence(
                    tier=EvidenceCertaintyTier.MISSING_INFORMATION,
                    matched_category=category,
                    primary_tags={"natural": "water"},
                    sub_tags=tags,
                    rule_id="missing_water_subtype",
                    is_conflicted=False,
                ),
                reason_codes,
            )

    # 4. Explicit terrain types
    if category == "springs" and tags.get("natural") == "spring":
        reason_codes.append("TAG_EXPLICIT_SPRING")
        return (
            ClassificationEvidence(
                tier=EvidenceCertaintyTier.STRONGLY_SUPPORTED_FACT,
                matched_category=category,
                primary_tags={"natural": "spring"},
                sub_tags=tags,
                rule_id="explicit_spring",
                is_conflicted=False,
            ),
            reason_codes,
        )

    if category == "rivers" and tags.get("waterway") == "river":
        reason_codes.append("TAG_EXPLICIT_RIVER")
        return (
            ClassificationEvidence(
                tier=EvidenceCertaintyTier.STRONGLY_SUPPORTED_FACT,
                matched_category=category,
                primary_tags={"waterway": "river"},
                sub_tags=tags,
                rule_id="explicit_river",
                is_conflicted=False,
            ),
            reason_codes,
        )

    if category == "hills_peaks" and "natural" in tags and tags["natural"] in ("peak", "volcano", "cliff"):
        reason_codes.append(f"TAG_EXPLICIT_TOPOGRAPHY_{tags['natural'].upper()}")
        return (
            ClassificationEvidence(
                tier=EvidenceCertaintyTier.STRONGLY_SUPPORTED_FACT,
                matched_category=category,
                primary_tags={"natural": tags["natural"]},
                sub_tags=tags,
                rule_id="explicit_topography",
                is_conflicted=False,
            ),
            reason_codes,
        )

    if category == "forests" and tags.get("natural") == "wood":
        reason_codes.append("TAG_EXPLICIT_WOODLAND")
        return (
            ClassificationEvidence(
                tier=EvidenceCertaintyTier.STRONGLY_SUPPORTED_FACT,
                matched_category=category,
                primary_tags={"natural": "wood"},
                sub_tags=tags,
                rule_id="explicit_woodland",
                is_conflicted=False,
            ),
            reason_codes,
        )

    # Fallback inference
    reason_codes.append("TAG_DEFAULT_INFERENCE")
    return (
        ClassificationEvidence(
            tier=EvidenceCertaintyTier.REASONABLE_INFERENCE,
            matched_category=category,
            primary_tags={k: v for k, v in tags.items() if k in ("natural", "waterway", "landuse", "leisure")},
            sub_tags=tags,
            rule_id="standard_registry_inference",
            is_conflicted=False,
        ),
        reason_codes,
    )


def evaluate_spatial_evidence(place: Place) -> Tuple[SpatialEvidence, List[str]]:
    """Evaluate coordinate origin precision and boundary approximation."""
    geom_type = place.geometry_type.lower()
    reason_codes: List[str] = []

    if geom_type == "node_point":
        reason_codes.append("SPATIAL_EXACT_NODE")
        return (
            SpatialEvidence(
                precision_tier=SpatialPrecisionTier.EXACT_POINT,
                geometry_type="node_point",
                estimated_uncertainty_radius_m=10.0,
                is_boundary_approximate=False,
                disclaimer="Exact point coordinate from OpenStreetMap node.",
            ),
            reason_codes,
        )

    if geom_type == "way_center":
        reason_codes.append("SPATIAL_APPROX_WAY_CENTER")
        return (
            SpatialEvidence(
                precision_tier=SpatialPrecisionTier.APPROXIMATE_WAY_CENTER,
                geometry_type="way_center",
                estimated_uncertainty_radius_m=150.0,
                is_boundary_approximate=True,
                disclaimer="Representative center point of OpenStreetMap way; physical boundary or path extends beyond point.",
            ),
            reason_codes,
        )

    # Relation center or fallback
    reason_codes.append("SPATIAL_APPROX_RELATION_CENTER")
    return (
        SpatialEvidence(
            precision_tier=SpatialPrecisionTier.APPROXIMATE_RELATION_CENTER,
            geometry_type=geom_type or "relation_center",
            estimated_uncertainty_radius_m=500.0,
            is_boundary_approximate=True,
            disclaimer="Representative center point of OpenStreetMap relation; physical boundary extends significantly beyond point.",
        ),
        reason_codes,
    )


def evaluate_access_evidence(place: Place) -> Tuple[AccessEvidence, List[str]]:
    """Evaluate accessibility status, positive rights of way, and restrictions."""
    tags = place.tags
    reason_codes: List[str] = []

    access_val = tags.get("access", "").lower()
    foot_val = tags.get("foot", "").lower()

    # 1. Explicit restriction (including private estates, customers-only, and prohibited footpaths)
    if access_val in ("no", "private", "customers", "destination") or foot_val in ("no", "private", "customers"):
        active = f"access={access_val}" if access_val in ("no", "private", "customers", "destination") else f"foot={foot_val}"
        reason_codes.append("ACCESS_RESTRICTED_TAGGED")
        return (
            AccessEvidence(
                verification_tier=AccessVerificationTier.EXPLICIT_RESTRICTED,
                raw_status="restricted",
                positive_tags={},
                restriction_tags={"access": access_val} if access_val else {"foot": foot_val},
                disclaimer=f"Explicit access restriction tagged in OSM ({active}). Entry may be prohibited or restricted.",
            ),
            reason_codes,
        )

    # 2. Permissive access
    if access_val == "permissive" or foot_val == "permissive":
        reason_codes.append("ACCESS_PERMISSIVE_TAGGED")
        return (
            AccessEvidence(
                verification_tier=AccessVerificationTier.PERMISSIVE,
                raw_status="permissive",
                positive_tags={"access": "permissive"},
                restriction_tags={},
                disclaimer="Access is permissive (tolerated by owner, revocable without notice).",
            ),
            reason_codes,
        )

    # 3. Explicit positive access or public park/reserve
    is_public_tag = access_val in ("yes", "public") or foot_val in ("yes", "public", "designated")
    is_public_amenity = tags.get("leisure") in ("park", "nature_reserve") or tags.get("boundary") in (
        "protected_area",
        "national_park",
    )
    if is_public_tag or is_public_amenity:
        pos_dict: Dict[str, str] = {}
        if is_public_tag:
            pos_dict["access"] = access_val or foot_val
            reason_codes.append("ACCESS_PUBLIC_TAGGED")
        if is_public_amenity:
            amenity_k = "leisure" if "leisure" in tags else "boundary"
            pos_dict[amenity_k] = tags[amenity_k]
            reason_codes.append("ACCESS_PUBLIC_DESIGNATION")

        return (
            AccessEvidence(
                verification_tier=AccessVerificationTier.EXPLICIT_PUBLIC,
                raw_status="public",
                positive_tags=pos_dict,
                restriction_tags={},
                disclaimer="Explicit public access or public recreation designation tagged in OpenStreetMap.",
            ),
            reason_codes,
        )

    # 4. Default unverified
    reason_codes.append("ACCESS_UNVERIFIED_DEFAULT")
    return (
        AccessEvidence(
            verification_tier=AccessVerificationTier.UNVERIFIED,
            raw_status="unknown",
            positive_tags={},
            restriction_tags={},
            disclaimer="No explicit access tags in OpenStreetMap; legal right of way and visitor conditions unverified.",
        ),
        reason_codes,
    )


def evaluate_prominence_evidence(
    place: Place,
    classification_tier: EvidenceCertaintyTier,
    is_conflicted: bool,
) -> Tuple[ProminenceEvidence, List[str]]:
    """Evaluate feature distinctiveness, protected status, and scale."""
    tags = place.tags
    reason_codes: List[str] = []

    is_named = bool(place.name and place.name.strip())
    is_generic = is_generic_name(place.name) if is_named else True
    if is_named and not is_generic:
        reason_codes.append("PROMINENCE_NAMED")
    elif is_named and is_generic:
        reason_codes.append("PROMINENCE_GENERIC_NAME")

    # Elevation
    ele_str = tags.get("ele")
    has_elevation = False
    ele_m: Optional[float] = None
    if ele_str:
        try:
            # Clean string e.g. "1198 m" -> 1198.0
            cleaned = ele_str.lower().replace("m", "").replace(",", "").strip()
            ele_m = float(cleaned)
            has_elevation = True
            reason_codes.append(f"PROMINENCE_ELEVATION_{int(ele_m)}M")
        except (ValueError, TypeError):
            pass

    # Protected status & tourist attraction
    is_protected = tags.get("leisure") == "nature_reserve" or tags.get("boundary") in (
        "protected_area",
        "national_park",
    )
    if is_protected:
        reason_codes.append("PROMINENCE_PROTECTED_AREA")

    is_attraction = tags.get("tourism") in ("attraction", "viewpoint")
    if is_attraction:
        reason_codes.append("PROMINENCE_TOURISM_ATTRACTION")

    # Determine ProminenceTier
    waterway_val = tags.get("waterway", "").lower()
    is_utility = (
        is_conflicted
        or waterway_val in ARTIFICIAL_WATERWAY_VALUES
        or tags.get("tunnel") in ARTIFICIAL_TUNNEL_VALUES
    )

    if is_utility or is_generic:
        tier = ProminenceTier.LOW_AMENITY_UTILITY
        reason_codes.append("TIER_LOW_AMENITY_UTILITY")
    elif is_protected or (is_attraction and is_named and not is_generic) or (is_named and not is_generic and has_elevation and ele_m and ele_m >= 1000.0):
        tier = ProminenceTier.PREMIER_REGIONAL
        reason_codes.append("TIER_PREMIER_REGIONAL")
    elif (
        is_named
        and not is_generic
        and place.terrain_category in ("lakes", "rivers", "waterfalls", "springs")
        and place.osm_type in ("relation", "way")
    ):
        tier = ProminenceTier.PREMIER_REGIONAL
        reason_codes.append("TIER_PREMIER_REGIONAL_WATERWAY")
    elif is_named and not is_generic:
        tier = ProminenceTier.LOCAL_NAMED
        reason_codes.append("TIER_LOCAL_NAMED")
    else:
        tier = ProminenceTier.UNNAMED_NATURAL
        reason_codes.append("TIER_UNNAMED_NATURAL")

    return (
        ProminenceEvidence(
            tier=tier,
            is_named=is_named,
            has_elevation=has_elevation,
            elevation_m=ele_m,
            is_protected_area=is_protected,
            is_tourist_attraction=is_attraction,
        ),
        reason_codes,
    )


def evaluate_eligibility_policy(
    place: Place,
    access_ev: AccessEvidence,
    cls_ev: ClassificationEvidence,
) -> Tuple[EligibilityDecision, List[str]]:
    """Evaluate destination recommendation eligibility under safety and access rules.

    Explicit access prohibitions or confirmed hazards CANNOT be overridden by
    prominence, naming, or proximity.
    """
    tags = place.tags
    reason_codes: List[str] = []

    # 1. Prohibited or restricted access
    if access_ev.verification_tier == AccessVerificationTier.EXPLICIT_RESTRICTED or place.access_status == "restricted":
        trigger = dict(access_ev.restriction_tags) or {"access": place.access_status}
        reason_codes.append("POLICY_EXCLUDED_RESTRICTED_ACCESS")
        return (
            EligibilityDecision(
                place_id=place.id,
                status=EligibilityStatus.INELIGIBLE_RESTRICTED,
                is_eligible=False,
                reason_code="POLICY_EXCLUDED_RESTRICTED_ACCESS",
                explanation="Explicit access prohibition tagged in OpenStreetMap (e.g., access=no/private/customers). Excluded from destination recommendations.",
                trigger_tags=trigger,
            ),
            reason_codes,
        )

    # 2. Confirmed industrial, quarry, landfill, or wastewater hazard
    if cls_ev.is_conflicted or any(tags.get(k, "").lower() in v for k, v in CONFLICT_TAG_PAIRS):
        trigger = {}
        for k, v in CONFLICT_TAG_PAIRS:
            val = tags.get(k, "").lower()
            if val in v:
                trigger[k] = val
        reason_codes.append("POLICY_EXCLUDED_HAZARDOUS_FACILITY")
        return (
            EligibilityDecision(
                place_id=place.id,
                status=EligibilityStatus.INELIGIBLE_HAZARD,
                is_eligible=False,
                reason_code="POLICY_EXCLUDED_HAZARDOUS_FACILITY",
                explanation="Active industrial, quarry, landfill, or wastewater facility detected. Excluded from destination recommendations due to safety hazards and lack of visitor amenity.",
                trigger_tags=trigger,
            ),
            reason_codes,
        )

    # 3. Artificial underground culverts or pure utility trenches without recreational natural tags
    tunnel_val = tags.get("tunnel", "").lower()
    waterway_val = tags.get("waterway", "").lower()
    is_pure_utility = (
        tunnel_val in ARTIFICIAL_TUNNEL_VALUES
        or (waterway_val in ARTIFICIAL_WATERWAY_VALUES and not any(t in tags for t in ("leisure", "tourism", "park", "lake", "wood")))
    )
    if is_pure_utility:
        trigger = {"tunnel": tunnel_val} if tunnel_val in ARTIFICIAL_TUNNEL_VALUES else {"waterway": waterway_val}
        reason_codes.append("POLICY_EXCLUDED_ARTIFICIAL_UTILITY")
        return (
            EligibilityDecision(
                place_id=place.id,
                status=EligibilityStatus.INELIGIBLE_UTILITY,
                is_eligible=False,
                reason_code="POLICY_EXCLUDED_ARTIFICIAL_UTILITY",
                explanation="Sub-surface culvert or artificial utility drainage trench without recreational or natural amenity.",
                trigger_tags=trigger,
            ),
            reason_codes,
        )

    # 4. Eligible candidates (with explicit access transparency)
    if access_ev.verification_tier == AccessVerificationTier.EXPLICIT_PUBLIC:
        reason_codes.append("POLICY_ELIGIBLE_PUBLIC_VERIFIED")
        expl = "Verified public access or public recreation designation in OpenStreetMap."
    elif access_ev.verification_tier == AccessVerificationTier.PERMISSIVE:
        reason_codes.append("POLICY_ELIGIBLE_PERMISSIVE_ACCESS")
        expl = "Permissive access tagged in OpenStreetMap (tolerated by owner, subject to revocation)."
    else:
        reason_codes.append("POLICY_ELIGIBLE_UNVERIFIED_UNCERTAIN")
        expl = "No explicit access restrictions detected; legal right of way and visitor conditions unverified in OpenStreetMap."

    return (
        EligibilityDecision(
            place_id=place.id,
            status=EligibilityStatus.ELIGIBLE,
            is_eligible=True,
            reason_code=reason_codes[-1],
            explanation=expl,
            trigger_tags=dict(access_ev.positive_tags),
        ),
        reason_codes,
    )


def evaluate_place_evidence(place: Place) -> PlaceEvidenceProfile:
    """Evaluate comprehensive, multi-dimensional evidence for a Place record.

    Pure, deterministic function. Never mutates the Place object.
    Preserves discrete evidence dimensions, reason codes, and audit notes.
    """
    all_reasons: List[str] = []
    audit_notes: List[str] = []

    # 1. Classification
    cls_ev, cls_reasons = evaluate_classification_evidence(place)
    all_reasons.extend(cls_reasons)
    if cls_ev.is_conflicted:
        audit_notes.append(f"Classification Conflict: {cls_ev.conflict_details}")

    # 2. Spatial
    spatial_ev, spatial_reasons = evaluate_spatial_evidence(place)
    all_reasons.extend(spatial_reasons)

    # 3. Access
    access_ev, access_reasons = evaluate_access_evidence(place)
    all_reasons.extend(access_reasons)
    if access_ev.verification_tier == AccessVerificationTier.EXPLICIT_RESTRICTED:
        audit_notes.append("Access Restricted: Entry tagged private or forbidden.")

    # 4. Prominence
    prom_ev, prom_reasons = evaluate_prominence_evidence(
        place,
        classification_tier=cls_ev.tier,
        is_conflicted=cls_ev.is_conflicted,
    )
    all_reasons.extend(prom_reasons)

    # 5. Eligibility Policy
    eligibility_decision, elig_reasons = evaluate_eligibility_policy(place, access_ev, cls_ev)
    all_reasons.extend(elig_reasons)
    if not eligibility_decision.is_eligible:
        audit_notes.append(f"Policy Excluded: {eligibility_decision.explanation}")

    # Deduplicate reason codes deterministically while maintaining order
    seen: Set[str] = set()
    deduped_reasons: List[str] = []
    for r in all_reasons:
        if r not in seen:
            seen.add(r)
            deduped_reasons.append(r)

    return PlaceEvidenceProfile(
        place_id=place.id,
        classification=cls_ev,
        spatial=spatial_ev,
        access=access_ev,
        prominence=prom_ev,
        eligibility=eligibility_decision,
        reason_codes=deduped_reasons,
        audit_notes=audit_notes,
    )
