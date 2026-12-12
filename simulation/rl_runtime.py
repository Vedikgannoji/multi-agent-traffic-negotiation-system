"""Load the bundled checkpoints for the simulator and comparison API."""

from functools import lru_cache
from pathlib import Path
import logging


@lru_cache(maxsize=2)
def load_policy(scenario):
    path = Path(__file__).with_name("policies") / f"{scenario}.npz"
    try:
        from simulation.rl_ppo import MaskedPolicy

        policy = MaskedPolicy.load(path)
        if policy.scenario != scenario:
            raise ValueError("Checkpoint is for a different scenario")
        return policy
    except (ImportError, OSError, KeyError, ValueError) as error:
        logging.getLogger(__name__).warning("%s PPO checkpoint unavailable: %s", scenario, error)
        return None
