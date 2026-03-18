# register tools
from .registry import ToolRegistry
from .calculator import CalculatorTool
from .note_writer import NoteWriterTool

REGISTRY = ToolRegistry()
REGISTRY.register(CalculatorTool())
REGISTRY.register(NoteWriterTool())