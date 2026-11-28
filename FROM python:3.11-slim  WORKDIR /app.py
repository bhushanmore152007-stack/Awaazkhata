import os
import re
import sqlite3
from datetime import datetime
from flask import Flask, render_template, request, jsonify

app = Flask(__name__)
DB_PATH = "awaazkhata.db"


def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_name TEXT NOT NULL,
            amount REAL NOT NULL,
            entry_type TEXT NOT NULL,
            item_name TEXT,
            raw_transcript TEXT,
            created_at TEXT NOT NULL
        )
    """)
    cursor.execute("SELECT COUNT(*) FROM ledger")
    if cursor.fetchone()[0] == 0:
        seed_data = [
            ("Ramesh", 200.0, "Udhaar Given", "Chawal & Dal", "Ramesh ke naam 200 rupaye udhaar likho chawal dal", datetime.now().strftime("%I:%M %p")),
            ("Cash Customer", 150.0, "Cash Sale", "Chai Patti", "150 rupees cash sale chai patti", datetime.now().strftime("%I:%M %p")),
            ("Suresh", 500.0, "Payment Received", "Purana Hisab", "Suresh ne 500 jama kiye", datetime.now().strftime("%I:%M %p")),
        ]
        cursor.executemany(
            "INSERT INTO ledger (customer_name, amount, entry_type, item_name, raw_transcript, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            seed_data
        )
    conn.commit()
    conn.close()


def parse_voice_command(text: str) -> dict:
    clean_text = text.strip()
    lower_text = clean_text.lower()

    # 1. Extract Amount (handles numbers like 200, 1500, 50.5)
    amount_match = re.search(r"(\d+(?:\.\d+)?)", lower_text)
    amount = float(amount_match.group(1)) if amount_match else 0.0

    # 2. Determine Entry Type based on Hindi/Marathi/Hinglish/Tamil/Telugu cues
    udhaar_keywords = ["udhaar", "udhar", "credit", "baki", "baaki", "likho", "khate", "khatam", "borrow", "kadan", "appu"]
    jama_keywords = ["jama", "received", "paid", "diye", "diya", "wapas", "payment", "bhar", "vasool", "varavu"]

    if any(word in lower_text for word in jama_keywords):
        entry_type = "Payment Received"
    elif any(word in lower_text for word in udhaar_keywords):
        entry_type = "Udhaar Given"
    else:
        entry_type = "Cash Sale"

    # 3. Extract Customer Name
    stop_words = {
        "ke", "ka", "ki", "ko", "ne", "naam", "rupaye", "rupees", "rs", "inr",
        "udhaar", "udhar", "credit", "cash", "sale", "jama", "kiye", "kiya",
        "likho", "entry", "karo", "for", "from", "to", "paid", "received",
        "baki", "baaki", "ka", "and", "item", "saman", "ka"
    }

    words = re.findall(r"[A-Za-z\u0900-\u097F]+", clean_text)
    customer_name = "Cash Customer"

    # Pattern check: "<Name> ke naam" or "<Name> ne"
    name_pattern = re.search(r"^([A-Za-z\u0900-\u097F]+)\s+(?:ke|ka|ki|ne|ko|bhai|ji)\b", clean_text, re.IGNORECASE)
    if name_pattern:
        candidate = name_pattern.group(1).capitalize()
        if candidate.lower() not in stop_words:
            customer_name = candidate
    else:
        for w in words:
            if w.lower() not in stop_words and len(w) > 2:
                customer_name = w.capitalize()
                break

    if entry_type == "Cash Sale" and customer_name.lower() in ["cash", "sale", "nakad", "rokh"]:
        customer_name = "Cash Customer"

    # 4. Extract Item Name (if mentioned after 'for', 'ka', 'ki', or trailing nouns)
    item_name = "General Kirana"
    common_items = [
        "atta", "chawal", "rice", "dal", "sugar", "cheeni", "sakhar", "chai", "tea",
        "milk", "doodh", "oil", "tel", "sabun", "soap", "biscuit", "bread", "anda",
        "eggs", "masala", "namak", "salt", "sabzi", "aloo", "pyaz", "tomato"
    ]
    found_items = [item.capitalize() for item in common_items if item in lower_text]
    if found_items:
        item_name = ", ".join(found_items)
    else:
        for_match = re.search(r"(?:for|item|saman)\s+([A-Za-z\s]+)$", lower_text)
        if for_match:
            item_name = for_match.group(1).strip().title()

    return {
        "customer_name": customer_name,
        "amount": amount,
        "entry_type": entry_type,
        "item_name": item_name,
        "raw_transcript": clean_text
    }


def get_summary_and_entries():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM ledger ORDER BY id DESC")
    rows = [dict(row) for row in cursor.fetchall()]

    cash_total = sum(r["amount"] for r in rows if r["entry_type"] == "Cash Sale")
    udhaar_given = sum(r["amount"] for r in rows if r["entry_type"] == "Udhaar Given")
    payment_received = sum(r["amount"] for r in rows if r["entry_type"] == "Payment Received")
    net_udhaar = max(0.0, udhaar_given - payment_received)

    conn.close()
    return {
        "entries": rows,
        "totals": {
            "cash_sale": round(cash_total, 2),
            "udhaar_pending": round(net_udhaar, 2),
            "payment_received": round(payment_received, 2)
        }
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/ledger", methods=["GET"])
def fetch_ledger():
    return jsonify(get_summary_and_entries())


@app.route("/api/voice-entry", methods=["POST"])
def add_voice_entry():
    data = request.get_json(silent=True) or {}
    transcript = data.get("transcript", "").strip()

    if not transcript:
        return jsonify({"error": "Empty voice command"}), 400

    parsed = parse_voice_command(transcript)
    if parsed["amount"] <= 0:
        return jsonify({"error": "Amount detect nahi hua. Kripya amount bolkar phir se try karein (e.g. 'Ramesh 200 udhaar')."}), 422

    timestamp = datetime.now().strftime("%I:%M %p")
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO ledger (customer_name, amount, entry_type, item_name, raw_transcript, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (parsed["customer_name"], parsed["amount"], parsed["entry_type"], parsed["item_name"], parsed["raw_transcript"], timestamp)
    )
    conn.commit()

    # Calculate customer's updated udhaar balance for SMS receipt
    cursor.execute(
        "SELECT entry_type, amount FROM ledger WHERE LOWER(customer_name) = LOWER(?)",
        (parsed["customer_name"],)
    )
    cust_rows = cursor.fetchall()
    cust_udhaar = sum(r[1] for r in cust_rows if r[0] == "Udhaar Given") - sum(r[1] for r in cust_rows if r[0] == "Payment Received")
    conn.close()

    sms_preview = None
    if parsed["entry_type"] in ["Udhaar Given", "Payment Received"] and parsed["customer_name"] != "Cash Customer":
        action_txt = "Udhaar added" if parsed["entry_type"] == "Udhaar Given" else "Payment received"
        sms_preview = (
            f"Namaste {parsed['customer_name']} ji! AwaazKhata Receipt: "
            f"Rs.{int(parsed['amount'])} ({action_txt} - {parsed['item_name']}). "
            f"Updated Pending Udhaar: Rs.{int(max(0, cust_udhaar))}. Dhanyavaad!"
        )

    state = get_summary_and_entries()
    return jsonify({
        "status": "success",
        "parsed": parsed,
        "sms_receipt": sms_preview,
        "ledger": state
    })


@app.route("/api/clear", methods=["POST"])
def clear_demo():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM ledger")
    conn.commit()
    conn.close()
    return jsonify(get_summary_and_entries())


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", 3000))
    app.run(host="0.0.0.0", port=port, debug=False)
