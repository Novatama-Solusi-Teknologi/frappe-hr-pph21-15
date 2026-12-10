# Uji penerimaan pada Frappe Cloud staging

Gunakan salinan site/konfigurasi dengan data pegawai uji. Jangan mengirim email payroll
kepada pegawai sungguhan saat UAT. Pengujian berikut belum dijalankan pada site PT PUP.

## Instalasi

1. Pastikan Frappe/ERPNext/HRMS major 15 dan tidak ada override Salary Slip lain.
2. Install app, migrate, buka workspace Frappe HR PPh21 sebagai HR Manager.
3. Periksa tiga Salary Component, tiga form utama (Settings, profil, Bulk), custom fields Employee/Salary Slip,
   register, dan referensi TER. Pastikan tidak ada pegawai/perusahaan otomatis aktif.
4. Jalankan migrate sekali lagi: komponen tidak duplikat, account tetap tersimpan.
5. Jika testing di bench sendiri, jalankan smoke test yang tercantum di README.

## Hitung dan pembayaran

| Skenario | Hasil yang harus diperiksa |
|---|---|
| TK/0, Januari, taxable cash 10 juta, Gross Up, Floor IDR | Tunjangan=potongan 230.179, bruto 10.230.179, net 10 juta |
| Simpan/hitung ulang slip yang sama 3 kali | Nominal sama; tidak ada baris pajak ganda |
| Gaji 10 juta + JHT pegawai 200 ribu | Bruto TER tetap 10 juta sebelum tunjangan; net 9,8 juta |
| Tambah BPJS perusahaan objek pajak 400 ribu, noncash | Bruto dasar naik 400 ribu; cash net tetap 10 juta sebelum potongan lainnya |
| Prorata gaji ke 7 juta | Bruto sebelum tunjangan 7 juta; tunjangan tidak diprorata lagi |
| Gaji + THR masing-masing 10 juta, Gross | Bruto gabungan 20 juta, TER A 9%, pajak 1,8 juta |
| K/0 Gross, 12 × 10 juta, pensiun 100 ribu/bulan | PPh setahun 2.715.000; Jan–Nov 200.000/bulan; Desember 515.000 |
| TK/0 gross-up 10 juta Januari, resign Februari | Final tax nol pada contoh tanpa income lain; refund seluruh potongan Januari |
| Mulai kerja Juli, 6 × 10 juta, TK/0 Gross, tanpa iuran | Bruto 60 juta, biaya jabatan 3 juta, PKP 3 juta, tax setahun 150 ribu |
| Saldo awal sampai Agustus, payroll September–Desember | Total sama dengan penghitungan payroll Januari–Desember pembanding |

Submit melalui **Payroll Entry**, bukan hanya tombol Salary Slip. Periksa:

- Debit beban tunjangan, kredit utang pajak, net payroll payable dan bank payment.
- Refund mendebit akun utang pajak dan menambah payroll payable.
- Komponen noncash mendebit beban dan mengkredit utang BPJS, tanpa menambah net payroll payable atau mencatat BPJS dua kali.
- Tampilan default print slip, currency, pembulatan dan report CSV.
- Bonus/Additional Salary, prorata LWP, dan deduction riil sesuai struktur PT PUP.

## Proteksi dan koreksi

- Pegawai tanpa profile, komponen belum dipetakan, atau DTP harus gagal dengan pesan jelas.
- Slip kedua dalam satu masa pembayaran, periode lebih dari 31 hari, dan tahun pembayaran di luar 2024–2026 harus ditolak.
- Submit bulan setelah riwayat berlubang harus ditolak.
- Submit dua slip masa sama bersamaan: hanya satu boleh berhasil (uji transaksi database nyata).
- Setelah Februari submitted, cancel Januari harus ditolak. Cancel Februari lalu Januari boleh,
  dengan mengikuti pembatalan Payroll Entry/Journal Entry native.
