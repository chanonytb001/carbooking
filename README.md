# Vehicle Booking

ระบบจองรถบริษัทแบบ Python/Flask สำหรับ XAMPP

## Database

à¹ƒà¸Šà¹‰ MySQL/MariaDB à¸‚à¸­à¸‡ XAMPP à¹à¸¥à¸°à¹€à¸›à¸´à¸”à¸”à¸¹à¹„à¸”à¹‰à¸ˆà¸²à¸ phpMyAdmin:

```text
http://localhost/phpmyadmin/
database: carbooking
host: 127.0.0.1
port: 3307
user: root
password: (blank)
```

à¸–à¹‰à¸²à¸•à¹‰à¸­à¸‡à¸à¸²à¸£ override à¸„à¹ˆà¸² DB à¹ƒà¸«à¹‰à¸•à¸±à¹‰à¸‡ env vars:

```text
CARBOOKING_DB_HOST
CARBOOKING_DB_PORT
CARBOOKING_DB_USER
CARBOOKING_DB_PASSWORD
CARBOOKING_DB_NAME
```

## Run

```bat
run_python.bat
```

เปิดใช้งาน:

```text
http://localhost/carbooking/
http://127.0.0.1:5002/
```

## Default Login

```text
admin@company.com
Admin@1234
```

## Files

- `app.py` - Flask routes, MySQL schema, booking conflict validation
- `migrate_sqlite_to_mysql.py` - one-time/import script from old SQLite data
- `templates/` - Jinja templates
- `assets/style.css` - UI styling
- `assets/vehicles/` - vehicle model images
- `data/carbooking.sqlite` - old SQLite database kept as backup/source for migration
