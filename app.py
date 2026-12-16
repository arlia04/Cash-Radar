import csv, io, os, sqlite3, smtplib, base64from email.message import EmailMessagefrom datetime import datetimefrom flask import Flask, render_template, request, redirect, url_for, session, flashfrom werkzeug.security import generate_password_hash, check_password_hash
app = Flask(__name__)
app.secret_key = "kunci_rahasia_cashradar_2026"DB_NAME = "keuangan.db"
EMAIL_PENGIRIM = os.environ.get("EMAIL_PENGIRIM", "cash.radar4@gmail.com")SANDI_APLIKASI = os.environ.get("SANDI_APLIKASI", "lwyzvbajyfqpwxqi")
def kirim_email_peringatan(email_tujuan, nama_user, status, sisa_saldo, batas_aman, runway_hari):
    if "emailanda@gmail.com" in EMAIL_PENGIRIM:
        return
    try:
        msg = EmailMessage()
        msg["Subject"] = f"[{status}] Peringatan Dini & Prediksi Kas - CashRadar"
        msg["From"] = EMAIL_PENGIRIM
        msg["To"] = email_tujuan
        msg.set_content(f"Halo {nama_user},\n\nStatus: {status}\nSisa Saldo: Rp{sisa_saldo:,}\nBatas Aman: Rp{batas_aman:,}\nKetahanan Kas: ±{runway_hari} hari ke depan.\n\nSalam,\nTim CashRadar")
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
            smtp.login(EMAIL_PENGIRIM, SANDI_APLIKASI)
            smtp.send_message(msg)
    except Exception as e:
        print("Gagal kirim email:", e)
def init_db():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, nama TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL, mode_akun TEXT DEFAULT 'Pribadi', batas_aman INTEGER DEFAULT 5000000, foto TEXT DEFAULT '')")
    c.execute("CREATE TABLE IF NOT EXISTS transaksi (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, tanggal TEXT, keterangan TEXT, kategori TEXT DEFAULT 'Umum', tipe TEXT, nominal INTEGER, FOREIGN KEY (user_id) REFERENCES users (id))")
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

@app.route("/")def home():
    return redirect(url_for("dashboard" if "user_id" in session else "login"))

@app.route("/register", methods=["GET", "POST"])def register():
    if request.method == "POST":
        nama = request.form.get("nama").strip()
        email = request.form.get("email").strip().lower()
        hashed_pw = generate_password_hash(request.form.get("password"))
        mode_akun = request.form.get("mode_akun", "Pribadi")
        batas_aman = int(request.form.get("batas_aman") or 5000000)
        try:
            conn = sqlite3.connect(DB_NAME)
            conn.execute("INSERT INTO users (nama, email, password, mode_akun, batas_aman, foto) VALUES (?, ?, ?, ?, ?, '')", (nama, email, hashed_pw, mode_akun, batas_aman))
            conn.commit()
            conn.close()
            flash("Pendaftaran berhasil! Silakan masuk ke CashRadar.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email sudah terdaftar. Gunakan email lain atau silakan login.", "error")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])def login():
    if request.method == "POST":
        email = request.form.get("email").strip().lower()
        password = request.form.get("password")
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

