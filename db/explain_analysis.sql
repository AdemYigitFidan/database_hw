-- =====================================================================
-- explain_analysis.sql  -  index'lerden önce ve sonra EXPLAIN ANALYZE
--
-- Demo veritabanında DEĞİL, AYRI bir ölçüm veritabanında çalıştırın:
--   createdb dershane_perf
--   psql -d dershane_perf -f schema.sql
--   psql -d dershane_perf -f seed.sql
--   psql -d dershane_perf -f perf_data.sql      (~38.750 ders, ~51.150 katılımcı)
--   psql -d dershane_perf -f explain_analysis.sql > explain_output.txt
-- Dosyada psql'e özel komut yok, DBeaver'da da çalışır.
-- Ölçüm veritabanında indexes.sql ÇALIŞTIRILMAZ (ilk ölçüm index'siz olmalı).
-- Tekrar çalıştırılabilir: 4. adım en sonda index'leri kaldırır.
--
-- Ders notları: EXPLAIN / EXPLAIN ANALYZE ve CREATE INDEX, Lecture 1-9'da işlenmedi;
-- ödev şartı bunları istediği için yalnız sade biçimleri kullanıldı
-- (EXPLAIN ANALYZE <sorgu>, CREATE INDEX ... ON tablo (sütun)).
-- Ölçülen sorguların kendisi yalnız ders konularını kullanır: JOIN, GROUP BY / HAVING,
-- alt sorgu (EXISTS / NOT EXISTS, korelasyonlu), CTE, ORDER BY, LIMIT.
--
-- Çıktıda neye bakılır:
--   * "Seq Scan on lessons"   : tablonun tamamı satır satır okunuyor.
--   * "Index Scan" / "Bitmap Index Scan on ix_..." : index ile yalnız eşleşen
--     satırlar bulunuyor.
--   * "actual time" ve "rows": gerçekte olan (EXPLAIN tek başına yalnız tahmin eder).
--   * "Execution Time"        : sorgunun toplam süresi.
--
-- Ölçülen sorgular:
--   Q1 Günlük program (müdür)           WHERE lesson_date = bugün
--   Q2 Derslerim (öğrenci)              WHERE student_id = 43
--   Q3 Öğretmenin dersleri (öğretmen)   WHERE teacher_id = 3 AND son 30 gün
--   Q4 "Ders Al"daki açık dersler       WHERE branş + tarih + aktif + herkese açık
--   Q5 students_without_lessons         (queries.sql, NOT EXISTS)
--   Q6 classroom_utilization            (queries.sql, çok aşamalı CTE)
--   Q7 busy_teachers                    (queries.sql, korelasyonlu alt sorgu + HAVING)
--   Q1-Q4 uygulamanın en sık sorguları, Q5-Q7 en ağır analitik sorgular.
-- =====================================================================


-- =====================================================================
-- 0) İstatistikleri güncelle (yeni index'ler henüz yok)
-- =====================================================================
ANALYZE lessons;
ANALYZE lesson_participants;


-- =====================================================================
-- 1) ÖNCE: index'ler yokken
-- =====================================================================

-- Q1 Günlük program
EXPLAIN ANALYZE
SELECT l.slot, sub.name AS brans, u.full_name AS ogretmen, c.name AS sinif,
       COUNT(p.student_id) AS katilimci
FROM lessons l
JOIN subjects sub ON sub.subject_id = l.subject_id
JOIN teachers t   ON t.teacher_id = l.teacher_id
JOIN users u      ON u.user_id = t.user_id
JOIN classrooms c ON c.classroom_id = l.classroom_id
LEFT JOIN lesson_participants p ON p.lesson_id = l.lesson_id
WHERE l.lesson_date = CURRENT_DATE
GROUP BY l.lesson_id, l.slot, sub.name, u.full_name, c.name
ORDER BY l.slot, c.name;

