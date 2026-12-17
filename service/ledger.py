"""All writes for a station acquire the station row first."""
from uuid import uuid4


class RuleError(Exception):
    def __init__(self, code, message, status=409):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)


async def seed(con):
    station = uuid4()
    async with con.transaction():
        await con.execute("""
            INSERT INTO station VALUES
            ($1, 'North Pier', '2030-01-02 09:00:00+08', 5)
        """, station)
        # Generate 100 channel records. The last 20 reuse the first 20 tokens.
        await con.execute("""
            INSERT INTO candidate
            SELECT gen_random_uuid(), $1, 'synthetic-' || (n % 80), n % 2 + 1
            FROM generate_series(0, 99) AS src(n)
            ON CONFLICT (station_id, phone_token) DO NOTHING
        """, station)
        people = await con.fetch("""
            SELECT id, desk FROM candidate
            WHERE station_id = $1 ORDER BY phone_token
        """, station)
    return station, [dict(p) for p in people]


async def lock_slot(con, station):
    row = await con.fetchrow("""
        SELECT open_quota, slot_start FROM station WHERE id = $1 FOR UPDATE
    """, station)
    if not row:
        raise RuleError("UNKNOWN_STATION", "Unknown test station", 404)
    return row


async def reserve(con, station, candidate, request_id):
    async with con.transaction():
        slot = await lock_slot(con, station)
        prior = await con.fetchrow("""
            SELECT * FROM booking WHERE station_id = $1 AND request_id = $2
        """, station, request_id)
        if prior:
            if prior["candidate_id"] != candidate:
                raise RuleError("KEY_REUSED", "Request ID used for another candidate")
            return dict(prior), True
        if not await con.fetchval("""
            SELECT EXISTS(SELECT 1 FROM candidate WHERE station_id=$1 AND id=$2)
        """, station, candidate):
            raise RuleError("UNKNOWN_CANDIDATE", "Not in this fixture", 404)
        if await con.fetchval("""
            SELECT EXISTS(SELECT 1 FROM booking
            WHERE station_id=$1 AND candidate_id=$2 AND status='booked')
        """, station, candidate):
            raise RuleError("ALREADY_BOOKED", "One active booking per candidate")
        debited = await con.fetchval("""
            UPDATE station SET open_quota=open_quota-1
            WHERE id=$1 AND open_quota>0 RETURNING open_quota
        """, station)
        if debited is None:
            raise RuleError("FULL", "No open quota")
        booking = await con.fetchrow("""
            INSERT INTO booking VALUES ($1,$2,$3,$4,$5,'booked') RETURNING *
        """, uuid4(), station, candidate, request_id, slot["slot_start"])
        await con.execute("""
            INSERT INTO outbox(kind,booking_id) VALUES ('booking.created',$1)
        """, booking["id"])
        return dict(booking), False


async def cancel(con, station, bid):
    async with con.transaction():
        await lock_slot(con, station)
        row = await con.fetchrow("""
            UPDATE booking SET status='cancelled'
            WHERE station_id=$1 AND id=$2 AND status='booked' RETURNING *
        """, station, bid)
        if row is None:
            prior = await con.fetchrow("""
                SELECT * FROM booking WHERE station_id=$1 AND id=$2
            """, station, bid)
            if not prior:
                raise RuleError("UNKNOWN_BOOKING", "Booking not found", 404)
            return dict(prior), True
        await con.execute("UPDATE station SET open_quota=open_quota+1 WHERE id=$1", station)
        await con.execute("""
            INSERT INTO outbox(kind,booking_id) VALUES ('booking.cancelled',$1)
        """, bid)
        return dict(row), False


async def summary(con, station):
    # One snapshot, even if a cancellation commits mid-read.
    row = await con.fetchrow("""
        SELECT s.open_quota,
               count(b.id) FILTER (WHERE b.status='booked') AS booked,
               count(b.id) FILTER (WHERE b.status='cancelled') AS cancelled,
               (SELECT count(*) FROM outbox e JOIN booking x ON x.id=e.booking_id
                 WHERE x.station_id=s.id AND kind='booking.created') AS created_events,
               (SELECT count(*) FROM outbox e JOIN booking x ON x.id=e.booking_id
                 WHERE x.station_id=s.id AND kind='booking.cancelled') AS cancelled_events
          FROM station s LEFT JOIN booking b ON b.station_id=s.id
         WHERE s.id=$1 GROUP BY s.id
    """, station)
    if row is None:
        raise RuleError("UNKNOWN_STATION", "Unknown test station", 404)
    return dict(row)
