import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from engine.graph import TravelGraph
from engine.loader import AttractionNode, load_and_validate_attractions, parse_hhmm
from engine.strategies import STRATEGIES, get_strategy_info, select_next_candidate


def _compute_lunch_config(
    start_dt: datetime,
    end_limit: datetime,
    lunch_enabled: bool,
    lunch_start_str: str,
    lunch_end_str: str,
    lunch_duration_mins: int,
) -> dict:
    lunch_dur = max(0, int(lunch_duration_mins))
    lunch_start_dt = parse_hhmm(lunch_start_str)
    lunch_end_dt = parse_hhmm(lunch_end_str)
    if lunch_end_dt <= lunch_start_dt:
        lunch_end_dt = lunch_start_dt + timedelta(minutes=max(lunch_dur, 45))

    earliest_start = max(start_dt, lunch_start_dt)
    latest_end = min(end_limit, lunch_end_dt)
    lunch_required = bool(
        lunch_enabled
        and lunch_dur > 0
        and (latest_end - earliest_start) >= timedelta(minutes=lunch_dur)
    )
    return {
        "enabled": bool(lunch_enabled),
        "required": lunch_required,
        "start_str": lunch_start_dt.strftime("%H:%M"),
        "end_str": lunch_end_dt.strftime("%H:%M"),
        "start_dt": lunch_start_dt,
        "end_dt": lunch_end_dt,
        "latest_end_dt": latest_end,
        "duration_mins": lunch_dur,
    }


