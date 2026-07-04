# 🏥 Harmony Care Medical Centre – Smart Clinic Management System

A full-stack Smart Clinic Queue Management System developed using **Python (Flask)** to simplify patient appointments, queue management, doctor consultations, and pharmacy workflows through a centralized digital platform.

---

##  Project Overview

The Smart Clinic Management System helps hospitals and clinics manage patients efficiently by digitizing the complete consultation process.

The system supports multiple user roles including:

-  Administrator
-  Doctor
-  Receptionist
-  Pharmacist
-  Patient

Each user has dedicated dashboards and features to improve hospital workflow and reduce patient waiting time.

---

#  Features

##  Admin

- Manage users
- View reports
- Monitor system activity
- Dashboard analytics

---

## Doctor

- View assigned patients
- Call next patient
- Consultation page
- Previous patient history
- Digital prescription generation
- Automatic PDF prescription
- Complete consultation

---

##  Receptionist

- Register walk-in patients
- Generate tokens
- Queue management
- Skip tokens
- Mark emergency patients
- Update doctor delay
- Mark doctor arrival
- Notify patients when doctor leaves early

---

## Patient

- Register/Login
- Book token
- Live queue tracking
- Estimated waiting time
- Download prescriptions
- Notification alerts
- Voice assistant navigation

---

##  Pharmacy

- View completed prescriptions
- Dispense medicines
- Track prescription status

---

#  Smart Features

- Voice Assistant Navigation
- Real-time Queue Updates
- Live Notifications
- Emergency Patient Priority
- Doctor Delay Alerts
- Doctor Arrival Notifications
- Doctor Unavailability Notifications
- Automatic Queue Reordering
- PDF Prescription Generation
- Previous Visit History
- Estimated Waiting Time Prediction

---

#  Technologies Used

### Backend

- Python
- Flask
- Flask-SQLAlchemy
- Flask-Login
- Flask-SocketIO

### Frontend

- HTML5
- CSS3
- Bootstrap 5
- JavaScript

### Database

- SQLite

### Other Libraries

- ReportLab
- Socket.IO

---

#  Project Structure

```
Smart-Clinic/
│
├── templates/
│   ├── admin_dashboard.html
│   ├── doctor_dashboard.html
│   ├── receptionist_dashboard.html
│   ├── patient_dashboard.html
│   ├── pharmacy_dashboard.html
│   ├── consultation.html
│   ├── reports.html
│   └── ...
│
├── static/
│   └── css/
│       └── style.css
│
├── prescriptions/
│
├── instance/
│
├── app.py
├── models.py
├── utils.py
├── requirements.txt
└── README.md
```

---

#  Installation

Clone the repository

```bash
git clone https://github.com/yasho20/Smart-Clinic.git
```

Move into the project folder

```bash
cd Smart-Clinic
```

Install dependencies

```bash
pip install -r requirements.txt
```

Run the application

```bash
python app.py
```

Open your browser

```
http://127.0.0.1:5000
```

---

#  Screenshots

You can add screenshots here.

Example:

- Home Page
- Login Page
- Patient Dashboard
- Doctor Dashboard
- Receptionist Dashboard
- Consultation Page
- Reports Dashboard

---

#  Future Enhancements

- SMS Notifications
- Email Notifications
- QR Code Token System
- Online Payment Integration
- AI-Based Appointment Prediction
- Mobile Application
- Cloud Database Support

---

#  Developed By

**Yashomathi (Yasho)**

BCA Data Science Student

SRM Institute of Science and Technology

GitHub: https://github.com/yasho20

---

#  License

This project is developed for educational and academic purposes.
