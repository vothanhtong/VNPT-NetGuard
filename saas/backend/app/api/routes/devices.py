import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, Reader, Writer
from app.db.models import Device, Incident, Metric
from app.schemas import DeviceCreate, DeviceOut, DeviceUpdate, MetricOut, check_target

router = APIRouter(prefix="/devices", tags=["devices"])


async def _get_owned(db: DB, org_id: uuid.UUID, device_id: uuid.UUID) -> Device:
    dev = await db.scalar(select(Device).where(Device.id == device_id, Device.org_id == org_id))
    if dev is None:  # 404 kể cả khi thiết bị thuộc tenant khác: không lộ sự tồn tại
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy thiết bị")
    return dev


@router.get("", response_model=list[DeviceOut])
async def list_devices(
    p: Reader, db: DB,
    status_: str | None = Query(default=None, alias="status", pattern="^(unknown|up|degraded|down)$"),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[Device]:
    stmt = select(Device).where(Device.org_id == p.org_id)
    if status_:
        stmt = stmt.where(Device.status == status_)
    if q:
        stmt = stmt.where(Device.name.ilike(f"%{q}%"))
    stmt = stmt.order_by(Device.name).limit(limit).offset(offset)
    return list(await db.scalars(stmt))


@router.post("", response_model=DeviceOut, status_code=status.HTTP_201_CREATED)
async def create_device(body: DeviceCreate, p: Writer, db: DB) -> Device:
    dev = Device(org_id=p.org_id, **body.model_dump())
    db.add(dev)
    try:
        await db.commit()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Tên thiết bị đã tồn tại") from None
    await db.refresh(dev)
    return dev


@router.get("/{device_id}", response_model=DeviceOut)
async def get_device(device_id: uuid.UUID, p: Reader, db: DB) -> Device:
    return await _get_owned(db, p.org_id, device_id)


@router.patch("/{device_id}", response_model=DeviceOut)
async def update_device(device_id: uuid.UUID, body: DeviceUpdate, p: Writer, db: DB) -> Device:
    dev = await _get_owned(db, p.org_id, device_id)
    changes = body.model_dump(exclude_unset=True)
    try:
        check_target(dev.kind, changes.get("host", dev.host), changes.get("port", dev.port))
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from None
    for k, v in changes.items():
        setattr(dev, k, v)
    dev.next_check_at = func.now()  # áp dụng cấu hình mới ngay
    if changes.get("enabled") is False:
        # Tắt giám sát: đóng các sự cố đang mở, trạng thái về unknown
        dev.status, dev.consecutive_failures = "unknown", 0
        await db.execute(
            update(Incident)
            .where(Incident.device_id == dev.id, Incident.status != "resolved")
            .values(status="resolved", resolved_at=func.now())
        )
    try:
        await db.commit()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Tên thiết bị đã tồn tại") from None
    await db.refresh(dev)
    return dev


@router.delete("/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_device(device_id: uuid.UUID, p: Writer, db: DB) -> Response:
    dev = await _get_owned(db, p.org_id, device_id)
    await db.delete(dev)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{device_id}/metrics", response_model=list[MetricOut])
async def device_metrics(
    device_id: uuid.UUID, p: Reader, db: DB,
    since: datetime | None = None,
    limit: int = Query(default=200, ge=1, le=2000),
) -> list[Metric]:
    await _get_owned(db, p.org_id, device_id)
    stmt = select(Metric).where(Metric.device_id == device_id)
    if since:
        stmt = stmt.where(Metric.ts >= since)
    stmt = stmt.order_by(Metric.ts.desc()).limit(limit)
    return list(await db.scalars(stmt))
