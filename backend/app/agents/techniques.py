"""The techniques an administrator can switch on or off for the test agents. A technique changes
what the model is shown or may ask for, never what the engine allows: scope, risk and permission
checks are the same with every technique on or off."""

from pydantic import BaseModel, ConfigDict, Field


class Techniques(BaseModel):
    """The switches. Reading back sends more of what a tool found to the model provider than the
    short account does, so it is off until someone turns it on."""

    model_config = ConfigDict(extra="forbid")

    # The agent may ask to read a slice of an earlier step's result.
    readback: bool = False
    # About how many tokens of a test's history are shown before older steps fold into one line.
    history_tokens: int = Field(default=3000, ge=500, le=50_000)
