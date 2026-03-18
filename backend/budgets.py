from dataclasses import dataclass

@dataclass
class Budgets:
    max_steps: int = 30
    max_retries: int = 1
    steps_used: int = 0
    retries_used: int = 0

    def can_take_step(self) -> bool:
        return self.steps_used < self.max_steps

    def take_step(self) -> None:
        self.steps_used += 1

    def can_retry(self) -> bool:
        return self.retries_used < self.max_retries

    def take_retry(self) -> None:
        self.retries_used += 1
