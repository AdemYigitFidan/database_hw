-- =====================================================================
-- seed.sql  -  Gerçekçi veri üretimi (seed)
-- V001__create_schema.sql çalıştırıldıktan sonra çalıştırın:
--   psql -d dershane -f seed.sql
--
-- Tüm demo hesapların şifresi: 1234
--   müdür   : mudur@dershane.com
--   öğretmen: hoca1@dershane.com    ... hoca15@dershane.com
--   öğrenci : ogrenci1@dershane.com ... ogrenci220@dershane.com
--
-- Üretilen veri (yaklaşık):
--   1 müdür + 15 öğretmen + 220 öğrenci = 236 kullanıcı
--   11 branş, 6 sınıf, 25 öğretmen-branş satırı
--   189 ödeme (öğrencilerin ~%86'sı kayıt ücretini ödemiş)
--   900 ders (300'ü herkese açık; geçmiş derslerin bir kısmı iptal), ~1.590 ders katılımcısı
--
-- Tarihler çalıştırma gününe göredir: dersler bu haftanın Pazartesi'sinden 11 hafta
-- önce başlar ve 14 hafta sürer (11 hafta geçmiş, bu hafta ve önümüzdeki 2 hafta).
-- Böylece veritabanı ne zaman kurulursa kurulsun hem geçmiş hem yaklaşan dersler olur.
--
-- Yöntem (Lecture 5-7-9'da öğrenilenler):
--   * Tek transaction: BEGIN / COMMIT. Bir yerde hata olursa hiçbir şey yazılmaz.
--   * INSERT INTO ... SELECT, CROSS JOIN, CTE (WITH), ROW_NUMBER(), UNION ALL,
--     alt sorgular, UPDATE ... WHERE.
--   * Rastgelelik yok: veriler sayı işlemleri (%, +, *) ile üretilir. Script
--     her çalıştırıldığında aynı veriyi üretir; yalnız tarihler çalıştırma
--     gününe göre kayar (tekrarlanabilir).
--   * Bu dosyada ders notlarında geçmeyen tek komut: ANALYZE (en sonda).
-- =====================================================================

BEGIN;

-- ---------------------------------------------------------------------
-- 0) Yardımcı tablo: 1..1000 arası sayılar
--    0-9 rakamlarını üç kez CROSS JOIN yaparak 10 x 10 x 10 = 1000 satır
--    elde ederiz (yüzler, onlar, birler basamağı). Dersleri ve ekstra
--    katılımcıları üretirken "kaçıncı satır" bilgisine ihtiyacımız var.
--    Bu tablo en sonda silinir.
-- ---------------------------------------------------------------------
CREATE TABLE seed_numbers (
    n INTEGER NOT NULL,
    CONSTRAINT pk_seed_numbers PRIMARY KEY (n)
);

-- Derslerin başladığı gün (Pazartesi): bu haftanın Pazartesi'si - 11 hafta.
--   DATE '2023-01-02' bir Pazartesi'dir; iki tarihin farkı gün sayısıdır,
--   % 7 bugünün haftanın kaçıncı günü olduğunu verir (0 = Pazartesi).
--   Bu tablo da en sonda silinir.
CREATE TABLE seed_start (
    start_date DATE NOT NULL
);

INSERT INTO seed_start (start_date)
SELECT CURRENT_DATE - ((CURRENT_DATE - DATE '2023-01-02') % 7) - 77;

INSERT INTO seed_numbers (n)
WITH digits (d) AS (
    VALUES (0), (1), (2), (3), (4), (5), (6), (7), (8), (9)
)
SELECT a.d * 100 + b.d * 10 + c.d + 1
FROM digits a
CROSS JOIN digits b
CROSS JOIN digits c;

-- ---------------------------------------------------------------------
-- 1) Branşlar ve sınıflar (küçük listeler, doğrudan INSERT ... VALUES)
--    Felsefe'nin hocası yok: "hocası olmayan branş seçilemez" demosu için.
-- ---------------------------------------------------------------------
INSERT INTO subjects (name) VALUES
    ('Matematik'), ('Fizik'), ('Kimya'), ('Biyoloji'), ('Türkçe'),
    ('Edebiyat'), ('Tarih'), ('Coğrafya'), ('İngilizce'), ('Geometri'),
    ('Felsefe');

INSERT INTO classrooms (name, capacity) VALUES
    ('A101', 4), ('A102', 4), ('B201', 6), ('B202', 8),
    ('C301', 12), ('Konferans Salonu', 30);

-- ---------------------------------------------------------------------
-- 2) Kullanıcılar: 1 müdür + 15 öğretmen + 220 öğrenci
--    İsimler: 20 ad x 20 soyad = 400 kombinasyon (CROSS JOIN).
--    ROW_NUMBER() ile kombinasyonlara 1..400 numara verilir. ORDER BY'daki
--    (7*ad + 3*soyad) % 20 ifadesi isimlerin sırayla değil "karışık" gelmesi
--    içindir. İlk 15 numara öğretmen, sonraki 220 numara öğrenci olur.
--    Bütün hesapların password_hash değeri aynıdır (şifre: 1234, hash'li).
-- ---------------------------------------------------------------------
INSERT INTO users (email, password_hash, full_name, role)
WITH const AS (
    SELECT 'scrypt:32768:8:1$wUFYbMmZbXn9ovlP$9525cf0a13fcbf39bd372dcc86d5d1321b1a30290096ad2b068f38d7352ae87d37bde5fa92d20e58fd75b22ad83f5eb1077cec8563a163401ea78d7776dfae9a' AS pw
),
first_names (nr, first_name) AS (
    VALUES (1, 'Ahmet'),  (2, 'Mehmet'), (3, 'Ayşe'),    (4, 'Fatma'),   (5, 'Elif'),
           (6, 'Zeynep'), (7, 'Mustafa'), (8, 'Emre'),   (9, 'Burak'),   (10, 'Selin'),
           (11, 'Deniz'), (12, 'Can'),   (13, 'Ece'),    (14, 'Merve'),  (15, 'Oğuz'),
           (16, 'Cem'),   (17, 'Derya'), (18, 'Hakan'),  (19, 'Gizem'),  (20, 'Kaan')
),
last_names (nr, last_name) AS (
    VALUES (1, 'Yılmaz'),  (2, 'Kaya'),     (3, 'Demir'),   (4, 'Şahin'),   (5, 'Çelik'),
           (6, 'Yıldız'),  (7, 'Yıldırım'), (8, 'Öztürk'),  (9, 'Aydın'),   (10, 'Özdemir'),
           (11, 'Arslan'), (12, 'Doğan'),   (13, 'Kılıç'),  (14, 'Aslan'),  (15, 'Çetin'),
           (16, 'Kara'),   (17, 'Koç'),     (18, 'Kurt'),   (19, 'Özkan'),  (20, 'Şimşek')
),
name_pool AS (
    SELECT ROW_NUMBER() OVER (ORDER BY (7 * f.nr + 3 * l.nr) % 20, f.nr) AS rn,
           f.first_name || ' ' || l.last_name AS full_name
    FROM first_names f
    CROSS JOIN last_names l
    WHERE NOT (f.first_name = 'Ahmet' AND l.last_name = 'Kaya')
)
SELECT 'mudur@dershane.com', c.pw, 'Kemal Demirtaş', 'principal'
FROM const c
UNION ALL
SELECT 'hoca' || n.rn || '@dershane.com', c.pw, n.full_name, 'teacher'
FROM name_pool n
CROSS JOIN const c
WHERE n.rn <= 15
UNION ALL
SELECT 'ogrenci' || (n.rn - 15) || '@dershane.com', c.pw, n.full_name, 'student'
FROM name_pool n
CROSS JOIN const c
WHERE n.rn BETWEEN 16 AND 235;

-- ---------------------------------------------------------------------
-- 3) Öğretmen ve öğrenci profilleri
--    users tablosundaki role değerine göre ayrılır (users 1:1 teachers/students).
-- ---------------------------------------------------------------------
INSERT INTO teachers (user_id, phone, hired_on)
SELECT u.user_id,
       '05' || (300000000 + u.user_id * 1234567),
       CURRENT_DATE - (200 + u.user_id * 37)
