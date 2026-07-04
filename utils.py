import os
from datetime import datetime, date
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet

from models import db, Token, DoctorStatus, Notification


def today_bounds():
    start = datetime.combine(date.today(), datetime.min.time())
    end = datetime.combine(date.today(), datetime.max.time())
    return start, end


def next_token_number(doctor_id):
    """
    Sequential token number that resets daily and is separate per doctor.
    Example:
    Dr. Arjun: 1, 2, 3...
    Dr. Priya: 1, 2, 3...
    """
    start, end = today_bounds()

    count = Token.query.filter(
        Token.doctor_id == doctor_id,
        Token.created_at.between(start, end)
    ).count()

    return count + 1


def get_today_queue(doctor_id=None):
    start, end = today_bounds()
    q = Token.query.filter(Token.created_at.between(start, end))

    if doctor_id:
        q = q.filter(Token.doctor_id == doctor_id)

    return q.order_by(Token.is_emergency.desc(), Token.token_number.asc()).all()


def get_active_queue(doctor_id=None):
    return [t for t in get_today_queue(doctor_id) if t.status in ("waiting", "serving")]


def queue_position(token):
    active = get_active_queue(token.doctor_id)

    for idx, t in enumerate(active):
        if t.id == token.id:
            return idx + 1

    return None


def patients_before(token):
    pos = queue_position(token)
    return max(pos - 1, 0) if pos else 0


def get_or_create_doctor_status(doctor_id):
    ds = DoctorStatus.query.filter_by(doctor_id=doctor_id).first()

    if not ds:
        ds = DoctorStatus(doctor_id=doctor_id)
        db.session.add(ds)
        db.session.commit()

    return ds


def predict_wait_minutes(token, doctor_id=None):
    did = doctor_id or token.doctor_id
    before = patients_before(token)

    avg_minutes = 10.0
    delay = 0

    if did:
        ds = get_or_create_doctor_status(did)
        avg_minutes = ds.avg_consult_minutes
        delay = ds.delay_minutes

    return round(before * avg_minutes + delay, 1)


def update_avg_consult_time(doctor_id, minutes_taken):
    ds = get_or_create_doctor_status(doctor_id)
    ds.avg_consult_minutes = round(
        (ds.avg_consult_minutes * 0.7) + (minutes_taken * 0.3),
        2
    )
    db.session.commit()


def push_notification(user_id, message):
    n = Notification(user_id=user_id, message=message)
    db.session.add(n)
    db.session.commit()
    return n


def generate_prescription_pdf(patient_name, doctor_name, diagnosis, medicines_text, notes, out_path):
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    doc = SimpleDocTemplate(
        out_path,
        pagesize=A4,
        topMargin=20 * mm,
        bottomMargin=20 * mm
    )

    styles = getSampleStyleSheet()
    elements = []

    elements.append(Paragraph("Smart Clinic - Digital Prescription", styles["Title"]))
    elements.append(Spacer(1, 10))
    elements.append(Paragraph(f"<b>Date:</b> {datetime.now().strftime('%d-%m-%Y %H:%M')}", styles["Normal"]))
    elements.append(Paragraph(f"<b>Patient:</b> {patient_name}", styles["Normal"]))
    elements.append(Paragraph(f"<b>Doctor:</b> {doctor_name}", styles["Normal"]))
    elements.append(Spacer(1, 12))

    elements.append(Paragraph("<b>Diagnosis</b>", styles["Heading3"]))
    elements.append(Paragraph(diagnosis or "-", styles["Normal"]))
    elements.append(Spacer(1, 10))

    elements.append(Paragraph("<b>Medicines</b>", styles["Heading3"]))

    rows = [["Medicine", "Dosage", "Duration"]]

    for line in (medicines_text or "").splitlines():
        parts = [p.strip() for p in line.split("|")]

        while len(parts) < 3:
            parts.append("-")

        if any(parts):
            rows.append(parts[:3])

    if len(rows) == 1:
        rows.append(["-", "-", "-"])

    table = Table(rows, colWidths=[70 * mm, 50 * mm, 50 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2c6e91")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))

    elements.append(table)
    elements.append(Spacer(1, 12))

    elements.append(Paragraph("<b>Notes</b>", styles["Heading3"]))
    elements.append(Paragraph(notes or "-", styles["Normal"]))

    doc.build(elements)
    return out_path