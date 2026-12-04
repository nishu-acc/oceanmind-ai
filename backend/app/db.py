"""SQLAlchemy models + session handling. SQLite by default; schema is PostgreSQL-compatible."""
from datetime import datetime, timezone
from sqlalchemy import (create_engine, Column, Integer, Float, String, DateTime, ForeignKey,
                        Text, JSON, Boolean, Index, UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from . import config


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class ArgoFloat(Base):
    __tablename__ = "floats"
    id = Column(Integer, primary_key=True)
    wmo_id = Column(String(32), unique=True, index=True, nullable=False)
    platform_type = Column(String(64))
    meta = Column(JSON)


class Profile(Base):
    __tablename__ = "profiles"
    id = Column(Integer, primary_key=True)
    uid = Column(String(96), unique=True, nullable=False)  # source:profile id -> prevents duplicate ingestion
    float_id = Column(Integer, ForeignKey("floats.id"), index=True)
    time = Column(DateTime, index=True)
    lat = Column(Float)
    lon = Column(Float)
    cycle = Column(Integer)
    source = Column(String(64), nullable=False)
    ingested_at = Column(DateTime, default=utcnow)
    qc_status = Column(String(16), default="valid")  # valid | invalid
    qc_reason = Column(Text)
    __table_args__ = (Index("ix_profiles_latlon", "lat", "lon"),)


class Measurement(Base):
    """One pressure level. Raw values are stored untouched; QC adds status + reason."""
    __tablename__ = "measurements"
    id = Column(Integer, primary_key=True)
    profile_id = Column(Integer, ForeignKey("profiles.id"), index=True, nullable=False)
    pressure = Column(Float)
    depth = Column(Float, index=True)  # derived from pressure + latitude (UNESCO 1983)
    temperature = Column(Float)
    salinity = Column(Float)
    pressure_qc = Column(String(2))
    temperature_qc = Column(String(2))
    salinity_qc = Column(String(2))
    temperature_status = Column(String(10))  # valid | suspect | invalid | missing
    salinity_status = Column(String(10))
    qc_reason = Column(Text)


class Anomaly(Base):
    __tablename__ = "anomalies"
    id = Column(Integer, primary_key=True)
    profile_id = Column(Integer, ForeignKey("profiles.id"), index=True)
    region = Column(String(64), index=True)
    parameter = Column(String(24))
    depth_min = Column(Float)
    depth_max = Column(Float)
    lat = Column(Float)
    lon = Column(Float)
    obs_time = Column(DateTime, index=True)
    observed_value = Column(Float)
    baseline_value = Column(Float)
    deviation = Column(Float)
    robust_z = Column(Float)
    severity = Column(String(12))
    detection_method = Column(String(32))
    uncertainty = Column(Text)
    qc_status = Column(String(16))
    status = Column(String(16), default="potential")
    detected_at = Column(DateTime, default=utcnow)
    explanation = Column(Text)
    evidence = Column(JSON)
    __table_args__ = (UniqueConstraint("profile_id", "parameter", "depth_min", "depth_max",
                                       "detection_method", name="uq_anomaly"),)


class MonitoringRegion(Base):
    __tablename__ = "monitoring_regions"
    id = Column(Integer, primary_key=True)
    name = Column(String(80), unique=True, nullable=False)
    lat_min = Column(Float); lat_max = Column(Float)
    lon_min = Column(Float); lon_max = Column(Float)
    parameters = Column(JSON, default=lambda: ["temperature"])
    frequency_min = Column(Integer, default=60)
    enabled = Column(Boolean, default=True)
    last_run = Column(DateTime)
    created_at = Column(DateTime, default=utcnow)


class Alert(Base):
    __tablename__ = "alerts"
    id = Column(Integer, primary_key=True)
    monitoring_region_id = Column(Integer, ForeignKey("monitoring_regions.id"), index=True)
    anomaly_id = Column(Integer, ForeignKey("anomalies.id"), unique=True)  # unique => no duplicate alerts
    alert_type = Column(String(32), default="potential_anomaly")
    severity = Column(String(12))
    status = Column(String(16), default="open")
    created_at = Column(DateTime, default=utcnow)
    acknowledged_at = Column(DateTime)


class IngestionLog(Base):
    __tablename__ = "ingestion_logs"
    id = Column(Integer, primary_key=True)
    source = Column(String(64))
    started_at = Column(DateTime, default=utcnow)
    finished_at = Column(DateTime)
    status = Column(String(16))
    stats = Column(JSON)
    message = Column(Text)


class ForecastRun(Base):
    __tablename__ = "forecasts"
    id = Column(Integer, primary_key=True)
    region = Column(String(64))
    parameter = Column(String(24))
    created_at = Column(DateTime, default=utcnow)
    model_name = Column(String(64))
    result = Column(JSON)


_args = {"check_same_thread": False} if config.DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(config.DATABASE_URL, connect_args=_args, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db():
    Base.metadata.create_all(engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
