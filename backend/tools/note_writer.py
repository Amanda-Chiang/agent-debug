from pydantic import BaseModel, Field
from .base import Tool

class NoteWriterInput(BaseModel):
    title: str = Field(..., description="Short title")
    body: str = Field(..., description="Note content")

class NoteWriterTool(Tool):
    name = "note_writer"
    description = "Create a note (returns the note payload)."
    Input = NoteWriterInput

    def run(self, args: NoteWriterInput) -> dict:
        return {"title": args.title, "body": args.body}