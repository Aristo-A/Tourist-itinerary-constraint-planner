import json
import os
from models import db, Attraction, TravelEdge, StartingHub


DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def normalize_name(name: str) -> str:
    return " ".join(name.strip().lower().split())


def load_preset_into_db(filename: str) -> dict:
    """Replace active attractions, hubs, and travel edges with a dataset JSON file."""
    filepath = os.path.join(DATA_DIR, filename)
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Dataset file not found: {filepath}")

    with open(filepath, "r", encoding="utf-8") as f:
        payload = json.load(f)

    Attraction.query.delete()
    TravelEdge.query.delete()
    StartingHub.query.delete()

    for hub in payload.get("hubs", []):
        db.session.add(
            StartingHub(
                name=hub["name"].strip(),
                zone=hub.get("zone", "Transit Hub"),
                lat=hub.get("lat"),
                lng=hub.get("lng"),
            )
        )

    for item in payload.get("attractions", []):
        raw_name = item["name"]
        db.session.add(
            Attraction(
                name=raw_name,
                normalized_name=normalize_name(raw_name),
                open_time=item["open_time"],
                close_time=item["close_time"],
                visit_duration_mins=int(item["visit_duration_mins"]),
                priority=int(item.get("priority", 3)),
                zone=item.get("zone", "City Center"),
                lat=item.get("lat"),
                lng=item.get("lng"),
            )
        )

    for edge in payload.get("travel_edges", []):
        db.session.add(
            TravelEdge(
                from_location=edge["from_location"].strip(),
                to_location=edge["to_location"].strip(),
                travel_mins=int(edge["travel_mins"]),
            )
        )

    db.session.commit()
    return {
        "dataset_name": payload.get("dataset_name", filename),
        "description": payload.get("description", ""),
        "attractions_count": len(payload.get("attractions", [])),
        "edges_count": len(payload.get("travel_edges", [])),
        "hubs_count": len(payload.get("hubs", [])),
    }


def ensure_seeded():
    """Seed the database with sample_city.json if empty."""
    if Attraction.query.count() == 0 and StartingHub.query.count() == 0:
        load_preset_into_db("sample_city.json")
