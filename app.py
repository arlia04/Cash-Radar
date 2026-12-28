import csv
import io
import os
import re
import secrets
import sqlite3
import smtplib
import base64
from email.message import EmailMessage
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, flash, Response
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import generate_password_hash, check_password_hash
from itsdangerous import URLSafeTimedSerializer, SignatureExpired, BadSignature
from authlib.integrations.flask_client import OAuth

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.secret_key = os.environ.get("SECRET_KEY", "kunci_rahasia_cashradar_2026")
serializer = URLSafeTimedSerializer(app.secret_key)

# Konfigurasi Google OAuth
oauth = OAuth(app)
google = oauth.register(
    name="google",
    client_id=os.environ.get("GOOGLE_CLIENT_ID"),
    client_secret=os.environ.get("GOOGLE_CLIENT_SECRET"),
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)

DB_NAME = os.environ.get("DB_NAME", "keuangan.db")

# Kredensial SMTP WAJIB diatur lewat Environment Variable (Render / lokal)
# Jangan menuliskan password/App Password langsung di dalam kode yang di-push ke GitHub.
EMAIL_PENGIRIM = os.environ.get("EMAIL_PENGIRIM", "").strip()
SANDI_APLIKASI = os.environ.get("SANDI_APLIKASI", "").strip()


def normalisasi_tipe(tipe_raw):
    """Normalisasi nilai kolom tipe CSV/input menjadi 'masuk' atau 'keluar'."""
    val = (tipe_raw or "").strip().lower()
    if val in ("masuk", "pemasukan", "in", "kredit", "credit", "cr", "income"):
        return "masuk"
    if val in ("keluar", "pengeluaran", "out", "debit", "debet", "db", "expense"):
        return "keluar"
    return None


def parse_nominal(nominal_raw):
    """Membersihkan string nominal (misal 'Rp 1.500.000' atau '1,500,000') menjadi integer positif."""
    if nominal_raw is None:
        return 0
    s = str(nominal_raw).strip()
    if not s:
        return 0
    # Ambil hanya digit angka (hapus 'Rp', titik ribuan, koma, spasi, dll.)
    digits = re.sub(r"[^\d]", "", s)
    return int(digits) if digits else 0


def kirim_email_smtp(email_tujuan, subjek, isi_teks):
    """Helper umum untuk mengirim email via Gmail SMTP SSL."""
    if not EMAIL_PENGIRIM or not SANDI_APLIKASI:
        msg_err = "SMTP belum dikonfigurasi (set EMAIL_PENGIRIM dan SANDI_APLIKASI di Environment Variables)."
        print(f"SMTP WARNING: {msg_err}", flush=True)
        return False, msg_err
    try:
        msg = EmailMessage()
        msg["Subject"] = subjek
        msg["From"] = EMAIL_PENGIRIM
        msg["To"] = email_tujuan
        msg.set_content(isi_teks)
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as smtp:
            smtp.login(EMAIL_PENGIRIM, SANDI_APLIKASI)
            smtp.send_message(msg)
        return True, ""
    except Exception as e:
        print(f"SMTP ERROR: {repr(e)}", flush=True)
        return False, str(e)


def kirim_email_peringatan(email_tujuan, nama_user, status, sisa_saldo, batas_aman, runway_hari):
    """Mengirim email peringatan dini WASPADA/BAHAYA ke email user terdaftar."""
    subjek = f"[{status}] Peringatan Dini & Prediksi Kas - Cash Radar"
    isi = (
        f"Halo {nama_user},\n\n"
        f"Status Terkini: {status}\n"
        f"Sisa Saldo: Rp{sisa_saldo:,}\n"
        f"Batas Aman: Rp{batas_aman:,}\n"
        f"Ketahanan Kas: ±{runway_hari} hari ke depan.\n\n"
        f"Segera tinjau pengeluaran Anda di Dashboard Cash Radar.\n\n"
        f"Salam,\nTim Cash Radar"
    )
    return kirim_email_smtp(email_tujuan, subjek, isi)


