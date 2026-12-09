import csv
import io
import json
from dataclasses import dataclass
from datetime import datetime, date
from typing import Any, List, Tuple


REFERENCE_DATE = date(2026, 1, 1)


@dataclass
class AttractionNode:
    id: int
    name: str
    normalized_name: str
    open_time_str: str
    close_time_str: str
    open_dt: datetime
    close_dt: datetime
    visit_duration_mins: int
    priority: int
    zone: str
    lat: float | None
    lng: float | None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "normalized_name": self.normalized_name,
            "open_time": self.open_time_str,
            "close_time": self.close_time_str,
            "visit_duration_mins": self.visit_duration_mins,
            "priority": self.priority,
            "zone": self.zone,
            "lat": self.lat,
            "lng": self.lng,
        }


def normalize_name(name: str) -> str:
    return " ".join((name or "").strip().lower().split())


def parse_hhmm(time_str: str) -> datetime:
    cleaned = (time_str or "").strip()
    parsed = datetime.strptime(cleaned, "%H:%M")
    return datetime.combine(REFERENCE_DATE, parsed.time())


def load_and_validate_attractions(
    raw_records: List[Any],
) -> Tuple[List[AttractionNode], List[dict]]:
    """
    Validate raw attraction records (ORM objects or dicts), detect duplicates,
    and parse HH:MM time windows into datetimes.
    Returns (valid_nodes, prefilter_skipped).
    """
    seen_names: dict[str, str] = {}
    valid_nodes: List[AttractionNode] = []
    skipped: List[dict] = []

    for idx, rec in enumerate(raw_records, start=1):
        if isinstance(rec, dict):
            rec_id = rec.get("id", idx)
            name = str(rec.get("name", ""))
            open_str = str(rec.get("open_time", ""))
            close_str = str(rec.get("close_time", ""))
            duration_raw = rec.get("visit_duration_mins", 0)
            priority_raw = rec.get("priority", 3)
            zone = str(rec.get("zone") or "City Center")
            lat = rec.get("lat")
            lng = rec.get("lng")
        else:
            rec_id = rec.id
            name = rec.name
            open_str = rec.open_time
            close_str = rec.close_time
            duration_raw = rec.visit_duration_mins
            priority_raw = rec.priority
            zone = rec.zone or "City Center"
            lat = rec.lat
            lng = rec.lng

        norm = normalize_name(name)
        if not norm:
            skipped.append(
                {
                    "id": rec_id,
                    "name": name or f"Row #{idx}",
                    "zone": zone,
                    "open_time": open_str,
                    "close_time": close_str,
                    "visit_duration_mins": duration_raw,
                    "priority": priority_raw,
                    "tag": "INVALID_RECORD",
                    "category": "invalid",
                    "reason": "Attraction name is empty.",
                }
            )
            continue

        if norm in seen_names:
            skipped.append(
                {
                    "id": rec_id,
                    "name": name.strip() or name,
                    "zone": zone,
                    "open_time": open_str,
                    "close_time": close_str,
                    "visit_duration_mins": int(duration_raw) if str(duration_raw).isdigit() else 0,
                    "priority": int(priority_raw) if str(priority_raw).isdigit() else 3,
                    "tag": "DUPLICATE_ENTRY",
                    "category": "duplicate",
                    "reason": f"Duplicate ID/Name already present in dataset (matches '{seen_names[norm]}').",
                }
            )
            continue

        try:
            open_dt = parse_hhmm(open_str)
            close_dt = parse_hhmm(close_str)
            duration = int(duration_raw)
            priority = max(1, min(5, int(priority_raw)))
        except (ValueError, TypeError) as exc:
            skipped.append(
                {
                    "id": rec_id,
                    "name": name.strip(),
                    "zone": zone,
                    "open_time": open_str,
                    "close_time": close_str,
                    "visit_duration_mins": 0,
                    "priority": 1,
                    "tag": "INVALID_RECORD",
                    "category": "invalid",
                    "reason": f"Invalid time or numeric format: {exc}",
                }
            )
            continue

        if close_dt <= open_dt or duration <= 0:
            skipped.append(
                {
                    "id": rec_id,
                    "name": name.strip(),
                    "zone": zone,
                    "open_time": open_str,
                    "close_time": close_str,
                    "visit_duration_mins": duration,
                    "priority": priority,
                    "tag": "INVALID_RECORD",
                    "category": "invalid",
                    "reason": "Close time must be after open time and visit duration must be positive.",
                }
            )
            continue

        seen_names[norm] = name.strip()
        valid_nodes.append(
            AttractionNode(
                id=rec_id,
                name=name.strip(),
                normalized_name=norm,
                open_time_str=open_dt.strftime("%H:%M"),
                close_time_str=close_dt.strftime("%H:%M"),
                open_dt=open_dt,
                close_dt=close_dt,
                visit_duration_mins=duration,
                priority=priority,
                zone=zone,
                lat=float(lat) if lat is not None and lat != "" else None,
                lng=float(lng) if lng is not None and lng != "" else None,
            )
        )

    return valid_nodes, skipped


def parse_uploaded_file(filename: str, content_bytes: bytes) -> dict:
    """
    Parse an uploaded CSV or JSON dataset file into normalized hubs, attractions, and travel_edges.
    """
    text = content_bytes.decode("utf-8-sig")
    lower = filename.lower()

    if lower.endswith(".json"):
        data = json.loads(text)
        if isinstance(data, list):
            return {"hubs": [], "attractions": data, "travel_edges": []}
        return {
            "hubs": data.get("hubs", []),
            "attractions": data.get("attractions", []),
            "travel_edges": data.get("travel_edges", []),
        }

    if lower.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(text))
        attractions = []
        for row in reader:
            # Support flexible column names
            name = row.get("name") or row.get("Name") or row.get("attraction") or ""
            open_time = row.get("open_time") or row.get("Open Time") or "09:00"
            close_time = row.get("close_time") or row.get("Close Time") or "17:00"
            duration = row.get("visit_duration_mins") or row.get("duration") or row.get("Visit Duration") or 60
            priority = row.get("priority") or row.get("Priority") or 3
            zone = row.get("zone") or row.get("Zone") or "City Center"
            lat = row.get("lat") or row.get("latitude") or None
            lng = row.get("lng") or row.get("lon") or row.get("longitude") or None
            attractions.append(
                {
                    "name": name,
                    "open_time": str(open_time).strip(),
                    "close_time": str(close_time).strip(),
                    "visit_duration_mins": int(float(duration)),
                    "priority": int(float(priority)),
                    "zone": str(zone).strip(),
                    "lat": float(lat) if lat not in (None, "") else None,
                    "lng": float(lng) if lng not in (None, "") else None,
                }
            )
        return {"hubs": [], "attractions": attractions, "travel_edges": []}

    raise ValueError("Unsupported file format. Please upload a .json or .csv file.")
