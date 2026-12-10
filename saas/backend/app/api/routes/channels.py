import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select

from app.api.deps import DB, Reader, Writer
from app.db.models import Channel, Notification
from app.schemas import ChannelCreate, ChannelOut
from app.services.channels import mask_config

router = APIRouter(prefix="/channels", tags=["channels"])


def _out(c: Channel) -> ChannelOut:
    out = ChannelOut.model_validate(c)
    out.config = mask_config(c.config)
    return out


async def _get_owned(db: DB, org_id: uuid.UUID, channel_id: uuid.UUID) -> Channel:
    ch = await db.scalar(select(Channel).where(Channel.id == channel_id, Channel.org_id == org_id))
    if ch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy kênh")
    return ch


@router.get("", response_model=list[ChannelOut])
async def list_channels(p: Reader, db: DB) -> list[ChannelOut]:
    rows = await db.scalars(select(Channel).where(Channel.org_id == p.org_id).order_by(Channel.created_at))
    return [_out(c) for c in rows]


@router.post("", response_model=ChannelOut, status_code=status.HTTP_201_CREATED)
async def create_channel(body: ChannelCreate, p: Writer, db: DB) -> ChannelOut:
    ch = Channel(org_id=p.org_id, **body.model_dump())
    db.add(ch)
    await db.commit()
    await db.refresh(ch)
    return _out(ch)


@router.delete("/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_channel(channel_id: uuid.UUID, p: Writer, db: DB) -> Response:
    await db.delete(await _get_owned(db, p.org_id, channel_id))
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{channel_id}/test", status_code=status.HTTP_202_ACCEPTED)
async def test_channel(channel_id: uuid.UUID, p: Writer, db: DB) -> dict:
    """Xếp một tin nhắn thử vào outbox; worker sẽ gửi trong vài giây."""
    ch = await _get_owned(db, p.org_id, channel_id)
    n = Notification(org_id=p.org_id, channel_id=ch.id, event="test")
    db.add(n)
    await db.commit()
    return {"notification_id": n.id, "status": "queued"}
