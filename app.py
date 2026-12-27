
from flask import (
    Flask, render_template, request,
    redirect, url_for, session,
    send_from_directory, flash
)

import sqlite3
import os
import uuid

from dotenv import load_dotenv
from werkzeug.utils import secure_filename


# Load environment variables from .env
load_dotenv()

app = Flask(__name__)

# Security configuration
app.secret_key = os.environ.get("SECRET_KEY")

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")

if not app.secret_key:
    raise RuntimeError("SECRET_KEY is missing from environment variables.")

if not ADMIN_USERNAME or not ADMIN_PASSWORD:
    raise RuntimeError("Admin credentials are missing from environment variables.")


# Database and upload configuration
DATABASE = os.path.join(app.root_path, "complaints.db")
UPLOAD_FOLDER = os.path.join(app.root_path, "uploads")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}


# Create database and update old database structure
def create_database():

    conn = sqlite3.connect(DATABASE)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS complaints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            citizen_name TEXT NOT NULL,
            phone TEXT NOT NULL,
            waste_category TEXT NOT NULL,
            description TEXT NOT NULL,
            image TEXT NOT NULL,
            location TEXT NOT NULL,
            status TEXT DEFAULT 'Pending',
            latitude REAL,
            longitude REAL,
            priority TEXT DEFAULT 'Normal'
        )
    """)

    columns = [
        row[1] for row in
        conn.execute("PRAGMA table_info(complaints)").fetchall()
    ]

    if "latitude" not in columns:
        conn.execute(
            "ALTER TABLE complaints ADD COLUMN latitude REAL"
        )

    if "longitude" not in columns:
        conn.execute(
            "ALTER TABLE complaints ADD COLUMN longitude REAL"
        )

    if "priority" not in columns:
        conn.execute("""
            ALTER TABLE complaints
            ADD COLUMN priority TEXT DEFAULT 'Normal'
        """)

    conn.commit()
    conn.close()


# Initialize database for local and hosted environments
create_database()


# Check uploaded file extension
def allowed_file(filename):

    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


# Homepage
@app.route("/")
def home():

    return render_template("index.html")


# Citizen complaint submission
@app.route("/report", methods=["GET", "POST"])
def report():

    if request.method == "POST":

        citizen_name = request.form.get("citizen_name")
        phone = request.form.get("phone")
        waste_category = request.form.get("waste_category")
        description = request.form.get("description")
        location = request.form.get("location")

        latitude = request.form.get("latitude")
        longitude = request.form.get("longitude")

        waste_image = request.files.get("waste_image")

        if not all([
            citizen_name, phone, waste_category,
            description, location
        ]):
            return "Please fill in all the fields."

        if not latitude or not longitude:
            return "Please click Get My Current Location before submitting."

        try:
            latitude = float(latitude)
            longitude = float(longitude)

            if not (-90 <= latitude <= 90):
                return "Invalid latitude value."

            if not (-180 <= longitude <= 180):
                return "Invalid longitude value."

        except ValueError:
            return "Invalid GPS coordinates. Please try again."

        if not waste_image or waste_image.filename == "":
            return "Please upload a waste image."

        if not allowed_file(waste_image.filename):
            return "Invalid image format. Use JPG, JPEG, PNG or WEBP."

        filename = secure_filename(waste_image.filename)

        unique_filename = str(uuid.uuid4()) + "_" + filename

        image_path = os.path.join(
            app.config["UPLOAD_FOLDER"],
            unique_filename
        )

        waste_image.save(image_path)

        conn = sqlite3.connect(DATABASE)

        cursor = conn.execute("""
            INSERT INTO complaints
            (
                citizen_name,
                phone,
                waste_category,
                description,
                image,
                location,
                latitude,
                longitude
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            citizen_name,
            phone,
            waste_category,
            description,
            unique_filename,
            location,
            latitude,
            longitude
        ))

        complaint_id = cursor.lastrowid

        conn.commit()
        conn.close()

        return render_template(
            "success.html",
            complaint_id=complaint_id,
            latitude=latitude,
            longitude=longitude
        )

    return render_template("report.html")


# Citizen complaint tracking
@app.route("/track", methods=["GET", "POST"])
def track():

    complaint = None
    message = None

    if request.method == "POST":

        complaint_id = request.form.get("complaint_id")

        if complaint_id and complaint_id.isdigit():

            conn = sqlite3.connect(DATABASE)
            conn.row_factory = sqlite3.Row

            complaint = conn.execute(
                "SELECT * FROM complaints WHERE id = ?",
                (complaint_id,)
            ).fetchone()

            conn.close()

        if complaint is None:
            message = "Complaint not found. Please check your ID."

    return render_template(
        "track.html",
        complaint=complaint,
        message=message
    )