FROM users u
WHERE u.role = 'teacher'
ORDER BY u.user_id;

INSERT INTO students (user_id, phone, grade_level)
SELECT u.user_id,
       '05' || (400000000 + u.user_id * 1234567),
       5 + (u.user_id % 8)                      -- sınıf düzeyi 5..12
FROM users u
WHERE u.role = 'student'
ORDER BY u.user_id;

-- ---------------------------------------------------------------------
-- 4) Ödemeler: student_id 7'ye tam bölünen öğrenciler ücreti ödememiş
--    (220 öğrencinin 31'i ödememiş, 189'u ödemiş). Ödemeyen öğrenciler
--    "ödeme yap uyarısı" demosu için lazım. Kayıt ücreti 1.500 TL.
-- ---------------------------------------------------------------------
INSERT INTO payments (student_id, amount)
SELECT student_id, 1500.00
FROM students
WHERE student_id % 7 <> 0;

-- ---------------------------------------------------------------------
-- 5) Öğretmen - Branş (M:N)
--    Üç UNION ALL parçası:
--      a) her öğretmenin ilk branşı: sırayla 1..10 (her branşın en az bir
--         hocası olur; 11. branş Felsefe'ye hiç öğretmen atanmaz)
--      b) çift numaralı öğretmenlere 2. branş
--      c) 5'e bölünen numaralı öğretmenlere 3. branş
--    Branş numaraları 3'er kaydığı için aynı öğretmene aynı branş iki kez
--    yazılmaz (PRIMARY KEY ihlali olmaz).
-- ---------------------------------------------------------------------
INSERT INTO teacher_subjects (teacher_id, subject_id)
WITH numbered_teachers AS (
    SELECT teacher_id, ROW_NUMBER() OVER (ORDER BY teacher_id) AS i
    FROM teachers
)
SELECT teacher_id, 1 + (i - 1) % 10
FROM numbered_teachers
UNION ALL
SELECT teacher_id, 1 + (i + 2) % 10
FROM numbered_teachers
WHERE i % 2 = 0
UNION ALL
SELECT teacher_id, 1 + (i + 5) % 10
FROM numbered_teachers
WHERE i % 5 = 0;

