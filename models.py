from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


class User(UserMixin, db.Model):
    """Unified user table for all roles: admin, doctor, receptionist, pharmacy, patient"""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    phone = db.Column(db.String(20))
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    specialization = db.Column(db.String(120))          # ← NEW: e.g. "Neuro Surgeon"
    created_at = db.Column(db.DateTime, default=datetime.now)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Token(db.Model):
    """A patient's queue ticket for a given day"""
    id = db.Column(db.Integer, primary_key=True)
    token_number = db.Column(db.Integer, nullable=False)
    patient_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)  # ← NEW
    patient_name = db.Column(db.String(120))
    symptom = db.Column(db.String(500))
    is_emergency = db.Column(db.Boolean, default=False)
    is_walkin = db.Column(db.Boolean, default=False)
    status = db.Column(db.String(20), default="waiting")
    created_at = db.Column(db.DateTime, default=datetime.now)
    called_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)

    # relationships
    patient = db.relationship("User", foreign_keys=[patient_id],
                               backref=db.backref("tokens", lazy="dynamic",
                                                   order_by="Token.created_at.desc()"))
    doctor = db.relationship("User", foreign_keys=[doctor_id],
                              backref=db.backref("assigned_tokens", lazy="dynamic"))
    prescription = db.relationship("Prescription", uselist=False,
                                    primaryjoin="Token.id == foreign(Prescription.token_id)",
                                    lazy="joined")


class Prescription(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    token_id = db.Column(db.Integer, db.ForeignKey("token.id"), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    diagnosis = db.Column(db.Text)
    medicines = db.Column(db.Text)
    notes = db.Column(db.Text)
    pdf_path = db.Column(db.String(255))
    pharmacy_status = db.Column(db.String(20), default="pending")
    created_at = db.Column(db.DateTime, default=datetime.now)

    token = db.relationship("Token", foreign_keys=[token_id], overlaps="prescription")
    doctor = db.relationship("User")


class DoctorStatus(db.Model):
    """Tracks per-doctor delay and average consult time for AI wait prediction"""
    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey("user.id"), unique=True)
    delay_minutes = db.Column(db.Integer, default=0)
    avg_consult_minutes = db.Column(db.Float, default=10.0)

    doctor = db.relationship("User")


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    message = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.now)
    is_read = db.Column(db.Boolean, default=False)