# Admin login
@app.route("/admin", methods=["GET", "POST"])
def admin_login():

    if session.get("admin_logged_in"):
        return redirect(url_for("admin_dashboard"))

    message = None

    if request.method == "POST":

        username = request.form.get("username")
        password = request.form.get("password")

        if (
            username == ADMIN_USERNAME
            and password == ADMIN_PASSWORD
        ):

            session.clear()
            session["admin_logged_in"] = True

            return redirect(url_for("admin_dashboard"))

        else:
            message = "Invalid username or password."

    return render_template(
        "admin_login.html",
        message=message
    )


# Admin dashboard
@app.route("/admin/dashboard")
def admin_dashboard():

    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    complaints = conn.execute("""
        SELECT * FROM complaints
        ORDER BY
            CASE
                WHEN priority = 'High' THEN 0
                ELSE 1
            END,
            id DESC
    """).fetchall()

    stats = conn.execute("""
        SELECT
            COUNT(*) AS total,

            SUM(CASE
                WHEN status = 'Pending' THEN 1
                ELSE 0
            END) AS pending,

            SUM(CASE
                WHEN status = 'In Progress' THEN 1
                ELSE 0
            END) AS in_progress,

            SUM(CASE
                WHEN status = 'Resolved' THEN 1
                ELSE 0
            END) AS resolved

        FROM complaints
    """).fetchone()

    conn.close()

    return render_template(
        "admin_dashboard.html",
        complaints=complaints,
        total_complaints=stats["total"],
        pending_complaints=stats["pending"],
        in_progress_complaints=stats["in_progress"],
        resolved_complaints=stats["resolved"]
    )


# Update complaint status
@app.route(
    "/admin/update-status/<int:complaint_id>",
    methods=["POST"]
)
def update_status(complaint_id):

    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))

    new_status = request.form.get("status")

    allowed_statuses = [
        "Pending",
        "In Progress",
        "Resolved"
    ]

    if new_status not in allowed_statuses:
        return "Invalid complaint status.", 400

    conn = sqlite3.connect(DATABASE)

    cursor = conn.execute(
        "UPDATE complaints SET status = ? WHERE id = ?",
        (new_status, complaint_id)
    )

    conn.commit()

    complaint_exists = cursor.rowcount > 0

    conn.close()

    if not complaint_exists:
        return "Complaint not found.", 404

    flash("Complaint status updated successfully!")

    return redirect(url_for("admin_dashboard"))


# Update complaint priority
@app.route(
    "/admin/update-priority/<int:complaint_id>",
    methods=["POST"]
)
def update_priority(complaint_id):

    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))

    new_priority = request.form.get("priority")

    allowed_priorities = ["High", "Normal"]

    if new_priority not in allowed_priorities:
        return "Invalid complaint priority.", 400

    conn = sqlite3.connect(DATABASE)

    cursor = conn.execute(
        "UPDATE complaints SET priority = ? WHERE id = ?",
        (new_priority, complaint_id)
    )

    conn.commit()

    complaint_exists = cursor.rowcount > 0

    conn.close()

    if not complaint_exists:
        return "Complaint not found.", 404

    flash("Complaint priority updated successfully!")

    return redirect(url_for("admin_dashboard"))


# Delete resolved complaint
@app.route(
    "/admin/delete/<int:complaint_id>",
    methods=["POST"]
)
def delete_complaint(complaint_id):

    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    complaint = conn.execute(
        "SELECT * FROM complaints WHERE id = ?",
        (complaint_id,)
    ).fetchone()

    if complaint is None:

        conn.close()

        flash("Complaint not found.")

        return redirect(url_for("admin_dashboard"))

    if complaint["status"] != "Resolved":

        conn.close()

        flash("Only resolved complaints can be deleted.")

        return redirect(url_for("admin_dashboard"))

    conn.execute(
        "DELETE FROM complaints WHERE id = ?",
        (complaint_id,)
    )

    conn.commit()
    conn.close()

    image_filename = os.path.basename(complaint["image"])

    image_path = os.path.join(
        app.config["UPLOAD_FOLDER"],
        image_filename
    )

    if os.path.isfile(image_path):
        os.remove(image_path)

    flash("Resolved complaint deleted successfully!")

    return redirect(url_for("admin_dashboard"))


# Display uploaded images to admin
@app.route("/uploads/<filename>")
def uploaded_file(filename):

    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        filename
    )


# Admin logout
@app.route("/admin/logout")
def admin_logout():

    session.clear()

    return redirect(url_for("admin_login"))


# Run application locally
if __name__ == "__main__":

    app.run(debug=False)