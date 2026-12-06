"""Recipe-driven colour-sample lending desk.

A tray holds one unlabelled physical piece per recipe.  Recipe densities are
estimated by an approved drawdown model; pieces carry per-piece measured densities.
The desk pairs them by least total absolute deviation and only lends pieces the
optimum pins to a single recipe.  State and every transition live here so they can
be exercised without a database.  Transitions return ``(new_state, result)`` and never
mutate the input.
"""
from copy import deepcopy

from src.domain import lending


CHANNELS = ("viscosity_s", "humidity_pct", "ink_temp_c", "press_speed", "return_flow_ml", "mix_minutes")


def _validate(recipes, pieces):
    recipe_codes = set()
    for recipe in recipes:
        if recipe["code"] in recipe_codes:
            raise ValueError("Recipe codes must be unique within a tray.")
        missing = [channel for channel in CHANNELS if channel not in recipe["features"]]
        if missing:
            raise ValueError(f"Recipe {recipe['code']} is missing channel: {missing[0]}.")
        recipe_codes.add(recipe["code"])
    piece_codes = set()
    for piece in pieces:
        if piece["code"] in piece_codes:
            raise ValueError("Piece codes must be unique within a tray.")
        piece_codes.add(piece["code"])
    if recipe_codes & piece_codes:
        raise ValueError("A recipe code and a piece code must not collide.")
    if len(recipes) != len(pieces):
        raise ValueError("A tray must hold exactly one piece per recipe.")


def create(tray_id, run_id, recipes, pieces, borrower=None):
    _validate(recipes, pieces)
    state = {
        "tray_id": tray_id,
        "run_id": run_id,
        "recipes": [{"code": recipe["code"], "features": dict(recipe["features"]), "density": recipe["density"]}
                    for recipe in recipes],
        "pieces": [{"code": piece["code"], "density": piece["density"]} for piece in pieces],
        "known": [],
        "loans": {},
        "borrower": borrower,
    }
    compute_match(state)
    return state


def _piece(state, code):
    for piece in state["pieces"]:
        if piece["code"] == code:
            return piece
    raise ValueError(f"Piece {code} is not in this tray.")


def _recipe(state, code):
    for recipe in state["recipes"]:
        if recipe["code"] == code:
            return recipe
    raise ValueError(f"Recipe {code} is not in this tray.")


def _forced_recipe(state, code):
    for edge in state["match"]["forced"]:
        if edge["piece"] == code:
            return edge["recipe"]
    return None


def _matched_recipe(state, code):
    for edge in state["match"]["assignment"]:
        if edge["piece"] == code:
            return edge["recipe"]
    raise ValueError(f"Piece {code} has no matched recipe.")


def _holder(loans, recipe):
    for piece_code, loan in loans.items():
        if loan["status"] == "lent" and loan["recipe"] == recipe:
            return piece_code
    return None


def _lendable(state, code):
    if state["loans"].get(code, {}).get("status") == "lent":
        return None
    recipe = _forced_recipe(state, code)
    if recipe is None or _holder(state["loans"], recipe) is not None:
        return None
    return recipe


def compute_match(state):
    """Recompute the recipe/piece pairing from the tray's current evidence."""
    result = lending.match(
        [{"code": recipe["code"], "density": recipe["density"]} for recipe in state["recipes"]],
        [{"code": piece["code"], "density": piece["density"]} for piece in state["pieces"]],
        known=[(entry["piece"], entry["recipe"]) for entry in state["known"]],
    )
    state["match"] = result
    return result


def lend(state, piece_codes, borrower):
    """Lend cabinet pieces the optimum pins to one recipe."""
    state = deepcopy(state)
    if not piece_codes:
        raise ValueError("Name at least one piece to lend.")
    for code in piece_codes:
        _piece(state, code)
        recipe = _lendable(state, code)
        if recipe is None:
            if state["loans"].get(code, {}).get("status") == "lent":
                raise ValueError(f"Piece {code} is already lent out.")
            if _forced_recipe(state, code) is None:
                raise ValueError(f"Piece {code} is ambiguous; only forced pairings may be lent.")
            raise ValueError(f"Recipe for piece {code} is already held by another lent piece.")
        state["loans"][code] = {"recipe": recipe, "borrower": borrower, "status": "lent"}
    return state, {"pieces": sorted(
        ({"piece": code, "recipe": state["loans"][code]["recipe"]} for code in piece_codes),
        key=lambda entry: entry["piece"],
    ), "borrower": borrower}


