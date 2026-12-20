-- =====================================================================
-- perf_data.sql  -  OPSİYONEL: EXPLAIN ANALYZE için büyük hacimli veri
--
-- V001__create_schema.sql ve seed.sql çalıştırıldıktan sonra çalıştırın:
--   psql -d dershane -f perf_data.sql
--
-- Ne yapar: 2 Ocak 2023 - 31 Ağustos 2026 arasına (yaklaşık 3,5 yıl)
-- 37.851 geçmiş ders ve 49.567 katılımcı satırı ekler (seed.sql ile birlikte
-- toplam 38.751 ders, 51.165 katılımcı).
-- Küçük tabloda PostgreSQL index yerine Seq Scan seçebilir; index farkı
-- ancak bu kadar veriyle net görünür.
--
-- seed.sql ile bağlantısı:
--   * Aynı öğretmenleri, sınıfları, branşları ve ödeme yapmış öğrencileri
--     kullanır (seed.sql önce çalışmış olmalı).
--   * seed.sql dersleri çalıştırma gününden 11 hafta önce başlar (Aralık 2026 ve
--     sonrası için en erken 28 Eylül 2026); bu dosyanın dersleri 31 Ağustos 2026'da
--     bittiği için tarihleri çakışmaz.
--
-- Yöntem seed.sql ile aynı: rastgelelik yok, sayı işlemleri (%, +, *) ile
-- tekrarlanabilir veri; CTE, ROW_NUMBER(), CROSS JOIN, UPDATE ... WHERE.
-- Bu dosyada ders notlarında geçmeyen tek komut: ANALYZE (en sonda).
--
-- Bu dosya iki kez çalıştırılmaz (aynı hoca/sınıf/saat için çakışma hatası
-- verir). Temiz veriye dönmek için: V001__create_schema.sql (tabloları
-- yeniden oluşturmak için önce DROP TABLE) + seed.sql + indexes.sql
-- =====================================================================

BEGIN;

-- ---------------------------------------------------------------------
-- 1) Dersler
--
--    Gün listesi: 2 Ocak 2023 Pazartesi'den 31 Ağustos 2026'ya kadar her gün;
--    başlangıç Pazartesi olduğu için (n-1) % 7 = 6 olan günler Pazar'dır ve
--    atlanır. Her gün 11 slot (09..19).
--
--    Her (gün, saat) için 6 sınıfın TAM YARISI (3 sınıf) kullanılır:
--    (gün_no + saat + sınıf_no) % 2 = 0 olan sınıflar. rn = o saatteki
--    sınıfın 1..3 arası sırası.
--
--    Çakışmayı önleyen kurgu (aynı gün + saatteki 3 ders için):
--      * Sınıf: farklı (her sınıf bir kez seçilir).
--      * Hoca : (gün*3 + saat*7 + rn) % hoca sayısı => rn farklı olduğu için
--               3 ders 3 farklı hocaya düşer.
--      * Branş: hocanın kendi branşlarından biri (bileşik FK'ye uyar).
--      * Dersi açan öğrenci: ödeme yapmış öğrenciler arasından rn * 17 adımıyla
--               => aynı saatteki 3 ders farklı öğrencilerde olur.
--    Yine de bir hata olsaydı uq_teacher_slot / uq_classroom_slot index'leri
--    INSERT'i durdururdu.
-- ---------------------------------------------------------------------
INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id,
                     lesson_date, slot, created_at)
WITH digits (d) AS (
    VALUES (0), (1), (2), (3), (4), (5), (6), (7), (8), (9)
),
numbers AS (                              -- 1..10000 (4 basamaklı CROSS JOIN)
    SELECT a.d * 1000 + b.d * 100 + c.d * 10 + e.d + 1 AS n
    FROM digits a
    CROSS JOIN digits b
    CROSS JOIN digits c
    CROSS JOIN digits e
),
days AS (                                 -- Pazar hariç tüm günler
    SELECT ROW_NUMBER() OVER (ORDER BY n) AS day_no,
           DATE '2023-01-02' + (n - 1)    AS lesson_date
    FROM numbers
    WHERE n <= (DATE '2026-08-31' - DATE '2023-01-02') + 1
      AND (n - 1) % 7 <> 6
),
slots AS (                                -- 09..19
    SELECT n AS slot
    FROM numbers
    WHERE n BETWEEN 9 AND 19
),
class_numbered AS (
    SELECT classroom_id,
           ROW_NUMBER() OVER (ORDER BY classroom_id) AS class_no
    FROM classrooms
),
cells AS (                                -- gün x saat x sınıf (yarısı dolu)
    SELECT d.day_no, d.lesson_date, s.slot, c.classroom_id,
           ROW_NUMBER() OVER (PARTITION BY d.lesson_date, s.slot
                              ORDER BY c.classroom_id) AS rn
    FROM days d
    CROSS JOIN slots s
    CROSS JOIN class_numbered c
    WHERE (d.day_no + s.slot + c.class_no) % 2 = 0
),
teachers_numbered AS (                    -- öğretmenlere 0..14 numara
    SELECT teacher_id,
           ROW_NUMBER() OVER (ORDER BY teacher_id) - 1 AS t_ord
    FROM teachers
),
teacher_subject_numbered AS (             -- her öğretmenin branşlarına 1..k numara
    SELECT teacher_id, subject_id,
           ROW_NUMBER() OVER (PARTITION BY teacher_id ORDER BY subject_id) AS sub_no,
           COUNT(*)     OVER (PARTITION BY teacher_id)                     AS sub_count
    FROM teacher_subjects
),
paid_students AS (                        -- ödeme yapmış öğrenciler, 1..189
    SELECT s.student_id,
           ROW_NUMBER() OVER (ORDER BY s.student_id) AS paid_no
    FROM students s
    JOIN payments p ON p.student_id = s.student_id
)
SELECT t.teacher_id,
       ts.subject_id,
       ce.classroom_id,
       ps.student_id,
       ce.lesson_date,
       ce.slot,
       ce.lesson_date - 3                                     -- ders açma zamanı: 3 gün önce (DATE, TIMESTAMP sütununa 00:00 olarak yazılır)