def init_db():
    """Inisialisasi tabel database SQLite jika belum ada."""
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nama TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            mode_akun TEXT DEFAULT 'Pribadi',
            batas_aman INTEGER DEFAULT 5000000,
            foto TEXT DEFAULT ''
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS transaksi (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            tanggal TEXT,
            keterangan TEXT,
            kategori TEXT DEFAULT 'Umum',
            tipe TEXT,
            nominal INTEGER,
            FOREIGN KEY (user_id) REFERENCES users (id)
        )
    """)
    for col_sql in [
        "ALTER TABLE transaksi ADD COLUMN kategori TEXT DEFAULT 'Umum'",
        "ALTER TABLE users ADD COLUMN foto TEXT DEFAULT ''"
    ]:
        try:
            c.execute(col_sql)
        except sqlite3.OperationalError:
            pass
    conn.commit()
    conn.close()


init_db()


def hitung_ringkasan_keuangan(user, semua_transaksi):
    """Menghitung metrik arus kas, burn rate, runway, dan data grafik."""
    batas_aman = user["batas_aman"]

    # Empty state: belum ada transaksi sama sekali
    if not semua_transaksi:
        return {
            "masuk": 0,
            "keluar": 0,
            "saldo": 0,
            "status": "BELUM ADA DATA",
            "pesan": "Belum ada data transaksi. Silakan catat transaksi manual atau upload file mutasi (.CSV).",
            "burn_rate": 0,
            "runway_hari": 0,
            "prediksi_30": 0,
            "prediksi_60": 0,
            "prediksi_90": 0,
            "transaksi": [],
            "labels_grafik": [],
            "data_masuk_grafik": [],
            "data_keluar_grafik": [],
            "kategori_labels": ["Belum Ada Pengeluaran"],
            "kategori_values": [1],
            "kategori_dict": {}
        }

    # Normalisasi defensif saat menghitung (agar data lama di DB tetap terbaca akurat)
    total_masuk = sum(
        r["nominal"] for r in semua_transaksi if normalisasi_tipe(r["tipe"]) == "masuk"
    )
    total_keluar = sum(
        r["nominal"] for r in semua_transaksi if normalisasi_tipe(r["tipe"]) == "keluar"
    )
    sisa_saldo = total_masuk - total_keluar

    tgl_unik = {r["tanggal"] for r in semua_transaksi if r["tanggal"]}
    burn_rate = round(total_keluar / max(len(tgl_unik), 30))
    p30 = sisa_saldo - (burn_rate * 30)
    p60 = sisa_saldo - (burn_rate * 60)
    p90 = sisa_saldo - (burn_rate * 90)
    runway = round(sisa_saldo / burn_rate) if (burn_rate > 0 and sisa_saldo > 0) else (0 if sisa_saldo <= 0 else 999)

    if sisa_saldo <= 0 or p30 <= 0:
        status = "BAHAYA"
        pesan = f"Saldo kritis atau diprediksi habis dalam {runway} hari ke depan! Segera tekan pengeluaran."
    elif sisa_saldo < batas_aman or p90 < batas_aman:
        status = "WASPADA"
        pesan = f"Saldo di bawah batas aman atau berisiko menipis dalam 30–90 hari (Ketahanan: ±{runway} hari)."
    else:
        status = "AMAN"
        pesan = f"Arus kas sehat! Ketahanan saldo diprediksi aman hingga ±{runway} hari ke depan."

    urut = list(reversed(semua_transaksi))
    kat_totals = {}
    for r in semua_transaksi:
        if normalisasi_tipe(r["tipe"]) == "keluar":
            k = r["kategori"] or "Umum"
            kat_totals[k] = kat_totals.get(k, 0) + r["nominal"]

    return {
        "masuk": total_masuk,
        "keluar": total_keluar,
        "saldo": sisa_saldo,
        "status": status,
        "pesan": pesan,
        "burn_rate": burn_rate,
        "runway_hari": runway,
        "prediksi_30": p30,
        "prediksi_60": p60,
        "prediksi_90": p90,
        "transaksi": semua_transaksi,
        "labels_grafik": [r["tanggal"] for r in urut],
        "data_masuk_grafik": [r["nominal"] if normalisasi_tipe(r["tipe"]) == "masuk" else 0 for r in urut],
        "data_keluar_grafik": [r["nominal"] if normalisasi_tipe(r["tipe"]) == "keluar" else 0 for r in urut],
        "kategori_labels": list(kat_totals.keys()) if kat_totals else ["Belum Ada Pengeluaran"],
        "kategori_values": list(kat_totals.values()) if kat_totals else [1],
        "kategori_dict": kat_totals
    }


def ambil_data_user(user_id):
    """Mengambil data profil pengguna dan seluruh riwayat transaksinya."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    transaksi = conn.execute(
        "SELECT * FROM transaksi WHERE user_id = ? ORDER BY tanggal DESC, id DESC",
        (user_id,)
    ).fetchall()
    conn.close()
    return user, transaksi


