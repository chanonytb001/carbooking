from __future__ import annotations

import sqlite3

from app import DB_PATH, MYSQL_DATABASE, MYSQL_HOST, MYSQL_PORT, init_db, mysql_connect


def sqlite_rows(table: str) -> list[sqlite3.Row]:
    source = sqlite3.connect(DB_PATH)
    source.row_factory = sqlite3.Row
    try:
        return list(source.execute(f"SELECT * FROM {table} ORDER BY id"))
    finally:
        source.close()


def migrate() -> None:
    if not DB_PATH.exists():
        raise SystemExit(f"SQLite file not found: {DB_PATH}")

    init_db()
    conn = mysql_connect()
    with conn.cursor() as cur:
        for row in sqlite_rows("users"):
            cur.execute(
                """
                INSERT INTO users (id,name,email,department,role,password_hash,created_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE
                    name=VALUES(name),
                    email=VALUES(email),
                    department=VALUES(department),
                    role=VALUES(role),
                    password_hash=VALUES(password_hash),
                    created_at=VALUES(created_at)
                """,
                tuple(row[column] for column in ["id", "name", "email", "department", "role", "password_hash", "created_at"]),
            )

        for row in sqlite_rows("vehicles"):
            cur.execute(
                """
                INSERT INTO vehicles (id,model,plate_no,type,seats,fuel,location,image_file,color,is_active,created_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE
                    model=VALUES(model),
                    plate_no=VALUES(plate_no),
                    type=VALUES(type),
                    seats=VALUES(seats),
                    fuel=VALUES(fuel),
                    location=VALUES(location),
                    image_file=VALUES(image_file),
                    color=VALUES(color),
                    is_active=VALUES(is_active),
                    created_at=VALUES(created_at)
                """,
                tuple(
                    row[column]
                    for column in [
                        "id",
                        "model",
                        "plate_no",
                        "type",
                        "seats",
                        "fuel",
                        "location",
                        "image_file",
                        "color",
                        "is_active",
                        "created_at",
                    ]
                ),
            )

        for row in sqlite_rows("bookings"):
            cur.execute(
                """
                INSERT INTO bookings
                    (id,vehicle_id,user_id,title,destination,passengers,start_time,end_time,status,notes,created_at,updated_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE
                    vehicle_id=VALUES(vehicle_id),
                    user_id=VALUES(user_id),
                    title=VALUES(title),
                    destination=VALUES(destination),
                    passengers=VALUES(passengers),
                    start_time=VALUES(start_time),
                    end_time=VALUES(end_time),
                    status=VALUES(status),
                    notes=VALUES(notes),
                    created_at=VALUES(created_at),
                    updated_at=VALUES(updated_at)
                """,
                tuple(
                    row[column]
                    for column in [
                        "id",
                        "vehicle_id",
                        "user_id",
                        "title",
                        "destination",
                        "passengers",
                        "start_time",
                        "end_time",
                        "status",
                        "notes",
                        "created_at",
                        "updated_at",
                    ]
                ),
            )

        for table in ["users", "vehicles", "bookings"]:
            cur.execute(f"SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM {table}")
            next_id = cur.fetchone()["next_id"]
            cur.execute(f"ALTER TABLE {table} AUTO_INCREMENT=%s", (next_id,))
    conn.commit()
    conn.close()
    print(f"Migrated SQLite data into MySQL database {MYSQL_DATABASE} on {MYSQL_HOST}:{MYSQL_PORT}")


if __name__ == "__main__":
    migrate()
