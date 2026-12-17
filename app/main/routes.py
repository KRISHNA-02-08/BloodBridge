from datetime import datetime

from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user, login_required

from app.database import db
from app.security import rate_limit, sanitize_text
from app.services.ai_service import summarize_inventory
from app.services.blood_bank_service import search_blood_banks

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def landing():
    with db.connect() as conn:
        _, totals = summarize_inventory(conn)
        donor_count = conn.execute("SELECT COUNT(*) FROM users WHERE role='donor'").fetchone()[0]
        recipient_count = conn.execute("SELECT COUNT(*) FROM users WHERE role='recipient'").fetchone()[0]
        fulfilled_count = conn.execute("SELECT COUNT(*) FROM blood_requests WHERE status='fulfilled'").fetchone()[0]
        emergency_req = conn.execute(
            "SELECT blood_group, units, city, hospital, priority "
            "FROM blood_requests WHERE status IN ('pending','approved') "
            "ORDER BY priority='emergency' DESC, created_at DESC LIMIT 1"
        ).fetchone()
    landing_stats = {
        "available_units": totals["available"],
        "donors": donor_count,
        "recipients": recipient_count,
        "fulfilled": fulfilled_count,
        "emergency": dict(emergency_req) if emergency_req else None,
    }
    return render_template("landing.html", landing_stats=landing_stats)


@main_bp.route("/blood-banks")
def blood_banks():
    query = request.args.get("q", "").strip()
    service = request.args.get("service", "").strip()
    directory = search_blood_banks(query=query, service=service)
    return render_template("blood_banks.html", directory=directory, query=query, service=service)


@main_bp.route("/api/blood-banks")
@rate_limit(max_requests=30, window_seconds=60, scope="api_blood_banks")
def api_blood_banks():
    query = sanitize_text(request.args.get("q", ""), max_length=100)
    service = sanitize_text(request.args.get("service", ""), max_length=60)
    return jsonify(search_blood_banks(query=query, service=service))


@main_bp.route("/api/notifications/read", methods=["POST"])
@login_required
def mark_notifications_read():
    with db.connect() as conn:
        conn.execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (current_user.id,))
    return jsonify({"ok": True, "updated_at": datetime.utcnow().isoformat()})


