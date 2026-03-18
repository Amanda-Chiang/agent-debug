# backend/models.py
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, func, JSON
from sqlalchemy.dialects.postgresql import JSONB

# JSONB on PostgreSQL; plain JSON on SQLite (tests).
_JSON = JSON().with_variant(JSONB(), "postgresql")
from sqlalchemy.orm import relationship
from database import Base

class Task(Base):
    __tablename__ = "tasks"
    id = Column(Integer, primary_key=True)
    prompt = Column(String, nullable=False)
    workspace_path = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

class Run(Base):
    __tablename__ = "runs"
    id = Column(Integer, primary_key=True)
    task_id = Column(Integer, ForeignKey("tasks.id"), nullable=False)
    status = Column(String, nullable=False, default="CREATED")
    started_at = Column(DateTime(timezone=True), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    parent_run_id = Column(Integer, ForeignKey("runs.id"), nullable=True)
    forked_from_step_index = Column(Integer, nullable=True)

class Step(Base):
    __tablename__ = "steps"
    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, ForeignKey("runs.id"), nullable=False)
    step_index = Column(Integer, nullable=False)
    kind = Column(String, nullable=False)
    input_json = Column(_JSON, nullable=True)
    output_json = Column(_JSON, nullable=True)
    status = Column(String, nullable=False, default="OK")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