@app.route("/")
def home():
    return redirect(url_for("dashboard" if "user_id" in session else "login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        nama = (request.form.get("nama") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        mode_akun = request.form.get("mode_akun", "Pribadi")
        batas_aman = parse_nominal(request.form.get("batas_aman")) or 5000000

        if not nama or not email or len(password) < 6:
            flash("Lengkapi nama, email, dan kata sandi (minimal 6 karakter).", "error")
            return render_template("register.html")

        hashed_pw = generate_password_hash(password)
        try:
            conn = sqlite3.connect(DB_NAME)
            conn.execute(
                "INSERT INTO users (nama, email, password, mode_akun, batas_aman, foto) VALUES (?, ?, ?, ?, ?, '')",
                (nama, email, hashed_pw, mode_akun, batas_aman)
            )
            conn.commit()
            conn.close()
            flash("Pendaftaran berhasil! Silakan masuk ke Cash Radar.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email sudah terdaftar. Gunakan email lain atau silakan login.", "error")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        conn = sqlite3.connect(DB_NAME)
        conn.row_factory = sqlite3.Row
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        conn.close()
        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["user_nama"] = user["nama"]
            return redirect(url_for("dashboard"))
        flash("Email atau password salah!", "error")
    return render_template("login.html")


@app.route("/auth/google")
def google_login():
    if not os.environ.get("GOOGLE_CLIENT_ID") or not os.environ.get("GOOGLE_CLIENT_SECRET"):
        flash("Login Google belum dikonfigurasi di server.", "error")
        return redirect(url_for("login"))
    redirect_uri = url_for("google_callback", _external=True)
    return google.authorize_redirect(redirect_uri)


@app.route("/auth/google/callback")
def google_callback():
    try:
        token = google.authorize_access_token()
        userinfo = token.get("userinfo") or google.userinfo()
    except Exception as e:
        print(f"GOOGLE OAUTH ERROR: {repr(e)}", flush=True)
        flash("Gagal login dengan Google. Silakan coba lagi.", "error")
        return redirect(url_for("login"))

    email = (userinfo or {}).get("email", "").strip().lower()
    nama = (userinfo or {}).get("name") or email.split("@")[0]
    foto = (userinfo or {}).get("picture") or ""

    if not email:
        flash("Email tidak ditemukan dari akun Google.", "error")
        return redirect(url_for("login"))

    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

    if not user:
        random_pw = generate_password_hash(secrets.token_urlsafe(32))
        cur = conn.execute(
            "INSERT INTO users (nama, email, password, mode_akun, batas_aman, foto) VALUES (?, ?, ?, 'Pribadi', 5000000, ?)",
            (nama, email, random_pw, foto)
        )
        conn.commit()
        user_id = cur.lastrowid
        user_nama = nama
    else:
        user_id = user["id"]
        user_nama = user["nama"]

    conn.close()
    session["user_id"] = user_id
    session["user_nama"] = user_nama
    return redirect(url_for("dashboard"))


@app.route("/lupa-password", methods=["GET", "POST"])
def lupa_password():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        conn = sqlite3.connect(DB_NAME)
        conn.row_factory = sqlite3.Row
        user = conn.execute("SELECT id, nama, email FROM users WHERE email = ?", (email,)).fetchone()
        conn.close()

        if user:
            token = serializer.dumps(user["email"], salt="reset-password-cashradar")
            link_reset = url_for("reset_password", token=token, _external=True)
            terkirim, err_msg = kirim_email_smtp(
                user["email"],
                "Reset Kata Sandi - Cash Radar",
                (
                    f"Halo {user['nama']},\n\n"
                    f"Kami menerima permintaan reset kata sandi untuk akun Cash Radar Anda.\n"
                    f"Klik tautan berikut (berlaku 30 menit):\n{link_reset}\n\n"
                    f"Jika Anda tidak meminta ini, abaikan email ini."
                ),
            )
            if not terkirim:
                flash(f"Gagal mengirim email reset: {err_msg}", "error")
                return redirect(url_for("lupa_password"))
        else:
            # Catat di server log untuk memudahkan debugging tanpa membocorkan status email ke publik
            print(f"RESET PASSWORD INFO: Email tidak ditemukan di DB -> {email}", flush=True)

        flash("Jika email terdaftar, tautan reset kata sandi telah dikirim ke kotak masuk Anda.", "success")
        return redirect(url_for("login"))

    return render_template("lupa_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    try:
        email = serializer.loads(token, salt="reset-password-cashradar", max_age=1800)
    except (SignatureExpired, BadSignature):
        flash("Tautan reset kata sandi tidak valid atau sudah kedaluwarsa.", "error")
        return redirect(url_for("lupa_password"))

    if request.method == "POST":
        pw_baru = request.form.get("password", "")
        if len(pw_baru) < 6:
            flash("Kata sandi baru minimal 6 karakter.", "error")
            return redirect(url_for("reset_password", token=token))

        conn = sqlite3.connect(DB_NAME)
        conn.execute(
            "UPDATE users SET password = ? WHERE email = ?",
            (generate_password_hash(pw_baru), email),
        )
        conn.commit()
        conn.close()
        flash("Kata sandi berhasil diperbarui! Silakan login.", "success")
        return redirect(url_for("login"))

    return render_template("reset_password.html", token=token)


@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))
    user, transaksi = ambil_data_user(session["user_id"])
    hasil = hitung_ringkasan_keuangan(user, transaksi)
    return render_template("index.html", user=user, hasil=hasil, active_page="dashboard")


@app.route("/catat", methods=["GET", "POST"])
def catat():
    if "user_id" not in session:
        return redirect(url_for("login"))
    user_id = session["user_id"]

    if request.method == "POST":
        conn = sqlite3.connect(DB_NAME)
        file_csv = request.files.get("file_csv")
        tgl_sekarang = datetime.now().strftime("%Y-%m-%d")
        berhasil_simpan = False

        try:
            if file_csv and file_csv.filename != "":
                raw = file_csv.stream.read()
                try:
                    teks = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    teks = raw.decode("latin-1")

                stream = io.StringIO(teks, newline=None)
                reader = csv.DictReader(stream)

                jumlah_masuk = 0
                jumlah_duplikat = 0
                jumlah_dilewati = 0

                for baris_raw in reader:
                    # Normalisasi key header CSV agar tidak sensitif spasi/huruf besar
                    baris = {
                        (k or "").strip().lower(): (v or "").strip()
                        for k, v in baris_raw.items()
                        if k is not None
                    }
                    tipe = normalisasi_tipe(baris.get("tipe") or baris.get("jenis"))
                    nom = parse_nominal(baris.get("nominal"))
                    if not tipe or nom <= 0:
                        jumlah_dilewati += 1
                        continue

                    ket = baris.get("keterangan") or "Transaksi CSV"
                    kat = baris.get("kategori") or ("Operasional" if tipe == "keluar" else "Pendapatan")
                    tgl = baris.get("tanggal") or tgl_sekarang

                    # Cegah duplikasi baris identik pada user yang sama
                    duplikat = conn.execute(
                        """
                        SELECT 1 FROM transaksi
                        WHERE user_id = ? AND tanggal = ? AND keterangan = ? AND tipe = ? AND nominal = ?
                        LIMIT 1
                        """,
                        (user_id, tgl, ket, tipe, nom)
                    ).fetchone()

                    if duplikat:
                        jumlah_duplikat += 1
                        continue

                    conn.execute(
                        "INSERT INTO transaksi (user_id, tanggal, keterangan, kategori, tipe, nominal) VALUES (?, ?, ?, ?, ?, ?)",
                        (user_id, tgl, ket, kat, tipe, nom)
                    )
                    jumlah_masuk += 1

                if jumlah_masuk > 0:
                    berhasil_simpan = True
                    pesan_info = f"{jumlah_masuk} transaksi CSV berhasil diimpor."
                    if jumlah_duplikat:
                        pesan_info += f" ({jumlah_duplikat} duplikat dilewati)."
                    if jumlah_dilewati:
                        pesan_info += f" ({jumlah_dilewati} baris tidak valid dilewati)."
                    flash(pesan_info, "success")
                else:
                    flash(
                        f"Tidak ada transaksi baru yang ditambahkan ({jumlah_duplikat} duplikat, {jumlah_dilewati} baris tidak valid). "
                        "Pastikan header CSV: tanggal, keterangan, kategori, tipe, nominal.",
                        "error"
                    )
            else:
                nom_manual = parse_nominal(request.form.get("nominal_manual"))
                if nom_manual > 0:
                    tipe_m = normalisasi_tipe(request.form.get("tipe_manual")) or "keluar"
                    ket_m = (request.form.get("ket_manual") or "").strip() or f"Transaksi {tipe_m.title()}"
                    kat_m = (request.form.get("kategori_manual") or "Umum").strip()
                    tgl_m = (request.form.get("tanggal_manual") or "").strip() or tgl_sekarang
                    conn.execute(
                        "INSERT INTO transaksi (user_id, tanggal, keterangan, kategori, tipe, nominal) VALUES (?, ?, ?, ?, ?, ?)",
                        (user_id, tgl_m, ket_m, kat_m, tipe_m, nom_manual)
                    )
                    berhasil_simpan = True
                    flash("Transaksi baru berhasil dicatat!", "success")
                else:
                    flash("Nominal transaksi harus lebih dari 0.", "error")

            conn.commit()
        except Exception as e:
            conn.rollback()
            print(f"CATAT/CSV ERROR: {repr(e)}", flush=True)
            flash(f"Terjadi kesalahan saat memproses data: {e}", "error")
        finally:
            conn.close()

        if berhasil_simpan:
            user, transaksi = ambil_data_user(user_id)
            hasil = hitung_ringkasan_keuangan(user, transaksi)
            if hasil["status"] in ("WASPADA", "BAHAYA"):
                kirim_email_peringatan(
                    user["email"], user["nama"], hasil["status"],
                    hasil["saldo"], user["batas_aman"], hasil["runway_hari"]
                )
            return redirect(url_for("dashboard"))

    user, transaksi = ambil_data_user(user_id)
    return render_template("catat.html", user=user, active_page="catat")


@app.route("/arus-kas", methods=["GET", "POST"])
def arus_kas():
    if "user_id" not in session:
        return redirect(url_for("login"))
    user_id = session["user_id"]

    if request.method == "POST":
        aksi = request.form.get("aksi")
        conn = sqlite3.connect(DB_NAME)
        if aksi == "hapus_satu":
            id_trx = request.form.get("id_transaksi")
            conn.execute("DELETE FROM transaksi WHERE id = ? AND user_id = ?", (id_trx, user_id))
            flash("Satu transaksi berhasil dihapus.", "success")
        elif aksi == "reset":
            conn.execute("DELETE FROM transaksi WHERE user_id = ?", (user_id,))
            flash("Seluruh riwayat transaksi telah direset.", "success")
        conn.commit()
        conn.close()
        return redirect(url_for("arus_kas"))

    user, transaksi = ambil_data_user(user_id)
    hasil = hitung_ringkasan_keuangan(user, transaksi)
    return render_template("arus_kas.html", user=user, hasil=hasil, active_page="arus_kas")


@app.route("/laporan")
def laporan():
    if "user_id" not in session:
        return redirect(url_for("login"))
    user, transaksi = ambil_data_user(session["user_id"])
    hasil = hitung_ringkasan_keuangan(user, transaksi)
    return render_template("laporan.html", user=user, hasil=hasil, active_page="laporan")


@app.route("/ekspor-csv")
def ekspor_csv():
    if "user_id" not in session:
        return redirect(url_for("login"))
    user, transaksi = ambil_data_user(session["user_id"])
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["tanggal", "keterangan", "kategori", "tipe", "nominal"])
    for r in transaksi:
        writer.writerow([r["tanggal"], r["keterangan"], r["kategori"], r["tipe"], r["nominal"]])
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename=Laporan_CashRadar_{user['nama']}.csv"}
    )


