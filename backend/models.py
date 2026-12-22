from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    session_id: str
    message: str = Field(max_length=4000)
    force: bool = False
    retry: bool = False


class CreateSessionRequest(BaseModel):
    title: str | None = Field(None, max_length=200)


class RenameSessionRequest(BaseModel):
    title: str = Field(max_length=200)