- Amend slip canceled: kunci unik masa lama harus bebas; hasil ulang sesuai input terbaru.
- Ubah profil/saldo awal yang sudah dipakai: ditolak sampai slip terkait dibatalkan.
- User Employee tidak boleh melihat profil/register pegawai lain. Uji Company User Permission.
- Pegawai yang tidak diaktifkan tetap memakai payroll standar.

Catat versi minor Frappe/ERPNext/HRMS, input, hasil payroll pembanding, jurnal, dan sign-off
penanggung jawab payroll. Cocokkan juga format/pembulatan dengan pelaporan pajak yang digunakan.

## Form dan Bulk - rilis 0.2.0

- Periksa layout 2-3 kolom di Settings/profil/detail baris dan bagian pajak Salary Slip,
  tabel lebar penuh, serta keterbacaan di desktop dan layar sempit.
- Cari Salary Component dengan nama dan abbreviation; keduanya tampil pada dropdown.
  Mapping lama setelah migrate menampilkan Kode Komponen yang benar.
- Settings dan detail mapping tidak memiliki pemilih Account. Save tanpa COA berhasil membuat
  komponen. Lengkapi Accounts di Salary Component; akun salah Company/jenis atau duplikat
  harus ditolak pada kalkulasi payroll, dengan nama komponen pada pesan kesalahan.
- Buat batch 3 karyawan. Company otomatis, custom_ptkp valid terisi; custom_ptkp kosong
  atau tidak dikenali meminta input manual. Ubah default: baris lama tidak tertimpa.
- Save draft tidak membuat profil. Submit tanpa konfirmasi ditolak. Setelah konfirmasi,
  Submit membuat profil dan tautan hasil dengan default Normal/saldo awal nol.
- Ulangi melalui batch baru: nilai identik menghasilkan Tidak berubah; tidak ada duplikasi.
- Perbarui profil yang belum digunakan: lima input berubah, saldo awal/catatan tetap.
- Baris terakhir mengubah profil terkunci: submit gagal; seluruh perubahan baris sebelumnya
  harus di-rollback pada database nyata. Draft dapat diperbaiki dan diajukan ulang.
- Uji dua batch bersamaan untuk Employee/tahun sama dan batch bersamaan dengan submit slip.
  Tidak boleh ada profil ganda atau perubahan melewati proteksi payroll.
- Uji akses Company User Permission: user yang tidak dapat membaca salah satu Employee
  tidak boleh membuka batch berisi NIK pegawai tersebut atau mengisi default pegawai itu.
- Batch submitted tidak dapat dibatalkan seolah-olah efek profil sudah dihapus.
- PPh21 Enabled, Salary Slip, serta jurnal tidak dibuat/diaktifkan otomatis oleh bulk.

## Fiscal Year dan identitas opsional - rilis 0.3.0

- Pada profil, bulk (default/baris), dan PPh21 Register, tahun dipilih melalui Link Fiscal Year.
- Uji master bernama `Periode Payroll PUP` dengan tanggal 2026-01-01 s.d. 2026-12-31:
  profil harus bernama Employee-2026 dan register mencari tahun 2026, bukan menafsir nama master.
- Tolak Fiscal Year disabled, lintas tahun/tahun pendek, di luar 2024-2026, atau tidak berlaku
  untuk Company pegawai. Hak baca Fiscal Year tetap berlaku.
- Migrate: link profil/bulk lama terisi hanya untuk pasangan master yang tunggal dan cocok.
  Master tidak ada/ambigu tidak menyebabkan angka tahun, saldo awal, atau snapshot berubah.
- Profil individual dan bulk dapat disimpan/submitted dengan NIK/NPWP kosong.
  Payroll TK/0 gross-up 10 juta tetap menghasilkan pajak/tunjangan 230.179.
- Identitas yang diisi tidak valid (misalnya 12 digit) ditolak; nol di awal tidak hilang.
- Bulk dengan identitas kosong tidak menghapus NIK/NPWP lama. Identitas baru tidak otomatis
  dianggap tervalidasi; checkbox verifikasi bukan syarat payroll.

## Tambahan UAT 0.4.0

