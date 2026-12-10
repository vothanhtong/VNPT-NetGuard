export type Role = "owner" | "admin" | "viewer";
export type DeviceKind = "icmp" | "tcp" | "http";
export type DeviceStatus = "unknown" | "up" | "degraded" | "down";

export interface User {
  id: string;
  org_id: string;
  email: string;
  role: Role;
}

export interface DeviceInput {
  name: string;
  kind: DeviceKind;
  host: string;
  port: number | null;
  interval_s: number;
  timeout_ms: number;
  fail_threshold: number;
  latency_warn_ms: number | null;
  enabled: boolean;
}

export interface Device extends DeviceInput {
  id: string;
  status: DeviceStatus;
  consecutive_failures: number;
  last_checked_at: string | null;
  last_latency_ms: number | null;
  last_error: string | null;
}

export interface Incident {
  id: string;
  device_id: string;
  device_name: string;
  kind: "down" | "latency";
  severity: "warning" | "critical";
  status: "open" | "acked" | "resolved";
  title: string;
  opened_at: string;
  acked_at: string | null;
  resolved_at: string | null;
}

export interface Channel {
  id: string;
  name: string;
  kind: "webhook" | "telegram";
  config: Record<string, string>;
  min_severity: "warning" | "critical";
  enabled: boolean;
}

export interface Summary {
  devices: Record<DeviceStatus, number>;
  open_incidents: { critical: number; warning: number };
}
