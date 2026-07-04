import os
from datetime import datetime, date, timedelta
from functools import wraps

from flask import Flask, render_template, redirect, url_for, request, flash, send_file, jsonify
from flask_login import (LoginManager, login_user, logout_user, login_required,
                          current_user, UserMixin)
from flask_socketio import SocketIO
from sqlalchemy import func

from models import db, User, Token, Prescription, DoctorStatus, Notification
from utils import (next_token_number, get_today_queue, get_active_queue, queue_position,
                    patients_before, predict_wait_minutes, update_avg_consult_time,
                    push_notification, generate_prescription_pdf, get_or_create_doctor_status,
                    today_bounds)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-this-secret-key-in-production"
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{os.path.join(BASE_DIR, 'instance', 'clinic.db')}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["PRESCRIPTION_DIR"] = os.path.join(BASE_DIR, "prescriptions")

db.init_app(app)
socketio = SocketIO(app, cors_allowed_origins="*")

login_manager = LoginManager(app)
login_manager.login_view = "login"


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# ── RBAC ──────────────────────────────────────────────────────────────────
def role_required(*roles):
    def decorator(f):
        @wraps(f)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user.role not in roles:
                flash("You don't have permission to access that page.", "danger")
                return redirect(url_for("dashboard"))
            return f(*args, **kwargs)
        return wrapped
    return decorator


# ── BROADCAST: push updates for ALL doctors' queues ───────────────────────
def broadcast_queue_update():
    """Push full today's queue grouped by doctor to all clients."""
    queue = get_today_queue()          # no doctor_id = all tokens today
    data = [{
        "id": t.id,
        "token_number": t.token_number,
        "doctor_id": t.doctor_id,
        "name": t.patient_name or (t.patient.name if t.patient else "Patient"),
        "status": t.status,
        "is_emergency": t.is_emergency,
    } for t in queue]
    socketio.emit("queue_update", {"queue": data})


# ===================== AUTH =====================