@main_bp.route("/health-assistant", methods=["POST"])
@rate_limit(max_requests=25, window_seconds=60, scope="health_assistant")
def health_assistant():
    message = request.get_json(silent=True) or {}
    text = sanitize_text(message.get("message", ""), max_length=400).lower()
    if not text:
        return jsonify({"reply": "Please describe your health question or concern."})

    emergency_terms = {
        "chest pain": "chest pain",
        "can't breathe": "breathing difficulty",
        "cannot breathe": "breathing difficulty",
        "severe bleeding": "severe bleeding",
        "unconscious": "loss of consciousness",
        "stroke": "possible stroke",
        "heart attack": "possible heart attack",
        "suicide": "self-harm risk",
        "severe head injury": "severe head injury",
    }
    emergency_match = next((term for phrase, term in emergency_terms.items() if phrase in text), None)
    if emergency_match:
        return jsonify({
            "reply": f"Because you mentioned {emergency_match}, this may need urgent assessment. Call your local emergency number or go to the nearest emergency department now. Do not drive yourself if you are seriously unwell."
        })

    question_words = ("what", "how", "why", "can i", "could i", "should i", "is it", "do i", "does")
    is_question = "?" in text or text.startswith(question_words)

    if any(term in text for term in ("compatib", "universal donor", "universal recipient", "abo", "blood type")):
        reply = (
            "In general RBC compatibility, O- is the universal red-cell donor and AB+ is the universal red-cell recipient. "
            "However, BloodBridge compatibility views are informational only—qualified blood-bank staff must perform formal cross-matching before any transfusion."
        )
    elif any(term in text for term in ("donat", "give blood", "eligible to donate", "blood bank")):
        if any(term in text for term in ("prepare", "before", "eat", "drink", "fast")):
            reply = "Before donating: rest normally, eat a light meal, drink extra fluids, bring an ID, and list your medications and recent travel or illness. Avoid the donation area if you feel unwell, and follow the blood bank's specific instructions."
        elif any(term in text for term in ("age", "how old", "years")):
            reply = "Donation age limits vary by country and blood bank. In many places adults 18-65 are eligible, but local rules, first-donation limits, and medical screening determine eligibility."
        elif any(term in text for term in ("wait", "interval", "again", "after")):
            reply = "Waiting periods differ between whole-blood (commonly 56 days) and platelet or plasma donation and between blood systems. Ask your blood bank for the exact interval after your previous donation."
        elif any(term in text for term in ("medicine", "medication", "tablet", "aspirin")):
            reply = "Do not stop prescribed medicine to donate. Tell the blood bank about every medicine and supplement; staff will check whether any medication affects donation eligibility."
        elif any(term in text for term in ("period", "menstrual", "pregnan")):
            reply = "Many blood banks accept donors during menstruation if the person feels well and meets health requirements, while pregnancy usually has a post-pregnancy waiting period. Local policies and medical screening are controlling."
        else:
            reply = "Donation eligibility depends on age, weight, current health, medicines, recent illness or travel, and local blood-bank rules. Feeling well and being adequately hydrated are important, but the on-site health screening gives the final decision."
    elif any(term in text for term in ("fever", "temperature", "infection")):
        if any(term in text for term in ("normal", "range", "what")):
            reply = "An adult body temperature around 36.1-37.2°C is typical, but a single reading varies with age and measurement method. Fever often means 38°C or higher; persistent high fever or severe symptoms needs clinical advice."
        else:
            reply = "For fever, rest, drink fluids, and monitor for worsening symptoms. Seek prompt medical care for severe headache, stiff neck, breathing difficulty, confusion, dehydration, or fever that is very high or lasts several days."
    elif any(term in text for term in ("headache", "migraine")):
        reply = "For an ordinary headache, rest in a calm place, drink fluids, and avoid known triggers. Seek urgent care for a sudden severe headache, weakness, confusion, vision loss, fainting, fever, or head injury."
    elif any(term in text for term in ("dizzy", "dizziness", "faint")):
        reply = "Sit or lie down and rise slowly, especially after standing. Repeated or severe dizziness, fainting, weakness, chest pain, or breathing difficulty should be evaluated by a clinician."
    elif any(term in text for term in ("blood pressure", "bp")):
        reply = "Rest for five minutes, sit quietly, keep feet supported, and measure blood pressure with the correct cuff size. Record readings rather than relying on one result. Very high readings with symptoms need urgent assessment."
    elif any(term in text for term in ("hydr", "water", "dehydrat", "drink")):
        reply = "Drink fluids regularly through the day and increase intake in hot conditions or during fluid loss, unless a clinician has restricted your fluids."
    elif any(term in text for term in ("sleep", "tired", "fatigue", "insomnia")):
        reply = "A consistent sleep schedule, daytime light, limited late caffeine, and reduced screen use before bed may help. Persistent fatigue, loud snoring, or inability to sleep needs assessment by a healthcare professional."
    elif any(term in text for term in ("diet", "nutrition", "healthy", "vitamin", "iron", "food")):
        reply = "Use a balanced diet with fruits, vegetables, whole grains, protein, and iron-rich foods. Supplements are best used only for an identified deficiency or clinician recommendation because excess vitamins or iron can be harmful."
    elif any(term in text for term in ("bleeding", "cut", "wound")):
        reply = "For a minor wound, clean it with running water and cover it. Apply firm direct pressure for bleeding. Heavy or persistent bleeding, numbness, deep wounds, or wounds that may need stitches require medical care."
    elif any(term in text for term in ("cold", "cough", "sore throat")):
        reply = "Rest, use fluids, and consider lozenges or suitable over-the-counter relief after checking for allergies and interactions. Seek care for breathing difficulty, chest pain, dehydration, a severe sore throat, or symptoms that persist or worsen."
    elif is_question and any(term in text for term in ("doctor", "clinic", "hospital", "medical")):
        reply = "A qualified clinician can assess your symptoms, history, medicines, and test results. This assistant can provide general preparation, but it cannot diagnose or choose a treatment for you."
    else:
        reply = "I can help with general blood-donation preparation, eligibility intervals, compatibility basics, or general wellness questions. I cannot diagnose conditions or give transfusion advice."

    return jsonify({"reply": reply})
