from typing import Callable, Dict, List


STRATEGIES: Dict[str, dict] = {
    "edf": {
        "id": "edf",
        "name": "Earliest-Closing-First (EDF)",
        "short_name": "Earliest-Closing-First",
        "category": "Greedy Heuristic",
        "badge": "Greedy • Deadline",
        "formula": "min(close_time, travel_mins, -priority)",
        "description": "Greedy heuristic prioritizing attractions that close soonest so tight time-window stops aren't missed.",
    },
    "nearest_neighbor": {
        "id": "nearest_neighbor",
        "name": "Nearest-Next (Shortest Travel)",
        "short_name": "Nearest-Next",
        "category": "Greedy Heuristic",
        "badge": "Greedy • Transit",
        "formula": "min(travel_mins, -priority, close_time)",
        "description": "Greedy heuristic minimizing transit overhead between consecutive stops using graph edge weights.",
    },
    "weighted_ratio": {
        "id": "weighted_ratio",
        "name": "Value-to-Time Ratio",
        "short_name": "Value-to-Time Greedy",
        "category": "Greedy Heuristic",
        "badge": "Greedy • Score/Min",
        "formula": "max(priority / (travel_mins + visit_duration))",
        "description": "Greedy heuristic maximizing priority score per minute spent traveling and visiting.",
    },
    "local_search": {
        "id": "local_search",
        "name": "Local Search Improvement",
        "short_name": "Local Search",
        "category": "Metaheuristic",
        "badge": "Insert • Swap • Reorder",
        "formula": "Greedy init + best-improvement neighborhood",
        "description": "Starts from the best greedy tour and iteratively improves score & transit via insert, swap, and reorder moves.",
    },
    "exact_bnb": {
        "id": "exact_bnb",
        "name": "Exact Branch-and-Bound (N ≤ 10)",
        "short_name": "Exact B&B",
        "category": "Exact OPTW Solver",
        "badge": "Optimal (≤10 nodes)",
        "formula": "Exact search + optimistic upper-bound pruning",
        "description": "Finds the provably optimal OPTW itinerary with lunch & time-window constraints for up to 10 attractions.",
    },
}


def get_strategy_info(strategy_id: str) -> dict:
    return STRATEGIES.get(strategy_id, STRATEGIES["weighted_ratio"])


def list_strategies() -> List[dict]:
    return list(STRATEGIES.values())


def _edf_key(candidate: dict):
    node = candidate["node"]
    lunch_penalty = 1 if candidate.get("needs_lunch_first") else 0
    return (node.close_dt, lunch_penalty, candidate["travel_mins"], -node.priority)


def _nearest_neighbor_key(candidate: dict):
    node = candidate["node"]
    lunch_penalty = 1 if candidate.get("needs_lunch_first") else 0
    return (lunch_penalty, candidate["travel_mins"], -node.priority, node.close_dt)


def _weighted_ratio_key(candidate: dict):
    node = candidate["node"]
    lunch_wait = candidate.get("lunch_wait_mins", 0) + (candidate.get("lunch_duration_mins", 0) if candidate.get("needs_lunch_first") else 0)
    denom = max(1, candidate["travel_mins"] + candidate["wait_mins"] + lunch_wait + node.visit_duration_mins)
    ratio = node.priority / denom
    # Negate ratio so min() selects highest ratio
    return (-ratio, -node.priority, candidate["travel_mins"] + candidate["wait_mins"])


STRATEGY_KEYS: Dict[str, Callable] = {
    "edf": _edf_key,
    "nearest_neighbor": _nearest_neighbor_key,
    "weighted_ratio": _weighted_ratio_key,
}


def select_next_candidate(feasible_candidates: List[dict], strategy_id: str) -> dict:
    key_fn = STRATEGY_KEYS.get(strategy_id, _weighted_ratio_key)
    return min(feasible_candidates, key=key_fn)