-- ---------------------------------------------------------------------
-- 6) Dersler (900 adet)
--
--    Zaman: seed_start Pazartesi'sinden başlayan 14 hafta (11 hafta geçmiş, bu
--    hafta ve önümüzdeki 2 hafta). Pazar günleri dışarıda bırakılır: başlangıç günü
--    Pazartesi olduğu için (n-1) % 7 = 6 olan günler Pazar'dır.
--    Geriye 84 gün kalır. Her gün 11 slot (09..19) => 84 x 11 = 924
--    "zaman dilimi" (gün + saat).
--
--    Çakışmayı baştan önleyen kurgu:
--      * Her 4 ders aynı zaman dilimine konur: ((n-1)/4). Yani bir saatte
--        4 ders paralel yapılır.
--      * Aynı zaman dilimindeki 4 dersin sınıfı birbirinden farklıdır
--        (n % 6: art arda 4 sayı farklı sınıf verir).
--      * Hocaları farklıdır: öğretmen-branş satırı n*7 adımıyla seçilir,
--        yani art arda iki ders birbirinden 7 satır uzaktaki satırı alır ve
--        bir öğretmenin satırları yan yana olduğu için aynı öğretmene
--        düşmez.
--      * Dersi açan öğrenciler farklıdır (n*17 adımı, sadece ödeme yapmış
--        öğrenciler).
--      * Farklı zaman dilimleri zaten birbiriyle çakışmaz.
--    Yine de bir yerde hata olsaydı uq_teacher_slot / uq_classroom_slot
--    index'leri INSERT'i durdururdu. Öğrenci çakışması en sonda kontrol edilir.
--
--    Dersler önce hepsi 'active' ve herkese kapalı eklenir; iptal ve açık ders
--    bilgisi bir sonraki adımda UPDATE ile verilir.
-- ---------------------------------------------------------------------
INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id,
                     lesson_date, slot, created_at)
