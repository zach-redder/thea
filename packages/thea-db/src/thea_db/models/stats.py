# Auto-generated from THEA DB.xlsx via app/schema_reader.py. Do not hand-edit; re-run generate_models.py.

from sqlalchemy import Column, DateTime, Integer, Numeric, Text

from thea_db.models.base import Base


class Metrics(Base):
    __tablename__ = "metrics"
    __table_args__ = {"schema": "stats"}

    id = Column(Integer, primary_key=True)
    area = Column(Text, nullable=False)
    name = Column(Text, nullable=False)
    value = Column(Numeric, nullable=False)
    unit = Column(Text)
    occurred_at = Column(DateTime(timezone=True), nullable=False)
    source = Column(Text, nullable=False)
