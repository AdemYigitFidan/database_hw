-- =====================================================================
-- queries.sql  -  Analitik sorgu seti (müdür "Analitik" sayfası bu dosyayı okur)
-- Biçim: "-- name: <anahtar> | <başlık>" satırı yeni sorgu başlatır.
--
-- Kapsam (ödev şartı):
--   Window Functions : RANK, SUM OVER, AVG OVER, LAG, ROW_NUMBER   (Lecture 7-E)
--   CTE (WITH)       : 6 sorguda                                   (Lecture 7-F)
--   Subquery         : korelasyonlu / korelasyonsuz, EXISTS        (Lecture 7-A, B)
--   GROUP BY + HAVING: busy_teachers, popular_public_lessons       (Lecture 6-D)
--
-- Orijinal sorgudaki derste geçmeyen yapılar kaldırıldı: FILTER, COALESCE,
-- ROWS BETWEEN (window frame), generate_series, date_trunc, EXTRACT, LPAD.
-- İptal sayısı COUNT(cancelled_at) ile bulunuyor (COUNT(sütun) NULL satırları
-- saymaz, cancelled_at yalnızca iptal edilen derslerde doludur).
--
-- Yüzde ve ortalamalar tam sayı bölmesiyle hesaplanır (Lecture 5-E: SELECT içinde
-- matematiksel işlem): iki tam sayı bölününce sonuç tam sayıdır, küsurat atılır.
--   Örnek: 100 * 2 / 3 = 66  (66,7 değil). Önce 100 ile çarpmak yüzdeyi verir.
-- CAST / ROUND kullanılmadı (notlarda yok).
--
-- Notlarda tam olarak geçmeyen, bilerek bırakılan iki küçük yapı:
--   * tarih çıkarma (lesson_date - DATE '...') : haftanın Pazartesi'sini bulmak için.
--   * metin birleştirme (slot || ':00')         : saati 14:00 biçiminde göstermek için.
-- =====================================================================

-- name: teacher_rank | Branş içinde en çok ders veren ilk 3 öğretmen (CTE + RANK)
WITH teacher_subject_counts AS (
    SELECT l.subject_id, l.teacher_id, COUNT(*) AS ders_sayisi
    FROM lessons l
    WHERE l.status = 'active'
    GROUP BY l.subject_id, l.teacher_id
),
ranked AS (
    SELECT c.subject_id, c.teacher_id, c.ders_sayisi,
           RANK() OVER (PARTITION BY c.subject_id ORDER BY c.ders_sayisi DESC) AS brans_ici_sira
    FROM teacher_subject_counts c
)
SELECT s.name AS brans, u.full_name AS ogretmen, r.ders_sayisi, r.brans_ici_sira
FROM ranked r
JOIN subjects s ON s.subject_id = r.subject_id
JOIN teachers t ON t.teacher_id = r.teacher_id
JOIN users    u ON u.user_id    = t.user_id
WHERE r.brans_ici_sira <= 3
ORDER BY s.name, r.brans_ici_sira, u.full_name;

-- name: daily_running_total | Günlük ders sayısı, kümülatif toplam, genel ortalama ve önceki güne göre fark (CTE + window)
WITH daily AS (
    SELECT lesson_date AS gun, COUNT(*) AS gunluk_ders
    FROM lessons
    WHERE status = 'active'
    GROUP BY lesson_date
),
day_count AS (
    -- daily'de her aktif gün için bir satır var: satır sayısı = gün sayısı
    SELECT COUNT(*) AS gun_sayisi
    FROM daily
),
lesson_count AS (
    SELECT COUNT(*) AS toplam_ders
    FROM lessons
    WHERE status = 'active'
),
stats AS (
    SELECT gun,
           gunluk_ders,
           SUM(gunluk_ders) OVER (ORDER BY gun)             AS kumulatif_ders,
           gunluk_ders > AVG(gunluk_ders) OVER ()           AS ortalamanin_ustunde,
           gunluk_ders - LAG(gunluk_ders) OVER (ORDER BY gun) AS onceki_gune_gore_fark
    FROM daily
)
SELECT s.gun,
       s.gunluk_ders,
       s.kumulatif_ders,
       lc.toplam_ders / dc.gun_sayisi AS tum_gunlerin_ortalamasi,   -- tam sayı bölmesi
       s.ortalamanin_ustunde,
       s.onceki_gune_gore_fark
