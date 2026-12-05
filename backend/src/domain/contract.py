"""Input contract for 胶印油墨调配字段选择."""
from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-press-ink-lasso'
TITLE = '胶印油墨调配字段选择'
METHOD = 'Lasso 稳定性选择'
TEAM = '澄桥包装印厂两人油墨调配间'
WORKFLOW = '印前对色时记录黏度、环境湿度、油墨温度、机速和辅助量。老表每列都留，替代测点与真实调配量混在一起，单次拟合又容易被某个试墨子批改写。'
DOWNSTREAM = '向调墨表发布跨子批反复入选的字段、边界列和留出密度误差。'
RESOURCE = 'ink-drawdown-trials'
SAMPLE_FILE = 'offset-ink-drawdown-s16.csv'
MIN_ROWS = 35


PRIMARY_OUTPUT = 'selection_share'


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    viscosity_s: float = Field(ge=10, le=150)
    humidity_pct: float = Field(ge=0, le=100)
    ink_temp_c: float = Field(ge=5, le=65)
    press_speed: float = Field(ge=0, le=20000)
    return_flow_ml: float = Field(ge=0, le=2000)
    mix_minutes: float = Field(ge=0, le=90)
    density: float = Field(ge=0, le=5)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    alpha: float = Field(0.13, ge=0.02, le=0.5)


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows
