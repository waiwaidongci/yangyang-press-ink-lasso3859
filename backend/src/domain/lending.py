"""Pair unlabeled drawdown samples with recipes by least total absolute density deviation."""
from collections import defaultdict

import numpy as np
from scipy.optimize import linear_sum_assignment

from src.domain.numeric import number


# Two assignments count as the same optimum only when they agree to this relative tolerance.
TOLERANCE = 1e-9


def _cost(recipe_densities, piece_densities):
    estimated = np.asarray(recipe_densities, dtype=float)
    measured = np.asarray(piece_densities, dtype=float)
    return np.abs(estimated[:, None] - measured[None, :])


def _optimal(cost):
    rows, columns = linear_sum_assignment(cost)
    return rows, columns, float(cost[rows, columns].sum())


def match(recipes, pieces, known=()):
    """Assign one recipe to each piece so the summed absolute deviation is minimal.

    ``recipes`` and ``pieces`` are mappings with ``code`` and ``density``.  A piece may
    be lent only when every optimal assignment pairs it with the same recipe, so
    ambiguous pieces are reported separately instead of guessed.  ``known`` holds
    ``(piece, recipe)`` pairs fixed by a late original-label record; those pieces are
    removed and the rest of the tray is re-matched around them.
    """
    recipe_by_code = {recipe["code"]: recipe for recipe in recipes}
    piece_by_code = {piece["code"]: piece for piece in pieces}
    fixed_pieces = {piece for piece, _ in known}
    fixed_recipes = {recipe for _, recipe in known}
    if not fixed_pieces <= set(piece_by_code) or not fixed_recipes <= set(recipe_by_code):
        raise ValueError("A known label names a piece or recipe that is not in this tray.")
    if len(fixed_pieces) != len(known) or len(fixed_recipes) != len(known):
        raise ValueError("Each known label must fix a distinct piece and recipe.")

    open_recipes = [recipe for recipe in recipes if recipe["code"] not in fixed_recipes]
    open_pieces = [piece for piece in pieces if piece["code"] not in fixed_pieces]
    if len(open_recipes) != len(open_pieces):
        raise ValueError("A tray must hold exactly one piece per recipe.")

    fixed_entries = [
        _entry(recipe_by_code[recipe], piece_by_code[piece],
               abs(recipe_by_code[recipe]["density"] - piece_by_code[piece]["density"]))
        for piece, recipe in known
    ]
    fixed_edges = [_pair(piece, recipe) for piece, recipe in known]

    if not open_recipes:
        return {
            "assignment": sorted(fixed_entries, key=lambda entry: entry["piece"]),
            "total_deviation": number(sum(entry["deviation"] for entry in fixed_entries)),
            "forced": sorted(fixed_edges, key=lambda edge: edge["piece"]),
            "fixed": sorted(fixed_edges, key=lambda edge: edge["piece"]),
            "ambiguous": [],
        }

    cost = _cost([recipe["density"] for recipe in open_recipes], [piece["density"] for piece in open_pieces])
    rows, columns, total = _optimal(cost)

    forced = set()
    if len(open_recipes) == 1:
        forced.add((int(rows[0]), int(columns[0])))
    else:
        # Forbid one edge at a time; an edge is forced when no optimal assignment can avoid it.
        avoid = max(1.0, float(cost.max())) * len(open_recipes) + total + 1.0
        tolerance = TOLERANCE * max(1.0, total)
        for row, column in zip(rows, columns):
            trial = cost.copy()
            trial[row, column] = avoid
            _, _, alternative = _optimal(trial)
            if alternative > total + tolerance:
                forced.add((int(row), int(column)))

    assignment = [
        _entry(open_recipes[row], open_pieces[column], cost[row, column])
        for row, column in zip(rows, columns)
    ] + fixed_entries
    forced_edges = [
        _pair(open_pieces[column]["code"], open_recipes[row]["code"])
        for row, column in sorted(forced, key=lambda edge: open_pieces[edge[1]]["code"])
    ]
    paired = {edge[1] for edge in forced}
    ambiguous = [piece["code"] for index, piece in enumerate(open_pieces) if index not in paired]
    return {
        "assignment": sorted(assignment, key=lambda entry: entry["piece"]),
        "total_deviation": number(sum(entry["deviation"] for entry in assignment)),
        "forced": sorted(fixed_edges + forced_edges, key=lambda edge: edge["piece"]),
        "fixed": sorted(fixed_edges, key=lambda edge: edge["piece"]),
        "ambiguous": sorted(ambiguous),
    }


def _entry(recipe, piece, deviation):
    return {"recipe": recipe["code"], "piece": piece["code"], "deviation": number(deviation)}


def _pair(piece, recipe):
    return {"recipe": recipe, "piece": piece}


def exchange_groups(changes):
    """Group recipe corrections that must exchange physical pieces together.

    ``changes`` items have ``piece``, ``from`` and ``to`` recipe codes.  A correction
    depends on whichever piece currently holds the recipe being claimed, so every
    connected component has to be back in the cabinet before it can be re-issued.
    """
    held_by = {change["from"]: change["piece"] for change in changes}
    links = defaultdict(set)
    for change in changes:
        holder = held_by.get(change["to"])
        if holder and holder != change["piece"]:
            links[change["piece"]].add(holder)
            links[holder].add(change["piece"])

    groups = []
    visited = set()
    for change in changes:
        start = change["piece"]
        if start in visited:
            continue
        group = []
        pending = [start]
        visited.add(start)
        while pending:
            piece = pending.pop()
            group.append(piece)
            for neighbour in links[piece]:
                if neighbour not in visited:
                    visited.add(neighbour)
                    pending.append(neighbour)
        groups.append(sorted(group))
    return groups


def plan_swap(changes):
    """Classify recipe corrections that exchange physical pieces.

    ``changes`` items have ``piece``, ``from`` and ``to`` recipe codes for pieces that
    are still lent but whose matched recipe moved.  Two or more corrections that claim
    each other's held recipe form an exchange group: every member must be back in the
    cabinet before any is re-issued under its new recipe.  A lone correction whose new
    recipe is free still returns and is then re-issued on its own.  Pieces whose recipe
    did not move are reported by the caller as ``unchanged`` and stay lent.
    """
    if not changes:
        return {"swaps": [], "single": []}
    groups = exchange_groups(changes)
    swapped = {piece for group in groups if len(group) > 1 for piece in group}
    swaps = []
    for group in groups:
        if len(group) < 2:
            continue
        swaps.append({
            "pieces": group,
            "changes": sorted(
                (
                    {"piece": change["piece"], "from": change["from"], "to": change["to"]}
                    for change in changes if change["piece"] in group
                ),
                key=lambda entry: entry["piece"],
            ),
            "requires_cabinet_return": True,
        })
    single = [
        {"piece": change["piece"], "from": change["from"], "to": change["to"]}
        for change in changes if change["piece"] not in swapped
    ]
    return {
        "swaps": sorted(swaps, key=lambda swap: swap["pieces"][0]),
        "single": sorted(single, key=lambda entry: entry["piece"]),
    }