FROM stats s
CROSS JOIN day_count dc
CROSS JOIN lesson_count lc
ORDER BY s.gun DESC
LIMIT 30;

-- name: classroom_utilization | Sınıf doluluk oranı: aktif ders sayısı / (ders yapılan gün sayısı x 11 slot) (çok aşamalı CTE)
WITH active_days AS (
    -- Dersin yapıldığı farklı gün sayısı (Pazar ve ders olmayan günler sayılmaz)
    SELECT COUNT(*) AS n
    FROM (SELECT DISTINCT lesson_date FROM lessons) AS d
),
usage AS (
    -- LEFT JOIN: hiç dersi olmayan sınıf da 0 olarak listelenir
    SELECT c.classroom_id, COUNT(l.lesson_id) AS dolu_slot
    FROM classrooms c
    LEFT JOIN lessons l ON l.classroom_id = c.classroom_id
                       AND l.status = 'active'
    GROUP BY c.classroom_id
)
SELECT c.name     AS sinif,
       c.capacity AS kapasite,
       u.dolu_slot,
       a.n * 11   AS toplam_slot,
       100 * u.dolu_slot / (a.n * 11) AS doluluk_yuzde      -- tam sayı yüzde
FROM classrooms c
CROSS JOIN active_days a
JOIN usage u ON u.classroom_id = c.classroom_id
ORDER BY doluluk_yuzde DESC, c.name;

-- name: students_without_lessons | Hiç aktif dersi olmayan öğrenciler (NOT EXISTS + UNION ALL)
SELECT u.full_name AS ogrenci,
       u.email,
       'odendi' AS kayit_ucreti
FROM students s
JOIN users u ON u.user_id = s.user_id
WHERE EXISTS (SELECT 1 FROM payments p WHERE p.student_id = s.student_id)
  AND NOT EXISTS (
        SELECT 1
        FROM lesson_participants lp
        JOIN lessons l ON l.lesson_id = lp.lesson_id
        WHERE lp.student_id = s.student_id AND l.status = 'active')
UNION ALL
SELECT u.full_name AS ogrenci,
       u.email,
       'odenmedi' AS kayit_ucreti
FROM students s
JOIN users u ON u.user_id = s.user_id
WHERE NOT EXISTS (SELECT 1 FROM payments p WHERE p.student_id = s.student_id)
  AND NOT EXISTS (
        SELECT 1
        FROM lesson_participants lp
        JOIN lessons l ON l.lesson_id = lp.lesson_id
        WHERE lp.student_id = s.student_id AND l.status = 'active')
ORDER BY kayit_ucreti DESC, ogrenci
LIMIT 20;

-- name: busy_teachers | Ortalamanın üzerinde ders veren öğretmenler (CTE + HAVING + subquery)
WITH teacher_stats AS (
    SELECT u.full_name AS ogretmen,
           COUNT(*)    AS ders_sayisi,
           -- korelasyonlu subquery: aynı öğretmenin herkese açık aktif dersleri
           (SELECT COUNT(*)
            FROM lessons p
            WHERE p.teacher_id = t.teacher_id
              AND p.status = 'active'
              AND p.is_public = TRUE) AS acik_ders
    FROM lessons l
    JOIN teachers t ON t.teacher_id = l.teacher_id
    JOIN users    u ON u.user_id    = t.user_id
    WHERE l.status = 'active'
    GROUP BY t.teacher_id, u.full_name
    -- korelasyonsuz subquery: öğretmen başına düşen ortalama ders sayısı
    HAVING COUNT(*) > (SELECT AVG(cnt)
                       FROM (SELECT COUNT(*) AS cnt
                             FROM lessons
                             WHERE status = 'active'
                             GROUP BY teacher_id) AS per_teacher)
)
SELECT ogretmen,
       ders_sayisi,
       acik_ders,
       100 * acik_ders / ders_sayisi AS acik_ders_yuzdesi   -- tam sayı yüzde