1. Upgrade site staging berisi Settings lama, profil, draft, dan slip submitted. Jalankan
   migrate dua kali; nama/komponen Settings lama, snapshot, saldo awal dan nominal tetap.
   Company tidak lagi unik di database. Profil lama terhubung ke Settings lama.
2. Simpan Settings lama dan verifikasi field Account pada Salary Component Account.
   Mapping akun berbeda yang sudah digunakan slip submitted harus ditolak, bukan ditimpa.
3. Buat PUP - Kantor dan PUP - Produksi dalam Company yang sama, dengan dua pasangan akun.
   Pastikan komponen/abbreviation berbeda dan pengaturan satu tidak menimpa yang lain.
4. Pilih konfigurasi berbeda untuk dua pegawai. Coba Settings Company lain, nonaktif, dan
   di luar User Permissions; pilihan salah harus ditolak di UI dan server.
5. Buat dua slip Gross Up Rp10 juta TK/0 pada payroll sama. Periksa pajak Rp230.179
   masing-masing, serta posting debit beban/kredit utang yang terpisah sesuai konfigurasi.
6. Uji Gross, refund masa terakhir, hitung ulang draft, pembatalan/amendment, dan YTD.
7. Bulk: Settings eksplisit per baris, kosong mempertahankan profil lama, konfigurasi
   tunggal otomatis untuk profil baru, beberapa pilihan mewajibkan pemilihan. Uji rollback.
8. Setelah submit, perubahan Settings profil serta akun komponen/pembulatan Settings ditolak.
   Edit akun langsung pada komponen yang dipakai juga ditolak. Settings lain tetap dapat diedit.
9. Uji submit payroll bersamaan dengan edit akun/Settings pada koneksi berbeda;
   tidak boleh ada snapshot dan akun jurnal yang berbeda akibat race.


## Cutoff dan masa pembayaran - 0.5.0

- Periode 26 Agustus–25 September 2026, Posting Date 25 September: masa 9/tahun 2026;
  saldo awal sampai Agustus. Uji hari kerja/pembayaran asli, LWP dan Gross/Gross Up.
- Periode yang sama, dibayar 1 Oktober: masa 10, harus ada riwayat sampai September.
- Periode 26 Desember 2025–25 Januari 2026: profil 2026, masa 1, bukan final Desember.
- Periode 26 November–25 Desember: final Desember. Cocokkan total pembayaran setahun.
- Tambah bonus Payroll Date 30 Agustus: masuk slip 26 Agustus–25 September; setelah
  slip submitted penambahan ditolak. Bonus 26 September masuk periode berikutnya.
- Karyawan join 28 Agustus, periode pertama 26 Agustus–25 September: masa pertama
  September; Oktober harus membaca riwayat September tanpa meminta slip Agustus.
- Dua periode kerja berbeda tetapi Posting Date pada bulan sama: submit kedua ditolak.
- Periode kerja tumpang tindih dengan slip submitted: ditolak walau tahun pembayaran berbeda.
- Uji bersamaan pada dua tahun profil untuk pegawai sama; penguncian Employee harus
  mencegah dua slip periode tumpang tindih lolos bersamaan.
- Slip submitted lama dengan Posting Date berbeda bulan dari masa tersimpan: tidak
  direlabel otomatis. Tinjau riwayat sebelum menerapkan basis baru pada pegawai tersebut.
- Resign di luar cutoff namun dalam bulan pembayaran: perlu slip final mencakup hari resign;
  pembayaran bulan sesudah resign ditolak sebagai di luar cakupan.


## Jurnal lengkap — 0.6.0

- Isi Accounts sumber Expense dan pasangan Liability per Company. Tolak akun salah Company,
  group, nonaktif, non-IDR, atau salah root type. Save Settings dua kali: pasangan tidak duplikat.
- BPJS perusahaan 480 ribu + potongan pegawai 120 ribu: debit beban perusahaan 480 ribu,
  kredit utang BPJS total 600 ribu; THP hanya berkurang 120 ribu sebelum pajak.
