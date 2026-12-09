from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Attraction(db.Model):
    __tablename__ = "attractions"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    normalized_name = db.Column(db.String(120), nullable=False, index=True)
    open_time = db.Column(db.String(10), nullable=False)
    close_time = db.Column(db.String(10), nullable=False)
    visit_duration_mins = db.Column(db.Integer, nullable=False)
    priority = db.Column(db.Integer, nullable=False, default=3)
    zone = db.Column(db.String(80), nullable=True, default="City Center")
    lat = db.Column(db.Float, nullable=True)
    lng = db.Column(db.Float, nullable=True)

    def __init__(
        self,
        *,
        name: str,
        normalized_name: str,
        open_time: str,
        close_time: str,
        visit_duration_mins: int,
        priority: int = 3,
        zone: str | None = "City Center",
        lat: float | None = None,
        lng: float | None = None,
    ) -> None:
        super().__init__()
        self.name = name
        self.normalized_name = normalized_name
        self.open_time = open_time
        self.close_time = close_time
        self.visit_duration_mins = visit_duration_mins
        self.priority = priority
        self.zone = zone
        self.lat = lat
        self.lng = lng

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "normalized_name": self.normalized_name,
            "open_time": self.open_time,
            "close_time": self.close_time,
            "visit_duration_mins": self.visit_duration_mins,
            "priority": self.priority,
            "zone": self.zone or "City Center",
            "lat": self.lat,
            "lng": self.lng,
        }


class TravelEdge(db.Model):
    __tablename__ = "travel_edges"

    id = db.Column(db.Integer, primary_key=True)
    from_location = db.Column(db.String(120), nullable=False, index=True)
    to_location = db.Column(db.String(120), nullable=False, index=True)
    travel_mins = db.Column(db.Integer, nullable=False)

    def __init__(
        self,
        *,
        from_location: str,
        to_location: str,
        travel_mins: int,
    ) -> None:
        super().__init__()
        self.from_location = from_location
        self.to_location = to_location
        self.travel_mins = travel_mins

    def to_dict(self):
        return {
            "id": self.id,
            "from_location": self.from_location,
            "to_location": self.to_location,
            "travel_mins": self.travel_mins,
        }


class StartingHub(db.Model):
    __tablename__ = "starting_hubs"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, unique=True)
    zone = db.Column(db.String(80), nullable=True, default="Transit Hub")
    lat = db.Column(db.Float, nullable=True)
    lng = db.Column(db.Float, nullable=True)

    def __init__(
        self,
        *,
        name: str,
        zone: str | None = "Transit Hub",
        lat: float | None = None,
        lng: float | None = None,
    ) -> None:
        super().__init__()
        self.name = name
        self.zone = zone
        self.lat = lat
        self.lng = lng

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "zone": self.zone or "Transit Hub",
            "lat": self.lat,
            "lng": self.lng,
        }


class ScheduleRun(db.Model):
    __tablename__ = "schedule_runs"

    id = db.Column(db.Integer, primary_key=True)
    strategy_name = db.Column(db.String(50), nullable=False)
    start_time = db.Column(db.String(10), nullable=False)
    available_hours = db.Column(db.Float, nullable=False)
    buffer_mins = db.Column(db.Integer, nullable=False, default=10)
    start_hub = db.Column(db.String(120), nullable=False)
    result_json = db.Column(db.Text, nullable=False)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def __init__(
        self,
        *,
        strategy_name: str,
        start_time: str,
        available_hours: float,
        buffer_mins: int,
        start_hub: str,
        result_json: str,
    ) -> None:
        super().__init__()
        self.strategy_name = strategy_name
        self.start_time = start_time
        self.available_hours = available_hours
        self.buffer_mins = buffer_mins
        self.start_hub = start_hub
        self.result_json = result_json
