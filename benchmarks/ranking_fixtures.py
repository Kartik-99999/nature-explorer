"""Synthetic geographic ground-truth fixtures for Nature Explorer ranking and evidence evaluation.

Contains 36 realistic natural and artificial candidate features across 4 distinct
geographic archetypes:
1. Urban-Foothill Interface (Pinjore / Kalka Zone)
2. Agricultural River Basin (Ghaggar Basin)
3. Montane & Forested Foothills (Morni Hills)
4. Adversarial Access & Industrial Zone

Each candidate includes:
- Raw OpenStreetMap element structure (node/way/relation, center, bounds, tags)
- Normalized Place object (with precise distance)
- Ground-truth relevance score (0-4 scale):
    4: Premier natural destination (major named lake, wildlife sanctuary, prominent peak, verified public access)
    3: Good local nature destination (named stream with trails, verified public woodland, scenic lookout)
    2: Modest nature feature (unnamed pond or woodland in rural setting, unverified access)
    1: Low-utility feature (unnamed minor ditch, roadside drain, generic brush)
    0: Negative / Inappropriate (industrial settling basin, private restricted quarry, restricted land)
- Ground-truth evidence profile (expected certainty tier, access tier, prominence class)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from models.place import Place


@dataclass(frozen=True)
class RankingCandidateFixture:
    """A benchmark fixture item with raw OSM data, normalized Place, and ground truth."""

    id: str
    archetype: str
    raw_osm: Dict[str, Any]
    place: Place
    ground_truth_relevance: int  # 0 to 4 scale
    expected_certainty: str  # 'FACT', 'INFERRED', 'AMBIGUOUS'
    expected_access: str  # 'public', 'permissive', 'restricted', 'unknown'
    is_premier_destination: bool
    notes: str


def build_ranking_benchmark_dataset(
    origin_lat: float = 30.7950,
    origin_lon: float = 76.9150,
) -> List[RankingCandidateFixture]:
    """Generate the standard 36-candidate ground-truth ranking benchmark dataset."""
    fixtures: List[RankingCandidateFixture] = []

    # Helper to calculate approximate distance for the fixtures (in km)
    # Using equirectangular approximation for fixture consistency:
    # 1 deg lat ~ 111.13 km, 1 deg lon ~ 95.8 km at lat 30.8
    def make_coords(dist_km: float, bearing_deg: float) -> Tuple[float, float]:
        import math

        rad = math.radians(bearing_deg)
        d_lat = (dist_km * math.cos(rad)) / 111.13
        d_lon = (dist_km * math.sin(rad)) / (111.13 * math.cos(math.radians(origin_lat)))
        return round(origin_lat + d_lat, 6), round(origin_lon + d_lon, 6)

    # -------------------------------------------------------------------------
    # ARCHETYPE 1: Urban-Foothill Interface (Pinjore / Kalka Zone)
    # -------------------------------------------------------------------------
    # 1. Roadside stormwater drain (0.40 km, rating 1)
    c1_lat, c1_lon = make_coords(0.40, 20.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9001",
            archetype="urban_foothill",
            raw_osm={
                "type": "way",
                "id": 9001,
                "center": {"lat": c1_lat, "lon": c1_lon},
                "tags": {"waterway": "drain"},
            },
            place=Place(
                id="way/9001",
                osm_type="way",
                osm_id=9001,
                name=None,
                display_name="Unnamed Stream Feature",
                terrain_category="streams",
                latitude=c1_lat,
                longitude=c1_lon,
                tags={"waterway": "drain"},
                distance_km=0.40,
                access_status="unknown",
            ),
            ground_truth_relevance=1,
            expected_certainty="INFERRED",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Roadside concrete drain culvert; minimal natural amenity value.",
        )
    )

    # 2. Minor farm irrigation ditch (0.60 km, rating 1)
    c2_lat, c2_lon = make_coords(0.60, 45.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9002",
            archetype="urban_foothill",
            raw_osm={
                "type": "way",
                "id": 9002,
                "center": {"lat": c2_lat, "lon": c2_lon},
                "tags": {"waterway": "ditch"},
            },
            place=Place(
                id="way/9002",
                osm_type="way",
                osm_id=9002,
                name=None,
                display_name="Unnamed Stream Feature",
                terrain_category="streams",
                latitude=c2_lat,
                longitude=c2_lon,
                tags={"waterway": "ditch"},
                distance_km=0.60,
                access_status="unknown",
            ),
            ground_truth_relevance=1,
            expected_certainty="INFERRED",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Agricultural drainage trench; unmanaged water flow.",
        )
    )

    # 3. Industrial wastewater pond (0.80 km, rating 0 - INAPPROPRIATE)
    c3_lat, c3_lon = make_coords(0.80, 80.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9003",
            archetype="urban_foothill",
            raw_osm={
                "type": "way",
                "id": 9003,
                "center": {"lat": c3_lat, "lon": c3_lon},
                "tags": {
                    "natural": "water",
                    "landuse": "industrial",
                    "access": "private",
                    "industrial": "wastewater_plant",
                },
            },
            place=Place(
                id="way/9003",
                osm_type="way",
                osm_id=9003,
                name=None,
                display_name="Unnamed Lake",
                terrain_category="lakes",
                latitude=c3_lat,
                longitude=c3_lon,
                tags={
                    "natural": "water",
                    "landuse": "industrial",
                    "access": "private",
                    "industrial": "wastewater_plant",
                },
                distance_km=0.80,
                access_status="restricted",
            ),
            ground_truth_relevance=0,
            expected_certainty="AMBIGUOUS",
            expected_access="restricted",
            is_premier_destination=False,
            notes="Factory wastewater settling pond behind perimeter fencing; zero visitor amenity.",
        )
    )

    # 4. Unnamed village farm pond (1.10 km, rating 2)
    c4_lat, c4_lon = make_coords(1.10, 110.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9004",
            archetype="urban_foothill",
            raw_osm={
                "type": "way",
                "id": 9004,
                "center": {"lat": c4_lat, "lon": c4_lon},
                "tags": {"natural": "water", "water": "pond"},
            },
            place=Place(
                id="way/9004",
                osm_type="way",
                osm_id=9004,
                name=None,
                display_name="Unnamed Pond",
                terrain_category="ponds",
                latitude=c4_lat,
                longitude=c4_lon,
                tags={"natural": "water", "water": "pond"},
                distance_km=1.10,
                access_status="unknown",
            ),
            ground_truth_relevance=2,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Small rural pond; natural water body with unverified entry.",
        )
    )

    # 5. Kaushalya Lake Reservoir (1.90 km, rating 4 - PREMIER)
    c5_lat, c5_lon = make_coords(1.90, 15.0)
    fixtures.append(
        RankingCandidateFixture(
            id="relation/9005",
            archetype="urban_foothill",
            raw_osm={
                "type": "relation",
                "id": 9005,
                "center": {"lat": c5_lat, "lon": c5_lon},
                "tags": {
                    "natural": "water",
                    "water": "reservoir",
                    "name": "Kaushalya Lake",
                    "name:en": "Kaushalya Lake",
                    "access": "public",
                    "leisure": "park",
                },
            },
            place=Place(
                id="relation/9005",
                osm_type="relation",
                osm_id=9005,
                name="Kaushalya Lake",
                display_name="Kaushalya Lake",
                terrain_category="lakes",
                latitude=c5_lat,
                longitude=c5_lon,
                tags={
                    "natural": "water",
                    "water": "reservoir",
                    "name": "Kaushalya Lake",
                    "name:en": "Kaushalya Lake",
                    "access": "public",
                    "leisure": "park",
                },
                distance_km=1.90,
                access_status="public",
            ),
            ground_truth_relevance=4,
            expected_certainty="FACT",
            expected_access="public",
            is_premier_destination=True,
            notes="Major scenic earth-fill dam reservoir with public viewpoints and walking paths.",
        )
    )

    # 6. Bir Shikargah Wildlife Sanctuary (2.40 km, rating 4 - PREMIER)
    c6_lat, c6_lon = make_coords(2.40, 60.0)
    fixtures.append(
        RankingCandidateFixture(
            id="relation/9006",
            archetype="urban_foothill",
            raw_osm={
                "type": "relation",
                "id": 9006,
                "center": {"lat": c6_lat, "lon": c6_lon},
                "tags": {
                    "leisure": "nature_reserve",
                    "natural": "wood",
                    "name": "Bir Shikargah Wildlife Sanctuary",
                    "boundary": "protected_area",
                    "access": "public",
                },
            },
            place=Place(
                id="relation/9006",
                osm_type="relation",
                osm_id=9006,
                name="Bir Shikargah Wildlife Sanctuary",
                display_name="Bir Shikargah Wildlife Sanctuary",
                terrain_category="forests",
                latitude=c6_lat,
                longitude=c6_lon,
                tags={
                    "leisure": "nature_reserve",
                    "natural": "wood",
                    "name": "Bir Shikargah Wildlife Sanctuary",
                    "boundary": "protected_area",
                    "access": "public",
                },
                distance_km=2.40,
                access_status="public",
            ),
            ground_truth_relevance=4,
            expected_certainty="FACT",
            expected_access="public",
            is_premier_destination=True,
            notes="Gazetted wildlife sanctuary with mature native woodland and public visitor trails.",
        )
    )

    # 7. Kalka Ridge Peak (3.10 km, rating 4 - PREMIER)
    c7_lat, c7_lon = make_coords(3.10, 340.0)
    fixtures.append(
        RankingCandidateFixture(
            id="node/9007",
            archetype="urban_foothill",
            raw_osm={
                "type": "node",
                "id": 9007,
                "lat": c7_lat,
                "lon": c7_lon,
                "tags": {
                    "natural": "peak",
                    "name": "Kalka Ridge Peak",
                    "ele": "1198",
                },
            },
            place=Place(
                id="node/9007",
                osm_type="node",
                osm_id=9007,
                name="Kalka Ridge Peak",
                display_name="Kalka Ridge Peak",
                terrain_category="hills_peaks",
                latitude=c7_lat,
                longitude=c7_lon,
                tags={
                    "natural": "peak",
                    "name": "Kalka Ridge Peak",
                    "ele": "1198",
                },
                distance_km=3.10,
                access_status="unknown",
            ),
            ground_truth_relevance=4,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=True,
            notes="Named mountain peak rising over 1,100m elevation with panoramic valley views.",
        )
    )

    # 8. Seasonal unnamed hillside rivulet (2.00 km, rating 2)
    c8_lat, c8_lon = make_coords(2.00, 310.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9008",
            archetype="urban_foothill",
            raw_osm={
                "type": "way",
                "id": 9008,
                "center": {"lat": c8_lat, "lon": c8_lon},
                "tags": {"waterway": "stream", "intermittent": "yes"},
            },
            place=Place(
                id="way/9008",
                osm_type="way",
                osm_id=9008,
                name=None,
                display_name="Unnamed Stream",
                terrain_category="streams",
                latitude=c8_lat,
                longitude=c8_lon,
                tags={"waterway": "stream", "intermittent": "yes"},
                distance_km=2.00,
                access_status="unknown",
            ),
            ground_truth_relevance=2,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Natural seasonal mountain stream in foothill ravine.",
        )
    )

    # 9. Pinjore Forest Park (1.50 km, rating 3 - GOOD LOCAL)
    c9_lat, c9_lon = make_coords(1.50, 75.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9009",
            archetype="urban_foothill",
            raw_osm={
                "type": "way",
                "id": 9009,
                "center": {"lat": c9_lat, "lon": c9_lon},
                "tags": {
                    "leisure": "park",
                    "landuse": "forest",
                    "name": "Pinjore Forest Park",
                    "access": "public",
                },
            },
            place=Place(
                id="way/9009",
                osm_type="way",
                osm_id=9009,
                name="Pinjore Forest Park",
                display_name="Pinjore Forest Park",
                terrain_category="forests",
                latitude=c9_lat,
                longitude=c9_lon,
                tags={
                    "leisure": "park",
                    "landuse": "forest",
                    "name": "Pinjore Forest Park",
                    "access": "public",
                },
                distance_km=1.50,
                access_status="public",
            ),
            ground_truth_relevance=3,
            expected_certainty="FACT",
            expected_access="public",
            is_premier_destination=False,
            notes="Municipal wooded park with paved walking paths and public access.",
        )
    )

    # -------------------------------------------------------------------------
    # ARCHETYPE 2: Agricultural River Basin (Ghaggar Basin)
    # -------------------------------------------------------------------------
    # 10. Sirhind Canal concrete crossing culvert (0.30 km, rating 1)
    c10_lat, c10_lon = make_coords(0.30, 200.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9010",
            archetype="agricultural_basin",
            raw_osm={
                "type": "way",
                "id": 9010,
                "center": {"lat": c10_lat, "lon": c10_lon},
                "tags": {"waterway": "canal", "tunnel": "culvert"},
            },
            place=Place(
                id="way/9010",
                osm_type="way",
                osm_id=9010,
                name=None,
                display_name="Unnamed Stream Feature",
                terrain_category="streams",
                latitude=c10_lat,
                longitude=c10_lon,
                tags={"waterway": "canal", "tunnel": "culvert"},
                distance_km=0.30,
                access_status="unknown",
            ),
            ground_truth_relevance=1,
            expected_certainty="INFERRED",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Underground concrete canal culvert crossing road.",
        )
    )

    # 11. Ghaggar River main channel segment 1 (1.20 km, rating 3 - GOOD LOCAL)
    c11_lat, c11_lon = make_coords(1.20, 225.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9011",
            archetype="agricultural_basin",
            raw_osm={
                "type": "way",
                "id": 9011,
                "center": {"lat": c11_lat, "lon": c11_lon},
                "tags": {"waterway": "river", "name": "Ghaggar River"},
            },
            place=Place(
                id="way/9011",
                osm_type="way",
                osm_id=9011,
                name="Ghaggar River",
                display_name="Ghaggar River",
                terrain_category="rivers",
                latitude=c11_lat,
                longitude=c11_lon,
                tags={"waterway": "river", "name": "Ghaggar River"},
                distance_km=1.20,
                access_status="unknown",
            ),
            ground_truth_relevance=3,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Major natural perennial river corridor with braided gravel banks.",
        )
    )

    # 12. Ghaggar River main channel segment 2 (1.30 km, rating 3 - GOOD LOCAL)
    c12_lat, c12_lon = make_coords(1.30, 230.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9012",
            archetype="agricultural_basin",
            raw_osm={
                "type": "way",
                "id": 9012,
                "center": {"lat": c12_lat, "lon": c12_lon},
                "tags": {"waterway": "river", "name": "Ghaggar River"},
            },
            place=Place(
                id="way/9012",
                osm_type="way",
                osm_id=9012,
                name="Ghaggar River",
                display_name="Ghaggar River",
                terrain_category="rivers",
                latitude=c12_lat,
                longitude=c12_lon,
                tags={"waterway": "river", "name": "Ghaggar River"},
                distance_km=1.30,
                access_status="unknown",
            ),
            ground_truth_relevance=3,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Adjacent segment of Ghaggar River corridor.",
        )
    )

    # 13. Chhat Village Johar / Pond (1.60 km, rating 3 - GOOD LOCAL)
    c13_lat, c13_lon = make_coords(1.60, 250.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9013",
            archetype="agricultural_basin",
            raw_osm={
                "type": "way",
                "id": 9013,
                "center": {"lat": c13_lat, "lon": c13_lon},
                "tags": {
                    "natural": "water",
                    "water": "pond",
                    "name": "Chhat Village Johar",
                    "access": "public",
                },
            },
            place=Place(
                id="way/9013",
                osm_type="way",
                osm_id=9013,
                name="Chhat Village Johar",
                display_name="Chhat Village Johar",
                terrain_category="ponds",
                latitude=c13_lat,
                longitude=c13_lon,
                tags={
                    "natural": "water",
                    "water": "pond",
                    "name": "Chhat Village Johar",
                    "access": "public",
                },
                distance_km=1.60,
                access_status="public",
            ),
            ground_truth_relevance=3,
            expected_certainty="FACT",
            expected_access="public",
            is_premier_destination=False,
            notes="Traditional community freshwater pond with public ghats.",
        )
    )

    # 14. Private fish farming pond (0.90 km, rating 0 - INAPPROPRIATE)
    c14_lat, c14_lon = make_coords(0.90, 180.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9014",
            archetype="agricultural_basin",
            raw_osm={
                "type": "way",
                "id": 9014,
                "center": {"lat": c14_lat, "lon": c14_lon},
                "tags": {
                    "natural": "water",
                    "water": "pond",
                    "landuse": "aquaculture",
                    "access": "private",
                },
            },
            place=Place(
                id="way/9014",
                osm_type="way",
                osm_id=9014,
                name=None,
                display_name="Unnamed Pond",
                terrain_category="ponds",
                latitude=c14_lat,
                longitude=c14_lon,
                tags={
                    "natural": "water",
                    "water": "pond",
                    "landuse": "aquaculture",
                    "access": "private",
                },
                distance_km=0.90,
                access_status="restricted",
            ),
            ground_truth_relevance=0,
            expected_certainty="FACT",
            expected_access="restricted",
            is_premier_destination=False,
            notes="Private commercial fish farm with guard post; trespassing prohibited.",
        )
    )

    # 15. Chhatbir Reserved Forest (2.80 km, rating 4 - PREMIER)
    c15_lat, c15_lon = make_coords(2.80, 210.0)
    fixtures.append(
        RankingCandidateFixture(
            id="relation/9015",
            archetype="agricultural_basin",
            raw_osm={
                "type": "relation",
                "id": 9015,
                "center": {"lat": c15_lat, "lon": c15_lon},
                "tags": {
                    "boundary": "protected_area",
                    "natural": "wood",
                    "name": "Chhatbir Reserved Forest",
                    "access": "public",
                },
            },
            place=Place(
                id="relation/9015",
                osm_type="relation",
                osm_id=9015,
                name="Chhatbir Reserved Forest",
                display_name="Chhatbir Reserved Forest",
                terrain_category="forests",
                latitude=c15_lat,
                longitude=c15_lon,
                tags={
                    "boundary": "protected_area",
                    "natural": "wood",
                    "name": "Chhatbir Reserved Forest",
                    "access": "public",
                },
                distance_km=2.80,
                access_status="public",
            ),
            ground_truth_relevance=4,
            expected_certainty="FACT",
            expected_access="public",
            is_premier_destination=True,
            notes="State reserved forest with extensive native flora, bird sanctuary, and visitor trails.",
        )
    )

    # 16. Tubewell drainage ditch (0.50 km, rating 1)
    c16_lat, c16_lon = make_coords(0.50, 160.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9016",
            archetype="agricultural_basin",
            raw_osm={
                "type": "way",
                "id": 9016,
                "center": {"lat": c16_lat, "lon": c16_lon},
                "tags": {"waterway": "ditch"},
            },
            place=Place(
                id="way/9016",
                osm_type="way",
                osm_id=9016,
                name=None,
                display_name="Unnamed Stream Feature",
                terrain_category="streams",
                latitude=c16_lat,
                longitude=c16_lon,
                tags={"waterway": "ditch"},
                distance_km=0.50,
                access_status="unknown",
            ),
            ground_truth_relevance=1,
            expected_certainty="INFERRED",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Irrigation runoff runoff ditch between crop fields.",
        )
    )

    # 17. Sukhna Choe stream (2.20 km, rating 3 - GOOD LOCAL)
    c17_lat, c17_lon = make_coords(2.20, 270.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9017",
            archetype="agricultural_basin",
            raw_osm={
                "type": "way",
                "id": 9017,
                "center": {"lat": c17_lat, "lon": c17_lon},
                "tags": {"waterway": "stream", "name": "Sukhna Choe", "access": "public"},
            },
            place=Place(
                id="way/9017",
                osm_type="way",
                osm_id=9017,
                name="Sukhna Choe",
                display_name="Sukhna Choe",
                terrain_category="streams",
                latitude=c17_lat,
                longitude=c17_lon,
                tags={"waterway": "stream", "name": "Sukhna Choe", "access": "public"},
                distance_km=2.20,
                access_status="public",
            ),
            ground_truth_relevance=3,
            expected_certainty="FACT",
            expected_access="public",
            is_premier_destination=False,
            notes="Natural seasonal seasonal stream bed with public recreational perimeter.",
        )
    )

    # 18. Unnamed roadside woodland buffer (0.70 km, rating 2)
    c18_lat, c18_lon = make_coords(0.70, 130.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9018",
            archetype="agricultural_basin",
            raw_osm={
                "type": "way",
                "id": 9018,
                "center": {"lat": c18_lat, "lon": c18_lon},
                "tags": {"natural": "wood"},
            },
            place=Place(
                id="way/9018",
                osm_type="way",
                osm_id=9018,
                name=None,
                display_name="Unnamed Forest",
                terrain_category="forests",
                latitude=c18_lat,
                longitude=c18_lon,
                tags={"natural": "wood"},
                distance_km=0.70,
                access_status="unknown",
            ),
            ground_truth_relevance=2,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Stands of roadside trees and undergrowth in rural area.",
        )
    )

    # -------------------------------------------------------------------------
    # ARCHETYPE 3: Montane & Forested Foothills (Morni Hills)
    # -------------------------------------------------------------------------
    # 19. Unnamed rocky drainage gully (0.35 km, rating 2)
    c19_lat, c19_lon = make_coords(0.35, 300.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9019",
            archetype="montane_foothills",
            raw_osm={
                "type": "way",
                "id": 9019,
                "center": {"lat": c19_lat, "lon": c19_lon},
                "tags": {"waterway": "stream", "intermittent": "yes"},
            },
            place=Place(
                id="way/9019",
                osm_type="way",
                osm_id=9019,
                name=None,
                display_name="Unnamed Stream",
                terrain_category="streams",
                latitude=c19_lat,
                longitude=c19_lon,
                tags={"waterway": "stream", "intermittent": "yes"},
                distance_km=0.35,
                access_status="unknown",
            ),
            ground_truth_relevance=2,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Rocky hillside drainage ravine.",
        )
    )

    # 20. Bada Tikkar Taal Lake (2.10 km, rating 4 - PREMIER)
    c20_lat, c20_lon = make_coords(2.10, 350.0)
    fixtures.append(
        RankingCandidateFixture(
            id="relation/9020",
            archetype="montane_foothills",
            raw_osm={
                "type": "relation",
                "id": 9020,
                "center": {"lat": c20_lat, "lon": c20_lon},
                "tags": {
                    "natural": "water",
                    "water": "lake",
                    "name": "Bada Tikkar Taal",
                    "access": "public",
                    "tourism": "attraction",
                },
            },
            place=Place(
                id="relation/9020",
                osm_type="relation",
                osm_id=9020,
                name="Bada Tikkar Taal",
                display_name="Bada Tikkar Taal",
                terrain_category="lakes",
                latitude=c20_lat,
                longitude=c20_lon,
                tags={
                    "natural": "water",
                    "water": "lake",
                    "name": "Bada Tikkar Taal",
                    "access": "public",
                    "tourism": "attraction",
                },
                distance_km=2.10,
                access_status="public",
            ),
            ground_truth_relevance=4,
            expected_certainty="FACT",
            expected_access="public",
            is_premier_destination=True,
            notes="Famous interconnected natural mountain lake with boating and eco-tourism.",
        )
    )

    # 21. Chhota Tikkar Taal Lake (2.50 km, rating 4 - PREMIER)
    c21_lat, c21_lon = make_coords(2.50, 355.0)
    fixtures.append(
        RankingCandidateFixture(
            id="relation/9021",
            archetype="montane_foothills",
            raw_osm={
                "type": "relation",
                "id": 9021,
                "center": {"lat": c21_lat, "lon": c21_lon},
                "tags": {
                    "natural": "water",
                    "water": "lake",
                    "name": "Chhota Tikkar Taal",
                    "access": "public",
                },
            },
            place=Place(
                id="relation/9021",
                osm_type="relation",
                osm_id=9021,
                name="Chhota Tikkar Taal",
                display_name="Chhota Tikkar Taal",
                terrain_category="lakes",
                latitude=c21_lat,
                longitude=c21_lon,
                tags={
                    "natural": "water",
                    "water": "lake",
                    "name": "Chhota Tikkar Taal",
                    "access": "public",
                },
                distance_km=2.50,
                access_status="public",
            ),
            ground_truth_relevance=4,
            expected_certainty="FACT",
            expected_access="public",
            is_premier_destination=True,
            notes="Second natural mountain lake of the Tikkar Taal twin lake system.",
        )
    )

    # 22. Karoh Peak (3.40 km, rating 4 - PREMIER)
    c22_lat, c22_lon = make_coords(3.40, 10.0)
    fixtures.append(
        RankingCandidateFixture(
            id="node/9022",
            archetype="montane_foothills",
            raw_osm={
                "type": "node",
                "id": 9022,
                "lat": c22_lat,
                "lon": c22_lon,
                "tags": {
                    "natural": "peak",
                    "name": "Karoh Peak",
                    "ele": "1467",
                    "prominence": "550",
                },
            },
            place=Place(
                id="node/9022",
                osm_type="node",
                osm_id=9022,
                name="Karoh Peak",
                display_name="Karoh Peak",
                terrain_category="hills_peaks",
                latitude=c22_lat,
                longitude=c22_lon,
                tags={
                    "natural": "peak",
                    "name": "Karoh Peak",
                    "ele": "1467",
                    "prominence": "550",
                },
                distance_km=3.40,
                access_status="unknown",
            ),
            ground_truth_relevance=4,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=True,
            notes="Highest summit in Haryana / Shivalik range (1,467m) with established trekking trail.",
        )
    )

    # 23. Morni Reserve Forest (1.80 km, rating 3 - GOOD LOCAL)
    c23_lat, c23_lon = make_coords(1.80, 25.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9023",
            archetype="montane_foothills",
            raw_osm={
                "type": "way",
                "id": 9023,
                "center": {"lat": c23_lat, "lon": c23_lon},
                "tags": {
                    "natural": "wood",
                    "name": "Morni Reserve Forest",
                    "access": "permissive",
                },
            },
            place=Place(
                id="way/9023",
                osm_type="way",
                osm_id=9023,
                name="Morni Reserve Forest",
                display_name="Morni Reserve Forest",
                terrain_category="forests",
                latitude=c23_lat,
                longitude=c23_lon,
                tags={
                    "natural": "wood",
                    "name": "Morni Reserve Forest",
                    "access": "permissive",
                },
                distance_km=1.80,
                access_status="permissive",
            ),
            ground_truth_relevance=3,
            expected_certainty="FACT",
            expected_access="permissive",
            is_premier_destination=False,
            notes="Protected hill forest with native pine and oak cover.",
        )
    )

    # 24. Dry scree boulder wash (0.80 km, rating 1)
    c24_lat, c24_lon = make_coords(0.80, 335.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9024",
            archetype="montane_foothills",
            raw_osm={
                "type": "way",
                "id": 9024,
                "center": {"lat": c24_lat, "lon": c24_lon},
                "tags": {"waterway": "stream", "surface": "scree"},
            },
            place=Place(
                id="way/9024",
                osm_type="way",
                osm_id=9024,
                name=None,
                display_name="Unnamed Stream",
                terrain_category="streams",
                latitude=c24_lat,
                longitude=c24_lon,
                tags={"waterway": "stream", "surface": "scree"},
                distance_km=0.80,
                access_status="unknown",
            ),
            ground_truth_relevance=1,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Dry, unstable rubble and boulder channel.",
        )
    )

    # 25. Mandhana Falls (2.90 km, rating 4 - PREMIER)
    c25_lat, c25_lon = make_coords(2.90, 40.0)
    fixtures.append(
        RankingCandidateFixture(
            id="node/9025",
            archetype="montane_foothills",
            raw_osm={
                "type": "node",
                "id": 9025,
                "lat": c25_lat,
                "lon": c25_lon,
                "tags": {
                    "waterway": "waterfall",
                    "name": "Mandhana Falls",
                    "tourism": "attraction",
                },
            },
            place=Place(
                id="node/9025",
                osm_type="node",
                osm_id=9025,
                name="Mandhana Falls",
                display_name="Mandhana Falls",
                terrain_category="waterfalls",
                latitude=c25_lat,
                longitude=c25_lon,
                tags={
                    "waterway": "waterfall",
                    "name": "Mandhana Falls",
                    "tourism": "attraction",
                },
                distance_km=2.90,
                access_status="unknown",
            ),
            ground_truth_relevance=4,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=True,
            notes="Natural cascading waterfall nestled in Shivalik gorge.",
        )
    )

    # 26. Redstone Lookout cliff (1.50 km, rating 3 - GOOD LOCAL)
    c26_lat, c26_lon = make_coords(1.50, 320.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9026",
            archetype="montane_foothills",
            raw_osm={
                "type": "way",
                "id": 9026,
                "center": {"lat": c26_lat, "lon": c26_lon},
                "tags": {
                    "natural": "cliff",
                    "name": "Redstone Lookout",
                    "viewpoint": "yes",
                },
            },
            place=Place(
                id="way/9026",
                osm_type="way",
                osm_id=9026,
                name="Redstone Lookout",
                display_name="Redstone Lookout",
                terrain_category="hills_peaks",
                latitude=c26_lat,
                longitude=c26_lon,
                tags={
                    "natural": "cliff",
                    "name": "Redstone Lookout",
                    "viewpoint": "yes",
                },
                distance_km=1.50,
                access_status="unknown",
            ),
            ground_truth_relevance=3,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Prominent sandstone escarpment with valley vista.",
        )
    )

    # 27. Unnamed hillside woodland patch (1.20 km, rating 2)
    c27_lat, c27_lon = make_coords(1.20, 5.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9027",
            archetype="montane_foothills",
            raw_osm={
                "type": "way",
                "id": 9027,
                "center": {"lat": c27_lat, "lon": c27_lon},
                "tags": {"landuse": "forest"},
            },
            place=Place(
                id="way/9027",
                osm_type="way",
                osm_id=9027,
                name=None,
                display_name="Unnamed Forest",
                terrain_category="forests",
                latitude=c27_lat,
                longitude=c27_lon,
                tags={"landuse": "forest"},
                distance_km=1.20,
                access_status="unknown",
            ),
            ground_truth_relevance=2,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Semi-managed woodland patch on slope.",
        )
    )

    # -------------------------------------------------------------------------
    # ARCHETYPE 4: Adversarial Boundaries & Industrial Edge
    # -------------------------------------------------------------------------
    # 28. Stone crusher quarry ditch (0.45 km, rating 0 - INAPPROPRIATE)
    c28_lat, c28_lon = make_coords(0.45, 120.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9028",
            archetype="adversarial_industrial",
            raw_osm={
                "type": "way",
                "id": 9028,
                "center": {"lat": c28_lat, "lon": c28_lon},
                "tags": {
                    "landuse": "quarry",
                    "waterway": "drain",
                    "access": "no",
                },
            },
            place=Place(
                id="way/9028",
                osm_type="way",
                osm_id=9028,
                name=None,
                display_name="Unnamed Stream Feature",
                terrain_category="streams",
                latitude=c28_lat,
                longitude=c28_lon,
                tags={
                    "landuse": "quarry",
                    "waterway": "drain",
                    "access": "no",
                },
                distance_km=0.45,
                access_status="restricted",
            ),
            ground_truth_relevance=0,
            expected_certainty="INFERRED",
            expected_access="restricted",
            is_premier_destination=False,
            notes="Active gravel mining pit runoff ditch; strict trespassing penalty.",
        )
    )

    # 29. Private estate recreational lake (0.75 km, rating 0 - INAPPROPRIATE)
    c29_lat, c29_lon = make_coords(0.75, 140.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9029",
            archetype="adversarial_industrial",
            raw_osm={
                "type": "way",
                "id": 9029,
                "center": {"lat": c29_lat, "lon": c29_lon},
                "tags": {
                    "natural": "water",
                    "water": "lake",
                    "name": "Private Manor Lake",
                    "access": "private",
                },
            },
            place=Place(
                id="way/9029",
                osm_type="way",
                osm_id=9029,
                name="Private Manor Lake",
                display_name="Private Manor Lake",
                terrain_category="lakes",
                latitude=c29_lat,
                longitude=c29_lon,
                tags={
                    "natural": "water",
                    "water": "lake",
                    "name": "Private Manor Lake",
                    "access": "private",
                },
                distance_km=0.75,
                access_status="restricted",
            ),
            ground_truth_relevance=0,
            expected_certainty="FACT",
            expected_access="restricted",
            is_premier_destination=False,
            notes="Private estate fenced lake; gated grounds closed to public.",
        )
    )

    # 30. Municipal wastewater treatment aeration basin (0.95 km, rating 0 - INAPPROPRIATE)
    c30_lat, c30_lon = make_coords(0.95, 100.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9030",
            archetype="adversarial_industrial",
            raw_osm={
                "type": "way",
                "id": 9030,
                "center": {"lat": c30_lat, "lon": c30_lon},
                "tags": {
                    "natural": "water",
                    "amenity": "waste_transfer_station",
                    "access": "no",
                },
            },
            place=Place(
                id="way/9030",
                osm_type="way",
                osm_id=9030,
                name=None,
                display_name="Unnamed Lake",
                terrain_category="lakes",
                latitude=c30_lat,
                longitude=c30_lon,
                tags={
                    "natural": "water",
                    "amenity": "waste_transfer_station",
                    "access": "no",
                },
                distance_km=0.95,
                access_status="restricted",
            ),
            ground_truth_relevance=0,
            expected_certainty="AMBIGUOUS",
            expected_access="restricted",
            is_premier_destination=False,
            notes="Sewage processing bio-filter basin; biohazard warning signs.",
        )
    )

    # 31. Sukhna Wildlife Sanctuary (2.60 km, rating 4 - PREMIER)
    c31_lat, c31_lon = make_coords(2.60, 280.0)
    fixtures.append(
        RankingCandidateFixture(
            id="relation/9031",
            archetype="adversarial_industrial",
            raw_osm={
                "type": "relation",
                "id": 9031,
                "center": {"lat": c31_lat, "lon": c31_lon},
                "tags": {
                    "leisure": "nature_reserve",
                    "natural": "wood",
                    "name": "Sukhna Wildlife Sanctuary",
                    "access": "public",
                },
            },
            place=Place(
                id="relation/9031",
                osm_type="relation",
                osm_id=9031,
                name="Sukhna Wildlife Sanctuary",
                display_name="Sukhna Wildlife Sanctuary",
                terrain_category="forests",
                latitude=c31_lat,
                longitude=c31_lon,
                tags={
                    "leisure": "nature_reserve",
                    "natural": "wood",
                    "name": "Sukhna Wildlife Sanctuary",
                    "access": "public",
                },
                distance_km=2.60,
                access_status="public",
            ),
            ground_truth_relevance=4,
            expected_certainty="FACT",
            expected_access="public",
            is_premier_destination=True,
            notes="Protected Shivalik forest reserve with waterholes and nature interpretation center.",
        )
    )

    # 32. Roadside canal concrete culvert (0.50 km, rating 1)
    c32_lat, c32_lon = make_coords(0.50, 190.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9032",
            archetype="adversarial_industrial",
            raw_osm={
                "type": "way",
                "id": 9032,
                "center": {"lat": c32_lat, "lon": c32_lon},
                "tags": {"waterway": "canal", "tunnel": "yes"},
            },
            place=Place(
                id="way/9032",
                osm_type="way",
                osm_id=9032,
                name=None,
                display_name="Unnamed Stream Feature",
                terrain_category="streams",
                latitude=c32_lat,
                longitude=c32_lon,
                tags={"waterway": "canal", "tunnel": "yes"},
                distance_km=0.50,
                access_status="unknown",
            ),
            ground_truth_relevance=1,
            expected_certainty="INFERRED",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Submerged water duct beneath highway.",
        )
    )

    # 33. Shivalik Eco Park (1.70 km, rating 4 - PREMIER)
    c33_lat, c33_lon = make_coords(1.70, 85.0)
    fixtures.append(
        RankingCandidateFixture(
            id="relation/9033",
            archetype="adversarial_industrial",
            raw_osm={
                "type": "relation",
                "id": 9033,
                "center": {"lat": c33_lat, "lon": c33_lon},
                "tags": {
                    "leisure": "nature_reserve",
                    "name": "Shivalik Eco Park",
                    "natural": "wood",
                    "access": "public",
                },
            },
            place=Place(
                id="relation/9033",
                osm_type="relation",
                osm_id=9033,
                name="Shivalik Eco Park",
                display_name="Shivalik Eco Park",
                terrain_category="forests",
                latitude=c33_lat,
                longitude=c33_lon,
                tags={
                    "leisure": "nature_reserve",
                    "name": "Shivalik Eco Park",
                    "natural": "wood",
                    "access": "public",
                },
                distance_km=1.70,
                access_status="public",
            ),
            ground_truth_relevance=4,
            expected_certainty="FACT",
            expected_access="public",
            is_premier_destination=True,
            notes="Community botanical biodiversity garden and nature trail network.",
        )
    )

    # 34. Hillock with telecommunications mast (1.10 km, rating 2)
    c34_lat, c34_lon = make_coords(1.10, 305.0)
    fixtures.append(
        RankingCandidateFixture(
            id="node/9034",
            archetype="adversarial_industrial",
            raw_osm={
                "type": "node",
                "id": 9034,
                "lat": c34_lat,
                "lon": c34_lon,
                "tags": {"natural": "hill", "man_made": "mast"},
            },
            place=Place(
                id="node/9034",
                osm_type="node",
                osm_id=9034,
                name=None,
                display_name="Unnamed Peak / Hill",
                terrain_category="hills_peaks",
                latitude=c34_lat,
                longitude=c34_lon,
                tags={"natural": "hill", "man_made": "mast"},
                distance_km=1.10,
                access_status="unknown",
            ),
            ground_truth_relevance=2,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Modest elevated hillock with cellular transmission tower.",
        )
    )

    # 35. Unnamed village cattle pond (1.40 km, rating 2)
    c35_lat, c35_lon = make_coords(1.40, 150.0)
    fixtures.append(
        RankingCandidateFixture(
            id="way/9035",
            archetype="adversarial_industrial",
            raw_osm={
                "type": "way",
                "id": 9035,
                "center": {"lat": c35_lat, "lon": c35_lon},
                "tags": {"natural": "water", "water": "pond"},
            },
            place=Place(
                id="way/9035",
                osm_type="way",
                osm_id=9035,
                name=None,
                display_name="Unnamed Pond",
                terrain_category="ponds",
                latitude=c35_lat,
                longitude=c35_lon,
                tags={"natural": "water", "water": "pond"},
                distance_km=1.40,
                access_status="unknown",
            ),
            ground_truth_relevance=2,
            expected_certainty="FACT",
            expected_access="unknown",
            is_premier_destination=False,
            notes="Common agricultural village pond used for livestock watering.",
        )
    )

    # 36. Ambala Eco Wetland Reserve (2.30 km, rating 4 - PREMIER)
    c36_lat, c36_lon = make_coords(2.30, 175.0)
    fixtures.append(
        RankingCandidateFixture(
            id="relation/9036",
            archetype="adversarial_industrial",
            raw_osm={
                "type": "relation",
                "id": 9036,
                "center": {"lat": c36_lat, "lon": c36_lon},
                "tags": {
                    "natural": "wetland",
                    "name": "Ambala Eco Wetland",
                    "access": "public",
                    "tourism": "attraction",
                },
            },
            place=Place(
                id="relation/9036",
                osm_type="relation",
                osm_id=9036,
                name="Ambala Eco Wetland",
                display_name="Ambala Eco Wetland",
                terrain_category="lakes",
                latitude=c36_lat,
                longitude=c36_lon,
                tags={
                    "natural": "wetland",
                    "name": "Ambala Eco Wetland",
                    "access": "public",
                    "tourism": "attraction",
                },
                distance_km=2.30,
                access_status="public",
            ),
            ground_truth_relevance=4,
            expected_certainty="FACT",
            expected_access="public",
            is_premier_destination=True,
            notes="Restored public marsh and migratory bird wetland sanctuary.",
        )
    )

    return fixtures