FROM teacher_stats
ORDER BY ders_sayisi DESC;

-- name: popular_public_lessons | Kontenjanı en az %50 dolu açık dersler (GROUP BY + HAVING)
SELECT l.lesson_date AS tarih,
       l.slot || ':00' AS saat,
       sub.name AS brans,
       c.name AS sinif,
       c.capacity AS kapasite,
       COUNT(p.student_id) AS katilimci,
       100 * COUNT(p.student_id) / c.capacity AS doluluk_yuzde   -- tam sayı yüzde
FROM lessons l
JOIN subjects sub ON sub.subject_id = l.subject_id
JOIN classrooms c ON c.classroom_id = l.classroom_id
JOIN lesson_participants p ON p.lesson_id = l.lesson_id
WHERE l.is_public = TRUE AND l.status = 'active'
GROUP BY l.lesson_id, l.lesson_date, l.slot, sub.name, c.name, c.capacity
HAVING COUNT(p.student_id) * 2 >= c.capacity
ORDER BY doluluk_yuzde DESC, l.lesson_date DESC
LIMIT 15;

-- name: weekly_cancel_rate | Haftalık iptal oranı ve önceki haftaya göre ders sayısı farkı (CTE + LAG), son 12 hafta
WITH weekly AS (
    -- 2023-01-02 bir Pazartesi: tarih farkının 7'ye bölümünden kalan, günün
    -- haftanın kaçıncı günü olduğunu verir; çıkarınca haftanın Pazartesi'si bulunur.
    SELECT lesson_date - ((lesson_date - DATE '2023-01-02') % 7) AS hafta_basi,
           COUNT(*)            AS toplam_ders,
           COUNT(cancelled_at) AS iptal
    FROM lessons
    WHERE lesson_date <= CURRENT_DATE
    GROUP BY lesson_date - ((lesson_date - DATE '2023-01-02') % 7)
),
with_change AS (
    SELECT hafta_basi,
           toplam_ders,
           iptal,
           100 * iptal / toplam_ders AS iptal_yuzdesi,             -- tam sayı yüzde
           toplam_ders - LAG(toplam_ders) OVER (ORDER BY hafta_basi) AS onceki_haftaya_gore_fark
    FROM weekly
)
SELECT hafta_basi, toplam_ders, iptal, iptal_yuzdesi, onceki_haftaya_gore_fark
FROM with_change
ORDER BY hafta_basi DESC
LIMIT 12;

-- name: first_lesson_per_student | Her öğrencinin ilk aktif dersi (CTE + ROW_NUMBER)
WITH numbered AS (
    SELECT lp.student_id, l.lesson_date, l.slot, l.subject_id,
           ROW_NUMBER() OVER (PARTITION BY lp.student_id
                              ORDER BY l.lesson_date, l.slot) AS rn
    FROM lesson_participants lp
    JOIN lessons l ON l.lesson_id = lp.lesson_id
    WHERE l.status = 'active'
)
SELECT u.full_name AS ogrenci,
       n.lesson_date AS ilk_ders_tarihi,
       n.slot || ':00' AS saat,
       sub.name AS brans
FROM numbered n
JOIN students s   ON s.student_id = n.student_id
JOIN users u      ON u.user_id    = s.user_id
JOIN subjects sub ON sub.subject_id = n.subject_id
WHERE n.rn = 1
ORDER BY n.lesson_date, u.full_name
LIMIT 15;