WITH ts_numbered AS (                    -- öğretmen-branş satırlarına 1..25 numara
    SELECT teacher_id, subject_id,
           ROW_NUMBER() OVER (ORDER BY teacher_id, subject_id) AS ts_no
    FROM teacher_subjects
),
class_numbered AS (                      -- sınıflara 1..6 numara
    SELECT classroom_id,
           ROW_NUMBER() OVER (ORDER BY classroom_id) AS class_no
    FROM classrooms
),
paid_students AS (                       -- sadece ödeme yapmış öğrenciler, 1..189
    SELECT s.student_id,
           ROW_NUMBER() OVER (ORDER BY s.student_id) AS paid_no
    FROM students s
    JOIN payments p ON p.student_id = s.student_id
    WHERE s.student_id % 9 <> 0
),
days AS (                                -- Pazar hariç 84 gün, 1..84 numaralı
    SELECT ROW_NUMBER() OVER (ORDER BY n) AS day_no,
           (SELECT start_date FROM seed_start) + (n - 1) AS lesson_date
    FROM seed_numbers
    WHERE n <= 98
      AND (n - 1) % 7 <> 6
),
lesson_plan AS (                         -- her ders numarası (1..900) için plan
    SELECT n,
           1 + (n * 7)  % (SELECT COUNT(*) FROM ts_numbered)   AS ts_no,
           1 + n        % (SELECT COUNT(*) FROM class_numbered) AS class_no,
           1 + (n * 17) % (SELECT COUNT(*) FROM paid_students) AS paid_no,
           (((n - 1) / 4) * 13) % ((SELECT COUNT(*) FROM days) * 11) AS cell_no
    FROM seed_numbers
    WHERE n <= 900
)
SELECT ts.teacher_id,
       ts.subject_id,
       c.classroom_id,
       ps.student_id,
       d.lesson_date,
       9 + p.cell_no % 11 AS slot,                       -- 9..19
       d.lesson_date - 3                                 -- ders açma zamanı: 3 gün önce (DATE, TIMESTAMP sütununa 00:00 olarak yazılır)
FROM lesson_plan p
JOIN ts_numbered     ts ON ts.ts_no     = p.ts_no
JOIN class_numbered  c  ON c.class_no   = p.class_no
JOIN paid_students   ps ON ps.paid_no   = p.paid_no
JOIN days            d  ON d.day_no     = 1 + p.cell_no / 11
ORDER BY d.lesson_date, slot, c.classroom_id;            -- lesson_id tarih sırasına göre olsun

-- ---------------------------------------------------------------------
-- 7) Ders durumları
--    a) Geçmişteki derslerin her 14'üncüsü iptal edilmiş. İptal, dersten
--       2 gün önce yapılmış (24 saat kuralına uyar). status ve cancelled_at
--       aynı UPDATE'te değiştiği için chk_cancel_time ihlal edilmez.
--    b) Her 3. ders "herkese açık".
--    c) Gelecekteki derslerin açılma zamanı "şimdi"den ileri görünmesin.
-- ---------------------------------------------------------------------
UPDATE lessons
SET status       = 'cancelled',
    cancelled_at = lesson_date - 2
WHERE lesson_id % 14 = 0
  AND lesson_date < CURRENT_DATE;

UPDATE lessons
SET is_public = TRUE
WHERE lesson_id % 3 = 0;

UPDATE lessons
SET created_at = CURRENT_TIMESTAMP
WHERE created_at > CURRENT_TIMESTAMP;

-- ---------------------------------------------------------------------
-- 8) Ders katılımcıları (M:N)
--    a) Dersi açan öğrenci de katılımcı tablosunda kayıtlıdır.
-- ---------------------------------------------------------------------
INSERT INTO lesson_participants (lesson_id, student_id, joined_at)
SELECT lesson_id, owner_student_id, created_at
FROM lessons;

