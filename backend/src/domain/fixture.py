"""Sample observations for the documented workflow."""
import numpy as np


def observation(i, rng):
    viscosity = rng.uniform(40, 93)
    humidity = rng.uniform(32, 72)
    temp = rng.uniform(16, 31)
    speed = rng.uniform(4100, 8500)
    flow = 420 + 2.1 * viscosity + rng.normal(0, 50)
    mix = rng.uniform(9, 39)
    density = 1.55 + 0.026 * (viscosity - 60) - 0.071 * (temp - 23) + 0.004 * (humidity - 50)
    density += rng.normal(0, 0.05)
    return {"viscosity_s": viscosity, "humidity_pct": humidity, "ink_temp_c": temp,
            "press_speed": speed, "return_flow_ml": flow, "mix_minutes": mix, "density": density}


def sample_rows():
    rng = np.random.default_rng(756)
    rows = []
    for i in range(180):
        fields = observation(i, rng)
        values = {key: value.item() if isinstance(value, np.generic) else value for key, value in fields.items()}
        rows.append({"id": f"press-ink--{i + 1:03d}", **values})
    return rows
