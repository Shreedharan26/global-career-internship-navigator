from flask import Flask, request, jsonify, send_from_directory, redirect
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash

import sqlite3
import json
import io
import os
import re
from html import unescape
from pathlib import Path
from urllib.parse import urlencode, urlparse, urljoin
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from html.parser import HTMLParser
from datetime import datetime
import time
import threading
import uuid

from pypdf import PdfReader
from docx import Document
from concurrent.futures import ThreadPoolExecutor, as_completed


# =========================================================
# LOCAL ENVIRONMENT LOADING
# =========================================================

def load_local_env():
    env_path = Path(__file__).resolve().parent / ".env"

    if not env_path.exists():
        return

    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()

            if not line or line.startswith("#") or "=" not in line:
                continue

            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()

            if (
                len(value) >= 2
                and value[0] == value[-1]
                and value[0] in {"'", '"'}
            ):
                value = value[1:-1]

            if key:
                if key not in os.environ or not os.environ[key].strip():
                    os.environ[key] = value

    except OSError:
        pass


load_local_env()


# =========================================================
# APP CONFIGURATION
# =========================================================

app = Flask(__name__)
CORS(app)

EVALCV_API_KEY = os.getenv("EVALCV_API_KEY", "").strip()
EVALCV_BASE_URL = "https://api.evalcv.com/v1"

DATABASE = "careerai.db"
BASE_DIR = Path(__file__).resolve().parent


# =========================================================
# DATABASE CONNECTION
# =========================================================

def get_db():

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    return conn


# =========================================================
# DATABASE INITIALIZATION
# =========================================================

def init_db():

    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'student',
            education TEXT DEFAULT '',
            career_interest TEXT DEFAULT '',
            skills TEXT DEFAULT '',
            phone TEXT DEFAULT '',
            degree TEXT DEFAULT '',
            location TEXT DEFAULT '',
            experience TEXT DEFAULT 'Fresher',
            interests TEXT DEFAULT '[]',
            projects TEXT DEFAULT '',
            certifications TEXT DEFAULT '',
            profile_extra TEXT DEFAULT '{}',
            resume_state TEXT DEFAULT '{}',
            skillgap_state TEXT DEFAULT '{}',
            recommendation_state TEXT DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()

    columns = [
        ("career_interest", "TEXT DEFAULT ''"),
        ("skills", "TEXT DEFAULT ''"),
        ("phone", "TEXT DEFAULT ''"),
        ("degree", "TEXT DEFAULT ''"),
        ("location", "TEXT DEFAULT ''"),
        ("experience", "TEXT DEFAULT 'Fresher'"),
        ("interests", "TEXT DEFAULT '[]'"),
        ("projects", "TEXT DEFAULT ''"),
        ("certifications", "TEXT DEFAULT ''"),
        ("profile_extra", "TEXT DEFAULT '{}'"),
        ("resume_state", "TEXT DEFAULT '{}'"),
        ("skillgap_state", "TEXT DEFAULT '{}'"),
        ("recommendation_state", "TEXT DEFAULT '{}'")
    ]

    existing_columns = [
        row["name"]
        for row in conn.execute(
            "PRAGMA table_info(users)"
        ).fetchall()
    ]

    for column_name, column_type in columns:

        if column_name not in existing_columns:

            conn.execute(
                f"ALTER TABLE users ADD COLUMN "
                f"{column_name} {column_type}"
            )

    conn.commit()
    conn.close()


# =========================================================
# NOTIFICATIONS TABLE
# =========================================================

def init_notifications_table():

    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS notifications (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            user_id INTEGER NOT NULL,

            title TEXT NOT NULL,

            message TEXT NOT NULL,

            type TEXT DEFAULT 'info',

            is_read INTEGER DEFAULT 0,

            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP

        )
    """)

    conn.commit()
    conn.close()


# =========================================================
# APPLICATIONS TABLE
# =========================================================

def init_applications_table():

    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS applications (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            user_id INTEGER NOT NULL,

            title TEXT NOT NULL,

            company TEXT NOT NULL,

            type TEXT NOT NULL,

            location TEXT DEFAULT '',

            experience TEXT DEFAULT '',

            match_score TEXT DEFAULT '',

            status TEXT DEFAULT 'Applied',

            applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            UNIQUE(user_id, title, company)

        )
    """)

    conn.commit()
    conn.close()


# =========================================================
# CREATE ADMIN
# =========================================================

def create_admin():

    conn = get_db()

    admin = conn.execute(
        """
        SELECT id
        FROM users
        WHERE email = ?
        """,
        ("admin@careerai.com",)
    ).fetchone()

    if not admin:

        hashed_password = generate_password_hash(
            "admin123"
        )

        conn.execute(
            """
            INSERT INTO users
            (
                name,
                email,
                password,
                role,
                education,
                career_interest,
                skills
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "CareerAI Admin",
                "admin@careerai.com",
                hashed_password,
                "admin",
                "",
                "",
                ""
            )
        )

        conn.commit()

        print(
            "Admin account created successfully."
        )

    else:

        print(
            "Admin account already exists."
        )

    conn.close()


# =========================================================
# HOME
# =========================================================

@app.route("/")
def home():
    index_file = BASE_DIR / "index.html"
    if index_file.is_file():
        return send_from_directory(BASE_DIR, "index.html")
    return jsonify({
        "message":
            "CareerAI Backend is running!"
    })


# =========================================================
# HEALTH CHECK
# =========================================================

@app.route("/api/health")
def health():

    return jsonify({
        "status":
            "success",

        "message":
            "CareerAI API is working!"
    })


# =========================================================
# REGISTER
# =========================================================

@app.route(
    "/api/register",
    methods=["POST"]
)
def register():

    data = request.get_json() or {}

    name = data.get(
        "name",
        ""
    ).strip()

    email = data.get(
        "email",
        ""
    ).strip().lower()

    password = data.get(
        "password",
        ""
    )

    education = data.get(
        "education",
        ""
    ).strip()

    career_interest = data.get(
        "careerInterest",
        ""
    )

    skills = data.get(
        "skills",
        ""
    ).strip()

    if not name or not email or not password:

        return jsonify({
            "success": False,
            "message":
                "Name, email and password are required."
        }), 400

    if len(password) < 6:

        return jsonify({
            "success": False,
            "message":
                "Password must contain at least 6 characters."
        }), 400

    conn = get_db()

    existing_user = conn.execute(
        """
        SELECT id
        FROM users
        WHERE email = ?
        """,
        (email,)
    ).fetchone()

    if existing_user:

        conn.close()

        return jsonify({
            "success": False,
            "message":
                "An account with this email already exists."
        }), 409

    hashed_password = generate_password_hash(
        password
    )

    cursor = conn.execute(
        """
        INSERT INTO users
        (
            name,
            email,
            password,
            role,
            education,
            career_interest,
            skills
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            name,
            email,
            hashed_password,
            "student",
            education,
            career_interest,
            skills
        )
    )

    conn.commit()

    user_id = cursor.lastrowid

    conn.close()

    return jsonify({

        "success": True,

        "message":
            "Account created successfully.",

        "user": {

            "id":
                user_id,

            "name":
                name,

            "email":
                email,

            "role":
                "student",

            "education":
                education,

            "careerInterest":
                career_interest,

            "skills":
                skills

        }

    }), 201


# =========================================================
# LOGIN
# =========================================================

def _serialize_user_row(user):
    try:
        interests = json.loads(user["interests"] or "[]")
        if not isinstance(interests, list):
            interests = []
    except Exception:
        interests = []

    extra = {}
    try:
        if "profile_extra" in user.keys() and user["profile_extra"]:
            parsed = json.loads(user["profile_extra"] or "{}")
            if isinstance(parsed, dict):
                extra = parsed
    except Exception:
        extra = {}

    career_interest = user["career_interest"] or extra.get("mainCareerInterest") or ""

    result = {
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "role": user["role"],
        "education": user["education"] or "",
        "careerInterest": career_interest,
        "careerGoal": career_interest,
        "mainCareerInterest": extra.get("mainCareerInterest") or career_interest,
        "skills": user["skills"] or "",
        "phone": user["phone"] or "",
        "degree": user["degree"] or "",
        "location": user["location"] or "",
        "experience": user["experience"] or "Fresher",
        "interests": interests,
        "projects": user["projects"] or "",
        "certifications": user["certifications"] or ""
    }

    for key in [
        "linkedin", "portfolio", "summary", "fieldOfStudy", "graduationYear",
        "educationDetails", "jobTitle", "company", "startDate", "endDate",
        "experienceDetails", "projectName", "projectLink", "achievements",
        "workMode", "jobType"
    ]:
        result[key] = str(extra.get(key, "") or "")

    return result


@app.route(
    "/api/login",
    methods=["POST"]
)
def login():

    data = request.get_json() or {}

    email = data.get(
        "email",
        ""
    ).strip().lower()

    password = data.get(
        "password",
        ""
    )

    if not email or not password:

        return jsonify({
            "success": False,
            "message":
                "Email and password are required."
        }), 400

    conn = get_db()

    user = conn.execute(
        """
        SELECT *
        FROM users
        WHERE email = ?
        """,
        (email,)
    ).fetchone()

    conn.close()

    if not user:

        return jsonify({
            "success": False,
            "message":
                "Email or password is incorrect."
        }), 401

    if not check_password_hash(
        user["password"],
        password
    ):

        return jsonify({
            "success": False,
            "message":
                "Email or password is incorrect."
        }), 401

    return jsonify({
        "success": True,
        "message": "Login successful.",
        "user": _serialize_user_row(user)
    })


# =========================================================
# GET PROFILE
# =========================================================

@app.route(
    "/api/profile/<int:user_id>",
    methods=["GET"]
)
def get_profile(user_id):

    conn = get_db()

    user = conn.execute(
        """
        SELECT *
        FROM users
        WHERE id = ?
        """,
        (user_id,)
    ).fetchone()

    conn.close()

    if not user:

        return jsonify({
            "success": False,
            "message":
                "User not found."
        }), 404

    return jsonify({
        "success": True,
        "user": _serialize_user_row(user)
    })


# =========================================================
# UPDATE PROFILE
# =========================================================

