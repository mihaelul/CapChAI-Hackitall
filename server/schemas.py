from typing import List, Literal

from pydantic import BaseModel


class ChallengeRequest(BaseModel):
    mode: Literal["standard", "accessible"] = "standard"


class PointerSample(BaseModel):
    f: int
    x: float
    y: float


class EnvInfo(BaseModel):
    webdriver: bool = False
    touch: bool = False


class VerifyRequest(BaseModel):
    challenge_id: str
    mode: Literal["standard", "accessible"] = "standard"
    samples: List[PointerSample] = []
    key_frames: List[int] = []
    env: EnvInfo = EnvInfo()
