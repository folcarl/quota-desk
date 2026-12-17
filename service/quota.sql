CREATE TABLE station (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    slot_start timestamptz NOT NULL,
    open_quota integer NOT NULL CHECK (open_quota BETWEEN 0 AND 5)
);
CREATE TABLE candidate (
    id uuid PRIMARY KEY,
    station_id uuid NOT NULL REFERENCES station,
    phone_token text NOT NULL,
    desk integer NOT NULL CHECK (desk IN (1, 2)),
    UNIQUE (station_id, phone_token),
    UNIQUE (station_id, id)
);
CREATE TABLE booking (
    id uuid PRIMARY KEY,
    station_id uuid NOT NULL REFERENCES station,
    candidate_id uuid NOT NULL,
    request_id uuid NOT NULL,
    slot_start timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('booked', 'cancelled')),
    FOREIGN KEY (station_id, candidate_id) REFERENCES candidate (station_id, id),
    UNIQUE (station_id, request_id)
);
CREATE UNIQUE INDEX live_booking ON booking (station_id, candidate_id)
    WHERE status = 'booked';
CREATE TABLE outbox (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL CHECK (kind IN ('booking.created', 'booking.cancelled')),
    booking_id uuid NOT NULL REFERENCES booking,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (kind, booking_id)
);