FROM cells ce
JOIN teachers_numbered t
  ON t.t_ord = (ce.day_no * 3 + ce.slot * 7 + ce.rn) % (SELECT COUNT(*) FROM teachers)
JOIN teacher_subject_numbered ts
  ON ts.teacher_id = t.teacher_id
 AND ts.sub_no = 1 + (ce.day_no + ce.slot + ce.rn) % ts.sub_count
JOIN paid_students ps
  ON ps.paid_no = 1 + (ce.day_no * 31 + ce.slot * 13 + ce.rn * 17)
                      % (SELECT COUNT(*) FROM paid_students)
ORDER BY ce.lesson_date, ce.slot, ce.classroom_id;        -- lesson_id tarih sırasına göre olsun

-- ---------------------------------------------------------------------
-- 2) Ders durumları (seed.sql ile aynı oranlar)
--    Sadece bu dosyanın eklediği dersler değişir (lesson_date < 2026-09-10).
--    a) Her 14. ders iptal; iptal, dersten 2 gün önce yapılmış.
--    b) Her 3. ders herkese açık.
-- ---------------------------------------------------------------------
UPDATE lessons
SET status       = 'cancelled',
    cancelled_at = lesson_date - 2
WHERE lesson_date < DATE '2026-09-10'
  AND lesson_id % 14 = 0;

UPDATE lessons
SET is_public = TRUE
WHERE lesson_date < DATE '2026-09-10'
  AND lesson_id % 3 = 0;

-- ---------------------------------------------------------------------
-- 3) Ders katılımcıları
--    a) Dersi açan öğrenci katılımcı olarak eklenir.
-- ---------------------------------------------------------------------
INSERT INTO lesson_participants (lesson_id, student_id, joined_at)
SELECT lesson_id, owner_student_id, created_at
FROM lessons
WHERE lesson_date < DATE '2026-09-10';

--    b) Herkese açık ve aktif derslere ikinci bir katılımcı eklenir.
--       Seçim: dersi açan öğrencinin sırasından 100 sonraki ödeme yapmış öğrenci.
--       Aynı saatteki 3 dersin sahipleri 17'şer arayla seçildiği için bu
--       ikinci katılımcılar hem sahiplerden hem birbirlerinden farklı olur
--       (aynı saatte iki derste bulunan öğrenci çıkmaz). En küçük sınıf
--       kapasitesi 4 olduğundan sahip + 1 kişi kapasiteyi aşmaz.
INSERT INTO lesson_participants (lesson_id, student_id, joined_at)
WITH paid_students AS (
    SELECT s.student_id,
           ROW_NUMBER() OVER (ORDER BY s.student_id) AS paid_no
    FROM students s
    JOIN payments p ON p.student_id = s.student_id
)
SELECT l.lesson_id,
       second_student.student_id,
       l.lesson_date - 2                                -- katılım zamanı: dersten 2 gün önce
FROM lessons l
JOIN paid_students owner_row
  ON owner_row.student_id = l.owner_student_id
JOIN paid_students second_student
  ON second_student.paid_no = 1 + (owner_row.paid_no - 1 + 100)
                                  % (SELECT COUNT(*) FROM paid_students)
WHERE l.lesson_date < DATE '2026-09-10'
  AND l.is_public = TRUE
  AND l.status = 'active';

COMMIT;

-- Tablo istatistiklerini güncelle (EXPLAIN ANALYZE doğru veriyle çalışsın).
ANALYZE;

-- =====================================================================
-- Kontroller
-- =====================================================================

-- Tablo satır sayıları
SELECT 'lessons' AS tablo, COUNT(*) AS satir_sayisi FROM lessons
UNION ALL
SELECT 'lesson_participants', COUNT(*) FROM lesson_participants;

-- İş kuralı kontrolleri: ihlal_sayisi sütunlarının hepsi 0 olmalı.
SELECT 'Aynı saatte iki aktif dersi olan öğrenci' AS kontrol, COUNT(*) AS ihlal_sayisi
FROM (
    SELECT lp.student_id, l.lesson_date, l.slot
    FROM lesson_participants lp
    JOIN lessons l ON l.lesson_id = lp.lesson_id
    WHERE l.status = 'active'
    GROUP BY lp.student_id, l.lesson_date, l.slot
    HAVING COUNT(*) > 1
) AS x
UNION ALL
SELECT 'Kapasitesini aşan aktif ders', COUNT(*)
FROM (
    SELECT l.lesson_id
    FROM lessons l
    JOIN classrooms c ON c.classroom_id = l.classroom_id
    JOIN lesson_participants lp ON lp.lesson_id = l.lesson_id
    WHERE l.status = 'active'
    GROUP BY l.lesson_id, c.capacity
    HAVING COUNT(*) > c.capacity
) AS y
UNION ALL
SELECT 'Pazar günü yapılan ders', COUNT(*)
FROM lessons
WHERE (lesson_date - DATE '2023-01-02') % 7 = 6;