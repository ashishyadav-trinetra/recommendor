from sqlalchemy import Column, Integer, Text, Boolean, Numeric, DateTime, func, ForeignKey
from sqlalchemy.orm import relationship
from pgvector.sqlalchemy import Vector
from app.core.database import Base


class Medicine(Base):
    __tablename__ = "medicines"

    id               = Column(Integer, primary_key=True, index=True)
    name             = Column(Text, nullable=False)
    manufacturer     = Column(Text)
    price            = Column(Numeric(10, 2))
    is_discontinued  = Column(Boolean, default=False)
    medicine_type    = Column(Text)
    pack_size        = Column(Text)

    composition1     = Column(Text)
    composition2     = Column(Text)
    # composition_full is a generated column — read-only from ORM side

    name_embedding   = Column(Vector(384))
    created_at       = Column(DateTime(timezone=True), server_default=func.now())
    updated_at       = Column(DateTime(timezone=True), server_default=func.now())

    symptom_vectors  = relationship("SymptomVector", back_populates="medicine", cascade="all, delete-orphan")

    def composition_full(self) -> str:
        parts = [p for p in [self.composition1, self.composition2] if p]
        return " + ".join(parts)


class SymptomVector(Base):
    __tablename__ = "symptom_vectors"

    id           = Column(Integer, primary_key=True, index=True)
    medicine_id  = Column(Integer, ForeignKey("medicines.id"), nullable=False)
    symptom_text = Column(Text, nullable=False)
    embedding    = Column(Vector(384), nullable=False)

    medicine     = relationship("Medicine", back_populates="symptom_vectors")


class DataSource(Base):
    __tablename__ = "data_sources"

    id           = Column(Integer, primary_key=True)
    name         = Column(Text, unique=True, nullable=False)
    description  = Column(Text)
    last_synced  = Column(DateTime(timezone=True))
    record_count = Column(Integer, default=0)
