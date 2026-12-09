import csv
import io
import json
import os
from flask import (
    Flask,
    Response,
    jsonify,
    render_template,
    request,
    session,
)

from engine.graph import TravelGraph
from engine.loader import normalize_name, parse_uploaded_file
from engine.scheduler import compare_strategies, solve_itinerary
from engine.strategies import list_strategies
from models import Attraction, ScheduleRun, StartingHub, TravelEdge, db
from seed import ensure_seeded, load_preset_into_db


def create_app():
    app = Flask(__name__)
    app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev-itinerary-planner-secret")

    os.makedirs(app.instance_path, exist_ok=True)
    db_path = os.path.join(app.instance_path, "itinerary.db")
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{db_path}"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    db.init_app(app)

    with app.app_context():
        db.create_all()
        ensure_seeded()

    def get_active_constraints() -> dict:
        hubs = StartingHub.query.order_by(StartingHub.id.asc()).all()
        default_hub = hubs[0].name if hubs else "Majestic Central Bus & Metro Hub"
        saved = session.get("constraints", {})

        hub_names = {h.name for h in hubs}
        chosen_hub = saved.get("start_hub", default_hub)
        if hub_names and chosen_hub not in hub_names:
            # Also allow an attraction name if selected, otherwise fallback to default hub
            attr_names = {a.name for a in Attraction.query.all()}
            if chosen_hub not in attr_names:
                chosen_hub = default_hub

        return {
            "start_time": saved.get("start_time", "08:30"),
            "available_hours": float(saved.get("available_hours", 7.5)),
            "start_hub": chosen_hub,
            "buffer_mins": int(saved.get("buffer_mins", 10)),
            "strategy": saved.get("strategy", "weighted_ratio"),
            "max_wait_mins": saved.get("max_wait_mins", None),
            "lunch_enabled": bool(saved.get("lunch_enabled", True)),
            "lunch_start": saved.get("lunch_start", "12:30"),
            "lunch_end": saved.get("lunch_end", "14:00"),
            "lunch_duration_mins": int(saved.get("lunch_duration_mins", 45)),
            "active_preset": saved.get("active_preset", "standard"),
        }

    def save_constraints(data: dict) -> dict:
        current = get_active_constraints()
        max_wait = data.get("max_wait_mins", current.get("max_wait_mins"))
        if max_wait in ("", None, "none"):
            max_wait_val = None
        else:
            max_wait_val = int(max_wait)

        lunch_raw = data.get("lunch_enabled", current["lunch_enabled"])
        if isinstance(lunch_raw, str):
            lunch_enabled_val = lunch_raw.lower() in ("true", "1", "on", "yes")
        else:
            lunch_enabled_val = bool(lunch_raw)

        updated = {
            "start_time": str(data.get("start_time", current["start_time"])).strip(),
            "available_hours": float(
                data.get("available_hours", current["available_hours"])
            ),
            "start_hub": str(data.get("start_hub", current["start_hub"])).strip(),
            "buffer_mins": int(data.get("buffer_mins", current["buffer_mins"])),
            "strategy": str(data.get("strategy", current["strategy"])).strip(),
            "max_wait_mins": max_wait_val,
            "lunch_enabled": lunch_enabled_val,
            "lunch_start": str(data.get("lunch_start", current["lunch_start"])).strip(),
            "lunch_end": str(data.get("lunch_end", current["lunch_end"])).strip(),
            "lunch_duration_mins": int(
                data.get("lunch_duration_mins", current["lunch_duration_mins"])
            ),
            "active_preset": str(
                data.get("active_preset", current.get("active_preset", "custom"))
            ),
        }
        session["constraints"] = updated
        return updated

    def load_db_context():
        attractions = Attraction.query.order_by(Attraction.id.asc()).all()
        hubs = [h.to_dict() for h in StartingHub.query.order_by(StartingHub.id.asc()).all()]
        edges = [e.to_dict() for e in TravelEdge.query.order_by(TravelEdge.id.asc()).all()]
        return attractions, hubs, edges

    def run_solver_with_constraints(constraints: dict, persist_run: bool = True) -> dict:
        attractions, hubs, edges = load_db_context()
        result = solve_itinerary(
            raw_attractions=attractions,
            hubs=hubs,
            edges=edges,
            start_time_str=constraints["start_time"],
            available_hours=constraints["available_hours"],
            start_hub=constraints["start_hub"],
            buffer_mins=constraints["buffer_mins"],
            strategy_id=constraints["strategy"],
            max_wait_mins=constraints.get("max_wait_mins"),
            lunch_enabled=constraints.get("lunch_enabled", True),
            lunch_start=constraints.get("lunch_start", "12:30"),
            lunch_end=constraints.get("lunch_end", "14:00"),
            lunch_duration_mins=constraints.get("lunch_duration_mins", 45),
        )
        if persist_run:
            run_row = ScheduleRun(
                strategy_name=constraints["strategy"],
                start_time=constraints["start_time"],
                available_hours=constraints["available_hours"],
                buffer_mins=constraints["buffer_mins"],
                start_hub=constraints["start_hub"],
                result_json=json.dumps(result),
            )
            db.session.add(run_row)
            db.session.commit()
        return result

    # ------------------------------------------------------------------
    # Page Routes (4 focused pages)
    # ------------------------------------------------------------------
    @app.route("/")
    def index():
        constraints = get_active_constraints()
        attractions, hubs, edges = load_db_context()
        preview_result = run_solver_with_constraints(constraints, persist_run=False)
        return render_template(
            "index.html",
            active_page="planner",
            constraints=constraints,
            strategies=list_strategies(),
            hubs=hubs,
            attractions=[a.to_dict() for a in attractions],
            edges_count=len(edges),
            preview=preview_result,
        )

    @app.route("/itinerary")
    def itinerary_page():
        constraints = get_active_constraints()
        result = run_solver_with_constraints(constraints, persist_run=False)
        return render_template(
            "itinerary.html",
            active_page="itinerary",
            constraints=constraints,
            result=result,
            strategies=list_strategies(),
        )

    @app.route("/dataset")
    def dataset_page():
        attractions, hubs, edges = load_db_context()
        all_locs = list(hubs) + [a.to_dict() for a in attractions]
        graph = TravelGraph(all_locs, edges, allow_haversine_fallback=True)
        node_names = []
        seen = set()
        for loc in all_locs:
            name = loc["name"].strip()
            if name and name not in seen:
                seen.add(name)
                node_names.append(name)
        matrix = graph.build_matrix(node_names)
        return render_template(
            "dataset.html",
            active_page="dataset",
            attractions=[a.to_dict() for a in attractions],
            hubs=hubs,
            edges=edges,
            matrix=matrix,
            node_names=node_names,
        )

    @app.route("/compare")
    def compare_page():
        constraints = get_active_constraints()
        attractions, hubs, edges = load_db_context()
        comparison = compare_strategies(
            raw_attractions=attractions,
            hubs=hubs,
            edges=edges,
            start_time_str=constraints["start_time"],
            available_hours=constraints["available_hours"],
            start_hub=constraints["start_hub"],
            buffer_mins=constraints["buffer_mins"],
            max_wait_mins=constraints.get("max_wait_mins"),
            lunch_enabled=constraints.get("lunch_enabled", True),
            lunch_start=constraints.get("lunch_start", "12:30"),
            lunch_end=constraints.get("lunch_end", "14:00"),
            lunch_duration_mins=constraints.get("lunch_duration_mins", 45),
        )
        return render_template(
            "compare.html",
            active_page="compare",
            constraints=constraints,
            comparison=comparison,
        )

    # ------------------------------------------------------------------
    # JSON API Endpoints
    # ------------------------------------------------------------------
    @app.route("/api/solve", methods=["POST"])
    def api_solve():
        payload = request.get_json(silent=True) or {}
        try:
            constraints = save_constraints(payload)
            result = run_solver_with_constraints(constraints, persist_run=True)
            return jsonify({"ok": True, "constraints": constraints, "result": result})
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/preset", methods=["POST"])
    def api_preset():
        payload = request.get_json(silent=True) or {}
        preset = payload.get("preset", "standard")

        preset_configs = {
            "standard": {
                "file": "sample_city.json",
                "constraints": {
                    "start_time": "08:30",
                    "available_hours": 7.5,
                    "start_hub": "Majestic Central Bus & Metro Hub",
                    "buffer_mins": 10,
                    "strategy": "weighted_ratio",
                    "max_wait_mins": None,
                    "lunch_enabled": True,
                    "lunch_start": "12:30",
                    "lunch_end": "14:00",
                    "lunch_duration_mins": 45,
                    "active_preset": "standard",
                },
            },
            "tight": {
                "file": "sample_city.json",
                "constraints": {
                    "start_time": "11:30",
                    "available_hours": 4.0,
                    "start_hub": "Majestic Central Bus & Metro Hub",
                    "buffer_mins": 15,
                    "strategy": "edf",
                    "max_wait_mins": 30,
                    "lunch_enabled": True,
                    "lunch_start": "12:30",
                    "lunch_end": "14:00",
                    "lunch_duration_mins": 30,
                    "active_preset": "tight",
                },
            },
            "edge_cases": {
                "file": "edge_cases.json",
                "constraints": {
                    "start_time": "09:00",
                    "available_hours": 5.5,
                    "start_hub": "Majestic Central Bus & Metro Hub",
                    "buffer_mins": 10,
                    "strategy": "weighted_ratio",
                    "max_wait_mins": None,
                    "lunch_enabled": True,
                    "lunch_start": "12:30",
                    "lunch_end": "14:00",
                    "lunch_duration_mins": 45,
                    "active_preset": "edge_cases",
                },
            },
        }

        if preset not in preset_configs:
            return jsonify({"ok": False, "error": "Unknown preset"}), 400

        cfg = preset_configs[preset]
        dataset_meta = load_preset_into_db(cfg["file"])
        constraints = save_constraints(cfg["constraints"])
        result = run_solver_with_constraints(constraints, persist_run=True)
        hubs = [h.to_dict() for h in StartingHub.query.order_by(StartingHub.id.asc()).all()]

        return jsonify(
            {
                "ok": True,
                "preset": preset,
                "dataset": dataset_meta,
                "constraints": constraints,
                "hubs": hubs,
                "result": result,
            }
        )

    @app.route("/api/compare", methods=["GET"])
    def api_compare():
        constraints = get_active_constraints()
        attractions, hubs, edges = load_db_context()
        comparison = compare_strategies(
            raw_attractions=attractions,
            hubs=hubs,
            edges=edges,
            start_time_str=constraints["start_time"],
            available_hours=constraints["available_hours"],
            start_hub=constraints["start_hub"],
            buffer_mins=constraints["buffer_mins"],
            max_wait_mins=constraints.get("max_wait_mins"),
            lunch_enabled=constraints.get("lunch_enabled", True),
            lunch_start=constraints.get("lunch_start", "12:30"),
            lunch_end=constraints.get("lunch_end", "14:00"),
            lunch_duration_mins=constraints.get("lunch_duration_mins", 45),
        )
        return jsonify({"ok": True, "comparison": comparison})

    @app.route("/api/attractions", methods=["GET", "POST"])
    def api_attractions():
        if request.method == "GET":
            attractions, hubs, edges = load_db_context()
            return jsonify(
                {
                    "ok": True,
                    "attractions": [a.to_dict() for a in attractions],
                    "hubs": hubs,
                    "edges": edges,
                }
            )

        data = request.get_json(silent=True) or {}
        try:
            name = str(data.get("name", ""))
            if not name.strip():
                return jsonify({"ok": False, "error": "Name is required."}), 400
            lat_raw = data.get("lat")
            lng_raw = data.get("lng")
            item = Attraction(
                name=name,
                normalized_name=normalize_name(name),
                open_time=str(data.get("open_time", "09:00")).strip(),
                close_time=str(data.get("close_time", "17:00")).strip(),
                visit_duration_mins=int(data.get("visit_duration_mins", 60)),
                priority=max(1, min(5, int(data.get("priority", 3)))),
                zone=str(data.get("zone", "City Center")).strip() or "City Center",
                lat=float(lat_raw) if lat_raw not in (None, "") else None,
                lng=float(lng_raw) if lng_raw not in (None, "") else None,
            )
            db.session.add(item)
            db.session.commit()
            return jsonify({"ok": True, "attraction": item.to_dict()})
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/attractions/<int:attr_id>", methods=["PUT", "DELETE"])
    def api_attraction_detail(attr_id: int):
        item = Attraction.query.get_or_404(attr_id)
        if request.method == "DELETE":
            db.session.delete(item)
            db.session.commit()
            return jsonify({"ok": True})

        data = request.get_json(silent=True) or {}
        try:
            if "name" in data:
                item.name = str(data["name"])
                item.normalized_name = normalize_name(item.name)
            if "open_time" in data:
                item.open_time = str(data["open_time"]).strip()
            if "close_time" in data:
                item.close_time = str(data["close_time"]).strip()
            if "visit_duration_mins" in data:
                item.visit_duration_mins = int(data["visit_duration_mins"])
            if "priority" in data:
                item.priority = max(1, min(5, int(data["priority"])))
            if "zone" in data:
                item.zone = str(data["zone"]).strip() or "City Center"
            if "lat" in data:
                item.lat = float(data["lat"]) if data["lat"] not in (None, "") else None
            if "lng" in data:
                item.lng = float(data["lng"]) if data["lng"] not in (None, "") else None

            db.session.commit()
            return jsonify({"ok": True, "attraction": item.to_dict()})
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/edges", methods=["POST"])
    def api_edges():
        data = request.get_json(silent=True) or {}
        src = str(data.get("from_location", "")).strip()
        dst = str(data.get("to_location", "")).strip()
        try:
            mins = int(data.get("travel_mins", 10))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "travel_mins must be an integer."}), 400

        if not src or not dst or src == dst or mins < 0:
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": "Provide distinct from/to locations and non-negative travel minutes.",
                    }
                ),
                400,
            )

        existing = TravelEdge.query.filter_by(from_location=src, to_location=dst).first()
        if existing:
            existing.travel_mins = mins
            edge = existing
        else:
            edge = TravelEdge(from_location=src, to_location=dst, travel_mins=mins)
            db.session.add(edge)
        db.session.commit()
        return jsonify({"ok": True, "edge": edge.to_dict()})

    @app.route("/api/edges/<int:edge_id>", methods=["DELETE"])
    def api_edge_delete(edge_id: int):
        edge = TravelEdge.query.get_or_404(edge_id)
        db.session.delete(edge)
        db.session.commit()
        return jsonify({"ok": True})

    @app.route("/api/dataset/upload", methods=["POST"])
    def api_dataset_upload():
        if "file" not in request.files:
            return jsonify({"ok": False, "error": "No file provided."}), 400
        file = request.files["file"]
        mode = request.form.get("mode", "replace")
        if not file.filename:
            return jsonify({"ok": False, "error": "Empty filename."}), 400

        try:
            parsed = parse_uploaded_file(file.filename, file.read())
            if mode == "replace":
                Attraction.query.delete()
                if parsed["hubs"]:
                    StartingHub.query.delete()
                if parsed["travel_edges"]:
                    TravelEdge.query.delete()

            for h in parsed["hubs"]:
                if h.get("name"):
                    db.session.add(
                        StartingHub(
                            name=h["name"].strip(),
                            zone=h.get("zone", "Transit Hub"),
                            lat=h.get("lat"),
                            lng=h.get("lng"),
                        )
                    )

            for a in parsed["attractions"]:
                raw_name = str(a.get("name", ""))
                db.session.add(
                    Attraction(
                        name=raw_name,
                        normalized_name=normalize_name(raw_name),
                        open_time=str(a.get("open_time", "09:00")).strip(),
                        close_time=str(a.get("close_time", "17:00")).strip(),
                        visit_duration_mins=int(a.get("visit_duration_mins", 60)),
                        priority=max(1, min(5, int(a.get("priority", 3)))),
                        zone=str(a.get("zone", "City Center")).strip(),
                        lat=a.get("lat"),
                        lng=a.get("lng"),
                    )
                )

            for e in parsed["travel_edges"]:
                db.session.add(
                    TravelEdge(
                        from_location=str(e["from_location"]).strip(),
                        to_location=str(e["to_location"]).strip(),
                        travel_mins=int(e["travel_mins"]),
                    )
                )

            db.session.commit()
            return jsonify(
                {
                    "ok": True,
                    "added_attractions": len(parsed["attractions"]),
                    "added_edges": len(parsed["travel_edges"]),
                }
            )
        except Exception as exc:
            db.session.rollback()
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/dataset/export", methods=["GET"])
    def api_dataset_export():
        fmt = request.args.get("format", "json").lower()
        attractions, hubs, edges = load_db_context()

        if fmt == "csv":
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(
                [
                    "name",
                    "open_time",
                    "close_time",
                    "visit_duration_mins",
                    "priority",
                    "zone",
                    "lat",
                    "lng",
                ]
            )
            for a in attractions:
                writer.writerow(
                    [
                        a.name,
                        a.open_time,
                        a.close_time,
                        a.visit_duration_mins,
                        a.priority,
                        a.zone or "",
                        a.lat if a.lat is not None else "",
                        a.lng if a.lng is not None else "",
                    ]
                )
            return Response(
                output.getvalue(),
                mimetype="text/csv",
                headers={
                    "Content-Disposition": "attachment; filename=attractions_dataset.csv"
                },
            )

        payload = {
            "dataset_name": "Exported Itinerary Dataset",
            "hubs": hubs,
            "attractions": [a.to_dict() for a in attractions],
            "travel_edges": edges,
        }
        return Response(
            json.dumps(payload, indent=2),
            mimetype="application/json",
            headers={
                "Content-Disposition": "attachment; filename=itinerary_dataset.json"
            },
        )

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