@app.route(
    "/api/profile/<int:user_id>",
    methods=["PUT"]
)
def update_profile(user_id):

    data = request.get_json() or {}

    name = data.get(
        "name",
        ""
    ).strip()

    email = data.get(
        "email",
        ""
    ).strip().lower()

    phone = data.get(
        "phone",
        ""
    ).strip()

    education = data.get(
        "education",
        ""
    ).strip()

    degree = data.get(
        "degree",
        ""
    )

    career_goal = (
        data.get("careerGoal")
        or data.get("mainCareerInterest")
        or data.get("careerInterest")
        or ""
    ).strip()

    location = data.get(
        "location",
        ""
    ).strip()

    experience = data.get(
        "experience",
        "Fresher"
    )

    skills = data.get(
        "skills",
        ""
    ).strip()

    interests = data.get(
        "interests",
        []
    )

    projects = data.get(
        "projects",
        ""
    ).strip()

    certifications = data.get(
        "certifications",
        ""
    ).strip()

    if not name or not email:

        return jsonify({
            "success": False,
            "message":
                "Name and email are required."
        }), 400

    if not isinstance(
        interests,
        list
    ):

        interests = []

    conn = get_db()

    user = conn.execute(
        """
        SELECT *
        FROM users
        WHERE id = ?
        """,
        (user_id,)
    ).fetchone()

    if not user:

        conn.close()

        return jsonify({
            "success": False,
            "message":
                "User not found."
        }), 404

    existing_user = conn.execute(
        """
        SELECT id
        FROM users
        WHERE email = ?
        AND id != ?
        """,
        (
            email,
            user_id
        )
    ).fetchone()

    if existing_user:

        conn.close()

        return jsonify({
            "success": False,
            "message":
                "This email is already used by another account."
        }), 409

    extra = {}
    try:
        if "profile_extra" in user.keys() and user["profile_extra"]:
            parsed = json.loads(user["profile_extra"] or "{}")
            if isinstance(parsed, dict):
                extra = parsed
    except Exception:
        extra = {}

    for key in [
        "linkedin", "portfolio", "summary", "fieldOfStudy", "graduationYear",
        "educationDetails", "jobTitle", "company", "startDate", "endDate",
        "experienceDetails", "projectName", "projectLink", "achievements",
        "workMode", "jobType", "mainCareerInterest"
    ]:
        if key in data and data.get(key) is not None:
            extra[key] = str(data.get(key)).strip()
    extra["mainCareerInterest"] = career_goal

    # If the user changed their career goal / target role, invalidate any
    # outdated skill gap state that was calculated for a different role.
    skillgap_state_str = user["skillgap_state"] if "skillgap_state" in user.keys() else "{}"
    try:
        sg = json.loads(skillgap_state_str or "{}")
        if isinstance(sg, dict) and sg.get("role"):
            old_role_norm = re.sub(r"[^a-z0-9]+", "", str(sg.get("role", "")).lower())
            new_role_norm = re.sub(r"[^a-z0-9]+", "", str(career_goal).lower())
            if new_role_norm and old_role_norm and new_role_norm != old_role_norm:
                skillgap_state_str = "{}"
    except Exception:
        pass

    conn.execute(
        """
        UPDATE users
        SET
            name = ?,
            email = ?,
            phone = ?,
            education = ?,
            degree = ?,
            career_interest = ?,
            location = ?,
            experience = ?,
            skills = ?,
            interests = ?,
            projects = ?,
            certifications = ?,
            profile_extra = ?,
            skillgap_state = ?
        WHERE id = ?
        """,
        (
            name,
            email,
            phone,
            education,
            degree,
            career_goal,
            location,
            experience,
            skills,
            json.dumps(interests),
            projects,
            certifications,
            json.dumps(extra),
            skillgap_state_str,
            user_id
        )
    )

    conn.commit()

    updated_user = conn.execute(
        "SELECT * FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()
    conn.close()

    return jsonify({
        "success": True,
        "message": "Profile updated successfully.",
        "user": _serialize_user_row(updated_user)
    })


# =========================================================
# STUDENT DASHBOARD
# =========================================================

@app.route(
    "/api/dashboard/<int:user_id>",
    methods=["GET"]
)
def get_dashboard(user_id):

    conn = get_db()

    user = conn.execute(
        """
        SELECT *
        FROM users
        WHERE id = ?
        """,
        (user_id,)
    ).fetchone()

    conn.close()

    if not user:

        return jsonify({
            "success": False,
            "message":
                "User not found."
        }), 404

    fields = [

        user["name"],
        user["email"],
        user["phone"],
        user["education"],
        user["degree"],
        user["career_interest"],
        user["location"],
        user["experience"],
        user["skills"],
        user["projects"],
        user["certifications"]

    ]

    completed = sum(
        1
        for value in fields
        if value and str(value).strip()
    )

    profile_score = round(
        (completed / len(fields)) * 100
    )

    skills = user["skills"] or ""

    skill_list = [

        skill.strip()

        for skill in skills.split(",")

        if skill.strip()

    ]

    skill_count = len(skill_list)

    skill_readiness = min(
        skill_count * 15,
        100
    )

    career_match = 0

    if user["career_interest"]:

        career_match = min(
            70 + (skill_count * 5),
            100
        )

    opportunities = 60

    conn = get_db()

    total_applications = conn.execute(
        """
        SELECT COUNT(*)
        FROM applications
        WHERE user_id = ?
        """,
        (user_id,)
    ).fetchone()[0]

    interview_applications = conn.execute(
        """
        SELECT COUNT(*)
        FROM applications
        WHERE user_id = ?
        AND status = 'Interview'
        """,
        (user_id,)
    ).fetchone()[0]

    offer_applications = conn.execute(
        """
        SELECT COUNT(*)
        FROM applications
        WHERE user_id = ?
        AND status IN ('Offer', 'Selected')
        """,
        (user_id,)
    ).fetchone()[0]

    conn.close()

    applications = {

        "total":
            total_applications,

        "interviews":
            interview_applications,

        "offers":
            offer_applications

    }

    return jsonify({

        "success": True,

        "dashboard": {

            "profileScore":
                profile_score,

            "careerMatch":
                career_match,

            "skillReadiness":
                skill_readiness,

            "opportunities":
                opportunities,

            "applications":
                applications

        },

        "user": {

            "id":
                user["id"],

            "name":
                user["name"],

            "careerInterest":
                user["career_interest"] or "",

            "skills":
                skill_list

        }

    })


# =========================================================
# CREATE APPLICATION
# =========================================================

@app.route(
    "/api/applications",
    methods=["POST"]
)
def create_application():

    data = request.get_json() or {}

    user_id = data.get("userId")

    title = data.get(
        "title",
        ""
    ).strip()

    company = data.get(
        "company",
        ""
    ).strip()

    application_type = data.get(
        "type",
        "Job"
    )

    location = data.get(
        "location",
        ""
    ).strip()

    experience = data.get(
        "experience",
        ""
    ).strip()

    match_score = data.get(
        "match",
        ""
    )

    status = data.get(
        "status",
        "Applied"
    )

    if not user_id or not title or not company:

        return jsonify({
            "success": False,
            "message":
                "User, title and company are required."
        }), 400

    conn = get_db()

    user = conn.execute(
        """
        SELECT id
        FROM users
        WHERE id = ?
        """,
        (user_id,)
    ).fetchone()

    if not user:

        conn.close()

        return jsonify({
            "success": False,
            "message":
                "User not found."
        }), 404

    existing = conn.execute(
        """
        SELECT id
        FROM applications
        WHERE user_id = ?
        AND title = ?
        AND company = ?
        """,
        (
            user_id,
            title,
            company
        )
    ).fetchone()

    if existing:

        conn.close()

        return jsonify({
            "success": False,
            "message":
                "You already applied to this opportunity."
        }), 409

    cursor = conn.execute(
        """
        INSERT INTO applications
        (
            user_id,
            title,
            company,
            type,
            location,
            experience,
            match_score,
            status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            title,
            company,
            application_type,
            location,
            experience,
            match_score,
            status
        )
    )

    conn.commit()

    application_id = cursor.lastrowid

    conn.close()

    return jsonify({

        "success": True,

        "message":
            "Application submitted successfully.",

        "application": {

            "id":
                application_id,

            "userId":
                user_id,

            "title":
                title,

            "company":
                company,

            "type":
                application_type,

            "location":
                location,

            "experience":
                experience,

            "match":
                match_score,

            "status":
                status

        }

    }), 201


# =========================================================
# GET APPLICATIONS
# =========================================================

@app.route(
    "/api/applications/<int:user_id>",
    methods=["GET"]
)
def get_applications(user_id):

    conn = get_db()

    applications = conn.execute(
        """
        SELECT
            id,
            user_id,
            title,
            company,
            type,
            location,
            experience,
            match_score,
            status,
            applied_at
        FROM applications
        WHERE user_id = ?
        ORDER BY applied_at DESC
        """,
        (user_id,)
    ).fetchall()

    conn.close()

    result = []

    for application in applications:

        result.append({

            "id":
                application["id"],

            "userId":
                application["user_id"],

            "title":
                application["title"],

            "company":
                application["company"],

            "type":
                application["type"],

            "location":
                application["location"] or "",

            "experience":
                application["experience"] or "",

            "match":
                application["match_score"] or "",

            "status":
                application["status"] or "Applied",

            "appliedAt":
                application["applied_at"]

        })

    return jsonify({

        "success": True,

        "applications":
            result

    })


# =========================================================
# APPLICATION SUMMARY
# =========================================================

@app.route(
    "/api/applications/<int:user_id>/summary",
    methods=["GET"]
)
def application_summary(user_id):

    conn = get_db()

    total = conn.execute(
        """
        SELECT COUNT(*)
        FROM applications
        WHERE user_id = ?
        """,
        (user_id,)
    ).fetchone()[0]

    interviews = conn.execute(
        """
        SELECT COUNT(*)
        FROM applications
        WHERE user_id = ?
        AND status = 'Interview'
        """,
        (user_id,)
    ).fetchone()[0]

    offers = conn.execute(
        """
        SELECT COUNT(*)
        FROM applications
        WHERE user_id = ?
        AND status IN ('Offer', 'Selected')
        """,
        (user_id,)
    ).fetchone()[0]

    conn.close()

    return jsonify({

        "success": True,

        "summary": {

            "total":
                total,

            "interviews":
                interviews,

            "offers":
                offers

        }

    })


# =========================================================
# UPDATE APPLICATION STATUS + CREATE NOTIFICATION
# =========================================================

@app.route(
    "/api/applications/<int:application_id>",
    methods=["PUT"]
)
def update_application(application_id):

    data = request.get_json() or {}

    user_id = data.get("userId")
    status = data.get("status", "").strip()

    if not user_id or not status:

        return jsonify({
            "success": False,
            "message":
                "User ID and status are required."
        }), 400

    allowed_statuses = [
        "Applied",
        "Interview",
        "Selected",
        "Offer",
        "Rejected"
    ]

    if status not in allowed_statuses:

        return jsonify({
            "success": False,
            "message":
                "Invalid application status."
        }), 400

    conn = get_db()

    application = conn.execute(
        """
        SELECT
            id,
            title,
            company,
            status
        FROM applications
        WHERE id = ?
        AND user_id = ?
        """,
        (
            application_id,
            user_id
        )
    ).fetchone()

    if not application:

        conn.close()

        return jsonify({
            "success": False,
            "message":
                "Application not found."
        }), 404

    old_status = application["status"]

    conn.execute(
        """
        UPDATE applications
        SET status = ?
        WHERE id = ?
        AND user_id = ?
        """,
        (
            status,
            application_id,
            user_id
        )
    )

    if old_status != status:

        notification_title = (
            "Application Status Updated"
        )

        notification_message = (
            f"Your application for "
            f"{application['title']} at "
            f"{application['company']} "
            f"is now {status}."
        )

        conn.execute(
            """
            INSERT INTO notifications
            (
                user_id,
                title,
                message,
                type,
                is_read
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                user_id,
                notification_title,
                notification_message,
                "application",
                0
            )
        )

    conn.commit()

    conn.close()

    return jsonify({

        "success": True,

        "message":
            "Application status updated successfully.",

        "status":
            status

    })


# =========================================================
# DELETE APPLICATION
# =========================================================

@app.route(
    "/api/applications/<int:application_id>",
    methods=["DELETE"]
)
def delete_application(application_id):

    data = request.get_json(
        silent=True
    ) or {}

    user_id = data.get("userId")

    if not user_id:

        return jsonify({
            "success": False,
            "message":
                "User ID is required."
        }), 400

    conn = get_db()

    application = conn.execute(
        """
        SELECT id
        FROM applications
        WHERE id = ?
        AND user_id = ?
        """,
        (
            application_id,
            user_id
        )
    ).fetchone()

    if not application:

        conn.close()

        return jsonify({
            "success": False,
            "message":
                "Application not found."
        }), 404

    conn.execute(
        """
        DELETE FROM applications
        WHERE id = ?
        AND user_id = ?
        """,
        (
            application_id,
            user_id
        )
    )

    conn.commit()
    conn.close()

    return jsonify({

        "success": True,

        "message":
            "Application removed successfully."

    })


# =========================================================
# EVALCV EXTERNAL RESUME ANALYSIS
# =========================================================

def _multipart_form(file_field, filename, file_bytes, fields=None):
    """Build a multipart/form-data body without requiring an extra package."""
    boundary = "----CareerAIEvalCVBoundary7MA4YWxkTrZu0gW"
    chunks = []
    fields = fields or {}

    for key, value in fields.items():
        chunks.append(
            f"--{boundary}\r\n"
            f"Content-Disposition: form-data; name=\"{key}\"\r\n\r\n"
            f"{value}\r\n".encode("utf-8")
        )

    fn = (filename or "").lower()
    if fn.endswith(".pdf"):
        ct = "application/pdf"
    elif fn.endswith(".docx"):
        ct = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        ct = "text/plain"

    chunks.append(
        f"--{boundary}\r\n"
        f"Content-Disposition: form-data; name=\"{file_field}\"; filename=\"{filename}\"\r\n"
        f"Content-Type: {ct}\r\n\r\n".encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), boundary


_EVALCV_SKILLS_UNAVAILABLE = False

def _evalcv_post_file(endpoint, filename, file_bytes, fields=None):
    if not EVALCV_API_KEY:
        raise RuntimeError("EVALCV_API_KEY is not configured")

    body, boundary = _multipart_form("file", filename, file_bytes, fields)
    req = Request(
        f"{EVALCV_BASE_URL}/{endpoint.lstrip('/')}",
        data=body,
        headers={
            "X-API-Key": EVALCV_API_KEY,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urlopen(req, timeout=1.8) as response:
        return json.loads(response.read().decode("utf-8"))


def _evalcv_post_json(endpoint, payload):
    global _EVALCV_SKILLS_UNAVAILABLE
    if not EVALCV_API_KEY or _EVALCV_SKILLS_UNAVAILABLE:
        raise RuntimeError("EVALCV_API_KEY is not configured or skills endpoint unavailable")

    body = json.dumps(payload or {}).encode("utf-8")
    req = Request(
        f"{EVALCV_BASE_URL}/{endpoint.lstrip('/')}",
        data=body,
        headers={
            "X-API-Key": EVALCV_API_KEY,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urlopen(req, timeout=1.8) as response:
        return json.loads(response.read().decode("utf-8"))


def _find_score(obj):
    """Find a numeric 0-100 score from common EvalCV response shapes."""
    if isinstance(obj, dict):
        preferred = (
            "overall", "score", "ats_score", "atsScore", "ats", "overall_score",
            "overallScore", "profile_score", "profileScore"
        )
        for key in preferred:
            value = obj.get(key)
            if isinstance(value, (int, float)) and 0 <= value <= 100:
                return int(round(value))
            if isinstance(value, str):
                try:
                    number = float(value.replace("%", "").strip())
                    if 0 <= number <= 100:
                        return int(round(number))
                except ValueError:
                    pass
        for value in obj.values():
            found = _find_score(value)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = _find_score(value)
            if found is not None:
                return found
    return None



def _local_ats_score(resume_text, detected_skills, experience, parsed_data=None):
    """Return a deterministic ATS-style fallback score from the actual resume.

    This is used only when the external ATS score is unavailable/zero. The
    score is based on concrete resume evidence, not a random/default value.
    We keep the same 100-point category structure used by the Resume page.
    """
    text = str(resume_text or "")
    lower = text.lower()

    # Contact information: 25 points
    contact = 0
    if re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", text):
        contact += 10
    if re.search(r"(?:\+?\d[\d ()-]{7,}\d)", text):
        contact += 8
    if re.search(r"linkedin\.com|github\.com|portfolio", lower):
        contact += 4
    if re.search(r"\b(?:address|city|location)\s*[:\-]", lower):
        contact += 3

    # Resume structure: 10 points
    headings = [
        "summary", "career objective", "objective", "technical skills",
        "skills", "education", "academic", "projects", "certificates",
        "experience", "internship"
    ]
    heading_hits = sum(1 for h in headings if h in lower)
    structure = min(10, round((heading_hits / 5) * 10))

    # Skills: 15 points
    skills_points = min(15, round(min(len(detected_skills or []), 8) / 8 * 15))

    # Education: 20 points
    education_terms = (
        "education", "academic background", "qualification", "b.sc", "btech",
        "b.tech", "m.sc", "mca", "m.tech", "bca", "degree", "university",
        "college", "school", "cgpa", "percentage"
    )
    education = 20 if any(term in lower for term in education_terms) else 0

    # Experience: 25 points. This is scored from real extracted experience or
    # explicit experience/internship/work-history evidence in the resume.
    experience_points = 0
    if isinstance(experience, list) and experience:
        experience_points = 25
    elif re.search(r"\b(?:work experience|professional experience|employment history|work history|internship)\b", lower):
        experience_points = 25

    breakdown = {
        "contact_info": contact,
        "structure": structure,
        "skills": skills_points,
        "education": education,
        "experience": experience_points,
    }
    return sum(breakdown.values()), breakdown

def _extract_skills_from_evalcv(parsed):
    """
    Extract skills exactly the way the old working CareerAI backend did:
    only the top-level EvalCV /parse `skills` list is treated as the canonical
    parser result. This keeps the current resume flow compatible with the old
    working response shape.
    """
    skills = []
    if isinstance(parsed, dict):
        candidates = parsed.get("skills") or parsed.get("Skills") or []
        if isinstance(candidates, list):
            for item in candidates:
                if isinstance(item, str):
                    skills.append(item)
                elif isinstance(item, dict):
                    name = item.get("name") or item.get("skill") or item.get("title")
                    if name:
                        skills.append(str(name))
    return list(dict.fromkeys(skills))[:40]


def _extract_skills_from_skill_endpoint(parsed):
    """
    Extract skills from the structured EvalCV parser response.

    EvalCV can return skills either as a direct list or inside nested
    skill/technical-skill containers. Keep the extraction limited to
    skill-labelled fields so unrelated resume fields are not treated as skills.
    """
    skills = []

    # EvalCV /parse normally returns `skills`, while /v1/skills can return
    # skills grouped under category names such as `technical`, `frameworks`,
    # `tools`, `soft_skills`, `domain_knowledge`, and `languages`.
    # Treat all of those as skill containers so the fallback cannot silently
    # produce detectedSkills=[] when EvalCV has actually extracted skills.
    skill_keys = {
        "skills",
        "skill",
        "skilllist",
        "skillset",
        "detectedskills",
        "extractedskills",
        "technicalskills",
        "technicalskill",
        "technical",
        "softskills",
        "softskill",
        "soft",
        "technologies",
        "technology",
        "programminglanguages",
        "programminglanguage",
        "tools",
        "tool",
        "frameworks",
        "framework",
        "libraries",
        "library",
        "competencies",
        "competency",
        "expertise",
        "domainknowledge",
        "domains",
        "languages",
        "language",
    }

    def add_skill(value):
        if isinstance(value, str):
            # Category containers occasionally arrive as a single delimited
            # string instead of a JSON array. Split only common separators;
            # do not turn arbitrary resume prose into skills.
            parts = re.split(r"[,;|\n]+", value)
            for part in parts:
                item = part.strip(" \t\r\n-–—•*")
                if item and item not in skills and len(item) <= 100:
                    skills.append(item)
            return

        if isinstance(value, dict):
            # Common object forms: {"name": "JavaScript", ...},
            # {"skill": "JavaScript", ...}, or {"label": "JavaScript", ...}.
            name = (
                value.get("name")
                or value.get("skill")
                or value.get("title")
                or value.get("label")
                or value.get("value")
            )
            if isinstance(name, str) and name.strip():
                add_skill(name)

            # Some parser responses use {"JavaScript": "beginner", ...}.
            # In that form the dictionary keys are the skill names.
            if not name:
                for key, item in value.items():
                    if isinstance(key, str) and key.strip():
                        if isinstance(item, (str, int, float, bool)) or item is None:
                            add_skill(key)
                        elif isinstance(item, (dict, list)):
                            add_skill(key)
                            add_skill(item)
            else:
                for item in value.values():
                    if isinstance(item, (dict, list)):
                        add_skill(item)
            return

        if isinstance(value, list):
            for item in value:
                add_skill(item)

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                normalized = "".join(ch for ch in str(key).lower() if ch.isalnum())
                if normalized in skill_keys:
                    add_skill(value)
                    # A category can itself contain nested skill groups.
                    if isinstance(value, (dict, list)):
                        walk(value)
                elif isinstance(value, (dict, list)):
                    # Skills may be nested inside `data`, `result`, `profile`,
                    # `resume`, or another wrapper returned by the provider.
                    walk(value)

        elif isinstance(node, list):
            for item in node:
                if isinstance(item, (dict, list)):
                    walk(item)

    walk(parsed)

    # Preserve parser order and avoid duplicate/blank entries.
    cleaned = []
    seen = set()
    for skill in skills:
        value = str(skill).strip()
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            cleaned.append(value)

    return cleaned[:40]



# =========================================================
# ASYNC RESUME ANALYSIS JOBS
# =========================================================

_resume_jobs = {}
_resume_jobs_lock = threading.Lock()


def _run_resume_analysis_job(job_id, filename, file_bytes, content_type, language):
    try:
        # Reuse the existing real /api/resume/analyze implementation in a
        # background request so EvalCV keeps running after the browser leaves
        # the loading page.
        with app.test_client() as client:
            response = client.post(
                "/api/resume/analyze",
                data={
                    "resume": (io.BytesIO(file_bytes), filename),
                    "language": language,
                },
                content_type="multipart/form-data",
            )

            payload = response.get_json(silent=True) or {
                "success": False,
                "message": "Resume analysis returned an invalid response."
            }

            with _resume_jobs_lock:
                if response.status_code >= 400 or payload.get("success") is False:
                    _resume_jobs[job_id] = {
                        "status": "failed",
                        "message": payload.get("message") or "Unable to analyze the resume."
                    }
                else:
                    _resume_jobs[job_id] = {
                        "status": "completed",
                        "analysis": payload.get("analysis") or payload.get("result") or payload
                    }

    except Exception as error:
        print("Async resume analysis job error:", error)
        with _resume_jobs_lock:
            _resume_jobs[job_id] = {
                "status": "failed",
                "message": "Unable to analyze the resume."
            }


def _validate_resume_format(filename, file_bytes):
    """
    Validate that the uploaded file is a genuine supported .pdf or .docx resume.
    Rejects unsupported extensions, corrupted contents, and files renamed as .pdf/.docx.
    Returns (True, None) if valid, or (False, error_message) if invalid.
    """
    err_msg = "Invalid or unsupported resume file format. Please upload a valid PDF or DOCX file."
    lower = str(filename or "").lower().strip()
    if not (lower.endswith(".pdf") or lower.endswith(".docx")):
        return False, err_msg

    if not file_bytes or len(file_bytes) < 100:
        return False, err_msg

    if lower.endswith(".pdf"):
        if not file_bytes.startswith(b"%PDF"):
            return False, err_msg
        try:
            reader = PdfReader(io.BytesIO(file_bytes))
            if len(reader.pages) == 0:
                return False, err_msg
            _ = reader.pages[0].extract_text()
        except Exception:
            return False, err_msg

    elif lower.endswith(".docx"):
        if not file_bytes.startswith(b"PK\x03\x04"):
            return False, err_msg
        try:
            doc = Document(io.BytesIO(file_bytes))
            _ = len(doc.paragraphs)
            _ = len(doc.tables)
        except Exception:
            return False, err_msg

    return True, None


@app.route("/api/resume/analyze/start", methods=["POST", "OPTIONS"])
def start_resume_analysis():
    if request.method == "OPTIONS":
        return ("", 204)

    if "resume" not in request.files:
        return jsonify({"success": False, "message": "Resume file is required."}), 400

    file = request.files["resume"]
    if not file or not file.filename:
        return jsonify({"success": False, "message": "Please select a resume."}), 400

    filename = file.filename
    file_bytes = file.read()
    is_valid, err_msg = _validate_resume_format(filename, file_bytes)
    if not is_valid:
        return jsonify({"success": False, "message": err_msg, "error": err_msg}), 400

    language = (request.form.get("language") or "en").strip().lower()[:5]
    job_id = uuid.uuid4().hex

    with _resume_jobs_lock:
        _resume_jobs[job_id] = {
            "status": "processing",
            "createdAt": datetime.now().isoformat()
        }

    thread = threading.Thread(
        target=_run_resume_analysis_job,
        args=(job_id, filename, file_bytes, file.content_type or "", language),
        daemon=True,
    )
    thread.start()

    return jsonify({
        "success": True,
        "jobId": job_id,
        "status": "processing"
    }), 202


@app.route("/api/resume/analyze/status/<job_id>", methods=["GET", "OPTIONS"])
def resume_analysis_status(job_id):
    if request.method == "OPTIONS":
        return ("", 204)

    with _resume_jobs_lock:
        job = _resume_jobs.get(job_id)

    if not job:
        return jsonify({
            "success": False,
            "status": "not_found",
            "message": "Resume analysis job was not found."
        }), 404

    if job["status"] == "processing":
        return jsonify({
            "success": True,
            "status": "processing"
        })

    if job["status"] == "failed":
        return jsonify({
            "success": False,
            "status": "failed",
            "message": job.get("message") or "Unable to analyze the resume."
        }), 502

    return jsonify({
        "success": True,
        "status": "completed",
        "analysis": job.get("analysis") or {}
    })


# =========================================================
# RESUME TEXT -> SKILL FALLBACK
# =========================================================

def _dedupe_skill_names(values):
    """Normalize the final skill list while preserving provider order."""
    result = []
    seen = set()

    def add(value):
        if value is None:
            return
        if isinstance(value, (list, tuple, set)):
            for item in value:
                add(item)
            return
        if isinstance(value, dict):
            name = value.get("name") or value.get("skill") or value.get("title") or value.get("label")
            if name:
                add(name)
            return
        text = str(value).strip(" \t\r\n-–—•*")
        if not text or len(text) > 100:
            return
        key = re.sub(r"\s+", " ", text).casefold()
        if key not in seen:
            seen.add(key)
            result.append(re.sub(r"\s+", " ", text))

    add(values)
    return result[:40]


def _resume_text_for_skill_detection(filename, file_bytes):
    """Extract as much usable resume text as possible for skill detection.

    Resumes are often formatted with tables or are scanned/image PDFs. The old
    extractor only read PDF text and DOCX paragraphs, so a valid second resume
    could produce an empty string even though it visibly contained skills.
    """
    name = str(filename or "").lower()
    text_parts = []

    try:
        if name.endswith(".pdf"):
            reader = PdfReader(io.BytesIO(file_bytes))
            for page in reader.pages:
                text_parts.append(page.extract_text() or "")
            text = "\n".join(text_parts).strip()

            # OCR fallback for scanned/image-only PDFs. Only use OCR when the
            # normal text layer is effectively empty, keeping normal resumes fast.
            if len(re.sub(r"\s+", "", text)) < 40:
                try:
                    import fitz  # PyMuPDF
                    import pytesseract
                    from PIL import Image
                    import io as _io
                    pdf = fitz.open(stream=file_bytes, filetype="pdf")
                    ocr_parts = []
                    for page in pdf:
                        pix = page.get_pixmap(matrix=fitz.Matrix(1.7, 1.7), alpha=False)
                        image = Image.open(_io.BytesIO(pix.tobytes("png")))
                        ocr_parts.append(pytesseract.image_to_string(image))
                    ocr_text = "\n".join(ocr_parts).strip()
                    if len(ocr_text) > len(text):
                        text = ocr_text
                except Exception as ocr_error:
                    print("Resume OCR fallback skipped:", ocr_error)

            return text

        if name.endswith(".docx"):
            document = Document(io.BytesIO(file_bytes))
            # Normal paragraphs.
            text_parts.extend(p.text for p in document.paragraphs if p.text.strip())
            # Skills are very commonly stored in DOCX tables.
            for table in document.tables:
                for row in table.rows:
                    text_parts.append(" | ".join(cell.text for cell in row.cells))
            return "\n".join(text_parts).strip()

    except Exception as error:
        print("Resume text extraction for skills failed:", error)

    return ""


def _fallback_detect_skills_from_resume_text(text_value):
    # Detect explicit, common resume skills without inventing unrelated skills.
    text_value = str(text_value or "")
    if not text_value.strip():
        return []

    # Prefer the Technical Skills / Skills section so project prose does not
    # accidentally become a detected skill.
    section_text = text_value
    section_match = re.search(
        r"(?:technical\s+skills?|skills?)\s*:?\s*(.*?)(?="
        r"\n\s*(?:key\s+strengths?|soft\s+skills?|area\s+of\s+interest|"
        r"areas\s+of\s+interest|education|experience|projects?|certification|"
        r"certifications?)\b|$)",
        text_value,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if section_match:
        section_text = section_match.group(1)

    catalog = [
        ("JavaScript", r"\b(?:javascript|java\s*script|js)\b"),
        ("TypeScript", r"\b(?:typescript|ts)\b"),
        ("Python", r"\bpython\b"), ("Java", r"\bjava\b"),
        ("C++", r"\bc\s*\+\s*\+\b"), ("C#", r"\bc#\b|\bcsharp\b"),
        ("C", r"(?<![A-Za-z])c(?![A-Za-z])"), ("Go", r"\b(?:golang|go)\b"),
        ("Rust", r"\brust\b"), ("PHP", r"\bphp\b"), ("Ruby", r"\bruby\b"),
        ("Kotlin", r"\bkotlin\b"), ("Swift", r"\bswift\b"), ("Dart", r"\bdart\b"),
        ("HTML", r"\bhtml(?:5)?\b"), ("CSS", r"\bcss(?:3)?\b"),
        ("Bootstrap", r"\bbootstrap\b"), ("Tailwind CSS", r"\btailwind(?:\s+css)?\b"),
        ("Sass", r"\b(?:sass|scss)\b"), ("SQL", r"\bsql\b"),
        ("MySQL", r"\bmysql\b"), ("PostgreSQL", r"\bpostgres(?:ql)?\b"),
        ("SQLite", r"\bsqlite\b"), ("Oracle", r"\boracle\b"),
        ("Microsoft SQL Server", r"\b(?:mssql|sql\s+server)\b"),
        ("MongoDB", r"\bmongodb\b"), ("Redis", r"\bredis\b"),
        ("Firebase", r"\bfirebase\b"), ("React", r"\breact(?:\.js|js)?\b"),
        ("Next.js", r"\bnext(?:\.js|js)\b"), ("Vue.js", r"\bvue(?:\.js|js)?\b"),
        ("Angular", r"\bangular\b"), ("Node.js", r"\bnode(?:\.js|js)\b"),
        ("Express.js", r"\bexpress(?:\.js|js)?\b"), ("Django", r"\bdjango\b"),
        ("Flask", r"\bflask\b"), ("FastAPI", r"\bfastapi\b"),
        ("Spring Boot", r"\bspring\s*boot\b"), ("Laravel", r"\blaravel\b"),
        (".NET", r"(?<![A-Za-z])\.net\b|\bdotnet\b"), ("ASP.NET", r"\basp\.?net\b"),
        ("Git", r"(?<![A-Za-z])git(?![A-Za-z])"), ("GitHub", r"\bgithub\b"),
        ("GitLab", r"\bgitlab\b"), ("Bitbucket", r"\bbitbucket\b"),
        ("Docker", r"\bdocker\b"), ("Kubernetes", r"\bkubernetes|k8s\b"),
        ("Jenkins", r"\bjenkins\b"), ("CI/CD", r"\bci\s*/\s*cd\b|\bcontinuous\s+(?:integration|delivery)\b"),
        ("AWS", r"\baws\b|amazon\s+web\s+services"), ("Azure", r"\bazure\b"),
        ("GCP", r"\bgcp\b|google\s+cloud"), ("Linux", r"\blinux\b"),
        ("Windows", r"\bwindows\b"), ("REST API", r"\brest(?:ful)?\s*(?:api|apis)\b"),
        ("GraphQL", r"\bgraphql\b"), ("Postman", r"\bpostman\b"),
        ("Machine Learning", r"\bmachine\s+learning\b"), ("Deep Learning", r"\bdeep\s+learning\b"),
        ("Artificial Intelligence", r"\b(?:artificial\s+intelligence|\bai\b)"),
        ("NLP", r"\bnlp|natural\s+language\s+processing\b"),
        ("Computer Vision", r"\bcomputer\s+vision\b"), ("TensorFlow", r"\btensorflow\b"),
        ("PyTorch", r"\bpytorch\b"), ("Keras", r"\bkeras\b"), ("NumPy", r"\bnumpy\b"),
        ("Pandas", r"\bpandas\b"), ("Scikit-learn", r"\bscikit[-\s]?learn\b"),
        ("Matplotlib", r"\bmatplotlib\b"), ("Seaborn", r"\bseaborn\b"),
        ("Data Analysis", r"\bdata\s+analysis\b"), ("Data Science", r"\bdata\s+science\b"),
        ("Data Visualization", r"\bdata\s+visuali[sz]ation\b"), ("Power BI", r"\bpower\s*bi\b"),
        ("Tableau", r"\btableau\b"), ("Excel", r"\b(?:microsoft\s+)?excel\b"),
        ("PowerPoint", r"\b(?:microsoft\s+)?powerpoint\b"), ("Figma", r"\bfigma\b"),
        ("UI/UX", r"\bui\s*/?\s*ux\b|user\s+interface|user\s+experience"),
        ("Adobe Photoshop", r"\bphotoshop\b"), ("Adobe Illustrator", r"\billustrator\b"),
        ("Jira", r"\bjira\b"), ("Confluence", r"\bconfluence\b"),
        ("Agile", r"\bagile\b"), ("Scrum", r"\bscrum\b"),
        ("OOP", r"\b(?:oops?|object[-\s]?oriented\s+programming)\b"),
        ("DSA", r"\b(?:dsa|data\s+structures?(?:\s+and\s+algorithms?)?|algorithms?)\b"),
        ("Problem Solving", r"\bproblem[-\s]+solving\b"), ("Communication", r"\bcommunication\s+skills?\b"),
        ("Leadership", r"\bleadership\b"), ("Teamwork", r"\bteamwork|team\s+collaboration\b"),
    ]

    def scan(source_text):
        found = []
        seen = set()
        for label, pattern in catalog:
            if re.search(pattern, source_text, flags=re.IGNORECASE):
                key = label.casefold()
                if key not in seen:
                    seen.add(key)
                    found.append(label)
        return found

    # First prefer an explicit Skills/Technical Skills section.
    found = scan(section_text)

    # Some perfectly valid resumes do not have a heading that matches the
    # section pattern above (for example, skills may be listed under
    # "Technology", "Core Competencies", "Tools", or inside project bullets).
    # If the section scan found nothing, scan the complete extracted resume
    # text. This keeps a second/ differently formatted resume from becoming
    # detectedSkills=[] merely because its headings differ.
    if not found and section_text != text_value:
        found = scan(text_value)

    return found[:40]


# =========================================================
# RESUME ANALYSIS
# =========================================================

ROLE_SKILL_PROFILES = [
    ("Cloud Developer", ["AWS", "Linux", "Docker", "Kubernetes", "Terraform", "Git", "REST API", "Python"]),
    ("Cloud Engineer", ["AWS", "Linux", "Networking", "Docker", "Kubernetes", "Terraform", "Git", "IAM"]),
    ("Software Developer", ["Python", "Java", "JavaScript", "SQL", "Git", "GitHub", "REST API", "Problem Solving"]),
    ("DevOps Engineer", ["Linux", "Git", "Docker", "Kubernetes", "CI/CD", "AWS", "Terraform", "Networking"]),
    ("Cybersecurity Analyst", ["Linux", "Networking", "TCP/IP", "SIEM", "IAM", "OWASP", "Active Directory", "Python"]),
    ("Data Analyst", ["Python", "SQL", "Pandas", "Excel", "Power BI", "Tableau", "Data Analysis", "Statistics"]),
    ("Data Scientist", ["Python", "SQL", "Pandas", "NumPy", "Statistics", "Machine Learning", "Deep Learning", "TensorFlow", "PyTorch", "Data Analysis"]),
    ("AI/ML Engineer", ["Python", "NumPy", "Pandas", "Machine Learning", "Deep Learning", "TensorFlow", "PyTorch", "Git", "Docker", "REST API"]),
    ("Database Administrator", ["SQL", "PostgreSQL", "Linux", "Git", "Python", "Problem Solving"]),
    ("UI/UX Designer", ["Figma", "UI/UX", "Communication", "Problem Solving"]),
    ("Business Analyst", ["SQL", "Excel", "Power BI", "Tableau", "Data Analysis", "Communication", "Problem Solving"]),
    ("Network Engineer", ["Networking", "TCP/IP", "Linux", "Python", "AWS", "Problem Solving"]),
    ("Frontend Developer", ["HTML", "CSS", "JavaScript", "React", "Git", "REST API"]),
    ("Backend Developer", ["Python", "Java", "SQL", "REST API", "Git", "Node.js"]),
    ("Cloud DevOps", ["AWS", "Linux", "Docker", "Kubernetes", "Terraform", "Git", "CI/CD", "Networking"]),
    ("Cyber Security", ["Linux", "Networking", "TCP/IP", "SIEM", "IAM", "OWASP", "Active Directory", "Python"]),
]

SKILL_ALIASES = {
    "cybersecurity": ["cybersecurity", "cyber security", "information security", "infosec"],
    "networksecurity": ["network security", "networking security"],
    "informationsecurity": ["information security", "cybersecurity", "cyber security", "infosec"],
    "applicationsecurity": ["application security", "app security", "applicationsec"],
    "javascript": ["javascript", "java script", "js"],
    "typescript": ["typescript", "type script", "ts"],
    "python": ["python", "python3"],
    "sql": ["sql", "structured query language"],
    "react": ["react", "reactjs", "react.js"],
    "nodejs": ["node.js", "nodejs", "node js"],
    "nextjs": ["next.js", "nextjs", "next js"],
    "vuejs": ["vue.js", "vuejs", "vue js"],
    "postgresql": ["postgresql", "postgres", "postgre sql"],
    "mongodb": ["mongodb", "mongo db", "mongo"],
    "restapi": ["rest api", "restful api", "restful services", "api development"],
    "machinelearning": ["machine learning", "machine-learning", "ml"],
    "deeplearning": ["deep learning", "deep-learning", "dl"],
    "scikitlearn": ["scikit-learn", "scikit learn", "sklearn"],
    "uiux": ["ui/ux", "ui ux", "user experience", "user interface"],
    "iam": ["iam", "identity and access management", "identity access management"],
    "siem": ["siem", "security information and event management"],
    "soc": ["soc", "security operations center", "security operations centre"],
    "owasp": ["owasp", "owasp top 10"],
    "tcpip": ["tcp/ip", "tcp ip", "tcp", "ip networking"],
    "activedirectory": ["active directory", "ad"],
    "cicd": ["ci/cd", "ci cd", "continuous integration", "continuous delivery"],
}

def _normalize_skill_key(val):
    return re.sub(r"[^a-z0-9]+", "", str(val or "").lower()).strip()

def _skill_search_keys(skill):
    raw = str(skill or "").strip()
    k = _normalize_skill_key(raw)
    aliases = SKILL_ALIASES.get(k, [])
    keys = {k}
    for a in aliases:
        ak = _normalize_skill_key(a)
        if ak:
            keys.add(ak)
    return keys

def _infer_career_from_skills(skills):
    """Deterministically infer the genuine best-matching career role and match percentage from detected skills.
    Uses the exact same role profiles, skill normalization, and percentage formula as Skill Gap Analysis.
    Returns (role_name, match_percentage) or ("", None)."""
    detected = list(skills) if isinstance(skills, (list, tuple)) else []
    if not detected:
        return "", None

    resume_keys = set()
    for s in detected:
        k = _normalize_skill_key(s)
        if k:
            resume_keys.add(k)
            for ak in _skill_search_keys(s):
                resume_keys.add(ak)

    def is_match(req_skill):
        return any(rk in resume_keys for rk in _skill_search_keys(req_skill))

    scored = []
    for display_name, req_skills in ROLE_SKILL_PROFILES:
        if not req_skills:
            continue
        matched = sum(1 for req in req_skills if is_match(req))
        match_pct = round((matched / len(req_skills)) * 100)
        scored.append((match_pct, matched, display_name))

    # Sort descending by match_pct, then display_name ascending (localeCompare)
    scored.sort(key=lambda x: (-x[0], x[2]))

    best_match_pct, best_matched, best_name = scored[0]
    if best_matched > 0:
        return best_name, best_match_pct
    return "", None


@app.route(
    "/api/resume/analyze",
    methods=["POST", "OPTIONS"]
)
def analyze_resume():
    if request.method == "OPTIONS":
        return ("", 204)

    if "resume" not in request.files:
        return jsonify({"success": False, "message": "Resume file is required."}), 400

    file = request.files["resume"]
    if not file or not file.filename:
        return jsonify({"success": False, "message": "Please select a resume."}), 400

    original_name = file.filename
    try:
        file_bytes = file.read()
    except Exception:
        return jsonify({"success": False, "message": "Could not read uploaded resume file."}), 400

    is_valid, err_msg = _validate_resume_format(original_name, file_bytes)
    if not is_valid:
        return jsonify({"success": False, "message": err_msg, "error": err_msg}), 400

    try:

        language = (request.form.get("language") or "en").strip().lower()[:5]

        # The ATS score and structured resume parsing run in parallel. This keeps
        # real-data extraction fast without removing the parser that supplies the
        # user's actual skills, experience and location.
        def get_ats():
            return _evalcv_post_file(
                "/score-ats", original_name, file_bytes, {"language": language}
            )

        def get_parse():
            return _evalcv_post_file(
                "/parse", original_name, file_bytes, {"language": language}
            )

        ats_data = None
        parsed_data = None
        errors = []

        # Only call EvalCV when an API key is available.  If the provider is
        # down, timed out, or returns an unexpected payload, continue with the
        # same uploaded resume instead of failing the whole browser flow.
        if EVALCV_API_KEY:
            with ThreadPoolExecutor(max_workers=2) as pool:
                future_ats = pool.submit(get_ats)
                future_parse = pool.submit(get_parse)

                try:
                    ats_data = future_ats.result()
                except HTTPError as error:
                    detail = error.read().decode("utf-8", errors="replace")[:500]
                    errors.append(f"ATS HTTP {error.code}: {detail}")
                except Exception as error:
                    errors.append(f"ATS error: {error}")

                try:
                    parsed_data = future_parse.result()
                except HTTPError as error:
                    detail = error.read().decode("utf-8", errors="replace")[:500]
                    errors.append(f"Parser HTTP {error.code}: {detail}")
                except Exception as error:
                    errors.append(f"Parser error: {error}")
        else:
            errors.append("EVALCV_API_KEY is not configured")

        provider_ats_score = _find_score(ats_data) if ats_data is not None else None

        # Skill detection is the critical output for the CareerAI flow.
        # Build one canonical list from reliable parser output and local text
        # extraction, but never trust a provider skill that has no evidence in
        # the uploaded resume. This prevents false positives such as GCP being
        # returned when the resume only mentions cloud computing.
        detected = _extract_skills_from_evalcv(parsed_data or {})
        if not detected:
            detected = _extract_skills_from_skill_endpoint(parsed_data or {})

        resume_text = _resume_text_for_skill_detection(original_name, file_bytes)
        local_detected = _fallback_detect_skills_from_resume_text(resume_text) if resume_text.strip() else []

        def _skill_is_evidenced(skill, text):
            if not text.strip():
                return False
            raw = str(skill or '').strip()
            if not raw:
                return False
            low = re.sub(r'\s+', ' ', raw.casefold())
            # Common equivalent spellings/abbreviations.
            aliases = {
                'gcp': [r'\bgcp\b', r'google\s+cloud'],
                'aws': [r'\baws\b', r'amazon\s+web\s+services'],
                'javascript': [r'\bjavascript\b', r'java\s*script'],
                'typescript': [r'\btypescript\b'],
                'html': [r'\bhtml(?:5)?\b'],
                'css': [r'\bcss(?:3)?\b'],
                'node.js': [r'\bnode(?:\.js|js)\b'],
                'machine learning': [r'\bmachine\s+learning\b'],
                'deep learning': [r'\bdeep\s+learning\b'],
                'artificial intelligence': [r'\bartificial\s+intelligence\b'],
                'ui/ux': [r'\bui\s*/?\s*ux\b', r'user\s+interface', r'user\s+experience'],
                'teamwork': [r'\bteamwork\b', r'\bteam\s+collaboration\b'],
                'problem solving': [r'\bproblem[-\s]+solving\b'],
            }
            patterns = aliases.get(low) or [re.escape(low).replace(r'\ ', r'\s+')]
            return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns)

        if resume_text.strip():
            detected = [skill for skill in detected if _skill_is_evidenced(skill, resume_text)]

        # Ask EvalCV's dedicated skills endpoint when we have text, the
        # parser response did not already provide skills, and previous calls succeeded.
        # If it fails or the monthly quota is exhausted, local detection still works.
        global _EVALCV_SKILLS_UNAVAILABLE
        has_perm_error = any("403" in str(e) or "INSUFFICIENT" in str(e) or "401" in str(e) for e in errors)
        provider_detected = []
        if resume_text.strip() and EVALCV_API_KEY and not detected and not errors and not has_perm_error and not _EVALCV_SKILLS_UNAVAILABLE:
            try:
                skills_data = _evalcv_post_json(
                    "/skills",
                    {
                        "text": resume_text[:50000],
                        "language": language
                    }
                )
                provider_detected = _extract_skills_from_skill_endpoint(skills_data or {})
            except HTTPError as skill_error:
                detail = skill_error.read().decode("utf-8", errors="replace")[:500]
                print("EvalCV /skills fallback HTTP error:", skill_error.code, detail)
                if skill_error.code in (401, 403) or "INSUFFICIENT" in detail:
                    _EVALCV_SKILLS_UNAVAILABLE = True
            except Exception as skill_error:
                print("EvalCV /skills fallback error:", skill_error)

        if resume_text.strip():
            provider_detected = [skill for skill in provider_detected if _skill_is_evidenced(skill, resume_text)]
        detected = _dedupe_skill_names(detected + provider_detected + local_detected)

        # Never send a numeric-only skill count when the actual list is empty.
        # The frontend and Skill Gap page consume this canonical list.
        detected = _dedupe_skill_names(detected)

        experience = []
        location = ""
        if isinstance(parsed_data, dict):
            raw_experience = parsed_data.get("experience") or []
            if isinstance(raw_experience, list):
                experience = [x for x in raw_experience if isinstance(x, dict)][:20]

            personal = parsed_data.get("personal_info") or {}
            if isinstance(personal, dict):
                location = str(
                    personal.get("location")
                    or personal.get("city")
                    or ""
                ).strip()
            if not location:
                location = str(parsed_data.get("location") or "").strip()

        # If EvalCV did not return a usable ATS score (or returned 0 for a
        # resume that contains real content), calculate a deterministic local
        # score from the same uploaded resume. This keeps ATS scoring working
        # for every PDF/DOCX/TXT even when the external score endpoint is
        # unavailable or changes its response shape.
        local_score, local_breakdown = _local_ats_score(
            resume_text, detected, experience, parsed_data
        )
        ats_score = provider_ats_score if provider_ats_score not in (None, 0) else local_score

        # ATS findings are provider data; no invented fixes.
        ats_breakdown = {}
        missing_sections = []
        if isinstance(ats_data, dict):
            raw_breakdown = ats_data.get("breakdown")
            if isinstance(raw_breakdown, dict):
                ats_breakdown = {
                    str(k): v for k, v in raw_breakdown.items()
                    if isinstance(v, (int, float))
                }
            raw_missing = ats_data.get("missing_sections")
            if isinstance(raw_missing, list):
                missing_sections = [str(x) for x in raw_missing if str(x).strip()][:30]

        if not ats_breakdown:
            ats_breakdown = local_breakdown

        improvements = []
        for section in missing_sections:
            lower = section.lower()
            if "professional links" in lower:
                improvements.append(
                    "Add your real LinkedIn, portfolio, GitHub, or other professional link if you have one."
                )
            elif "experience section" in lower:
                improvements.append(
                    "Add an Experience section containing your real work, internship, training, or project experience. Do not add made-up experience."
                )
            else:
                improvements.append(
                    f"Add or complete the {section} section using information that is true for you."
                )

        # Build a job query only from skills/experience actually extracted from the resume.
        experience_titles = []
        for item in experience:
            title = item.get("title") or item.get("role") or item.get("position")
            if title:
                experience_titles.append(str(title).strip())

        primary_role = experience_titles[0] if experience_titles else ""
        inferred_career, career_match_score = _infer_career_from_skills(detected)
        recommended_career = inferred_career or primary_role
        skill_terms = [s.strip() for s in detected if str(s).strip()][:4]
        query_parts = []
        if recommended_career:
            query_parts.append(recommended_career)
        elif primary_role:
            query_parts.append(primary_role)
        query_parts.extend(skill_terms[:3])
        job_query = " ".join(dict.fromkeys(query_parts)).strip()

        recommended_jobs = []
        job_error = ""
        if job_query:
            try:
                def search_jobs(q):
                    payload = fetch_adzuna_jobs(
                        query=q,
                        location=location,
                        page=1,
                        results_per_page=5
                    )
                    return payload.get("results", []) if isinstance(payload, dict) else []

                raw_jobs = []
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(search_jobs, job_query)
                    try:
                        raw_jobs = future.result(timeout=1.5)
                    except Exception as error:
                        job_error = str(error)

                seen = set()
                for raw in raw_jobs:
                    if not isinstance(raw, dict):
                        continue
                    jid = str(raw.get("id") or raw.get("redirect_url") or "")
                    if jid in seen:
                        continue
                    seen.add(jid)
                    normalized = normalize_adzuna_job(raw)
                    if normalized.get("applyUrl"):
                        recommended_jobs.append(normalized)
                    if len(recommended_jobs) >= 5:
                        break
            except Exception as error:
                job_error = str(error)
        else:
            job_error = "No skills or experience title were extracted, so no job search was performed."

        summary = (
            "CareerAI extracted the skills and experience returned by the resume parser. "
            f"{len(recommended_jobs)} live job listing(s) were found from Adzuna using those extracted terms."
            if recommended_jobs
            else "CareerAI extracted the available resume data, but no live job listings could be matched from the extracted skills/experience."
        )

        provider_status = "EvalCV" if (ats_data is not None or parsed_data is not None) else "Local resume extraction"

        analysis_obj = {
            "fileName": original_name,
            "score": ats_score,
            "atsScore": ats_score,
            "careerMatch": career_match_score,
            "skillsDetected": len(detected),
            "detectedSkills": detected,
            "missingSkills": [],
            "recommendedCareer": recommended_career,
            "strengths": [],
            "improvements": improvements,
            "summary": summary,
            "atsBreakdown": ats_breakdown,
            "missingSections": missing_sections,
            "analyzedAt": datetime.now().isoformat(),
            "analysisProvider": provider_status,
            "analysisEndpoint": (
                "ATS analysis" if provider_ats_score not in (None, 0)
                else "Local ATS fallback"
            ),
            "analysisModel": "CareerAI ATS",
            "profileProvider": "CareerAI Resume Parser",
            "profileEndpoint": "Resume parser",
            "externalScore": ats_score,
            "jobSearch": {
                "query": job_query,
                "location": location,
                "source": "Adzuna",
                "count": len(recommended_jobs),
                "error": job_error if not recommended_jobs else ""
            },
            "recommendedJobs": recommended_jobs
        }

        req_user_id = (request.form.get("userId") or request.args.get("userId") or "").strip()
        if req_user_id.isdigit():
            try:
                conn = get_db()
                row = conn.execute("SELECT resume_state FROM users WHERE id = ?", (int(req_user_id),)).fetchone()
                prev_state = {}
                if row and row["resume_state"]:
                    try:
                        prev_state = json.loads(row["resume_state"] or "{}")
                        if not isinstance(prev_state, dict):
                            prev_state = {}
                    except Exception:
                        prev_state = {}
                resume_state = {
                    "uploaded": True,
                    "fileName": original_name,
                    "analyzed": True,
                    "analysis": analysis_obj,
                    "resumeMeta": prev_state.get("resumeMeta") if isinstance(prev_state.get("resumeMeta"), dict) else None,
                    "resumeDataUrl": prev_state.get("resumeDataUrl") if isinstance(prev_state.get("resumeDataUrl"), str) else "",
                    "updatedAt": analysis_obj["analyzedAt"]
                }
                conn.execute(
                    "UPDATE users SET resume_state = ?, skillgap_state = '{}' WHERE id = ?",
                    (json.dumps(resume_state), int(req_user_id))
                )
                conn.commit()
                conn.close()
            except Exception:
                pass

        return jsonify({
            "success": True,
            "message": "CareerAI resume analysis completed.",
            "analysis": analysis_obj
        })

    except Exception as error:
        print("Resume analysis error:", error)
        return jsonify({"success": False, "message": "Unable to analyze the resume."}), 500


# =========================================================
# USER RESUME, SKILL GAP & RECOMMENDATION STATE APIS
# =========================================================

@app.route("/api/resume-analysis/<int:user_id>", methods=["GET", "POST", "DELETE", "OPTIONS"])
def user_resume_analysis_state(user_id):
    if request.method == "OPTIONS":
        return ("", 204)

    conn = get_db()
    user = conn.execute("SELECT id, resume_state FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        conn.close()
        return jsonify({"success": False, "message": "User not found."}), 404

    if request.method == "DELETE":
        conn.execute(
            "UPDATE users SET resume_state = '{}', skillgap_state = '{}' WHERE id = ?",
            (user_id,)
        )
        conn.commit()
        conn.close()
        return jsonify({"success": True, "uploaded": False, "analyzed": False, "analysis": None})

    try:
        existing_state = json.loads(user["resume_state"] or "{}")
        if not isinstance(existing_state, dict):
            existing_state = {}
    except Exception:
        existing_state = {}

    if request.method == "POST":
        data = request.get_json() or {}
        resume_meta = data.get("resumeMeta") if isinstance(data.get("resumeMeta"), dict) else existing_state.get("resumeMeta")
        resume_data_url = data.get("resumeDataUrl") if isinstance(data.get("resumeDataUrl"), str) and data.get("resumeDataUrl") else (existing_state.get("resumeDataUrl") or "")
        uploaded = bool(data.get("uploaded", bool(resume_meta) or existing_state.get("uploaded", False)))
        analyzed = bool(data.get("analyzed", False))
        analysis = data.get("analysis") if isinstance(data.get("analysis"), dict) else None
        if analysis is None and (
            data.get("atsScore") is not None
            or data.get("score") is not None
            or isinstance(data.get("detectedSkills"), list)
        ):
            analysis = data
        if analysis is None and data.get("analyzed") is None and isinstance(existing_state.get("analysis"), dict):
            analysis = existing_state.get("analysis")
            analyzed = bool(existing_state.get("analyzed", True))
        if analysis and not analyzed and data.get("analyzed") is not False:
            analyzed = True
            uploaded = True
        file_name = str(
            data.get("fileName")
            or (resume_meta or {}).get("name")
            or (analysis or {}).get("fileName")
            or existing_state.get("fileName")
            or ""
        ).strip()

        comparable_existing = {k: v for k, v in existing_state.items() if k != "updatedAt"}
        comparable_new = {
            "uploaded": uploaded,
            "fileName": file_name,
            "analyzed": analyzed,
            "analysis": analysis if analyzed else None,
            "resumeMeta": resume_meta if isinstance(resume_meta, dict) else None,
            "resumeDataUrl": resume_data_url or ""
        }

        if comparable_existing != comparable_new:
            state = {
                **comparable_new,
                "updatedAt": datetime.now().isoformat()
            }
            if data.get("analyzed") is False:
                conn.execute(
                    "UPDATE users SET resume_state = ?, skillgap_state = '{}' WHERE id = ?",
                    (json.dumps(state), user_id)
                )
            else:
                conn.execute(
                    "UPDATE users SET resume_state = ? WHERE id = ?",
                    (json.dumps(state), user_id)
                )
            conn.commit()
        else:
            state = existing_state

        conn.close()
        score = (analysis or {}).get("score") if analyzed and analysis else None
        if score is None and analyzed and analysis:
            score = analysis.get("atsScore")
        return jsonify({
            "success": True,
            "uploaded": uploaded,
            "fileName": file_name,
            "analyzed": analyzed,
            "score": score,
            "analysis": analysis if analyzed else None,
            "resumeMeta": comparable_new["resumeMeta"],
            "resumeDataUrl": comparable_new["resumeDataUrl"]
        })

    conn.close()
    state = existing_state
    uploaded = bool(state.get("uploaded", False))
    analyzed = bool(state.get("analyzed", False))
    analysis = state.get("analysis") if (analyzed and isinstance(state.get("analysis"), dict)) else None
    resume_meta = state.get("resumeMeta") if isinstance(state.get("resumeMeta"), dict) else None
    resume_data_url = state.get("resumeDataUrl") if isinstance(state.get("resumeDataUrl"), str) else ""
    file_name = str(state.get("fileName") or (resume_meta or {}).get("name") or (analysis or {}).get("fileName") or "").strip()
    score = (analysis or {}).get("score") if analysis else None
    if score is None and analysis:
        score = analysis.get("atsScore")

    return jsonify({
        "success": True,
        "uploaded": uploaded,
        "fileName": file_name,
        "analyzed": analyzed,
        "score": score,
        "analysis": analysis,
        "resumeMeta": resume_meta,
        "resumeDataUrl": resume_data_url,
        "updatedAt": state.get("updatedAt") or ""
    })


@app.route("/api/skill-gap-state/<int:user_id>", methods=["GET", "POST", "DELETE", "OPTIONS"])
def user_skill_gap_state(user_id):
    if request.method == "OPTIONS":
        return ("", 204)

    conn = get_db()
    user = conn.execute("SELECT id, skillgap_state, resume_state FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        conn.close()
        return jsonify({"success": False, "message": "User not found."}), 404

    if request.method == "DELETE":
        conn.execute("UPDATE users SET skillgap_state = '{}' WHERE id = ?", (user_id,))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "hasAnalysis": False, "state": None})

    try:
        existing_state = json.loads(user["skillgap_state"] or "{}")
        if not isinstance(existing_state, dict):
            existing_state = {}
    except Exception:
        existing_state = {}

    if request.method == "POST":
        data = request.get_json() or {}
        role_val = str(data.get("role") or data.get("selectedRole") or "").strip()
        detected_val = data.get("detectedSkills") if isinstance(data.get("detectedSkills"), list) else (
            data.get("resumeSkills") if isinstance(data.get("resumeSkills"), list) else []
        )
        matched_val = data.get("matchedSkills") if isinstance(data.get("matchedSkills"), list) else []
        gaps_val = data.get("gaps") if isinstance(data.get("gaps"), list) else (
            data.get("skillGaps") if isinstance(data.get("skillGaps"), list) else []
        )
        missing_val = data.get("missingSkills") if isinstance(data.get("missingSkills"), list) else gaps_val
        required_val = data.get("requiredSkills") if isinstance(data.get("requiredSkills"), list) else []
        coverage_val = str(
            data.get("coverage")
            if data.get("coverage") is not None
            else (f"{data.get('coveragePercent')}%" if data.get("coveragePercent") is not None else "—")
        )
        comparable_new = {
            "userId": user_id,
            "role": role_val,
            "selectedRole": role_val,
            "detectedSkills": detected_val,
            "resumeSkills": detected_val,
            "matchedSkills": matched_val,
            "gaps": gaps_val,
            "skillGaps": gaps_val,
            "missingSkills": missing_val,
            "requiredSkills": required_val,
            "requiredCount": int(data.get("requiredCount") or len(required_val) or 0),
            "coverage": coverage_val,
            "coveragePercent": data.get("coveragePercent"),
            "roleOptions": data.get("roleOptions") if isinstance(data.get("roleOptions"), list) else [],
            "resumeAnalyzedAt": str(data.get("resumeAnalyzedAt") or ""),
            "resumeFileName": str(data.get("resumeFileName") or "")
        }
        comparable_existing = {k: v for k, v in existing_state.items() if k != "analyzedAt"}

        if comparable_existing != comparable_new:
            state = {
                **comparable_new,
                "analyzedAt": str(data.get("analyzedAt") or datetime.now().isoformat())
            }
            conn.execute(
                "UPDATE users SET skillgap_state = ? WHERE id = ?",
                (json.dumps(state), user_id)
            )
            conn.commit()
        else:
            state = existing_state

        conn.close()
        return jsonify({"success": True, "hasAnalysis": bool(state.get("role") and state.get("detectedSkills")), "state": state})

    conn.close()
    state = existing_state
    has_analysis = bool(state.get("role") and isinstance(state.get("detectedSkills"), list) and len(state.get("detectedSkills")) > 0)
    return jsonify({
        "success": True,
        "hasAnalysis": has_analysis,
        "state": state if has_analysis else None,
        "roleOptions": state.get("roleOptions") if isinstance(state.get("roleOptions"), list) else []
    })


@app.route("/api/skill-gap-live/<int:user_id>", methods=["POST", "OPTIONS"])
def user_skill_gap_live(user_id):
    if request.method == "OPTIONS":
        return ("", 204)

    conn = get_db()
    user = conn.execute("SELECT id, skillgap_state FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    if not user:
        return jsonify({"success": False, "message": "User not found."}), 404

    try:
        state = json.loads(user["skillgap_state"] or "{}")
        if not isinstance(state, dict):
            state = {}
    except Exception:
        state = {}

    return jsonify({
        "success": True,
        "role": state.get("role") or "",
        "gaps": state.get("gaps") if isinstance(state.get("gaps"), list) else [],
        "matchedSkills": state.get("matchedSkills") if isinstance(state.get("matchedSkills"), list) else [],
        "listings": []
    })


@app.route("/api/recommendation-state/<int:user_id>", methods=["GET", "POST", "DELETE", "OPTIONS"])
def user_recommendation_state(user_id):
    if request.method == "OPTIONS":
        return ("", 204)

    conn = get_db()
    user = conn.execute("SELECT id, recommendation_state FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        conn.close()
        return jsonify({"success": False, "message": "User not found."}), 404

    if request.method == "DELETE":
        conn.execute("UPDATE users SET recommendation_state = '{}' WHERE id = ?", (user_id,))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "hasSearched": False, "state": None})

    try:
        existing_state = json.loads(user["recommendation_state"] or "{}")
        if not isinstance(existing_state, dict):
            existing_state = {}
    except Exception:
        existing_state = {}

    if request.method == "POST":
        data = request.get_json() or {}
        comparable_existing = {k: v for k, v in existing_state.items() if k not in ("savedAt", "updatedAt")}
        comparable_new = {k: v for k, v in data.items() if k not in ("savedAt", "updatedAt")}
        if comparable_existing != comparable_new:
            conn.execute(
                "UPDATE users SET recommendation_state = ? WHERE id = ?",
                (json.dumps(data), user_id)
            )
            conn.commit()
        conn.close()
        return jsonify({"success": True, "hasSearched": bool(data.get("hasSearched")), "state": data})

    conn.close()
    state = existing_state
    return jsonify({
        "success": True,
        "hasSearched": bool(state.get("hasSearched")),
        "state": state if state else None
    })


# =========================================================
# LIVE CAREER ROADMAP / SKILL GAP
# =========================================================

@app.route("/api/career-insights/<int:user_id>", methods=["GET"])
def career_insights(user_id):
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not openai_key:
        return jsonify({"success": False, "message": "Career AI API is not configured. Add OPENAI_API_KEY to .env."}), 503

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    if not user:
        return jsonify({"success": False, "message": "User not found."}), 404

    career = (user["career_interest"] or "").strip()
    location = (user["location"] or "").strip()
    skills = (user["skills"] or "").strip()
    if not career:
        return jsonify({"success": False, "message": "Add a career interest to your profile first."}), 400

    try:
        live = fetch_adzuna_jobs(career, location, page=1, results_per_page=20)
        listings = live.get("results", [])[:20]
    except Exception as error:
        return jsonify({"success": False, "message": f"Live job data is unavailable: {error}"}), 502

    job_context = []
    for job in listings:
        job_context.append({
            "title": job.get("title", ""),
            "company": (job.get("company") or {}).get("display_name", ""),
            "description": job.get("description", "")[:2500],
            "category": (job.get("category") or {}).get("label", "")
        })

    prompt = f"""
Create a career skill-gap and roadmap assessment for a student.
Use the user's stated career interest, current skills, and the supplied LIVE job listing descriptions only.
Do not invent a skill as being required unless it is supported by the live listings or is a clearly fundamental skill for the named role.
Return ONLY JSON:
{{"career":"","currentSkills":[],"skillGaps":[],"prioritySkills":[],"roadmap":[{{"stage":"","focus":[],"reason":""}}],"jobSignals":[]}}
User career interest: {career}
User location: {location}
Current skills: {skills}
Live listings: {json.dumps(job_context, ensure_ascii=False)[:30000]}
"""
    model = os.getenv("OPENAI_MODEL", "").strip() or "gpt-6-luna"
    payload={"model":model,"input":prompt,"temperature":0.1}
    try:
        req=Request("https://api.openai.com/v1/responses",data=json.dumps(payload).encode(),headers={"Authorization":f"Bearer {openai_key}","Content-Type":"application/json"},method="POST")
        with urlopen(req, timeout=20) as response:
            data=json.loads(response.read().decode())
        text=""
        for item in data.get("output",[]):
            for content in item.get("content",[]):
                if isinstance(content,dict) and content.get("type") in ("output_text","text"):
                    text += content.get("text","")
        text=text.strip().strip("`")
        if text.lower().startswith("json"): text=text[4:].strip()
        insight=json.loads(text)
    except Exception as error:
        print("Career insights error:",error)
        return jsonify({"success":False,"message":"Career insight service is temporarily unavailable."}),502

    return jsonify({"success":True,"source":"Adzuna + OpenAI API","career":career,"liveJobCount":len(listings),"insights":insight})



# =========================================================
# SKILL GAP CAREER CHAT
# =========================================================

SKILL_KNOWLEDGE_MAP = {
    "java": {
        "title": "Java",
        "text": "Java is a class-based, object-oriented, high-level programming language engineered around the principle of 'Write Once, Run Anywhere' via the Java Virtual Machine (JVM). It is widely used for enterprise backend architectures, large-scale financial platforms, Android mobile operating systems, distributed cloud microservices, and big data processing pipelines. Key features include static typing, automatic memory management via garbage collection, multi-threading and concurrency utilities, object-oriented principles (encapsulation, inheritance, polymorphism, interfaces), exception handling, and an extensive standard library. In production, Java programs commonly integrate with enterprise frameworks such as Spring Boot, Hibernate ORM, build systems like Maven and Gradle, and RESTful API ecosystems. For software developers, Java forms the backbone of enterprise applications where reliability, type safety, and scalability are paramount. Beginners should first master primitive data types, control flow, methods, and OOP class design, then advance to collections (List, Set, Map), generics, streams, lambda expressions, and building Spring Boot web services.",
        "source": "Oracle Java Documentation",
        "url": "https://docs.oracle.com/en/java/",
        "course_title": "Dev.java Learning Tutorials",
        "course_url": "https://dev.java/learn/"
    },
    "mysql": {
        "title": "MySQL",
        "text": "MySQL is an open-source relational database management system (RDBMS) that stores structured information in tables and utilizes Structured Query Language (SQL) for data querying and transaction management. It is one of the most widely deployed relational database engines in the world, powering web applications, content management platforms, e-commerce systems, and cloud backends. Core features include ACID transaction compliance through the InnoDB engine, primary and foreign key constraints, B-tree indexing, view definitions, stored procedures, and replication for high availability. In modern software engineering, MySQL is used to persist domain models, execute complex multi-table joins, perform aggregations, and optimize query latency using EXPLAIN execution plans. Beginners should start with table schemas, datatypes, and CRUD operations (SELECT, INSERT, UPDATE, DELETE), before learning relational joins, indexing strategies, transaction boundaries (COMMIT/ROLLBACK), and database normalization.",
        "source": "MySQL 8.4 Reference Manual",
        "url": "https://dev.mysql.com/doc/refman/8.4/en/",
        "course_title": "MySQL Tutorial & Getting Started",
        "course_url": "https://dev.mysql.com/doc/mysql-getting-started/en/"
    },
    "html": {
        "title": "HTML",
        "text": "HTML (HyperText Markup Language) is the standard markup language used to structure and convey meaning in content displayed on the World Wide Web. It organizes web documents using elements and attributes that define headings, paragraphs, navigation bars, interactive forms, tables, media embeds, and document hierarchies. Semantic HTML elements such as header, nav, main, article, section, and footer are vital for document accessibility, screen readers, search engine optimization (SEO), and maintainable page architectures. Practical HTML authoring involves creating well-formed document trees, ensuring keyboard and screen-reader accessibility, designing input forms with native validation attributes, and organizing content so CSS can style presentation and JavaScript can bind interactive behavior. Beginners should first learn document structure, text tags, links, images, and forms, then advance to semantic markup, accessibility (ARIA), and responsive media integration.",
        "source": "MDN Web Docs \u2014 HTML",
        "url": "https://developer.mozilla.org/en-US/docs/Web/HTML",
        "course_title": "MDN Structuring Web Content",
        "course_url": "https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Structuring_content"
    },
    "css": {
        "title": "CSS",
        "text": "CSS (Cascading Style Sheets) is the stylesheet language used to specify the visual presentation, formatting, and layout of documents written in HTML. CSS controls typography, color palettes, spacing, borders, shadows, animations, transitions, and multi-device responsive adaptations. Its fundamental design relies on the cascade, inheritance rules, and selector specificity, which determine how competing styles apply to document elements. Modern CSS provides native layout systems including Flexbox for one-dimensional alignment and CSS Grid for two-dimensional grid layouts, alongside media queries and container queries for adaptive viewports. For frontend engineers, CSS is essential for crafting accessible, mobile-responsive interfaces and cohesive design systems. Beginners should master the CSS box model (content, padding, border, margin), display modes, and specificity, before moving to Flexbox, CSS Grid layouts, responsive media queries, and CSS custom properties (variables).",
        "source": "MDN Web Docs \u2014 CSS",
        "url": "https://developer.mozilla.org/en-US/docs/Web/CSS",
        "course_title": "MDN Styling Basics",
        "course_url": "https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Styling_basics"
    },
    "javascript": {
        "title": "JavaScript",
        "text": "JavaScript is a high-level, dynamic, multi-paradigm programming language that drives client-side interactivity across all modern web browsers and serves as a powerful server runtime environment through Node.js. In browser environments, JavaScript interacts with the Document Object Model (DOM) to listen to user events, validate form input, render dynamic content, and fetch asynchronous data from REST APIs without reloading the page. Core language features include first-class functions, closures, prototypal inheritance, lexical scoping, ES6+ syntax (arrow functions, destructuring, modules), and asynchronous concurrency powered by the event loop, Promises, and async/await syntax. JavaScript is a universal requirement for frontend, backend, and full-stack software development roles. Beginners should focus on data types, control structures, functions, array methods (map, filter, reduce), and DOM manipulation, before mastering asynchronous fetch requests, error handling, modular code organization, and modern component frameworks like React.",
        "source": "MDN Web Docs \u2014 JavaScript",
        "url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript",
        "course_title": "The Modern JavaScript Tutorial",
        "course_url": "https://javascript.info/"
    },
    "tensorflow": {
        "title": "TensorFlow",
        "text": "TensorFlow is an end-to-end open-source machine learning and deep learning platform created by Google for numerical computation and large-scale model training. It uses multidimensional data arrays known as tensors and computational graphs to carry out automatic differentiation and distributed execution across CPUs, GPUs, and TPUs. Core components include Keras for high-level neural network architecture, tf.data for optimized data pipelines, TensorBoard for training visualization, and TensorFlow Serving / TensorFlow Lite for production deployment. In machine learning and data science, TensorFlow is used to develop computer vision models (CNNs), natural language processing pipelines, recommendation systems, and time-series forecasting. Beginners should start with tensor operations, linear regression, and Keras Sequential models, then advance to convolutional layers, transfer learning, model evaluation metrics, and saving models for API deployment.",
        "source": "TensorFlow Official Documentation",
        "url": "https://www.tensorflow.org/tutorials",
        "course_title": "TensorFlow Learn & Guides",
        "course_url": "https://www.tensorflow.org/learn"
    },
    "pytorch": {
        "title": "PyTorch",
        "text": "PyTorch is an open-source deep learning framework developed by Meta AI and widely embraced across modern AI research and production engineering. Renowned for its dynamic computational graph (eager execution via autograd) and Pythonic design, PyTorch provides transparent tensor operations accelerated by CUDA GPUs, along with modular neural network abstractions via torch.nn and torch.optim. It offers complete flexibility when implementing custom neural network layers, custom loss functions, and explicit training loops. PyTorch is the predominant framework for state-of-the-art Generative AI, transformer language models (LLMs), computer vision, and reinforcement learning. Beginners should first learn torch.Tensor manipulation, automatic differentiation with requires_grad, and subclassing nn.Module, before progressing to DataLoader pipelines, convolutional networks, transfer learning, and distributed model training.",
        "source": "PyTorch Official Documentation",
        "url": "https://pytorch.org/docs/stable/index.html",
        "course_title": "PyTorch Basics & Tutorials",
        "course_url": "https://pytorch.org/tutorials/beginner/basics/intro.html"
    },
    "firebase": {
        "title": "Firebase",
        "text": "Firebase is Google's comprehensive Backend-as-a-Service (BaaS) platform designed to accelerate web and mobile application development by providing fully managed cloud infrastructure. Its suite includes Firebase Authentication for secure user sign-in, Cloud Firestore and Realtime Database for reactive NoSQL document storage, Cloud Storage for user-uploaded files, Cloud Functions for serverless event-driven compute, and Firebase Hosting for fast global delivery. Firebase eliminates the complexity of provisioning and maintaining servers, database backups, and manual WebSocket servers for real-time collaboration. For frontend and full-stack developers, it enables rapid prototyping and production scaling without managing bare-metal infrastructure. Beginners should start by integrating the Firebase SDK, configuring email/password authentication, and performing Firestore CRUD operations, before learning security rules, Cloud Functions, and offline data persistence.",
        "source": "Firebase Official Documentation",
        "url": "https://firebase.google.com/docs",
        "course_title": "Firebase Guides & Codelabs",
        "course_url": "https://firebase.google.com/learn"
    },
    "postgresql": {
        "title": "PostgreSQL",
        "text": "PostgreSQL is an advanced, enterprise-grade open-source object-relational database management system (ORDBMS) recognized for reliability, rigorous SQL compliance, data integrity, and extensible architecture. In addition to standard relational tables and ACID transactions, PostgreSQL natively supports JSONB document querying, full-text search, spatial data via PostGIS, window functions, common table expressions (CTEs), and foreign data wrappers. It is the preferred database choice for modern web architectures, enterprise platforms, analytics backends, and microservices requiring high concurrency and complex relational integrity. For backend developers, database knowledge involves schema normalization, table constraints, transaction isolation levels, indexing strategies (B-Tree, GIN, GiST), and query profiling with EXPLAIN ANALYZE. Beginners should master SQL query writing, relational joins, table constraints, and transactions, before advancing to JSONB operators, stored procedures, connection poolers like PgBouncer, and replication clustering.",
        "source": "PostgreSQL Documentation",
        "url": "https://www.postgresql.org/docs/current/",
        "course_title": "PostgreSQL Tutorial",
        "course_url": "https://www.postgresqltutorial.com/"
    },
    "mongodb": {
        "title": "MongoDB",
        "text": "MongoDB is a leading open-source NoSQL document database designed for developer flexibility, high availability, and horizontal scalability. Data is stored in flexible, JSON-like BSON documents organized into collections, allowing nested structures, dynamic fields, and complex document hierarchies without rigid schema migration requirements. Key architectural capabilities include flexible document modeling, rich query expressions, secondary indexing, powerful multi-stage aggregation pipelines ($match, $group, $lookup, $project), replica sets for automated failover, and native sharding for horizontal data distribution across clusters. In modern web application development, MongoDB is extensively utilized alongside Node.js, Express, and React (the MERN stack) for real-time web applications, catalog management, IoT event logging, and content systems. Beginners should begin by understanding document structures, collections, and CRUD operations using the Mongo shell and Mongoose ODM, before mastering aggregation frameworks, compound and text indexing, transaction isolation, and schema design best practices.",
        "source": "MongoDB Official Manual",
        "url": "https://www.mongodb.com/docs/manual/",
        "course_title": "MongoDB Learn Portal",
        "course_url": "https://learn.mongodb.com/"
    },
    "flask": {
        "title": "Flask",
        "text": "Flask is a lightweight, modular Python microframework for web development built upon the Werkzeug WSGI toolkit and the Jinja2 templating engine. Classified as a microframework, Flask keeps its core simple and extensible, allowing developers the freedom to choose their preferred database ORMs (like SQLAlchemy), validation libraries, authentication mechanisms, and directory structures rather than enforcing rigid conventions. Its feature set encompasses intuitive route decorators (@app.route), request and response objects, URL parameter parsing, Blueprint modular architecture for large applications, session management, and JSON serialization for building RESTful APIs. In software development and data science, Flask is widely chosen for lightweight microservices, internal dashboards, webhook listeners, and deploying machine learning models into accessible HTTP endpoints. Beginners should first build simple routes handling GET and POST requests, template rendering, and form processing, before progressing to Blueprints, database integration with SQLAlchemy, user authentication, CORS configuration, error handlers, and production WSGI deployment via Gunicorn.",
        "source": "Flask Documentation",
        "url": "https://flask.palletsprojects.com/",
        "course_title": "Flask Official Tutorial",
        "course_url": "https://flask.palletsprojects.com/tutorial/"
    },
    "nodejs": {
        "title": "Node.js",
        "text": "Node.js is an open-source, cross-platform JavaScript runtime environment built on Google Chrome's V8 engine that allows developers to run JavaScript code server-side outside of web browsers. Node.js operates on an asynchronous, single-threaded, non-blocking event-driven I/O model, making it exceptionally lightweight and efficient for data-intensive, real-time distributed applications, microservices, and network APIs. Core native modules include http, fs (file system), path, stream, events, and crypto, complemented by the vast npm (Node Package Manager) ecosystem with millions of reusable libraries. In modern full-stack development, Node.js is the foundation for building fast REST and GraphQL APIs, real-time WebSocket communication servers, CLI developer tools, and microservice architectures alongside frameworks like Express.js and NestJS. Beginners should first master asynchronous programming concepts (Callbacks, Promises, async/await), module exports, and basic HTTP server creation, before advancing to Express routing, middleware pipelines, streaming, database drivers, and cluster-based process management.",
        "source": "Node.js Official API Reference",
        "url": "https://nodejs.org/docs/latest/api/",
        "course_title": "Node.js Learn Guides",
        "course_url": "https://nodejs.org/learn"
    },
    "msoffice": {
        "title": "MS Office",
        "text": "Microsoft Office (MS Office / Microsoft 365) is the global standard productivity software suite encompassing Microsoft Excel, Word, PowerPoint, Outlook, and related collaborative cloud tools. In corporate, engineering, business analysis, and data administration roles, proficiency in MS Office is essential for structured data organization, project documentation, business reporting, executive presentations, and cross-functional communication. Within Excel specifically, critical skills include mathematical and statistical formulas (VLOOKUP, XLOOKUP, INDEX/MATCH, SUMIFS), Pivot Tables, conditional formatting, data cleansing, validation rules, charts, and basic macro automation. Word skills require authoring professional technical specifications, user manuals, and executive proposals using structured styles and version tracking. PowerPoint demands translating technical architectures and key performance indicators into clear, persuasive slide decks. Beginners should first master core spreadsheet formatting, data filtering, and lookup formulas, before advancing to complex multi-sheet analytics, automated reporting, Pivot Table synthesis, and collaborative cloud workflows.",
        "source": "Microsoft Office Support",
        "url": "https://support.microsoft.com/en-us/office",
        "course_title": "Microsoft 365 Training Center",
        "course_url": "https://support.microsoft.com/en-us/training"
    },
    "deeplearning": {
        "title": "Deep Learning",
        "text": "Deep Learning is a specialized subfield of machine learning inspired by the structure and function of the human brain, utilizing artificial neural networks with multiple hierarchical layers to learn representations of data with multiple levels of abstraction. Unlike traditional algorithms that require manual feature engineering, deep neural networks automatically extract latent features from high-dimensional, unstructured data such as images, audio, video, sensor streams, and natural language text. Foundational concepts encompass artificial neurons, activation functions (ReLU, Sigmoid, Softmax), forward propagation, loss functions, backpropagation with gradient descent, and regularization techniques (Dropout, Batch Normalization, Weight Decay) to prevent overfitting. Dominant architectures include Convolutional Neural Networks (CNNs) for image recognition, Recurrent Neural Networks (RNNs/LSTMs) and Transformers for sequential language tasks, and Generative Adversarial Networks (GANs) / Diffusion models for synthesis. For machine learning engineers and AI specialists, deep learning is the engine powering modern automated perception and Generative AI. Beginners should first master linear algebra and calculus fundamentals, before building multilayer perceptrons in PyTorch or TensorFlow, training convolutional vision models, and exploring pre-trained transformer pipelines.",
        "source": "Deep Learning Text & Documentation",
        "url": "https://www.deeplearningbook.org/",
        "course_title": "DeepLearning.AI Specializations",
        "course_url": "https://www.deeplearning.ai/"
    },
    "artificialintelligence": {
        "title": "Artificial Intelligence",
        "text": "Artificial Intelligence (AI) is the broad discipline of computer science dedicated to engineering intelligent systems capable of performing tasks that traditionally require human intelligence, including visual perception, natural language understanding, logical reasoning, automated decision-making, and pattern recognition. The field encompasses classical symbolic AI, rule-based expert systems, heuristic search algorithms, probability models, Machine Learning (supervised, unsupervised, and reinforcement learning), Deep Learning neural networks, and modern Generative AI / Large Language Models (LLMs). Real-world applications span autonomous vehicles, clinical diagnostics, automated financial trading, fraud detection, recommendation engines, and conversational AI agents. For modern technology and engineering careers, AI knowledge provides the strategic capability to automate workflows, analyze massive datasets, and integrate cognitive features into software products. Beginners should first grasp core concepts of agents, data representation, and algorithmic decision boundaries, before studying statistical machine learning workflows, model evaluation metrics (precision, recall, F1, ROC-AUC), ethical AI considerations, and integrating AI APIs into software applications.",
        "source": "Google AI Education & Reference",
        "url": "https://ai.google/education/",
        "course_title": "Google Cloud AI Foundations",
        "course_url": "https://cloud.google.com/learn/what-is-artificial-intelligence"
    },
    "python": {
        "title": "Python",
        "text": "Python is a high-level, general-purpose programming language renowned for its elegant, readable syntax and extensive standard library. Python supports multiple programming paradigms including object-oriented, procedural, and functional programming. Core language features include dynamic typing, expressive data structures (lists, tuples, dictionaries, sets), list comprehensions, exception handling, generators, and modular package architecture. Python is the industry-standard language for machine learning, artificial intelligence, data science, scientific computing, web development (Django, FastAPI, Flask), and DevOps automation scripting. For software engineers and data scientists, Python proficiency enables rapid prototyping, algorithm implementation, and seamless integration with C/C++ backends and cloud APIs. Beginners should first learn variables, conditional logic, loops, functions, and file I/O, before progressing to object-oriented class design, virtual environment management, packaging, unit testing, and web frameworks.",
        "source": "Python Documentation",
        "url": "https://docs.python.org/3/tutorial/index.html",
        "course_title": "Python Tutorial",
        "course_url": "https://docs.python.org/3/tutorial/"
    },
    "sql": {
        "title": "SQL",
        "text": "SQL (Structured Query Language) is the domain-specific language used to manage, query, and manipulate structured data stored in relational database management systems. SQL provides commands for Data Query Language (SELECT), Data Definition Language (CREATE, ALTER, DROP), Data Manipulation Language (INSERT, UPDATE, DELETE), and Data Control Language (GRANT, REVOKE). Key concepts include filtering (WHERE), sorting (ORDER BY), grouping and aggregations (GROUP BY, HAVING), multi-table joins (INNER, LEFT, RIGHT, FULL OUTER), subqueries, window functions (ROW_NUMBER, RANK, OVER), and transactions (COMMIT, ROLLBACK). In software engineering and data analytics, SQL is indispensable for retrieving accurate business metrics, designing relational schemas, ensuring referential integrity, and optimizing query throughput. Beginners should start by writing basic SELECT queries, filtering rows, and aggregating data, before advancing to relational joins, index optimization, execution plans, and ACID transaction boundaries.",
        "source": "MySQL 8.4 Reference Manual",
        "url": "https://dev.mysql.com/doc/refman/8.4/en/",
        "course_title": "SQL Tutorial & Guides",
        "course_url": "https://www.postgresqltutorial.com/"
    },
    "git": {
        "title": "Git",
        "text": "Git is a distributed version control system designed to track changes in source code during software development, coordinate collaborative work among teams, and ensure data integrity through cryptographic hashing. Key concepts include commits, the staging area (index), branches, merging, rebasing, remote repositories (GitHub, GitLab), and merge conflict resolution. In engineering teams, Git enables non-linear development, automated code review via Pull Requests, and integration into continuous integration/continuous deployment (CI/CD) pipelines. Beginners should first master repository initialization, staging changes with git add, committing with git commit, branching with git checkout/switch, pushing/pulling to remote repositories, and resolving merge conflicts cleanly.",
        "source": "Git Official Documentation",
        "url": "https://git-scm.com/doc",
        "course_title": "Git Official Guides & Book",
        "course_url": "https://git-scm.com/book/en/v2"
    },
    "docker": {
        "title": "Docker",
        "text": "Docker is an open-source platform that enables developers to build, package, and run applications in lightweight, portable containers using OS-level virtualization. Containers package code together with its runtime, system libraries, configuration, and dependencies, guaranteeing consistent execution across local development machines, staging environments, and production cloud infrastructure. Core concepts include Dockerfiles, container images, running containers, port mapping, volume storage persistence, Docker networking, and Docker Compose for orchestrating multi-container local environments. For DevOps and backend engineers, Docker is essential for containerizing microservices, building immutable deployment artifacts, and simplifying local development. Beginners should learn Dockerfile authoring, image building, container execution, port forwarding, and multi-service orchestration with Docker Compose.",
        "source": "Docker Documentation",
        "url": "https://docs.docker.com/",
        "course_title": "Docker Getting Started Guide",
        "course_url": "https://docs.docker.com/get-started/"
    },
    "aws": {
        "title": "AWS",
        "text": "Amazon Web Services (AWS) is the world's most comprehensive and broadly adopted cloud computing platform, offering over 200 fully featured services from data centers globally. Key service categories include Compute (EC2, Lambda, ECS, EKS), Storage (S3, EBS), Databases (RDS, DynamoDB, Aurora), Networking (VPC, CloudFront, Route 53), and Security/Identity (IAM). Cloud engineering on AWS involves architecting secure, scalable, highly available, and fault-tolerant architectures following the Well-Architected Framework. For cloud developers and DevOps engineers, AWS knowledge allows deploying resilient distributed applications and automating infrastructure. Beginners should first understand cloud fundamentals, IAM roles and permissions, virtual private clouds (VPCs), EC2 compute instances, and S3 object storage before mastering serverless Lambda functions and managed container orchestration.",
        "source": "AWS Official Documentation",
        "url": "https://docs.aws.amazon.com/",
        "course_title": "AWS Cloud Foundations",
        "course_url": "https://aws.amazon.com/training/"
    },
    "linux": {
        "title": "Linux",
        "text": "Linux is an open-source Unix-like operating system kernel that serves as the predominant operating system for cloud servers, containerized workloads, supercomputers, Android devices, and embedded systems. Key competencies include the command-line interface (Bash shell), file system hierarchy, file permissions and ownership (chmod, chown), process management (ps, top, kill), package managers (apt, yum, dnf), systemd service management, environment variables, text processing (grep, sed, awk), and networking utilities (curl, netstat, ssh). For backend developers, DevOps engineers, and system administrators, Linux is the environment in which production services execute and run. Beginners should start with terminal navigation, file manipulation, permission management, and shell scripting, before moving to daemon service configuration, user security, and server performance monitoring.",
        "source": "Linux Kernel Documentation",
        "url": "https://docs.kernel.org/",
        "course_title": "Introduction to Linux",
        "course_url": "https://training.linuxfoundation.org/training/introduction-to-linux/"
    },
    "kubernetes": {
        "title": "Kubernetes",
        "text": "Kubernetes (K8s) is an open-source container orchestration platform designed to automate the deployment, scaling, load balancing, and management of containerized applications across distributed clusters of compute nodes. Core abstractions include Pods, Deployments, ReplicaSets, Services (ClusterIP, NodePort, LoadBalancer), Ingress controllers, ConfigMaps, Secrets, Namespaces, and PersistentVolumes. Kubernetes continuously reconciles actual cluster state against declared configuration, self-healing failing containers and autoscaling workloads based on resource utilization. For cloud-native and DevOps engineers, Kubernetes is the industry-standard foundation for orchestrating enterprise microservices. Beginners should first master Docker containerization, then learn kubectl commands, Pod and Deployment manifests, Service networking, and configuration management.",
        "source": "Kubernetes Documentation",
        "url": "https://kubernetes.io/docs/home/",
        "course_title": "Kubernetes Concepts & Tutorials",
        "course_url": "https://kubernetes.io/docs/tutorials/"
    },
    "terraform": {
        "title": "Terraform",
        "text": "Terraform is an open-source infrastructure-as-code (IaC) software tool created by HashiCorp that enables cloud architects and DevOps engineers to provision, manage, and version cloud resources declaratively using HashiCorp Configuration Language (HCL). Terraform uses providers to interact with cloud platforms (AWS, Azure, GCP) and manages state to track the mapping between declared configuration and real-world infrastructure. Core commands include terraform init, plan, apply, and destroy. Important practices include modularization, input/output variables, remote state locking with S3 and DynamoDB, and automated plan reviews in CI/CD pipelines. Beginners should first learn HCL syntax, provider configuration, resource declarations, and running plan/apply workflows, before advancing to reusable modules and remote state management.",
        "source": "Terraform Documentation",
        "url": "https://developer.hashicorp.com/terraform/docs",
        "course_title": "Terraform Tutorials & Getting Started",
        "course_url": "https://developer.hashicorp.com/terraform/tutorials"
    },
    "react": {
        "title": "React",
        "text": "React is an open-source JavaScript library developed by Meta for building dynamic, component-driven user interfaces. React uses a declarative component model and an in-memory Virtual DOM to reconcile UI updates efficiently with minimal real DOM mutations. Key features include JSX syntax, reusable functional components, unidirectional data flow via props, and React Hooks (useState, useEffect, useMemo, useCallback, useRef) for state and lifecycle management. In modern web engineering, React is the most widely adopted frontend library, powering web applications, single-page applications (SPAs), and mobile apps via React Native. Beginners should first master modern JavaScript (ES6+), then learn JSX, component rendering, props, state management with useState, effect hooks with useEffect, and forms, before progressing to global state (Context/Redux) and routing.",
        "source": "React Official Documentation",
        "url": "https://react.dev/learn",
        "course_title": "React Official Tutorial & Learn",
        "course_url": "https://react.dev/learn"
    },
    "springboot": {
        "title": "Spring Boot",
        "text": "Spring Boot is an open-source Java-based framework used to build stand-alone, production-grade Spring applications with minimal manual configuration. It simplifies enterprise Java development through convention-over-configuration, embedded application servers (Tomcat), starter dependencies, and automatic configuration. Key architectural concepts include Dependency Injection (DI) and Inversion of Control (IoC), Spring MVC for REST controllers, Spring Data JPA / Hibernate for object-relational database mapping, and Spring Security for authentication and authorization. For backend software engineers, Spring Boot is the primary enterprise framework for architecting scalable REST APIs and microservices. Beginners should first master core Java and OOP, then learn Spring annotations (@RestController, @Service, @Autowired), building CRUD endpoints, connecting to relational databases with JPA, and writing automated unit/integration tests.",
        "source": "Spring Boot Reference Documentation",
        "url": "https://docs.spring.io/spring-boot/index.html",
        "course_title": "Spring Boot Learning Guides",
        "course_url": "https://spring.io/guides"
    },
    "restapi": {
        "title": "REST API",
        "text": "A REST (Representational State Transfer) API is an architectural style for network communication that uses HTTP requests to access and manipulate resources identified by URIs. RESTful architectures leverage standard HTTP methods: GET to retrieve resources, POST to create resources, PUT/PATCH to update resources, and DELETE to remove resources. Communication is stateless, typically exchanging data in JSON format, and conveys operation results via standard HTTP status codes (200 OK, 201 Created, 400 Bad Request, 401 Unauthorized, 404 Not Found, 500 Internal Error). In modern full-stack and backend software development, REST APIs serve as the primary communication bridge between client interfaces and server services. Beginners should learn HTTP methods, URI design principles, JSON serialization, headers, status codes, and input validation, before mastering token-based authentication (JWT), pagination, rate limiting, and API documentation with OpenAPI/Swagger.",
        "source": "MDN HTTP Overview",
        "url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Overview",
        "course_title": "MDN Client-Server Overview",
        "course_url": "https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Server-side"
    },
    "oopsconcepts": {
        "title": "OOP Concepts",
        "text": "Object-Oriented Programming (OOP) is a foundational programming paradigm based on the concept of 'objects', which contain data in the form of fields (attributes) and code in the form of procedures (methods). The four core pillars are Encapsulation (bundling data and methods while restricting direct access to internal state), Abstraction (hiding complex implementation details behind simplified public interfaces), Inheritance (enabling classes to inherit properties and behaviors from existing parent classes), and Polymorphism (allowing entities to take on different forms through method overriding and interface implementation). OOP principles promote modularity, code reusability, testability, and maintainability across large software codebases. Beginners should first practice designing clear class hierarchies, applying access modifiers (private, protected, public), and implementing interfaces, before studying SOLID design principles, design patterns (Factory, Singleton, Strategy), and composition over inheritance.",
        "source": "Oracle OOP Concepts",
        "url": "https://docs.oracle.com/javase/tutorial/java/concepts/",
        "course_title": "Object-Oriented Programming Principles",
        "course_url": "https://docs.oracle.com/javase/tutorial/java/concepts/"
    },
    "dsabasics": {
        "title": "DSA Basics",
        "text": "Data Structures and Algorithms (DSA) represents the fundamental science of organizing data efficiently in memory and designing step-by-step procedures to solve computational problems. Essential data structures include linear structures (arrays, linked lists, stacks, queues) and non-linear structures (trees, binary search trees, heaps, hash tables, graphs). Core algorithms include sorting (QuickSort, MergeSort), searching (binary search), tree/graph traversals (BFS, DFS), and algorithmic techniques like two pointers, recursion, and dynamic programming. A critical element of DSA is asymptotic analysis using Big-O notation to evaluate time complexity and space complexity as input size scales. For software engineering interviews and real-world system architecture, DSA proficiency enables developers to write optimized, high-performance code and make sound engineering trade-offs. Beginners should first learn array and string manipulation, Big-O analysis, and linked lists, before progressing to hash maps, stacks/queues, recursion, binary trees, and sorting algorithms.",
        "source": "Python Data Structures Documentation",
        "url": "https://docs.python.org/3/tutorial/datastructures.html",
        "course_title": "Data Structures & Algorithms Basics",
        "course_url": "https://docs.python.org/3/tutorial/datastructures.html"
    },
    "machinelearning": {
        "title": "Machine Learning",
        "text": "Machine Learning (ML) is a branch of artificial intelligence focused on building algorithms that learn patterns from empirical data and make decisions or predictions without being explicitly programmed for every rule. The three primary learning paradigms are Supervised Learning (classification, regression), Unsupervised Learning (clustering, dimensionality reduction), and Reinforcement Learning (agent-reward optimization). Core concepts encompass data preprocessing, feature engineering, train/test validation splits, cross-validation, loss functions, bias-variance tradeoff, and evaluation metrics (accuracy, precision, recall, F1-score, ROC-AUC). Common algorithms include Linear/Logistic Regression, Decision Trees, Random Forests, Gradient Boosted Trees (XGBoost, LightGBM), and Support Vector Machines. In modern industries, ML powers recommendation engines, fraud detection, predictive maintenance, and customer segmentation. Beginners should first master Python, NumPy, Pandas, and Scikit-Learn, understanding model training pipelines, metric evaluation, and hyperparameter tuning.",
        "source": "Scikit-Learn Machine Learning Documentation",
        "url": "https://scikit-learn.org/stable/",
        "course_title": "Machine Learning Tutorials",
        "course_url": "https://scikit-learn.org/stable/tutorial/index.html"
    },
    "dataanalysis": {
        "title": "Data Analysis",
        "text": "Data Analysis is the systematic process of inspecting, cleaning, transforming, and modeling data to discover actionable insights, support decision-making, and validate business hypotheses. The data analysis lifecycle includes data extraction (SQL, APIs), data wrangling/cleaning (handling missing values, data type normalization, outlier detection), exploratory data analysis (EDA), statistical aggregation, and data visualization. Common technologies include Python (Pandas, NumPy, Matplotlib, Seaborn), SQL, and business intelligence platforms like Power BI, Tableau, and Excel. For data analysts and business analysts, strong analytical skills allow translating ambiguous business queries into structured quantitative answers. Beginners should first learn data manipulation with SQL and Pandas, summarizing key statistics (mean, median, standard deviation), and creating communicative charts, before advancing to hypothesis testing, correlation analysis, and automated reporting.",
        "source": "Pandas Data Analysis Documentation",
        "url": "https://pandas.pydata.org/docs/",
        "course_title": "Pandas Getting Started",
        "course_url": "https://pandas.pydata.org/docs/getting_started/index.html"
    },
    "pandas": {
        "title": "Pandas",
        "text": "Pandas is an essential open-source Python library offering high-performance, easy-to-use data structures and data analysis tools for tabular data. Its core abstractions are the Series (one-dimensional indexed array) and the DataFrame (two-dimensional indexed tabular structure). Key capabilities include reading and writing datasets across diverse formats (CSV, Excel, SQL, JSON, Parquet), handling missing data (NaN), filtering, grouping and aggregation (groupby), merging and joining datasets, pivoting, and time-series manipulation. In data engineering, data science, and business analytics, Pandas is the foundational tool for data munging, exploratory data analysis, and feature preparation for machine learning models. Beginners should start by creating Series and DataFrames, indexing with loc and iloc, and performing column transformations, before moving to groupby aggregations, merge/join operations, and performance optimization with vectorization.",
        "source": "Pandas Documentation",
        "url": "https://pandas.pydata.org/docs/",
        "course_title": "Pandas Official Tutorials",
        "course_url": "https://pandas.pydata.org/docs/getting_started/intro_tutorials/"
    },
    "numpy": {
        "title": "NumPy",
        "text": "NumPy (Numerical Python) is the foundational package for scientific computing in Python, providing support for large, multidimensional arrays and matrices, along with a comprehensive collection of high-level mathematical functions to operate on these arrays efficiently. At its core is the ndarray object, an n-dimensional homogeneous array backed by optimized C memory structures. Key features include vectorized element-wise arithmetic, broadcasting across differently shaped arrays, linear algebra operations, Fourier transforms, and random number generation. NumPy serves as the fundamental building block underlying virtually all modern Python data science and machine learning libraries including SciPy, Pandas, Scikit-Learn, and PyTorch. Beginners should first learn ndarray creation, indexing and slicing, reshaping, broadcasting rules, and vectorized mathematical operations, before progressing to linear algebra submodules (numpy.linalg) and performance profiling.",
        "source": "NumPy Documentation",
        "url": "https://numpy.org/doc/stable/",
        "course_title": "NumPy Absolute Beginner Guide",
        "course_url": "https://numpy.org/doc/stable/user/absolute_beginners.html"
    },
    "statistics": {
        "title": "Statistics",
        "text": "Statistics is the mathematical discipline concerning the collection, analysis, interpretation, presentation, and organization of numerical data. Descriptive statistics summarizes sample data through measures of central tendency (mean, median, mode) and dispersion (variance, standard deviation, interquartile range), alongside frequency distributions. Inferential statistics allows researchers and analysts to deduce properties of an underlying population through probability distributions, hypothesis testing (z-test, t-test, ANOVA, chi-square), p-values, confidence intervals, and regression modeling. In data science, machine learning, and business intelligence, statistical rigor ensures that data patterns represent authentic phenomena rather than random noise. Beginners should first understand probability basics, distributions (Normal, Binomial), and descriptive metrics, before advancing to hypothesis testing, correlation versus causation, Bayesian probability, and statistical experiment design (A/B testing).",
        "source": "Scipy Statistical Functions Documentation",
        "url": "https://docs.scipy.org/doc/scipy/reference/stats.html",
        "course_title": "Statistics & Probability Guides",
        "course_url": "https://docs.scipy.org/doc/scipy/tutorial/stats.html"
    },
    "powerbi": {
        "title": "Power BI",
        "text": "Microsoft Power BI is a premier enterprise business intelligence and data visualization platform that empowers organizations to connect to disparate data sources, transform raw data into relational data models, and author interactive dashboards and operational reports. Key capabilities include Power Query for data extraction, transformation, and loading (ETL), the DAX (Data Analysis Expressions) modeling language for dynamic aggregations and calculated measures, interactive visual filtering, and secure cloud sharing via Power BI Service. In business analysis, finance, and corporate strategy, Power BI bridges the gap between raw database records and executive decision-making. Beginners should first practice connecting to Excel and SQL databases, cleaning tables with Power Query, and creating basic bar, line, and KPI card visualizations, before mastering DAX measures (CALCULATE, RELATED, SUMX), star schema data modeling, and row-level security.",
        "source": "Microsoft Power BI Documentation",
        "url": "https://learn.microsoft.com/en-us/power-bi/",
        "course_title": "Microsoft Power BI Learning Modules",
        "course_url": "https://learn.microsoft.com/en-us/training/powerplatform/power-bi"
    },
    "tableau": {
        "title": "Tableau",
        "text": "Tableau is an industry-leading visual analytics and business intelligence platform designed to transform complex relational and unstructured data into intuitive, interactive dashboards, charts, and visual stories. Driven by VizQL technology, Tableau translates drag-and-drop user actions into optimized database queries in real time. Core features include connecting to diverse live and extracted data sources, calculated fields, Level of Detail (LOD) expressions, parameters, table calculations, and dynamic dashboard actions. For business analysts, data scientists, and reporting engineers, Tableau provides the ability to communicate nuanced trends and patterns compellingly to stakeholders. Beginners should first learn dimension and measure distinctions, building basic worksheets (scatter plots, heat maps, geographic maps), and assembling interactive dashboards, before advancing to LOD expressions (FIXED, INCLUDE, EXCLUDE), advanced calculated fields, and dashboard performance optimization.",
        "source": "Tableau Official Documentation",
        "url": "https://www.tableau.com/support/help",
        "course_title": "Tableau Starter Guides & Training",
        "course_url": "https://www.tableau.com/learn/training"
    },
    "excel": {
        "title": "Excel",
        "text": "Microsoft Excel is the world's most pervasive spreadsheet application, widely used in business, finance, accounting, data analysis, and administration for tabular calculation, data visualization, and financial modeling. Key features include an extensive library of mathematical, statistical, logical, and lookup formulas (XLOOKUP, VLOOKUP, INDEX/MATCH, SUMIFS, COUNTIFS, IF/IFS), Pivot Tables and Pivot Charts for dynamic aggregation, Conditional Formatting, Data Validation, Power Query for automated data extraction, and VBA macros for repetitive task automation. For data analysts and corporate professionals, Excel serves as an indispensable tool for fast exploratory analysis, financial statements, and business summaries. Beginners should first master cell referencing, sorting, filtering, and standard formulas, then advance to Pivot Tables, multi-condition lookups, charting, Power Query transformations, and dashboard assembly.",
        "source": "Microsoft Excel Support & Functions",
        "url": "https://support.microsoft.com/en-us/excel",
        "course_title": "Microsoft Excel Video Training",
        "course_url": "https://support.microsoft.com/en-us/office/excel-video-training-9bc05390-e94c-46af-a5b3-d7c22f6990bb"
    },
    "networking": {
        "title": "Networking",
        "text": "Computer Networking is the discipline governing the interconnection of computing devices to exchange data, resources, and services over wired and wireless communication channels. Core architectural concepts encompass the OSI 7-layer and TCP/IP 4-layer network models, IP addressing (IPv4, IPv6), subnetting, routing protocols (BGP, OSPF), domain name resolution (DNS), Dynamic Host Configuration Protocol (DHCP), transport protocols (TCP reliable transmission vs. UDP low-latency datagrams), and secure application protocols (HTTP/HTTPS, SSH, TLS/SSL). In software engineering, cloud architecture, and cybersecurity, networking fundamentals are crucial for designing low-latency distributed APIs, configuring Virtual Private Clouds (VPCs), and implementing firewalls. Beginners should first understand IP address structure, MAC addresses, switches vs. routers, and TCP handshakes, before advancing to subnet calculation, firewall rules, network packet analysis with Wireshark, and cloud VPC peering.",
        "source": "Cloudflare Network Learning Center",
        "url": "https://www.cloudflare.com/learning/network-layer/what-is-networking/",
        "course_title": "Computer Networking Fundamentals",
        "course_url": "https://www.cloudflare.com/learning/"
    },
    "tcpip": {
        "title": "TCP/IP",
        "text": "The TCP/IP (Transmission Control Protocol / Internet Protocol) suite is the foundational communication protocol architecture powering the global Internet and modern computer networks. Organized into four functional layers (Network Interface, Internet, Transport, and Application), it specifies how data should be packetized, addressed, transmitted, routed, and received across interconnected networks. IP handles logical host addressing and packet routing across boundaries, while TCP provides reliable, connection-oriented, ordered byte-stream delivery with flow control and congestion avoidance through three-way handshakes (SYN, SYN-ACK, ACK). In systems engineering, DevOps, and cybersecurity, understanding TCP/IP allows developers to diagnose socket connection leaks, optimize network throughput, and configure secure firewall routing. Beginners should first study the four-layer stack, IP packet anatomy, port numbers, and the TCP handshake, before learning socket programming, TCP windowing, and diagnosing packet drops.",
        "source": "IETF TCP/IP Standards & Documentation",
        "url": "https://www.ietf.org/",
        "course_title": "TCP/IP Protocol Suite Overview",
        "course_url": "https://www.cloudflare.com/learning/ddos/glossary/tcp-ip/"
    },
    "siem": {
        "title": "SIEM",
        "text": "Security Information and Event Management (SIEM) is a centralized cybersecurity architecture that aggregates, normalizes, analyzes, and correlates security event logs generated across enterprise IT environments (firewalls, servers, endpoints, identity providers, and cloud services). Key features include real-time security event correlation, automated threat detection, incident alerting, security compliance reporting, and security forensics. Modern SIEM platforms like Splunk, Microsoft Sentinel, and Elastic Security integrate machine learning for User and Entity Behavior Analytics (UEBA) to identify anomalies indicative of cyber threats, credential misuse, or malware. For cybersecurity analysts and SOC (Security Operations Center) engineers, SIEM proficiency is vital for identifying, triaging, and responding to cyber incidents promptly. Beginners should first understand syslog protocols, event log formats (Windows Event Logs, Linux auth.log), and basic query syntax, before moving to correlation rule authoring, alert triage, and incident response playbooks.",
        "source": "NIST Computer Security Incident Handling Guide",
        "url": "https://csrc.nist.gov/publications/detail/sp/800-61/rev-2/final",
        "course_title": "SIEM & SOC Fundamentals",
        "course_url": "https://learn.microsoft.com/en-us/training/modules/intro-to-azure-sentinel/"
    },
    "iam": {
        "title": "IAM",
        "text": "Identity and Access Management (IAM) is the foundational security discipline and technology framework ensuring that the right digital identities have appropriate access to authorized technology resources under specified conditions. Key concepts encompass Identification, Authentication (passwords, Multi-Factor Authentication / MFA), Authorization (Role-Based Access Control / RBAC, Attribute-Based Access Control / ABAC), identity federation (SAML 2.0, OpenID Connect, OAuth 2.0), and the Principle of Least Privilege. In cloud platforms such as AWS IAM and Azure Active Directory (Entra ID), IAM governs policies, roles, service principals, and granular permission boundaries for applications and human operators. For cloud engineers and cybersecurity professionals, rigorous IAM design is the frontline defense against unauthorized privilege escalation and data breaches. Beginners should first learn user/group/role distinctions, password security, and RBAC, before progressing to JSON policy authoring, OAuth 2.0 flows, token exchange, and automated identity governance.",
        "source": "AWS IAM Documentation",
        "url": "https://docs.aws.amazon.com/iam/",
        "course_title": "AWS Identity & Access Management Guides",
        "course_url": "https://docs.aws.amazon.com/IAM/latest/UserGuide/introduction.html"
    },
    "owasp": {
        "title": "OWASP",
        "text": "The Open Web Application Security Project (OWASP) is an international non-profit foundation dedicated to improving the security of software applications. OWASP is globally renowned for authoring the 'OWASP Top 10', an authoritative consensus ranking of the most critical security risks facing web applications today (including Broken Access Control, Cryptographic Failures, Injection flaws such as SQLi and XSS, Insecure Design, and Security Misconfiguration). For software engineers, security auditors, and penetration testers, OWASP standards guide secure coding practices, automated security testing (SAST/DAST), code reviews, and vulnerability remediation. Beginners should first study the OWASP Top 10 vulnerabilities, understand how attacks like SQL injection and cross-site scripting occur, and practice implementing secure coding countermeasures such as parameterized queries, input sanitization, and output encoding.",
        "source": "OWASP Official Foundation",
        "url": "https://owasp.org/www-project-top-ten/",
        "course_title": "OWASP Top 10 Guides & Remediation",
        "course_url": "https://owasp.org/www-project-top-ten/"
    },
    "activedirectory": {
        "title": "Active Directory",
        "text": "Active Directory (AD) is Microsoft's directory service for Windows domain networks, providing centralized identity management, user authentication, authorization, and computer resource configuration across enterprise networks. Key concepts include Domain Controllers, Forests, Trees, Domains, Organizational Units (OUs), Group Policy Objects (GPOs), Kerberos authentication, and LDAP (Lightweight Directory Access Protocol). Active Directory enables systems administrators to enforce security baselines, deploy software, manage credentials, and control access permissions across thousands of client workstations and servers from a central management console. In systems administration, corporate IT, and enterprise cybersecurity, AD administration is central to workplace infrastructure. Beginners should first learn domains, user accounts, security groups, and OU hierarchies, before mastering Group Policy configuration, Kerberos authentication troubleshooting, and Azure Active Directory (Microsoft Entra ID) cloud hybrid synchronization.",
        "source": "Microsoft Active Directory Documentation",
        "url": "https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/active-directory-domain-services",
        "course_title": "Active Directory Fundamentals",
        "course_url": "https://learn.microsoft.com/en-us/training/modules/introduction-to-ad-ds/"
    },
    "figma": {
        "title": "Figma",
        "text": "Figma is an industry-leading collaborative, cloud-based interface design, wireframing, and prototyping tool used by UI/UX designers, product managers, and frontend developers worldwide. Operating entirely in the browser and across desktop clients, Figma enables real-time synchronous design collaboration. Key features include vector graphic editing, reusable Component systems with Variants, Auto Layout for responsive layout emulation, Design Tokens, styles (typography, color, elevation), interactive clickable prototyping, and Dev Mode for inspecting CSS properties and design tokens. For frontend engineers and UI/UX designers, Figma proficiency ensures seamless developer handoff and cohesive design system execution. Beginners should first learn frames, shapes, typography, and constraints, before advancing to Auto Layout, component variant architecture, interactive state prototypes, and design system governance.",
        "source": "Figma Official Help & Documentation",
        "url": "https://help.figma.com/hc/en-us",
        "course_title": "Figma Learn & Tutorials",
        "course_url": "https://help.figma.com/hc/en-us/categories/360002051613-Get-started"
    },
    "uiux": {
        "title": "UI/UX",
        "text": "UI/UX Design represents the dual disciplines of User Experience (UX) design and User Interface (UI) design, focused on creating digital products that are intuitive, accessible, efficient, and visually compelling. UX design encompasses the underlying research, user personas, information architecture, journey mapping, wireframing, and usability testing to solve user problems effectively. UI design focuses on the visual and interactive surface of the product: typography, color theory, component hierarchy, iconography, micro-interactions, responsive behavior, and accessibility compliance (WCAG). Together, UI/UX ensures that software is both functional and delightful to operate. Beginners should first study design heuristics, information hierarchy, and user research methodologies, then practice creating low-fidelity wireframes, translating them into high-fidelity UI prototypes in Figma, and conducting iterative usability evaluations with real users.",
        "source": "Nielsen Norman Group UX Research",
        "url": "https://www.nngroup.com/articles/",
        "course_title": "UX Design Fundamentals",
        "course_url": "https://www.interaction-design.org/literature/topics/ux-design"
    },
    "cicd": {
        "title": "CI/CD",
        "text": "CI/CD (Continuous Integration and Continuous Delivery / Continuous Deployment) is a foundational DevOps engineering methodology that automates the building, testing, validation, and deployment of software changes into production environments. Continuous Integration ensures that developers merge code changes frequently into a shared repository, triggering automated builds and unit test suites to detect regressions early. Continuous Delivery automates the release pipeline so that tested artifacts can be deployed to staging or production with minimal manual intervention. Common CI/CD tools include GitHub Actions, GitLab CI, Jenkins, and AWS CodePipeline. For software engineers and DevOps specialists, CI/CD pipelines guarantee software quality, reduce release risk, and accelerate delivery velocity. Beginners should first learn automated testing and GitHub Actions workflow syntax (.github/workflows), authoring pipelines to run linting and unit tests on every Pull Request, before learning automated container builds and zero-downtime deployment strategies.",
        "source": "GitHub Actions Documentation",
        "url": "https://docs.github.com/en/actions",
        "course_title": "CI/CD Concepts with GitHub Actions",
        "course_url": "https://docs.github.com/en/actions/learn-github-actions/understanding-github-actions"
    },
    "csharp": {
        "title": "C#",
        "text": "C# (C-Sharp) is a modern, object-oriented, strongly typed programming language developed by Microsoft as part of the open-source, cross-platform .NET ecosystem. C# combines the power of C++ with the productivity of managed runtime environments, featuring garbage collection, type safety, LINQ (Language Integrated Query) for native data querying, asynchronous programming via async/await, pattern matching, records, and memory management via spans. C# is widely used to develop enterprise backend web services (ASP.NET Core), cloud applications on Azure, desktop applications, and cross-platform video games via Unity. For software engineers, C# offers enterprise-grade performance and clean architecture. Beginners should first learn C# syntax, object-oriented principles, collections, and LINQ, before advancing to building ASP.NET Core Web APIs, entity modeling with Entity Framework Core, and dependency injection.",
        "source": "Microsoft C# Documentation",
        "url": "https://learn.microsoft.com/en-us/dotnet/csharp/",
        "course_title": "C# Official Tutorials",
        "course_url": "https://learn.microsoft.com/en-us/dotnet/csharp/tour-of-csharp/"
    },
    "cpp": {
        "title": "C++",
        "text": "C++ is a high-performance, general-purpose systems programming language that extends C with object-oriented, generic, and functional programming features. Renowned for its zero-cost abstractions, deterministic resource management via RAII (Resource Acquisition Is Initialization), direct memory management via pointers, and native hardware access, C++ is the language of choice for performance-critical software including game engines (Unreal Engine), operating systems, database storage engines, financial high-frequency trading platforms, and embedded robotics. Key features include templates, the Standard Template Library (STL: vectors, maps, algorithms), smart pointers (unique_ptr, shared_ptr), move semantics, and multithreading. Beginners should first master basic syntax, memory addresses, pointers, and references, before learning RAII, custom class constructors/destructors, STL data structures, and modern C++ features (C++17/20).",
        "source": "C++ Reference Documentation",
        "url": "https://en.cppreference.com/w/",
        "course_title": "Learn C++ Tutorials",
        "course_url": "https://www.learncpp.com/"
    },
    "typescript": {
        "title": "TypeScript",
        "text": "TypeScript is an open-source, strongly typed superset of JavaScript developed by Microsoft that compiles down to clean, standards-compliant JavaScript. By introducing static typing, TypeScript enables compile-time type verification, rich code autocompletion, refactoring safety, and self-documenting codebases across frontend and backend applications. Key capabilities include type annotations, interfaces, custom type aliases, generics, union and intersection types, enums, utility types (Partial, Pick, Omit), and strict null checking. In modern software engineering, TypeScript has become the standard for large-scale web applications, adopted across major frameworks including React, Angular, Vue, and Node.js backends. Beginners should first master modern JavaScript, then learn basic type primitives, interfaces, function signatures, and union types, before progressing to generics, utility types, and integrating TypeScript with React or Node.js.",
        "source": "TypeScript Official Documentation",
        "url": "https://www.typescriptlang.org/docs/",
        "course_title": "TypeScript Handbook & Getting Started",
        "course_url": "https://www.typescriptlang.org/docs/handbook/intro.html"
    },
    "django": {
        "title": "Django",
        "text": "Django is a high-level, 'batteries-included' open-source Python web framework designed to encourage rapid development and clean, pragmatic design. Built around the Model-View-Template (MVT) architecture, Django provides a robust suite of native tools including an Object-Relational Mapper (ORM), automated database migrations, a secure authentication system, an automatically generated admin dashboard, and cross-site request forgery (CSRF) protection. Extended with Django REST Framework (DRF), it is widely utilized to build scalable, secure RESTful web APIs for web and mobile frontends. Beginners should first learn Django project structure, defining models, running migrations, URL routing, and view functions, before advancing to building REST APIs with Django REST Framework, authentication, and database query optimization.",
        "source": "Django Official Documentation",
        "url": "https://docs.djangoproject.com/",
        "course_title": "Django Official Getting Started Tutorial",
        "course_url": "https://docs.djangoproject.com/en/stable/intro/tutorial01/"
    },
    "fastapi": {
        "title": "FastAPI",
        "text": "FastAPI is a modern, high-performance web framework for building APIs with Python 3.8+ based on standard Python type hints and the Starlette / Pydantic ecosystem. Known for its speed, FastAPI achieves performance on par with NodeJS and Go through native asynchronous programming (async/await). Key features include automatic interactive API documentation generation (Swagger UI and ReDoc), automatic request validation and serialization via Pydantic models, dependency injection, and native OAuth2/JWT security utilities. In modern software and AI engineering, FastAPI is the top framework for serving machine learning models, microservices, and asynchronous web backends. Beginners should first learn Python type hints and async/await syntax, then practice creating route endpoints, Pydantic schemas, path/query parameters, and dependency injection, before deploying production applications with Uvicorn.",
        "source": "FastAPI Documentation",
        "url": "https://fastapi.tiangolo.com/",
        "course_title": "FastAPI Official Tutorial",
        "course_url": "https://fastapi.tiangolo.com/tutorial/"
    },
    "problemsolving": {
        "title": "Problem Solving",
        "text": "Problem Solving in software engineering is the methodical ability to take ambiguous requirements, algorithmic hurdles, or software bugs and break them down into structured, testable components to reach optimal solutions. The engineering problem-solving process begins with understanding problem constraints and edge cases, abstracting domain concepts, formulating step-by-step algorithms, evaluating time and space tradeoffs, and methodically debugging unexpected states using log traces and debugger tools. This fundamental capability transcends specific programming languages and tooling, forming the primary determinant of software engineering competency. Beginners should practice decomposing word problems into pseudocode, writing unit test cases to capture edge cases, and methodically isolating bugs through evidence-based debugging rather than guesswork.",
        "source": "Software Engineering Problem Solving Principles",
        "url": "https://docs.python.org/3/tutorial/index.html",
        "course_title": "Algorithmic Problem Solving",
        "course_url": "https://docs.python.org/3/tutorial/"
    },
    "communication": {
        "title": "Communication",
        "text": "Technical Communication is the essential professional capability to explain complex engineering concepts, design decisions, trade-offs, and project updates clearly and concisely to diverse stakeholders (fellow developers, product managers, executive leaders, and non-technical clients). Key modalities include writing comprehensive README files, authoring detailed architectural decision records (ADRs), conducting constructive pull request code reviews, documenting REST APIs, presenting sprint demos, and asking precise technical questions. Strong communication ensures that engineering teams collaborate effectively, eliminate misunderstandings, and align technical implementations with business objectives. Beginners should practice writing clear commit messages, explaining their code's architecture out loud to peers, and authoring clean technical documentation for every project they build.",
        "source": "Technical Writing & Communication Guidelines",
        "url": "https://developer.mozilla.org/en-US/docs/MDN/Writing_guidelines",
        "course_title": "Google Technical Writing Courses",
        "course_url": "https://developers.google.com/tech-writing"
    }
}

SKILL_QUERY_PATTERNS = [
    ("javascript", [r"\bjavascript\b", r"\bjs\b"]),
    ("typescript", [r"\btypescript\b", r"\bts\b"]),
    ("java", [r"\bjava\b"]),
    ("python", [r"\bpython\b", r"\bpython3\b"]),
    ("mysql", [r"\bmysql\b"]),
    ("postgresql", [r"\bpostgres(ql)?\b"]),
    ("mongodb", [r"\bmongodb\b", r"\bmongo\b"]),
    ("sql", [r"\bsql\b"]),
    ("html", [r"\bhtml5?\b"]),
    ("css", [r"\bcss3?\b"]),
    ("react", [r"\breact(\.js|js)?\b"]),
    ("angular", [r"\bangular\b"]),
    ("nodejs", [r"\bnode\.?js\b", r"\bnodejs\b"]),
    ("springboot", [r"\bspring\s*boot\b"]),
    ("flask", [r"\bflask\b"]),
    ("django", [r"\bdjango\b"]),
    ("fastapi", [r"\bfastapi\b"]),
    ("docker", [r"\bdocker\b"]),
    ("kubernetes", [r"\bkubernetes\b", r"\bk8s\b"]),
    ("terraform", [r"\bterraform\b"]),
    ("aws", [r"\baws\b", r"\bamazon\s+web\s+services\b"]),
    ("linux", [r"\blinux\b"]),
    ("git", [r"\bgit\b", r"\bgithub\b"]),
    ("restapi", [r"\brest\s*apis?\b", r"\brestful\b", r"\brest\b"]),
    ("tensorflow", [r"\btensorflow\b", r"\btf\b"]),
    ("pytorch", [r"\bpytorch\b"]),
    ("firebase", [r"\bfirebase\b"]),
    ("deeplearning", [r"\bdeep\s+learning\b", r"\bdl\b"]),
    ("machinelearning", [r"\bmachine\s+learning\b", r"\bml\b"]),
    ("artificialintelligence", [r"\bartificial\s+intelligence\b", r"\bai\b"]),
    ("pandas", [r"\bpandas\b"]),
    ("numpy", [r"\bnumpy\b"]),
    ("statistics", [r"\bstatistics\b", r"\bstats\b"]),
    ("powerbi", [r"\bpower\s*bi\b"]),
    ("tableau", [r"\btableau\b"]),
    ("excel", [r"\bexcel\b"]),
    ("msoffice", [r"\bms\s*office\b", r"\bmicrosoft\s+office\b"]),
    ("figma", [r"\bfigma\b"]),
    ("uiux", [r"\bui\s*/?\s*ux\b"]),
    ("networking", [r"\bnetworking\b", r"\bnetwork\b"]),
    ("tcpip", [r"\btcp\s*/?\s*ip\b"]),
    ("siem", [r"\bsiem\b"]),
    ("iam", [r"\biam\b"]),
    ("owasp", [r"\bowasp\b"]),
    ("activedirectory", [r"\bactive\s+directory\b"]),
    ("cicd", [r"\bci\s*/?\s*cd\b"]),
    ("csharp", [r"\bc#\b", r"\bcsharp\b"]),
    ("cpp", [r"\bc\+\+\b", r"\bcpp\b"]),
    ("dsabasics", [r"\bdsa\b", r"\bdata\s+structures?\b"]),
    ("oopsconcepts", [r"\boop\b", r"\boops\b", r"\bobject\s+oriented\b"]),
    ("problemsolving", [r"\bproblem\s+solving\b"]),
    ("communication", [r"\bcommunication\b"]),
]

def _resolve_response_links(user_msg, answer_text, skill_gaps, history):
    msg = user_msg.strip().lower()

    # Rule 1: Greetings, casual salutations, or simple closings must NOT display reference or course links
    if re.match(r'^\s*(hi+|hello+|hey+|greetings|good\s+(morning|afternoon|evening)|howdy|how\s+are\s+you|thank\s+you|thanks|bye|goodbye)\b[!?.]*\s*$', msg):
        return "", "", "", ""

    is_learning = bool(re.search(
        r'\b(learn|learning|course|tutorial|tutorials|study|roadmap|guide|how\s+to\s+learn|how\s+can\s+i\s+learn|path|start\s+learning|resource|resources|improve|practice|steps\s+to)\b',
        msg
    ))

    matched_key = None

    # Step 1: Detect explicit technology mentioned directly in the user question
    earliest_pos = None
    for key, patterns in SKILL_QUERY_PATTERNS:
        for p in patterns:
            m = re.search(p, msg)
            if m:
                if earliest_pos is None or m.start() < earliest_pos:
                    earliest_pos = m.start()
                    matched_key = key
                break


    # Step 2: Handle Skill Gap / prioritization questions (e.g. "What skills should I improve first?")
    if not matched_key:
        is_gap_query = bool(re.search(
            r'\b(what\s+skills?|which\s+skills?|skill\s+gaps?|improve\s+first|focus\s+on\s+first|priority|prioritize|first\s+steps?|recommend(ed)?\s+skills?)\b',
            msg
        ))
        if is_gap_query:
            ans_low = answer_text.lower()
            # Look for whichever skill gap was emphasized in the AI answer
            for key, patterns in SKILL_QUERY_PATTERNS:
                if any(key in str(g).lower().replace(' ', '').replace('.', '') for g in skill_gaps):
                    if any(re.search(p, ans_low) for p in patterns):
                        matched_key = key
                        break
            # Fall back to the first skill gap in the user context if present in map
            if not matched_key and skill_gaps:
                for g in skill_gaps:
                    g_clean = str(g).lower().replace(' ', '').replace('.', '')
                    for key, patterns in SKILL_QUERY_PATTERNS:
                        if key in g_clean or g_clean in key:
                            matched_key = key
                            break
                    if matched_key:
                        break
            is_learning = True

    # Step 3: Handle follow-up questions referencing previous technology in conversation history
    if not matched_key and history:
        if re.search(r'\b(it|this|that|the\s+same|more\s+details|frameworks|libraries|projects)\b', msg):
            hist_text = " ".join(h.get("content", "") for h in history[-3:]).lower()
            for key, patterns in SKILL_QUERY_PATTERNS:
                if any(re.search(p, hist_text) for p in patterns):
                    matched_key = key
                    break

    # If question is general or not about a verified technology, return NO links
    if not matched_key:
        return "", "", "", ""

    info = SKILL_KNOWLEDGE_MAP.get(matched_key)
    if not info:
        return "", "", "", ""

    ref_url = info.get("url", "")
    ref_title = "Open reference" if ref_url else ""
    course_url = info.get("course_url", "") if is_learning else ""
    course_title = "Open course" if course_url else ""

    return ref_url, ref_title, course_url, course_title

@app.route("/api/skillgap/chat", methods=["POST", "OPTIONS"])
def skillgap_chat():
    """Answer questions from the Skill Gap page using the current page context."""

    # ---------------------------------------------------------
    # HANDLE CORS PREFLIGHT
    # ---------------------------------------------------------
    if request.method == "OPTIONS":
        return ("", 204)

    # ---------------------------------------------------------
    # AI API KEYS & CONFIGURATION
    # ---------------------------------------------------------
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    if not openai_key and not gemini_key:
        load_local_env()
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    if not openai_key and not gemini_key:
        return jsonify({
            "success": False,
            "error": (
                "CareerAI chat is not configured. "
                "Add OPENAI_API_KEY to the server .env file."
            )
        }), 503

    # ---------------------------------------------------------
    # READ REQUEST DATA
    # ---------------------------------------------------------
    body = request.get_json(silent=True) or {}

    message = str(
        body.get("message") or ""
    ).strip()

    history = body.get("history") or []
    context = body.get("context") or {}

    if not message:
        return jsonify({
            "success": False,
            "error": "Message is required."
        }), 400

    # Fast response for pure greetings (instant, no timeout, zero unnecessary links)
    pure_greeting = re.match(
        r'^\s*(hi+|hello+|hey+|greetings|good\s+(morning|afternoon|evening)|howdy|how\s+are\s+you)\b[!?.]*\s*$',
        message.strip().lower()
    )
    if pure_greeting:
        return jsonify({
            "success": True,
            "answer": "Hello! How can I help you with your career or learning goals today?",
            "reference_url": "",
            "reference_title": "",
            "course_url": "",
            "course_title": "",
        })

    # ---------------------------------------------------------
    # CLEAN CHAT HISTORY
    # ---------------------------------------------------------
    clean_history = []

    for item in history[-10:]:
        if not isinstance(item, dict):
            continue

        role = str(item.get("role") or "").strip().lower()
        content = str(item.get("content") or "").strip()

        if role not in {"user", "assistant"}:
            continue
        if not content:
            continue

        clean_history.append({
            "role": role,
            "content": content[:2000]
        })

    # ---------------------------------------------------------
    # READ SKILL GAP CONTEXT
    # ---------------------------------------------------------
    target_role = str(context.get("targetRole") or "").strip()
    detected_skills = context.get("detectedSkills") or []
    matched_skills = context.get("matchedSkills") or []
    skill_gaps = context.get("skillGaps") or []
    coverage = str(context.get("matchCoverage") or "").strip()

    # ---------------------------------------------------------
    # CLEAN SKILL LISTS
    # ---------------------------------------------------------
    def _clean_list(values, limit=40):
        result = []
        if not isinstance(values, list):
            values = [values]

        for value in values:
            if isinstance(value, dict):
                value = (
                    value.get("skill")
                    or value.get("name")
                    or value.get("title")
                    or ""
                )
            value = str(value).strip()
            if value:
                result.append(value[:120])
        return result[:limit]

    detected_skills = _clean_list(detected_skills)
    matched_skills = _clean_list(matched_skills)
    skill_gaps = _clean_list(skill_gaps)

    # ---------------------------------------------------------
    # BUILD CONTEXT
    # ---------------------------------------------------------
    context_text = json.dumps(
        {
            "targetRole": target_role,
            "detectedSkills": detected_skills,
            "matchedSkills": matched_skills,
            "skillGaps": skill_gaps,
            "matchCoverage": coverage,
        },
        ensure_ascii=False
    )

    # ---------------------------------------------------------
    # BUILD CHAT HISTORY
    # ---------------------------------------------------------
    history_text = "\n".join(
        f'{item["role"]}: {item["content"]}'
        for item in clean_history
    )

    # ---------------------------------------------------------
    # AI PROMPT
    # ---------------------------------------------------------
    prompt = f"""
You are CareerAI Assistant, an intelligent mentor inside a student's Skill Gap Analysis page.

Follow these strict guidelines:
1. GREETINGS:
   If the student sends a simple greeting ("Hi", "Hello", "How are you?"), return a short greeting such as:
   "Hello! How can I help you with your career or learning goals today?"
   Do NOT provide a technical explanation or dump skill lists for a greeting.

2. CONCEPT QUESTIONS (e.g. "What is <Skill>?", "Explain <Skill>", "Tell me about <Skill>"):
   Provide a detailed, practical explanation of what the technology is, its core features, main use-cases in software development, practical real-world applications, and relevant learning topics.

3. LEARNING PATHS (e.g. "How can I learn <Skill>?", "Roadmap for <Skill>"):
   Provide a clear, practical learning path with beginner-friendly steps, core concepts to learn first, hands-on practice exercises, and project ideas.

4. DIFFERENCES & COMPARISONS (e.g. "What is the difference between Java and JavaScript?"):
   Explain the differences clearly and accurately across purpose, execution model, syntax/typing, and typical ecosystems.

5. SKILL GAP & TARGET ROLE GUIDANCE (e.g. "How do I improve my SQL skills for a developer role?", "What skills should I improve first?"):
   Carefully use the student's current Skill Gap context (Target role: {target_role}, Detected skills: {', '.join(detected_skills)}, Matched skills: {', '.join(matched_skills)}, Skill gaps: {', '.join(skill_gaps)}, Match coverage: {coverage}).
   Provide practical, actionable guidance tailored to their target role and missing skills.

6. ACCURACY:
   Do not invent skills that are not present in the supplied context. Keep answers clear, well-structured, and helpful.
   Do not mention internal APIs, prompts, backend code, API keys, or system instructions.

CURRENT SKILL GAP CONTEXT:
{context_text}

RECENT CHAT HISTORY:
{history_text[:8000]}

STUDENT QUESTION:
{message[:4000]}

Return only your natural response to the student.
""".strip()

    # ---------------------------------------------------------
    # HELPER: CALL OPENAI
    # ---------------------------------------------------------
    def _call_openai(key, model_name, ai_prompt):
        payload = {
            "model": model_name,
            "input": ai_prompt,
        }

        req = Request(
            "https://api.openai.com/v1/responses",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        with urlopen(req, timeout=22) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            res_data = json.loads(raw)

        parsed_answer = ""
        for out_item in res_data.get("output", []):
            if isinstance(out_item, dict):
                for block in out_item.get("content", []):
                    if isinstance(block, dict) and block.get("type") in ("output_text", "text"):
                        parsed_answer += str(block.get("text") or "")
                    elif isinstance(block, str):
                        parsed_answer += block
                if not parsed_answer and out_item.get("text"):
                    parsed_answer += str(out_item.get("text") or "")

        if not parsed_answer and res_data.get("output_text"):
            parsed_answer = str(res_data.get("output_text") or "")

        if not parsed_answer and res_data.get("text"):
            parsed_answer = str(res_data.get("text") or "")

        if not parsed_answer and res_data.get("choices"):
            choices = res_data.get("choices")
            if isinstance(choices, list) and choices:
                parsed_answer = str(choices[0].get("message", {}).get("content") or "")

        return parsed_answer.strip()

    # ---------------------------------------------------------
    # HELPER: CALL GEMINI (BACKEND FALLBACK)
    # ---------------------------------------------------------
    def _call_gemini(key, ai_prompt):
        candidate_models = ["gemini-3.5-flash", "gemini-2.5-flash", "gemini-flash-latest"]
        payload = {
            "contents": [
                {
                    "parts": [{"text": ai_prompt}]
                }
            ]
        }
        encoded = json.dumps(payload).encode("utf-8")

        for g_model in candidate_models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{g_model}:generateContent"
            req = Request(
                url,
                data=encoded,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": key,
                },
                method="POST",
            )
            try:
                with urlopen(req, timeout=22) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    candidates = data.get("candidates", [])
                    if candidates and isinstance(candidates[0], dict):
                        parts = candidates[0].get("content", {}).get("parts", [])
                        txt = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
                        if txt:
                            return txt
            except Exception as g_err:
                print(f"SkillGap chat Gemini attempt with {g_model} failed:", repr(g_err))
                continue

        return ""

    # ---------------------------------------------------------
    # EXECUTION FLOW
    # ---------------------------------------------------------
    answer = ""
    provider_error_msg = ""
    status_code = 502
    openai_failed = False
    allow_fallback = True
    model = os.getenv("OPENAI_MODEL", "").strip() or "gpt-6-luna"

    # Step 1: Try OpenAI first if key configured
    if openai_key:
        try:
            answer = _call_openai(openai_key, model, prompt)
            if not answer:
                raise ValueError("OpenAI returned an empty response.")
        except HTTPError as error:
            openai_failed = True
            detail = ""
            try:
                detail = error.read().decode("utf-8", errors="replace")
            except Exception:
                detail = ""

            print(f"SkillGap Chat OpenAI HTTP Error {error.code}: {detail[:500]}")

            if error.code == 401:
                status_code = 401
                allow_fallback = False
                provider_error_msg = "The configured AI API key is invalid. Please check OPENAI_API_KEY in your .env file."
            elif error.code == 429:
                status_code = 429
                allow_fallback = True
                lower_detail = detail.lower()
                if (
                    "insufficient_quota" in lower_detail
                    or "credit_balance_exhausted" in lower_detail
                    or "quota" in lower_detail
                    or "billing" in lower_detail
                    or "credits" in lower_detail
                    or "exceeded your current quota" in lower_detail
                ):
                    provider_error_msg = "The AI service quota or credits are unavailable. Please check the configured API project."
                else:
                    provider_error_msg = "The AI service is temporarily rate-limited. Please try again shortly."
            elif error.code == 400:
                status_code = 400
                allow_fallback = True
                provider_error_msg = "CareerAI could not process the request. Please check the configured AI model configuration."
            elif error.code == 404:
                status_code = 404
                allow_fallback = False
                provider_error_msg = f"The configured AI model '{model}' was not found. Please check OPENAI_MODEL in your .env file."
            else:
                status_code = error.code if 400 <= error.code <= 599 else 502
                allow_fallback = True
                provider_error_msg = "CareerAI could not process the chat request right now. Please try again."

        except URLError as error:
            openai_failed = True
            status_code = 502
            allow_fallback = True
            print("SkillGap chat OpenAI connection error:", error)
            provider_error_msg = "CareerAI could not connect to OpenAI. Please check your internet connection and try again."

        except TimeoutError as error:
            openai_failed = True
            status_code = 504
            allow_fallback = True
            print("SkillGap chat OpenAI timeout:", error)
            provider_error_msg = "CareerAI took too long to respond. Please try again."

        except Exception as error:
            openai_failed = True
            status_code = 502
            allow_fallback = True
            print("SkillGap chat OpenAI unexpected error:", repr(error))
            provider_error_msg = "CareerAI received an empty response. Please try again."

    # Step 2: Fallback to Gemini if OpenAI failed or unconfigured
    if (not answer and allow_fallback) and gemini_key:
        try:
            print("SkillGap chat: Attempting Gemini fallback...")
            fallback_answer = _call_gemini(gemini_key, prompt)
            if fallback_answer:
                print("SkillGap chat: Gemini fallback succeeded.")
                answer = fallback_answer
        except Exception as g_err:
            print("SkillGap chat Gemini fallback error:", repr(g_err))

    # Step 3: Handle result
    if answer:
        if answer.startswith("```") and answer.endswith("```"):
            lines = answer.splitlines()
            if len(lines) >= 2:
                answer = "\n".join(lines[1:-1]).strip()
        if answer.lower().startswith("text"):
            answer = answer[4:].strip()

        # Dynamically determine reference and course links based on user question and intent
        ref_url, ref_title, crs_url, crs_title = _resolve_response_links(
            message, answer, skill_gaps, clean_history
        )

        return jsonify({
            "success": True,
            "answer": answer,
            "reference_url": ref_url,
            "reference_title": ref_title,
            "course_url": crs_url,
            "course_title": crs_title,
        })

    final_error = provider_error_msg or "CareerAI chat is temporarily unavailable. Please try again."
    return jsonify({
        "success": False,
        "error": final_error
    }), status_code



# =========================================================
# ADZUNA LIVE JOB / INTERNSHIP DATA
# =========================================================

ADZUNA_BASE_URL = "https://api.adzuna.com/v1/api"
ADZUNA_COUNTRY = "in"
ADZUNA_DEFAULT_RESULTS = 50
ADZUNA_TIMEOUT_SECONDS = 15

def get_adzuna_credentials():
    app_id = os.getenv("ADZUNA_APP_ID", "").strip()
    app_key = os.getenv("ADZUNA_APP_KEY", "").strip()
    if not app_id or not app_key:
        load_local_env()
        app_id = os.getenv("ADZUNA_APP_ID", "").strip()
        app_key = os.getenv("ADZUNA_APP_KEY", "").strip()

    if not app_id or not app_key:
        raise RuntimeError(
            "Adzuna API credentials are missing. "
            "Set ADZUNA_APP_ID and ADZUNA_APP_KEY in the server .env file."
        )

    return app_id, app_key


def fetch_adzuna_jobs(query, location="", page=1, results_per_page=50):
    app_id, app_key = get_adzuna_credentials()

    params = {
        "app_id": app_id,
        "app_key": app_key,
        "results_per_page": max(1, min(int(results_per_page), 50)),
        "what": query,
        "sort_by": "date",
        "content-type": "application/json",
    }

    if location:
        params["where"] = location

    url = (
        f"{ADZUNA_BASE_URL}/jobs/{ADZUNA_COUNTRY}/search/"
        f"{max(1, int(page))}?{urlencode(params)}"
    )

    req = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "CareerAI/1.0",
        },
        method="GET",
    )

    try:
        with urlopen(req, timeout=ADZUNA_TIMEOUT_SECONDS) as response:
            status = getattr(response, "status", 200)
            body = response.read().decode("utf-8")

        if status != 200:
            raise RuntimeError(f"Adzuna returned HTTP {status}.")

        payload = json.loads(body)

    except HTTPError as error:
        detail = ""
        try:
            detail = error.read().decode("utf-8", errors="replace")
        except Exception:
            pass

        raise RuntimeError(
            f"Adzuna request failed with HTTP {error.code}."
            + (f" {detail[:300]}" if detail else "")
        ) from error

    except URLError as error:
        raise RuntimeError(
            f"Could not reach Adzuna: {error.reason}"
        ) from error

    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Adzuna returned an invalid JSON response."
        ) from error

    results = payload.get("results")

    if not isinstance(results, list):
        raise RuntimeError(
            "Adzuna response did not contain a valid results list."
        )

    return payload


def normalize_adzuna_job(job):
    location = job.get("location") or {}
    company = job.get("company") or {}
    category = job.get("category") or {}

    contract_time = job.get("contract_time") or ""
    contract_type = job.get("contract_type") or ""

    job_type = contract_time or contract_type

    salary_min = job.get("salary_min")
    salary_max = job.get("salary_max")

    salary = ""
    if salary_min is not None and salary_max is not None:
        salary = f"{salary_min} - {salary_max}"
    elif salary_min is not None:
        salary = str(salary_min)
    elif salary_max is not None:
        salary = str(salary_max)

    redirect_url = str(job.get("redirect_url") or "").strip()

    return {
        "id": f"adzuna:{job.get('id', '')}",
        "title": job.get("title") or "",
        "company": company.get("display_name") or "",
        "location": location.get("display_name") or "",
        "experience": "",
        "skills": [],
        "type": job_type,
        "description": job.get("description") or "",
        "salary": salary,
        "salaryMin": salary_min,
        "salaryMax": salary_max,
        "category": category.get("label") or "",
        "created": job.get("created") or "",
        "applyUrl": redirect_url,
        "redirectUrl": redirect_url,
        "redirect_url": redirect_url,
        "url": redirect_url,
        "link": redirect_url,
        "apply_url": redirect_url,
        "source": "Adzuna",
    }


# =========================================================
# JOOBLE LIVE JOB DATA
# =========================================================


JOOBLE_BASE_URL = "https://in.jooble.org/api"
JOOBLE_TIMEOUT_SECONDS = 15
JOOBLE_DEFAULT_RESULTS = 50

def get_jooble_credentials():
    api_key = os.getenv("JOOBLE_API_KEY", "").strip()

    if not api_key:
        raise RuntimeError(
            "Jooble API credentials are missing. "
            "Set JOOBLE_API_KEY in the server .env file."
        )

    return api_key


def fetch_jooble_jobs(query, location="", page=1, results_per_page=50):
    """
    Fetch live India listings from Jooble.

    Jooble expects an HTTP POST with a JSON body and the API key in the
    regional endpoint path. The India key must be generated from the India
    Jooble domain.
    """
    api_key = get_jooble_credentials()

    params = {
        "keywords": query,
        "location": location or "India",
        "page": str(max(1, int(page))),
        "ResultOnPage": max(1, min(int(results_per_page), 50)),
        "SearchMode": 0,
        "companysearch": False,
    }

    url = f"{JOOBLE_BASE_URL}/{api_key}"

    req = Request(
        url,
        data=json.dumps(params).encode("utf-8"),
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "CareerAI/1.0",
        },
        method="POST",
    )

    last_error = None

    for attempt in range(2):
        try:
            with urlopen(req, timeout=JOOBLE_TIMEOUT_SECONDS) as response:
                status = getattr(response, "status", 200)
                body = response.read().decode("utf-8", errors="replace")

            if status != 200:
                raise RuntimeError(f"Jooble returned HTTP {status}.")

            payload = json.loads(body)

            if not isinstance(payload, dict):
                raise RuntimeError("Jooble returned an invalid response.")

            jobs = payload.get("jobs")
            if not isinstance(jobs, list):
                payload["jobs"] = []

            return payload

        except HTTPError as error:
            last_error = error
            if error.code in (429, 502, 503, 504) and attempt < 2:
                time.sleep(0.25 * (attempt + 1))
                continue

            detail = ""
            try:
                detail = error.read().decode("utf-8", errors="replace")
            except Exception:
                pass

            detail = re.sub(r"<[^>]+>", " ", detail)
            detail = re.sub(r"\s+", " ", detail).strip()[:180]

            raise RuntimeError(
                f"Jooble request failed with HTTP {error.code}."
                + (f" {detail}" if detail else "")
            ) from error

        except URLError as error:
            last_error = error
            if attempt < 2:
                time.sleep(0.25 * (attempt + 1))
                continue
            raise RuntimeError(
                f"Could not reach Jooble: {error.reason}"
            ) from error

        except json.JSONDecodeError as error:
            raise RuntimeError(
                "Jooble returned an invalid JSON response."
            ) from error

    raise RuntimeError("Jooble is temporarily unavailable. Please retry.") from last_error


def normalize_jooble_job(job):
    """Map Jooble's live listing fields into the same CareerAI card shape."""
    salary = str(job.get("salary") or "").strip()

    company_logo = job.get("company_logo") or job.get("logo") or job.get("logo_url") or ""
    link = str(job.get("link") or "").strip()

    return {
        "id": f"jooble:{job.get('id') or link or ''}",
        "title": str(job.get("title") or "").strip(),
        "company": str(job.get("company") or "").strip(),
        "companyLogo": str(company_logo).strip(),
        "location": str(job.get("location") or "").strip(),
        "experience": "",
        "skills": [],
        "type": str(job.get("type") or "").strip(),
        "description": str(job.get("snippet") or "").strip(),
        "salary": salary,
        "salaryMin": None,
        "salaryMax": None,
        "category": "",
        "created": str(job.get("updated") or "").strip(),
        "applyUrl": link,
        "redirectUrl": link,
        "redirect_url": link,
        "url": link,
        "link": link,
        "apply_url": link,
        "jobSource": str(job.get("source") or "").strip(),
        # Keep the frontend source label generic. Provider names stay backend-only.
        "source": "Live",
        "isInternship": False,
    }


def _role_groups(requested_role):
    """Build title-level synonym groups for a career role."""
    role = re.sub(r"[^a-z0-9+#.]+", " ", str(requested_role or "").lower()).strip()
    tokens = [t for t in re.findall(r"[a-z0-9+#.]+", role) if len(t) >= 2]
    synonyms = {
        "cloud": ["cloud", "aws", "azure", "gcp", "cloud computing"],
        "computing": ["computing", "cloud", "cloud computing", "aws", "azure", "gcp"],
        "engineer": ["engineer", "engineering", "devops", "sre", "platform engineer", "infrastructure engineer", "architect"],
        "architect": ["architect", "architecture", "cloud architect", "solution architect", "solutions architect"],
        "developer": ["developer", "development", "software engineer", "programmer"],
        "software": ["software", "software engineer", "developer"],
        "data": ["data", "data engineer", "data scientist", "data analyst"],
        "analyst": ["analyst", "analytics"],
        "devops": ["devops", "dev ops", "sre", "platform engineer", "site reliability"],
        "security": ["security", "cybersecurity", "cyber security", "soc"],
        "cybersecurity": ["cybersecurity", "cyber security", "security", "soc"],
        "ai": ["ai", "artificial intelligence", "machine learning", "ml"],
        "machine": ["machine learning", "ml", "ai"],
        "learning": ["machine learning", "ml", "ai"],
        "frontend": ["frontend", "front end", "ui developer", "react", "angular"],
        "backend": ["backend", "back end", "api developer", "server developer"],
        "designer": ["designer", "design", "ux", "ui"],
        "marketing": ["marketing", "growth", "brand"],
        "hr": ["human resources", "hr", "recruiter", "recruitment"],
        "finance": ["finance", "financial", "accounting", "accounts"],
        "sales": ["sales", "business development", "bd"],
    }
    return [(token, synonyms.get(token, [token])) for token in tokens]


def role_relevance_matches(job, requested_role):
    """Strict title-based relevance gate for live listings.

    Description-only keyword hits are deliberately not enough. This keeps a
    Cloud Engineer search from showing Sales/Finance/MBBS/UI listings merely
    because the description happens to mention cloud or engineering.
    """
    role = str(requested_role or "").strip().lower()
    if not role:
        return True

    title = re.sub(r"[^a-z0-9+#.]+", " ", str(job.get("title") or "").lower()).strip()
    if not title:
        return False

    groups = _role_groups(role)
    if not groups:
        return True

    # Internship/placement words are search modifiers, not role concepts.
    groups = [(token, terms) for token, terms in groups
              if token not in {"intern", "internship", "trainee", "apprentice", "coop", "co"}]

    # Exact phrase in title is always accepted.
    phrase = re.sub(r"[^a-z0-9+#.]+", " ", role).strip()
    if phrase and phrase in title:
        return True

    # Special engineering family handling. Cloud Engineer can legitimately be
    # advertised as Cloud Architect, Cloud DevOps, Cloud Infrastructure,
    # Platform Engineer, SRE, or Cloud Operations.
    if "cloud" in [x[0] for x in groups]:
        cloud_ok = any(term in title for term in dict(groups).get("cloud", ["cloud"]))
        engineering_terms = [
            "engineer", "engineering", "architect", "architecture", "devops",
            "sre", "platform", "infrastructure", "operations", "administrator",
            "admin", "site reliability"
        ]
        if cloud_ok and any(term in title for term in engineering_terms):
            return True

    # For ordinary compound roles require one title match from every concept.
    matched_groups = 0
    for _token, terms in groups:
        if any(term in title for term in terms):
            matched_groups += 1

    return matched_groups == len(groups)


def role_query_variants(query):
    """Generate several fast, role-focused provider queries.

    Adzuna and Jooble rank multi-word searches differently.  We therefore
    search a small set of synonyms in parallel, then apply the strict
    title-role and location gates before anything reaches the frontend.
    """
    original = re.sub(r"\s+", " ", str(query or "").strip())
    if not original:
        return []

    lower = original.lower()
    variants = [original]

    if "cloud" in lower:
        variants += [
            "Cloud Engineer", "Cloud Computing", "Cloud Architect",
            "Cloud DevOps", "Cloud Infrastructure", "Platform Engineer",
            "AWS Cloud", "Azure Cloud", "GCP Cloud"
        ]
    elif "devops" in lower or "dev ops" in lower:
        variants += [
            "DevOps Engineer", "DevOps", "Platform Engineer", "SRE",
            "Site Reliability Engineer", "Cloud DevOps"
        ]
    elif "software" in lower and ("developer" in lower or "engineer" in lower):
        variants += [
            "Software Engineer", "Software Developer", "Application Developer",
            "Full Stack Developer", "Backend Developer", "Frontend Developer"
        ]
    elif "frontend" in lower or "front end" in lower:
        variants += [
            "Frontend Developer", "Frontend Engineer", "Front End Developer",
            "UI Developer", "React Developer", "Web Developer"
        ]
    elif "backend" in lower or "back end" in lower:
        variants += [
            "Backend Developer", "Backend Engineer", "Back End Developer",
            "API Developer", "Server Developer"
        ]
    elif "full stack" in lower or "fullstack" in lower:
        variants += [
            "Full Stack Developer", "Full Stack Engineer", "Web Developer",
            "Software Engineer"
        ]
    elif "data" in lower:
        variants += [
            "Data Engineer", "Data Scientist", "Data Analyst",
            "Data Analytics", "Analytics Engineer"
        ]
    elif "security" in lower or "cyber" in lower:
        variants += [
            "Cybersecurity", "Cyber Security", "Information Security",
            "Security Engineer", "SOC Analyst"
        ]
    elif "machine learning" in lower or re.search(r"\bml\b", lower):
        variants += ["Machine Learning Engineer", "ML Engineer", "AI Engineer", "Data Scientist"]
    elif re.search(r"\b(ai|artificial intelligence)\b", lower):
        variants += ["AI Engineer", "Artificial Intelligence", "Machine Learning Engineer", "ML Engineer"]
    elif "marketing" in lower:
        variants += ["Marketing Manager", "Digital Marketing", "Growth Marketing", "Marketing Specialist"]
    elif "finance" in lower or "account" in lower:
        variants += ["Finance", "Financial Analyst", "Accounting", "Accounts"]
    elif "hr" in lower or "human resources" in lower:
        variants += ["HR", "Human Resources", "Recruiter", "Talent Acquisition"]
    elif "sales" in lower:
        variants += ["Sales", "Business Development", "Sales Executive", "Sales Manager"]
    elif "network" in lower:
        variants += ["Network Engineer", "Networking", "Network Administrator"]
    elif "database" in lower or re.search(r"\bdba\b", lower):
        variants += ["Database Engineer", "Database Administrator", "DBA", "SQL Developer"]
    elif "qa" in lower or "quality assurance" in lower or "testing" in lower:
        variants += ["QA Engineer", "Quality Assurance", "Test Engineer", "Software Tester"]
    else:
        tokens = [t for t in re.findall(r"[A-Za-z0-9+#.]+", original) if len(t) >= 3]
        if len(tokens) >= 2:
            variants.append(" ".join(tokens[:2]))

    out = []
    seen = set()
    for item in variants:
        key = re.sub(r"\s+", " ", str(item).lower()).strip()
        if key and key not in seen:
            seen.add(key)
            out.append(str(item).strip())

    return out[:8]

def normalize_location_text(value):
    text = str(value or "").lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()

def normalized_location_matches(job, requested_location):

    """Match a requested city against all useful location fields."""
    requested = normalize_location_text(requested_location)
    if not requested:
        return True

    values = []
    if isinstance(job, dict):
        for key in (
            "location", "where", "location_name", "city", "state",
            "region", "country", "display_location", "workplace_type"
        ):
            value = job.get(key)
            if isinstance(value, (list, tuple)):
                values.extend(value)
            elif isinstance(value, dict):
                values.extend(value.values())
            elif value:
                values.append(value)

        location_obj = job.get("location")
        if isinstance(location_obj, dict):
            for key in ("display_name", "name", "city", "region", "state", "country"):
                if location_obj.get(key):
                    values.append(location_obj.get(key))

    actual = normalize_location_text(" | ".join(str(v) for v in values if v))
    if not actual:
        return False
    if requested in actual:
        return True

    aliases = {
        "bangalore": ["bengaluru"], "bengaluru": ["bangalore"],
        "bombay": ["mumbai"], "mumbai": ["bombay"],
        "calcutta": ["kolkata"], "kolkata": ["calcutta"],
        "gurgaon": ["gurugram"], "gurugram": ["gurgaon"],
        "trivandrum": ["thiruvananthapuram"],
        "thiruvananthapuram": ["trivandrum"],
    }
    return any(alias in actual for alias in aliases.get(requested, []))

def job_identity(job):
    """Stable cross-provider identity for real listings.

    Provider-specific IDs are intentionally NOT used as the primary key because
    the same employer listing can have a different ID at each live provider.
    Title + company + location is the conservative cross-provider key.
    """
    if not isinstance(job, dict):
        return ""

    def norm(value):
        value = str(value or "").lower()
        value = re.sub(r"[^a-z0-9]+", " ", value)
        return re.sub(r"\s+", " ", value).strip()

    title = norm(job.get("title"))
    company = norm(
        job.get("company")
        or job.get("company_name")
        or job.get("employer")
    )
    location = norm(
        job.get("location")
        or job.get("where")
        or job.get("location_name")
    )

    if title and company:
        return f"{title}|{company}|{location}"

    source_id = norm(job.get("id"))
    return source_id or "|".join([title, company, location])


def merge_live_job_results(*job_groups):
    """
    Merge live listings from all enabled providers and remove obvious duplicates.
    Provider names are not exposed to the frontend.

    Accept any number of provider result groups so the jobs endpoint and
    internships endpoint can use the same merge helper without an argument
    count mismatch.
    """
    merged = []
    seen = set()

    for job in (
        item
        for group in job_groups
        for item in list(group or [])
    ):
        if not isinstance(job, dict):
            continue

        key = job_identity(job)
        if key and key in seen:
            continue

        if key:
            seen.add(key)

        merged.append(job)

    return merged

# =========================================================
# LIVE RESULT AGGREGATION
# =========================================================

def _safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _dedupe_jobs(items):
    merged = []
    seen = set()

    for item in items or []:
        if not isinstance(item, dict):
            continue

        key = job_identity(item)
        if key and key in seen:
            continue

        if key:
            seen.add(key)

        merged.append(item)

    return merged


def filter_adzuna_results_by_location(items, location):
    if not location:
        return items
    return [item for item in items if normalized_location_matches(item, location)]


def looks_like_internship(job):
    if not isinstance(job, dict):
        return False
    text = " ".join([
        str(job.get("title") or ""),
        str(job.get("type") or ""),
        str(job.get("contract_type") or ""),
        str(job.get("contract_time") or ""),
        str(job.get("description") or "")[:200]
    ]).lower()
    return bool(re.search(r"\b(intern(ship)?|trainee|apprentice(ship)?|co[- ]?op|placement)\b", text))


def _fetch_all_adzuna_pages(query, location, first_page, page_size, internship_only=False):

    """Fetch every available Adzuna page; if city-filtered search is empty, retry globally."""
    def collect(search_location):
        items=[]
        page=max(1, first_page)
        max_pages=1
        request_size=min(max(1, int(page_size)), 50)
        for _ in range(max_pages):
            payload=fetch_adzuna_jobs(query=query, location=search_location, page=page, results_per_page=request_size)
            raw=payload.get("results", []) or []
            raw=[x for x in raw if isinstance(x, dict)]
            if internship_only:
                raw=[x for x in raw if looks_like_internship(x)]
            else:
                raw=[x for x in raw if not looks_like_internship(x)]
            items.extend(raw)
            total=_safe_int(payload.get("count"), 0)
            fetched_page_count=len(payload.get("results", []) or [])
            if fetched_page_count == 0 or (total and page*request_size >= total) or fetched_page_count < request_size:
                break
            page += 1
        return items
    items=collect(location)
    if not items and location:
        items=collect("")
    return items


def _fetch_all_jooble_pages(query, location, first_page, page_size, internship_only=False):
    """Fetch every available Jooble page; retry without city parameter if needed."""
    def collect(search_location):
        items=[]
        page=max(1, first_page)
        max_pages=1
        request_size=min(max(1, int(page_size)), 50)
        for _ in range(max_pages):
            payload=fetch_jooble_jobs(query=query, location=search_location, page=page, results_per_page=request_size)
            raw=payload.get("jobs", []) or []
            raw=[x for x in raw if isinstance(x, dict)]
            if internship_only:
                raw=[x for x in raw if looks_like_internship(x)]
            else:
                raw=[x for x in raw if not looks_like_internship(x)]
            items.extend(raw)
            provider_total=_safe_int(payload.get("totalCount"), 0)
            fetched_page_count=len(payload.get("jobs", []) or [])
            if fetched_page_count == 0 or (provider_total and page*request_size >= provider_total) or fetched_page_count < request_size:
                break
            page += 1
        return items
    items=collect(location)
    if not items and location:
        items=collect("")
    return items


# =========================================================
# JOBS API — ADZUNA + JOOBLE ONLY
# =========================================================

@app.route("/api/jobs", methods=["GET"])
def get_jobs():
    query = request.args.get("q", "software developer").strip()
    location = request.args.get("location", "").strip()
    try: page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError): page = 1
    try: limit = int(request.args.get("limit", ADZUNA_DEFAULT_RESULTS))
    except (TypeError, ValueError): limit = ADZUNA_DEFAULT_RESULTS
    limit = max(1, min(limit, 50))
    if not query:
        return jsonify({"success": False, "source": "Live", "jobs": [], "message": "Enter a job search keyword."}), 400

    adzuna_jobs, jooble_jobs, errors, responded = [], [], [], []

    def search_adzuna():
        def one(q):
            raw=_fetch_all_adzuna_pages(q, location, page, limit, internship_only=False)
            raw=filter_adzuna_results_by_location(raw, location)
            return [normalize_adzuna_job(x) for x in raw]
        out=[]
        variants=role_query_variants(query)[:4]
        with ThreadPoolExecutor(max_workers=min(4,len(variants) or 1)) as pool:
            for future in as_completed([pool.submit(one,q) for q in variants]):
                try: out.extend(future.result())
                except Exception: pass
        return _dedupe_jobs(out)

    def search_jooble():
        def one(q):
            rows=[]
            raw=_fetch_all_jooble_pages(q, location, page, limit, internship_only=False)
            for x in raw:
                n=normalize_jooble_job(x)
                if n.get("applyUrl") and normalized_location_matches(n, location): rows.append(n)
            return rows
        out=[]
        variants=role_query_variants(query)[:4]
        with ThreadPoolExecutor(max_workers=min(4,len(variants) or 1)) as pool:
            for future in as_completed([pool.submit(one,q) for q in variants]):
                try: out.extend(future.result())
                except Exception: pass
        return _dedupe_jobs(out)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures={pool.submit(search_adzuna):"Adzuna", pool.submit(search_jooble):"Jooble"}
        for future in as_completed(futures):
            provider=futures[future]
            try:
                result=future.result(); responded.append(provider)
                if provider=="Adzuna": adzuna_jobs=result
                else: jooble_jobs=result
            except Exception as e:
                msg=f"{provider}: {e}"; errors.append(msg); print(f"[CareerAI live source warning] {msg}")

    jobs=merge_live_job_results(adzuna_jobs, jooble_jobs)
    jobs=[x for x in jobs if role_relevance_matches(x, query)]
    if not responded:
        return jsonify({"success":False,"source":"Live","jobs":[],"message":"Adzuna and Jooble are temporarily unavailable.","providerErrors":errors[:4]}),503
    return jsonify({
        "success":True,"source":"Live","jobs":jobs,"count":len(jobs),"totalCount":len(jobs),"page":page,
        "hasMore":False,"partial":bool(errors),"liveSourcesResponded":len(responded),
        "liveSourceStatus":{"responded":responded,"errors":errors,"counts":{"adzuna":len(adzuna_jobs),"jooble":len(jooble_jobs)}},
        "message":"Live job listings loaded." if jobs else "No live job listings matched this search."
    }),200


