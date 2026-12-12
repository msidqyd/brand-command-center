# Desain dashboard: Brand Command Center (Looker Studio)

Pertanyaan yang dijawab: **"Apa yang berubah di kompetitor, dan apakah saya perlu bertindak?"**

Aturan: hanya dataset `mart`, hanya label `Competitor A-E`, angka perkiraan diberi tulisan "(est.)".

## Gaya
- Kanvas 1200 x 900, latar putih, satu warna aksen (biru tua).
- Warna tetap per brand di semua halaman (Resource > Manage dimension value colors):
  A biru, B oranye, C hijau, D ungu, E abu kebiruan, DemoSkin merah.
- Setiap halaman: judul, satu kalimat penjelasan, filter di kanan atas (rentang tanggal, competitor).
- Footer: "Data publik Tokopedia, diperbarui harian. Nama brand disamarkan."

## Halaman 1: Ringkasan

    [ Judul ]                                   [ Tanggal ] [ Competitor ]
    [ Produk dipantau ] [ Sedang promo ] [ Harga turun >=10% ] [ Data terakhir ]
    [ Tabel: perubahan harga terbaru, diurutkan dari penurunan terbesar        ]
    [ Bar: share pencarian per brand (est.) ] [ Daftar: 5 alert terakhir        ]

| Elemen | Sumber | Field |
|---|---|---|
| 4 scorecard | `latest_price` | COUNT(product_id), SUM(is_promo), SUM(is_big_drop), MAX(scrape_date) |
| Tabel perubahan | `latest_price` | product_alias, prev_price, price, price_change_pct, discount_pct |
| Bar share | `latest_share` | brand_label, est_search_share_pct |
| 5 alert | `alerts_wib` | sent_wib, message |

Pada tabel: conditional formatting, hijau jika price_change_pct < 0, merah jika > 0.

## Halaman 2: Harga & promo

    [ Judul ]                          [ Tanggal ] [ Competitor ] [ Produk ]
    [ Garis: harga per produk dari waktu ke waktu                            ]
    [ Bar: diskon sekarang per produk ]  [ Heatmap: produk x tanggal, diskon ]

Sumber: `mart.price_watch` (garis dan heatmap), `latest_price` (bar).
Garis: dimensi scrape_date, breakdown product_alias, metrik AVG(price).

## Halaman 3: Pencarian & penjualan

    [ Judul ]                                        [ Tanggal ] [ Brand ]
    [ Area 100%: share pencarian per brand per hari (est.)                   ]
    [ Garis: unit 7 hari per brand (est.) ]  [ Scorecard: unit DemoSkin      ]

Sumber: `mart.brand_share_est`. Tulis di halaman: "Unit kompetitor adalah perkiraan dari angka
Terjual yang dibulatkan, sering 0."

Tambahan yang disarankan: grafik **posisi per kata kunci** (garis, sumbu Y dibalik). Datanya masih
di `silver`, jadi perlu satu model dbt baru, `mart.search_position`.

## Halaman 4: Ulasan & riwayat alert

    [ Judul ]                                              [ Competitor ]
    [ Bar bertumpuk: tema pujian vs keluhan per competitor                   ]
    [ Tabel tema: tema, jenis, jumlah sebutan, jumlah ulasan dianalisis      ]
    [ Tabel alert: waktu (WIB), jenis, pesan                                 ]

Sumber: `latest_themes`, `alerts_wib`. Tulis di halaman: "Tema dibuat AI dari 3-20 ulasan per
competitor; anggap sebagai petunjuk."

## Data source (Custom Query)
Di Looker Studio: Add data > BigQuery > Custom Query > project `citric-bee-460614-c9`.
`mart.price_watch` dan `mart.brand_share_est` ditambahkan langsung sebagai tabel.
Sisanya pakai query berikut; beri nama sesuai judulnya.

### latest_price
```sql
select *,
       if(promo_flag, 1, 0) as is_promo,
       if(price_change_pct <= -10, 1, 0) as is_big_drop
from `citric-bee-460614-c9.mart.price_watch`
where scrape_date = (select max(scrape_date) from `citric-bee-460614-c9.mart.price_watch`)
```

### latest_share
```sql
select *
from `citric-bee-460614-c9.mart.brand_share_est`
where scrape_date = (select max(scrape_date) from `citric-bee-460614-c9.mart.brand_share_est`)
  and not is_own_brand
```

### latest_themes
```sql
select competitor_label, theme, sentiment, mentions, reviews_analyzed, generated_date
from `citric-bee-460614-c9.mart.review_themes`
qualify generated_date = max(generated_date) over (partition by competitor_label)
```

### alerts_wib
```sql
select datetime(sent_at, 'Asia/Jakarta') as sent_wib, alert_type, competitor_label, message
from `citric-bee-460614-c9.mart.alerts`
where sent_at is not null and alert_type != 'weekly_summary'
```

## Catatan Looker Studio
- `price_change_pct`, `discount_pct`, dan `est_*_pct` sudah dalam persen (misalnya -16.7).
  Biarkan sebagai Number, jangan diubah ke tipe Percent.
- Riwayat baru beberapa hari. Grafik garis akan bagus setelah 2-4 minggu.
- Sebelum link dibagikan: Share > "Anyone with the link can view", dan cek bahwa kredensial
  data source adalah "Owner's credentials" supaya pengunjung bisa melihat angkanya.
