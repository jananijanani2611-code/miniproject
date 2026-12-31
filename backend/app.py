from flask import Flask, render_template, request, redirect, url_for, session, abort, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import hashlib
import os

from db_ext import db
from models import User, SOS, AIReport, RiskZone

app = Flask(__name__, template_folder="../frontend/templates", static_folder="../frontend/static")
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-fallback-key-do-not-use-in-prod")

# Use an absolute path so the DB location doesn't depend on the working
# directory the app happens to be started from, and allow overriding via
# DATABASE_URL for production (e.g. a managed Postgres instance).
basedir = os.path.abspath(os.path.dirname(__file__))
default_sqlite_path = "sqlite:///" + os.path.join(basedir, "instance", "database.db")
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", default_sqlite_path)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)

with app.app_context():
    db.create_all()


# ================ AI RISK CALCULATION ================
def calculate_risk(minutes_lost):
    """AI-based risk assessment"""
    if minutes_lost > 30:
        return "RED", "🔴 CRITICAL: Tourist in very dangerous zone. Immediate rescue needed!"
    elif minutes_lost > 10:
        return "YELLOW", "🟡 WARNING: Tourist in risky area. Monitor closely and prepare response."
    else:
        return "GREEN", "🟢 SAFE: Tourist location tracked. No immediate danger."


# ================ BLOCKCHAIN HASH GENERATION ================
def generate_hash(data):
    """Generate SHA-256 hash for blockchain integrity"""
    return hashlib.sha256(data.encode()).hexdigest()


# ================ HOME PAGE ================
@app.route("/")
def home():
    return render_template("home.html")


# ================ ABOUT PAGE ================
@app.route("/about")
def about():
    return render_template("about.html")


# ================ AI RISK INFO PAGE ================
@app.route("/risk")
def risk_info():
    return render_template("risk.html")


# ================ GUIDELINES PAGE ================
@app.route("/guidelines")
def guidelines():
    return render_template("guidelines.html")


# ================ USER REGISTRATION ================
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"]
        email = request.form["email"]
        password = generate_password_hash(request.form["password"])

        # Check if user already exists
        existing_user = User.query.filter_by(email=email).first()
        if existing_user:
            return "Email already registered. Please login."

        # AUTO-GENERATE USERNAME
        username = email.split("@")[0]

        # CREATE USER OBJECT
        user = User(
            name=name,
            username=username,
            email=email,
            password=password,
            role="tourist"
        )

        db.session.add(user)
        db.session.commit()

        return redirect(url_for("login"))

    return render_template("register.html")


# ================ USER LOGIN ================
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        print("LOGIN EMAIL:", email)
        print("PASSWORD RECEIVED:", bool(password))

        user = User.query.filter_by(email=email).first()

        if not user:
            print("LOGIN ERROR: USER NOT FOUND")
            return "Invalid email or password. Please try again."

        print("USER FOUND:", user.email)
        print("USER ROLE:", user.role)
        print("PASSWORD HASH EXISTS:", bool(user.password))

        password_matches = check_password_hash(user.password, password)
        print("PASSWORD MATCH:", password_matches)

        if password_matches:
            if user.role == "admin":
                return "Admin users must use /admin/login"

            session.clear()
            session["user"] = user.email
            session["role"] = user.role

            print("LOGIN SUCCESS")
            return redirect(url_for("dashboard"))

        print("LOGIN ERROR: WRONG PASSWORD")
        return "Invalid email or password. Please try again."

    return render_template("login.html")


# ================ TOURIST DASHBOARD ================
@app.route("/dashboard")
def dashboard():
    if "user" not in session:
        return redirect(url_for("login"))
    
    if session.get("role") == "admin":
        return redirect(url_for("admin_sos"))
    
    return render_template("dashboard.html")


# ================ SOS PAGE (For Tourists) ================
@app.route("/sos")
def sos_page():
    if "user" not in session:
        return redirect(url_for("login"))
    return render_template("sos.html")
# ================ PUBLIC MAP PAGE (No Login Required) ================
@app.route("/map")
def map_page():
    return render_template("map.html")

# ================ SOS API (Website + IoT Device) ================
@app.route("/api/sos", methods=["POST"])
def sos_api():
    try:
        # Get JSON data safely
        data = request.get_json()

        email = data.get("email") or session.get("user")
        lat = data.get("lat")
        lon = data.get("lon")
        minutes_lost = data.get("minutes_lost", 0)

        # Validate data
        if not email or lat is None or lon is None:
            return jsonify({"error": "Invalid SOS data"}), 400

        # Calculate AI risk
        risk, message = calculate_risk(minutes_lost)

        # Generate blockchain hash
        timestamp = datetime.utcnow()
        raw_data = f"{email}|{lat}|{lon}|{timestamp}|{minutes_lost}"
        block_hash = generate_hash(raw_data)

        # Save SOS to database
        sos = SOS(
            user_email=email,
            latitude=float(lat),
            longitude=float(lon),
            risk_level=risk,
            message=message,
            block_hash=block_hash
        )

        db.session.add(sos)
        db.session.commit()

        # Generate AI report
        user = User.query.filter_by(email=email).first()

        if user:
            ai_report = AIReport(
                user_id=user.id,
                location=f"Lat: {lat}, Lon: {lon}",
                risk_level="High" if risk == "RED" else ("Medium" if risk == "YELLOW" else "Low"),
                risk_score=0.95 if risk == "RED" else (0.65 if risk == "YELLOW" else 0.25)
            )

            db.session.add(ai_report)
            db.session.commit()

        return jsonify({
            "status": "SOS_RECEIVED",
            "risk": risk,
            "message": message,
            "sos_id": sos.id,
            "timestamp": timestamp.isoformat()
        })

    except Exception as e:
        print("SOS ERROR:", e)
        return jsonify({"error": str(e)}), 500