def _evaluate_candidate(
    node: AttractionNode,
    current_location: str,
    current_time: datetime,
    end_limit: datetime,
    graph: TravelGraph,
    max_wait_mins: Optional[int] = None,
) -> Tuple[bool, Optional[dict], Optional[dict]]:
    """
    Evaluate whether `node` can be visited starting from `current_location` at `current_time`.
    Returns (is_feasible, candidate_eval_dict, skip_record_dict).
    """
    travel_mins, edge_source = graph.get_travel_info(current_location, node.name)
    if travel_mins is None:
        return (
            False,
            None,
            {
                "id": node.id,
                "name": node.name,
                "zone": node.zone,
                "open_time": node.open_time_str,
                "close_time": node.close_time_str,
                "visit_duration_mins": node.visit_duration_mins,
                "priority": node.priority,
                "lat": node.lat,
                "lng": node.lng,
                "tag": "UNREACHABLE",
                "category": "travel infeasible",
                "reason": f"No travel edge or coordinates available from '{current_location}' to '{node.name}'.",
            },
        )

    arrival_dt = current_time + timedelta(minutes=travel_mins)

    if arrival_dt < node.open_dt:
        wait_mins = int((node.open_dt - arrival_dt).total_seconds() // 60)
        effective_start = node.open_dt
    else:
        wait_mins = 0
        effective_start = arrival_dt

    if max_wait_mins is not None and wait_mins > max_wait_mins:
        return (
            False,
            None,
            {
                "id": node.id,
                "name": node.name,
                "zone": node.zone,
                "open_time": node.open_time_str,
                "close_time": node.close_time_str,
                "visit_duration_mins": node.visit_duration_mins,
                "priority": node.priority,
                "lat": node.lat,
                "lng": node.lng,
                "tag": "EXCESSIVE_WAIT",
                "category": "no time",
                "reason": f"Arrives at {arrival_dt.strftime('%H:%M')}; waiting {wait_mins}m until {node.open_time_str} opening exceeds {max_wait_mins}m max wait.",
            },
        )

    finish_dt = effective_start + timedelta(minutes=node.visit_duration_mins)

    if effective_start >= node.close_dt:
        return (
            False,
            None,
            {
                "id": node.id,
                "name": node.name,
                "zone": node.zone,
                "open_time": node.open_time_str,
                "close_time": node.close_time_str,
                "visit_duration_mins": node.visit_duration_mins,
                "priority": node.priority,
                "lat": node.lat,
                "lng": node.lng,
                "tag": "CLOSED_WINDOW",
                "category": "closed",
                "reason": f"Arrives at {arrival_dt.strftime('%H:%M')}; attraction closes at {node.close_time_str}.",
            },
        )

    if finish_dt > node.close_dt:
        return (
            False,
            None,
            {
                "id": node.id,
                "name": node.name,
                "zone": node.zone,
                "open_time": node.open_time_str,
                "close_time": node.close_time_str,
                "visit_duration_mins": node.visit_duration_mins,
                "priority": node.priority,
                "lat": node.lat,
                "lng": node.lng,
                "tag": "INSUFFICIENT_VISIT_TIME",
                "category": "no time",
                "reason": f"Closes at {node.close_time_str} before full {node.visit_duration_mins}-min visit can finish (would end at {finish_dt.strftime('%H:%M')}).",
            },
        )

    if finish_dt > end_limit:
        return (
            False,
            None,
            {
                "id": node.id,
                "name": node.name,
                "zone": node.zone,
                "open_time": node.open_time_str,
                "close_time": node.close_time_str,
                "visit_duration_mins": node.visit_duration_mins,
                "priority": node.priority,
                "lat": node.lat,
                "lng": node.lng,
                "tag": "EXCEEDS_DAY_LIMIT",
                "category": "no time",
                "reason": f"End time ({finish_dt.strftime('%H:%M')}) exceeds user's {end_limit.strftime('%H:%M')} limit.",
            },
        )

    return (
        True,
        {
            "node": node,
            "travel_mins": travel_mins,
            "edge_source": edge_source,
            "arrival_dt": arrival_dt,
            "wait_mins": wait_mins,
            "effective_start_dt": effective_start,
            "finish_dt": finish_dt,
        },
        None,
    )


def _try_take_lunch_now(current_time: datetime, lunch_cfg: dict) -> Tuple[bool, Optional[dict]]:
    if not lunch_cfg["required"]:
        return False, None
    lunch_wait = 0
    if current_time < lunch_cfg["start_dt"]:
        lunch_wait = int((lunch_cfg["start_dt"] - current_time).total_seconds() // 60)
        lunch_start = lunch_cfg["start_dt"]
    else:
        lunch_start = current_time
    lunch_end = lunch_start + timedelta(minutes=lunch_cfg["duration_mins"])
    if lunch_end > lunch_cfg["latest_end_dt"]:
        return False, None
    return True, {
        "start_dt": lunch_start,
        "end_dt": lunch_end,
        "wait_mins": lunch_wait,
        "duration_mins": lunch_cfg["duration_mins"],
    }


def _can_still_fit_lunch_after(finish_dt: datetime, buffer_mins: int, lunch_cfg: dict) -> bool:
    if not lunch_cfg["required"]:
        return True
    after_buf = finish_dt + timedelta(minutes=buffer_mins)
    lunch_start = max(after_buf, lunch_cfg["start_dt"])
    lunch_end = lunch_start + timedelta(minutes=lunch_cfg["duration_mins"])
    return lunch_end <= lunch_cfg["latest_end_dt"]


def _evaluate_candidate_with_lunch(
    node: AttractionNode,
    current_location: str,
    current_time: datetime,
    end_limit: datetime,
    graph: TravelGraph,
    buffer_mins: int,
    lunch_cfg: dict,
    lunch_taken: bool,
    max_wait_mins: Optional[int] = None,
) -> Tuple[bool, Optional[dict], Optional[dict]]:
    """
    Evaluate candidate under both pre-lunch (if lunch still fits afterwards)
    and post-lunch (taking lunch first if required).
    """
    ok, cand_eval, skip_rec = _evaluate_candidate(
        node=node,
        current_location=current_location,
        current_time=current_time,
        end_limit=end_limit,
        graph=graph,
        max_wait_mins=max_wait_mins,
    )

    if not lunch_cfg["required"] or lunch_taken:
        if ok and cand_eval is not None:
            cand_eval["needs_lunch_first"] = False
            cand_eval["lunch_wait_mins"] = 0
            cand_eval["lunch_duration_mins"] = 0
        return ok, cand_eval, skip_rec

    # Option 1: Visit before lunch if lunch still fits after this visit + buffer
    if ok and cand_eval is not None and _can_still_fit_lunch_after(cand_eval["finish_dt"], buffer_mins, lunch_cfg):
        cand_eval["needs_lunch_first"] = False
        cand_eval["lunch_wait_mins"] = 0
        cand_eval["lunch_duration_mins"] = 0
        return True, cand_eval, None

    # Option 2: Take lunch now, then visit this attraction
    lunch_ok, lunch_info = _try_take_lunch_now(current_time, lunch_cfg)
    if lunch_ok and lunch_info is not None:
        ok2, cand2, skip2 = _evaluate_candidate(
            node=node,
            current_location=current_location,
            current_time=lunch_info["end_dt"],
            end_limit=end_limit,
            graph=graph,
            max_wait_mins=max_wait_mins,
        )
        if ok2 and cand2 is not None:
            cand2["needs_lunch_first"] = True
            cand2["lunch_info"] = lunch_info
            cand2["lunch_wait_mins"] = lunch_info["wait_mins"]
            cand2["lunch_duration_mins"] = lunch_info["duration_mins"]
            return True, cand2, None
        # Return most informative skip reason
        return False, None, skip2 or skip_rec

    if not ok and skip_rec is not None:
        return False, None, skip_rec

    return (
        False,
        None,
        {
            "id": node.id,
            "name": node.name,
            "zone": node.zone,
            "open_time": node.open_time_str,
            "close_time": node.close_time_str,
            "visit_duration_mins": node.visit_duration_mins,
            "priority": node.priority,
            "lat": node.lat,
            "lng": node.lng,
            "tag": "EXCEEDS_DAY_LIMIT",
            "category": "no time",
            "reason": f"Cannot fit '{node.name}' while preserving the {lunch_cfg['start_str']}–{lunch_cfg['end_str']} lunch window.",
        },
    )


def _record_stop_dict(
    stop_index: int,
    node: AttractionNode,
    current_location: str,
    depart_dt: datetime,
    chosen: dict,
    buffer_mins: int,
    start_dt: datetime,
) -> Tuple[dict, datetime]:
    denom = max(1, chosen["travel_mins"] + node.visit_duration_mins)
    value_ratio = round(node.priority / denom, 4)
    buffer_end_dt = chosen["finish_dt"] + timedelta(minutes=buffer_mins)

    stop_dict = {
        "order": stop_index,
        "id": node.id,
        "name": node.name,
        "zone": node.zone,
        "priority": node.priority,
        "open_time": node.open_time_str,
        "close_time": node.close_time_str,
        "visit_duration_mins": node.visit_duration_mins,
        "from_location": current_location,
        "travel_mins": chosen["travel_mins"],
        "edge_source": chosen["edge_source"],
        "depart_time": depart_dt.strftime("%H:%M"),
        "arrival_time": chosen["arrival_dt"].strftime("%H:%M"),
        "wait_mins": chosen["wait_mins"],
        "visit_start": chosen["effective_start_dt"].strftime("%H:%M"),
        "visit_end": chosen["finish_dt"].strftime("%H:%M"),
        "buffer_mins": buffer_mins,
        "buffer_end": buffer_end_dt.strftime("%H:%M"),
        "depart_offset_mins": int((depart_dt - start_dt).total_seconds() // 60),
        "arrival_offset_mins": int((chosen["arrival_dt"] - start_dt).total_seconds() // 60),
        "visit_start_offset_mins": int((chosen["effective_start_dt"] - start_dt).total_seconds() // 60),
        "visit_end_offset_mins": int((chosen["finish_dt"] - start_dt).total_seconds() // 60),
        "value_ratio": value_ratio,
        "lat": node.lat,
        "lng": node.lng,
    }
    return stop_dict, buffer_end_dt


def _make_lunch_dict(lunch_info: dict, start_dt: datetime, after_stop_order: int, location: str) -> dict:
    return {
        "start_time": lunch_info["start_dt"].strftime("%H:%M"),
        "end_time": lunch_info["end_dt"].strftime("%H:%M"),
        "wait_mins": lunch_info["wait_mins"],
        "duration_mins": lunch_info["duration_mins"],
        "start_offset_mins": int((lunch_info["start_dt"] - start_dt).total_seconds() // 60),
        "end_offset_mins": int((lunch_info["end_dt"] - start_dt).total_seconds() // 60),
        "after_stop_order": after_stop_order,
        "location": location,
    }


def _simulate_sequence(
    ordered_nodes: List[AttractionNode],
    start_hub: str,
    start_dt: datetime,
    end_limit: datetime,
    graph: TravelGraph,
    buffer_mins: int,
    lunch_cfg: dict,
    max_wait_mins: Optional[int] = None,
) -> Tuple[bool, dict]:
    """
    Simulate an exact ordered sequence of AttractionNodes under all OPTW constraints
    (travel times, opening/closing windows, waiting time, buffers, and lunch window).
    Returns (all_feasible, simulation_dict).
    """
    current_time = start_dt
    current_location = start_hub
    lunch_taken = False
    lunch_break: Optional[dict] = None
    visited_stops: List[dict] = []

    total_visit_mins = 0
    total_transit_mins = 0
    total_wait_mins = 0
    total_buffer_mins = 0
    total_score = 0

    for node in ordered_nodes:
        ok, cand_eval, _ = _evaluate_candidate_with_lunch(
            node=node,
            current_location=current_location,
            current_time=current_time,
            end_limit=end_limit,
            graph=graph,
            buffer_mins=buffer_mins,
            lunch_cfg=lunch_cfg,
            lunch_taken=lunch_taken,
            max_wait_mins=max_wait_mins,
        )
        if not ok or cand_eval is None:
            return False, {}

        if cand_eval.get("needs_lunch_first") and not lunch_taken:
            linfo = cand_eval["lunch_info"]
            lunch_break = _make_lunch_dict(
                linfo, start_dt, after_stop_order=len(visited_stops), location=current_location
            )
            total_wait_mins += linfo["wait_mins"]
            current_time = linfo["end_dt"]
            lunch_taken = True

        stop_dict, next_clock = _record_stop_dict(
            stop_index=len(visited_stops) + 1,
            node=node,
            current_location=current_location,
            depart_dt=current_time,
            chosen=cand_eval,
            buffer_mins=buffer_mins,
            start_dt=start_dt,
        )
        visited_stops.append(stop_dict)

        total_transit_mins += cand_eval["travel_mins"]
        total_wait_mins += cand_eval["wait_mins"]
        total_visit_mins += node.visit_duration_mins
        total_buffer_mins += buffer_mins
        total_score += node.priority

        current_time = next_clock
        current_location = node.name

    # If lunch is required and wasn't inserted mid-tour (e.g. route ended before lunch_start),
    # schedule it at max(current_time, lunch_start) if it fits inside [lunch_start, latest_end].
    if lunch_cfg["required"] and not lunch_taken:
        lunch_ok, linfo = _try_take_lunch_now(current_time, lunch_cfg)
        if lunch_ok and linfo is not None:
            lunch_break = _make_lunch_dict(
                linfo, start_dt, after_stop_order=len(visited_stops), location=current_location
            )
            # Only add wait to total_wait_mins if user is still within tour day
            lunch_taken = True

    return True, {
        "visited_stops": visited_stops,
        "lunch_break": lunch_break,
        "lunch_taken": lunch_taken,
        "end_time": current_time,
        "end_location": current_location,
        "total_visit_mins": total_visit_mins,
        "total_transit_mins": total_transit_mins,
        "total_wait_mins": total_wait_mins,
        "total_buffer_mins": total_buffer_mins,
        "total_score": total_score,
        "objective": (total_score, len(visited_stops), -total_transit_mins, -total_wait_mins),
    }


def _run_greedy(
    valid_nodes: List[AttractionNode],
    start_hub: str,
    start_dt: datetime,
    end_limit: datetime,
    graph: TravelGraph,
    buffer_mins: int,
    lunch_cfg: dict,
    strategy_id: str,
    max_wait_mins: Optional[int] = None,
) -> Tuple[List[AttractionNode], dict, dict]:
    current_time = start_dt
    current_location = start_hub
    remaining = list(valid_nodes)
    chosen_nodes: List[AttractionNode] = []
    lunch_taken = False

    while remaining:
        feasible_candidates = []
        for node in remaining:
            ok, cand_eval, _ = _evaluate_candidate_with_lunch(
                node=node,
                current_location=current_location,
                current_time=current_time,
                end_limit=end_limit,
                graph=graph,
                buffer_mins=buffer_mins,
                lunch_cfg=lunch_cfg,
                lunch_taken=lunch_taken,
                max_wait_mins=max_wait_mins,
            )
            if ok and cand_eval is not None:
                feasible_candidates.append(cand_eval)

        if not feasible_candidates:
            break

        chosen = select_next_candidate(feasible_candidates, strategy_id)
        node: AttractionNode = chosen["node"]

        if chosen.get("needs_lunch_first") and not lunch_taken:
            current_time = chosen["lunch_info"]["end_dt"]
            lunch_taken = True

        current_time = chosen["finish_dt"] + timedelta(minutes=buffer_mins)
        current_location = node.name
        chosen_nodes.append(node)
        remaining.remove(node)

    _, sim = _simulate_sequence(
        ordered_nodes=chosen_nodes,
        start_hub=start_hub,
        start_dt=start_dt,
        end_limit=end_limit,
        graph=graph,
        buffer_mins=buffer_mins,
        lunch_cfg=lunch_cfg,
        max_wait_mins=max_wait_mins,
    )
    meta = {
        "algorithm_type": "Greedy Heuristic",
        "exact_optimal": False,
    }
    return chosen_nodes, sim, meta


def _run_local_search(
    valid_nodes: List[AttractionNode],
    start_hub: str,
    start_dt: datetime,
    end_limit: datetime,
    graph: TravelGraph,
    buffer_mins: int,
    lunch_cfg: dict,
    max_wait_mins: Optional[int] = None,
) -> Tuple[List[AttractionNode], dict, dict]:
    """
    Start from the best greedy tour across (edf, nearest_neighbor, weighted_ratio),
    then apply best-improvement Insert, 1-1 Swap, and Relocate/2-opt-style reorder moves.
    """
    best_seq: List[AttractionNode] = []
    best_sim: dict = {}
    best_obj = (-1, -1, -10**9, -10**9)

    for g_id in ["weighted_ratio", "edf", "nearest_neighbor"]:
        seq, sim, _ = _run_greedy(
            valid_nodes, start_hub, start_dt, end_limit, graph, buffer_mins, lunch_cfg, g_id, max_wait_mins
        )
        if sim["objective"] > best_obj:
            best_obj = sim["objective"]
            best_seq = seq
            best_sim = sim

    initial_score = best_sim["total_score"]
    initial_visited = len(best_seq)
    initial_transit = best_sim["total_transit_mins"]

    iterations = 0
    moves_accepted = 0
    max_iters = 40

    while iterations < max_iters:
        iterations += 1
        improved = False
        candidate_best_seq = best_seq
        candidate_best_sim = best_sim
        candidate_best_obj = best_obj

        visited_ids = {n.id for n in best_seq}
        unvisited = [n for n in valid_nodes if n.id not in visited_ids]

        # 1. Insert unvisited attraction at any position
        for u in unvisited:
            for pos in range(len(best_seq) + 1):
                trial = best_seq[:pos] + [u] + best_seq[pos:]
                ok, sim = _simulate_sequence(
                    trial, start_hub, start_dt, end_limit, graph, buffer_mins, lunch_cfg, max_wait_mins
                )
                if ok and sim["objective"] > candidate_best_obj:
                    candidate_best_obj = sim["objective"]
                    candidate_best_seq = trial
                    candidate_best_sim = sim
                    improved = True

        # 2. Swap one visited attraction with one unvisited attraction (at same or any position)
        for i in range(len(best_seq)):
            base = best_seq[:i] + best_seq[i + 1 :]
            for u in unvisited:
                for pos in range(len(base) + 1):
                    trial = base[:pos] + [u] + base[pos:]
                    ok, sim = _simulate_sequence(
                        trial, start_hub, start_dt, end_limit, graph, buffer_mins, lunch_cfg, max_wait_mins
                    )
                    if ok and sim["objective"] > candidate_best_obj:
                        candidate_best_obj = sim["objective"]
                        candidate_best_seq = trial
                        candidate_best_sim = sim
                        improved = True

        # 3. Internal Relocate / Pairwise Swap to tighten transit/wait and unlock capacity
        if len(best_seq) >= 2:
            for i in range(len(best_seq)):
                for j in range(len(best_seq)):
                    if i == j:
                        continue
                    node_i = best_seq[i]
                    without_i = best_seq[:i] + best_seq[i + 1 :]
                    trial = without_i[:j] + [node_i] + without_i[j:]
                    ok, sim = _simulate_sequence(
                        trial, start_hub, start_dt, end_limit, graph, buffer_mins, lunch_cfg, max_wait_mins
                    )
                    if ok and sim["objective"] > candidate_best_obj:
                        candidate_best_obj = sim["objective"]
                        candidate_best_seq = trial
                        candidate_best_sim = sim
                        improved = True

        if not improved:
            break

        best_seq = candidate_best_seq
        best_sim = candidate_best_sim
        best_obj = candidate_best_obj
        moves_accepted += 1

    meta = {
        "algorithm_type": "Greedy + Local Search",
        "exact_optimal": False,
        "iterations": iterations,
        "moves_accepted": moves_accepted,
        "initial_score": initial_score,
        "initial_visited": initial_visited,
        "initial_transit": initial_transit,
        "score_gain": best_sim["total_score"] - initial_score,
        "visited_gain": len(best_seq) - initial_visited,
        "transit_delta": best_sim["total_transit_mins"] - initial_transit,
    }
    return best_seq, best_sim, meta


def _run_exact_bnb(
    valid_nodes: List[AttractionNode],
    start_hub: str,
    start_dt: datetime,
    end_limit: datetime,
    graph: TravelGraph,
    buffer_mins: int,
    lunch_cfg: dict,
    max_wait_mins: Optional[int] = None,
) -> Tuple[List[AttractionNode], dict, dict]:
    """
    Exact Branch-and-Bound OPTW solver for <= 10 attractions.
    Finds the provably optimal sequence maximizing (total_score, visited_count, -transit, -wait).
    """
    capped_note = None
    search_nodes = list(valid_nodes)
    if len(search_nodes) > 10:
        # Sort by priority descending, close time ascending and solve exact on top 10
        search_nodes.sort(key=lambda n: (-n.priority, n.close_dt, n.visit_duration_mins))
        search_nodes = search_nodes[:10]
        capped_note = f"Exact B&B capped to top 10 of {len(valid_nodes)} valid attractions by priority."

    n = len(search_nodes)
    # Precompute minimum possible incoming travel time for each node (admissible lower bound)
    all_sources = [start_hub] + [node.name for node in search_nodes]
    min_in_travel: List[int] = []
    for node in search_nodes:
        best_t = None
        for src in all_sources:
            if src == node.name:
                continue
            t = graph.get_travel_time(src, node.name)
            if t is not None and (best_t is None or t < best_t):
                best_t = t
        min_in_travel.append(best_t if best_t is not None else 10**6)

    best_obj = (-1, -1, -10**9, -10**9)
    best_path: List[int] = []

    nodes_explored = 0
    branches_pruned = 0
    max_search_nodes = 200_000
    aborted_cap = False

    # Dominance table: (loc_name, visited_mask, lunch_taken) -> (best_score, earliest_time, best_transit)
    dominance: Dict[Tuple[str, int, bool], Tuple[int, datetime, int]] = {}

    def optimistic_bound(cur_time: datetime, mask: int) -> Tuple[int, int]:
        opt_score = 0
        opt_count = 0
        for idx in range(n):
            if mask & (1 << idx):
                continue
            nd = search_nodes[idx]
            mt = min_in_travel[idx]
            if mt >= 10**6:
                continue
            earliest_arr = cur_time + timedelta(minutes=mt)
            earliest_start = max(earliest_arr, nd.open_dt)
            earliest_finish = earliest_start + timedelta(minutes=nd.visit_duration_mins)
            if earliest_start < nd.close_dt and earliest_finish <= nd.close_dt and earliest_finish <= end_limit:
                opt_score += nd.priority
                opt_count += 1
        return opt_score, opt_count

    def dfs(
        loc: str,
        cur_time: datetime,
        mask: int,
        lunch_taken: bool,
        score: int,
        count: int,
        transit: int,
        wait: int,
        path: List[int],
    ):
        nonlocal best_obj, best_path, nodes_explored, branches_pruned, aborted_cap
        if nodes_explored >= max_search_nodes:
            aborted_cap = True
            return

        nodes_explored += 1

        # Update best feasible solution found so far
        cur_obj = (score, count, -transit, -wait)
        if cur_obj > best_obj:
            best_obj = cur_obj
            best_path = list(path)

        # Optimistic upper bound pruning
        opt_s, opt_c = optimistic_bound(cur_time, mask)
        if (score + opt_s, count + opt_c) < (best_obj[0], best_obj[1]):
            branches_pruned += 1
            return

        # Dominance pruning
        dom_key = (loc, mask, lunch_taken)
        prev = dominance.get(dom_key)
        if prev is not None:
            p_score, p_time, p_transit = prev
            if score <= p_score and cur_time >= p_time and transit >= p_transit:
                branches_pruned += 1
                return
        dominance[dom_key] = (score, cur_time, transit)

        # Branch over remaining nodes ordered heuristically (high ratio / earliest close first) to tighten bounds fast
        candidates_to_try = []
        for idx in range(n):
            if mask & (1 << idx):
                continue
            nd = search_nodes[idx]
            ok, cand_eval, _ = _evaluate_candidate_with_lunch(
                node=nd,
                current_location=loc,
                current_time=cur_time,
                end_limit=end_limit,
                graph=graph,
                buffer_mins=buffer_mins,
                lunch_cfg=lunch_cfg,
                lunch_taken=lunch_taken,
                max_wait_mins=max_wait_mins,
            )
            if ok and cand_eval is not None:
                candidates_to_try.append((idx, nd, cand_eval))

        # Order promising branches first for tighter pruning
        candidates_to_try.sort(
            key=lambda item: (
                -item[1].priority / max(1, item[2]["travel_mins"] + item[1].visit_duration_mins),
                item[2]["travel_mins"],
            )
        )

        for idx, nd, cand_eval in candidates_to_try:
            next_lunch_taken = lunch_taken or bool(cand_eval.get("needs_lunch_first"))
            extra_wait = cand_eval["lunch_wait_mins"] if cand_eval.get("needs_lunch_first") else 0
            next_time = cand_eval["finish_dt"] + timedelta(minutes=buffer_mins)

            path.append(idx)
            dfs(
                loc=nd.name,
                cur_time=next_time,
                mask=mask | (1 << idx),
                lunch_taken=next_lunch_taken,
                score=score + nd.priority,
                count=count + 1,
                transit=transit + cand_eval["travel_mins"],
                wait=wait + cand_eval["wait_mins"] + extra_wait,
                path=path,
            )
            path.pop()
            if aborted_cap:
                return

    dfs(
        loc=start_hub,
        cur_time=start_dt,
        mask=0,
        lunch_taken=not lunch_cfg["required"],
        score=0,
        count=0,
        transit=0,
        wait=0,
        path=[],
    )

    chosen_nodes = [search_nodes[idx] for idx in best_path]
    _, sim = _simulate_sequence(
        ordered_nodes=chosen_nodes,
        start_hub=start_hub,
        start_dt=start_dt,
        end_limit=end_limit,
        graph=graph,
        buffer_mins=buffer_mins,
        lunch_cfg=lunch_cfg,
        max_wait_mins=max_wait_mins,
    )
    meta = {
        "algorithm_type": "Exact Branch-and-Bound",
        "exact_optimal": not aborted_cap and capped_note is None,
        "nodes_explored": nodes_explored,
        "branches_pruned": branches_pruned,
        "note": capped_note,
    }
    return chosen_nodes, sim, meta


def solve_itinerary(
    raw_attractions: List[Any],
    hubs: List[dict],
    edges: List[dict],
    start_time_str: str = "08:30",
    available_hours: float = 7.5,
    start_hub: str = "Majestic Central Bus & Metro Hub",
    buffer_mins: int = 10,
    strategy_id: str = "weighted_ratio",
    max_wait_mins: Optional[int] = None,
    lunch_enabled: bool = True,
    lunch_start: str = "12:30",
    lunch_end: str = "14:00",
    lunch_duration_mins: int = 45,
) -> dict:
    """
    Execute the selected OPTW solver (greedy, local_search, or exact_bnb) and return
    structured itinerary, lunch break, KPI metrics, runtime, pairwise legs, and skip audit log.
    """
    t0 = time.perf_counter()

    valid_nodes, prefilter_skipped = load_and_validate_attractions(raw_attractions)
    location_dicts = list(hubs) + [n.to_dict() for n in valid_nodes]
    graph = TravelGraph(location_dicts, edges, allow_haversine_fallback=True)

    start_dt = parse_hhmm(start_time_str)
    total_available_mins = max(15, int(round(float(available_hours) * 60)))
    end_limit = start_dt + timedelta(minutes=total_available_mins)
    buffer_mins = max(0, int(buffer_mins))
    start_hub_clean = start_hub.strip()

    lunch_cfg = _compute_lunch_config(
        start_dt=start_dt,
        end_limit=end_limit,
        lunch_enabled=lunch_enabled,
        lunch_start_str=lunch_start,
        lunch_end_str=lunch_end,
        lunch_duration_mins=lunch_duration_mins,
    )

    # Locate starting hub coordinates
    hub_coords = None
    hub_zone = "Transit Hub"
    for h in hubs:
        if (h.get("name") or "").strip() == start_hub_clean:
            hub_coords = (h.get("lat"), h.get("lng"))
            hub_zone = h.get("zone", "Transit Hub")
            break
    if hub_coords is None:
        for n in valid_nodes:
            if n.name == start_hub_clean:
                hub_coords = (n.lat, n.lng)
                hub_zone = n.zone
                break

    # Dispatch active OPTW solver
    if strategy_id == "exact_bnb":
        chosen_nodes, sim, solver_meta = _run_exact_bnb(
            valid_nodes, start_hub_clean, start_dt, end_limit, graph, buffer_mins, lunch_cfg, max_wait_mins
        )
    elif strategy_id == "local_search":
        chosen_nodes, sim, solver_meta = _run_local_search(
            valid_nodes, start_hub_clean, start_dt, end_limit, graph, buffer_mins, lunch_cfg, max_wait_mins
        )
    else:
        chosen_nodes, sim, solver_meta = _run_greedy(
            valid_nodes, start_hub_clean, start_dt, end_limit, graph, buffer_mins, lunch_cfg, strategy_id, max_wait_mins
        )

    runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    visited_stops = sim.get("visited_stops", [])
    lunch_break = sim.get("lunch_break")
    lunch_taken = sim.get("lunch_taken", False)
    end_time = sim.get("end_time", start_dt)
    end_location = sim.get("end_location", start_hub_clean)

    chosen_ids = {n.id for n in chosen_nodes}
    remaining = [n for n in valid_nodes if n.id not in chosen_ids]

    # Log exact skip reasons for every unvisited valid attraction
    runtime_skipped: List[dict] = []
    for node in remaining:
        ok, _, skip_rec = _evaluate_candidate_with_lunch(
            node=node,
            current_location=end_location,
            current_time=end_time,
            end_limit=end_limit,
            graph=graph,
            buffer_mins=buffer_mins,
            lunch_cfg=lunch_cfg,
            lunch_taken=lunch_taken,
            max_wait_mins=max_wait_mins,
        )
        if not ok and skip_rec is not None:
            runtime_skipped.append(skip_rec)
        else:
            # Could happen only in capped Exact B&B when >10 attractions were supplied
            runtime_skipped.append(
                {
                    "id": node.id,
                    "name": node.name,
                    "zone": node.zone,
                    "open_time": node.open_time_str,
                    "close_time": node.close_time_str,
                    "visit_duration_mins": node.visit_duration_mins,
                    "priority": node.priority,
                    "lat": node.lat,
                    "lng": node.lng,
                    "tag": "EXCEEDS_DAY_LIMIT",
                    "category": "no time",
                    "reason": "Excluded in favor of higher-value sequence within available hours.",
                }
            )

    all_skipped = prefilter_skipped + runtime_skipped

    total_visit_mins = sim.get("total_visit_mins", 0)
    total_transit_mins = sim.get("total_transit_mins", 0)
    total_wait_mins = sim.get("total_wait_mins", 0)
    total_buffer_mins = sim.get("total_buffer_mins", 0)
    total_score = sim.get("total_score", 0)
    lunch_mins = lunch_break["duration_mins"] if lunch_break else 0

    utilization_pct = round(min(100.0, (total_visit_mins / total_available_mins) * 100), 1)
    active_plus_transit_pct = round(
        min(100.0, ((total_visit_mins + total_transit_mins + lunch_mins) / total_available_mins) * 100),
        1,
    )
    last_finish = visited_stops[-1]["visit_end"] if visited_stops else start_dt.strftime("%H:%M")

    pair_travel_times = [
        {
            "leg": idx + 1,
            "from": stop["from_location"],
            "to": stop["name"],
            "travel_mins": stop["travel_mins"],
            "edge_source": stop["edge_source"],
            "depart_time": stop["depart_time"],
            "arrival_time": stop["arrival_time"],
        }
        for idx, stop in enumerate(visited_stops)
    ]

    skip_category_counts = {
        "closed": 0,
        "no time": 0,
        "travel infeasible": 0,
        "duplicate": 0,
    }
    for sk in all_skipped:
        cat = sk.get("category")
        if cat in skip_category_counts:
            skip_category_counts[cat] += 1

    strategy_info = get_strategy_info(strategy_id)

    return {
        "constraints": {
            "start_time": start_dt.strftime("%H:%M"),
            "end_limit": end_limit.strftime("%H:%M"),
            "available_hours": float(available_hours),
            "total_available_mins": total_available_mins,
            "start_hub": start_hub_clean,
            "start_hub_zone": hub_zone,
            "start_hub_lat": hub_coords[0] if hub_coords else None,
            "start_hub_lng": hub_coords[1] if hub_coords else None,
            "buffer_mins": buffer_mins,
            "max_wait_mins": max_wait_mins,
            "lunch_enabled": lunch_cfg["enabled"],
            "lunch_required": lunch_cfg["required"],
            "lunch_start": lunch_cfg["start_str"],
            "lunch_end": lunch_cfg["end_str"],
            "lunch_duration_mins": lunch_cfg["duration_mins"],
            "strategy_id": strategy_info["id"],
            "strategy_name": strategy_info["name"],
            "strategy_short": strategy_info["short_name"],
        },
        "metrics": {
            "visited_count": len(visited_stops),
            "skipped_count": len(all_skipped),
            "total_input_count": len(raw_attractions),
            "valid_node_count": len(valid_nodes),
            "total_score": total_score,
            "total_visit_mins": total_visit_mins,
            "total_transit_mins": total_transit_mins,
            "total_wait_mins": total_wait_mins,
            "total_buffer_mins": total_buffer_mins,
            "lunch_mins": lunch_mins,
            "utilization_pct": utilization_pct,
            "occupied_pct": active_plus_transit_pct,
            "final_finish_time": last_finish,
            "runtime_ms": runtime_ms,
        },
        "solver_meta": solver_meta,
        "lunch_break": lunch_break,
        "pair_travel_times": pair_travel_times,
        "skip_category_counts": skip_category_counts,
        "itinerary": visited_stops,
        "skipped": all_skipped,
    }


def compare_strategies(
    raw_attractions: List[Any],
    hubs: List[dict],
    edges: List[dict],
    start_time_str: str = "08:30",
    available_hours: float = 7.5,
    start_hub: str = "Majestic Central Bus & Metro Hub",
    buffer_mins: int = 10,
    max_wait_mins: Optional[int] = None,
    lunch_enabled: bool = True,
    lunch_start: str = "12:30",
    lunch_end: str = "14:00",
    lunch_duration_mins: int = 45,
) -> dict:
    """
    Benchmark all 5 OPTW solvers side-by-side:
    - Greedy heuristics (edf, nearest_neighbor, weighted_ratio)
    - Local Search improvement (local_search)
    - Exact Branch-and-Bound (exact_bnb, optimal for <= 10 attractions)
    """
    strategy_order = ["edf", "nearest_neighbor", "weighted_ratio", "local_search", "exact_bnb"]
    results = []

    for strategy_id in strategy_order:
        res = solve_itinerary(
            raw_attractions=raw_attractions,
            hubs=hubs,
            edges=edges,
            start_time_str=start_time_str,
            available_hours=available_hours,
            start_hub=start_hub,
            buffer_mins=buffer_mins,
            strategy_id=strategy_id,
            max_wait_mins=max_wait_mins,
            lunch_enabled=lunch_enabled,
            lunch_start=lunch_start,
            lunch_end=lunch_end,
            lunch_duration_mins=lunch_duration_mins,
        )
        info = STRATEGIES[strategy_id]
        results.append(
            {
                "strategy_id": strategy_id,
                "strategy_name": info["name"],
                "short_name": info["short_name"],
                "category": info["category"],
                "badge": info["badge"],
                "formula": info["formula"],
                "description": info["description"],
                "metrics": res["metrics"],
                "solver_meta": res["solver_meta"],
                "lunch_break": res["lunch_break"],
                "pair_travel_times": res["pair_travel_times"],
                "skip_category_counts": res["skip_category_counts"],
                "itinerary": res["itinerary"],
                "skipped": res["skipped"],
            }
        )

    exact_res = next(r for r in results if r["strategy_id"] == "exact_bnb")
    opt_score = max(1, exact_res["metrics"]["total_score"])

    for r in results:
        gap_pct = round(max(0.0, (exact_res["metrics"]["total_score"] - r["metrics"]["total_score"]) / opt_score * 100), 1)
        r["metrics"]["optimality_gap_pct"] = gap_pct if exact_res["metrics"]["total_score"] > 0 else 0.0

    # Head-to-head: Earliest-Closing-First vs Nearest-Next
    edf_res = next(r for r in results if r["strategy_id"] == "edf")
    nn_res = next(r for r in results if r["strategy_id"] == "nearest_neighbor")
    edf_count = edf_res["metrics"]["visited_count"]
    nn_count = nn_res["metrics"]["visited_count"]

    if edf_count > nn_count:
        more_winner = "edf"
        more_winner_name = edf_res["short_name"]
        more_summary = f"Earliest-Closing-First fits more attractions ({edf_count} vs. {nn_count}) on the same dataset."
    elif nn_count > edf_count:
        more_winner = "nearest_neighbor"
        more_winner_name = nn_res["short_name"]
        more_summary = f"Nearest-Next fits more attractions ({nn_count} vs. {edf_count}) on the same dataset."
    else:
        more_winner = "tie"
        more_winner_name = "Tie"
        edf_t = edf_res["metrics"]["total_transit_mins"]
        nn_t = nn_res["metrics"]["total_transit_mins"]
        if nn_t < edf_t:
            tie_detail = f"Nearest-Next uses {edf_t - nn_t}m less transit ({nn_t}m vs. {edf_t}m)."
        elif edf_t < nn_t:
            tie_detail = f"Earliest-Closing-First uses {nn_t - edf_t}m less transit ({edf_t}m vs. {nn_t}m)."
        else:
            tie_detail = f"Both use {edf_t}m total transit."
        more_summary = f"Earliest-Closing-First and Nearest-Next both fit {edf_count} attractions ({tie_detail})"

    ls_res = next(r for r in results if r["strategy_id"] == "local_search")
    best_greedy = max(
        [r for r in results if r["category"] == "Greedy Heuristic"],
        key=lambda r: (r["metrics"]["total_score"], r["metrics"]["visited_count"], -r["metrics"]["total_transit_mins"]),
    )

    best = max(
        results,
        key=lambda r: (
            r["metrics"]["total_score"],
            r["metrics"]["visited_count"],
            -r["metrics"]["total_transit_mins"],
        ),
    )

    return {
        "constraints": {
            "start_time": start_time_str,
            "available_hours": float(available_hours),
            "start_hub": start_hub,
            "buffer_mins": int(buffer_mins),
            "lunch_enabled": lunch_enabled,
            "lunch_start": lunch_start,
            "lunch_end": lunch_end,
            "lunch_duration_mins": int(lunch_duration_mins),
        },
        "winner_id": best["strategy_id"],
        "winner_name": best["strategy_name"],
        "edf_vs_nearest": {
            "winner_id": more_winner,
            "winner_name": more_winner_name,
            "edf_count": edf_count,
            "nearest_count": nn_count,
            "edf_transit_mins": edf_res["metrics"]["total_transit_mins"],
            "nearest_transit_mins": nn_res["metrics"]["total_transit_mins"],
            "summary": more_summary,
        },
        "exact_vs_heuristics": {
            "exact_score": exact_res["metrics"]["total_score"],
            "exact_visited": exact_res["metrics"]["visited_count"],
            "exact_runtime_ms": exact_res["metrics"]["runtime_ms"],
            "best_greedy_name": best_greedy["short_name"],
            "best_greedy_score": best_greedy["metrics"]["total_score"],
            "best_greedy_runtime_ms": best_greedy["metrics"]["runtime_ms"],
            "local_search_score": ls_res["metrics"]["total_score"],
            "local_search_visited": ls_res["metrics"]["visited_count"],
            "local_search_runtime_ms": ls_res["metrics"]["runtime_ms"],
            "local_search_gain": ls_res["solver_meta"].get("score_gain", 0),
        },
        "strategies": results,
    }
