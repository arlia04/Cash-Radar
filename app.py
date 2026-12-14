import csv
import io
import os
import sqlite3
import smtplib
from email.message import EmailMessage
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "kunci_rahasia_finguard_ews_2026"
DB_NAME = "keuangan.db"

# KONFIGURASI EMAIL PENGIRIM (Isi dengan Gmail & 16 digit App Password Anda)
EMAIL_PENGIRIM = os.environ.get("EMAIL_PENGIRIM", "aurelia201105@gmail.com")
SANDI_APLIKASI = os.environ.get("SANDI_APLIKASI", "fcfgforzgynffvwy")

def kirim_email_peringatan(email_tujuan, nama_user, status, sisa_saldo, batas_aman):
    # Jangan kirim jika kredensial belum diisi
    if "emailanda@gmail.com" in EMAIL_PENGIRIM:
        return
    try:
        msg = EmailMessage()
        msg["Subject"] = f"[{status}] Peringatan Dini Keuangan - FinGuard EWS"
        msg["From"] = EMAIL_PENGIRIM
        msg["To"] = email_tujuan
        msg.set_content(f"""Halo {nama_user},

Sistem FinGuard EWS mendeteksi perubahan status kesehatan keuangan Anda:

Status Terkini : {status}
Sisa Saldo     : Rp{sisa_saldo:,}
Batas Aman     : Rp{batas_aman:,}

Segera tinjau pengeluaran Anda melalui dashboard FinGuard EWS untuk menjaga arus kas tetap sehat.

Salam,
Tim FinGuard EWS""")

        with smtplib.SMTP_SSL("https://gmail.com", 465) as smtp:
            smtp.login(EMAIL_PENGIRIM, SANDI_APLIKASI)
            smtp.send_message(msg)
    except Exception as e:
        print("Gagal mengirim email:", e)

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nama TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            mode_akun TEXT DEFAULT 'Pribadi',
            batas_aman INTEGER DEFAULT 5000000
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS transaksi (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            tanggal TEXT,
            keterangan TEXT,
            tipe TEXT,
            nominal INTEGER,
            FOREIGN KEY (user_id) REFERENCES users (id)
        )
    """)
    conn.commit()
    conn.close()

init_db()

@app.route("/")
def home():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        nama = request.form.get("nama").strip()
        email = request.form.get("email").strip().lower()
        password = request.form.get("password")
        mode_akun = request.form.get("mode_akun", "Pribadi")
        batas_aman = int(request.form.get("batas_aman") or 5000000)

        hashed_pw = generate_password_hash(password)
        try:
            conn = sqlite3.connect(DB_NAME)
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO users (nama, email, password, mode_akun, batas_aman) VALUES (?, ?, ?, ?, ?)",
                (nama, email, hashed_pw, mode_akun, batas_aman)
            )
            conn.commit()
            conn.close()
            flash("Pendaftaran berhasil! Silakan login.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email sudah terdaftar. Gunakan email lain atau silakan login.", "error")

    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email").strip().lower()
        password = request.form.get("password")

        conn = sqlite3.connect(DB_NAME)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE email = ?", (email,))
        user = cursor.fetchone()
        conn.close()

        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["user_nama"] = user["nama"]
            return redirect(url_for("dashboard"))
        else:
            flash("Email atau password salah!", "error")

    return render_template("login.html")

@app.route("/dashboard", methods=["GET", "POST"])
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
    user = cursor.fetchone()
    baru_simpan = False

    if request.method == "POST":
        aksi = request.form.get("aksi")

        if aksi == "update_aturan":
            batas_baru = int(request.form.get("batas_aman") or 0)
            mode_baru = request.form.get("mode_akun")
            cursor.execute("UPDATE users SET batas_aman = ?, mode_akun = ? WHERE id = ?", (batas_baru, mode_baru, user_id))
            conn.commit()
            conn.close()
            return redirect(url_for("dashboard"))

        if aksi == "reset":
            cursor.execute("DELETE FROM transaksi WHERE user_id = ?", (user_id,))
            conn.commit()
            conn.close()
            return redirect(url_for("dashboard"))

        file_csv = request.files.get("file_csv")
        tgl_sekarang = datetime.now().strftime("%Y-%m-%d")

        if file_csv and file_csv.filename != "":
            stream = io.StringIO(file_csv.stream.read().decode("UTF8"), newline=None)
            for baris in csv.DictReader(stream):
                nominal = int(baris["nominal"])
                tipe = baris["tipe"].strip().lower()
                ket = baris.get("keterangan", "Transaksi CSV")
                tgl = baris.get("tanggal", tgl_sekarang)
                cursor.execute(
                    "INSERT INTO transaksi (user_id, tanggal, keterangan, tipe, nominal) VALUES (?, ?, ?, ?, ?)",
                    (user_id, tgl, ket, tipe, nominal)
                )
            baru_simpan = True
        else:
            masuk_manual = int(request.form.get("saldo_manual") or 0)
            keluar_manual = int(request.form.get("keluar_manual") or 0)
            ket_manual = request.form.get("ket_manual", "").strip()

            if masuk_manual > 0:
                cursor.execute(
                    "INSERT INTO transaksi (user_id, tanggal, keterangan, tipe, nominal) VALUES (?, ?, ?, ?, ?)",
                    (user_id, tgl_sekarang, ket_manual or "Pemasukan Manual", "masuk", masuk_manual)
                )
                baru_simpan = True
            if keluar_manual > 0:
                cursor.execute(
                    "INSERT INTO transaksi (user_id, tanggal, keterangan, tipe, nominal) VALUES (?, ?, ?, ?, ?)",
                    (user_id, tgl_sekarang, ket_manual or "Pengeluaran Manual", "keluar", keluar_manual)
                )
                baru_simpan = True

        conn.commit()

    cursor.execute("SELECT * FROM transaksi WHERE user_id = ? ORDER BY id DESC", (user_id,))
    semua_transaksi = cursor.fetchall()
    conn.close()

    total_masuk = sum(row["nominal"] for row in semua_transaksi if row["tipe"] == "masuk")
    total_keluar = sum(row["nominal"] for row in semua_transaksi if row["tipe"] == "keluar")
    sisa_saldo = total_masuk - total_keluar
    batas_aman = user["batas_aman"]

    hasil = None
    if len(semua_transaksi) > 0:
        if sisa_saldo <= 0:
            status, pesan = "BAHAYA", "Saldo habis atau minus! Segera hentikan pengeluaran non-esensial."
        elif sisa_saldo < batas_aman:
            status, pesan = "WASPADA", f"Peringatan Dini: Sisa saldo di bawah batas aman (Rp{batas_aman:,})."
        else:
            status, pesan = "AMAN", "Kondisi keuangan sehat dan terkendali."

        # Kirim email otomatis saat transaksi baru disimpan dan status WASPADA / BAHAYA
        if baru_simpan and status in ("WASPADA", "BAHAYA"):
            kirim_email_peringatan(user["email"], user["nama"], status, sisa_saldo, batas_aman)

        hasil = {
            "masuk": total_masuk,
            "keluar": total_keluar,
            "saldo": sisa_saldo,
            "status": status,
            "pesan": pesan,
            "transaksi": semua_transaksi
        }

    return render_template("index.html", user=user, hasil=hasil)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

if __name__ == "__main__":
    app.run(debug=True)
