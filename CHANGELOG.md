# Changelog

## 0.12.2 — 2026-12-11

- Koreksi Payroll Entry memeriksa **Salary Structure Assignment** seluruh pegawai sebelum cancel
  atau antrean background: assignment submitted dengan struktur slip lama dan From Date pada/
  sebelum awal periode (atau tanggal masuk). Semua pegawai bermasalah ditampilkan sekaligus
  beserta assignment yang ada.
- Bila pembuatan slip baru gagal, seluruh pegawai tetap dicoba dan semua error dilaporkan dalam
  satu pesan; transaksi tetap di-rollback seluruhnya.

## 0.12.1 — 2026-12-11

- Koreksi Payroll Entry memeriksa profil PPh21 untuk Posting Date baru **sebelum** cancel atau
  antrean background: profil tahun baru yang belum ada dan masa yang sudah dicakup saldo awal
  langsung ditolak di dialog beserta daftar pegawai/profil.
- Opsi **Sesuaikan Saldo Awal profil PPh21**: untuk Posting Date yang salah masuk bulan
  berikutnya, "Saldo awal sampai bulan" dimundurkan ke bulan sebelum masa baru (mis. 11 → 10)
  dalam transaksi koreksi yang sama, setelah slip lama di-cancel. Nominal saldo awal tidak
  diubah; perubahan dicatat di profil dan Log Koreksi.
- Pesan "dijadwalkan" ditutup sebelum hasil koreksi background ditampilkan.

## 0.12.0 — 2026-12-10

- Tombol **Koreksi Payroll Entry** pada Payroll Entry submitted: cancel dan amend dalam satu
  transaksi; hanya field Payroll Entry (Posting Date, periode, akun, dimensi) yang dapat diubah.
- Salary Slip baru disalin dari slip lama, termasuk komponen yang diinput manual; struktur,
  Additional Salary, hari bayar, dan PPh21 dihitung ulang sesuai tanggal baru.
- Slip submitted lama hanya di-cancel (tidak dihapus) dan menjadi Amended From slip baru.
- Opsi submit slip baru dan jurnal accrual sekaligus; >30 slip berjalan di background
  dengan notifikasi. Gagal di langkah mana pun = tidak ada data berubah.
- Payroll Entry baru menyimpan alasan dan ringkasan per pegawai (masa, Net Pay, PPh21 lama/baru,
  komponen yang berbeda). Dialog menampilkan jurnal yang ikut dibatalkan dan slip PPh21 penghalang.

## 0.11.0 — 2026-12-09

- Payroll off-cycle: Payroll Entry dan Additional Salary memiliki field **Off-Cycle PPh21** untuk
  Gaji ke-13/bonus yang dibayar dengan slip, jurnal, dan Bank Entry terpisah dari gaji reguler.
- Slip off-cycle hanya berisi Additional Salary off-cycle yang belum dibayar; slip reguler tidak
  mengambilnya. Satu Additional Salary hanya dibayar sekali.
- PPh21 per masa atas total bruto seluruh slip bulan pembayaran (TER dan gross-up), dalam urutan
  apa pun; masa terakhir/Desember tetap rekonsiliasi tahunan yang mencakup semua slip.
- Field Salary Slip **Payroll Off-Cycle** dan **Urutan Slip dalam Masa**; pembatalan dalam satu masa
  harus dari urutan terakhir. Tetap satu slip reguler per masa.
- Get Employees/submit Payroll Entry reguler tidak lagi terhalang slip off-cycle periode yang sama.
- Kertas kerja dan PPh21 Register menampilkan slip off-cycle dan perhitungan masa gabungan.
- Tidak ada patch data; slip lama dianggap reguler dengan urutan 1.

## 0.4.3 — 2026-09-24

- Lookup Employee pada profil individual/bulk mengikuti izin baca dokumen Employee, bukan whitelist nama role HR Manager/System Manager.
- Role payroll khusus yang telah diberi izin dapat memuat Company/nama/PTKP. Pembatasan Employee/User Permissions serta izin create/write/submit profil tetap berlaku.
- Tes mereproduksi penolakan role khusus, memastikan lookup berhasil setelah perbaikan, dan tetap menolak Employee yang tidak boleh dibaca.

## 0.4.2 — 2026-09-24

- Memperbaiki kegagalan before_migrate: public API `frappe.rename_doc` v15 tidak menerima keyword `ignore_permissions`.
- Pemanggilan rename memakai signature public API; tes migrasi diperketat agar parameter yang tidak didukung tidak lolos lagi.
- Menu tetap HR > PPh 21. Tidak ada perubahan perhitungan pajak, akun, atau data payroll.

## 0.4.1 — 2026-09-24

- Label app/workspace menjadi PPh 21; menu default sebagai child HR.
- Migrasi menamai ulang workspace lama dan memperbarui parent menu tanpa membuat duplikat.
- Nama teknis app/Module Def tetap; tidak ada perubahan payroll atau akun.

## 0.4.0 — 2026-09-24

- Beberapa PPh21 Settings bernama dalam satu Company; profil individual dan bulk memilih Settings.
- Setiap Settings baru memiliki komponen allowance/withholding/refund tersendiri sehingga Payroll Entry standar memisahkan akun antar konfigurasi.
- Perbaikan field akun Salary Component Account menjadi `account`, sesuai HRMS v15.
- Snapshot/slip menyimpan Settings yang digunakan. Settings lintas Company/nonaktif ditolak; pilihan profil dan akun yang telah digunakan slip submitted dilindungi.
- Migrasi mempertahankan nama dan komponen Settings lama; profil lama ditautkan hanya bila konfigurasi Company tidak ambigu.
- Panduan konfigurasi, studi kasus, PDF, dan upgrade diperbarui. Tidak ada perubahan rumus atau tarif pajak.

## 0.3.1 — 2026-09-24

- Default kedua checklist Pegawai tetap untuk tujuan PPh 21 dan WP dalam negeri sepanjang tahun pajak menjadi tercentang pada profil baru.
- Nilai profil lama dan validasi cakupan perhitungan tetap dipertahankan. Profil baru melalui bulk sudah menggunakan kedua nilai tersebut.
- Deploy pembaruan dan jalankan migrate agar default DocType tersinkronisasi.

## 0.1.0 — 2026-09-23

Initial staging candidate for Frappe/ERPNext/HRMS v15:

- App identity: Frappe HR PPh21; repository `frappe-hr-pph21`, package `frappe_hr_pph21`.

- PP58 TER A/B/C, progressive annual tax and PTKP master data (2024–2026).
- Full gross-up / gross, annual reconciliation and separate refund.
- Company component/account mapping, annual employee profiles and migration opening balances.
- Server-side Salary Slip extension with audit snapshots and monthly sequencing safeguards.
- Register, reference report, workspace, setup/UAT guides, tests and build configuration.

Requires staging verification before production. DTP and off-cycle payroll are outside this release.
