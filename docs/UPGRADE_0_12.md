# Upgrade 0.12.0 — Koreksi Payroll Entry tanpa input ulang slip

## Masalah

Payroll Entry yang sudah submitted kadang perlu dikoreksi, misalnya **Posting Date salah**
sehingga masa pajak PPh21 ikut salah. Cara standar adalah cancel lalu amend. Namun saat
Payroll Entry di-cancel, HRMS membatalkan **dan menghapus** seluruh Salary Slip. Komponen
yang diinput manual pada slip (lembur, potongan koperasi, insentif, dan sebagainya) harus
diketik ulang satu per satu untuk seluruh pegawai.

## Solusi: tombol **Koreksi Payroll Entry**

Pada Payroll Entry yang sudah submitted tersedia tombol **Koreksi Payroll Entry**. Hanya
field Payroll Entry yang dapat diubah:

| Field | Keterangan |
|---|---|
| Posting Date | Tanggal pembayaran = dasar masa pajak PPh21 |
| Start Date / End Date | Periode kerja (absensi/prorata) |
| Payroll Payable Account, Cost Center, Project, Payment Account, Bank Account | Akun dan dimensi jurnal |

Company, mata uang, frekuensi, Off-Cycle PPh21, filter, dan daftar pegawai tidak berubah.
Nilai Salary Slip **disalin** dari slip lama, termasuk komponen yang diinput manual.

### Yang terjadi saat tombol dijalankan (satu transaksi)

1. Seluruh Salary Slip Payroll Entry lama dibaca, termasuk baris manual.
2. Payroll Entry lama di-cancel. Journal Entry accrual dan Bank Entry yang mereferensikannya
   ikut di-cancel (perilaku HRMS). Slip submitted **tidak dihapus**: statusnya Cancelled
   dan tetap bisa dibuka sebagai jejak audit.
3. Payroll Entry di-amend (misalnya `HR-PRUN-2026-00012-1`) dengan nilai baru lalu disubmit.
4. Setiap slip baru adalah salinan slip lama (Amended From = slip lama) dengan Posting Date,
   periode, dan Payroll Entry baru. Saat disimpan, HRMS dan app ini menghitung ulang:
   - komponen Salary Structure berformula, hari kerja/hari bayar, dan absensi;
   - Additional Salary sesuai periode baru (diambil ulang, tidak disalin);
   - PPh21, Kertas Kerja, masa pajak, dan urutan slip sesuai Posting Date baru.
   Baris yang diinput manual (komponen di luar Salary Structure, atau komponen struktur
   tanpa formula yang nominalnya diisi di slip) tersalin dengan nominal yang sama.
5. Bila opsi **Submit Salary Slip baru dan buat Jurnal Accrual** dicentang, seluruh slip
   baru langsung disubmit dan jurnal accrual dibuat. Bila tidak, slip baru berstatus draft
   untuk diperiksa, lalu gunakan tombol standar **Submit Salary Slip**.

Bila terjadi error di langkah mana pun (misalnya profil pajak tahun baru belum ada, slip
masa lebih baru menghalangi, Net Pay negatif), **seluruh langkah dibatalkan**: Payroll Entry,
slip, dan jurnal lama tetap seperti semula.

Setelah selesai, Payroll Entry baru menampilkan bagian **Koreksi Payroll PPh21**: alasan,
field yang berubah, dan tabel per pegawai berisi slip lama/baru, masa pajak lama → baru,
Net Pay dan PPh21 lama/baru, serta **komponen non-pajak yang berbeda** (kosong = nilainya
sama persis). Payroll Entry lama dan baru juga mendapat komentar yang saling merujuk.

### Payroll besar

Bila jumlah slip/pegawai lebih dari 30 (batas yang sama dengan HRMS), koreksi dijalankan
di background (queue `long`) tetapi tetap satu transaksi. Pengguna menerima notifikasi
(lonceng) dan pesan saat selesai atau gagal. Koreksi yang sama tidak bisa dijalankan dua kali
bersamaan.

## Posting Date salah masuk bulan berikutnya dan saldo awal profil (0.12.1)

Contoh: gaji November (periode 23-10-2026 s/d 22-11-2026) seharusnya Posting Date 27-11-2026,
tetapi tersubmit dengan 03-12-2026 sehingga masa pajak menjadi Desember. Agar slip Desember
bisa disubmit, profil pegawai diisi **Saldo awal sampai bulan = 11**. Saat dikoreksi ke
November, app menolak: *Masa ini sudah dicakup saldo awal; tidak boleh dihitung dua kali.*

Profil tidak bisa diedit selama slip Desember masih submitted, dan cancel biasa menghapus
slip beserta komponen manual. Solusinya, centang **Sesuaikan Saldo Awal profil PPh21 ke bulan
sebelum masa baru** pada dialog koreksi:

1. Sebelum apa pun diubah, app memeriksa profil pegawai PPh21 untuk tahun Posting Date baru.
   Profil yang saldo awalnya mencakup masa baru akan disesuaikan; profil yang juga dipakai slip
   submitted lain di luar Payroll Entry ini membuat koreksi ditolak.