# =========================================================
# INTERNSHIP-SPECIFIC RELEVANCE (does not affect /api/jobs)
# =========================================================
def internship_role_relevance_matches(job, requested_role):
    """Strict title-based internship relevance check.

    This function is used ONLY by /api/internships.  A listing is accepted
    only when its title contains a meaningful signal for the requested role
    family.  A generic title such as "Intern", "Trainee", or "Apprentice"
    is never accepted just because the description mentions the role.
    """
    role = re.sub(r"\s+", " ", str(requested_role or "").lower()).strip()
    title = re.sub(r"\s+", " ", str(job.get("title") or "").lower()).strip()
    if not role or not title:
        return False

    # The listing must identify itself as an internship/trainee/co-op/etc.
    # in the title or explicit type fields. Description-only mentions are not
    # sufficient.
    explicit = " ".join([
        title,
        str(job.get("type") or "").lower(),
        str(job.get("contract_type") or "").lower(),
        str(job.get("contract_time") or "").lower(),
    ])
    if not re.search(r"\b(intern(ship)?|trainee|apprentice(ship)?|co[- ]?op|placement)\b", explicit):
        return False

    # Remove internship modifiers from the requested role.
    role_core = re.sub(
        r"\b(intern(ship)?|trainee|apprentice(ship)?|co[- ]?op|placement)\b",
        " ", role,
    )
    role_core = re.sub(r"\s+", " ", role_core).strip()
    if not role_core:
        return False

    title_core = re.sub(
        r"\b(intern(ship)?|trainee|apprentice(ship)?|co[- ]?op|placement)\b",
        " ", title,
    )
    title_core = re.sub(r"\s+", " ", title_core).strip()

    # Explicit role-family mappings.  These are title-only checks so a random
    # role mentioned in a description can never turn an unrelated internship
    # into a recommendation.
    families = [
        (r"\bcloud\b", ["cloud", "aws", "azure", "gcp"]),
        (r"\b(devops|dev ops)\b", ["devops", "dev ops", "sre", "site reliability", "platform", "cloud"]),
        (r"\b(site reliability|sre)\b", ["site reliability", "sre", "devops", "platform"]),
        (r"\b(platform)\b", ["platform", "devops", "site reliability"]),
        (r"\b(data scientist|data science)\b", ["data scientist", "data science", "machine learning", "ml", "artificial intelligence", "ai"]),
        (r"\b(machine learning|ml)\b", ["machine learning", "ml", "artificial intelligence", "ai", "data science"]),
        (r"\b(artificial intelligence|ai)\b", ["artificial intelligence", "ai", "machine learning", "ml", "data science"]),
        (r"\b(data engineer|data engineering)\b", ["data engineer", "data engineering", "etl", "analytics engineer"]),
        (r"\b(data analyst|data analytics|analytics)\b", ["data analyst", "data analytics", "analytics", "business analyst"]),
        (r"\b(software engineer|software developer|software)\b", ["software", "software engineer", "software developer", "developer", "development"]),
        (r"\b(web developer|frontend|front end)\b", ["web developer", "frontend", "front end", "react", "angular"]),
        (r"\b(backend|back end)\b", ["backend", "back end", "api", "server", "software developer"]),
        (r"\b(full stack|fullstack)\b", ["full stack", "fullstack", "web developer", "software developer"]),
        (r"\b(cybersecurity|cyber security|information security)\b", ["cybersecurity", "cyber security", "information security", "security", "soc"]),
        (r"\b(ui/?ux|ux|user experience|user interface)\b", ["ui", "ux", "ui/ux", "user experience", "user interface", "product design"]),
        (r"\b(designer|design)\b", ["designer", "design", "ui", "ux", "product design", "graphic design"]),
        (r"\b(marketing|digital marketing)\b", ["marketing", "digital marketing", "growth", "brand", "content marketing"]),
        (r"\b(hr|human resources|recruiter|recruitment)\b", ["hr", "human resources", "recruiter", "recruitment", "talent acquisition"]),
        (r"\b(finance|financial|accounting)\b", ["finance", "financial", "accounting", "accounts", "financial analyst"]),
        (r"\b(sales|business development)\b", ["sales", "business development", "inside sales"]),
        (r"\b(product manager|product management)\b", ["product manager", "product management", "product"]),
        (r"\b(project manager|project management)\b", ["project manager", "project management", "program management"]),
        (r"\b(qa|quality assurance|testing|tester)\b", ["qa", "quality assurance", "testing", "tester", "test engineer"]),
        (r"\b(network|networking)\b", ["network", "networking", "network engineer", "network administrator"]),
        (r"\b(database|dba)\b", ["database", "dba", "sql", "database administrator"]),
        (r"\b(mobile|android|ios)\b", ["mobile", "android", "ios", "flutter", "react native"]),
    ]

    matched = False
    for pattern, aliases in families:
        if re.search(pattern, role_core):
            matched = True
            if not any(alias in title_core for alias in aliases):
                return False

    if matched:
        # For compound roles, the family check above is sufficient.  It is
        # deliberately conservative: generic "Intern" can never pass.
        return True

    # Generic fallback for roles not covered above: require a meaningful role
    # token in the TITLE, never only in the description.
    tokens = [t for t in re.findall(r"[a-z0-9+#.]+", role_core) if len(t) >= 3]
    stop = {"the", "and", "for", "with", "job", "role"}
    tokens = [t for t in tokens if t not in stop]
    return bool(tokens) and any(t in title_core for t in tokens)