@app.route("/pengaturan", methods=["GET", "POST"])
def pengaturan():
    if "user_id" not in session:
        return redirect(url_for("login"))
    user_id = session["user_id"]
    user, _ = ambil_data_user(user_id)

    if request.method == "POST":
        aksi = request.form.get("aksi")
        conn = sqlite3.connect(DB_NAME)

        if aksi == "update_profil":
            nama_baru = (request.form.get("nama_baru") or "").strip()
            email_baru = (request.form.get("email_baru") or "").strip().lower()
            file_foto = request.files.get("foto_profil")
            foto_data = user["foto"]

            if file_foto and file_foto.filename != "":
                raw_bytes = file_foto.read()
                if len(raw_bytes) <= 2 * 1024 * 1024:
                    mime = file_foto.mimetype or "image/png"
                    b64 = base64.b64encode(raw_bytes).decode("utf-8")
                    foto_data = f"data:{mime};base64,{b64}"
                else:
                    flash("Ukuran foto maksimal 2MB.", "error")
                    conn.close()
                    return redirect(url_for("pengaturan"))

            try:
                conn.execute(
                    "UPDATE users SET nama = ?, email = ?, foto = ? WHERE id = ?",
                    (nama_baru, email_baru, foto_data, user_id)
                )
                conn.commit()
                session["user_nama"] = nama_baru
                flash("Profil berhasil diperbarui!", "success")
            except sqlite3.IntegrityError:
                flash("Email tersebut sudah digunakan akun lain.", "error")

        elif aksi == "update_password":
            pw_lama = request.form.get("pw_lama", "")
            pw_baru = request.form.get("pw_baru", "")
            if not check_password_hash(user["password"], pw_lama):
                flash("Kata sandi lama tidak sesuai!", "error")
            elif len(pw_baru) < 6:
                flash("Kata sandi baru minimal 6 karakter.", "error")
            else:
                conn.execute(
                    "UPDATE users SET password = ? WHERE id = ?",
                    (generate_password_hash(pw_baru), user_id)
                )
                conn.commit()
                flash("Kata sandi berhasil diubah!", "success")

        elif aksi == "update_aturan":
            conn.execute(
                "UPDATE users SET batas_aman = ?, mode_akun = ? WHERE id = ?",
                (parse_nominal(request.form.get("batas_aman")), request.form.get("mode_akun"), user_id)
            )
            conn.commit()
            flash("Parameter peringatan berhasil diperbarui!", "success")

        conn.close()
        return redirect(url_for("pengaturan"))

    return render_template("pengaturan.html", user=user, active_page="pengaturan")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


if __name__ == "__main__":
    app.run(debug=True)