2. Setelah slip lama di-cancel, "Saldo awal sampai bulan" profil tersebut diubah ke bulan
   sebelum masa baru (11 → 10). Pegawai yang mulai bekerja setelah bulan itu dan tidak punya
   nominal saldo awal diubah ke 0.
3. Slip baru dibuat dengan masa November. Perubahan dicatat sebagai komentar pada profil dan
   pada Log Koreksi Payroll Entry baru.

**Nominal saldo awal tidak diubah.** Sebelum memakai opsi ini, pastikan Bruto, Tunjangan Pajak,
Pengurang, dan PPh pada saldo awal hanya berisi Januari s.d. Oktober (penghasilan November
dibayar oleh payroll yang dikoreksi). Jika nominal ternyata sudah termasuk November, jangan
pakai opsi ini; nominal perlu dikoreksi terlebih dahulu.

Tanpa opsi ini, dialog langsung menampilkan daftar profil yang bermasalah dan tidak ada data
yang diubah. Pemeriksaan yang sama juga menolak Posting Date di tahun yang belum punya profil.

## Salary Structure Assignment (0.12.2)

Slip salinan memakai **Salary Structure slip lama**. HRMS mewajibkan Salary Structure Assignment
submitted untuk struktur tersebut dengan From Date pada/sebelum awal periode (atau tanggal
masuk bila pegawai masuk di tengah periode). Bila assignment diubah setelah payroll asli dibuat
(di-cancel/amend, struktur diganti, From Date dimundurkan), koreksi ditolak sebelum ada data
yang berubah, dengan daftar seluruh pegawai bermasalah dan assignment yang ada.

Perbaikan: buat/amend Salary Structure Assignment pegawai tersebut dengan struktur yang sama
dengan slip lama dan From Date pada/sebelum awal periode, lalu ulangi koreksi. Error lain saat
membuat slip juga dilaporkan sekaligus untuk semua pegawai.

## Izin

Pengguna memerlukan izin Payroll Entry: Cancel, Create, Submit; Salary Slip: Cancel, Create;
dan Salary Slip: Submit bila opsi submit dicentang, serta PPh21 Employee Tax Profile: Write
bila opsi sesuaikan saldo awal dicentang. Tombol hanya tampil bagi pengguna
dengan izin Cancel dan Create Payroll Entry.

## Hal yang perlu diperhatikan

- **Bank Entry** yang sudah dibuat ikut di-cancel. Buat ulang dari Payroll Entry baru
  setelah slip disubmit. Dialog menampilkan daftar Journal Entry yang akan di-cancel.
- **Urutan pembatalan PPh21 tetap berlaku.** Bila pegawai sudah memiliki slip submitted
  pada masa yang lebih baru (atau slip off-cycle urutan berikutnya pada masa yang sama),
  dialog menampilkan daftar slip penghalang dan tombol Koreksi dinonaktifkan. Batalkan
  slip tersebut terlebih dahulu, dari yang terbaru.
- Posting Date baru pada **tahun pajak lain** memerlukan PPh21 Employee Tax Profile tahun
  tersebut.
- Bila periode diubah, Additional Salary di luar periode baru tidak ikut; tabel ringkasan
  menandai komponen yang berubah.
- Email slip gaji tidak dikirim ulang oleh proses koreksi.
- Salary Slip Based on Timesheet belum didukung.

## Langkah upgrade

1. Deploy source **0.12.2** ke `apps/frappe_hr_pph21`.
2. `bench --site <site> migrate` — menambahkan field Payroll Entry **Alasan Koreksi**,
   **Ringkasan Koreksi**, dan **Log Koreksi (JSON)** (tersembunyi).
3. `bench build --app frappe_hr_pph21` lalu reload Desk.

Tidak ada patch data; Payroll Entry dan slip lama tidak diubah.

## UAT singkat

1. Buat payroll Desember dengan Posting Date salah (mis. 25-12-2026 padahal seharusnya
   25-11-2026). Isi komponen manual pada beberapa slip, submit slip, buat jurnal dan Bank Entry.
2. Klik **Koreksi Payroll Entry**, ubah Posting Date ke 25-11-2026, isi alasan, jangan
   centang submit. Periksa: Payroll Entry lama Cancelled, slip lama Cancelled (tidak hilang),
   JE dan Bank Entry Cancelled, Payroll Entry `-1` submitted dengan slip draft.
3. Bandingkan slip baru: komponen manual sama, masa pajak = 11, Kertas Kerja PPh21 benar.
   Tabel ringkasan menunjukkan kolom "Komponen non-pajak berbeda" = Sama.
4. Submit Salary Slip, buat Bank Entry dari Payroll Entry baru.
5. Ulangi dengan opsi submit dicentang: slip langsung submitted dan jurnal accrual terbentuk.
6. Uji gagal: buat slip Desember submitted untuk satu pegawai lalu koreksi payroll November
   pegawai tersebut — dialog menolak dan tidak ada data berubah.
7. Uji > 30 pegawai: koreksi berjalan di background dan notifikasi diterima.