def internship_query_variants(query):
    """Generate several role-family internship searches without touching jobs."""
    original = str(query or "").strip()
    if not original:
        return ["internship"]

    lower = original.lower()
    variants = [original, f"{original} Intern", f"{original} Internship"]

    if "cloud" in lower:
        variants += [
            "Cloud Engineer Intern", "Cloud Intern", "Cloud Computing Intern",
            "Cloud Technology Intern", "Cloud DevOps Intern", "Cloud Infrastructure Intern",
            "AWS Intern", "Azure Intern", "GCP Intern", "Cloud Support Intern"
        ]
    if "software" in lower or "developer" in lower:
        variants += ["Software Engineer Intern", "Software Developer Intern", "Web Developer Intern"]
    if "data" in lower:
        variants += ["Data Engineer Intern", "Data Science Intern", "Data Scientist Intern", "Data Analyst Intern"]
    if "devops" in lower:
        variants += ["DevOps Intern", "Cloud DevOps Intern", "Platform Engineering Intern", "SRE Intern"]
    if "security" in lower or "cyber" in lower:
        variants += ["Cybersecurity Intern", "Cyber Security Intern", "Information Security Intern", "SOC Intern"]
    if "machine learning" in lower or re.search(r"\bml\b", lower):
        variants += ["Machine Learning Intern", "ML Intern", "AI Intern", "Data Science Intern"]
    if re.search(r"\b(ai|artificial intelligence)\b", lower):
        variants += ["AI Intern", "Artificial Intelligence Intern", "Machine Learning Intern"]
    if any(x in lower for x in ["frontend", "front end", "ui"]):
        variants += ["Frontend Intern", "UI Developer Intern", "Web Development Intern"]
    if "backend" in lower or "back end" in lower:
        variants += ["Backend Developer Intern", "Backend Engineering Intern", "API Developer Intern"]
    if "full stack" in lower or "fullstack" in lower:
        variants += ["Full Stack Developer Intern", "Full Stack Intern", "Web Developer Intern"]
    if "design" in lower or "ux" in lower:
        variants += ["UI/UX Intern", "UX Design Intern", "UI Design Intern", "Product Design Intern"]
    if "marketing" in lower:
        variants += ["Marketing Intern", "Digital Marketing Intern", "Growth Marketing Intern"]
    if "finance" in lower or "account" in lower:
        variants += ["Finance Intern", "Financial Analyst Intern", "Accounting Intern"]
    if "hr" in lower or "human resources" in lower:
        variants += ["HR Intern", "Human Resources Intern", "Recruitment Intern"]
    if "sales" in lower:
        variants += ["Sales Intern", "Business Development Intern"]
    if "qa" in lower or "testing" in lower:
        variants += ["QA Intern", "Software Testing Intern", "Test Engineer Intern"]
    if "network" in lower:
        variants += ["Network Engineer Intern", "Networking Intern"]
    if "database" in lower or "dba" in lower:
        variants += ["Database Intern", "SQL Intern", "Database Administrator Intern"]
    if "mobile" in lower or "android" in lower or "ios" in lower:
        variants += ["Mobile App Development Intern", "Android Intern", "iOS Intern"]

    out=[]; seen=set()
    for item in variants:
        key=re.sub(r"\s+", " ", item.strip().lower())
        if key and key not in seen:
            seen.add(key); out.append(item.strip())
    return out[:12]


