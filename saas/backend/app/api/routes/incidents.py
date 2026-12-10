import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select

from app.api.deps import DB, Reader, Writer
from app.db.models import Device, Incident
from app.schemas import IncidentOut, SummaryOut

router = APIRouter(tags=["incidents"])

_cols = (Incident, Device.name.label("device_name"))


def _out(inc: Incident, device_name: str) -> IncidentOut:
    return IncidentOut.model_validate({**inc.__dict__, "device_name": device_name})


@router.get("/incidents", response_model=list[IncidentOut])
async def list_incidents(
    p: Reader, db: DB,
    status_: str | None = Query(default=None, alias="status", pattern="^(active|open|acked|resolved)$"),
    device_id: uuid.UUID | None = None,
    before: datetime | None = Query(default=None, description="Phân trang keyset theo opened_at"),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[IncidentOut]:
    stmt = select(*_cols).join(Device, Device.id == Incident.device_id).where(Incident.org_id == p.org_id)
    if status_ == "active":
        stmt = stmt.where(Incident.status != "resolved")
    elif status_:
        stmt = stmt.where(Incident.status == status_)
    if device_id:
        stmt = stmt.where(Incident.device_id == device_id)
    if before:
        stmt = stmt.where(Incident.opened_at < before)
    stmt = stmt.order_by(Incident.opened_at.desc()).limit(limit)
    return [_out(i, n) for i, n in (await db.execute(stmt)).all()]


@router.post("/incidents/{incident_id}/ack", response_model=IncidentOut)
async def ack_incident(incident_id: uuid.UUID, p: Writer, db: DB) -> IncidentOut:
    row = (await db.execute(
        select(*_cols).join(Device, Device.id == Incident.device_id)
        .where(Incident.id == incident_id, Incident.org_id == p.org_id)
        .with_for_update(of=Incident)
    )).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy sự cố")
    inc, name = row
    if inc.status == "resolved":
        raise HTTPException(status.HTTP_409_CONFLICT, "Sự cố đã được khôi phục")
    if inc.status == "open":
        inc.status, inc.acked_at, inc.acked_by = "acked", func.now(), p.user_id
        await db.commit()
        await db.refresh(inc)
    return _out(inc, name)


@router.get("/summary", response_model=SummaryOut)
async def summary(p: Reader, db: DB) -> SummaryOut:
    dev = await db.execute(
        select(Device.status, func.count()).where(Device.org_id == p.org_id, Device.enabled).group_by(Device.status)
    )
    inc = await db.execute(
        select(Incident.severity, func.count())
        .where(Incident.org_id == p.org_id, Incident.status != "resolved")
        .group_by(Incident.severity)
    )
    devices = {"up": 0, "degraded": 0, "down": 0, "unknown": 0} | dict(dev.all())
    incidents = {"critical": 0, "warning": 0} | dict(inc.all())
    return SummaryOut(devices=devices, open_incidents=incidents)
