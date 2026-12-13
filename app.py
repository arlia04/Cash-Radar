import csv
import io
from flask import Flask, render_template, request

app = Flask(__name__)

@app.route("/", methods=["GET", "POST"])
def index():
    hasil = None
    if request.method == "POST":
        nama_akun = request.form.get("nama_akun")
        batas_aman = int(request.form.get("batas_aman") or 0)
        file_csv = request.files.get("file_csv")

        total_masuk = 0
        total_keluar = 0
        daftar_transaksi = []

        if file_csv and file_csv.filename != "":
            stream = io.StringIO(file_csv.stream.read().decode("UTF8"), newline=None)
            for baris in csv.DictReader(stream):
                nominal = int(baris["nominal"])
                tipe = baris["tipe"].strip().lower()
                if tipe == "masuk":
                    total_masuk += nominal
                elif tipe == "keluar":
                    total_keluar += nominal
                daftar_transaksi.append({"keterangan": baris.get("keterangan", "Transaksi"), "tipe": tipe, "nominal": nominal})
        else:
            total_masuk = int(request.form.get("saldo_manual") or 0)
            total_keluar = int(request.form.get("keluar_manual") or 0)
            if total_masuk > 0:
                daftar_transaksi.append({"keterangan": "Saldo Awal", "tipe": "masuk", "nominal": total_masuk})
            if total_keluar > 0:
                daftar_transaksi.append({"keterangan": "Pengeluaran", "tipe": "keluar", "nominal": total_keluar})

        sisa_saldo = total_masuk - total_keluar
        if sisa_saldo <= 0:
            status, pesan = "BAHAYA", "Saldo habis atau minus! Segera hentikan pengeluaran."
        elif sisa_saldo < batas_aman:
            status, pesan = "WASPADA", f"Sisa saldo di bawah batas aman (Rp{batas_aman:,})."
        else:
            status, pesan = "AMAN", "Kondisi keuangan sehat dan terkendali."

        hasil = {"akun": nama_akun, "masuk": total_masuk, "keluar": total_keluar, "saldo": sisa_saldo, "status": status, "pesan": pesan, "transaksi": daftar_transaksi}

    return render_template("index.html", hasil=hasil)

if __name__ == "__main__":
    app.run(debug=True)