# =========================================================
# INTERNSHIPS API — ADZUNA + JOOBLE ONLY
# =========================================================

def _internship_query(query):
    text=str(query or "").strip()
    if re.search(r"\bintern(ship)?\b|\bco[ -]?op\b|\btrainee\b|\bapprentice(ship)?\b", text, re.I): return text
    return f"{text} internship" if text else "internship"

@app.route("/api/internships", methods=["GET"])
def get_internships():
    query=request.args.get("q","internship").strip(); location=request.args.get("location","").strip()
    try: page=max(1,int(request.args.get("page",1)))
    except (TypeError,ValueError): page=1
    try: limit=int(request.args.get("limit",ADZUNA_DEFAULT_RESULTS))
    except (TypeError,ValueError): limit=ADZUNA_DEFAULT_RESULTS
    limit=max(1,min(limit,50))
    if not query:
        return jsonify({"success":False,"source":"Live","internships":[],"message":"Enter an internship search keyword."}),400

    adzuna_internships,jooble_internships,errors,responded=[],[],[],[]

    def search_adzuna():
        def one(q):
            rows=[]
            raw=_fetch_all_adzuna_pages(_internship_query(q),location,page,limit,internship_only=True)
            raw=filter_adzuna_results_by_location(raw,location)
            for item in raw:
                n=normalize_adzuna_job(item)
                if not n.get("applyUrl") or not internship_role_relevance_matches(n, query):
                    continue
                n["type"]=n.get("type") or "Internship"; n["isInternship"]=True; n["duration"]=""; rows.append(n)
            return rows
        out=[]
        variants=internship_query_variants(query)[:4]
        with ThreadPoolExecutor(max_workers=min(4,len(variants) or 1)) as pool:
            for future in as_completed([pool.submit(one,q) for q in variants]):
                try: out.extend(future.result())
                except Exception: pass
        return _dedupe_jobs(out)

    def search_jooble():
        def one(q):
            rows=[]
            raw=_fetch_all_jooble_pages(_internship_query(q),location,page,limit,internship_only=True)
            for item in raw:
                n=normalize_jooble_job(item)
                if not n.get("applyUrl") or not normalized_location_matches(n, location):
                    continue
                n["type"]=n.get("type") or "Internship"; n["isInternship"]=True; n["duration"]=""; rows.append(n)
            return rows
        out=[]
        variants=internship_query_variants(query)[:4]
        with ThreadPoolExecutor(max_workers=min(4,len(variants) or 1)) as pool:
            for future in as_completed([pool.submit(one,q) for q in variants]):
                try: out.extend(future.result())
                except Exception: pass
        return _dedupe_jobs(out)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures={pool.submit(search_adzuna):"Adzuna",pool.submit(search_jooble):"Jooble"}
        for future in as_completed(futures):
            provider=futures[future]
            try:
                result=future.result(); responded.append(provider)
                if provider=="Adzuna": adzuna_internships=result
                else: jooble_internships=result
            except Exception as e:
                msg=f"{provider}: {e}"; errors.append(msg); print(f"[CareerAI live source warning] {msg}")

    internships=merge_live_job_results(adzuna_internships,jooble_internships)
    internships=[x for x in internships if x.get("isInternship") and x.get("applyUrl") and internship_role_relevance_matches(x,query)]
    if not responded:
        return jsonify({"success":False,"source":"Live","internships":[],"message":"Adzuna and Jooble are temporarily unavailable.","providerErrors":errors[:4]}),503
    return jsonify({
        "success":True,"source":"Live","internships":internships,"count":len(internships),"totalCount":len(internships),"page":page,
        "hasMore":False,"partial":bool(errors),"liveSourcesResponded":len(responded),
        "liveSourceStatus":{"responded":responded,"errors":errors,"counts":{"adzuna":len(adzuna_internships),"jooble":len(jooble_internships)}},
        "message":"Live internship listings loaded." if internships else "No live internship listings matched this search."
    }),200