--    b) Herkese açık ve aktif derslere ekstra katılımcı eklenir.
--       Ekstra katılımcı sayısı: lesson_id % kapasite (0 .. kapasite-1).
--       Dersi açan öğrenci + ekstra katılımcılar sınıf kapasitesini aşmaz.
--       En fazla 6 ekstra katılımcı eklenir (j = 1..6).
--
--       Çakışmayı önleme:
--       * pos_in_slot: aynı saatte olan açık derslerin kendi içindeki sırası
--         (PARTITION BY gün + saat). Her ders 40'lık ayrı bir öğrenci
--         aralığı kullanır, bu yüzden aynı saatteki iki derse aynı öğrenci
--         eklenmez.
--       * NOT EXISTS: öğrencinin aynı gün ve saatte başka aktif dersi (örneğin
--         dersi açan olarak) varsa o öğrenci eklenmez.
--       * Sadece ödeme yapmış öğrenciler eklenir.
INSERT INTO lesson_participants (lesson_id, student_id, joined_at)
WITH paid_students AS (
    SELECT s.student_id,
           ROW_NUMBER() OVER (ORDER BY s.student_id) AS paid_no
    FROM students s
    JOIN payments p ON p.student_id = s.student_id
    WHERE s.student_id % 9 <> 0
),
public_lessons AS (
    SELECT l.lesson_id, l.lesson_date, l.slot, c.capacity,
           ROW_NUMBER() OVER (PARTITION BY l.lesson_date, l.slot
                              ORDER BY l.lesson_id) AS pos_in_slot
    FROM lessons l
    JOIN classrooms c ON c.classroom_id = l.classroom_id
    WHERE l.status = 'active'
      AND l.is_public = TRUE
)
SELECT pl.lesson_id,
       ps.student_id,
       pl.lesson_date - 2                                -- katılım zamanı: dersten 2 gün önce
FROM public_lessons pl
CROSS JOIN seed_numbers j
JOIN paid_students ps
  ON ps.paid_no = 1 + ((pl.lesson_date - (SELECT start_date FROM seed_start)) * 11 + pl.slot
                       + (pl.pos_in_slot - 1) * 40 + j.n)
                      % (SELECT COUNT(*) FROM paid_students)
WHERE j.n <= 6
  AND j.n <= pl.lesson_id % pl.capacity
  AND NOT EXISTS (
        SELECT 1
        FROM lesson_participants lp
        JOIN lessons l2 ON l2.lesson_id = lp.lesson_id
        WHERE lp.student_id  = ps.student_id
          AND l2.lesson_date = pl.lesson_date
          AND l2.slot        = pl.slot
          AND l2.status      = 'active'
      );

--    c) Gelecekteki derslerin katılım zamanı "şimdi"den ileri görünmesin.
UPDATE lesson_participants
SET joined_at = CURRENT_TIMESTAMP
WHERE joined_at > CURRENT_TIMESTAMP;

-- ---------------------------------------------------------------------
-- 9) Yardımcı tabloları sil
-- ---------------------------------------------------------------------
DROP TABLE seed_numbers;
DROP TABLE seed_start;

COMMIT;

-- Tablo istatistiklerini güncelle (EXPLAIN ANALYZE planları doğru veriyle çalışsın).
ANALYZE;

-- =====================================================================
-- Kontroller
-- =====================================================================

-- Tablo satır sayıları
SELECT 'users' AS tablo, COUNT(*) AS satir_sayisi FROM users
UNION ALL SELECT 'students',            COUNT(*) FROM students
UNION ALL SELECT 'teachers',            COUNT(*) FROM teachers
UNION ALL SELECT 'subjects',            COUNT(*) FROM subjects
UNION ALL SELECT 'teacher_subjects',    COUNT(*) FROM teacher_subjects
UNION ALL SELECT 'classrooms',          COUNT(*) FROM classrooms
UNION ALL SELECT 'lessons',             COUNT(*) FROM lessons
UNION ALL SELECT 'lesson_participants', COUNT(*) FROM lesson_participants
UNION ALL SELECT 'payments',            COUNT(*) FROM payments;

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
SELECT 'Ödeme yapmadan derse giren öğrenci', COUNT(*)
FROM lesson_participants lp
LEFT JOIN payments p ON p.student_id = lp.student_id
WHERE p.payment_id IS NULL
UNION ALL
SELECT 'Pazar günü yapılan ders', COUNT(*)
FROM lessons
WHERE (lesson_date - DATE '2023-01-02') % 7 = 6;