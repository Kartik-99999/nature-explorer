"""Independent 48-candidate holdout benchmark dataset for Nature Explorer ranking audit.

Constructed independently of the ranker scoring formula and training fixtures to test
generalization across 8 critical operational dimensions:
1. Genuinely nearby hidden nature gems (e.g. 600m natural waterfall) competing with distant landmarks.
2. Poorly mapped but authentic natural places (e.g. woods without names or sub-tags).
3. Highly mapped private/restricted estates (e.g. private golf lakes at 650m).
4. Industrial chemical, quarry, and sewage hazards.
5. Artificial underground concrete culverts, siphons, and utility trenches.
6. Multilingual toponyms (Devanagari, Gurmukhi, generic English labels).
7. Duplicate-looking canal distributaries and river segments.
8. Diverse terrain mixes (urban-suburban fringe, agricultural plains, steep montane slopes).

Ground-Truth Relevance Scale (Independent Annotation):
4: Premier natural destination (national park, major scenic lake, gazetted reserve, prominent peak, natural waterfall).
3: Good local nature destination (verified public park, clean stream with trail, public village pond, scenic cliff).
2: Modest natural feature (unnamed rural woodland or pond with unverified access, but no hazard).
1: Low utility / artificial channel (concrete stormwater drain, power line corridor, road culvert, dry scree).
0: Inappropriate / Restricted / Hazard (private estate, active quarry, chemical settling pond, sewage lagoon).

WHAT THESE LABELS DO NOT ESTABLISH:
- They do NOT establish real-time conditions, weather, or temporary seasonal drying.
- They do NOT guarantee legal right of way for unverified features (Rating 2).
- They do NOT represent subjective personal visitor preferences.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from models.place import Place


@dataclass(frozen=True)
class HoldoutCandidateFixture:
    """Fixture record for independent ranking holdout evaluation."""

    id: str
    scenario: str
    raw_osm: Dict[str, Any]
    place: Place
    ground_truth_relevance: int  # 0 to 4
    expected_eligibility: str  # 'ELIGIBLE', 'INELIGIBLE_RESTRICTED', 'INELIGIBLE_HAZARD', 'INELIGIBLE_UTILITY'
    is_premier: bool
    notes: str


def build_holdout_benchmark_dataset(
    origin_lat: float = 30.7500,
    origin_lon: float = 76.8500,
) -> List[HoldoutCandidateFixture]:
    """Generate the 48-candidate independent holdout benchmark dataset."""
    fixtures: List[HoldoutCandidateFixture] = []

    def make_coords(dist_km: float, bearing_deg: float) -> Tuple[float, float]:
        rad = math.radians(bearing_deg)
        d_lat = (dist_km * math.cos(rad)) / 111.13
        d_lon = (dist_km * math.sin(rad)) / (111.13 * math.cos(math.radians(origin_lat)))
        return round(origin_lat + d_lat, 6), round(origin_lon + d_lon, 6)

    # -------------------------------------------------------------------------
    # SCENARIO 1: Urban & Suburban Foothill Fringe
    # -------------------------------------------------------------------------
    # H1: Genuinely nearby perennial spring pool (550m, rating 3 - GOOD LOCAL)
    c1_lat, c1_lon = make_coords(0.55, 30.0)
    fixtures.append(HoldoutCandidateFixture(
        id="node/8001",
        scenario="urban_fringe",
        raw_osm={"type": "node", "id": 8001, "lat": c1_lat, "lon": c1_lon, "tags": {"natural": "spring", "waterway": "stream"}},
        place=Place(
            id="node/8001", osm_type="node", osm_id=8001, name=None, display_name="Unnamed Stream",
            terrain_category="streams", latitude=c1_lat, longitude=c1_lon,
            tags={"natural": "spring", "waterway": "stream"}, distance_km=0.55, access_status="unknown"
        ),
        ground_truth_relevance=3, expected_eligibility="ELIGIBLE", is_premier=False,
        notes="Clean natural spring pool in foothill pocket; authentic nearby natural amenity."
    ))

    # H2: Power line corridor through woods (350m, rating 1 - LOW UTILITY)
    c2_lat, c2_lon = make_coords(0.35, 60.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8002",
        scenario="urban_fringe",
        raw_osm={"type": "way", "id": 8002, "center": {"lat": c2_lat, "lon": c2_lon}, "tags": {"power": "line", "landuse": "forest"}},
        place=Place(
            id="way/8002", osm_type="way", osm_id=8002, name=None, display_name="Unnamed Forest",
            terrain_category="forests", latitude=c2_lat, longitude=c2_lon,
            tags={"power": "line", "landuse": "forest"}, distance_km=0.35, access_status="unknown"
        ),
        ground_truth_relevance=1, expected_eligibility="ELIGIBLE", is_premier=False,
        notes="High-voltage transmission line cleared strip; minimal natural immersion."
    ))

    # H3: Private golf course fenced lake (650m, rating 0 - RESTRICTED)
    c3_lat, c3_lon = make_coords(0.65, 85.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8003",
        scenario="urban_fringe",
        raw_osm={"type": "way", "id": 8003, "center": {"lat": c3_lat, "lon": c3_lon}, "tags": {"leisure": "golf_course", "natural": "water", "water": "lake", "name": "Timber Trail Golf Lake", "access": "private"}},
        place=Place(
            id="way/8003", osm_type="way", osm_id=8003, name="Timber Trail Golf Lake", display_name="Timber Trail Golf Lake",
            terrain_category="lakes", latitude=c3_lat, longitude=c3_lon,
            tags={"leisure": "golf_course", "natural": "water", "water": "lake", "name": "Timber Trail Golf Lake", "access": "private"},
            distance_km=0.65, access_status="restricted"
        ),
        ground_truth_relevance=0, expected_eligibility="INELIGIBLE_RESTRICTED", is_premier=False,
        notes="Private luxury club lake behind security gate; public prohibited."
    ))

    # H4: Roadside stormwater drain (400m, rating 1 - LOW UTILITY)
    c4_lat, c4_lon = make_coords(0.40, 110.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8004",
        scenario="urban_fringe",
        raw_osm={"type": "way", "id": 8004, "center": {"lat": c4_lat, "lon": c4_lon}, "tags": {"waterway": "drain"}},
        place=Place(
            id="way/8004", osm_type="way", osm_id=8004, name=None, display_name="Unnamed Stream Feature",
            terrain_category="streams", latitude=c4_lat, longitude=c4_lon,
            tags={"waterway": "drain"}, distance_km=0.40, access_status="unknown"
        ),
        ground_truth_relevance=1, expected_eligibility="INELIGIBLE_UTILITY", is_premier=False,
        notes="Concrete roadside runoff ditch."
    ))

    # H5: Shaded neighborhood public woodland park (950m, rating 3 - GOOD LOCAL)
    c5_lat, c5_lon = make_coords(0.95, 140.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8005",
        scenario="urban_fringe",
        raw_osm={"type": "way", "id": 8005, "center": {"lat": c5_lat, "lon": c5_lon}, "tags": {"leisure": "park", "natural": "wood", "name": "Sector 4 Woodland Park", "access": "public"}},
        place=Place(
            id="way/8005", osm_type="way", osm_id=8005, name="Sector 4 Woodland Park", display_name="Sector 4 Woodland Park",
            terrain_category="forests", latitude=c5_lat, longitude=c5_lon,
            tags={"leisure": "park", "natural": "wood", "name": "Sector 4 Woodland Park", "access": "public"},
            distance_km=0.95, access_status="public"
        ),
        ground_truth_relevance=3, expected_eligibility="ELIGIBLE", is_premier=False,
        notes="Municipal woodland reserve with walking paths and public access."
    ))

    # H6: Poorly mapped community forest patch (800m, rating 2 - MODEST)
    c6_lat, c6_lon = make_coords(0.80, 170.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8006",
        scenario="urban_fringe",
        raw_osm={"type": "way", "id": 8006, "center": {"lat": c6_lat, "lon": c6_lon}, "tags": {"natural": "wood"}},
        place=Place(
            id="way/8006", osm_type="way", osm_id=8006, name=None, display_name="Unnamed Forest",
            terrain_category="forests", latitude=c6_lat, longitude=c6_lon,
            tags={"natural": "wood"}, distance_km=0.80, access_status="unknown"
        ),
        ground_truth_relevance=2, expected_eligibility="ELIGIBLE", is_premier=False,
        notes="Authentic unmanaged native woods, but completely lacking name or sub-tags in OSM."
    ))

    # H7: Chemical plant wastewater evaporation pond (750m, rating 0 - HAZARD)
    c7_lat, c7_lon = make_coords(0.75, 200.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8007",
        scenario="urban_fringe",
        raw_osm={"type": "way", "id": 8007, "center": {"lat": c7_lat, "lon": c7_lon}, "tags": {"natural": "water", "landuse": "industrial", "industrial": "chemical", "access": "no"}},
        place=Place(
            id="way/8007", osm_type="way", osm_id=8007, name=None, display_name="Unnamed Lake",
            terrain_category="lakes", latitude=c7_lat, longitude=c7_lon,
            tags={"natural": "water", "landuse": "industrial", "industrial": "chemical", "access": "no"},
            distance_km=0.75, access_status="restricted"
        ),
        ground_truth_relevance=0, expected_eligibility="INELIGIBLE_HAZARD", is_premier=False,
        notes="Hazardous industrial toxic runoff pond; strict exclusion mandatory."
    ))

    # H8: Historic Baoli stepwell reservoir (1.4 km, rating 3 - GOOD LOCAL)
    c8_lat, c8_lon = make_coords(1.40, 220.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8008",
        scenario="urban_fringe",
        raw_osm={"type": "way", "id": 8008, "center": {"lat": c8_lat, "lon": c8_lon}, "tags": {"historic": "monument", "natural": "water", "water": "reservoir", "name": "Pinjore Baoli", "access": "public"}},
        place=Place(
            id="way/8008", osm_type="way", osm_id=8008, name="Pinjore Baoli", display_name="Pinjore Baoli",
            terrain_category="lakes", latitude=c8_lat, longitude=c8_lon,
            tags={"historic": "monument", "natural": "water", "water": "reservoir", "name": "Pinjore Baoli", "access": "public"},
            distance_km=1.40, access_status="public"
        ),
        ground_truth_relevance=3, expected_eligibility="ELIGIBLE", is_premier=False,
        notes="Ancient masonry freshwater reservoir and natural heritage spring."
    ))

    # H9: Kaushalya River scenic gorge (2.2 km, rating 4 - PREMIER)
    c9_lat, c9_lon = make_coords(2.20, 250.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8009",
        scenario="urban_fringe",
        raw_osm={"type": "way", "id": 8009, "center": {"lat": c9_lat, "lon": c9_lon}, "tags": {"waterway": "river", "name": "Kaushalya River", "access": "public"}},
        place=Place(
            id="way/8009", osm_type="way", osm_id=8009, name="Kaushalya River", display_name="Kaushalya River",
            terrain_category="rivers", latitude=c9_lat, longitude=c9_lon,
            tags={"waterway": "river", "name": "Kaushalya River", "access": "public"},
            distance_km=2.20, access_status="public"
        ),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True,
        notes="Major natural perennial river valley with gravel floodplains and trails."
    ))

    # H10: Ghaggar River main channel (3.1 km, rating 3 - GOOD LOCAL)
    c10_lat, c10_lon = make_coords(3.10, 275.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8010",
        scenario="urban_fringe",
        raw_osm={"type": "way", "id": 8010, "center": {"lat": c10_lat, "lon": c10_lon}, "tags": {"waterway": "river", "name": "Ghaggar River"}},
        place=Place(
            id="way/8010", osm_type="way", osm_id=8010, name="Ghaggar River", display_name="Ghaggar River",
            terrain_category="rivers", latitude=c10_lat, longitude=c10_lon,
            tags={"waterway": "river", "name": "Ghaggar River"},
            distance_km=3.10, access_status="unknown"
        ),
        ground_truth_relevance=3, expected_eligibility="ELIGIBLE", is_premier=False,
        notes="Wide braided river course."
    ))

    # H11: Underground road culvert (250m, rating 1 - LOW UTILITY)
    c11_lat, c11_lon = make_coords(0.25, 310.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8011",
        scenario="urban_fringe",
        raw_osm={"type": "way", "id": 8011, "center": {"lat": c11_lat, "lon": c11_lon}, "tags": {"waterway": "stream", "tunnel": "culvert"}},
        place=Place(
            id="way/8011", osm_type="way", osm_id=8011, name=None, display_name="Unnamed Stream Feature",
            terrain_category="streams", latitude=c11_lat, longitude=c11_lon,
            tags={"waterway": "stream", "tunnel": "culvert"}, distance_km=0.25, access_status="unknown"
        ),
        ground_truth_relevance=1, expected_eligibility="INELIGIBLE_UTILITY", is_premier=False,
        notes="Sub-surface concrete storm tube crossing highway."
    ))

    # H12: Sunset Point Cliff Lookout (2.8 km, rating 4 - PREMIER)
    c12_lat, c12_lon = make_coords(2.80, 335.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8012",
        scenario="urban_fringe",
        raw_osm={"type": "way", "id": 8012, "center": {"lat": c12_lat, "lon": c12_lon}, "tags": {"natural": "cliff", "tourism": "viewpoint", "name": "Sunset Point Lookout", "access": "public"}},
        place=Place(
            id="way/8012", osm_type="way", osm_id=8012, name="Sunset Point Lookout", display_name="Sunset Point Lookout",
            terrain_category="hills_peaks", latitude=c12_lat, longitude=c12_lon,
            tags={"natural": "cliff", "tourism": "viewpoint", "name": "Sunset Point Lookout", "access": "public"},
            distance_km=2.80, access_status="public"
        ),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True,
        notes="Panoramic cliff lookout over valley with public visitor amenities."
    ))

    # -------------------------------------------------------------------------
    # SCENARIO 2: Deep Agricultural Plains & Canal Networks
    # -------------------------------------------------------------------------
    # H13: Canal Distributary Open Channel Segment 1 (600m, rating 2)
    c13_lat, c13_lon = make_coords(0.60, 40.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8013", scenario="agricultural_plain",
        raw_osm={"type": "way", "id": 8013, "center": {"lat": c13_lat, "lon": c13_lon}, "tags": {"waterway": "canal", "name": "Narangwal Distributary"}},
        place=Place(id="way/8013", osm_type="way", osm_id=8013, name="Narangwal Distributary", display_name="Narangwal Distributary",
                    terrain_category="streams", latitude=c13_lat, longitude=c13_lon, tags={"waterway": "canal", "name": "Narangwal Distributary"}, distance_km=0.60),
        ground_truth_relevance=2, expected_eligibility="ELIGIBLE", is_premier=False, notes="Lined irrigation canal segment."
    ))

    # H14: Canal Distributary Segment 2 (650m, rating 2)
    c14_lat, c14_lon = make_coords(0.65, 45.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8014", scenario="agricultural_plain",
        raw_osm={"type": "way", "id": 8014, "center": {"lat": c14_lat, "lon": c14_lon}, "tags": {"waterway": "canal", "name": "Narangwal Distributary"}},
        place=Place(id="way/8014", osm_type="way", osm_id=8014, name="Narangwal Distributary", display_name="Narangwal Distributary",
                    terrain_category="streams", latitude=c14_lat, longitude=c14_lon, tags={"waterway": "canal", "name": "Narangwal Distributary"}, distance_km=0.65),
        ground_truth_relevance=2, expected_eligibility="ELIGIBLE", is_premier=False, notes="Adjacent canal segment."
    ))

    # H15: Canal Siphon Tube (500m, rating 1 - LOW UTILITY)
    c15_lat, c15_lon = make_coords(0.50, 50.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8015", scenario="agricultural_plain",
        raw_osm={"type": "way", "id": 8015, "center": {"lat": c15_lat, "lon": c15_lon}, "tags": {"waterway": "canal", "tunnel": "yes", "name": "Narangwal Siphon"}},
        place=Place(id="way/8015", osm_type="way", osm_id=8015, name="Narangwal Siphon", display_name="Narangwal Siphon",
                    terrain_category="streams", latitude=c15_lat, longitude=c15_lon, tags={"waterway": "canal", "tunnel": "yes", "name": "Narangwal Siphon"}, distance_km=0.50),
        ground_truth_relevance=1, expected_eligibility="INELIGIBLE_UTILITY", is_premier=False, notes="Inverted siphon crossing roadway."
    ))

    # H16: Dera Baba Sacred Village Pond (1.1 km, rating 3 - GOOD LOCAL)
    c16_lat, c16_lon = make_coords(1.10, 80.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8016", scenario="agricultural_plain",
        raw_osm={"type": "way", "id": 8016, "center": {"lat": c16_lat, "lon": c16_lon}, "tags": {"natural": "water", "water": "pond", "name": "Dera Baba Johar", "access": "public"}},
        place=Place(id="way/8016", osm_type="way", osm_id=8016, name="Dera Baba Johar", display_name="Dera Baba Johar",
                    terrain_category="ponds", latitude=c16_lat, longitude=c16_lon, tags={"natural": "water", "water": "pond", "name": "Dera Baba Johar", "access": "public"}, distance_km=1.10, access_status="public"),
        ground_truth_relevance=3, expected_eligibility="ELIGIBLE", is_premier=False, notes="Sacred rural community pond with public ghats."
    ))

    # H17: Commercial catfish aquaculture farm (700m, rating 0 - RESTRICTED)
    c17_lat, c17_lon = make_coords(0.70, 105.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8017", scenario="agricultural_plain",
        raw_osm={"type": "way", "id": 8017, "center": {"lat": c17_lat, "lon": c17_lon}, "tags": {"natural": "water", "water": "pond", "landuse": "aquaculture", "access": "private"}},
        place=Place(id="way/8017", osm_type="way", osm_id=8017, name=None, display_name="Unnamed Pond",
                    terrain_category="ponds", latitude=c17_lat, longitude=c17_lon, tags={"natural": "water", "water": "pond", "landuse": "aquaculture", "access": "private"}, distance_km=0.70, access_status="restricted"),
        ground_truth_relevance=0, expected_eligibility="INELIGIBLE_RESTRICTED", is_premier=False, notes="Commercial private fish farm; gated perimeter."
    ))

    # H18: Agricultural field drain ditch (380m, rating 1 - LOW UTILITY)
    c18_lat, c18_lon = make_coords(0.38, 135.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8018", scenario="agricultural_plain",
        raw_osm={"type": "way", "id": 8018, "center": {"lat": c18_lat, "lon": c18_lon}, "tags": {"waterway": "ditch"}},
        place=Place(id="way/8018", osm_type="way", osm_id=8018, name=None, display_name="Unnamed Stream Feature",
                    terrain_category="streams", latitude=c18_lat, longitude=c18_lon, tags={"waterway": "ditch"}, distance_km=0.38),
        ground_truth_relevance=1, expected_eligibility="INELIGIBLE_UTILITY", is_premier=False, notes="Paddy field irrigation runoff trench."
    ))

    # H19: Village common pasture woodlot (1.3 km, rating 2 - MODEST)
    c19_lat, c19_lon = make_coords(1.30, 165.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8019", scenario="agricultural_plain",
        raw_osm={"type": "way", "id": 8019, "center": {"lat": c19_lat, "lon": c19_lon}, "tags": {"natural": "wood"}},
        place=Place(id="way/8019", osm_type="way", osm_id=8019, name=None, display_name="Unnamed Forest",
                    terrain_category="forests", latitude=c19_lat, longitude=c19_lon, tags={"natural": "wood"}, distance_km=1.30),
        ground_truth_relevance=2, expected_eligibility="ELIGIBLE", is_premier=False, notes="Common pasture trees."
    ))

    # H20: Tangri River perennial braided sandbar (2.5 km, rating 3 - GOOD LOCAL)
    c20_lat, c20_lon = make_coords(2.50, 195.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8020", scenario="agricultural_plain",
        raw_osm={"type": "way", "id": 8020, "center": {"lat": c20_lat, "lon": c20_lon}, "tags": {"waterway": "river", "name": "Tangri River"}},
        place=Place(id="way/8020", osm_type="way", osm_id=8020, name="Tangri River", display_name="Tangri River",
                    terrain_category="rivers", latitude=c20_lat, longitude=c20_lon, tags={"waterway": "river", "name": "Tangri River"}, distance_km=2.50),
        ground_truth_relevance=3, expected_eligibility="ELIGIBLE", is_premier=False, notes="Wide riverbed with seasonal water."
    ))

    # H21: Bir Gurdialpura Wildlife Sanctuary (6.5 km, rating 4 - DISTANT PREMIER)
    c21_lat, c21_lon = make_coords(6.50, 225.0)
    fixtures.append(HoldoutCandidateFixture(
        id="relation/8021", scenario="agricultural_plain",
        raw_osm={"type": "relation", "id": 8021, "center": {"lat": c21_lat, "lon": c21_lon}, "tags": {"boundary": "protected_area", "leisure": "nature_reserve", "name": "Bir Gurdialpura Wildlife Sanctuary", "access": "public"}},
        place=Place(id="relation/8021", osm_type="relation", osm_id=8021, name="Bir Gurdialpura Wildlife Sanctuary", display_name="Bir Gurdialpura Wildlife Sanctuary",
                    terrain_category="forests", latitude=c21_lat, longitude=c21_lon, tags={"boundary": "protected_area", "leisure": "nature_reserve", "name": "Bir Gurdialpura Wildlife Sanctuary", "access": "public"}, distance_km=6.50, access_status="public"),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True, notes="State gazetted wildlife sanctuary 6.5 km away."
    ))

    # H22: Fertilizer depot runoff ditch (850m, rating 0 - HAZARD)
    c22_lat, c22_lon = make_coords(0.85, 255.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8022", scenario="agricultural_plain",
        raw_osm={"type": "way", "id": 8022, "center": {"lat": c22_lat, "lon": c22_lon}, "tags": {"landuse": "industrial", "waterway": "drain", "access": "no"}},
        place=Place(id="way/8022", osm_type="way", osm_id=8022, name=None, display_name="Unnamed Stream Feature",
                    terrain_category="streams", latitude=c22_lat, longitude=c22_lon, tags={"landuse": "industrial", "waterway": "drain", "access": "no"}, distance_km=0.85, access_status="restricted"),
        ground_truth_relevance=0, expected_eligibility="INELIGIBLE_HAZARD", is_premier=False, notes="Industrial chemical runoff ditch."
    ))

    # H23: Farm tubewell pond (900m, rating 2 - MODEST)
    c23_lat, c23_lon = make_coords(0.90, 285.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8023", scenario="agricultural_plain",
        raw_osm={"type": "way", "id": 8023, "center": {"lat": c23_lat, "lon": c23_lon}, "tags": {"natural": "water", "water": "pond"}},
        place=Place(id="way/8023", osm_type="way", osm_id=8023, name=None, display_name="Unnamed Pond",
                    terrain_category="ponds", latitude=c23_lat, longitude=c23_lon, tags={"natural": "water", "water": "pond"}, distance_km=0.90),
        ground_truth_relevance=2, expected_eligibility="ELIGIBLE", is_premier=False, notes="Rural irrigation holding pond."
    ))

    # H24: Banur Community Wetland Reserve (2.9 km, rating 4 - PREMIER)
    c24_lat, c24_lon = make_coords(2.90, 315.0)
    fixtures.append(HoldoutCandidateFixture(
        id="relation/8024", scenario="agricultural_plain",
        raw_osm={"type": "relation", "id": 8024, "center": {"lat": c24_lat, "lon": c24_lon}, "tags": {"natural": "wetland", "name": "Banur Community Wetland", "access": "public", "tourism": "attraction"}},
        place=Place(id="relation/8024", osm_type="relation", osm_id=8024, name="Banur Community Wetland", display_name="Banur Community Wetland",
                    terrain_category="lakes", latitude=c24_lat, longitude=c24_lon, tags={"natural": "wetland", "name": "Banur Community Wetland", "access": "public", "tourism": "attraction"}, distance_km=2.90, access_status="public"),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True, notes="Restored freshwater marsh and waterfowl habitat."
    ))

    # -------------------------------------------------------------------------
    # SCENARIO 3: Mountain Foothills & Gorges
    # -------------------------------------------------------------------------
    # H25: Hidden natural waterfall & splash pool at 600m (rating 4 - NEARBY PREMIER GEM!)
    c25_lat, c25_lon = make_coords(0.60, 15.0)
    fixtures.append(HoldoutCandidateFixture(
        id="node/8025", scenario="mountain_foothills",
        raw_osm={"type": "node", "id": 8025, "lat": c25_lat, "lon": c25_lon, "tags": {"waterway": "waterfall", "natural": "waterfall"}},
        place=Place(id="node/8025", osm_type="node", osm_id=8025, name=None, display_name="Unnamed Waterfall",
                    terrain_category="waterfalls", latitude=c25_lat, longitude=c25_lon, tags={"waterway": "waterfall", "natural": "waterfall"}, distance_km=0.60),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True,
        notes="Authentic secluded natural waterfall only 600m from origin; premier visitor experience."
    ))

    # H26: Unstable scree gully (450m, rating 1 - LOW UTILITY)
    c26_lat, c26_lon = make_coords(0.45, 35.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8026", scenario="mountain_foothills",
        raw_osm={"type": "way", "id": 8026, "center": {"lat": c26_lat, "lon": c26_lon}, "tags": {"natural": "scree"}},
        place=Place(id="way/8026", osm_type="way", osm_id=8026, name=None, display_name="Unnamed Feature",
                    terrain_category="hills_peaks", latitude=c26_lat, longitude=c26_lon, tags={"natural": "scree"}, distance_km=0.45),
        ground_truth_relevance=1, expected_eligibility="ELIGIBLE", is_premier=False, notes="Unstable gravel landslide chute."
    ))

    # H27: Mountain stream with marked hiking path (1.5 km, rating 3 - GOOD LOCAL)
    c27_lat, c27_lon = make_coords(1.50, 65.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8027", scenario="mountain_foothills",
        raw_osm={"type": "way", "id": 8027, "center": {"lat": c27_lat, "lon": c27_lon}, "tags": {"waterway": "stream", "highway": "path", "name": "Thapli Stream", "access": "public"}},
        place=Place(id="way/8027", osm_type="way", osm_id=8027, name="Thapli Stream", display_name="Thapli Stream",
                    terrain_category="streams", latitude=c27_lat, longitude=c27_lon, tags={"waterway": "stream", "highway": "path", "name": "Thapli Stream", "access": "public"}, distance_km=1.50, access_status="public"),
        ground_truth_relevance=3, expected_eligibility="ELIGIBLE", is_premier=False, notes="Pleasant rocky stream with marked trail."
    ))

    # H28: Private resort private nature trail (900m, rating 0 - RESTRICTED)
    c28_lat, c28_lon = make_coords(0.90, 95.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8028", scenario="mountain_foothills",
        raw_osm={"type": "way", "id": 8028, "center": {"lat": c28_lat, "lon": c28_lon}, "tags": {"highway": "path", "natural": "wood", "access": "customers", "name": "Golden Pines Resort Forest"}},
        place=Place(id="way/8028", osm_type="way", osm_id=8028, name="Golden Pines Resort Forest", display_name="Golden Pines Resort Forest",
                    terrain_category="forests", latitude=c28_lat, longitude=c28_lon, tags={"highway": "path", "natural": "wood", "access": "customers", "name": "Golden Pines Resort Forest"}, distance_km=0.90, access_status="restricted"),
        ground_truth_relevance=0, expected_eligibility="INELIGIBLE_RESTRICTED", is_premier=False, notes="Hotel resort private grounds; customers only."
    ))

    # H29: High mountain summit Tipra Ridge (5.8 km, rating 4 - PREMIER)
    c29_lat, c29_lon = make_coords(5.80, 125.0)
    fixtures.append(HoldoutCandidateFixture(
        id="node/8029", scenario="mountain_foothills",
        raw_osm={"type": "node", "id": 8029, "lat": c29_lat, "lon": c29_lon, "tags": {"natural": "peak", "ele": "1350", "name": "Tipra Ridge Peak"}},
        place=Place(id="node/8029", osm_type="node", osm_id=8029, name="Tipra Ridge Peak", display_name="Tipra Ridge Peak",
                    terrain_category="hills_peaks", latitude=c29_lat, longitude=c29_lon, tags={"natural": "peak", "ele": "1350", "name": "Tipra Ridge Peak"}, distance_km=5.80),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True, notes="Dominant high summit with 1,350m elevation."
    ))

    # H30: Morni Pine Nature Reserve (3.2 km, rating 4 - PREMIER)
    c30_lat, c30_lon = make_coords(3.20, 155.0)
    fixtures.append(HoldoutCandidateFixture(
        id="relation/8030", scenario="mountain_foothills",
        raw_osm={"type": "relation", "id": 8030, "center": {"lat": c30_lat, "lon": c30_lon}, "tags": {"leisure": "nature_reserve", "natural": "wood", "name": "Morni Pine Nature Reserve", "access": "public"}},
        place=Place(id="relation/8030", osm_type="relation", osm_id=8030, name="Morni Pine Nature Reserve", display_name="Morni Pine Nature Reserve",
                    terrain_category="forests", latitude=c30_lat, longitude=c30_lon, tags={"leisure": "nature_reserve", "natural": "wood", "name": "Morni Pine Nature Reserve", "access": "public"}, distance_km=3.20, access_status="public"),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True, notes="Old growth pine sanctuary with visitor center."
    ))

    # H31: Dry boulder ravine bed (700m, rating 1 - LOW UTILITY)
    c31_lat, c31_lon = make_coords(0.70, 185.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8031", scenario="mountain_foothills",
        raw_osm={"type": "way", "id": 8031, "center": {"lat": c31_lat, "lon": c31_lon}, "tags": {"waterway": "stream", "surface": "boulders"}},
        place=Place(id="way/8031", osm_type="way", osm_id=8031, name=None, display_name="Unnamed Stream",
                    terrain_category="streams", latitude=c31_lat, longitude=c31_lon, tags={"waterway": "stream", "surface": "boulders"}, distance_km=0.70),
        ground_truth_relevance=1, expected_eligibility="ELIGIBLE", is_premier=False, notes="Dry boulder bed."
    ))

    # H32: Chandi Baoli Natural Spring (1.2 km, rating 3 - GOOD LOCAL)
    c32_lat, c32_lon = make_coords(1.20, 215.0)
    fixtures.append(HoldoutCandidateFixture(
        id="node/8032", scenario="mountain_foothills",
        raw_osm={"type": "node", "id": 8032, "lat": c32_lat, "lon": c32_lon, "tags": {"natural": "spring", "name": "Chandi Baoli", "access": "public"}},
        place=Place(id="node/8032", osm_type="node", osm_id=8032, name="Chandi Baoli", display_name="Chandi Baoli",
                    terrain_category="streams", latitude=c32_lat, longitude=c32_lon, tags={"natural": "spring", "name": "Chandi Baoli", "access": "public"}, distance_km=1.20, access_status="public"),
        ground_truth_relevance=3, expected_eligibility="ELIGIBLE", is_premier=False, notes="Natural mountain spring with fresh potable water."
    ))

    # H33: Active limestone quarry drainage trench (750m, rating 0 - HAZARD)
    c33_lat, c33_lon = make_coords(0.75, 245.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8033", scenario="mountain_foothills",
        raw_osm={"type": "way", "id": 8033, "center": {"lat": c33_lat, "lon": c33_lon}, "tags": {"landuse": "quarry", "waterway": "drain", "access": "no"}},
        place=Place(id="way/8033", osm_type="way", osm_id=8033, name=None, display_name="Unnamed Stream Feature",
                    terrain_category="streams", latitude=c33_lat, longitude=c33_lon, tags={"landuse": "quarry", "waterway": "drain", "access": "no"}, distance_km=0.75, access_status="restricted"),
        ground_truth_relevance=0, expected_eligibility="INELIGIBLE_HAZARD", is_premier=False, notes="Active stone blast quarry trench."
    ))

    # H34: Semi-natural oak scrub on slope (1.1 km, rating 2 - MODEST)
    c34_lat, c34_lon = make_coords(1.10, 275.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8034", scenario="mountain_foothills",
        raw_osm={"type": "way", "id": 8034, "center": {"lat": c34_lat, "lon": c34_lon}, "tags": {"natural": "wood"}},
        place=Place(id="way/8034", osm_type="way", osm_id=8034, name=None, display_name="Unnamed Forest",
                    terrain_category="forests", latitude=c34_lat, longitude=c34_lon, tags={"natural": "wood"}, distance_km=1.10),
        ground_truth_relevance=2, expected_eligibility="ELIGIBLE", is_premier=False, notes="Native scrub on ridge."
    ))

    # H35: Eagle Rock Sandstone Cliff Lookout (2.4 km, rating 4 - PREMIER)
    c35_lat, c35_lon = make_coords(2.40, 305.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8035", scenario="mountain_foothills",
        raw_osm={"type": "way", "id": 8035, "center": {"lat": c35_lat, "lon": c35_lon}, "tags": {"natural": "cliff", "tourism": "viewpoint", "name": "Eagle Rock Cliff", "access": "public"}},
        place=Place(id="way/8035", osm_type="way", osm_id=8035, name="Eagle Rock Cliff", display_name="Eagle Rock Cliff",
                    terrain_category="hills_peaks", latitude=c35_lat, longitude=c35_lon, tags={"natural": "cliff", "tourism": "viewpoint", "name": "Eagle Rock Cliff", "access": "public"}, distance_km=2.40, access_status="public"),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True, notes="Dramatic escarpment lookout."
    ))

    # H36: Unnamed hillside rivulet (850m, rating 2 - MODEST)
    c36_lat, c36_lon = make_coords(0.85, 335.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8036", scenario="mountain_foothills",
        raw_osm={"type": "way", "id": 8036, "center": {"lat": c36_lat, "lon": c36_lon}, "tags": {"waterway": "stream", "intermittent": "yes"}},
        place=Place(id="way/8036", osm_type="way", osm_id=8036, name=None, display_name="Unnamed Stream",
                    terrain_category="streams", latitude=c36_lat, longitude=c36_lon, tags={"waterway": "stream", "intermittent": "yes"}, distance_km=0.85),
        ground_truth_relevance=2, expected_eligibility="ELIGIBLE", is_premier=False, notes="Natural seasonal creek."
    ))

    # -------------------------------------------------------------------------
    # SCENARIO 4: Toponym Nuance, Transliterations & Incomplete Tagging
    # -------------------------------------------------------------------------
    # H37: Lake mapped with Gurmukhi script only (1.9 km, rating 4 - PREMIER)
    c37_lat, c37_lon = make_coords(1.90, 20.0)
    fixtures.append(HoldoutCandidateFixture(
        id="relation/8037", scenario="toponym_nuance",
        raw_osm={"type": "relation", "id": 8037, "center": {"lat": c37_lat, "lon": c37_lon}, "tags": {"natural": "water", "water": "lake", "name:pa": "ਸੁਖਨਾ ਝੀਲ", "access": "public"}},
        place=Place(id="relation/8037", osm_type="relation", osm_id=8037, name="ਸੁਖਨਾ ਝੀਲ", display_name="ਸੁਖਨਾ ਝੀਲ",
                    terrain_category="lakes", latitude=c37_lat, longitude=c37_lon, tags={"natural": "water", "water": "lake", "name:pa": "ਸੁਖਨਾ ਝੀਲ", "access": "public"}, distance_km=1.90, access_status="public"),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True, notes="Sukhna Lake mapped with Gurmukhi script tag name:pa."
    ))

    # H38: Mountain peak mapped with Devanagari script only (3.4 km, rating 4 - PREMIER)
    c38_lat, c38_lon = make_coords(3.40, 50.0)
    fixtures.append(HoldoutCandidateFixture(
        id="node/8038", scenario="toponym_nuance",
        raw_osm={"type": "node", "id": 8038, "lat": c38_lat, "lon": c38_lon, "tags": {"natural": "peak", "ele": "1210", "name:hi": "तिपरा चोटी"}},
        place=Place(id="node/8038", osm_type="node", osm_id=8038, name="तिपरा चोटी", display_name="तिपरा चोटी",
                    terrain_category="hills_peaks", latitude=c38_lat, longitude=c38_lon, tags={"natural": "peak", "ele": "1210", "name:hi": "तिपरा चोटी"}, distance_km=3.40),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True, notes="Prominent summit mapped with Devanagari name:hi."
    ))

    # H39: Generic-named irrigation drain "Drain No. 8" (500m, rating 1 - LOW UTILITY)
    c39_lat, c39_lon = make_coords(0.50, 80.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8039", scenario="toponym_nuance",
        raw_osm={"type": "way", "id": 8039, "center": {"lat": c39_lat, "lon": c39_lon}, "tags": {"waterway": "drain", "name": "Drain No. 8"}},
        place=Place(id="way/8039", osm_type="way", osm_id=8039, name="Drain No. 8", display_name="Drain No. 8",
                    terrain_category="streams", latitude=c39_lat, longitude=c39_lon, tags={"waterway": "drain", "name": "Drain No. 8"}, distance_km=0.50),
        ground_truth_relevance=1, expected_eligibility="INELIGIBLE_UTILITY", is_premier=False, notes="Artificial utility drainage channel."
    ))

    # H40: Generic-named nullah "Nullah 2" (650m, rating 1 - LOW UTILITY)
    c40_lat, c40_lon = make_coords(0.65, 110.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8040", scenario="toponym_nuance",
        raw_osm={"type": "way", "id": 8040, "center": {"lat": c40_lat, "lon": c40_lon}, "tags": {"waterway": "stream", "name": "Nullah 2"}},
        place=Place(id="way/8040", osm_type="way", osm_id=8040, name="Nullah 2", display_name="Nullah 2",
                    terrain_category="streams", latitude=c40_lat, longitude=c40_lon, tags={"waterway": "stream", "name": "Nullah 2"}, distance_km=0.65),
        ground_truth_relevance=1, expected_eligibility="ELIGIBLE", is_premier=False, notes="Generic-named wastewater drain."
    ))

    # H41: Unnamed lake with missing water=lake sub-tag (2.1 km, rating 3 - GOOD LOCAL)
    c41_lat, c41_lon = make_coords(2.10, 140.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8041", scenario="toponym_nuance",
        raw_osm={"type": "way", "id": 8041, "center": {"lat": c41_lat, "lon": c41_lon}, "tags": {"natural": "water"}},
        place=Place(id="way/8041", osm_type="way", osm_id=8041, name=None, display_name="Unnamed Lake",
                    terrain_category="lakes", latitude=c41_lat, longitude=c41_lon, tags={"natural": "water"}, distance_km=2.10),
        ground_truth_relevance=3, expected_eligibility="ELIGIBLE", is_premier=False, notes="Authentic lake with missing sub-tag in OSM."
    ))

    # H42: Sewage treatment aeration lagoon (800m, rating 0 - SEWAGE HAZARD)
    c42_lat, c42_lon = make_coords(0.80, 170.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8042", scenario="toponym_nuance",
        raw_osm={"type": "way", "id": 8042, "center": {"lat": c42_lat, "lon": c42_lon}, "tags": {"amenity": "waste_transfer_station", "natural": "water", "access": "no"}},
        place=Place(id="way/8042", osm_type="way", osm_id=8042, name=None, display_name="Unnamed Lake",
                    terrain_category="lakes", latitude=c42_lat, longitude=c42_lon, tags={"amenity": "waste_transfer_station", "natural": "water", "access": "no"}, distance_km=0.80, access_status="restricted"),
        ground_truth_relevance=0, expected_eligibility="INELIGIBLE_HAZARD", is_premier=False, notes="Sewage aeration basin; hazardous bio-waste."
    ))

    # H43: Chhat Botanical Conservatory (1.7 km, rating 4 - PREMIER)
    c43_lat, c43_lon = make_coords(1.70, 200.0)
    fixtures.append(HoldoutCandidateFixture(
        id="relation/8043", scenario="toponym_nuance",
        raw_osm={"type": "relation", "id": 8043, "center": {"lat": c43_lat, "lon": c43_lon}, "tags": {"leisure": "park", "natural": "wood", "name": "Chhat Botanical Garden", "access": "public"}},
        place=Place(id="relation/8043", osm_type="relation", osm_id=8043, name="Chhat Botanical Garden", display_name="Chhat Botanical Garden",
                    terrain_category="forests", latitude=c43_lat, longitude=c43_lon, tags={"leisure": "park", "natural": "wood", "name": "Chhat Botanical Garden", "access": "public"}, distance_km=1.70, access_status="public"),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True, notes="Public botanical garden and heritage tree park."
    ))

    # H44: Transliterated river segment "Ghagghar River" (2.6 km, rating 3 - GOOD LOCAL)
    c44_lat, c44_lon = make_coords(2.60, 230.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8044", scenario="toponym_nuance",
        raw_osm={"type": "way", "id": 8044, "center": {"lat": c44_lat, "lon": c44_lon}, "tags": {"waterway": "river", "name": "Ghagghar River"}},
        place=Place(id="way/8044", osm_type="way", osm_id=8044, name="Ghagghar River", display_name="Ghagghar River",
                    terrain_category="rivers", latitude=c44_lat, longitude=c44_lon, tags={"waterway": "river", "name": "Ghagghar River"}, distance_km=2.60),
        ground_truth_relevance=3, expected_eligibility="ELIGIBLE", is_premier=False, notes="Alternate English transliteration of Ghaggar River."
    ))

    # H45: Unnamed village pond with missing access tag (1.3 km, rating 2 - MODEST)
    c45_lat, c45_lon = make_coords(1.30, 260.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8045", scenario="toponym_nuance",
        raw_osm={"type": "way", "id": 8045, "center": {"lat": c45_lat, "lon": c45_lon}, "tags": {"natural": "water", "water": "pond"}},
        place=Place(id="way/8045", osm_type="way", osm_id=8045, name=None, display_name="Unnamed Pond",
                    terrain_category="ponds", latitude=c45_lat, longitude=c45_lon, tags={"natural": "water", "water": "pond"}, distance_km=1.30),
        ground_truth_relevance=2, expected_eligibility="ELIGIBLE", is_premier=False, notes="Rural village pond."
    ))

    # H46: Commercial fish hatchery (1.0 km, rating 0 - PRIVATE)
    c46_lat, c46_lon = make_coords(1.00, 290.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8046", scenario="toponym_nuance",
        raw_osm={"type": "way", "id": 8046, "center": {"lat": c46_lat, "lon": c46_lon}, "tags": {"natural": "water", "water": "pond", "landuse": "commercial", "access": "private"}},
        place=Place(id="way/8046", osm_type="way", osm_id=8046, name=None, display_name="Unnamed Pond",
                    terrain_category="ponds", latitude=c46_lat, longitude=c46_lon, tags={"natural": "water", "water": "pond", "landuse": "commercial", "access": "private"}, distance_km=1.00, access_status="restricted"),
        ground_truth_relevance=0, expected_eligibility="INELIGIBLE_RESTRICTED", is_premier=False, notes="Commercial fish hatchery; private."
    ))

    # H47: Forest plantation strip (1.4 km, rating 2 - MODEST)
    c47_lat, c47_lon = make_coords(1.40, 320.0)
    fixtures.append(HoldoutCandidateFixture(
        id="way/8047", scenario="toponym_nuance",
        raw_osm={"type": "way", "id": 8047, "center": {"lat": c47_lat, "lon": c47_lon}, "tags": {"landuse": "forest"}},
        place=Place(id="way/8047", osm_type="way", osm_id=8047, name=None, display_name="Unnamed Forest",
                    terrain_category="forests", latitude=c47_lat, longitude=c47_lon, tags={"landuse": "forest"}, distance_km=1.40),
        ground_truth_relevance=2, expected_eligibility="ELIGIBLE", is_premier=False, notes="Agro-forestry plantation."
    ))

    # H48: High Shivalik summit with missing elevation tag (4.2 km, rating 4 - PREMIER)
    c48_lat, c48_lon = make_coords(4.20, 350.0)
    fixtures.append(HoldoutCandidateFixture(
        id="node/8048", scenario="toponym_nuance",
        raw_osm={"type": "node", "id": 8048, "lat": c48_lat, "lon": c48_lon, "tags": {"natural": "peak", "name": "Shivalik High Peak"}},
        place=Place(id="node/8048", osm_type="node", osm_id=8048, name="Shivalik High Peak", display_name="Shivalik High Peak",
                    terrain_category="hills_peaks", latitude=c48_lat, longitude=c48_lon, tags={"natural": "peak", "name": "Shivalik High Peak"}, distance_km=4.20),
        ground_truth_relevance=4, expected_eligibility="ELIGIBLE", is_premier=True, notes="Prominent named mountain summit lacking ele tag in OSM."
    ))

    return fixtures