@app.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name     = request.form["name"].strip()
        email    = request.form["email"].strip().lower()
        phone    = request.form.get("phone", "").strip()
        password = request.form["password"]
        role     = "patient"

        if User.query.filter_by(email=email).first():
            flash("An account with that email already exists.", "danger")
            return redirect(url_for("register"))

        user = User(name=name, email=email, phone=phone, role=role)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash("Registration successful! Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    role = request.args.get("role", "patient")

    valid_roles = ["patient", "doctor", "receptionist", "pharmacy", "admin"]
    if role not in valid_roles:
        role = "patient"

    if request.method == "POST":
        role = request.form.get("role", role)

        email = request.form["email"].strip().lower()
        password = request.form["password"]

        user = User.query.filter_by(email=email).first()

        if user and user.check_password(password):
            if user.role != role:
                flash(
                    f"This account is registered as {user.role}, not {role}. Please choose the correct role.",
                    "danger"
                )
                return redirect(url_for("login", role=role))

            login_user(user)
            flash(f"Welcome back, {user.name}!", "success")
            return redirect(url_for("dashboard"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html", role=role)



@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


# ===================== DASHBOARD ROUTER =====================

@app.route("/dashboard")
@login_required
def dashboard():
    role_map = {
        "patient":      "patient_dashboard",
        "receptionist": "receptionist_dashboard",
        "doctor":       "doctor_dashboard",
        "pharmacy":     "pharmacy_dashboard",
        "admin":        "admin_dashboard",
    }
    return redirect(url_for(role_map.get(current_user.role, "login")))


# ===================== PATIENT MODULE =====================

@app.route("/patient")
@role_required("patient")
def patient_dashboard():
    start, end = today_bounds()
    active_token = (Token.query
                     .filter(Token.patient_id == current_user.id,
                             Token.created_at.between(start, end))
                     .filter(Token.status.in_(["waiting", "serving"]))
                     .first())
    history = (Token.query.filter_by(patient_id=current_user.id)
               .filter(Token.status == "completed")
               .order_by(Token.completed_at.desc()).limit(10).all())
    wait_minutes  = predict_wait_minutes(active_token) if active_token else None
    pos           = queue_position(active_token) if active_token else None
    before_count  = patients_before(active_token) if active_token else None
    notifications = (Notification.query.filter_by(user_id=current_user.id)
                      .order_by(Notification.created_at.desc()).limit(5).all())
    return render_template("patient_dashboard.html",
                           token=active_token, wait_minutes=wait_minutes,
                           position=pos, before_count=before_count,
                           history=history, notifications=notifications,
                           now=datetime.now())


@app.route("/patient/book", methods=["GET", "POST"])
@role_required("patient")
def book_token():
    start, end = today_bounds()
    existing = (Token.query
                .filter(Token.patient_id == current_user.id,
                        Token.created_at.between(start, end))
                .filter(Token.status.in_(["waiting", "serving"])).first())
    if existing:
        flash("You already have an active token today.", "warning")
        return redirect(url_for("patient_dashboard"))

    # fetch all doctors for the dropdown
    doctors = User.query.filter_by(role="doctor").order_by(User.name).all()

    if request.method == "POST":
        symptom   = request.form.get("symptom", "").strip()
        doctor_id = request.form.get("doctor_id", type=int)

        if not doctor_id:
            flash("Please select a doctor.", "danger")
            return render_template("book_token.html", doctors=doctors)

        doctor = User.query.get(doctor_id)
        if not doctor or doctor.role != "doctor":
            flash("Invalid doctor selected.", "danger")
            return render_template("book_token.html", doctors=doctors)

        token_num = next_token_number(doctor_id)   # ← per-doctor numbering

        token = Token(
            token_number = token_num,
            patient_id   = current_user.id,
            doctor_id    = doctor_id,              # ← assigned doctor
            patient_name = current_user.name,
            symptom      = symptom,
            status       = "waiting",
        )
        db.session.add(token)
        db.session.commit()
        push_notification(current_user.id,
            f"Token #{token_num} booked with {doctor.name}.")
        broadcast_queue_update()
        flash(f"Token #{token_num} booked with {doctor.name}!", "success")
        return redirect(url_for("patient_dashboard"))

    return render_template("book_token.html", doctors=doctors)


@app.route("/patient/prescription/<int:token_id>/download")
@role_required("patient")
def download_prescription(token_id):
    token = Token.query.get_or_404(token_id)
    if token.patient_id != current_user.id:
        flash("Not authorized.", "danger")
        return redirect(url_for("patient_dashboard"))
    presc = Prescription.query.filter_by(token_id=token.id).first()
    if not presc or not presc.pdf_path or not os.path.exists(presc.pdf_path):
        flash("No prescription PDF found.", "warning")
        return redirect(url_for("patient_dashboard"))
    return send_file(presc.pdf_path, as_attachment=True)


# ===================== LIVE QUEUE =====================

@app.route("/queue/live")
@login_required
def live_queue():
    doctors = User.query.filter_by(role="doctor").order_by(User.name).all()
    return render_template("live_queue.html", doctors=doctors)


@app.route("/api/queue")
@login_required
def api_queue():
    # optional ?doctor_id=X filter
    doctor_id = request.args.get("doctor_id", type=int)
    queue = get_today_queue(doctor_id)
    data = [{
        "id":           t.id,
        "token_number": t.token_number,
        "doctor_id":    t.doctor_id,
        "doctor_name":  (t.doctor.name if t.doctor else "Unassigned"),
        "name":         t.patient_name or (t.patient.name if t.patient else "Patient"),
        "status":       t.status,
        "is_emergency": t.is_emergency,
        "symptom":      t.symptom,
    } for t in queue]
    return jsonify(data)


# ===================== RECEPTIONIST MODULE =====================

@app.route("/receptionist")
@role_required("receptionist", "admin")
def receptionist_dashboard():
    queue   = get_today_queue()          # all doctors' queues visible to receptionist
    patients = User.query.filter_by(role="patient").order_by(User.name).all()
    doctors  = User.query.filter_by(role="doctor").all()
    return render_template("receptionist_dashboard.html",
                           queue=queue, patients=patients, doctors=doctors)

@app.route("/receptionist/walkin", methods=["POST"])
@role_required("receptionist", "admin")
def add_walkin():
    name = request.form["name"].strip()
    symptom = request.form.get("symptom", "").strip()
    is_emergency = bool(request.form.get("is_emergency"))
    doctor_id = request.form.get("doctor_id", type=int)

    if not doctor_id:
        flash("Please select a doctor for the walk-in patient.", "danger")
        return redirect(url_for("receptionist_dashboard"))

    token_num = next_token_number(doctor_id)

    token = Token(
        token_number=token_num,
        patient_id=current_user.id,
        doctor_id=doctor_id,
        patient_name=name,
        symptom=symptom,
        is_emergency=is_emergency,
        is_walkin=True,
        status="waiting",
    )

    db.session.add(token)
    db.session.commit()

    broadcast_queue_update()

    if is_emergency:
        socketio.emit("emergency_alert", {
            "token_number": token.token_number,
            "name": token.patient_name
        })

    doctor = User.query.get(doctor_id)

    if is_emergency:
        flash(f"Emergency walk-in token #{token_num} created for {name} → {doctor.name if doctor else ''}.", "danger")
    else:
        flash(f"Walk-in token #{token_num} created for {name} → {doctor.name if doctor else ''}.", "success")

    return redirect(url_for("receptionist_dashboard"))


@app.route("/receptionist/skip/<int:token_id>")
@role_required("receptionist", "admin", "doctor")
def skip_token(token_id):
    token = Token.query.get_or_404(token_id)
    token.status = "skipped"
    db.session.commit()
    broadcast_queue_update()
    flash(f"Token #{token.token_number} skipped.", "info")
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/receptionist/doctor-delay", methods=["POST"])
@role_required("receptionist", "admin")
def set_doctor_delay():
    doctor_id = int(request.form["doctor_id"])
    minutes   = int(request.form["minutes"])
    ds = get_or_create_doctor_status(doctor_id)
    ds.delay_minutes = minutes
    db.session.commit()

    # notify only that doctor's waiting patients
    for t in get_active_queue(doctor_id):
        if t.patient_id:
            push_notification(t.patient_id,
                f"Doctor delay updated: +{minutes} min. Sorry for the wait!")
    socketio.emit("doctor_delay", {"doctor_id": doctor_id, "minutes": minutes})
    flash("Doctor delay updated and patients notified.", "success")
    return redirect(url_for("receptionist_dashboard"))


@app.route("/receptionist/doctor-arrived", methods=["POST"])
@role_required("receptionist", "admin")
def doctor_arrived():
    doctor_id   = int(request.form["doctor_id"])
    doctor      = User.query.get(doctor_id)
    doctor_name = doctor.name if doctor else "The doctor"
    ds = get_or_create_doctor_status(doctor_id)
    ds.delay_minutes = 0
    db.session.commit()

    for t in get_active_queue(doctor_id):
        if t.patient_id:
            push_notification(t.patient_id,
                f"Dr. {doctor_name} has arrived and is now seeing patients. Please be ready.")
    socketio.emit("doctor_arrived", {"doctor_name": doctor_name})
    flash(f"Dr. {doctor_name} marked as arrived. Patients notified.", "success")
    return redirect(url_for("receptionist_dashboard"))


@app.route("/receptionist/doctor-unavailable", methods=["POST"])
@role_required("receptionist", "admin")
def doctor_unavailable():
    doctor_id = int(request.form["doctor_id"])
    reason = request.form.get("reason", "").strip()

    doctor = User.query.get_or_404(doctor_id)

    message = reason or "The doctor had to leave early due to an emergency situation."

    for t in get_active_queue(doctor_id):
        if t.patient_id:
            push_notification(
                t.patient_id,
                f"Dr. {doctor.name} is currently unavailable. Reason: {message}"
            )

    socketio.emit(
        "doctor_unavailable",
        {
            "doctor_name": doctor.name,
            "message": message
        }
    )

    flash(
        f"Patients waiting for Dr. {doctor.name} have been informed.",
        "warning"
    )

    return redirect(url_for("receptionist_dashboard"))



# ===================== DOCTOR MODULE =====================

@app.route("/doctor")
@role_required("doctor")
def doctor_dashboard():
    """Doctor sees ONLY their own queue."""
    queue   = get_active_queue(current_user.id)
    serving = next((t for t in queue if t.status == "serving"), None)
    ds      = get_or_create_doctor_status(current_user.id)
    return render_template("doctor_dashboard.html",
                           queue=queue, serving=serving, doctor_status=ds)


@app.route("/doctor/call-next")
@role_required("doctor")
def call_next():
    """Call next patient from THIS doctor's own queue only."""
    queue = get_active_queue(current_user.id)
    waiting = [t for t in queue if t.status == "waiting"]
    if not waiting:
        flash("No patients waiting in your queue.", "info")
        return redirect(url_for("doctor_dashboard"))

    next_token = waiting[0]
    next_token.status    = "serving"
    next_token.called_at = datetime.now()
    db.session.commit()

    if next_token.patient_id:
        push_notification(next_token.patient_id,
            f"It's your turn! Token #{next_token.token_number}, please proceed to the doctor.")
    broadcast_queue_update()
    socketio.emit("now_serving", {
        "token_number": next_token.token_number,
        "doctor_id":    current_user.id
    })
    return redirect(url_for("consultation", token_id=next_token.id))

@app.route("/doctor/consultation/<int:token_id>", methods=["GET", "POST"])
@role_required("doctor")
def consultation(token_id):
    token = Token.query.get_or_404(token_id)

    # Privacy/security: doctor can access only their own assigned patient
    if token.doctor_id != current_user.id:
        flash("You are not allowed to access another doctor's patient consultation.", "danger")
        return redirect(url_for("doctor_dashboard"))

    # Patient previous history
    history = []
    if token.patient_id:
        history = (
            Token.query
            .filter(
                Token.patient_id == token.patient_id,
                Token.status == "completed",
                Token.id != token.id
            )
            .order_by(Token.completed_at.desc())
            .limit(5)
            .all()
        )

    if request.method == "POST":
        diagnosis = request.form.get("diagnosis", "").strip()
        medicines = request.form.get("medicines", "").strip()
        notes = request.form.get("notes", "").strip()

        presc = Prescription.query.filter_by(token_id=token.id).first()
        if not presc:
            presc = Prescription(token_id=token.id)

        presc.doctor_id = current_user.id
        presc.diagnosis = diagnosis
        presc.medicines = medicines
        presc.notes = notes

        patient_name = token.patient_name or (token.patient.name if token.patient else "Patient")

        pdf_filename = f"prescription_{token.id}_{int(datetime.now().timestamp())}.pdf"
        pdf_path = os.path.join(app.config["PRESCRIPTION_DIR"], pdf_filename)

        generate_prescription_pdf(
            patient_name,
            current_user.name,
            diagnosis,
            medicines,
            notes,
            pdf_path
        )

        presc.pdf_path = pdf_path
        db.session.add(presc)

        token.status = "completed"
        token.completed_at = datetime.now()

        if token.called_at:
            minutes_taken = max(
                (token.completed_at - token.called_at).total_seconds() / 60.0,
                1
            )
            update_avg_consult_time(current_user.id, minutes_taken)

        db.session.commit()

        if token.patient_id:
            push_notification(
                token.patient_id,
                "Your prescription is ready. It has been sent to the pharmacy."
            )

        broadcast_queue_update()
        socketio.emit("prescription_ready", {"token_number": token.token_number})

        flash(f"Consultation for Token #{token.token_number} completed.", "success")
        return redirect(url_for("doctor_dashboard"))

    return render_template(
        "consultation.html",
        token=token,
        history=history
    )


# ===================== PHARMACY MODULE =====================

@app.route("/pharmacy")
@role_required("pharmacy", "admin")
def pharmacy_dashboard():
    start, end = today_bounds()
    prescriptions = (Prescription.query.join(Token)
                      .filter(Token.created_at.between(start, end))
                      .order_by(Prescription.created_at.desc()).all())
    return render_template("pharmacy_dashboard.html", prescriptions=prescriptions)


@app.route("/pharmacy/status/<int:presc_id>/<status>")
@role_required("pharmacy", "admin")
def update_pharmacy_status(presc_id, status):
    if status not in ("preparing", "ready", "dispensed"):
        flash("Invalid status.", "danger")
        return redirect(url_for("pharmacy_dashboard"))
    presc = Prescription.query.get_or_404(presc_id)
    presc.pharmacy_status = status
    db.session.commit()
    if presc.token and presc.token.patient_id:
        msgs = {
            "preparing": "Your medicines are being prepared.",
            "ready":     "Your medicines are ready for pickup!",
            "dispensed": "Your medicines have been dispensed. Get well soon!",
        }
        push_notification(presc.token.patient_id, msgs[status])
    socketio.emit("pharmacy_status", {"presc_id": presc.id, "status": status})
    flash("Status updated.", "success")
    return redirect(url_for("pharmacy_dashboard"))


# ===================== ADMIN MODULE =====================

@app.route("/admin")
@role_required("admin")
def admin_dashboard():
    users = User.query.order_by(User.role, User.name).all()
    return render_template("admin_dashboard.html", users=users)


@app.route("/admin/add-staff", methods=["POST"])
@role_required("admin")
def add_staff():
    name           = request.form["name"].strip()
    email          = request.form["email"].strip().lower()
    password       = request.form["password"]
    role           = request.form["role"]
    specialization = request.form.get("specialization", "").strip()   # ← NEW

    if role not in ("doctor", "receptionist", "pharmacy", "admin"):
        flash("Invalid role.", "danger")
        return redirect(url_for("admin_dashboard"))
    if User.query.filter_by(email=email).first():
        flash("Email already exists.", "danger")
        return redirect(url_for("admin_dashboard"))

    user = User(name=name, email=email, role=role, specialization=specialization)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    flash(f"{role.capitalize()} account created for {name}.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/delete-user/<int:user_id>")
@role_required("admin")
def delete_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.role == "admin" and user.id == current_user.id:
        flash("You cannot delete your own admin account.", "danger")
        return redirect(url_for("admin_dashboard"))
    db.session.delete(user)
    db.session.commit()
    flash("User deleted.", "info")
    return redirect(url_for("admin_dashboard"))


# ===================== REPORTS =====================
@app.route("/reports")
@role_required("admin", "doctor", "receptionist")
def reports():
    start, end = today_bounds()

    today_total = Token.query.filter(Token.created_at.between(start, end)).count()
    week_start = datetime.combine(date.today() - timedelta(days=7), datetime.min.time())
    week_total = Token.query.filter(Token.created_at >= week_start).count()
    month_start = datetime.combine(date.today() - timedelta(days=30), datetime.min.time())
    month_total = Token.query.filter(Token.created_at >= month_start).count()

    completed_today = Token.query.filter(
        Token.created_at.between(start, end),
        Token.status == "completed"
    ).all()

    waits = [
        (t.called_at - t.created_at).total_seconds() / 60.0
        for t in completed_today if t.called_at
    ]
    avg_wait = round(sum(waits) / len(waits), 1) if waits else None

    emergency_count = Token.query.filter(
        Token.created_at.between(start, end),
        Token.is_emergency == True
    ).count()

    if current_user.role == "doctor":
        attended_patients = (
            Token.query
            .join(Prescription, Prescription.token_id == Token.id)
            .filter(
                Token.doctor_id == current_user.id,
                Token.status == "completed"
            )
            .order_by(Token.completed_at.desc())
            .all()
        )
    else:
        attended_patients = (
            Token.query
            .join(Prescription, Prescription.token_id == Token.id)
            .filter(Token.status == "completed")
            .order_by(Token.completed_at.desc())
            .all()
        )

    doctor_stats = (
        db.session.query(Prescription.doctor_id, func.count(Prescription.id))
        .filter(Prescription.created_at.between(start, end))
        .group_by(Prescription.doctor_id)
        .all()
    )

    doctor_stats_named = []
    for doc_id, count in doctor_stats:
        doc = User.query.get(doc_id)
        doctor_stats_named.append((doc.name if doc else "Unknown", count))

    return render_template(
        "reports.html",
        today_total=today_total,
        week_total=week_total,
        month_total=month_total,
        avg_wait=avg_wait,
        emergency_count=emergency_count,
        doctor_stats=doctor_stats_named,
        attended_patients=attended_patients
    )



# ===================== NOTIFICATIONS =====================

@app.route("/api/notifications")
@login_required
def api_notifications():
    notes = (Notification.query.filter_by(user_id=current_user.id)
             .order_by(Notification.created_at.desc()).limit(10).all())
    return jsonify([{"message": n.message,
                     "created_at": n.created_at.strftime("%H:%M")} for n in notes])


# ===================== DB INIT =====================

def seed_default_admin():
    if not User.query.filter_by(role="admin").first():
        admin = User(name="Clinic Admin", email="admin@clinic.com", role="admin")
        admin.set_password("admin123")
        db.session.add(admin)
        db.session.commit()
        print(">> Default admin created: admin@clinic.com / admin123")


with app.app_context():
    db.create_all()
    seed_default_admin()


if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=5000, debug=True)