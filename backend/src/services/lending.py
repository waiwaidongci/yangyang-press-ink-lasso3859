"""Create trays and apply borrow/return/label transitions idempotently."""
import json
from uuid import uuid4

from src.database import pool
from src.domain import algorithm, desk
from src.errors import Problem
from src.models import audit, reviews, runs, trays
from src.enums import Verdict


def _canonical(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _run_calibration(run_id):
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id)
        review = reviews.retrieve(conn, run_id)
    if run is None:
        raise Problem(404, "run_missing", "Run was not found.")
    if review is None or review["verdict"] != Verdict.APPROVE:
        raise Problem(409, "run_not_approved", "Recipe densities require an approved run.")
    if run["state"] != "succeeded" or not run["report"]:
        raise Problem(409, "run_not_complete", "Recipe densities require a successful run.")
    calibration = run["report"]["diagnostics"].get("calibration")
    if not calibration:
        raise Problem(409, "run_not_calibrated", "That run predates recipe scoring; submit it again.")
    return calibration


def _estimate(calibration, features):
    return algorithm.scored_density(calibration, features)


def _view(item, state):
    return {**{key: item[key] for key in ("id", "name", "run_id", "version", "created_at", "updated_at")},
            "state": desk.snapshot(state)}


def create(data, actor_id):
    calibration = _run_calibration(data.run_id)
    recipes = [
        {"code": recipe.code, "features": recipe.features.model_dump(),
         "density": _estimate(calibration, recipe.features.model_dump())}
        for recipe in data.recipes
    ]
    pieces = [{"code": piece.code, "density": piece.density} for piece in data.pieces]
    tray_id = uuid4()
    try:
        state = desk.create(str(tray_id), str(data.run_id), recipes, pieces, data.borrower)
    except ValueError as error:
        raise Problem(422, "invalid_tray", str(error)) from None
    with pool.connection() as conn:
        item, created = trays.insert(conn, tray_id, data.name, data.run_id, state, actor_id)
        if not created:
            existing = trays.retrieve(conn, item["id"])
            # Comparing the recipe estimates and piece measurements is independent of the new id.
            if _canonical(existing["state"]["recipes"]) != _canonical(recipes) \
                    or _canonical(existing["state"]["pieces"]) != _canonical(pieces):
                raise Problem(409, "tray_name_conflict", "That name already identifies a different tray.")
            return _view(existing, existing["state"])
        audit.record(conn, actor_id, "tray.created", item["id"], {"run_id": str(data.run_id)})
        return _view(item, state)


def detail(tray_id):
    with pool.connection() as conn:
        item = trays.retrieve(conn, tray_id)
    if item is None:
        raise Problem(404, "tray_missing", "Tray was not found.")
    return _view(item, item["state"])


def list_trays(limit, offset):
    with pool.connection() as conn:
        return trays.latest(conn, limit, offset)


def _apply(tray_id, receipt, action, payload, actor_id, transition):
    with pool.connection() as conn:
        item = trays.retrieve(conn, tray_id, lock=True)
        if item is None:
            raise Problem(404, "tray_missing", "Tray was not found.")
        existing = trays.receipt(conn, tray_id, receipt)
        if existing is not None:
            if existing["action"] != action or _canonical(existing["request"]) != _canonical(payload):
                raise Problem(409, "receipt_conflict", "That receipt was already used for a different request.")
            return {"tray_id": tray_id, "receipt": receipt, "action": action, "result": existing["result"]}
        try:
            state, result = transition(item["state"])
        except ValueError as error:
            raise Problem(422, "invalid_transition", str(error)) from None
        saved = trays.save(conn, tray_id, item["version"], state)
        if saved is None:
            raise Problem(409, "tray_conflict", "The tray changed while this request ran; retry.")
        trays.record_receipt(conn, tray_id, receipt, action, payload, result)
        audit.record(conn, actor_id, f"tray.{action}", tray_id, {"receipt": receipt})
    return {"tray_id": tray_id, "receipt": receipt, "action": action, "result": result}


def lend(tray_id, receipt, data, actor_id):
    payload = {"pieces": sorted(data.pieces), "borrower": data.borrower}
    return _apply(tray_id, receipt, "lend", payload, actor_id,
                  lambda state: desk.lend(state, payload["pieces"], data.borrower))


def return_piece(tray_id, receipt, data, actor_id):
    payload = {"piece": data.piece}
    return _apply(tray_id, receipt, "return", payload, actor_id,
                  lambda state: desk.return_piece(state, data.piece))


def label(tray_id, receipt, data, actor_id):
    payload = {"piece": data.piece, "recipe": data.recipe}
    return _apply(tray_id, receipt, "label", payload, actor_id,
                  lambda state: desk.label(state, data.piece, data.recipe))


def reissue(tray_id, receipt, data, actor_id):
    payload = {"piece": data.piece, "borrower": data.borrower}
    return _apply(tray_id, receipt, "reissue", payload, actor_id,
                  lambda state: desk.reissue(state, data.piece, data.borrower))