def return_piece(state, piece):
    """Take a piece back into the cabinet; safe to apply to an already-returned piece."""
    state = deepcopy(state)
    _piece(state, piece)
    loan = state["loans"].get(piece)
    if loan is None or loan["status"] != "lent":
        return state, {"piece": piece, "already_in_cabinet": True}
    loan["status"] = "returned"
    return state, {"piece": piece, "already_in_cabinet": False}


def label(state, piece, recipe):
    """Record a late original label, fix that pair and re-match the remaining pieces."""
    state = deepcopy(state)
    _piece(state, piece)
    _recipe(state, recipe)
    if any(current["recipe"] == recipe for current in state["known"] if current["piece"] != piece):
        raise ValueError(f"Recipe {recipe} is already claimed by a late label.")
    state["known"] = sorted(
        [current for current in state["known"] if current["piece"] != piece]
        + [{"piece": piece, "recipe": recipe}], key=lambda item: item["piece"],
    )
    compute_match(state)
    return state, {"piece": piece, "recipe": recipe, "corrections": correction_plan(state)}


def correction_plan(state):
    """Compare each lent piece's current match against its loan and group exchanges."""
    changes = []
    unchanged = []
    for code, loan in sorted(state["loans"].items()):
        if loan["status"] != "lent":
            continue
        matched = _matched_recipe(state, code)
        if matched == loan["recipe"]:
            unchanged.append({"piece": code, "recipe": loan["recipe"]})
        else:
            changes.append({"piece": code, "from": loan["recipe"], "to": matched})
    plan = lending.plan_swap(changes)
    plan["unchanged"] = unchanged
    return plan


def reissue(state, piece, borrower=None):
    """Re-lend a returned piece under its current match once no swap keeps it blocked."""
    state = deepcopy(state)
    _piece(state, piece)
    loan = state["loans"].get(piece)
    if loan is None or loan["status"] != "returned":
        raise ValueError(f"Piece {piece} must be physically back in the cabinet before re-issue.")
    matched = _matched_recipe(state, piece)
    if _forced_recipe(state, piece) != matched:
        raise ValueError(f"Piece {piece} is ambiguous; only forced pairings may be re-issued.")
    holder = _holder(state["loans"], matched)
    if holder is not None:
        raise ValueError(f"Recipe {matched} is still held by lent piece {holder}; return it first.")
    state["loans"][piece] = {"recipe": matched, "borrower": borrower or state.get("borrower"),
                             "status": "lent"}
    return state, {"piece": piece, "recipe": matched,
                   "borrower": borrower or state.get("borrower")}


def cabinet(state):
    """Pieces currently inside the cabinet; lent-out pieces are excluded."""
    return sorted(
        piece["code"] for piece in state["pieces"]
        if state["loans"].get(piece["code"], {"status": "cabinet"})["status"] != "lent"
    )


def snapshot(state):
    entries = []
    for piece in sorted(state["pieces"], key=lambda item: item["code"]):
        loan = state["loans"].get(piece["code"])
        forced = _forced_recipe(state, piece["code"])
        entries.append({
            "piece": piece["code"],
            "measured_density": piece["density"],
            "matched_recipe": _matched_recipe(state, piece["code"]),
            "forced": forced is not None,
            "lendable": _lendable(state, piece["code"]) is not None,
            "status": loan["status"] if loan else "cabinet",
            "lent_recipe": loan["recipe"] if loan else None,
            "borrower": loan["borrower"] if loan else None,
        })
    return {
        "tray_id": state["tray_id"],
        "run_id": state["run_id"],
        "recipes": [
            {"code": recipe["code"], "density": recipe["density"], "features": recipe["features"]}
            for recipe in sorted(state["recipes"], key=lambda item: item["code"])
        ],
        "known": sorted(state["known"], key=lambda item: item["piece"]),
        "match": state["match"],
        "pieces": entries,
        "cabinet": cabinet(state),
        "loans": [
            {"piece": code, "recipe": loan["recipe"], "borrower": loan["borrower"],
             "status": loan["status"]}
            for code, loan in sorted(state["loans"].items())
        ],
    }