- Noncash Non Taxable juga masuk beban/utang, tanpa menambah bruto PPh21.
- Gross Up: debit beban tunjangan dan kredit utang PPh21. Gross: kredit utang pajak dan
  utang gaji berkurang. Refund: debit utang PPh21 dan utang gaji bertambah.
- Prorata + beberapa Additional Salary noncash sumber sama: satu pasangan sebesar total aktual.
- Mode Employee-wise accounting aktif/nonaktif dan cost center terbagi: debit= kredit;
  Bank Entry pembayaran gaji harus sama dengan total net Salary Slips, bukan ditambah BPJS.
- Coba masukkan pasangan pilihan ke struktur/Additional Salary: harus ditolak.
- Setelah submit, perubahan akun sumber/pasangan serta penghapusan mapping harus ditolak.
- Cancel/amend melalui Payroll Entry dan Journal Entry harus membalik seluruh baris beban,
  utang noncash, pajak, payroll payable. Uji replay untuk memastikan tidak ada jurnal ganda.
- Bila source Salary Component memiliki Only Tax Impact atau pembayaran Flexible Benefit
  terpisah, harus ditolak dengan petunjuk agar masuk alur jurnal/payment standar.

## Sumber COA tunggal - 0.7.0

- Upgrade Settings lama: Accounts yang sudah terisi tetap sama sebelum/sesudah migrate dan Save.
- Settings baru tanpa noncash bisa disimpan untuk membuat komponen pajak. Mapping noncash membutuhkan pilihan pasangan yang sudah ada beserta Accounts.
- Isi Accounts di komponen: allowance Expense, withholding/refund/pasangan Liability. Payroll sukses.
- Ubah COA komponen yang belum dipakai submitted, Save Settings, hitung ulang: COA baru tetap dipakai.
- Dua baris Company sama ditolak. Company berbeda tidak saling memengaruhi.
- Sisa kolom akun Settings versi lama tidak dipakai, bahkan bila berbeda dengan Accounts master.

## Pasangan pilihan pengguna - 0.8.0

- Save/migrate tidak menambah master pasangan noncash; data/nama/akun pasangan lama tetap utuh.
- Field Komponen Pasangan Noncash dapat dipilih. Salah type, flag cash/Accounting Entries,
  disabled, formula, Amount tetap, Company atau akun Liability ditolak.
- Settings tanpa pilihan pasangan untuk sumber noncash ditolak dengan nama sumber.
- Pilih pasangan sama untuk dua Settings dan beberapa sumber: satu baris pasangan pada slip,
  nominal total sumber, jurnal seimbang dan Bank Entry = net pay. Snapshot merinci sumber.
- Pasangan di Salary Structure/Additional Salary harus ditolak agar tidak dobel.
- Ubah pilihan pada Settings/draft yang belum submitted: pasangan lama tidak tersisa di slip.
- Setelah submitted, pilihan pasangan dan akun/atribut master dikunci.
- Potongan BPJS bagian karyawan tetap memotong THP; tidak bisa dipilih sebagai pasangan perusahaan.


## Cleansing pasangan legacy — 0.8.1

- Migrate data uji dengan pasangan otomatis lama tanpa pemakaian: master terhapus, pilihan
  pasangan pada mapping kosong, sumber dan master Account tetap ada.
- Migrate dengan pasangan pada Salary Structure/Slip/Additional Salary atau formula:
  master dan link mapping tetap utuh, alasan tercatat pada laporan private File.
- Komponen manual, komponen pajak, nama mirip tetapi identitas berbeda tetap utuh.
- Referensi Link tambahan menolak penghapusan dan mengembalikan link mapping; pasangan
  lain yang bebas referensi tetap dapat dibersihkan.
- Migrate ulang tidak mengulang patch atau menciptakan pasangan baru. Pilih pasangan manual,
  Save Settings, kemudian lanjutkan uji slip dan jurnal sesuai skenario 0.8.0.


## Komponen pajak bersama — 0.9.0

