from dataclasses import dataclass

from rebom.common.gold_catalog import get_gold_environment
from rebom.storage.silver.environment_config import get_silver_environment


@dataclass(frozen=True)
class ShelterGoldEnvironment:
    name: str
    state_key: str
    lock_key: str


def get_shelter_gold_environment(environment="test"):
    get_silver_environment(environment)
    gold = get_gold_environment(environment)

    prefix = "gold/_test" if gold.name == "test" else "gold"

    return ShelterGoldEnvironment(
        name=gold.name,
        state_key=f"{prefix}/state/shelter_serving.json",
        lock_key=f"{prefix}/locks/shelter_serving.lock.json",
    )
