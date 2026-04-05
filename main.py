from datetime import datetime
from typing import Optional

from fastapi import FastAPI
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from database import SessionLocal, engine
import models

models.Base.metadata.create_all(bind=engine)

app = FastAPI(title="DriverGuard API", version="2.0")


# =========================================================
# HELPERS
# =========================================================
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def parse_expiration(value: Optional[str]) -> Optional[datetime]:
    """
    Acepta:
    - None
    - '2026-04-30'
    - '2026-04-30T23:59:59'
    """
    if not value:
        return None

    value = value.strip()

    try:
        if "T" in value:
            return datetime.fromisoformat(value)
        return datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return None


def sync_license_status(db: Session, lic: models.License) -> models.License:
    """
    Si la licencia está activa y ya venció, la marca como expired.
    No pisa blocked.
    """
    if lic.status == "active" and lic.expires_at and datetime.utcnow() > lic.expires_at:
        lic.status = "expired"
        db.commit()
        db.refresh(lic)
    return lic


def license_to_dict(db: Session, lic: models.License):
    lic = sync_license_status(db, lic)

    used_devices = db.query(models.Device).filter(
        models.Device.license_code == lic.code
    ).count()

    devices = db.query(models.Device).filter(
        models.Device.license_code == lic.code
    ).all()

    return {
        "license": lic.code,
        "company": lic.company_name,
        "status": lic.status,
        "expires_at": lic.expires_at.isoformat() if lic.expires_at else None,
        "blocked_reason": lic.blocked_reason,
        "max_devices": lic.max_devices,
        "used_devices": used_devices,
        "available": max(lic.max_devices - used_devices, 0),
        "devices": [{"device_id": d.device_id} for d in devices],
    }


# =========================================================
# ACTIVACIÓN
# =========================================================
@app.post("/activate")
def activate(license: str, device_id: str):
    db: Session = SessionLocal()
    try:
        lic = db.query(models.License).filter(models.License.code == license).first()

        if not lic:
            return {
                "status": "invalid_license",
                "message": "Licencia inválida"
            }

        lic = sync_license_status(db, lic)

        if lic.status == "blocked":
            return {
                "status": "blocked",
                "reason": "license_blocked",
                "message": "Licencia bloqueada",
                "blocked_reason": lic.blocked_reason
            }

        if lic.status == "expired":
            return {
                "status": "expired",
                "reason": "license_expired",
                "message": "Licencia expirada",
                "expires_at": lic.expires_at.isoformat() if lic.expires_at else None
            }

        existing = db.query(models.Device).filter(
            models.Device.device_id == device_id,
            models.Device.license_code == license
        ).first()

        if existing:
            return {
                "status": "ok",
                "message": "device already registered"
            }

        count = db.query(models.Device).filter(
            models.Device.license_code == license
        ).count()

        if count >= lic.max_devices:
            return {
                "status": "blocked",
                "reason": "max_devices_reached",
                "message": "Cupo de dispositivos alcanzado"
            }

        new_device = models.Device(device_id=device_id, license_code=license)
        db.add(new_device)

        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return {
                "status": "ok",
                "message": "device already registered"
            }

        return {
            "status": "ok",
            "message": "device registered"
        }

    finally:
        db.close()


# =========================================================
# CREAR LICENCIA
# =========================================================
@app.post("/licenses")
def create_license(
    code: str,
    company_name: str,
    max_devices: int,
    expires_at: Optional[str] = None
):
    db: Session = SessionLocal()
    try:
        existing = db.query(models.License).filter(models.License.code == code).first()
        if existing:
            return {
                "status": "error",
                "message": "license already exists"
            }

        parsed_expiration = parse_expiration(expires_at)
        if expires_at and not parsed_expiration:
            return {
                "status": "error",
                "message": "Formato de expiración inválido. Usa YYYY-MM-DD o YYYY-MM-DDTHH:MM:SS"
            }

        lic = models.License(
            code=code,
            company_name=company_name,
            max_devices=max_devices,
            status="active",
            expires_at=parsed_expiration,
            blocked_reason=None
        )

        db.add(lic)
        db.commit()
        db.refresh(lic)

        return {
            "status": "license_created",
            "license": lic.code,
            "company": lic.company_name,
            "max_devices": lic.max_devices,
            "license_status": lic.status,
            "expires_at": lic.expires_at.isoformat() if lic.expires_at else None
        }

    finally:
        db.close()