- Install/Save/migrate tidak menambah Salary Component. Tiga pilihan pajak editable dan wajib.
- Dua Settings dan dua Salary Structure memakai tiga master pajak yang sama: nama slip
  sesuai pilihan, tidak ada suffix/duplikasi, COA dan nilai jurnal/net pay benar.
- Master tunjangan berbeda untuk akun beban berbeda; potongan/refund tetap dapat dibagi.
- Salah type/flag/Amount/formula/akun, peran berbeda lintas Settings, dan sumber/pasangan
  tumpang tindih ditolak. Formula sumber merujuk abbreviation pajak ditolak.
- Ganti pilihan pada Settings yang belum submitted, hitung ulang draft: hanya nama baru
  muncul, snapshot memakai pilihan baru, hasil pajak/net pay tidak berubah.
- Save ulang Settings yang memakai komponen legacy tidak membuat tambahan master.
- Submitted mengunci pilihan Settings dan akun master; Settings lain yang belum submitted
  tetap boleh memilih master bersama atau pembulatan sendiri.
- Uji ulang Gross, Gross Up, final/refund, jurnal payroll serta Bank Entry di site staging.


## Akun pasangan langsung — 0.10.0

- Install/migrate menambahkan Akun Utang Noncash pada Salary Component Account. Filter
  mengikuti Company baris; pergantian Company mengosongkan akun utang.
- Satu sumber BPJS dengan satu baris Company memiliki Account Expense dan akun pasangan
  Liability. Dua baris Company sama ditolak, bukan ditafsirkan debit/kredit.
- Settings hanya memilih sumber/treatment; field pasangan lama hidden/read-only.
- Hitung ulang draft legacy: baris pasangan hilang, sumber/nominal/THP tetap; snapshot
  mencatat akun Expense/Liability langsung. Tidak ada master Salary Component baru.
- Periksa jurnal Gross, Gross Up, refund, beberapa sumber dengan akun utang sama,
  cost center, employee-wise accounting, serta pembayaran withheld/non-withheld.
- Campurkan slip submitted versi lama dengan slip baru dalam uji Payroll Entry: jurnal
  seimbang, tidak menggandakan kontribusi, Bank Entry = net gaji tunai.
- Retry proses accrual setelah Journal Entry terhubung tidak membuat debit/kredit ulang.
- Cancel/amend Payroll Entry/Salary Slip dan Journal Entry lewat HRMS; periksa pembalikan
  seluruh beban/utang, penghapusan referensi sesuai standar, dan pembentukan ulang sekali.
- Migrasi hanya menyalin akun yang unik. Konflik lintas Settings, akun duplikat/salah,
  serta target berisi nilai berbeda tidak ditimpa; laporan private memuat alasannya.
- Setelah submitted, perubahan akun source ditolak; akun snapshot untuk jurnal tidak
  dibaca ulang dari master. Uji konkurensi submit/mengubah akun di bench nyata.
- Periksa tidak ada app lain override Payroll Entry; integrasi diperlukan jika ada.

## Tambahan UAT 0.10.1: Hitung Ulang PPh21 pada draft

- Buka draft PPh21 dari Payroll Entry dengan pengguna Write Salary Slip. Tombol
  **Hitung Ulang PPh21** tersedia; Submitted, Cancelled dan pengguna read-only tidak.
- Tambahkan komponen bonus manual yang tidak berasal dari struktur, isi Rp1.000.000,
  dan klik tombol tanpa Save terlebih dahulu. Bonus tetap ada, pajak/Net Pay/kertas
  kerja tersimpan sesuai bruto baru. Uji metode Gross dan Gross Up.
- Ubah bonus menjadi Rp2.500.000, lalu nol, lalu hapus barisnya. Ulangi perhitungan
  setiap kali; tidak boleh ada tunjangan/potongan pajak duplikat.
- Uji pada gaji prorata, tambahan noncash dan potongan JHT/JP manual. Pastikan noncash
  tidak menambah THP dan akun pasangan tetap tercatat di kertas kerja.
