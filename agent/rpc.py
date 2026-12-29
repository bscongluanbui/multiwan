from typing import Protocol

from pydantic import ValidationError

from app.schemas.control import Command, Job


class AgentClient(Protocol):
    def execute(self, command: Command) -> Job: ...


def dispatch(client: AgentClient, payload: bytes) -> Job:
    try:
        command = Command.model_validate_json(payload)
    except ValidationError:
        raise ValueError("invalid agent request") from None
    return client.execute(command)