# =========================================================
# VER LICENCIA
# =========================================================
@app.get("/licenses/{code}")
def get_license(code: str):
    db: Session = SessionLocal()
    try:
        lic = db.query(models.License).filter(models.License.code == code).first()

        if not lic:
            return {
                "status": "error",
                "message": "license not found"
            }

        return license_to_dict(db, lic)

    finally:
        db.close()


# =========================================================
# LISTAR DISPOSITIVOS DE UNA LICENCIA
# =========================================================
@app.get("/licenses/{code}/devices")
def get_devices(code: str):
    db: Session = SessionLocal()
    try:
        lic = db.query(models.License).filter(models.License.code == code).first()

        if not lic:
            return {
                "status": "error",
                "message": "license not found"
            }

        devices = db.query(models.Device).filter(
            models.Device.license_code == code
        ).all()

        return {
            "license": code,
            "devices": [
                {"device_id": d.device_id}
                for d in devices
            ]
        }

    finally:
        db.close()


# =========================================================
# ELIMINAR DISPOSITIVO
# =========================================================
@app.delete("/devices/{device_id}")
def delete_device(device_id: str):
    db: Session = SessionLocal()
    try:
        device = db.query(models.Device).filter(
            models.Device.device_id == device_id
        ).first()

        if not device:
            return {
                "status": "error",
                "message": "device not found"
            }

        db.delete(device)
        db.commit()

        return {
            "status": "ok",
            "message": "device removed"
        }

    finally:
        db.close()


# =========================================================
# CAMBIAR ESTADO DE LICENCIA (bloqueo / desbloqueo)
# =========================================================
@app.patch("/licenses/{code}/status")
def update_license_status(code: str, status: str, blocked_reason: Optional[str] = None):
    db: Session = SessionLocal()
    try:
        lic = db.query(models.License).filter(models.License.code == code).first()

        if not lic:
            return {
                "status": "error",
                "message": "license not found"
            }

        allowed = {"active", "blocked", "expired"}
        status = status.strip().lower()

        if status not in allowed:
            return {
                "status": "error",
                "message": "invalid status. allowed: active, blocked, expired"
            }

        lic.status = status

        if status == "blocked":
            lic.blocked_reason = blocked_reason or "Bloqueo administrativo"
        else:
            lic.blocked_reason = None

        db.commit()
        db.refresh(lic)

        return {
            "status": "ok",
            "message": "license status updated",
            "license": lic.code,
            "license_status": lic.status,
            "blocked_reason": lic.blocked_reason
        }

    finally:
        db.close()


# =========================================================
# ACTUALIZAR EXPIRACIÓN
# =========================================================
@app.patch("/licenses/{code}/expiration")
def update_license_expiration(code: str, expires_at: Optional[str] = None):
    db: Session = SessionLocal()
    try:
        lic = db.query(models.License).filter(models.License.code == code).first()

        if not lic:
            return {
                "status": "error",
                "message": "license not found"
            }

        parsed_expiration = parse_expiration(expires_at)
        if expires_at and not parsed_expiration:
            return {
                "status": "error",
                "message": "Formato de expiración inválido. Usa YYYY-MM-DD o YYYY-MM-DDTHH:MM:SS"
            }

        lic.expires_at = parsed_expiration

        # Si estaba expirada y se renueva, vuelve a active
        if lic.status == "expired":
            if parsed_expiration is None or datetime.utcnow() <= parsed_expiration:
                lic.status = "active"

        db.commit()
        db.refresh(lic)

        lic = sync_license_status(db, lic)

        return {
            "status": "ok",
            "message": "license expiration updated",
            "license": lic.code,
            "license_status": lic.status,
            "expires_at": lic.expires_at.isoformat() if lic.expires_at else None
        }

    finally:
        db.close()


# =========================================================
# RESUMEN ADMINISTRATIVO COMPLETO
# =========================================================
@app.get("/admin/licenses/overview")
def admin_licenses_overview():
    db: Session = SessionLocal()
    try:
        licenses = db.query(models.License).order_by(models.License.company_name.asc()).all()

        return {
            "total_licenses": len(licenses),
            "licenses": [license_to_dict(db, lic) for lic in licenses]
        }

    finally:
        db.close()