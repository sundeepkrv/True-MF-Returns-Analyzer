import os, re, json, uuid, sqlite3
from pathlib import Path
from datetime import datetime, timezone
from flask import Flask, render_template, request, redirect, url_for, flash, send_from_directory, abort, session
from werkzeug.utils import secure_filename
from openpyxl import load_workbook
from engine import analyze

BASE = Path(__file__).resolve().parent
UPLOADS = BASE / "uploads"
DOWNLOADS = BASE / "downloads"
for folder in (UPLOADS, DOWNLOADS):
	folder.mkdir(exist_ok=True)
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "local-development-only-change-me")
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
DB = BASE / "app.db"

def connect():
	con = sqlite3.connect(DB)
	con.row_factory = sqlite3.Row
	return con

def init_db():
	with connect() as con:
		con.execute("""CREATE TABLE IF NOT EXISTS reports (
			id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL,
			phone TEXT, uploaded_at TEXT NOT NULL, cas_date TEXT,
			upload_filename TEXT NOT NULL, report_filename TEXT,
			status TEXT NOT NULL, summary_json TEXT, error TEXT)""")
init_db()

def safe_name(value):
	return secure_filename(value.replace(" ", "_"))[:45] or "User"

@app.get("/")
def index():
	return render_template("index.html")

@app.post("/analyze")
def upload():
	name = request.form.get("name", "").strip()
	email = request.form.get("email", "").strip().lower()
	phone = request.form.get("phone", "").strip()
	password = request.form.get("password", "")
	file = request.files.get("cas_file")
	if not name or len(name) > 120 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(email) > 254:
		flash("Enter a valid name and email address.", "error")
		return redirect(url_for("index"))
	if phone and (len(phone) > 20 or not re.fullmatch(r"[+0-9 ()-]+", phone)):
		flash("Enter a valid contact number or leave it blank.", "error")
		return redirect(url_for("index"))
	if not file or not file.filename or not file.filename.lower().endswith(".pdf"):
		flash("Upload a Detailed CAS PDF.", "error")
		return redirect(url_for("index"))
	if not password:
		flash("Enter your CAS PDF password.", "error")
		return redirect(url_for("index"))
	header = file.stream.read(5)
	file.stream.seek(0)
	if header != b"%PDF-":
		flash("The selected file is not a PDF.", "error")
		return redirect(url_for("index"))
	now = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
	rid = uuid.uuid4().hex
	username = safe_name(name)
	# Password is never persisted, logged, or used in a filename.
	temporary = UPLOADS / f"CAS_{username}_pending_{now}_{rid}.pdf"
	file.save(temporary)
	output = DOWNLOADS / f"True_MF_Returns_{username}_{now}_{rid}.xlsx"
	with connect() as con:
		con.execute("INSERT INTO reports (id,name,email,phone,uploaded_at,upload_filename,status) VALUES (?,?,?,?,?,?,?)", (rid,name,email,phone,now,temporary.name,"processing"))
	try:
		summary = analyze(str(temporary), password, str(output))
		cas_date = summary["cas_date"]
		final = UPLOADS / f"CAS_{username}_{cas_date}_{now}_{rid}.pdf"
		temporary.rename(final)
		with connect() as con:
			con.execute("UPDATE reports SET cas_date=?, upload_filename=?, report_filename=?, status='complete', summary_json=? WHERE id=?", (cas_date,final.name,output.name,json.dumps(summary),rid))
		session["last_report"] = rid
		return redirect(url_for("result", report_id=rid))
	except Exception as exc:
		output.unlink(missing_ok=True)
		with connect() as con:
			con.execute("UPDATE reports SET status='failed', error=? WHERE id=?", (type(exc).__name__,rid))
		app.logger.exception("CAS processing failed")
		flash("Could not process the CAS. Check the password and upload a Detailed CAMS/KFintech CAS.", "error")
		return redirect(url_for("index"))

def read_sheets(path):
	"""Read the generated workbook itself, ensuring HTML and Excel match."""
	wb = load_workbook(path, read_only=True, data_only=False)
	sheets = []
	for ws in wb.worksheets:
		rows = list(ws.iter_rows(values_only=True))
		if ws.title == "Performance Summary":
			# Title row + blank row + column headers + metrics
			heading = str(rows[0][0]) if rows else ws.title
			headers = ["Metric", "Value"]
			values = [list(row[:2]) for row in rows[3:] if any(v is not None for v in row)]
		else:
			heading = ws.title
			headers = [str(v) if v is not None else "" for v in (rows[0] if rows else [])]
			values = [list(row) for row in rows[1:] if any(v is not None for v in row)]
		# Excel total formulas are not evaluated by openpyxl. Use Python sums for HTML display.
		if ws.title in ("FY-Wise Cash Flow Summary", "Scheme-Wise Performance") and values:
			total = values[-1]
			if total and str(total[0]).startswith("TOTAL"):
				for col in range(1, len(total)):
					if isinstance(total[col], str) and total[col].startswith("=SUM("):
						total[col] = sum(float(row[col]) for row in values[:-1] if isinstance(row[col], (int, float)))
					elif isinstance(total[col], str) and total[col].startswith("=E"):
						total[col] = values[-2][col] if len(values) > 1 else 0
		formatted = []
		for row in values:
			out = []
			for col, value in enumerate(row):
				if value is None:
					out.append("")
				elif hasattr(value, "strftime"):
					out.append(value.strftime("%Y-%m-%d"))
				elif isinstance(value, float):
					out.append(f"{value:,.2f}")
				else:
					out.append(str(value))
			formatted.append(out)
		sheets.append({"title": ws.title, "heading": heading, "headers": headers, "rows": formatted, "count": len(formatted)})
	wb.close()
	return sheets

@app.get("/result/<report_id>")
def result(report_id):
	if session.get("last_report") != report_id:
		abort(403)
	with connect() as con:
		row = con.execute("SELECT * FROM reports WHERE id=? AND status='complete'", (report_id,)).fetchone()
	if row is None:
		abort(404)
	return render_template("result.html", greet=row["name"], report=row, summary=json.loads(row["summary_json"]), sheets=read_sheets(DOWNLOADS / row["report_filename"]))

@app.get("/download/<report_id>")
def download(report_id):
	if session.get("last_report") != report_id:
		abort(403)
	with connect() as con:
		row = con.execute("SELECT report_filename FROM reports WHERE id=? AND status='complete'", (report_id,)).fetchone()
	if row is None:
		abort(404)
	return send_from_directory(DOWNLOADS, row["report_filename"], as_attachment=True)

if __name__ == "__main__":
	app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