- Tanpa mengubah draft, ubah mapping yang masih boleh diedit, kemudian klik tombol.
  Kertas kerja harus memakai mapping terbaru.
- Komponen belum dipetakan: tampil pesan yang menyebut nama komponen; draft form
  tetap dapat diperbaiki. Lengkapi mapping lalu coba lagi. Ulangi untuk field wajib
  kosong, kegagalan izin dan konflik perubahan dari sesi lain; jangan tampil sukses.
- Klik cepat dua kali: hanya satu Save berjalan. Setelah berhasil, status tetap
  Draft dan tidak ada Journal Entry baru. Submit berikutnya menghitung ulang lewat
  validasi server yang sama.
- Formula Salary Structure/Additional Salary tetap mengikuti sumbernya. Periksa
  bahwa pengguna memakai komponen manual terpisah untuk tambahan di luar struktur.

## Tambahan UAT 0.11.0: payroll off-cycle (Gaji ke-13)

- Setelah migrate, Payroll Entry dan Additional Salary menampilkan **Off-Cycle PPh21**;
  Salary Slip menampilkan **Payroll Off-Cycle** dan **Urutan Slip dalam Masa** (read only).
- Buat Additional Salary "Gaji ke-13" (Taxable Cash, tanpa payment days) dengan Off-Cycle
  PPh21 untuk beberapa pegawai. Recurring, pegawai non-PPh21, atau komponen berbasis
  payment days harus ditolak.
- Jalankan payroll reguler Juni: slip reguler tidak memuat Gaji ke-13.
- Buat Payroll Entry off-cycle periode Juni: Get Employees hanya memuat pegawai dengan
  Gaji ke-13 off-cycle yang belum dibayar, tanpa pemeriksaan absensi. Slip hanya berisi
  Gaji ke-13 dan komponen PPh21; jurnal dan Bank Entry terpisah dari payroll reguler.
- Cocokkan PPh21 slip reguler + slip off-cycle dengan TER atas total bruto Juni (contoh di
  UPGRADE_0_11.md) untuk Gross dan Gross Up. Ulangi dengan off-cycle disubmit lebih dulu.
- Jalankan run off-cycle kedua di Juni tanpa Additional Salary baru: tidak ada pegawai.
- Batalkan slip urutan 1 saat slip urutan 2 masih submitted: harus ditolak. Batalkan
  urutan 2, lalu urutan 1: berhasil. Slip Juli submitted menghalangi pembatalan slip Juni.
- Desember: slip reguler lalu off-cycle (dan sebaliknya); PPh setahun pada slip terakhir
  mencakup keduanya, total potong/refund sesuai rekonsiliasi satu slip gabungan.
- PPh21 Register: kedua slip tampil per masa dengan kolom Off-Cycle dan Urutan.

## Tambahan UAT 0.12.0: Koreksi Payroll Entry

- Payroll Entry submitted menampilkan tombol **Koreksi Payroll Entry** bagi pengguna dengan
  izin Cancel dan Create; draft/cancelled tidak.
- Koreksi Posting Date Desember → November: Payroll Entry lama, slip lama, jurnal accrual,
  dan Bank Entry menjadi Cancelled; slip lama tidak terhapus. Payroll Entry `-1` submitted.
- Slip baru: komponen manual sama persis, Additional Salary periode terambil, masa pajak dan
  Kertas Kerja PPh21 mengikuti Posting Date baru; Amended From = slip lama.
- Ringkasan Koreksi menampilkan masa lama → baru, Net Pay dan PPh21 lama/baru per pegawai.
- Dengan opsi submit: slip submitted dan jurnal accrual terbentuk; tanpa opsi: slip draft.
- Slip masa lebih baru menghalangi: dialog menampilkan slip penghalang dan tidak ada data
  yang berubah. Error saat membuat slip (mis. profil tahun lain belum ada) juga membatalkan
  seluruh proses.
- Lebih dari 30 pegawai: proses background, notifikasi sukses/gagal diterima.