# =========================================================
# NOTIFICATIONS API
# =========================================================

@app.route(
    "/api/notifications/<int:user_id>",
    methods=["GET"]
)
def get_notifications(user_id):

    conn = get_db()

    notifications = conn.execute(
        """
        SELECT
            id,
            user_id,
            title,
            message,
            type,
            is_read,
            created_at
        FROM notifications
        WHERE user_id = ?
        ORDER BY created_at DESC
        """,
        (user_id,)
    ).fetchall()

    conn.close()

    result = []

    for notification in notifications:

        result.append({

            "id":
                notification["id"],

            "userId":
                notification["user_id"],

            "title":
                notification["title"],

            "message":
                notification["message"],

            "type":
                notification["type"] or "info",

            "isRead":
                bool(notification["is_read"]),

            "createdAt":
                notification["created_at"]

        })

    return jsonify({

        "success": True,

        "notifications":
            result

    })


# =========================================================
# MARK NOTIFICATION AS READ
# =========================================================

@app.route(
    "/api/notifications/<int:notification_id>/read",
    methods=["PUT"]
)
def mark_notification_read(notification_id):

    data = request.get_json() or {}

    user_id = data.get("userId")

    if not user_id:

        return jsonify({
            "success": False,
            "message":
                "User ID is required."
        }), 400

    conn = get_db()

    notification = conn.execute(
        """
        SELECT id
        FROM notifications
        WHERE id = ?
        AND user_id = ?
        """,
        (
            notification_id,
            user_id
        )
    ).fetchone()

    if not notification:

        conn.close()

        return jsonify({
            "success": False,
            "message":
                "Notification not found."
        }), 404

    conn.execute(
        """
        UPDATE notifications
        SET is_read = 1
        WHERE id = ?
        AND user_id = ?
        """,
        (
            notification_id,
            user_id
        )
    )

    conn.commit()

    conn.close()

    return jsonify({
        "success": True,
        "message":
            "Notification marked as read."
    })