-- Q2 Derslerim
EXPLAIN ANALYZE
SELECT l.lesson_date, l.slot, l.status, sub.name AS brans, c.name AS sinif
FROM lesson_participants p
JOIN lessons l    ON l.lesson_id = p.lesson_id
JOIN subjects sub ON sub.subject_id = l.subject_id
JOIN classrooms c ON c.classroom_id = l.classroom_id
WHERE p.student_id = 43
ORDER BY l.lesson_date DESC, l.slot DESC;

-- Q3 Öğretmenin dersleri
EXPLAIN ANALYZE
SELECT l.lesson_date, l.slot, l.status, sub.name AS brans
FROM lessons l
JOIN subjects sub ON sub.subject_id = l.subject_id
WHERE l.teacher_id = 3
  AND l.lesson_date >= CURRENT_DATE - 30
ORDER BY l.lesson_date DESC, l.slot;

-- Q4 "Ders Al"daki açık dersler
EXPLAIN ANALYZE
SELECT l.lesson_id, l.slot, c.capacity, COUNT(p.student_id) AS katilimci
FROM lessons l
JOIN classrooms c ON c.classroom_id = l.classroom_id
LEFT JOIN lesson_participants p ON p.lesson_id = l.lesson_id
WHERE l.subject_id = 1
  AND l.lesson_date = CURRENT_DATE + 1
  AND l.status = 'active'
  AND l.is_public = TRUE
GROUP BY l.lesson_id, l.slot, c.capacity
HAVING COUNT(p.student_id) < c.capacity
ORDER BY l.slot;

-- Q5 students_without_lessons (queries.sql)
EXPLAIN ANALYZE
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

-- Q6 classroom_utilization (queries.sql)
EXPLAIN ANALYZE
WITH active_days AS (
    SELECT COUNT(*) AS n
    FROM (SELECT DISTINCT lesson_date FROM lessons) AS d
),
usage AS (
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
       100 * u.dolu_slot / (a.n * 11) AS doluluk_yuzde
FROM classrooms c
CROSS JOIN active_days a
JOIN usage u ON u.classroom_id = c.classroom_id
ORDER BY doluluk_yuzde DESC, c.name;

-- Q7 busy_teachers (queries.sql)
EXPLAIN ANALYZE
WITH teacher_stats AS (
    SELECT u.full_name AS ogretmen,
           COUNT(*)    AS ders_sayisi,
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
    HAVING COUNT(*) > (SELECT AVG(cnt)
                       FROM (SELECT COUNT(*) AS cnt
                             FROM lessons
                             WHERE status = 'active'
                             GROUP BY teacher_id) AS per_teacher)
)
SELECT ogretmen,
       ders_sayisi,
       acik_ders,
       100 * acik_ders / ders_sayisi AS acik_ders_yuzdesi
FROM teacher_stats
ORDER BY ders_sayisi DESC;


-- =====================================================================
-- 2) Index'leri oluştur (indexes.sql ile aynı)
-- =====================================================================
CREATE INDEX ix_lessons_lesson_date         ON lessons (lesson_date);
CREATE INDEX ix_lesson_participants_student ON lesson_participants (student_id);
CREATE INDEX ix_lessons_teacher             ON lessons (teacher_id);
ANALYZE lessons;
ANALYZE lesson_participants;


-- =====================================================================
-- 3) SONRA: aynı sorgular index'lerle
-- =====================================================================

-- Q1 Günlük program
EXPLAIN ANALYZE
SELECT l.slot, sub.name AS brans, u.full_name AS ogretmen, c.name AS sinif,
       COUNT(p.student_id) AS katilimci
FROM lessons l
JOIN subjects sub ON sub.subject_id = l.subject_id
JOIN teachers t   ON t.teacher_id = l.teacher_id
JOIN users u      ON u.user_id = t.user_id
JOIN classrooms c ON c.classroom_id = l.classroom_id
LEFT JOIN lesson_participants p ON p.lesson_id = l.lesson_id
WHERE l.lesson_date = CURRENT_DATE
GROUP BY l.lesson_id, l.slot, sub.name, u.full_name, c.name
ORDER BY l.slot, c.name;

