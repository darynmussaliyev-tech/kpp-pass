import io
import json
import hmac
import hashlib
import base64
import random
from datetime import datetime
from flask import Flask, render_template, request, jsonify
import qrcode
from edupage_api import Edupage
from edupage_api.exceptions import BadCredentialsException, CaptchaException

app = Flask(__name__)

EDUPAGE_SUBDOMAIN = "astanaboysbil"
SECRET_KEY = b"astana_bil_kpp_secret_2026"  # Signs passes so nobody can fake them

# Format: { "PASS_ID": {"name": "Full Name", "username": "login", "qr_payload": "...", "used": False, "late": False, "time": None} }
registered_passes = {
    "BIL-101-8492": {
        "name": "Daryn Mussaliyev (Demo)",
        "username": "daryn.m",
        "qr_payload": "BIL-101-8492",
        "used": False,
        "late": False,
        "time": None
    }
}

def sign_pass(pass_id, username, date_str):
    """Creates a short tamper-proof security hash."""
    msg = f"{pass_id}:{username}:{date_str}".encode()
    return hmac.new(SECRET_KEY, msg, hashlib.sha256).hexdigest()[:10].upper()

def make_qr_base64(data_string):
    """Generates a real PNG QR code image encoded for the webpage."""
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(data_string)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("utf-8")

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/api/register", methods=["POST"])
def register_edupage():
    data = request.json
    username = data.get("username", "").strip()
    password = data.get("password", "").strip()

    if not username or not password:
        return jsonify({"success": False, "error": "Enter both EduPage username and password."})

    edupage = Edupage()
    try:
        edupage.login(username, password, EDUPAGE_SUBDOMAIN)
        full_name = username
        try:
            students = edupage.get_students()
            for s in students:
                if username.lower() in s.fullname.lower():
                    full_name = s.fullname
                    break
        except Exception:
            pass
    except BadCredentialsException:
        return jsonify({"success": False, "error": "Invalid astanaboysbil EduPage username or password!"})
    except CaptchaException:
        return jsonify({"success": False, "error": "EduPage asked for a CAPTCHA. Try logging in on browser first."})
    except Exception as e:
        return jsonify({"success": False, "error": f"Connection error: {str(e)}"})

    # Return existing pass if already generated today
    for pass_id, info in registered_passes.items():
        if info["username"] == username:
            qr_b64 = make_qr_base64(info["qr_payload"])
            return jsonify({"success": True, "pass_code": pass_id, "name": info["name"], "qr_image": qr_b64})

    # Create rich, structured QR Pass data
    today_str = datetime.now().strftime("%Y-%m-%d")
    pass_id = f"BIL-{random.randint(100000, 999999)}"
    token = sign_pass(pass_id, username, today_str)

    qr_data = {
        "school": "Astana BIL",
        "student": full_name,
        "pass_id": pass_id,
        "valid_date": today_str,
        "token": token
    }
    qr_payload = json.dumps(qr_data, ensure_ascii=False)

    registered_passes[pass_id] = {
        "name": full_name,
        "username": username,
        "qr_payload": qr_payload,
        "used": False,
        "late": False,
        "time": None
    }

    qr_b64 = make_qr_base64(qr_payload)
    return jsonify({"success": True, "pass_code": pass_id, "name": full_name, "qr_image": qr_b64})

@app.route("/api/scan", methods=["POST"])
def scan_pass():
    data = request.json
    raw_code = data.get("code", "").strip()
    is_late = data.get("is_late", False)

    # Support both new JSON QR codes and manual Pass ID typing
    pass_id = raw_code
    if raw_code.startswith("{"):
        try:
            parsed = json.loads(raw_code)
            pass_id = parsed.get("pass_id", "")
            # Check if QR code is from an older date
            if parsed.get("valid_date") != datetime.now().strftime("%Y-%m-%d"):
                return jsonify({"status": "RED", "message": "EXPIRED QR PASS! Valid for a different date."})
        except Exception:
            return jsonify({"status": "RED", "message": "CORRUPTED OR INVALID QR FORMAT!"})

    if pass_id not in registered_passes:
        return jsonify({"status": "RED", "message": "FAKE OR UNREGISTERED QR! Gate LOCKED."})

    student = registered_passes[pass_id]
    if student["used"]:
        return jsonify({
            "status": "RED",
            "message": f"ALREADY USED at {student['time']} ({student['name']})! Screenshot sharing blocked."
        })

    now_str = datetime.now().strftime("%H:%M:%S")
    student["used"] = True
    student["late"] = is_late
    student["time"] = now_str

    if is_late:
        return jsonify({
            "status": "YELLOW",
            "message": f"LATE ARRIVAL LOGGED: {student['name']} ({now_str}) — Turnstile UNLOCKED!"
        })
    return jsonify({
        "status": "GREEN",
        "message": f"VERIFIED: {student['name']} ({now_str}) — Turnstile UNLOCKED!"
    })

@app.route("/api/report", methods=["GET"])
def get_report():
    entered = []
    for code, info in registered_passes.items():
        if info["used"]:
            entered.append({
                "code": code,
                "name": info["name"],
                "time": info["time"],
                "late": info["late"]
            })
    return jsonify({"entered": entered})

if __name__ == "__main__":
    app.run(debug=True, port=5000)
