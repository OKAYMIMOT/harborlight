-- Harborlight PostgreSQL schema, migration 002: assistance fulfillment.
-- Forward-only migration; existing records remain unchanged.
CREATE TABLE IF NOT EXISTS resource_reservations (
    id BIGSERIAL PRIMARY KEY,
    request_id BIGINT NOT NULL REFERENCES requests(id),
    inventory_item_id BIGINT NOT NULL REFERENCES inventory(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    status TEXT NOT NULL DEFAULT 'Reserved' CHECK (status IN ('Reserved','Consumed','Released')),
    reserved_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    released_at TEXT
);
CREATE TABLE IF NOT EXISTS deliveries (
    id BIGSERIAL PRIMARY KEY,
    request_id BIGINT NOT NULL REFERENCES requests(id),
    assigned_person_id BIGINT REFERENCES people(id),
    scheduled_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Scheduled' CHECK (status IN ('Scheduled','In Progress','Completed','Failed','Cancelled')),
    outcome TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (end_time > start_time)
);
CREATE TABLE IF NOT EXISTS request_events (
    id BIGSERIAL PRIMARY KEY,
    request_id BIGINT NOT NULL REFERENCES requests(id),
    event_type TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reservations_item_status ON resource_reservations(inventory_item_id,status);
CREATE INDEX IF NOT EXISTS idx_reservations_request ON resource_reservations(request_id,status);
CREATE INDEX IF NOT EXISTS idx_deliveries_assignee_schedule ON deliveries(assigned_person_id,scheduled_date,status);
CREATE INDEX IF NOT EXISTS idx_request_events_request ON request_events(request_id,id);
