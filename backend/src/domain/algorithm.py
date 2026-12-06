"""Keep adjustment measurements repeatedly selected in complementary drawdown folds."""
import numpy as np
from sklearn.linear_model import Lasso, Ridge
from sklearn.preprocessing import StandardScaler

from src.domain.numeric import matrix, number


CHANNELS = ("viscosity_s", "humidity_pct", "ink_temp_c", "press_speed", "return_flow_ml", "mix_minutes")
DRAW_PAIRS = 20
STABLE_AT = 0.7


def calibration_of(retained, scaler, model):
    """Serialise the approved model so new recipes can be scored without refitting."""
    return {
        "channels": list(CHANNELS),
        "retained": [channel for i, channel in enumerate(CHANNELS) if retained[i]],
        "scaler_mean": [number(value) for value in scaler.mean_],
        "scaler_scale": [number(value) for value in scaler.scale_],
        "coefficients": [number(value) for value in model.coef_],
        "intercept": number(model.intercept_),
    }


def scored_density(calibration, row):
    """Density an approved model assigns to one recipe row (all channels measured)."""
    retained = calibration["retained"]
    values = [(row[channel] - mean) / scale
              for channel, mean, scale in zip(retained, calibration["scaler_mean"], calibration["scaler_scale"])]
    return value_of(sum(coef * value for coef, value in zip(calibration["coefficients"], values))
                    + calibration["intercept"])


def value_of(value):
    return number(float(value))


def evaluate(rows, params):
    features = matrix(rows, CHANNELS)
    density = matrix(rows, ["density"]).ravel()
    test = np.arange(len(rows)) % 5 == 0
    train = features[~test]
    response = density[~test]
    if np.ptp(response) < 1e-8:
        raise ValueError("The fit portion must include multiple ink optical densities.")
    rng = np.random.default_rng(3851)
    counts = np.zeros(len(CHANNELS), dtype=int)
    coefficient_samples = []
    for _ in range(DRAW_PAIRS):
        permutation = rng.permutation(len(train))
        for sample in np.array_split(permutation, 2):
            scaled = StandardScaler().fit_transform(train[sample])
            model = Lasso(alpha=params.alpha, max_iter=5000).fit(scaled, response[sample])
            counts += np.abs(model.coef_) > 1e-7
            coefficient_samples.append(model.coef_)
    share = counts / (DRAW_PAIRS * 2)
    retained = share >= STABLE_AT
    if not np.any(retained):
        raise ValueError("No channel is selected consistently. Review the drawdowns or lower alpha.")

    scaler = StandardScaler().fit(train[:, retained])
    calibrated = Ridge(alpha=0.1).fit(scaler.transform(train[:, retained]), response)
    predicted = calibrated.predict(scaler.transform(features[test][:, retained]))
    calibration = calibration_of(retained, scaler, calibrated)
    avg_coefs = np.mean(coefficient_samples, axis=0)
    records = []
    for i, channel in enumerate(CHANNELS):
        selected = bool(retained[i])
        border = bool(0.3 <= share[i] < STABLE_AT)
        records.append({
            "id": channel, "selection_share": number(share[i]), "selected_folds": int(counts[i]),
            "mean_coefficient_z": number(avg_coefs[i]), "retained": selected,
            "selection_status": "stable" if selected else "borderline" if border else "discard",
            "review": border,
        })
    return {
        "metrics": {
            "holdout_density_mae": number(np.mean(np.abs(density[test] - predicted))),
            "baseline_density_mae": number(np.mean(np.abs(density[test] - np.median(response)))),
            "retained_channels": int(retained.sum()),
        },
        "diagnostics": {
            "resampling_seed": 3851, "complementary_pairs": DRAW_PAIRS,
            "minimum_selection_share": STABLE_AT, "coefficient_alpha": params.alpha,
            "retained": [channel for i, channel in enumerate(CHANNELS) if retained[i]],
            "fit_rows": len(train), "holdout_rows": int(test.sum()),
            "calibration": calibration,
        },
        "records": records,
    }
