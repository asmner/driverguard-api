from sqlalchemy import Column, Integer, String, ForeignKey, UniqueConstraint, DateTime
from database import Base


class License(Base):
    __tablename__ = "licenses"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String, unique=True, index=True, nullable=False)
    company_name = Column(String, nullable=False)
    max_devices = Column(Integer, default=1, nullable=False)

    # active | blocked | expired
    status = Column(String, default="active", nullable=False, index=True)

    # fecha/hora de expiración opcional
    expires_at = Column(DateTime, nullable=True)

    # motivo opcional de bloqueo
    blocked_reason = Column(String, nullable=True)


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        UniqueConstraint("device_id", "license_code", name="uq_device_license"),
    )

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String, nullable=False, index=True)
    license_code = Column(String, ForeignKey("licenses.code"), nullable=False, index=True)