@app.route("/dashboard", methods=["GET", "POST"])def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))
    user_id = session["user_id"]
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    baru_simpan = False

    if request.method == "POST":
        aksi = request.form.get("aksi")

        if aksi == "update_profil":
            nama_baru = request.form.get("nama_baru", "").strip()
            email_baru = request.form.get("email_baru", "").strip().lower()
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
                    return redirect(url_for("dashboard"))

            try:
                conn.execute("UPDATE users SET nama = ?, email = ?, foto = ? WHERE id = ?", (nama_baru, email_baru, foto_data, user_id))
                conn.commit()
                session["user_nama"] = nama_baru
                flash("Profil berhasil diperbarui!", "success")
            except sqlite3.IntegrityError:
                flash("Email tersebut sudah digunakan akun lain.", "error")
            conn.close()
            return redirect(url_for("dashboard"))

        if aksi == "update_password":
            pw_lama = request.form.get("pw_lama", "")
            pw_baru = request.form.get("pw_baru", "")
            if not check_password_hash(user["password"], pw_lama):
                flash("Kata sandi lama tidak sesuai!", "error")
            elif len(pw_baru) < 6:
                flash("Kata sandi baru minimal 6 karakter.", "error")
            else:
                conn.execute("UPDATE users SET password = ? WHERE id = ?", (generate_password_hash(pw_baru), user_id))
                conn.commit()
                flash("Kata sandi berhasil diubah!", "success")
            conn.close()
            return redirect(url_for("dashboard"))

        if aksi == "update_aturan":
            conn.execute("UPDATE users SET batas_aman = ?, mode_akun = ? WHERE id = ?", (int(request.form.get("batas_aman") or 0), request.form.get("mode_akun"), user_id))
            conn.commit()
            conn.close()
            flash("Pengaturan peringatan berhasil diperbarui!", "success")
            return redirect(url_for("dashboard"))

        if aksi == "reset":
            conn.execute("DELETE FROM transaksi WHERE user_id = ?", (user_id,))
            conn.commit()
            conn.close()
            flash("Seluruh riwayat transaksi telah dihapus.", "success")
            return redirect(url_for("dashboard"))

        file_csv = request.files.get("file_csv")
        tgl_sekarang = datetime.now().strftime("%Y-%m-%d")
        if file_csv and file_csv.filename != "":
            stream = io.StringIO(file_csv.stream.read().decode("UTF8"), newline=None)
            for baris in csv.DictReader(stream):
                nom = int(baris["nominal"])
                tipe = baris["tipe"].strip().lower()
                ket = baris.get("keterangan", "Transaksi CSV")
                kat = baris.get("kategori", "Operasional" if tipe == "keluar" else "Pendapatan")
                tgl = baris.get("tanggal", tgl_sekarang)
                conn.execute("INSERT INTO transaksi (user_id, tanggal, keterangan, kategori, tipe, nominal) VALUES (?, ?, ?, ?, ?, ?)", (user_id, tgl, ket, kat, tipe, nom))
            baru_simpan = True
        else:
            nom_manual = int(request.form.get("nominal_manual") or 0)
            if nom_manual > 0:
                tipe_m = request.form.get("tipe_manual", "keluar")
                ket_m = request.form.get("ket_manual", "").strip() or f"Transaksi {tipe_m.title()}"
                kat_m = request.form.get("kategori_manual", "Umum")
                conn.execute("INSERT INTO transaksi (user_id, tanggal, keterangan, kategori, tipe, nominal) VALUES (?, ?, ?, ?, ?, ?)", (user_id, tgl_sekarang, ket_m, kat_m, tipe_m, nom_manual))
                baru_simpan = True
        conn.commit()

    semua_transaksi = conn.execute("SELECT * FROM transaksi WHERE user_id = ? ORDER BY tanggal DESC, id DESC", (user_id,)).fetchall()
    conn.close()

    total_masuk = sum(r["nominal"] for r in semua_transaksi if r["tipe"] == "masuk")
    total_keluar = sum(r["nominal"] for r in semua_transaksi if r["tipe"] == "keluar")
    sisa_saldo = total_masuk - total_keluar
    batas_aman = user["batas_aman"]

    tgl_unik = {r["tanggal"] for r in semua_transaksi if r["tanggal"]}
    burn_rate = round(total_keluar / max(len(tgl_unik), 30))
    p30 = sisa_saldo - (burn_rate * 30)
    p60 = sisa_saldo - (burn_rate * 60)
    p90 = sisa_saldo - (burn_rate * 90)
    runway = round(sisa_saldo / burn_rate) if (burn_rate > 0 and sisa_saldo > 0) else (0 if sisa_saldo <= 0 else 999)

    if sisa_saldo <= 0 or p30 <= 0:
        status, pesan = "BAHAYA", f"Saldo kritis atau diprediksi habis dalam {runway} hari ke depan! Segera tekan pengeluaran."
    elif sisa_saldo < batas_aman or p90 < batas_aman:
        status, pesan = "WASPADA", f"Saldo di bawah batas aman atau berisiko menipis dalam 30–90 hari (Ketahanan: ±{runway} hari)."
    else:
        status, pesan = "AMAN", f"Arus kas sehat! Ketahanan saldo diprediksi aman hingga ±{runway} hari ke depan."

    if baru_simpan and len(semua_transaksi) > 0 and status in ("WASPADA", "BAHAYA"):
        kirim_email_peringatan(user["email"], user["nama"], status, sisa_saldo, batas_aman, runway)

    urut = list(reversed(semua_transaksi))
    kat_totals = {}
    for r in semua_transaksi:
        if r["tipe"] == "keluar":
            k = r["kategori"] or "Umum"
            kat_totals[k] = kat_totals.get(k, 0) + r["nominal"]

    hasil = {
        "masuk": total_masuk, "keluar": total_keluar, "saldo": sisa_saldo, "status": status, "pesan": pesan,
        "burn_rate": burn_rate, "runway_hari": runway, "prediksi_30": p30, "prediksi_60": p60, "prediksi_90": p90,
        "transaksi": semua_transaksi,
        "labels_grafik": [r["tanggal"] for r in urut],
        "data_masuk_grafik": [r["nominal"] if r["tipe"] == "masuk" else 0 for r in urut],
        "data_keluar_grafik": [r["nominal"] if r["tipe"] == "keluar" else 0 for r in urut],
        "kategori_labels": list(kat_totals.keys()) if kat_totals else ["Belum Ada Pengeluaran"],
        "kategori_values": list(kat_totals.values()) if kat_totals else [1]
    }
    return render_template("index.html", user=user, hasil=hasil)

@app.route("/logout")def logout():
    session.clear()
    return redirect(url_for("login"))
if __name__ == "__main__":
    app.run(debug=True)


