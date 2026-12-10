"""Lược đồ dữ liệu. Mọi bảng nghiệp vụ đều mang org_id (multi-tenant theo hàng).

Ràng buộc nằm ở DB chứ không chỉ ở code: CHECK cho enum, partial unique index chống
trùng sự cố đang mở, FK ON DELETE CASCADE để xoá tenant/thiết bị sạch sẽ.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLES = ("owner", "admin", "viewer")
DEVICE_KINDS = ("icmp", "tcp", "http")
DEVICE_STATUSES = ("unknown", "up", "degraded", "down")
INCIDENT_KINDS = ("down", "latency")
SEVERITIES = ("warning", "critical")
INCIDENT_STATUSES = ("open", "acked", "resolved")
CHANNEL_KINDS = ("webhook", "telegram")
NOTIFY_STATUSES = ("pending", "sent", "failed")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    pass


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _org_fk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = _created()


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(_in("role", ROLES), name="ck_users_role"),
        Index("uq_users_email_lower", text("lower(email)"), unique=True),
        Index("ix_users_org", "org_id"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="viewer")
    created_at: Mapped[datetime] = _created()


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        UniqueConstraint("org_id", "name", name="uq_devices_org_name"),
        CheckConstraint(_in("kind", DEVICE_KINDS), name="ck_devices_kind"),
        CheckConstraint(_in("status", DEVICE_STATUSES), name="ck_devices_status"),
        CheckConstraint("interval_s BETWEEN 10 AND 3600", name="ck_devices_interval"),
        CheckConstraint("fail_threshold BETWEEN 1 AND 20", name="ck_devices_fail_threshold"),
        # Hàng đợi lập lịch: worker chỉ quét thiết bị đang bật, theo next_check_at
        Index("ix_devices_due", "next_check_at", postgresql_where=text("enabled")),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)  # hostname/IP, hoặc URL nếu kind=http
    port: Mapped[int | None] = mapped_column(Integer)
    interval_s: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    timeout_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=3000)
    fail_threshold: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    latency_warn_ms: Mapped[int | None] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Trạng thái vận hành (do worker cập nhật)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="unknown", server_default="unknown")
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_latency_ms: Mapped[float | None] = mapped_column(Float)
    last_error: Mapped[str | None] = mapped_column(Text)
    next_check_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_at: Mapped[datetime] = _created()


class Metric(Base):
    """Chuỗi thời gian kết quả probe. Khi lớn: partition theo tháng / TimescaleDB hypertable."""

    __tablename__ = "metrics"
    device_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True
    )
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint(_in("kind", INCIDENT_KINDS), name="ck_incidents_kind"),
        CheckConstraint(_in("severity", SEVERITIES), name="ck_incidents_severity"),
        CheckConstraint(_in("status", INCIDENT_STATUSES), name="ck_incidents_status"),
        # Mỗi thiết bị chỉ có tối đa 1 sự cố chưa đóng cho mỗi loại -> chống bão cảnh báo
        Index(
            "uq_incidents_active",
            "device_id",
            "kind",
            unique=True,
            postgresql_where=text("status <> 'resolved'"),
        ),
        Index("ix_incidents_org_opened", "org_id", text("opened_at DESC")),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    device_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("devices.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open", server_default="open")
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    acked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acked_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Channel(Base):
    __tablename__ = "channels"
    __table_args__ = (
        CheckConstraint(_in("kind", CHANNEL_KINDS), name="ck_channels_kind"),
        CheckConstraint(_in("min_severity", SEVERITIES), name="ck_channels_min_severity"),
        Index("ix_channels_org", "org_id"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False)
    min_severity: Mapped[str] = mapped_column(String(10), nullable=False, default="warning")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = _created()


class Notification(Base):
    """Outbox: ghi cùng transaction với sự cố, gửi bất đồng bộ, retry có backoff."""

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(_in("status", NOTIFY_STATUSES), name="ck_notifications_status"),
        CheckConstraint("event IN ('opened', 'resolved', 'test')", name="ck_notifications_event"),
        Index("ix_notifications_due", "next_attempt_at", postgresql_where=text("status = 'pending'")),
        Index("ix_notifications_incident", "incident_id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    org_id: Mapped[uuid.UUID] = _org_fk()
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("incidents.id", ondelete="CASCADE")
    )
    channel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    event: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending", server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