# =========================================================
# VERIFIED EMPLOYER APPLICATION LINK RESOLUTION
# =========================================================

ALLOWED_JOBBOARD_HOSTS = {
    "adzuna.in", "www.adzuna.in", "adzuna.com", "www.adzuna.com",
    "adzuna.co.uk", "www.adzuna.co.uk",
    "jooble.org", "www.jooble.org", "in.jooble.org",
}

ATS_HOST_PARTS = (
    "workday", "myworkdayjobs", "greenhouse", "lever", "smartrecruiters",
    "icims", "successfactors", "taleo", "jobvite", "ashbyhq", "bamboohr",
    "oraclecloud", "phenom", "eightfold", "rippling", "pinpointhq",
    "recruitee", "teamtailor", "personio", "breezy", "jazzhr", "clearcompany",
)

SEARCH_HOSTS = {
    "google.com", "www.google.com", "google.co.in", "www.google.co.in",
    "bing.com", "www.bing.com", "duckduckgo.com", "www.duckduckgo.com",
}

BLOCKED_HOST_SUFFIXES = (
    ".kxcdn.com", ".cloudfront.net", ".akamaihd.net", ".gstatic.com",
    ".googleusercontent.com",
)

BLOCKED_ASSET_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".css",
    ".js", ".woff", ".woff2", ".ttf", ".map", ".mp4", ".webm",
)