# ================ MAP DATA API ================
@app.route("/api/map-data")
def map_data():

    sos_list = SOS.query.order_by(SOS.timestamp.desc()).limit(100).all()

    return jsonify([
        {
            "id": s.id,
            "lat": s.latitude,
            "lng": s.longitude,
            "risk": s.risk_level,
            "email": s.user_email,
            "time": s.timestamp.strftime("%Y-%m-%d %H:%M:%S")
        }
        for s in sos_list
    ])

# ================ ADMIN LOGIN ================
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        print("ADMIN EMAIL ENTERED:", email)
        print("ADMIN PASSWORD RECEIVED:", bool(password))

        admin = User.query.filter_by(
            email=email,
            role="admin"
        ).first()

        if not admin:
            print("ADMIN ERROR: EMAIL NOT FOUND OR ROLE IS NOT ADMIN")
            return "Invalid admin credentials. Access denied."

        print("ADMIN FOUND:", admin.email)
        print("ADMIN ROLE:", admin.role)
        print("PASSWORD HASH EXISTS:", bool(admin.password))

        password_matches = check_password_hash(admin.password, password)
        print("ADMIN PASSWORD MATCH:", password_matches)

        if password_matches:
            session.clear()
            session["user"] = admin.email
            session["role"] = "admin"

            print("ADMIN LOGIN SUCCESS")
            return redirect(url_for("admin_sos"))

        print("ADMIN ERROR: WRONG PASSWORD")
        return "Invalid admin credentials. Access denied."

    return render_template("admin_login.html")

# ================ ADMIN SOS DASHBOARD ================
@app.route("/admin/sos")
def admin_sos():
    """Admin dashboard - Tourists CANNOT access this"""
    if session.get("role") != "admin":
        abort(403)

    sos_list = SOS.query.order_by(SOS.timestamp.desc()).all()
    return render_template("admin_sos.html", sos_list=sos_list)


# ================ ADMIN AI REPORTS ================
@app.route("/admin/ai-reports")
def admin_ai_reports():
    if session.get("role") != "admin":
        abort(403)

    reports = AIReport.query.order_by(AIReport.created_at.desc()).all()
    return render_template("admin_ai_reports.html", reports=reports)


# ================ LOGOUT ================
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


# ================ ERROR HANDLERS ================
@app.errorhandler(403)
def forbidden(e):
    return """
    <h1>403 - Access Forbidden</h1>
    <p>You don't have permission to access this page.</p>
    <p>Tourists cannot access admin areas.</p>
    <p><a href="/">← Back to Home</a></p>
    """, 403


# ================ UTILITY: Create Admin Account ================
# Gated behind ADMIN_SETUP_KEY so the admin email/password are never
# exposed publicly. Set ADMIN_SETUP_KEY and ADMIN_SETUP_PASSWORD as
# environment variables on your host, then visit this route once with
# ?key=<ADMIN_SETUP_KEY>. If ADMIN_SETUP_KEY isn't set, this route is
# disabled entirely.
@app.route("/create-admin-secret")
def create_admin():
    """One-time route to create the admin account. Disabled unless
    ADMIN_SETUP_KEY is configured on the server."""
    setup_key = os.environ.get("ADMIN_SETUP_KEY")
    if not setup_key or request.args.get("key") != setup_key:
        abort(404)

    admin_email = os.environ.get("ADMIN_EMAIL", "admin@gmail.com")
    admin_password = os.environ.get("ADMIN_SETUP_PASSWORD")
    if not admin_password:
        return "Set ADMIN_SETUP_PASSWORD on the server before using this route.", 500

    existing_admin = User.query.filter_by(email=admin_email).first()
    if existing_admin:
        return f"✅ Admin already exists for {admin_email}."

    admin = User(
        name="Admin",
        username="admin",
        email=admin_email,
        password=generate_password_hash(admin_password),
        role="admin"
    )

    db.session.add(admin)
    db.session.commit()

    return f"✅ Admin created for {admin_email}."

@app.route("/fix-admin-email")
def fix_admin_email():
    users = User.query.all()

    if not users:
        return "No users found in the database."

    output = []

    for user in users:
        output.append(
            f"ID={user.id}, email={user.email}, role={user.role}"
        )

    admin = User.query.filter_by(role="admin").first()

    if admin:
        old_email = admin.email
        admin.email = "admin@gmail.com"
        db.session.commit()

        return (
            f"Changed admin email from {old_email} to admin@gmail.com<br><br>"
            + "<br>".join(output)
        )

    return (
        "No user has role='admin'. Current users:<br>"
        + "<br>".join(output)
    )

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)