-- Q2 Derslerim
EXPLAIN ANALYZE
SELECT l.lesson_date, l.slot, l.status, sub.name AS brans, c.name AS sinif
FROM lesson_participants p
JOIN lessons l    ON l.lesson_id = p.lesson_id
JOIN subjects sub ON sub.subject_id = l.subject_id
JOIN classrooms c ON c.classroom_id = l.classroom_id
WHERE p.student_id = 43
ORDER BY l.lesson_date DESC, l.slot DESC;

-- Q3 Öğretmenin dersleri
EXPLAIN ANALYZE
SELECT l.lesson_date, l.slot, l.status, sub.name AS brans
FROM lessons l
JOIN subjects sub ON sub.subject_id = l.subject_id
WHERE l.teacher_id = 3
  AND l.lesson_date >= CURRENT_DATE - 30
ORDER BY l.lesson_date DESC, l.slot;

-- Q4 "Ders Al"daki açık dersler
EXPLAIN ANALYZE
SELECT l.lesson_id, l.slot, c.capacity, COUNT(p.student_id) AS katilimci
FROM lessons l
JOIN classrooms c ON c.classroom_id = l.classroom_id
LEFT JOIN lesson_participants p ON p.lesson_id = l.lesson_id
WHERE l.subject_id = 1
  AND l.lesson_date = CURRENT_DATE + 1
  AND l.status = 'active'
  AND l.is_public = TRUE
GROUP BY l.lesson_id, l.slot, c.capacity
HAVING COUNT(p.student_id) < c.capacity
ORDER BY l.slot;

-- Q5 students_without_lessons (queries.sql)
EXPLAIN ANALYZE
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

-- Q6 classroom_utilization (queries.sql)
EXPLAIN ANALYZE
WITH active_days AS (
    SELECT COUNT(*) AS n
    FROM (SELECT DISTINCT lesson_date FROM lessons) AS d
),
usage AS (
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
       100 * u.dolu_slot / (a.n * 11) AS doluluk_yuzde
FROM classrooms c
CROSS JOIN active_days a
JOIN usage u ON u.classroom_id = c.classroom_id
ORDER BY doluluk_yuzde DESC, c.name;

-- Q7 busy_teachers (queries.sql)
EXPLAIN ANALYZE
WITH teacher_stats AS (
    SELECT u.full_name AS ogretmen,
           COUNT(*)    AS ders_sayisi,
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
    HAVING COUNT(*) > (SELECT AVG(cnt)
                       FROM (SELECT COUNT(*) AS cnt
                             FROM lessons
                             WHERE status = 'active'
                             GROUP BY teacher_id) AS per_teacher)
)
SELECT ogretmen,
       ders_sayisi,
       acik_ders,
       100 * acik_ders / ders_sayisi AS acik_ders_yuzdesi
FROM teacher_stats
ORDER BY ders_sayisi DESC;


-- =====================================================================
-- 4) Temizlik: index'leri kaldır (veritabanı ölçümden önceki hâline döner,
--    dosya tekrar çalıştırılabilir)
-- =====================================================================
DROP INDEX ix_lessons_lesson_date;
DROP INDEX ix_lesson_participants_student;
DROP INDEX ix_lessons_teacher;
ANALYZE lessons;
ANALYZE lesson_participants;