class _ApplyLinkParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self._current = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "a":
            return
        attrs = dict(attrs)
        href = (attrs.get("href") or "").strip()
        if href:
            self._current = href
            self._text = []

    def handle_data(self, data):
        if self._current is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._current is not None:
            self.links.append((self._current, " ".join(self._text).strip()))
            self._current = None
            self._text = []


def _host(value):
    try:
        return (urlparse(str(value).strip()).hostname or "").lower().rstrip(".")
    except Exception:
        return ""


def _is_provider_host(host):
    host = (host or "").lower().rstrip(".")
    return (
        host in ALLOWED_JOBBOARD_HOSTS
        or host.endswith((".adzuna.in", ".adzuna.com", ".adzuna.co.uk", ".jooble.org"))
    )


def _allowed_jobboard_url(value):
    try:
        u = urlparse(str(value).strip())
        return u.scheme in ("http", "https") and bool(u.hostname) and _is_provider_host(u.hostname)
    except Exception:
        return False


def _is_static_or_blocked_url(value):
    try:
        u = urlparse(str(value).strip())
        host = (u.hostname or "").lower().rstrip(".")
        path = (u.path or "").lower()
        if not host or u.scheme not in ("http", "https"):
            return True
        if host in SEARCH_HOSTS or _is_provider_host(host):
            return True
        if host.endswith(BLOCKED_HOST_SUFFIXES):
            return True
        if path.endswith(BLOCKED_ASSET_EXTENSIONS):
            return True
        query = (u.query or "").lower()
        if any(x in query for x in ("format=png", "format=jpg", "image=", "thumbnail=", "asset=")):
            return True
        return False
    except Exception:
        return True


def _looks_like_company_application_url(value, source_url=""):
    if _is_static_or_blocked_url(value):
        return False
    host = _host(value)
    path = (urlparse(value).path or "").lower()
    source_host = _host(source_url)
    if source_host and host == source_host:
        return False

    known_ats = any(part in host for part in ATS_HOST_PARTS)
    job_path = any(part in path for part in (
        "/job", "/jobs", "/careers", "/career", "/vacancy", "/vacancies",
        "/position", "/positions", "/apply", "/application",
    ))
    return known_ats or job_path or "/jobs/view/" in path


def _normalize_words(value):
    return [x for x in re.findall(r"[a-z0-9]+", (value or "").lower()) if len(x) > 2]


def _title_tokens(value):
    # Ignore generic words which often differ between a search result and the
    # actual ATS page ("opportunity", "position", etc.).
    stop = {
        "the", "and", "for", "with", "from", "this", "that", "job", "jobs",
        "role", "roles", "position", "positions", "opportunity", "opportunities",
        "india", "remote", "full", "time", "part", "internship", "intern",
    }
    return [x for x in _normalize_words(value) if x not in stop]


def _company_search_url(company, title, location=""):
    # Google search URL generation disabled: always use direct job application URLs
    return ""


def _extract_search_links(html, base_url):
    parser = _ApplyLinkParser()
    try:
        parser.feed(html or "")
    except Exception:
        return []
    out, seen = [], set()
    for href, label in parser.links:
        href = unescape((href or "").strip())
        if not href:
            continue
        if href.startswith("/url?"):
            try:
                from urllib.parse import parse_qs
                qs = parse_qs(urlparse(href).query)
                href = (qs.get("q") or qs.get("url") or [""])[0]
            except Exception:
                pass
        absolute = urljoin(base_url, href)
        if absolute in seen:
            continue
        seen.add(absolute)
        out.append((absolute, " ".join((label or "").split())))
    return out


def _fetch_public_search(url, timeout=4.0):
    req = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    try:
        with urlopen(req, timeout=timeout) as response:
            return response.read(700_000).decode("utf-8", errors="ignore"), response.geturl() or url
    except Exception:
        return "", url


def _page_text(html):
    low = (html or "").lower()
    visible = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>|<noscript[\s\S]*?</noscript>", " ", low)
    visible = re.sub(r"<[^>]+>", " ", visible)
    return " ".join(unescape(visible).split())


def _fetch_job_page(url, timeout=4.5):
    if _is_static_or_blocked_url(url):
        return None
    req = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    try:
        with urlopen(req, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            final_url = response.geturl() or url
            content_type = (response.headers.get("Content-Type") or "").lower()
            if status >= 400:
                return None
            if content_type and "text/html" not in content_type and "application/xhtml" not in content_type:
                return None
            html = response.read(600_000).decode("utf-8", errors="ignore")
            return {"url": final_url, "html": html, "text": _page_text(html)}
    except Exception:
        return None


def _is_dead_page(text):
    low = (text or "").lower()
    return any(x in low for x in (
        "404 not found", "404 - not found", "page not found", "job not found",
        "this job is no longer available", "position no longer available",
        "position has been filled", "job has been filled", "page doesn't exist",
        "page does not exist", "we can't find the page", "no longer accepting applications",
    ))


def _application_page_is_valid(url, company, title, location="", search_label="", timeout=4.5):
    """Validate a candidate job/application URL without over-rejecting real ATS pages.

    Priority is:
      1) employer/ATS job or application page
      2) exact LinkedIn job page (LinkedIn can be opened even when server-side
         fetching is blocked; the user can press Apply there)

    Search-engine result pages are never considered valid destinations.
    """
    if _is_static_or_blocked_url(url):
        return False

    host = _host(url)
    path = (urlparse(url).path or "").lower()
    label = " ".join(str(search_label or "").lower().split())
    company_tokens = _normalize_words(company)
    title_tokens = _title_tokens(title)
    ats = any(part in host for part in ATS_HOST_PARTS)
    linkedin = host in {"linkedin.com", "www.linkedin.com"} and "/jobs/view/" in path

    # LinkedIn is the explicit fallback. LinkedIn commonly blocks server-side
    # requests, so do NOT require us to fetch the page successfully.
    if linkedin:
        combined = f"{label} {path}"
        company_hits = sum(1 for token in company_tokens if token in combined)
        title_hits = sum(1 for token in title_tokens if token in combined)
        # Search result text is enough to establish that this is the requested
        # LinkedIn job. The user will perform the final Apply action on LinkedIn.
        if company_hits >= 1 and title_hits >= max(1, min(3, len(title_tokens))):
            return True

        # If the URL contains a LinkedIn job id but the search snippet omitted
        # some words, still allow it when the exact title is represented strongly.
        if title_hits >= max(2, min(5, len(title_tokens))) and company_hits >= 1:
            return True
        return False

    # Fetch employer/ATS destination. This catches dead/404 pages and provider
    # redirects, but does not require an actual visible Apply button because
    # many ATS systems render that control with JavaScript.
    page = _fetch_job_page(url, timeout=timeout)
    if not page:
        return False

    final_url = page["url"]
    final_host = _host(final_url)
    final_path = (urlparse(final_url).path or "").lower()
    text = page["text"]

    if _is_static_or_blocked_url(final_url) or _is_dead_page(text):
        return False

    company_blob = f"{text} {final_host} {final_path}".lower()
    title_blob = f"{text} {final_path}".lower()
    company_hits = sum(1 for token in company_tokens if token in company_blob)
    title_hits = sum(1 for token in title_tokens if token in title_blob)

    job_path = any(x in final_path for x in (
        "/job", "/jobs", "/career", "/careers", "/vacancy", "/vacancies",
        "/position", "/positions", "/apply", "/application", "/opportunity",
    ))
    apply_evidence = any(x in text for x in (
        "apply now", "apply for this job", "apply for job", "submit application",
        "submit your application", "start application", "application form",
        "apply for this position", "begin application", "apply",
    ))
    known_ats_final = any(part in final_host for part in ATS_HOST_PARTS)

    # If the candidate redirected to a different host, reject provider/search
    # destinations. Otherwise continue with the actual employer/ATS page.
    if _is_provider_host(final_host) or final_host in SEARCH_HOSTS:
        return False

    # Strong exact-match path: company + title + a job/application path.
    if company_tokens and title_tokens:
        needed_company = 1
        needed_title = 1 if len(title_tokens) <= 3 else max(2, min(5, (len(title_tokens) + 2) // 3))
        if company_hits >= needed_company and title_hits >= needed_title and job_path:
            return True

    # Known ATS pages are valid when the company/title is represented strongly,
    # even when Apply is JS-rendered or the ATS omits some title words.
    if known_ats_final and company_hits >= 1 and (title_hits >= 1 or apply_evidence):
        return True

    # Employer job pages can have weak server-rendered text but a clear Apply
    # control. Accept them when company + application evidence are present.
    if company_hits >= 1 and apply_evidence and job_path:
        return True

    return False


def _resolve_original_application_url(provider_url, company="", title="", location=""):
    """Try to extract a direct employer/ATS application link from Adzuna/Jooble."""
    if not _allowed_jobboard_url(provider_url):
        return ""

    req = Request(provider_url, headers={
        "User-Agent": "Mozilla/5.0 (CareerAI; application resolver)",
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    })
    try:
        with urlopen(req, timeout=6.0) as response:
            final_url = response.geturl() or provider_url
            content_type = (response.headers.get("Content-Type") or "").lower()
            if "text/html" not in content_type and "application/xhtml" not in content_type:
                return ""
            html = response.read(1_000_000).decode("utf-8", errors="ignore")
    except Exception:
        return ""

    parser = _ApplyLinkParser()
    try:
        parser.feed(html)
    except Exception:
        parser.links = []

    candidates = []
    seen = set()

    def add_candidate(href, label=""):
        absolute = urljoin(final_url, unescape(str(href or "").strip()))
        if not _looks_like_company_application_url(absolute, provider_url):
            return
        if absolute in seen:
            return
        seen.add(absolute)
        text = " ".join(str(label or "").lower().split())
        path = (urlparse(absolute).path or "").lower()
        score = 0
        if "apply" in text or "application" in text: score += 220
        if "apply" in path or "application" in path: score += 180
        if any(part in _host(absolute) for part in ATS_HOST_PARTS): score += 180
        if any(x in path for x in ("/job", "/jobs", "/careers", "/career", "/vacancy", "/position")): score += 90
        candidates.append((score, absolute, label))

    for href, text_value in parser.links:
        add_candidate(href, text_value)

    for m in re.finditer(r'https?://[^\s"\'<>\\]+', html):
        add_candidate(m.group(0).rstrip('.,);]'), m.group(0))

    for m in re.finditer(r'(?:data-href|data-url|data-apply-url|data-redirect-url)=["\']([^"\']+)', html, re.I):
        add_candidate(m.group(1), "apply company website")

    candidates.sort(key=lambda x: x[0], reverse=True)
    for _score, candidate, label in candidates[:20]:
        if _application_page_is_valid(candidate, company, title, location, label, timeout=4.0):
            return candidate

    if _looks_like_company_application_url(final_url, provider_url):
        if _application_page_is_valid(final_url, company, title, location, "apply", timeout=4.0):
            return final_url

    return ""


def _search_employer_application_url(company, title, location=""):
    """Silently search for the exact job.

    Order is deliberate:
      1. employer website / ATS
      2. LinkedIn exact job page

    Google/Bing/DuckDuckGo are used only as search engines. Their result pages
    are never returned to the frontend.
    """
    company = (company or "").strip()
    title = (title or "").strip()
    location = (location or "").strip()
    company_tokens = _normalize_words(company)
    title_tokens = _title_tokens(title)
    if not company_tokens or not title_tokens:
        return ""

    base_query = f'"{company}" "{title}"'
    if location:
        base_query += f' "{location}"'

    # First pass: company/ATS/application results. The search engine can return
    # LinkedIn too, but LinkedIn is deliberately scored below direct employers.
    queries = [
        base_query + " apply careers",
        base_query + " application",
        base_query + " jobs",
        base_query + " careers",
    ]

    search_urls = []
    google_key = os.getenv("GOOGLE_API_KEY", "").strip()
    google_cse = os.getenv("GOOGLE_CSE_ID", "").strip()
    if google_key and google_cse:
        for q in queries:
            search_urls.append(("google_api", "https://www.googleapis.com/customsearch/v1?" + urlencode({
                "key": google_key, "cx": google_cse, "q": q, "num": 10
            })))

    for q in queries:
        search_urls.extend([
            ("google", "https://www.google.com/search?" + urlencode({"q": q, "num": 10})),
            ("bing", "https://www.bing.com/search?" + urlencode({"q": q, "count": 10})),
            ("duck", "https://html.duckduckgo.com/html/?" + urlencode({"q": q})),
        ])

    candidates = {}
    blocked_hosts = set(SEARCH_HOSTS) | set(ALLOWED_JOBBOARD_HOSTS) | {
        "facebook.com", "www.facebook.com", "instagram.com", "www.instagram.com",
        "twitter.com", "x.com", "youtube.com", "www.youtube.com",
    }

    for kind, search_url in search_urls:
        html, base = _fetch_public_search(search_url, timeout=5.0)
        if not html:
            continue

        links = []
        if kind == "google_api":
            try:
                data = json.loads(html or "{}")
                for item in data.get("items") or []:
                    links.append((item.get("link", ""), f"{item.get('title', '')} {item.get('snippet', '')}"))
            except Exception:
                links = []
        else:
            links = _extract_search_links(html, base)

        for href, label in links:
            try:
                u = urlparse(href)
                host = (u.hostname or "").lower().rstrip(".")
                path = (u.path or "").lower()
            except Exception:
                continue
            if u.scheme not in ("http", "https") or not host:
                continue
            if host in blocked_hosts or host.endswith(BLOCKED_HOST_SUFFIXES):
                continue
            if path.endswith(BLOCKED_ASSET_EXTENSIONS):
                continue

            label_low = f"{label} {href}".lower()
            company_hits = sum(1 for token in company_tokens if token in label_low or token in host or token in path)
            title_hits = sum(1 for token in title_tokens if token in label_low or token in path)
            ats = any(part in host for part in ATS_HOST_PARTS)
            linkedin = host in {"linkedin.com", "www.linkedin.com"} and "/jobs/view/" in path
            job_path = any(x in path for x in (
                "/job", "/jobs", "/careers", "/career", "/vacancy", "/position", "/apply", "/application"
            ))
            apply_text = any(x in label_low for x in (
                "apply", "application", "submit your application", "easy apply"
            ))

            # Direct employer/ATS must contain the company name somewhere in the
            # result. LinkedIn also needs the company name because many LinkedIn
            # searches return unrelated jobs.
            if company_hits < 1:
                continue
            if title_hits < 1:
                continue
            if not (ats or linkedin or job_path or apply_text):
                continue

            score = company_hits * 130 + min(title_hits, 10) * 45
            if ats: score += 420
            if linkedin: score += 180
            if apply_text: score += 150
            if "/apply" in path or "/application" in path: score += 220
            if "/jobs/" in path or "/job/" in path: score += 100
            if location and location.lower() in label_low: score += 40

            key = href.split("#", 1)[0]
            old = candidates.get(key)
            if not old or score > old[0]:
                candidates[key] = (score, label, linkedin)

    ordered = sorted(candidates.items(), key=lambda item: item[1][0], reverse=True)

    # Pass 1: ONLY direct employer / ATS. LinkedIn is intentionally skipped.
    for href, (score, label, linkedin) in ordered:
        if linkedin:
            continue
        if _application_page_is_valid(href, company, title, location, label, timeout=4.5):
            return href

    # Pass 2: LinkedIn fallback. We do not require LinkedIn server-side access;
    # an exact search result is enough because the user will click Apply there.
    for href, (score, label, linkedin) in ordered:
        if not linkedin:
            continue
        if _application_page_is_valid(href, company, title, location, label, timeout=2.5):
            return href

    return ""


@app.route("/api/apply-redirect", methods=["GET"])
def apply_redirect():
    """Return one verified employer/ATS application URL; never return search results."""
    provider_url = (request.args.get("url") or "").strip()
    company = (request.args.get("company") or "").strip()
    title = (request.args.get("title") or "").strip()
    location = (request.args.get("location") or "").strip()

    if not _allowed_jobboard_url(provider_url):
        return jsonify({
            "success": False,
            "message": "This live listing has an invalid source link, so the company application page cannot be verified."
        }), 400

    if not company or not title:
        return jsonify({
            "success": False,
            "message": "Company name or job title is missing from this live listing, so the application page cannot be verified."
        }), 422

    target = _resolve_original_application_url(provider_url, company, title, location)
    if not target:
        target = _search_employer_application_url(company, title, location)

    if not target:
        return jsonify({
            "success": False,
            "message": "A live company or ATS application page could not be verified for this listing. No provider or search-results page was opened."
        }), 404

    return jsonify({
        "success": True,
        "url": target,
        "mode": "verified_company_application"
    })

# =========================================================
# FRONTEND / STATIC FILE SERVING
# =========================================================

BASE_DIR = Path(__file__).resolve().parent


@app.route("/dashboard.html")
def serve_dashboard():
    # Prefer the new dashboard.html. If it has not been copied into the
    # project yet, fall back to the original student-dashboard.html.
    dashboard = BASE_DIR / "dashboard.html"
    legacy_dashboard = BASE_DIR / "student-dashboard.html"

    if dashboard.is_file():
        return send_from_directory(BASE_DIR, "dashboard.html")

    if legacy_dashboard.is_file():
        return send_from_directory(BASE_DIR, "student-dashboard.html")

    return jsonify({
        "success": False,
        "message": "Dashboard file not found."
    }), 404


@app.route("/<path:filename>")
def serve_frontend(filename):
    file_path = BASE_DIR / filename

    if file_path.is_file():
        return send_from_directory(BASE_DIR, filename)

    return jsonify({
        "success": False,
        "message": "File not found."
    }), 404


# =========================================================
# START SERVER
# =========================================================

if __name__ == "__main__":

    # Initialize users table
    init_db()

    # Initialize applications table
    init_applications_table()

    # Initialize notifications table
    init_notifications_table()

    # Create admin if needed
    create_admin()

    print(
        "CareerAI Backend starting..."
    )

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False,
        use_reloader=False
    )
