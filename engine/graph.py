import math
from typing import Dict, List, Optional, Tuple


class TravelGraph:
    """
    Weighted directed graph for travel times (in minutes) between hubs and attractions.
    Uses explicit edges first, symmetric reverse lookup if undirected fallback is enabled,
    and Haversine urban transit estimation when both endpoints have coordinates.
    """

    def __init__(
        self,
        locations: List[dict],
        edges: List[dict],
        allow_haversine_fallback: bool = True,
    ):
        self.coords: Dict[str, Tuple[float, float]] = {}
        self.location_names: List[str] = []
        self.adj: Dict[str, Dict[str, int]] = {}
        self.allow_haversine_fallback = allow_haversine_fallback

        seen_locs = set()
        for loc in locations:
            name = (loc.get("name") or "").strip()
            if not name:
                continue
            if name not in seen_locs:
                seen_locs.add(name)
                self.location_names.append(name)
                self.adj.setdefault(name, {})
            lat = loc.get("lat")
            lng = loc.get("lng")
            if lat is not None and lng is not None:
                self.coords[name] = (float(lat), float(lng))

        for edge in edges:
            src = (edge.get("from_location") or "").strip()
            dst = (edge.get("to_location") or "").strip()
            mins = int(edge.get("travel_mins", 0))
            if not src or not dst or mins < 0:
                continue
            self.adj.setdefault(src, {})[dst] = mins
            # Keep directed edge explicit, and allow symmetric reverse if not separately defined
            self.adj.setdefault(dst, {})
            if src not in self.adj[dst]:
                self.adj[dst][src] = mins

    @staticmethod
    def _haversine_km(c1: Tuple[float, float], c2: Tuple[float, float]) -> float:
        lat1, lon1 = map(math.radians, c1)
        lat2, lon2 = map(math.radians, c2)
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        )
        return 2 * 6371.0 * math.asin(math.sqrt(a))

    def get_travel_info(self, src: str, dst: str) -> Tuple[Optional[int], str]:
        """
        Return (travel_mins, source_type) where source_type is
        'self', 'explicit', 'haversine', or 'unreachable'.
        """
        src_clean = src.strip()
        dst_clean = dst.strip()

        if src_clean == dst_clean:
            return 0, "self"

        if src_clean in self.adj and dst_clean in self.adj[src_clean]:
            return self.adj[src_clean][dst_clean], "explicit"

        if (
            self.allow_haversine_fallback
            and src_clean in self.coords
            and dst_clean in self.coords
        ):
            dist_km = self._haversine_km(self.coords[src_clean], self.coords[dst_clean])
            # Urban transit estimate: ~18 km/h + 3 min boarding overhead
            est_mins = max(3, int(round((dist_km / 18.0) * 60 + 3)))
            return est_mins, "haversine"

        return None, "unreachable"

    def get_travel_time(self, src: str, dst: str) -> Optional[int]:
        mins, _ = self.get_travel_info(src, dst)
        return mins

    def build_matrix(self, node_names: List[str]) -> dict:
        """Build a matrix representation for the Graph Inspector UI."""
        rows = []
        unreachable_pairs = []
        for src in node_names:
            row_cells = []
            for dst in node_names:
                mins, source_type = self.get_travel_info(src, dst)
                if source_type == "unreachable":
                    unreachable_pairs.append({"from": src, "to": dst})
                row_cells.append(
                    {
                        "to": dst,
                        "mins": mins,
                        "source": source_type,
                    }
                )
            rows.append({"from": src, "cells": row_cells})

        return {
            "nodes": node_names,
            "rows": rows,
            "unreachable_count": len(unreachable_pairs),
            "unreachable_pairs": unreachable_pairs[:20],
        }
