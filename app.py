from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from flask import send_file
from io import BytesIO
from datetime import datetime
import os
import sqlite3
from functools import wraps

from flask import (
    Flask, render_template, request,
    redirect, url_for, session, flash
)

from werkzeug.security import (
    generate_password_hash, check_password_hash
)


# ==========================================
# 1. FLASK CONFIGURATION
# ==========================================

app = Flask(__name__)
app.secret_key = os.environ.get(
    "SECRET_KEY",
    "foodshare-local-development-key"
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "database.db")


# ==========================================
# 2. DATABASE CONNECTION
# ==========================================

def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


# ==========================================
# 3. CREATE DATABASE TABLES
# ==========================================

def create_database():

    conn = get_db_connection()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            phone TEXT NOT NULL,
            user_type TEXT NOT NULL,
            password TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS donations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            donor_id INTEGER NOT NULL,
            food_name TEXT NOT NULL,
            category TEXT NOT NULL,
            quantity TEXT NOT NULL,
            prepared_at TEXT NOT NULL,
            expiry_at TEXT NOT NULL,
            location TEXT NOT NULL,
            description TEXT,
            status TEXT DEFAULT 'Available',
            receiver_id INTEGER
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            message TEXT NOT NULL,
            is_read INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        )
    """)

    conn.commit()
    conn.close()


# ==========================================
# 4. NOTIFICATION HELPER
# ==========================================

def create_notification(user_id, message):

    conn = get_db_connection()

    conn.execute("""
        INSERT INTO notifications
        (user_id, message, is_read, created_at)
        VALUES (?, ?, 0, ?)
    """, (
        user_id,
        message,
        datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ))

    conn.commit()
    conn.close()


# ==========================================
# 5. AUTOMATIC FOOD EXPIRY
# ==========================================

def update_expired_donations():

    now = datetime.now().strftime("%Y-%m-%dT%H:%M")

    conn = get_db_connection()

    conn.execute("""
        UPDATE donations
        SET status = 'Expired'
        WHERE expiry_at <= ?
        AND status IN ('Available', 'Requested', 'Approved')
    """, (now,))

    conn.commit()
    conn.close()


# ==========================================
# 6. LOGIN DECORATORS
# ==========================================

def login_required(function):

    @wraps(function)
    def decorated_function(*args, **kwargs):

        if "user_id" not in session:
            flash("Please login first.", "warning")
            return redirect(url_for("login"))

        return function(*args, **kwargs)

    return decorated_function


def admin_required(function):

    @wraps(function)
    def decorated_function(*args, **kwargs):

        if "user_id" not in session:
            flash("Please login first.", "warning")
            return redirect(url_for("login"))

        if session.get("user_type") != "Admin":
            flash("Admin access required.", "danger")
            return redirect(url_for("dashboard"))

        return function(*args, **kwargs)

    return decorated_function


# ==========================================
# 7. NOTIFICATION PAGE
# ==========================================

@app.route("/notifications")
@login_required
def notifications():

    conn = get_db_connection()

    notification_list = conn.execute("""
        SELECT * FROM notifications
        WHERE user_id = ?
        ORDER BY id DESC
    """, (session["user_id"],)).fetchall()

    unread_count = conn.execute("""
        SELECT COUNT(*) FROM notifications
        WHERE user_id = ? AND is_read = 0
    """, (session["user_id"],)).fetchone()[0]

    conn.close()

    return render_template(
        "notifications.html",
        notifications=notification_list,
        unread_count=unread_count
    )


# ==========================================
# 8. MARK NOTIFICATION AS READ
# ==========================================

@app.route(
    "/mark-notification-read/<int:notification_id>",
    methods=["POST"]
)
@login_required
def mark_notification_read(notification_id):

    conn = get_db_connection()

    conn.execute("""
        UPDATE notifications
        SET is_read = 1
        WHERE id = ? AND user_id = ?
    """, (
        notification_id,
        session["user_id"]
    ))

    conn.commit()
    conn.close()

    return redirect(url_for("notifications"))


# ==========================================
# 9. HOME PAGE
# ==========================================

@app.route("/")
def home():
    return render_template("index.html")


# ==========================================
# 10. USER REGISTRATION
# ==========================================

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        user_type = request.form.get("user_type", "").strip()
        password = request.form.get("password", "")

        allowed_types = ["Donor", "Receiver", "Volunteer"]

        if not all([name, email, phone, password]):
            flash("Please fill in all required fields.", "danger")
            return redirect(url_for("register"))

        if user_type not in allowed_types:
            flash("Invalid account type.", "danger")
            return redirect(url_for("register"))

        if len(password) < 6:
            flash("Password must contain at least 6 characters.", "danger")
            return redirect(url_for("register"))

        hashed_password = generate_password_hash(password)

        conn = get_db_connection()

        try:

            conn.execute("""
                INSERT INTO users
                (name, email, phone, user_type, password)
                VALUES (?, ?, ?, ?, ?)
            """, (
                name,
                email,
                phone,
                user_type,
                hashed_password
            ))

            conn.commit()

            flash(
                "Registration successful. Please login.",
                "success"
            )

        except sqlite3.IntegrityError:

            flash("Email already registered.", "danger")

        finally:
            conn.close()

        return redirect(url_for("login"))

    return render_template("register.html")


# ==========================================
# 11. USER LOGIN
# ==========================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_db_connection()

        user = conn.execute("""
            SELECT * FROM users
            WHERE email = ?
        """, (email,)).fetchone()

        conn.close()

        if user and check_password_hash(user["password"], password):

            session.clear()

            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["user_type"] = user["user_type"]

            flash("Login successful.", "success")

            if user["user_type"] == "Admin":
                return redirect(url_for("admin_dashboard"))

            return redirect(url_for("dashboard"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html")


# ==========================================
# 12. USER DASHBOARD
# ==========================================

@app.route("/dashboard")
@login_required
def dashboard():

    update_expired_donations()

    conn = get_db_connection()

    total = conn.execute("""
        SELECT COUNT(*) FROM donations
    """).fetchone()[0]

    available = conn.execute("""
        SELECT COUNT(*) FROM donations
        WHERE status = 'Available'
    """).fetchone()[0]

    requested = conn.execute("""
        SELECT COUNT(*) FROM donations
        WHERE status = 'Requested'
    """).fetchone()[0]

    approved = conn.execute("""
        SELECT COUNT(*) FROM donations
        WHERE status = 'Approved'
    """).fetchone()[0]

    completed = conn.execute("""
        SELECT COUNT(*) FROM donations
        WHERE status IN ('Completed', 'Collected')
    """).fetchone()[0]

    rejected = conn.execute("""
        SELECT COUNT(*) FROM donations
        WHERE status = 'Rejected'
    """).fetchone()[0]

    expired = conn.execute("""
        SELECT COUNT(*) FROM donations
        WHERE status = 'Expired'
    """).fetchone()[0]

    unread_count = conn.execute("""
        SELECT COUNT(*) FROM notifications
        WHERE user_id = ? AND is_read = 0
    """, (session["user_id"],)).fetchone()[0]

    conn.close()

    stats = {
        "total": total,
        "available": available,
        "requested": requested,
        "approved": approved,
        "completed": completed,
        "rejected": rejected,
        "expired": expired
    }

    return render_template(
        "dashboard.html",
        stats=stats,
        total_donations=total,
        available_donations=available,
        requested_donations=requested,
        approved_donations=approved,
        completed_donations=completed,
        rejected_donations=rejected,
        expired_donations=expired,
        user_name=session.get("user_name", ""),
        user_type=session.get("user_type", ""),
        unread_count=unread_count
    )


# ==========================================
# 13. FOOD DONATION MANAGEMENT
# ==========================================


@app.route("/donations", methods=["GET", "POST"])
@login_required
def donations():

    update_expired_donations()

    # ADD NEW FOOD DONATION
    if request.method == "POST":

        if session.get("user_type") != "Donor":
            flash(
                "Only donors can add food donations.",
                "danger"
            )
            return redirect(url_for("donations"))

        food_name = request.form.get("food_name", "").strip()
        category = request.form.get("category", "").strip()
        quantity = request.form.get("quantity", "").strip()
        prepared_at = request.form.get("prepared_at", "").strip()
        expiry_at = request.form.get("expiry_at", "").strip()
        pickup_address = request.form.get("pickup_address", "").strip()
        description = request.form.get("description", "").strip()

        allowed_categories = [
            "Cooked Food",
            "Vegetables",
            "Fruits",
            "Bakery",
            "Packed Food",
            "Other"
        ]

        if not all([
            food_name,
            category,
            quantity,
            prepared_at,
            expiry_at,
            pickup_address
        ]):
            flash("Please fill in all required fields.", "danger")
            return redirect(url_for("donations"))

        if category not in allowed_categories:
            flash("Invalid food category.", "danger")
            return redirect(url_for("donations"))

        try:
            prepared_date = datetime.strptime(
                prepared_at,
                "%Y-%m-%dT%H:%M"
            )

            expiry_date = datetime.strptime(
                expiry_at,
                "%Y-%m-%dT%H:%M"
            )

            if expiry_date <= datetime.now():
                flash(
                    "Expiry date must be in the future.",
                    "danger"
                )
                return redirect(url_for("donations"))

            if prepared_date > expiry_date:
                flash(
                    "Preparation date cannot be after expiry date.",
                    "danger"
                )
                return redirect(url_for("donations"))

        except ValueError:
            flash("Invalid date or time.", "danger")
            return redirect(url_for("donations"))

        conn = get_db_connection()

        conn.execute("""
            INSERT INTO donations (
                donor_id,
                food_name,
                category,
                quantity,
                prepared_at,
                expiry_at,
                location,
                description,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Available')
        """, (
            session["user_id"],
            food_name,
            category,
            quantity,
            prepared_at,
            expiry_at,
            pickup_address,
            description
        ))

        conn.commit()
        conn.close()

        flash(
            "Food donation added successfully.",
            "success"
        )

        return redirect(url_for("donations"))

    # SEARCH AND FILTER
    search = request.args.get("search", "").strip()
    category = request.args.get("category", "").strip()
    status = request.args.get("status", "").strip()

    query = """
        SELECT donations.*,
               donations.location AS pickup_address,
               users.name AS donor_name
        FROM donations
        JOIN users ON donations.donor_id = users.id
        WHERE 1=1
    """

    params = []

    # Food Name OR Pickup Location OR Description Search
    if search:
        query += """
            AND (
                donations.food_name LIKE ?
                OR donations.location LIKE ?
                OR donations.description LIKE ?
            )
        """

        search_value = f"%{search}%"

        params.extend([
            search_value,
            search_value,
            search_value
        ])

    # CATEGORY FILTER
    allowed_categories = [
        "Cooked Food",
        "Vegetables",
        "Fruits",
        "Bakery",
        "Packed Food",
        "Other"
    ]

    if category in allowed_categories:
        query += " AND donations.category = ?"
        params.append(category)
    else:
        category = ""

    # STATUS FILTER
    allowed_statuses = [
        "Available",
        "Requested",
        "Approved",
        "Rejected",
        "Completed",
        "Collected",
        "Expired"
    ]

    if status in allowed_statuses:
        query += " AND donations.status = ?"
        params.append(status)
    else:
        status = ""

    query += " ORDER BY donations.id DESC"

    conn = get_db_connection()

    food_list = conn.execute(
        query,
        params
    ).fetchall()

    conn.close()

    return render_template(
        "donations.html",
        food_list=food_list,
        search=search,
        selected_category=category,
        selected_status=status
    )


# ==========================================
# 14. RECEIVER REQUEST FOOD
# ==========================================

@app.route("/request-donation/<int:donation_id>")
@login_required
def request_donation(donation_id):

    update_expired_donations()

    if session.get("user_type") != "Receiver":

        flash(
            "Only receivers can request food.",
            "danger"
        )

        return redirect(url_for("donations"))

    conn = get_db_connection()

    donation = conn.execute("""
        SELECT * FROM donations
        WHERE id = ?
    """, (donation_id,)).fetchone()

    if donation is None:

        conn.close()

        flash("Donation not found.", "danger")

        return redirect(url_for("donations"))

    if donation["status"] != "Available":

        conn.close()

        flash(
            "This donation is not available.",
            "warning"
        )

        return redirect(url_for("donations"))

    if donation["donor_id"] == session["user_id"]:

        conn.close()

        flash(
            "You cannot request your own donation.",
            "warning"
        )

        return redirect(url_for("donations"))

    conn.execute("""
        UPDATE donations
        SET status = 'Requested',
            receiver_id = ?
        WHERE id = ?
    """, (
        session["user_id"],
        donation_id
    ))

    conn.commit()
    conn.close()

    # Notify Donor
    create_notification(
        donation["donor_id"],
        f"{session['user_name']} requested your food donation: "
        f"{donation['food_name']}"
    )

    flash(
        "Food donation requested successfully.",
        "success"
    )

    return redirect(url_for("donations"))


# ==========================================
# 15. RECEIVER COLLECT FOOD
# ==========================================

@app.route(
    "/collect_donation/<int:donation_id>",
    methods=["POST"]
)
@login_required
def collect_donation(donation_id):

    update_expired_donations()

    if session.get("user_type") != "Receiver":

        flash(
            "Only receivers can collect food.",
            "danger"
        )

        return redirect(url_for("my_donations"))

    conn = get_db_connection()

    donation = conn.execute("""
        SELECT * FROM donations
        WHERE id = ?
        AND receiver_id = ?
        AND status = 'Approved'
    """, (
        donation_id,
        session["user_id"]
    )).fetchone()

    if donation is None:

        conn.close()

        flash(
            "Approved donation not found.",
            "warning"
        )

        return redirect(url_for("my_donations"))

    conn.execute("""
        UPDATE donations
        SET status = 'Collected'
        WHERE id = ?
    """, (donation_id,))

    conn.commit()
    conn.close()

    # Notify Donor
    create_notification(
        donation["donor_id"],
        f"Your food donation {donation['food_name']} has been collected."
    )

    flash(
        "Food collected successfully!",
        "success"
    )

    return redirect(url_for("my_donations"))


# ==========================================
# 16. ADMIN DASHBOARD
# ==========================================



@app.route("/admin")
@admin_required
def admin_dashboard():

    update_expired_donations()

    conn = get_db_connection()

    users = conn.execute("""
        SELECT *
        FROM users
        ORDER BY id DESC
    """).fetchall()

    donations_list = conn.execute("""
        SELECT
            d.*,
            d.location AS pickup_address,
            donor.name AS donor_name,
            donor.location AS donor_location,
            receiver.name AS receiver_name,
            receiver.location AS receiver_location
        FROM donations AS d

        JOIN users AS donor
            ON d.donor_id = donor.id

        LEFT JOIN users AS receiver
            ON d.receiver_id = receiver.id

        ORDER BY d.id DESC
    """).fetchall()

    conn.close()

    return render_template(
        "admin.html",
        users=users,
        donations=donations_list,
        donation_list=donations_list
    )

@app.route("/admin/reports")
@admin_required
def admin_reports():

    update_expired_donations()

    conn = get_db_connection()

    # Donation status summary
    stats = conn.execute("""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status = 'Available' THEN 1 ELSE 0 END) AS available,
            SUM(CASE WHEN status = 'Requested' THEN 1 ELSE 0 END) AS requested,
            SUM(CASE WHEN status = 'Approved' THEN 1 ELSE 0 END) AS approved,
            SUM(CASE WHEN status = 'Collected' THEN 1 ELSE 0 END) AS collected,
            SUM(CASE WHEN status = 'Rejected' THEN 1 ELSE 0 END) AS rejected,
            SUM(CASE WHEN status = 'Expired' THEN 1 ELSE 0 END) AS expired
        FROM donations
    """).fetchone()

    # Donor and Receiver summary
    user_stats = conn.execute("""
        SELECT
            COUNT(*) AS total_users,
            SUM(CASE WHEN user_type = 'Donor' THEN 1 ELSE 0 END) AS donors,
            SUM(CASE WHEN user_type = 'Receiver' THEN 1 ELSE 0 END) AS receivers
        FROM users
    """).fetchone()

    # Recent donation details
    donations_list = conn.execute("""
        SELECT
            d.*,
            d.location AS pickup_address,
            donor.name AS donor_name,
            receiver.name AS receiver_name
        FROM donations AS d
        JOIN users AS donor
            ON d.donor_id = donor.id
        LEFT JOIN users AS receiver
            ON d.receiver_id = receiver.id
        ORDER BY d.id DESC
    """).fetchall()

    conn.close()

    return render_template(
        "reports.html",
        stats=stats,
        user_stats=user_stats,
        donations=donations_list
    )

@app.route("/admin/reports/download")
@admin_required
def download_admin_report():

    conn = get_db_connection()

    donations = conn.execute("""
        SELECT
            d.id,
            d.food_name,
            d.category,
            d.quantity,
            donor.name AS donor_name,
            receiver.name AS receiver_name,
            d.location,
            d.status,
            d.prepared_at,
            d.expiry_at,
            d.description
        FROM donations AS d
        JOIN users AS donor
            ON d.donor_id = donor.id
        LEFT JOIN users AS receiver
            ON d.receiver_id = receiver.id
        ORDER BY d.id DESC
    """).fetchall()

    conn.close()

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "FoodShare Report"

    headers = [
        "Donation ID",
        "Food Name",
        "Category",
        "Quantity",
        "Donor",
        "Receiver",
        "Pickup Location",
        "Status",
        "Prepared At",
        "Expiry At",
        "Description"
    ]

    sheet.append(headers)

    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill(
            start_color="198754",
            end_color="198754",
            fill_type="solid"
        )
        cell.alignment = Alignment(horizontal="center")

    for food in donations:
        sheet.append([
            food["id"],
            food["food_name"],
            food["category"],
            food["quantity"],
            food["donor_name"],
            food["receiver_name"] or "Not Assigned",
            food["location"],
            food["status"],
            food["prepared_at"],
            food["expiry_at"],
            food["description"] or ""
        ])

    # Adjust column widths
    for column in sheet.columns:
        max_length = 0
        column_letter = column[0].column_letter

        for cell in column:
            if cell.value is not None:
                max_length = max(
                    max_length,
                    len(str(cell.value))
                )

        sheet.column_dimensions[column_letter].width = min(
            max_length + 4, 35
        )

    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions

    output = BytesIO()
    workbook.save(output)
    output.seek(0)

    return send_file(
        output,
        as_attachment=True,
        download_name="FoodShare_Report.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

@app.route("/admin/reports/download-pdf")
@admin_required
def download_admin_report_pdf():

    conn = get_db_connection()

    donations = conn.execute("""
        SELECT
            d.id,
            d.food_name,
            d.category,
            d.quantity,
            donor.name AS donor_name,
            receiver.name AS receiver_name,
            d.location,
            d.status
        FROM donations AS d
        JOIN users AS donor
            ON d.donor_id = donor.id
        LEFT JOIN users AS receiver
            ON d.receiver_id = receiver.id
        ORDER BY d.id DESC
    """).fetchall()

    conn.close()

    buffer = BytesIO()

    document = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        rightMargin=25,
        leftMargin=25,
        topMargin=25,
        bottomMargin=25
    )

    styles = getSampleStyleSheet()

    elements = []

    elements.append(
        Paragraph(
            "FoodShare - Admin Donation Report",
            styles["Title"]
        )
    )

    elements.append(Spacer(1, 15))

    data = [[
        "ID",
        "Food Name",
        "Category",
        "Quantity",
        "Donor",
        "Receiver",
        "Location",
        "Status"
    ]]

    for food in donations:
        data.append([
            str(food["id"]),
            str(food["food_name"]),
            str(food["category"]),
            str(food["quantity"]),
            str(food["donor_name"]),
            str(food["receiver_name"] or "Not Assigned"),
            str(food["location"] or "Not Available"),
            str(food["status"])
        ])

    table = Table(
        data,
        repeatRows=1,
        colWidths=[35, 90, 85, 60, 75, 75, 85, 65]
    )

    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#198754")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
            colors.white,
            colors.HexColor("#EAF7EF")
        ]),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7)
    ]))

    elements.append(table)

    document.build(elements)

    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="FoodShare_Report.pdf",
        mimetype="application/pdf"
    )




# ==========================================
# 17. ADMIN APPROVE / REJECT / COMPLETE
# ==========================================

@app.route(
    "/admin/update-donation/<int:donation_id>",
    methods=["GET", "POST"]
)
@admin_required
def admin_update_donation(donation_id):

    if request.method == "POST":

        status = request.form.get("status", "").strip()

        allowed_statuses = [
            "Approved",
            "Rejected",
            "Completed"
        ]

        if status not in allowed_statuses:

            flash("Invalid donation status.", "danger")

            return redirect(url_for("admin_dashboard"))

        conn = get_db_connection()

        donation = conn.execute("""
            SELECT * FROM donations
            WHERE id = ?
        """, (donation_id,)).fetchone()

        if donation is None:

            conn.close()

            flash("Donation not found.", "danger")

            return redirect(url_for("admin_dashboard"))

        if status in ["Approved", "Rejected"]:

            if donation["status"] != "Requested":

                conn.close()

                flash(
                    "Only requested donations can be approved or rejected.",
                    "warning"
                )

                return redirect(url_for("admin_dashboard"))

        if status == "Completed":

            if donation["status"] != "Collected":

                conn.close()

                flash(
                    "Only collected donations can be completed.",
                    "warning"
                )

                return redirect(url_for("admin_dashboard"))

        conn.execute("""
            UPDATE donations
            SET status = ?
            WHERE id = ?
        """, (
            status,
            donation_id
        ))

        conn.commit()
        conn.close()

        # Notify Receiver
        if (
            donation["receiver_id"]
            and status in ["Approved", "Rejected"]
        ):

            create_notification(
                donation["receiver_id"],
                f"Your food request for {donation['food_name']} "
                f"has been {status}."
            )

        flash(
            "Donation status updated successfully.",
            "success"
        )

        return redirect(url_for("admin_dashboard"))

    return redirect(url_for("admin_dashboard"))


# ==========================================
# 18. USER PROFILE
# ==========================================


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():

    conn = get_db_connection()

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        location = request.form.get("location", "").strip()

        if not name or not phone:

            conn.close()

            flash(
                "Name and phone are required.",
                "danger"
            )

            return redirect(url_for("profile"))

        conn.execute("""
            UPDATE users
            SET name = ?, phone = ?, location = ?
            WHERE id = ?
        """, (
            name,
            phone,
            location,
            session["user_id"]
        ))

        conn.commit()

        session["user_name"] = name

        flash(
            "Profile updated successfully.",
            "success"
        )

    user = conn.execute("""
        SELECT * FROM users
        WHERE id = ?
    """, (session["user_id"],)).fetchone()

    conn.close()

    return render_template(
        "profile.html",
        user=user
    )



# ==========================================
# 19. MY DONATIONS
# ==========================================

@app.route("/my-donations")
@login_required
def my_donations():

    update_expired_donations()

    conn = get_db_connection()

    donation_history = conn.execute("""
        SELECT donations.*,
               donations.location AS pickup_address,
               donor.name AS donor_name,
               receiver.name AS receiver_name
        FROM donations
        JOIN users AS donor
            ON donations.donor_id = donor.id
        LEFT JOIN users AS receiver
            ON donations.receiver_id = receiver.id
        WHERE donations.donor_id = ?
           OR donations.receiver_id = ?
        ORDER BY donations.id DESC
    """, (
        session["user_id"],
        session["user_id"]
    )).fetchall()

    conn.close()

    return render_template(
        "my_donations.html",
        my_donations=donation_history,
        donations=donation_history
    )


# ==========================================
# 20. LOGOUT
# ==========================================

@app.route("/logout")
def logout():

    session.clear()

    flash(
        "You have logged out successfully.",
        "success"
    )

    return redirect(url_for("login"))


# ==========================================
# 21. RUN APPLICATION
# ==========================================

if __name__ == "__main__":

    create_database()

    app.run(debug=True)