-- =====================================================================
-- 5) Sonuçlar ve analiz
--    PostgreSQL 16, schema.sql + seed.sql + perf_data.sql (38.751 ders, 51.159 katılımcı),
--    20 Aralık 2026 (Pazar). 7 çalıştırmanın ortancası. Sizin sayılarınız farklı çıkar;
--    plan düğümleri aynı olmalı.
--
--   Sorgu                        Önce                           Sonra                                     Değişim
--   ---------------------------  -----------------------------  ----------------------------------------  ----------
--   Q1 Günlük program            2,20 ms  Seq Scan on lessons   0,04 ms  Bitmap Index Scan                ~55 kat
--                                                                        on ix_lessons_lesson_date
--   Q2 Derslerim                 6,00 ms  Seq Scan on           3,93 ms  Bitmap Index Scan                ~1,5 kat
--                                lesson_participants + lessons           on ix_lesson_participants_student
--   Q3 Öğretmenin dersleri       2,31 ms  Seq Scan on lessons   0,07 ms  Bitmap Index Scan                ~35 kat
--                                                                        on ix_lessons_teacher + tarih index'i
--   Q4 Açık dersler              0,03 ms  Index Scan using      0,02 ms  Bitmap Index Scan                zaten hızlı
--                                uq_classroom_slot                       on ix_lessons_lesson_date
--   Q5 students_without_lessons  27,3 ms  Seq Scan'ler          16,0 ms  Index Scan using                 ~1,7 kat
--                                                                        ix_lesson_participants_student
--   Q6 classroom_utilization     14,7 ms  Seq Scan on lessons   14,0 ms  Seq Scan on lessons (aynı)       değişmedi
--   Q7 busy_teachers            ~134 ms   aşağıda darboğaz      ~143 ms  (aynı darboğaz)                  değişmedi
--
--   Bulgular:
--   1. Q1 ve Q3, ~38.750 dersten yalnız birkaçını (ölçüm günü Pazar olduğu için Q1
--      hiçbirini) döndürür. Index yokken PostgreSQL bütün lessons tablosunu okur
--      (Seq Scan); index ile yalnız eşleşen satırları okur. Index'in en çok işe
--      yaradığı yer: anahtar olmayan bir sütunda seçici bir WHERE.
--   2. Q4 yeni index olmadan da hızlıydı. Yalnız 6 sınıf olduğu için PostgreSQL
--      sınıfları tek tek dolaşır ve her biri için tarihi schema.sql'deki
--      uq_classroom_slot (classroom_id, lesson_date, slot) index'inde arar:
--      "Index Cond: classroom_id = c.classroom_id AND lesson_date = ...".
--      Anahtar ve UNIQUE kuralları için açılan index'ler de sorguları hızlandırır.
--   3. Q2 ve Q5, lesson_participants'ı student_id'ye göre arar. Birincil anahtar
--      (lesson_id, student_id) ilk sütunu lesson_id olduğu için yardımcı olamaz.
--      Yeni index öğrencinin ~280 satırını bulur, ama lessons ile birleştirme hâlâ
--      lessons'ı baştan sona okuyor (hash join); bu yüzden kazanç daha küçük.
--   4. Q6 ve diğer analitik sorgular (teacher_rank, daily_running_total,
--      weekly_cancel_rate, first_lesson_per_student, popular_public_lessons) bütün
--      tabloyu okuyup gruplar. Her satıra ihtiyaçları olduğu için Seq Scan doğru plandır;
--      index onları hızlandıramaz (Q6'da süre değişmedi).
--   5. Q7'nin darboğazı sorgunun kendisi değil. Çıktının sonunda "JIT" bölümü var:
--      planlayıcı grup sayısını yanlış tahmin ettiği için (1.180 tahmin, gerçekte 15)
--      sorguyu çok pahalı sanıyor ve önce derliyor (JIT); bu derleme sürenin büyük
--      kısmını alıyor. Korelasyonlu alt sorgu (öğretmen başına) zaten bir index
--      kullanıyor (önce uq_teacher_slot, sonra ix_lessons_teacher).
--   6. Index'lerin maliyeti: her biri ~0,3-0,4 MB ve lessons / lesson_participants'a
--      yapılan her INSERT/UPDATE/DELETE bunları da günceller. Uygulama yazdığından
--      çok daha sık okuduğu için üç index buna değer.
-- =====================================================================
